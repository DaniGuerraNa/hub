"""La elección «Que me pida permiso» / «Sin pedir permiso» en la web (C-0522, decisión 480).

Va dentro del formulario de cada botón que abre una ventana de Claude, sale
marcada con lo que eligió la última vez, y donde no se ofrece dice por qué.
Se prueba lo que ve y lo que llega a la ventana, que es lo que importa.
"""
from __future__ import annotations

import json
import shlex
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from hub import config, kits, permisos_ventana, slots, tmux, web

ORIGEN = {"origin": "http://127.0.0.1:8787"}


@pytest.fixture
def cliente():
    return TestClient(web.app)


@pytest.fixture
def abiertas(monkeypatch):
    lista: list[str] = []
    monkeypatch.setattr(slots, "abrir_en", lambda ruta, nombre, sesion, texto: lista.append(texto) or "%9")
    monkeypatch.setattr(tmux, "listar_paneles", lambda: [{"pane_id": "%9", "window_idx": 4}])
    return lista


@pytest.fixture
def laboratorio(tmp_path, monkeypatch):
    lab = tmp_path / "lab"
    (lab / "bin").mkdir(parents=True)
    (lab / "bin" / "nav").write_text("#!/bin/sh\n")
    monkeypatch.setenv("NAV_LAB", str(lab))
    return lab


def _registrar(ruta, guardrail: str) -> None:
    config.projects_yml().write_text(
        f"proyectos:\n  - id: lab\n    nombre: Lab\n    asiento: {ruta}\n    guardrail: {guardrail}\n",
        encoding="utf-8")


def _modo(texto: str) -> str:
    partes = shlex.split(texto)
    return partes[partes.index("--permission-mode") + 1]


def test_la_pantalla_ofrece_las_dos_con_su_aviso_y_marca_la_de_siempre(cliente, laboratorio):
    html = cliente.get("/navegante").text
    assert 'name="permisos" value="pedir" checked' in html
    assert 'value="sin-preguntar"' in html and 'value="sin-preguntar" checked' not in html
    assert "Claude lo hará todo sin preguntarte" in html
    for prohibido in permisos_ventana.PROHIBIDO_EN_LLANO:
        assert prohibido in html
    # Una red, no una garantía (468): nunca «no puede».
    assert "es una red" in html and "no puede" not in html.split("Ojo:")[1][:400]


def test_elegir_sin_pedir_permiso_abre_asi_y_se_recuerda(cliente, laboratorio, abiertas):
    r = cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                     data={"nombre": "navegador-lab", "permisos": "sin-preguntar", "permisos_recordar": "si"})

    assert r.headers["location"] == "/trabajo?session=hub&ventana=4"
    assert _modo(abiertas[0]) == "bypassPermissions"
    assert permisos_ventana.preferencia() == "sin-preguntar"
    # Y la próxima vez sale marcada.
    assert 'value="sin-preguntar" checked' in cliente.get("/navegante").text


def test_un_formulario_sin_eleccion_abre_pidiendo_permiso(cliente, laboratorio, abiertas):
    permisos_ventana.elegir("sin-preguntar")
    cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                 data={"nombre": "navegador-lab"})
    assert _modo(abiertas[0]) == "manual"
    assert permisos_ventana.preferencia() == "sin-preguntar"


@pytest.mark.parametrize("guardrail", ["never"])
def test_en_un_proyecto_never_no_se_ofrece_y_dice_por_que(cliente, laboratorio, guardrail):
    _registrar(laboratorio, guardrail)
    permisos_ventana.elegir("sin-preguntar")
    html = cliente.get("/navegante").text
    assert 'value="sin-preguntar"' not in html
    assert f"Aquí siempre te pide permiso: el proyecto «Lab» tiene guardrail {guardrail}" in html
    assert 'name="permisos" value="pedir" checked' in html


def test_si_aun_asi_llega_sin_pedir_permiso_se_abre_pidiendolo_y_se_dice(cliente, laboratorio, abiertas):
    """Un formulario de antes, otra pestaña: el lado seguro, sin cortar (480)."""
    _registrar(laboratorio, "never")
    r = cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                     data={"nombre": "navegador-lab", "permisos": "sin-preguntar", "permisos_recordar": "si"})
    assert _modo(abiertas[0]) == "manual"
    destino = unquote(r.headers["location"])
    assert destino.startswith("/trabajo?session=hub&ventana=4")
    assert "Se abrió pidiéndote permiso para cada orden" in destino and "guardrail never" in destino


def test_en_un_proyecto_ask_si_se_ofrece_porque_el_boton_es_su_si(cliente, laboratorio, abiertas):
    """Regla dura 7 y 279: lo que la persona lanza con un botón ya es su sí;
    `ask` es para lo que el hub hace solo (28-nov, el dueño)."""
    _registrar(laboratorio, "ask")
    assert 'value="sin-preguntar"' in cliente.get("/navegante").text
    cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                 data={"nombre": "navegador-lab", "permisos": "sin-preguntar"})
    assert _modo(abiertas[0]) == "bypassPermissions"


def test_el_telefono_del_puente_pide_permiso_aunque_llegue_sin_pedirlo(cliente, abiertas, tmp_path, monkeypatch):
    puente = tmp_path / "puente"
    puente.mkdir()
    from hub import componentes
    monkeypatch.setattr(componentes, "carpeta", lambda nombre: puente)
    r = cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                     data={"nombre": "puente-kvm-movil", "permisos": "sin-preguntar", "permisos_recordar": "si"})
    assert _modo(abiertas[0]) == "manual"
    assert "deja ver a la red" in unquote(r.headers["location"])


def test_acceso_siempre_pide_permiso_y_no_borra_la_eleccion(cliente, abiertas):
    permisos_ventana.elegir("sin-preguntar")
    html = cliente.get("/acceso").text
    assert "Aquí siempre te pide permiso: este encargo cambia lo que tu máquina deja ver a la red" in html
    cliente.post("/acceso/preparar", headers=ORIGEN, follow_redirects=False, data={"permisos": "pedir"})
    assert _modo(abiertas[0]) == "manual"
    assert permisos_ventana.preferencia() == "sin-preguntar"


def test_resolver_con_claude_tambien_ofrece_la_eleccion(cliente, monkeypatch):
    from hub import actualizacion
    monkeypatch.setattr(actualizacion, "cambios_locales", lambda raiz=None: [" M README.md"])
    html = cliente.get("/actualizaciones").text
    formulario = html[html.index('id="resolver"'):]
    formulario = formulario[:formulario.index("</form>")]
    assert "Resolver con Claude" in formulario
    assert 'value="pedir" checked' in formulario and 'value="sin-preguntar"' in formulario


def test_aplicar_un_kit_en_un_proyecto_ask_se_abre_sin_pedir_si_lo_eligio(cliente, tmp_path, monkeypatch, abiertas):
    carpeta = tmp_path / "comercio"
    carpeta.mkdir()
    con = web.conexion()
    try:
        con.execute("INSERT INTO proyecto (id, nombre, asiento, guardrail) VALUES "
                    "('comercio','Comercio',?,'ask'), ('libre','Libre',?,'auto')", (str(carpeta), str(carpeta)))
        con.commit()
    finally:
        con.close()
    monkeypatch.setattr(kits, "catalogo", lambda: {"lienzos": {"nombre": "Lienzos"}})
    monkeypatch.setattr(slots, "sesion_para", lambda c, p: "hub")

    r = cliente.post("/kits/aplicar", headers=ORIGEN, follow_redirects=False,
                     data={"kit": "lienzos", "proyecto": "comercio", "permisos": "sin-preguntar"})
    assert r.status_code in (302, 303)
    # El botón es su sí (regla dura 7, 279): `ask` no lo frena (28-nov).
    assert _modo(abiertas[-1]) == "bypassPermissions"

    cliente.post("/kits/aplicar", headers=ORIGEN, follow_redirects=False,
                 data={"kit": "lienzos", "proyecto": "libre", "permisos": "sin-preguntar"})
    assert _modo(abiertas[-1]) == "bypassPermissions"


def test_ajustes_cambia_la_eleccion_con_un_formulario(cliente):
    html = cliente.get("/guia").text
    assert 'id="ventanas-claude"' in html and 'action="/permisos-ventana"' in html
    r = cliente.post("/permisos-ventana", headers=ORIGEN, follow_redirects=False,
                     data={"permisos": "sin-preguntar"})
    assert r.status_code == 303
    assert permisos_ventana.preferencia() == "sin-preguntar"
    cliente.post("/permisos-ventana", headers=ORIGEN, follow_redirects=False, data={"permisos": "auto"})
    assert permisos_ventana.preferencia() == "sin-preguntar"
    assert json.loads(permisos_ventana.archivo().read_text())["modo"] == "sin-preguntar"
