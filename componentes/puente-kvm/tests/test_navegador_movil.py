"""/movil en un Chromium de verdad, a 390 px, contra el puente servido con sus dos puertos (decisión 472 del hub).

El servidor es el de `app.servir`: un uvicorn con dos sockets y `movil.por_puerto`.
El hub es uno de mentira que contesta su puerta de lectura; el teléfono llega
por un nombre de red privada inventado que Chromium resuelve a 127.0.0.1.
"""

from __future__ import annotations

import contextlib
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest
import uvicorn

from puente_kvm import app as app_mod
from puente_kvm import config, movil, muestras
from puente_kvm.simulador import Simulador

from .conftest import puerto_libre

playwright = pytest.importorskip("playwright.sync_api")
NOMBRE = "maquina.ejemplo.ts.net"
TESTIGO = "testigo-de-prueba"


class _Hub(BaseHTTPRequestHandler):
    vistos: list = []

    def do_GET(self):  # noqa: N802
        type(self).vistos.append((self.path, self.headers.get("X-Hub-Host")))
        ok = (self.headers.get("X-Hub-Host") or "").rsplit(":", 1)[0] == NOMBRE
        aparato = {"id": "a1", "nombre": "Teléfono de prueba"} if ok and \
            self.headers.get("X-Hub-Dispositivo") == TESTIGO else None
        cuerpo = json.dumps({"host": ok, "aparato": aparato}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(cuerpo)))
        self.end_headers()
        self.wfile.write(cuerpo)

    def log_message(self, *a):
        pass


@contextlib.contextmanager
def servido(monkeypatch, sim):
    hub = ThreadingHTTPServer(("127.0.0.1", 0), _Hub)
    threading.Thread(target=hub.serve_forever, daemon=True).start()
    monkeypatch.setattr(movil, "PUERTO_HUB", hub.server_address[1])
    puerto_movil = puerto_libre()
    monkeypatch.setattr(movil, "PUERTO", puerto_movil)
    principal = app_mod.crear_app(sim, hosts={f"127.0.0.1:{config.PUERTO}"})
    junta = movil.por_puerto(principal, movil.crear_app_movil(principal), puerto_movil)
    servidor = uvicorn.Server(uvicorn.Config(junta, log_level="error"))
    sockets = [app_mod._escucha(config.PUERTO), app_mod._escucha(puerto_movil)]
    hilo = threading.Thread(target=servidor.run, kwargs={"sockets": sockets}, daemon=True)
    hilo.start()
    for _ in range(100):
        with contextlib.suppress(httpx.HTTPError):
            httpx.get(f"http://127.0.0.1:{config.PUERTO}/api/estado", timeout=1)
            break
        time.sleep(0.05)
    try:
        yield f"http://127.0.0.1:{config.PUERTO}", f"http://{NOMBRE}:{puerto_movil}"
    finally:
        servidor.should_exit = True
        hilo.join(5)
        hub.shutdown()
        hub.server_close()


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as pw:
        try:
            nav = pw.chromium.launch(args=[f"--host-resolver-rules=MAP {NOMBRE} 127.0.0.1"])
        except Exception as e:
            pytest.skip(f"sin Chromium para Playwright: {e}")
        yield nav
        nav.close()


def test_el_telefono_ve_la_pantalla_a_390_y_sin_alta_no(chromium, monkeypatch, tmp_path):
    sim = Simulador(lineas=muestras.procedimiento(40))
    with servido(monkeypatch, sim) as (web, tel):
        ctx = chromium.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        ctx.add_cookies([{"name": movil.COOKIE, "value": TESTIGO, "domain": NOMBRE, "path": "/"}])
        p = ctx.new_page()
        errores = []
        p.on("pageerror", lambda e: errores.append(str(e)))
        # Apagado de fábrica: el teléfono lo ve y lo enciende él mismo (enmienda de la 472).
        p.goto(tel + "/movil")
        assert "está apagado" in p.locator("#apagado").inner_text()
        assert p.locator("#movil-imagen").count() == 0
        carpeta = Path(os.environ.get("PUENTE_CAPTURAS") or tmp_path)
        p.screenshot(path=str(carpeta / "movil-apagado-390.png"), full_page=True)
        p.get_by_role("button", name="Encender").click()
        p.wait_for_selector("#movil-imagen", state="attached")
        assert httpx.get(web + "/api/estado").json()["movil"]["encendido"] is True
        p.wait_for_function("document.getElementById('movil-imagen') && !document.getElementById('movil-imagen').hidden"
                            " && document.getElementById('movil-imagen').naturalWidth > 0")
        p.wait_for_function("document.getElementById('movil-vista').textContent === 'Se ve el Mac'")
        ancho = p.evaluate("document.documentElement.scrollWidth")
        assert ancho <= 390, f"la página no cabe a lo ancho: {ancho}"
        assert p.locator("#movil-imagen").bounding_box()["width"] >= 340
        # Para mirarla: PUENTE_CAPTURAS=<carpeta> la deja allí.
        p.screenshot(path=str(carpeta / "movil-390.png"), full_page=True)
        p.get_by_role("button", name="Acercar").click()
        p.wait_for_timeout(300)
        assert p.locator("#movil-imagen").bounding_box()["width"] > 700
        assert errores == []
        # Y desde el teléfono se apaga: vuelve la página apagada, y queda guardado.
        p.get_by_role("button", name="Apagar «Ver el Mac desde el teléfono»").click()
        p.wait_for_selector("#apagado")
        assert httpx.get(web + "/api/estado").json()["movil"]["encendido"] is False
        assert movil.Estado.cargar().encendido is False
        assert errores == []
        # Sin la cookie de alta, la misma dirección no enseña nada.
        ctx2 = chromium.new_context(viewport={"width": 390, "height": 844})
        p2 = ctx2.new_page()
        p2.goto(tel + "/movil")
        assert "no está dado de alta" in p2.locator("#cerrada").inner_text()
        assert p2.locator("#movil-imagen").count() == 0
        # Por ese puerto no se llega a la web del puente.
        assert p2.goto(tel + "/panel").status == 404
        ctx.close(), ctx2.close()
        assert _Hub.vistos and all(v[0] == "/api/acceso/aparato" for v in _Hub.vistos)
