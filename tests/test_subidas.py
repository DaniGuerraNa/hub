"""Una subida que no cabe no se carga entera en memoria (C-0637).

Con un tope de memoria por servicio, leer 600 MB para decir «el límite son 64»
tumbaba la web, y con ella las terminales abiertas. Starlette ya deja en disco
lo que pasa de 1 MB: lo que llenaba la memoria era leerlo de vuelta.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from pathlib import Path

import pytest
from fastapi import UploadFile
from fastapi.testclient import TestClient

from hub import config, intercambio, transcribir, web

ORIGEN = {"Origin": "http://127.0.0.1:8787"}
MB = 1024 * 1024


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "HUB_HOME", tmp_path)
    return TestClient(web.app, base_url="http://127.0.0.1:8787", headers=ORIGEN)


def _rutas_con_archivo() -> set[str]:
    """Las que declaran un `UploadFile`, según FastAPI y no según una lista."""
    return {r.path for r in web.app.routes
            for c in getattr(getattr(r, "dependant", None), "body_params", [])
            if "UploadFile" in str(getattr(c.field_info, "annotation", ""))}


def test_toda_ruta_que_recibe_un_archivo_tiene_su_tope_o_dice_por_que_no():
    """Una ruta nueva sin declarar aquí pone esto en rojo."""
    rutas = _rutas_con_archivo()
    assert len(rutas) >= 8, rutas
    sin_tope = {r for r in rutas if web._tope_de(r) is None}
    assert sin_tope == {
        "/intercambio/subir", "/archivos/subir",   # varios a la vez: el que no cabe no impide los demás (C-0385)
        "/api/voz",                                # un dictado que se pasa se guarda antes de rechazarlo (C-0621)
    }


def test_ninguna_ruta_lee_un_archivo_sin_decir_cuanto():
    texto = Path(web.__file__).read_text(encoding="utf-8")
    assert not re.findall(r".*\b(?:archivo|audio|uno)(?:\.file)?\.read\(\).*", texto)


# ── la que lleva un solo archivo se corta antes de recibirlo ─────────────────

def _pedir(ruta: str, trozos: list[bytes], declarado: int | None):
    """La petición por el protocolo, para poder mentir en `Content-Length` y
    contar lo que se llegó a recibir. Devuelve (estado, cuerpo, trozos leídos)."""
    leidos, enviado = [], []

    async def recibir():
        if len(leidos) == len(trozos):
            return {"type": "http.disconnect"}
        leidos.append(1)
        return {"type": "http.request", "body": trozos[len(leidos) - 1], "more_body": len(leidos) < len(trozos)}

    async def enviar(m):
        enviado.append(m)

    cabeceras = [(b"host", b"127.0.0.1:8787"), (b"origin", b"http://127.0.0.1:8787"),
                 (b"content-type", b"multipart/form-data; boundary=x")]
    if declarado is not None:
        cabeceras.append((b"content-length", str(declarado).encode()))
    asyncio.run(web.app({"type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1", "method": "POST",
                         "scheme": "http", "path": ruta, "raw_path": ruta.encode(), "query_string": b"",
                         "root_path": "", "headers": cabeceras, "client": ("127.0.0.1", 5000),
                         "server": ("127.0.0.1", 8787)}, recibir, enviar))
    [estado] = [m["status"] for m in enviado if m["type"] == "http.response.start"]
    return estado, json.loads(b"".join(m.get("body", b"") for m in enviado)), len(leidos)


UNO_SOLO = [
    ("/api/terminal/adjuntar", 400, "el límite son 64,0 MB"),
    ("/api/secretario/adjuntar", 400, "pasa del límite de 64,0 MB"),
    ("/api/intercambio/puente", 413, "pasa del límite de 64,0 MB"),
    ("/api/intercambio/puente/para-claude", 413, "pasa del límite de 64,0 MB"),
    ("/orquestador/audio", 200, "el audio es demasiado largo para una instrucción"),
    ("/api/voz/banco", 200, "el audio es demasiado largo para una frase"),
]


@pytest.mark.parametrize("ruta,estado,dice", UNO_SOLO)
def test_si_ya_dice_que_no_cabe_no_se_recibe_ni_un_trozo(cliente, ruta, estado, dice):
    dio, cuerpo, leidos = _pedir(ruta, [b"x" * MB] * 3, declarado=600 * MB)
    assert dio == estado and dice in cuerpo["error"] and leidos == 0


@pytest.mark.parametrize("ruta,estado,dice", UNO_SOLO)
@pytest.mark.parametrize("declarado", [None, 10], ids=["sin-decirlo", "mintiendo"])
def test_si_no_lo_dice_o_miente_se_corta_al_pasar_del_tope(cliente, ruta, estado, dice, declarado):
    cabecera = b'--x\r\nContent-Disposition: form-data; name="nada"; filename="a.bin"\r\n\r\n'
    dio, cuerpo, leidos = _pedir(ruta, [cabecera] + [b"x" * (4 * MB)] * 150, declarado)
    assert dio == estado and dice in cuerpo["error"]
    assert leidos <= 64 / 4 + 3, "siguió recibiendo después del tope"


def test_lo_que_cabe_justo_entra(cliente, monkeypatch):
    """El formulario pesa algo más que el archivo: eso no cuenta como pasarse."""
    monkeypatch.setattr(intercambio, "LIMITE", 5)
    r = cliente.post("/api/terminal/adjuntar", files={"archivo": ("a.txt", b"12345")})
    assert r.json()["ok"], r.text
    r = cliente.post("/api/terminal/adjuntar", files={"archivo": ("a.txt", b"123456")})
    assert r.status_code == 400 and r.json()["error"] == "son 6 B y el límite son 5 B"


# ── las que llevan varios, y el dictado: a trozos o ni se leen ───────────────

@pytest.fixture
def lecturas(monkeypatch):
    """Cuánto se le pide a cada archivo subido, que a -1 es «todo»."""
    pedidas = []
    original = UploadFile.__init__

    def espiado(self, file, **kw):
        leer = file.read
        file.read = lambda n=-1: pedidas.append(n) or leer(n)
        original(self, file, **kw)

    import starlette.datastructures
    monkeypatch.setattr(starlette.datastructures.UploadFile, "__init__", espiado)
    return pedidas


def test_en_el_intercambio_el_que_no_cabe_ni_se_lee(cliente, lecturas, monkeypatch):
    monkeypatch.setattr(intercambio, "LIMITE", 4)
    r = cliente.post("/intercambio/subir", follow_redirects=False, files=[
        ("archivo", ("grande.bin", b"0123456789")), ("archivo", ("bueno.txt", b"1"))])
    assert r.status_code == 303 and "hecho=1" in r.headers["location"]
    assert lecturas == [5], "sólo el que cabía, y sin pedirle más de lo que cabe"


def test_un_dictado_que_se_pasa_se_guarda_sin_cargarlo_entero(cliente, lecturas, monkeypatch, tmp_path):
    monkeypatch.setattr(transcribir, "LIMITE_DICTADO", 3)
    audio = b"larguisimo" * 300_000   # 3 MB: por encima de lo que Starlette deja en memoria
    r = cliente.post("/api/voz", files={"audio": ("a.webm", audio)}).json()
    [guardado] = (tmp_path / "voz").glob("*.webm")
    assert r["ok"] is False and str(guardado) in r["error"] and guardado.read_bytes() == audio
    assert lecturas and all(0 < n <= MB for n in lecturas), lecturas


# ── dónde espera lo que se está recibiendo ───────────────────────────────────

@pytest.mark.parametrize("ruta,campo", [("/intercambio/subir", "archivo"), ("/tablero/idea", "archivos"), ("/api/voz", "audio")])
def test_lo_que_se_recibe_va_al_disco_del_hub_y_no_a_tmp(cliente, monkeypatch, tmp_path, ruta, campo):
    """🔴 En Ubuntu desde la 24.10, `/tmp` es memoria, y cuenta para el tope del
    servicio: recibir 400 MB tumbaba la web igual que leerlos. Se mira el
    descriptor de verdad, que es lo que cambiaría si Starlette cambiara."""
    donde = []
    original = UploadFile.__init__
    import starlette.datastructures

    def espiado(self, file, **kw):
        rodar = file.rollover
        file.rollover = lambda: (rodar(), donde.append(os.readlink(f"/proc/self/fd/{file._file.fileno()}")))
        original(self, file, **kw)

    monkeypatch.setattr(starlette.datastructures.UploadFile, "__init__", espiado)
    cliente.post(ruta, files={campo: ("a.bin", b"x" * (3 * MB))}, data={"texto": "una"}, follow_redirects=False)
    assert donde and all(d.startswith(f"{tmp_path}/recibiendo/") for d in donde), donde
    assert list((tmp_path / "recibiendo").iterdir()) == [], "sin nombre: no deja nada que limpiar"


def test_los_demas_temporales_del_hub_siguen_donde_siempre():
    """Sólo las subidas: cambiar `tempfile.tempdir` movería también los que
    tienen nombre, y ésos se quedan si el proceso muere."""
    import tempfile
    assert tempfile.tempdir is None or not tempfile.tempdir.endswith("recibiendo")
    with tempfile.SpooledTemporaryFile(max_size=1) as f:
        f.write(b"xx")
        assert "recibiendo" not in os.readlink(f"/proc/self/fd/{f.fileno()}")


@pytest.mark.parametrize("donde", ["templates/trabajo.html", "static/chat-secretario.js"])
def test_la_pagina_y_el_hub_tienen_el_mismo_limite(donde):
    """La página lo mira antes de mandar nada, con su copia del número."""
    texto = (Path(web.__file__).parent / donde).read_text(encoding="utf-8")
    [mb] = re.findall(r"const LIMITE_SUBIDA = (\d+) \* 1024 \* 1024;", texto)
    assert int(mb) * MB == intercambio.LIMITE
