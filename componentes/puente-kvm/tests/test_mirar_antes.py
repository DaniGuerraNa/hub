"""Mirar antes de teclear: lo exige el puente, no sólo la regla (C-0533 del hub).

El 1-dic, en un Mac de verdad, Claude encadenó clic, Cmd+F, Cmd+A y un patrón
sin mirar; el buscador no se abrió, Cmd+A seleccionó el archivo entero y el
patrón lo sustituyó, y el editor guardó solo. Aquí, ese mismo encadenado se
para en el Cmd+A, y con una mirada entre medias pasa.
"""

import asyncio
import time

import pytest

from puente_kvm import foco, mcp_servidor

from .ayuda import PERSONA, mcp_contra, puente_simulado


@pytest.fixture
def entorno():
    with puente_simulado(lineas=3) as (c, sim):
        assert c.post("/api/control", json={"accion": "dar"}, headers=PERSONA).status_code == 200
        yield c, sim


def mirar(c) -> None:
    assert c.get("/api/pantalla.png").status_code == 200


def test_el_encadenado_del_incidente_se_para_en_el_cmd_a_y_el_archivo_queda(entorno):
    c, sim = entorno
    antes = list(sim.editor.lineas)
    mirar(c)
    assert c.post("/api/clic", json={"x": 700, "y": 400}).status_code == 200
    assert c.post("/api/atajo", json={"atajo": "cmd+f"}).status_code == 200  # no pide mirar
    r = c.post("/api/atajo", json={"atajo": "cmd+a"})
    assert r.status_code == 428 and "mira la pantalla" in r.json()["detail"]
    assert "cmd+f" in r.json()["detail"]
    r = c.post("/api/teclear", json={"texto": "\\\\"})
    assert r.status_code == 428
    assert sim.editor.lineas == antes


def test_con_una_mirada_tras_el_cmd_f_se_puede_seleccionar_y_teclear(entorno):
    c, sim = entorno
    mirar(c)
    assert c.post("/api/atajo", json={"atajo": "cmd+f"}).status_code == 200
    mirar(c)
    assert c.post("/api/atajo", json={"atajo": "cmd+a"}).status_code == 200
    # Cmd+A no mueve el foco: el patrón va sin otra mirada.
    assert c.post("/api/teclear", json={"texto": "abc"}).status_code == 200


def test_por_las_herramientas_de_claude_el_rechazo_dice_que_mire_y_mirando_sigue(entorno, monkeypatch):
    c, sim = entorno
    mcp_contra(c, monkeypatch)
    asyncio.run(mcp_servidor.ver_pantalla())
    asyncio.run(mcp_servidor.clic(700, 400))
    with pytest.raises(mcp_servidor.ErrorPuente) as e:
        asyncio.run(mcp_servidor.teclear("x"))
    assert "ver_pantalla" in str(e.value) and mcp_servidor.clase_de_error(e.value) == "sin_mirar"
    asyncio.run(mcp_servidor.ver_pantalla(x=0, y=0, ancho=400, alto=300))  # basta una zona
    assert asyncio.run(mcp_servidor.teclear("x"))["pulsaciones"] >= 1


def test_al_dar_el_control_y_al_volver_a_darlo_hay_que_mirar(entorno):
    c, _ = entorno
    r = c.post("/api/teclear", json={"texto": "x"})
    assert r.status_code == 428 and "te dieron el control" in r.json()["detail"]
    mirar(c)
    assert c.post("/api/teclear", json={"texto": "x"}).status_code == 200
    # La persona lo retoma (puede usar el Mac) y se lo vuelve a dar.
    c.post("/api/control", json={"accion": "retomar"}, headers=PERSONA)
    c.post("/api/control", json={"accion": "dar"}, headers=PERSONA)
    assert c.post("/api/teclear", json={"texto": "x"}).status_code == 428


def test_un_enter_o_un_tab_dentro_de_lo_tecleado_pide_mirar_otra_vez(entorno):
    c, _ = entorno
    mirar(c)
    assert c.post("/api/teclear", json={"texto": "120\n"}).status_code == 200  # cierra un diálogo
    assert c.post("/api/teclear", json={"texto": "x"}).status_code == 428
    mirar(c)
    assert c.post("/api/teclear", json={"texto": "abc"}).status_code == 200
    assert c.post("/api/teclear", json={"texto": "def"}).status_code == 200  # sin Enter ni Tab, sigue


def test_sondear_y_probar_el_teclado_tambien_piden_mirar(entorno):
    c, _ = entorno
    assert c.post("/api/teclado/sondear").status_code == 428
    assert c.post("/api/teclado/probar", json={"medida": "x"}).status_code == 428


def test_tras_un_clic_la_mirada_espera_al_retraso_del_video(entorno):
    # El fotograma llega con retraso: justo tras el clic enseñaría la pantalla
    # de antes. La captura espera lo que falte y entonces sí vale.
    c, sim = entorno
    sim.retardo_video_s = 0.4
    assert c.post("/api/clic", json={"x": 700, "y": 400}).status_code == 200
    t0 = time.monotonic()
    mirar(c)
    assert time.monotonic() - t0 >= 0.35
    assert c.post("/api/teclear", json={"texto": "x"}).status_code == 200


def test_moverse_buscar_copiar_y_deshacer_no_piden_mirar(entorno):
    c, _ = entorno
    mirar(c)
    assert c.post("/api/clic", json={"x": 700, "y": 400}).status_code == 200
    for atajo in ("down", "shift+pagedown", "alt+left", "alt+shift+right", "cmd+up", "cmd+f", "cmd+g", "cmd+c",
                  "cmd+z", "escape"):
        assert c.post("/api/atajo", json={"atajo": atajo}).status_code == 200, atajo
    r = c.post("/api/atajo", json={"atajo": "cmd+z", "veces": 20})
    assert r.status_code == 428


@pytest.mark.parametrize("atajo", ["cmd+a", "command+A", "enter", "tab", "backspace", "delete", "cmd+v", "cmd+x",
                                   "a", "cmd+enter", "alt+up", "alt+shift+down", "ctrl+right", "ctrl+left",
                                   "cmd+alt+down"])
def test_lo_que_escribe_borra_o_salta_pide_mirar(atajo):
    assert foco.pide_mirar(atajo)


def test_deshacer_muchas_veces_pide_mirar():
    assert not foco.pide_mirar("cmd+z") and foco.pide_mirar("cmd+z", veces=5)


@pytest.mark.parametrize("atajo,mueve", [("cmd+a", False), ("cmd+c", False), ("down", False), ("shift+end", False),
                                         ("alt+left", False), ("cmd+down", True), ("ctrl+right", True),
                                         ("alt+up", True), ("cmd+f", True), ("escape", True), ("enter", True),
                                         ("cmd+tab", True)])
def test_que_atajos_mueven_el_foco(atajo, mueve):
    assert foco.mueve_el_foco(atajo) is mueve
