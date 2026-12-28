"""Archivos entre la persona y el Claude del Puente KVM, por el Intercambio
(C-0632, decisión 543).

Lo que se protege: que el Claude del puente sólo deje en su carpeta y sólo vea
lo que se subió para él; que por esa puerta no entre una página ni nadie de
fuera; que el aviso salga una vez, sin decir qué archivo es, también si el
puente se cayó después; y que, apagado, no suelte después lo atrasado."""
from __future__ import annotations

import os
import time

import pytest
from fastapi.testclient import TestClient

from hub import api, avisos as avisos_hub, db, intercambio, opcionales, web
from hub.secretario import disparadores, memoria

from test_puente_avisos import _mandados
from test_secretario_push import aparato, servicio_push  # noqa: F401 — el doble de Web Push

ORIGEN = {"origin": "http://127.0.0.1:8787"}
RUTA = "/api/intercambio/puente"


@pytest.fixture
def con():
    c = memoria.conectar()
    yield c
    c.close()


@pytest.fixture
def encendido():
    opcionales.poner("puente-kvm", True)


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    return TestClient(web.app, follow_redirects=False)


def _de_claude(nombre="informe.pdf", datos=b"%PDF-1", hace=0.0):
    ruta = intercambio.guardar(nombre, datos, intercambio.PUENTE_DE_CLAUDE)
    if hace:
        os.utime(ruta, (time.time() - hace,) * 2)
    return ruta


def _vuelta(con):
    """La vuelta del secretario un poco después: lo recién escrito espera a la siguiente."""
    return disparadores.por_archivo_del_puente(con, ahora=time.time() + disparadores.RECIEN_S + 1)


# ── la puerta ───────────────────────────────────────────────────────────────

def test_lo_que_deja_claude_cae_en_su_carpeta_sin_pisar_lo_de_antes(cliente, encendido):
    uno = cliente.post(RUTA, files={"archivo": ("informe final.pdf", b"%PDF-1")})
    dos = cliente.post(RUTA, files={"archivo": ("informe final.pdf", b"%PDF-2")})
    assert uno.status_code == dos.status_code == 200
    assert uno.json()["nombre"] == "informe-final.pdf" and dos.json()["nombre"] == "informe-final-2.pdf"
    assert uno.json()["bytes"] == 6 and uno.json()["enlace"] == "/intercambio"
    base = intercambio.carpeta() / "_puente" / "de-claude"
    assert (base / "informe-final.pdf").read_bytes() == b"%PDF-1"
    assert (base / "informe-final-2.pdf").read_bytes() == b"%PDF-2"


def test_un_nombre_con_rutas_no_sale_de_la_carpeta(cliente, encendido):
    r = cliente.post(RUTA, files={"archivo": ("../../../.ssh/authorized_keys", b"x")})
    assert r.json()["nombre"] == "authorized_keys"
    assert [a["subcarpeta"] for a in intercambio.listar()] == ["_puente/de-claude"]


def test_vacio_o_demasiado_grande_se_dice_y_no_se_guarda(cliente, encendido, monkeypatch):
    assert cliente.post(RUTA, files={"archivo": ("a.pdf", b"")}).status_code == 400
    monkeypatch.setattr(intercambio, "LIMITE", 4)
    r = cliente.post(RUTA, files={"archivo": ("a.pdf", b"12345")})
    assert r.status_code == 413 and "límite" in r.json()["error"]
    assert intercambio.listar() == []


def test_lo_que_sube_la_persona_para_claude_lo_ve_y_lo_baja_y_nada_mas(cliente, encendido):
    r = cliente.post("/intercambio/subir", data={"destino": "_puente"}, headers=ORIGEN,
                     files={"archivo": ("datos.xlsx", b"PK-datos")})
    assert r.status_code == 303
    intercambio.guardar("privado.txt", b"no es para el", "")
    _de_claude()
    lista = cliente.get(RUTA).json()["archivos"]
    assert [(a["nombre"], a["bytes"]) for a in lista] == [("datos.xlsx", 8)]
    assert set(lista[0]) == {"nombre", "bytes", "cuando"}, "sin rutas del disco"
    assert cliente.get(f"{RUTA}/datos.xlsx").content == b"PK-datos"
    for otro in ("privado.txt", "informe.pdf", "..%2F..%2Fprivado.txt", "..%2Fde-claude%2Finforme.pdf", ".."):
        assert cliente.get(f"{RUTA}/{otro}").status_code == 404, otro


def test_el_puente_ve_lo_que_dejo_claude_y_sube_para_el_sin_mezclarlos(cliente, encendido):
    """Decisión 544: la pantalla del puente baja de las dos y sube sólo a la suya."""
    _de_claude()
    r = cliente.post(f"{RUTA}/para-claude", files={"archivo": ("del mac.xlsx", b"PK")})
    assert r.json() == {"nombre": "del-mac.xlsx", "bytes": 2}, "sin «aviso»: no hay a quién avisar"
    d = cliente.get(RUTA).json()
    assert [a["nombre"] for a in d["de_claude"]] == ["informe.pdf"] and [a["nombre"] for a in d["archivos"]] == ["del-mac.xlsx"]
    assert cliente.get(f"{RUTA}/de-claude/informe.pdf").content == b"%PDF-1"
    assert cliente.get(f"{RUTA}/para-claude/del-mac.xlsx").content == b"PK"
    for otro in ("para-claude/informe.pdf", "de-claude/del-mac.xlsx", "otra/informe.pdf", "_puente/informe.pdf",
                 "de-claude/..%2Fpara-claude%2Fdel-mac.xlsx"):
        assert cliente.get(f"{RUTA}/{otro}").status_code == 404, otro
    assert cliente.post(f"{RUTA}/de-claude", files={"archivo": ("a", b"x")}).status_code == 405


def test_uno_de_nombre_largo_subido_dos_veces_tambien_se_recoge(cliente, encendido):
    for datos in (b"uno", b"dos"):
        intercambio.guardar("a" * 116 + ".pdf", datos, intercambio.PUENTE_PARA_CLAUDE)
    assert sorted(cliente.get(f"{RUTA}/{a['nombre']}").content for a in cliente.get(RUTA).json()["archivos"]) == [b"dos", b"uno"]


def test_un_enlace_que_apunta_fuera_no_se_baja(cliente, encendido, tmp_path):
    (tmp_path / "secreto").write_text("llave")
    base = intercambio.carpeta() / "_puente" / "para-claude"
    base.mkdir(parents=True)
    (base / "enlace").symlink_to(tmp_path / "secreto")
    assert cliente.get(RUTA).json()["archivos"] == []
    assert cliente.get(f"{RUTA}/enlace").status_code == 404


@pytest.mark.parametrize("cabeceras", [ORIGEN, {"sec-fetch-site": "cross-site"}, {"host": "hub.ejemplo.ts.net"}])
def test_ni_una_pagina_ni_nadie_de_fuera_pasa_por_esa_puerta(cliente, encendido, monkeypatch, cabeceras):
    monkeypatch.setattr(web, "_ip", lambda r: "127.0.0.1")
    intercambio.guardar("a.pdf", b"x", intercambio.PUENTE_PARA_CLAUDE)
    for hacer in (lambda: cliente.get(RUTA, headers=cabeceras), lambda: cliente.get(f"{RUTA}/a.pdf", headers=cabeceras),
                  lambda: cliente.get(f"{RUTA}/para-claude/a.pdf", headers=cabeceras),
                  lambda: cliente.post(RUTA, headers=cabeceras, files={"archivo": ("b.pdf", b"x")}),
                  lambda: cliente.post(f"{RUTA}/para-claude", headers=cabeceras, files={"archivo": ("b.pdf", b"x")})):
        assert hacer().status_code in (400, 403)
    assert [a["archivo"] for a in intercambio.listar()] == ["a.pdf"]


def test_apagada_la_herramienta_no_hay_puerta_ni_destino(cliente):
    assert cliente.get(RUTA).status_code == 404
    assert cliente.get(f"{RUTA}/a.pdf").status_code == 404
    assert cliente.get(f"{RUTA}/de-claude/a.pdf").status_code == 404
    for ruta in (RUTA, f"{RUTA}/para-claude"):
        r = cliente.post(ruta, files={"archivo": ("a.pdf", b"x")})
        assert r.status_code == 404 and "apagado" in r.json()["error"]
    con = web.conexion()
    assert "_puente" not in {d["valor"] for d in api.destinos_intercambio(con)}
    assert intercambio.destino(con, "_puente") == ""


def test_el_intercambio_los_agrupa_en_puente_kvm_y_ofrece_subir_para_claude(cliente, encendido):
    _de_claude()
    intercambio.guardar("datos.xlsx", b"x", intercambio.PUENTE_PARA_CLAUDE)
    con = web.conexion()
    grupo = next(g for g in api.intercambio(con)["grupos"] if g["titulo"] == "Puente KVM")
    assert {s["titulo"]: [a["archivo"] for a in s["archivos"]] for s in grupo["secciones"]} == {
        "De Claude": ["informe.pdf"], "Para Claude": ["datos.xlsx"]}
    pagina = cliente.get("/intercambio").text
    assert '<option value="_puente">Puente KVM · para Claude</option>' in pagina
    assert "/intercambio/bajar/_puente/de-claude/informe.pdf" in pagina
    assert cliente.get("/intercambio/bajar/_puente/de-claude/informe.pdf").content == b"%PDF-1"


# ── el aviso ────────────────────────────────────────────────────────────────

def test_el_primer_archivo_avisa_una_vez_sin_encender_nada_y_sin_decir_cual(con, encendido, aparato, servicio_push):  # noqa: F811
    assert _vuelta(con) == 0, "sin archivos no hay aviso"
    _de_claude("contrato-de-ana.pdf")
    assert _vuelta(con) == 1
    assert _vuelta(con) == 0
    aviso, = _mandados(servicio_push, aparato)
    assert aviso["title"] == "Puente KVM" and aviso["body"] == "Claude te dejó un archivo en el Intercambio."
    assert "ana" not in str(aviso).lower() and aviso["navigate"].endswith("/intercambio")


def test_varios_seguidos_salen_juntos_y_uno_con_el_mismo_nombre_vuelve_a_avisar(con, encendido, aparato, servicio_push):  # noqa: F811
    a = _de_claude("a.pdf")
    _de_claude("b.pdf")
    _vuelta(con)
    a.unlink()
    _vuelta(con)
    os.utime(_de_claude("a.pdf"), (time.time() + 1,) * 2)
    _vuelta(con)
    assert [x["body"] for x in _mandados(servicio_push, aparato)] == [
        "Claude te dejó 2 archivos en el Intercambio.", "Claude te dejó un archivo en el Intercambio."]


def test_sin_canal_reintenta_y_luego_sale_una_sola_vez(con, encendido, aparato, servicio_push):  # noqa: F811
    _de_claude()
    servicio_push["respuesta"] = 500
    assert _vuelta(con) == 0
    servicio_push["respuesta"] = 201
    servicio_push["envios"].clear()
    assert _vuelta(con) == 1 and _vuelta(con) == 0
    assert len(servicio_push["envios"]) == 1


def test_apagarlo_lo_calla_y_encenderlo_no_suelta_lo_atrasado(con, encendido, aparato, servicio_push):  # noqa: F811
    disparadores.poner_de_puente("archivo", False)
    assert "archivo" not in disparadores.de_puente() and "(apagado)" in disparadores.lista()[0]["frase"]
    _de_claude("a.pdf")
    assert _vuelta(con) == 0
    disparadores.poner_de_puente("archivo", True)
    assert disparadores.lista() == [] and "archivo" in disparadores.de_puente()
    assert _vuelta(con) == 0 and servicio_push["envios"] == []
    _de_claude("b.pdf")
    assert _vuelta(con) == 1


def test_uno_a_medio_escribir_espera_y_avisa_una_sola_vez(con, encendido, aparato, servicio_push):  # noqa: F811
    ruta = _de_claude()
    assert disparadores.por_archivo_del_puente(con) == 0 and not memoria.leer(con, "puente:archivos")
    ruta.write_bytes(b"%PDF-1 entero")
    assert _vuelta(con) == 1 and _vuelta(con) == 0 and len(servicio_push["envios"]) == 1


def test_lo_que_lleva_mas_de_un_dia_ya_no_avisa(con, encendido, aparato, servicio_push):  # noqa: F811
    _de_claude(hace=disparadores.ARCHIVO_VIEJO_S + 60)
    assert _vuelta(con) == 0 and servicio_push["envios"] == []


def test_con_la_herramienta_apagada_no_mira_ni_avisa(con, aparato, servicio_push):  # noqa: F811
    _de_claude()
    assert _vuelta(con) == 0 and servicio_push["envios"] == []


def test_que_venga_encendido_no_hace_preguntarle_al_puente(con, encendido):
    preguntas = []
    assert disparadores.por_puente(con, preguntar=lambda n: preguntas.append(n) or {"vivo": False}) == 0
    assert preguntas == []


def test_apagar_el_del_archivo_no_toca_los_otros(encendido):
    disparadores.poner_de_puente("teams", True, pausa=7)
    disparadores.poner_de_puente("archivo", False)
    disparadores.poner_de_puente("archivo", False)
    assert disparadores.de_puente() == {"teams": {"pausa": 7}} and len(disparadores.lista()) == 2
    disparadores.poner_de_puente("archivo", True)
    assert disparadores.de_puente() == {"archivo": {}, "teams": {"pausa": 7}}


def test_a_claude_se_le_dice_si_el_aviso_va_a_salir(cliente, encendido, con, monkeypatch):
    def dejar():
        return cliente.post(RUTA, files={"archivo": ("a.pdf", b"x")}).json()["aviso"]
    monkeypatch.setattr(avisos_hub, "secretario_late", lambda: True)
    assert dejar() == "en_camino"
    memoria.poner(con, "avisos_error", "ningún aparato tiene los avisos activados")
    assert dejar() == "sin_canal"
    memoria.poner(con, "avisos_error", None)
    monkeypatch.setattr(avisos_hub, "secretario_late", lambda: False)
    assert dejar() == "secretario_parado"
    disparadores.poner_de_puente("archivo", False)
    assert dejar() == "apagado"


def test_se_apaga_y_se_enciende_en_la_pantalla_del_puente(cliente, encendido, monkeypatch):
    from hub import puente
    monkeypatch.setattr(puente, "estado", lambda *a, **k: puente._sin_estado("de prueba"))
    assert "Claude te dejó un archivo: encendido" in cliente.get("/puente").text
    cliente.post("/puente/avisos", data={"clase": "archivo", "encendido": "no"}, headers=ORIGEN)
    assert "Claude te dejó un archivo: apagado" in cliente.get("/puente").text
    cliente.post("/puente/avisos", data={"clase": "archivo", "encendido": "si"}, headers=ORIGEN)
    assert "Claude te dejó un archivo: encendido" in cliente.get("/puente").text
