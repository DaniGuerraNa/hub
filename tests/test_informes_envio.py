"""Mandar un informe de fallo: sólo con alta, exactamente lo que se ve, y el automático apagado (C-0510 d y f, decisión 476)."""

from __future__ import annotations

import json
import stat
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from hub import config, informes

TOKEN = "t" * 40
CASA = {"origin": "http://127.0.0.1:8787"}


@pytest.fixture
def servidor():
    """Un servidor HTTP de verdad en loopback que apunta lo que le llega."""
    recibidos: list[tuple[dict, bytes]] = []
    respuesta = {"codigo": 202}

    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):  # noqa: N802
            cuerpo = self.rfile.read(int(self.headers["Content-Length"]))
            recibidos.append((dict(self.headers), cuerpo))
            self.send_response(respuesta["codigo"])
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"{}")

    http = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    hilo = threading.Thread(target=http.serve_forever, daemon=True)
    hilo.start()
    yield f"http://127.0.0.1:{http.server_address[1]}", recibidos, respuesta
    http.shutdown()


@pytest.fixture(autouse=True)
def llave_aparte(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_INFORMES_LLAVE", str(tmp_path / "secretos" / "hub-informes.env"))
    return tmp_path / "secretos" / "hub-informes.env"


def test_un_codigo_mal_copiado_no_da_de_alta():
    for malo in ("", "hola", "hubinf1.", "hubinf1.no-es-base64!", informes.hacer_codigo("ftp://x", TOKEN),
                 informes.hacer_codigo("https://ejemplo.com", "corto")):
        with pytest.raises(informes.AltaInvalida):
            informes.dar_de_alta(malo)
    assert informes.alta() is None


def test_el_alta_guarda_la_llave_fuera_con_600_y_solo_su_puntero_en_home(llave_aparte):
    informes.dar_de_alta(informes.hacer_codigo("https://informes.ejemplo.com", TOKEN))
    assert stat.S_IMODE(llave_aparte.stat().st_mode) == 0o600
    assert TOKEN in llave_aparte.read_text()
    alta = (config.HUB_HOME / "informes" / "alta.json").read_text()
    assert TOKEN not in alta and str(llave_aparte) in alta
    assert informes.alta()["url"] == "https://informes.ejemplo.com"


def test_sin_alta_no_se_manda_nada_y_el_automatico_no_se_enciende():
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido):
        informes.enviar(informe["id"])
    with pytest.raises(informes.EnvioFallido):
        informes.poner_automatico(True)
    assert informes.automatico() is False
    assert informes.enviar_pendientes() == 0


def test_reportar_manda_byte_a_byte_lo_que_se_ve(servidor):
    url, recibidos, _ = servidor
    informes.dar_de_alta(informes.hacer_codigo(url, TOKEN))
    informe = informes.apuntar("servicio", de="hub-canal", paso="parado", causa="servicio_parado")
    pendiente = informes.pendientes()[0]

    informes.enviar(informe["id"], visto=pendiente["visto"])

    [(cabeceras, cuerpo)] = recibidos
    assert cuerpo.decode("utf-8") == pendiente["texto"]
    assert cabeceras["Authorization"] == f"Bearer {TOKEN}"
    assert informes.pendientes() == [] and len(informes.enviados()) == 1


def test_si_lo_que_se_vio_cambio_no_se_manda(servidor):
    url, recibidos, _ = servidor
    informes.dar_de_alta(informes.hacer_codigo(url, TOKEN))
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido, match="cambió"):
        informes.enviar(informe["id"], visto="otra-cosa")
    assert recibidos == []


def test_un_alta_revocada_se_dice_en_llano(servidor):
    url, _, respuesta = servidor
    informes.dar_de_alta(informes.hacer_codigo(url, TOKEN))
    respuesta["codigo"] = 401
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido, match="pide otro código"):
        informes.enviar(informe["id"])
    assert len(informes.pendientes()) == 1, "sigue esperando"


def test_el_automatico_viene_apagado_y_encendido_manda_los_pendientes(servidor):
    url, recibidos, _ = servidor
    informes.dar_de_alta(informes.hacer_codigo(url, TOKEN))
    informes.apuntar("web", de="pantalla")
    informes.apuntar("web", de="api")
    assert informes.automatico() is False and informes.enviar_pendientes() == 0
    informes.poner_automatico(True)
    assert informes.enviar_pendientes() == 2 and len(recibidos) == 2


def test_sin_red_el_automatico_para_y_los_deja_esperando(tmp_path):
    informes.dar_de_alta(informes.hacer_codigo("http://127.0.0.1:1", TOKEN))
    informes.poner_automatico(True)
    informes.apuntar("web")
    assert informes.enviar_pendientes() == 0
    assert len(informes.pendientes()) == 1


def test_darse_de_baja_borra_la_llave_y_apaga_el_automatico(llave_aparte):
    informes.dar_de_alta(informes.hacer_codigo("https://informes.ejemplo.com", TOKEN))
    informes.poner_automatico(True)
    informes.dar_de_baja()
    assert not llave_aparte.exists() and informes.alta() is None and informes.automatico() is False


# ── la Guía ──────────────────────────────────────────────────────────────────

def test_la_guia_enseña_el_texto_exacto_y_los_botones(servidor):
    from hub import web
    url, recibidos, _ = servidor
    cliente = TestClient(web.app)
    informe = informes.apuntar("web", de="pantalla")

    html = cliente.get("/guia").text
    assert 'id="informes-fallos"' in html and "Darse de alta" in html
    assert "Reportar" not in html, "sin alta no hay a dónde mandarlo"

    r = cliente.post("/informes-fallos/alta", data={"codigo": informes.hacer_codigo(url, TOKEN)},
                     headers=CASA, follow_redirects=False)
    assert r.status_code == 303 and "Dada%20de%20alta" in r.headers["location"]
    html = cliente.get("/guia").text
    assert "Reportar" in html and informe["id"] in html
    assert TOKEN not in html

    visto = informes.pendientes()[0]["visto"]
    r = cliente.post("/informes-fallos/enviar", data={"id": informe["id"], "visto": visto},
                     headers=CASA, follow_redirects=False)
    assert "Mandado" in r.headers["location"]
    assert len(recibidos) == 1


def test_el_automatico_se_enciende_desde_la_guia_y_sin_alta_no(servidor):
    from hub import web
    url, _, _ = servidor
    cliente = TestClient(web.app)
    r = cliente.post("/informes-fallos/automatico", data={"encendido": "si"}, headers=CASA, follow_redirects=False)
    assert "No%20se%20encendi" in r.headers["location"] and not informes.automatico()
    informes.dar_de_alta(informes.hacer_codigo(url, TOKEN))
    cliente.post("/informes-fallos/automatico", data={"encendido": "si"}, headers=CASA, follow_redirects=False)
    assert informes.automatico()


def test_lo_que_mandan_los_botones_exige_origin():
    from hub import web
    cliente = TestClient(web.app)
    for ruta in ("/informes-fallos/alta", "/informes-fallos/enviar", "/informes-fallos/descartar",
                 "/informes-fallos/automatico", "/informes-fallos/baja", "/salud/levantar"):
        r = cliente.post(ruta, headers={"origin": "https://sitio-malicioso.example"}, follow_redirects=False)
        assert r.status_code == 403, ruta


def test_la_llave_del_alta_esta_en_el_inventario_del_llavero(llave_aparte):
    from hub import llavero
    assert "hub-informes" in [l.nombre for l in llavero.declaradas()]
    informes.dar_de_alta(informes.hacer_codigo("https://informes.ejemplo.com", TOKEN))
    llave = next(l for l in llavero.declaradas() if l.nombre == "hub-informes")
    assert llave.puntero().startswith(str(llave_aparte))


def test_lo_pendiente_se_lee_como_json():
    informe = informes.apuntar("web")
    assert json.loads(informes.pendientes()[0]["texto"]) == informe
