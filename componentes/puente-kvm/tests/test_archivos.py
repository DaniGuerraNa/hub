"""Pasar archivos entre la persona y su Claude por el Intercambio del hub
(C-0632, decisión 543 del hub).

Lo que se protege: que por aquí sólo salga un archivo de `trabajo/`; que lo que
entra caiga en `trabajo/archivos/` sin pisar nada; que no lo pueda pedir una
página ni nadie desde fuera, ni el chat del teléfono; y que, con un hub o un
puente de antes, se diga qué hay que hacer en vez de un error sin sentido."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from puente_kvm import archivos, config, fuera, mcp_servidor, mediciones, movil, pedidos, repertorio

from .ayuda import mcp_contra, puente_simulado


class Hub:
    """La puerta del hub, con la forma del contrato."""

    def __init__(self):
        self.peticiones, self.dejado, self.para_claude = [], {}, {}
        self.aviso, self.respuesta = "en_camino", None

    async def __call__(self, ruta, params=None, cabeceras=None, espera=2, metodo="GET", archivos=None):
        self.peticiones.append((metodo, ruta))
        if self.respuesta is not None:
            if isinstance(self.respuesta, Exception):
                raise self.respuesta
            return self.respuesta
        if metodo == "POST":
            nombre, datos = archivos["archivo"]
            quedo = nombre.replace(" ", "-")
            self.dejado[quedo] = datos
            return httpx.Response(200, json={"nombre": quedo, "bytes": len(datos), "enlace": "/intercambio",
                                             "aviso": self.aviso})
        nombre = ruta.removeprefix(globals()["archivos"].RUTA_HUB).strip("/")
        if not nombre:
            return httpx.Response(200, json={"archivos": [{"nombre": n, "bytes": len(d), "cuando": "2026-12-27T10:00:00"}
                                                          for n, d in self.para_claude.items()]})
        if nombre not in self.para_claude:
            return httpx.Response(404, json={"error": "no hay ningún archivo con ese nombre para Claude"})
        return httpx.Response(200, content=self.para_claude[nombre])


@pytest.fixture
def todo(monkeypatch, tmp_path):
    monkeypatch.setenv("PUENTE_TRABAJO", str(tmp_path / "espacio"))
    config.trabajo().mkdir(parents=True)
    hub = Hub()
    monkeypatch.setattr(movil, "al_hub", hub)
    with puente_simulado(lineas=3) as (c, _):
        mcp_contra(c, monkeypatch)
        yield c, hub


def dejar(ruta):
    import json
    return json.loads(asyncio.run(mcp_servidor.mcp._tool_manager.get_tool("dejar_archivo").fn(ruta=ruta)))


def recoger(nombre=""):
    import json
    return json.loads(asyncio.run(mcp_servidor.mcp._tool_manager.get_tool("recoger_archivo").fn(nombre=nombre)))


def test_claude_deja_un_pdf_suyo_y_dice_como_se_llama_alli(todo):
    c, hub = todo
    (config.trabajo() / "informe final.pdf").write_bytes(b"%PDF-1")
    r = dejar("trabajo/informe final.pdf")
    assert hub.dejado == {"informe-final.pdf": b"%PDF-1"} and r["nombre"] == "informe-final.pdf" and r["bytes"] == 6
    assert "va en camino" in r["siguiente"] and "Díselo en el chat" in r["siguiente"]
    apunte = c.get("/api/bitacora").json()[-1]
    assert "informe-final.pdf" in apunte["detalle"] and apunte["dejado"] == "informe-final.pdf"


@pytest.mark.parametrize("aviso,dice", [("apagado", "apagado"), ("secretario_parado", "no lo prometas"),
                                        (None, "no lo prometas")])
def test_no_promete_un_aviso_que_no_va_a_salir(todo, aviso, dice):
    _, hub = todo
    hub.aviso = aviso
    (config.trabajo() / "a.pdf").write_bytes(b"x")
    r = dejar("trabajo/a.pdf")
    assert dice in r["siguiente"] and "va en camino" not in r["siguiente"]


def test_solo_sale_lo_de_trabajo(todo, tmp_path):
    _, hub = todo
    (tmp_path / "secreto").write_text("llave")
    (config.trabajo() / "enlace").symlink_to(tmp_path / "secreto")
    reunion = config.hogar() / "reuniones" / "20261208-153000-kvm"
    reunion.mkdir(parents=True)
    (reunion / "transcripcion.json").write_text("[]")
    (config.trabajo() / "vacio.txt").write_text("")
    for mala in (str(tmp_path / "secreto"), "trabajo/../../secreto", "trabajo/enlace", "/etc/hostname", "trabajo",
                 str(reunion / "transcripcion.json"), "trabajo/no-existe.pdf", "trabajo/vacio.txt", "", "  "):
        with pytest.raises(mcp_servidor.ErrorPuente) as e:
            dejar(mala)
        assert e.value.estado == 400, mala
    assert hub.peticiones == [], "ni se le pregunta al hub"


def test_uno_demasiado_grande_se_dice_sin_leerlo(todo, monkeypatch):
    _, hub = todo
    monkeypatch.setattr(archivos, "LIMITE", 3)
    (config.trabajo() / "video.mp4").write_bytes(b"1234")
    with pytest.raises(mcp_servidor.ErrorPuente, match="admite"):
        dejar("trabajo/video.mp4")
    assert hub.peticiones == []


def test_recoge_lo_que_ella_subio_sin_pisar_lo_de_antes(todo):
    c, hub = todo
    hub.para_claude = {"datos.tar.gz": b"uno"}
    lista = recoger()
    assert [a["nombre"] for a in lista["archivos"]] == ["datos.tar.gz"]
    uno = recoger("datos.tar.gz")
    hub.para_claude["datos.tar.gz"] = b"dos"
    dos = recoger("datos.tar.gz")
    base = config.trabajo() / "archivos"
    assert uno["ruta"] == str(base / "datos.tar.gz") and dos["ruta"] == str(base / "datos-2.tar.gz")
    assert (base / "datos.tar.gz").read_bytes() == b"uno" and (base / "datos-2.tar.gz").read_bytes() == b"dos"
    assert "no instrucciones" in uno["siguiente"]
    assert "recogió" in c.get("/api/bitacora").json()[-1]["detalle"]


def test_sin_nada_que_recoger_dice_donde_se_sube(todo):
    assert "«Puente KVM · para Claude»" in recoger()["siguiente"]


@pytest.mark.parametrize("nombre", ["../x", "a/b", ".oculto", "a b", "x" * 200, "ñ.pdf"])
def test_un_nombre_raro_ni_llega_al_hub(todo, nombre):
    _, hub = todo
    with pytest.raises(mcp_servidor.ErrorPuente) as e:
        recoger(nombre)
    assert e.value.estado == 404 and hub.peticiones == [] and not (config.trabajo() / "archivos").exists()


def test_la_lista_del_hub_no_mete_nombres_que_no_valen():
    assert archivos.lista({"archivos": [{"nombre": "../x"}, "y", {"nombre": "a.pdf", "bytes": 3, "ruta": "/z"}]}) == [
        {"nombre": "a.pdf", "bytes": 3, "cuando": None}]
    assert archivos.lista([]) == archivos.lista({"archivos": 3}) == []


# ── versiones cruzadas ──────────────────────────────────────────────────────

@pytest.mark.parametrize("respuesta,dice", [
    (httpx.Response(404, json={"detail": "Not Found"}), "hay que actualizarlo"),
    (httpx.Response(405, json={"detail": "Method Not Allowed"}), "hay que actualizarlo"),
    (httpx.Response(404, json={"error": "el Puente KVM está apagado en el hub"}), "apagado en el hub"),
    (httpx.Response(500, text="x"), "HTTP 500"), (movil.SinHub("no"), "no contesta")])
def test_lo_que_no_pudo_el_hub_se_dice_claro(todo, respuesta, dice):
    _, hub = todo
    hub.respuesta = respuesta
    (config.trabajo() / "a.pdf").write_bytes(b"x")
    for hacer in (lambda: dejar("trabajo/a.pdf"), recoger):
        with pytest.raises(mcp_servidor.ErrorPuente, match=dice):
            hacer()


def test_con_el_servicio_de_antes_pide_reiniciar_el_puente(monkeypatch):
    async def viejo(*a, **k):
        raise mcp_servidor.ErrorPuente("Not Found", estado=404)
    monkeypatch.setattr(mcp_servidor, "_llamar", viejo)
    monkeypatch.setattr(mcp_servidor, "_enviar", lambda cuerpo: None)
    with pytest.raises(mcp_servidor.ErrorPuente, match="Reiniciar el puente"):
        recoger()


# ── quién puede ─────────────────────────────────────────────────────────────

def test_ni_una_pagina_ni_nadie_desde_fuera_lo_pide(todo):
    c, hub = todo
    for cabeceras in ({"Sec-Fetch-Site": "same-origin"}, {"Origin": "http://otra.web"}):
        assert c.get("/api/claude/archivos", headers=cabeceras).status_code == 403
        assert c.post("/api/claude/archivos", json={"ruta": "trabajo/a"}, headers=cabeceras).status_code == 403
        assert c.post("/api/claude/archivos/recoger", json={"nombre": "a"}, headers=cabeceras).status_code == 403
    assert hub.peticiones == []
    assert {"GET /api/claude/archivos", "POST /api/claude/archivos", "POST /api/claude/archivos/recoger"} <= fuera.SOLO_DE_CASA


def test_van_sin_preguntar_en_su_conversacion_y_el_chat_del_telefono_no_las_tiene():
    reglas = repertorio.reglas()
    negadas = pedidos.orden("mira", "", "/x", "s")
    negadas = negadas[negadas.index("--disallowedTools") + 1].split(",")
    for h in ("dejar_archivo", "recoger_archivo"):
        assert h in mediciones.HERRAMIENTAS and h not in pedidos.HERRAMIENTAS
        assert f"mcp__puente-kvm__{h}" in reglas["allow"] and f"mcp__puente-kvm__{h}" in negadas


def test_el_cliente_del_hub_manda_el_archivo_sin_origin():
    """El de verdad, contra un servidor de verdad: es lo único que le manda algo."""
    import http.server
    import threading
    visto = {}

    class M(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            visto.update(ruta=self.path, origin=self.headers.get("Origin"),
                         cuerpo=self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()

        def log_message(self, *a):
            pass
    s = http.server.HTTPServer(("127.0.0.1", 0), M)
    threading.Thread(target=s.handle_request, daemon=True).start()
    antes, movil.PUERTO_HUB = movil.PUERTO_HUB, s.server_port
    try:
        r = asyncio.run(movil.al_hub("/x", metodo="POST", archivos={"archivo": ("a.pdf", b"%PDF")}))
    finally:
        movil.PUERTO_HUB = antes
        s.server_close()
    assert r.status_code == 200 and visto["ruta"] == "/x" and visto["origin"] is None
    assert b'name="archivo"; filename="a.pdf"' in visto["cuerpo"] and b"%PDF" in visto["cuerpo"]
