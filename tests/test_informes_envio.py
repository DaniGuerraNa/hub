"""Mandar un informe de fallo: activarlo con un botón, exactamente lo que se ve, y un rechazo que no atasca (C-0510, C-0548, decisiones 476 y 495)."""

from __future__ import annotations

import json
import re
import stat
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from hub import config, informes

TOKEN = "t" * 40
CASA = {"origin": "http://127.0.0.1:8787"}


@pytest.fixture
def servidor(monkeypatch):
    """Un receptor de mentira, HTTP de verdad en loopback: da altas, las
    revoca y apunta lo que le llega. `informes.RECEPTOR` apunta a él."""
    recibidos: list[tuple[dict, bytes]] = []
    bajas: list[str] = []
    respuesta = {"codigo": 202, "alta": 201, "por_id": {}}

    class Manejador(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _contestar(self, codigo: int, cuerpo: bytes = b"{}") -> None:
            self.send_response(codigo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.end_headers()
            self.wfile.write(cuerpo)

        def do_POST(self):  # noqa: N802
            cuerpo = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if self.path == "/alta":
                if respuesta["alta"] != 201:
                    return self._contestar(respuesta["alta"])
                return self._contestar(201, json.dumps({"ok": True, "token": TOKEN}).encode())
            if self.path == "/baja":
                bajas.append(self.headers.get("Authorization", ""))
                return self._contestar(200)
            recibidos.append((dict(self.headers), cuerpo))
            codigo = respuesta["por_id"].get(json.loads(cuerpo).get("id"), respuesta["codigo"])
            self._contestar(codigo)

    http = ThreadingHTTPServer(("127.0.0.1", 0), Manejador)
    hilo = threading.Thread(target=http.serve_forever, daemon=True)
    hilo.start()
    url = f"http://127.0.0.1:{http.server_address[1]}"
    monkeypatch.setattr(informes, "RECEPTOR", url)
    yield url, recibidos, respuesta, bajas
    http.shutdown()


@pytest.fixture(autouse=True)
def llave_aparte(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_INFORMES_LLAVE", str(tmp_path / "secretos" / "hub-informes.env"))
    return tmp_path / "secretos" / "hub-informes.env"


def _alta_a(url: str) -> None:
    """Cambia a dónde apunta un alta ya hecha, como si el servidor se fuera."""
    ruta = config.HUB_HOME / "informes" / "alta.json"
    datos = json.loads(ruta.read_text())
    datos["url"] = url
    ruta.write_text(json.dumps(datos))


# ── activar ──────────────────────────────────────────────────────────────────

def test_activar_pide_el_alta_guarda_la_llave_fuera_con_600_y_enciende_el_envio(servidor, llave_aparte):
    url, _, _, _ = servidor
    assert informes.alta() is None and not informes.automatico()
    informes.activar()
    assert stat.S_IMODE(llave_aparte.stat().st_mode) == 0o600
    assert TOKEN in llave_aparte.read_text()
    alta = (config.HUB_HOME / "informes" / "alta.json").read_text()
    assert TOKEN not in alta and str(llave_aparte) in alta
    assert informes.alta()["url"] == url and informes.automatico() and informes.activo()


def test_activar_manda_tambien_lo_que_ya_estaba_apuntado(servidor):
    _, recibidos, _, _ = servidor
    informes.apuntar("web", de="pantalla")
    informes.activar()
    assert informes.enviar_pendientes() == 1 and len(recibidos) == 1


def test_activar_sin_red_lo_dice_en_llano_y_no_deja_nada_a_medias(monkeypatch, llave_aparte):
    monkeypatch.setattr(informes, "RECEPTOR", "http://127.0.0.1:1")
    with pytest.raises(informes.EnvioFallido, match="no se llega"):
        informes.activar()
    assert informes.alta() is None and not informes.automatico() and not llave_aparte.exists()


def test_si_el_servidor_no_admite_mas_altas_se_dice_que_pruebe_en_un_rato(servidor):
    _, _, respuesta, _ = servidor
    respuesta["alta"] = 429
    with pytest.raises(informes.EnvioFallido, match="prueba en un rato"):
        informes.activar()
    assert informes.alta() is None


def test_la_llave_solo_la_escribe_guardar_alta():
    """Un solo escritor de la llave (C-0548): si mañana cambia cómo se
    obtiene, se cambia en un sitio."""
    codigo = (config.RAIZ_REPO / "src" / "hub" / "informes.py").read_text(encoding="utf-8")
    assert codigo.count("os.O_CREAT") == 1
    escritor = re.search(r"^def _guardar_alta\(.*?(?=^def )", codigo, re.M | re.S).group(0)
    assert "os.O_CREAT" in escritor and '"alta.json"' in escritor


def test_la_direccion_del_receptor_se_escribe_en_un_solo_sitio():
    """`informes.RECEPTOR` y nada más: ni el código ni los documentos la
    repiten, para que cambiarla sea cambiar una línea (C-0548). Se saca del
    propio código para no escribirla aquí."""
    codigo = (config.RAIZ_REPO / "src" / "hub" / "informes.py").read_text(encoding="utf-8")
    direccion = re.search(r'"HUB_INFORMES_RECEPTOR", "(https://[^"]+)"', codigo).group(1)
    try:
        archivos = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                                  cwd=config.RAIZ_REPO, capture_output=True, text=True, timeout=20,
                                  check=True).stdout.split("\0")
    except (OSError, subprocess.SubprocessError):
        pytest.skip("sin git no se puede recorrer el repo")
    donde = []
    for relativa in filter(None, archivos):
        if relativa.startswith("cambios/"):   # las fichas cuentan lo que pasó, con sus nombres
            continue
        try:
            texto = (config.RAIZ_REPO / relativa).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        donde += [relativa] * texto.count(direccion)
    assert donde == ["src/hub/informes.py"]


# ── mandar ───────────────────────────────────────────────────────────────────

def test_sin_activar_no_se_manda_nada_y_el_automatico_no_se_enciende():
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido):
        informes.enviar(informe["id"])
    with pytest.raises(informes.EnvioFallido):
        informes.poner_automatico(True)
    assert informes.automatico() is False
    assert informes.enviar_pendientes() == 0


def test_reportar_manda_byte_a_byte_lo_que_se_ve(servidor):
    _, recibidos, _, _ = servidor
    informes.activar()
    informe = informes.apuntar("servicio", de="hub-canal", paso="parado", causa="servicio_parado")
    pendiente = informes.pendientes()[0]

    informes.enviar(informe["id"], visto=pendiente["visto"])

    [(cabeceras, cuerpo)] = recibidos
    assert cuerpo.decode("utf-8") == pendiente["texto"]
    assert cabeceras["Authorization"] == f"Bearer {TOKEN}"
    assert informes.pendientes() == [] and len(informes.enviados()) == 1


def test_si_lo_que_se_vio_cambio_no_se_manda(servidor):
    _, recibidos, _, _ = servidor
    informes.activar()
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido, match="cambió"):
        informes.enviar(informe["id"], visto="otra-cosa")
    assert recibidos == []


def test_un_alta_revocada_se_dice_en_llano(servidor):
    _, _, respuesta, _ = servidor
    informes.activar()
    respuesta["codigo"] = 401
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido, match="desactívalo y vuelve a activarlo"):
        informes.enviar(informe["id"])
    assert len(informes.pendientes()) == 1, "sigue esperando"


def test_un_informe_que_el_servidor_rechaza_se_aparta_y_no_atasca_a_los_demas(servidor):
    """Un 400 es de ese informe, no de la red: antes `enviar_pendientes` paraba
    en el primero y los de detrás no salían nunca (C-0548)."""
    _, recibidos, respuesta, _ = servidor
    informes.activar()
    malo = informes.apuntar("web", de="pantalla")
    informes.apuntar("web", de="api")
    respuesta["por_id"][malo["id"]] = 400
    assert informes.enviar_pendientes() == 1
    assert informes.pendientes() == [] and len(informes.enviados()) == 1
    assert (config.HUB_HOME / "informes" / "rechazados" / f"{malo['id']}.json").is_file()
    assert len(recibidos) == 2
    assert informes.enviar_pendientes() == 0 and len(recibidos) == 2, "lo apartado no se vuelve a mandar"


def test_reportar_uno_que_el_servidor_rechaza_lo_dice_y_lo_aparta(servidor):
    _, _, respuesta, _ = servidor
    informes.activar()
    respuesta["codigo"] = 400
    informe = informes.apuntar("web")
    with pytest.raises(informes.EnvioFallido, match="no lo admite"):
        informes.enviar(informe["id"])
    assert informes.pendientes() == []


def test_el_automatico_viene_apagado_y_activado_manda_los_pendientes(servidor):
    _, recibidos, _, _ = servidor
    informes.apuntar("web", de="pantalla")
    informes.apuntar("web", de="api")
    assert informes.automatico() is False and informes.enviar_pendientes() == 0
    informes.activar()
    assert informes.enviar_pendientes() == 2 and len(recibidos) == 2


def test_sin_red_el_automatico_para_y_los_deja_esperando(servidor):
    informes.activar()
    _alta_a("http://127.0.0.1:1")
    informes.apuntar("web")
    assert informes.enviar_pendientes() == 0
    assert len(informes.pendientes()) == 1


def test_desactivar_revoca_el_alta_borra_la_llave_y_apaga_el_envio(servidor, llave_aparte):
    _, _, _, bajas = servidor
    informes.activar()
    assert informes.dar_de_baja() is True
    assert bajas == [f"Bearer {TOKEN}"]
    assert not llave_aparte.exists() and informes.alta() is None and informes.automatico() is False


def test_desactivar_sin_red_se_desactiva_igual(servidor, llave_aparte):
    informes.activar()
    _alta_a("http://127.0.0.1:1")
    assert informes.dar_de_baja() is False
    assert not llave_aparte.exists() and informes.alta() is None and informes.automatico() is False


# ── la Guía ──────────────────────────────────────────────────────────────────

def test_la_guia_ofrece_activar_con_un_ejemplo_y_activado_deja_reportar(servidor):
    from hub import web
    _, recibidos, _, _ = servidor
    cliente = TestClient(web.app)
    informe = informes.apuntar("web", de="pantalla")

    html = cliente.get("/guia").text
    assert 'id="informes-fallos"' in html and "Activar el envío de fallos" in html
    assert "Un informe de ejemplo" in html and "&#34;clase&#34;" in html
    assert "Reportar" not in html, "sin activar no hay a dónde mandarlo"
    assert "hubinf1" not in html and "Código de alta" not in html

    r = cliente.post("/informes-fallos/activar", headers=CASA, follow_redirects=False)
    assert r.status_code == 303 and "Activado" in r.headers["location"]
    html = cliente.get("/guia").text
    assert "Activado: los fallos se mandan solos" in html and "Desactivar" in html
    assert "Activar el envío de fallos" not in html
    assert "Reportar" in html and informe["id"] in html
    assert TOKEN not in html

    visto = informes.pendientes()[0]["visto"]
    r = cliente.post("/informes-fallos/enviar", data={"id": informe["id"], "visto": visto},
                     headers=CASA, follow_redirects=False)
    assert "Mandado" in r.headers["location"]
    assert len(recibidos) == 1

    r = cliente.post("/informes-fallos/baja", headers=CASA, follow_redirects=False)
    assert "Desactivado" in r.headers["location"]
    assert "Activar el envío de fallos" in cliente.get("/guia").text


def test_si_activar_falla_la_guia_lo_dice_y_sigue_sin_activar(monkeypatch):
    from hub import web
    monkeypatch.setattr(informes, "RECEPTOR", "http://127.0.0.1:1")
    r = TestClient(web.app).post("/informes-fallos/activar", headers=CASA, follow_redirects=False)
    assert "No%20se%20activ" in r.headers["location"] and informes.alta() is None


def test_el_codigo_de_alta_ya_no_existe():
    from hub import web
    for nombre in ("leer_codigo", "hacer_codigo", "PREFIJO_CODIGO", "dar_de_alta", "AltaInvalida"):
        assert not hasattr(informes, nombre), nombre
    rutas = {getattr(r, "path", "") for r in web.app.routes}
    assert "/informes-fallos/alta" not in rutas and "/informes-fallos/activar" in rutas


def test_lo_que_mandan_los_botones_exige_origin():
    from hub import web
    cliente = TestClient(web.app)
    for ruta in ("/informes-fallos/activar", "/informes-fallos/enviar", "/informes-fallos/descartar",
                 "/informes-fallos/baja", "/salud/levantar"):
        r = cliente.post(ruta, headers={"origin": "https://sitio-malicioso.example"}, follow_redirects=False)
        assert r.status_code == 403, ruta


def test_la_llave_del_alta_esta_en_el_inventario_del_llavero(servidor, llave_aparte):
    from hub import llavero
    assert "hub-informes" in [l.nombre for l in llavero.declaradas()]
    informes.activar()
    llave = next(l for l in llavero.declaradas() if l.nombre == "hub-informes")
    assert llave.puntero().startswith(str(llave_aparte))


def test_lo_pendiente_se_lee_como_json():
    informe = informes.apuntar("web")
    assert json.loads(informes.pendientes()[0]["texto"]) == informe


def test_el_ejemplo_es_un_informe_limpio_y_no_se_apunta():
    from hub import informes_esquema as esquema
    datos = json.loads(informes.ejemplo())
    assert esquema.limpiar(datos) == datos
    assert informes.pendientes() == []


def test_si_el_ejemplo_no_se_puede_armar_la_guia_se_pinta_igual(monkeypatch):
    """Lo vio el revisor de C-0548: `ejemplo()` corre al pintar la Guía y,
    sin `try`, un fallo suyo daba un 500 en toda la pantalla."""
    from hub import api

    def revienta():
        raise OSError("sin disco")
    monkeypatch.setattr(informes, "ejemplo", revienta)
    assert api.informes_fallos()["ejemplo"] is None


def test_en_el_hub_que_los_recibe_la_guia_los_ensena_arriba_y_en_su_propia_tarjeta(monkeypatch):
    """En la línea gris del final no se veía (C-0559)."""
    from hub import extensiones, web
    monkeypatch.setattr(extensiones, "cargar", lambda: extensiones.Extensiones(
        enlaces=(("Ver los informes que han llegado", "/informes"),)))
    html = TestClient(web.app).get("/guia").text
    tarjeta = html.index('id="informes-recibidos"')
    assert tarjeta < html.index('id="informes-alta"')
    assert 'class="boton" href="/informes"' in html[tarjeta:html.index('id="informes-alta"')]


def test_en_el_hub_de_los_demas_no_hay_tarjeta_de_recibidos(monkeypatch):
    from hub import extensiones, web
    monkeypatch.setattr(extensiones, "cargar", lambda: extensiones.VACIAS)
    html = TestClient(web.app).get("/guia").text
    assert 'id="informes-recibidos"' not in html and 'href="/informes"' not in html
