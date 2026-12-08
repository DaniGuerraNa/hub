"""Los diálogos de `static/hub-ui.js` con el teclado, en un Chromium de verdad (C-0543).

`test_dialogos_js.py` los ejecuta en node con un DOM fingido, y ahí no existe
el envío implícito de un formulario: pulsar Enter en un campo envía con el
PRIMER botón de envío del `<form>`. Como «Cancelar» iba primero, Enter cerraba
el diálogo de renombrar como si se cancelara: el dueño escribía el nombre, el
cuadro se iba, y la ventana seguía con el título de Claude Code. Eso sólo se ve
con un navegador de verdad.

Necesita Playwright (grupo `navegador`) y un Chromium de Linux, como
`test_pantallas_navegador.py`.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from hub import mirar

pytestmark = pytest.mark.navegador

GUION = Path(__file__).resolve().parents[1] / "src" / "hub" / "static" / "hub-ui.js"


@pytest.fixture(scope="module")
def pagina():
    falta = None
    try:
        from playwright.sync_api import sync_playwright
    except ModuleNotFoundError:
        falta = "falta Playwright: uv run --group navegador pytest -m navegador"
    if not falta and not mirar.cual_linux():
        falta = "no hay un Chromium de Linux"
    if falta:
        if os.environ.get("HUB_EXIGIR_NAVEGADOR") == "1":
            pytest.fail(falta)
        pytest.skip(falta)
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(executable_path=str(mirar.cual_linux()), headless=True,
                                       args=["--no-sandbox", "--disable-gpu"])
        try:
            pagina = navegador.new_page()
            pagina.set_content("<!doctype html><html><body></body></html>")
            pagina.add_script_tag(path=str(GUION))
            yield pagina
        finally:
            navegador.close()


def _abrir(pagina, llamada: str) -> None:
    """Abre el diálogo y deja su promesa en `window.resultado`."""
    pagina.evaluate(f"window.resultado = undefined; {llamada}.then(v => window.resultado = v); null")
    pagina.wait_for_selector("dialog[open]")


def _resultado(pagina):
    pagina.wait_for_function("window.resultado !== undefined")
    return pagina.evaluate("window.resultado")


def test_enter_en_preguntar_guarda_lo_escrito(pagina):
    _abrir(pagina, "HubUI.preguntar({titulo: 'Renombrar la ventana 6', etiqueta: 'Nombre', valor: 'Claude Code'})")
    campo = pagina.locator("dialog[open] input[name=dato]")
    campo.fill("Tarjetas del banco")
    campo.press("Enter")
    assert _resultado(pagina) == "Tarjetas del banco"


def test_cancelar_en_preguntar_sigue_sin_guardar(pagina):
    _abrir(pagina, "HubUI.preguntar({titulo: 't', etiqueta: 'e', valor: 'antes'})")
    pagina.locator("dialog[open] input[name=dato]").fill("después")
    pagina.locator("dialog[open] button.declinar").click()
    assert _resultado(pagina) is None


def test_escape_en_preguntar_sigue_sin_guardar(pagina):
    _abrir(pagina, "HubUI.preguntar({titulo: 't', etiqueta: 'e', valor: 'antes'})")
    campo = pagina.locator("dialog[open] input[name=dato]")
    campo.fill("después")
    campo.press("Escape")
    assert _resultado(pagina) is None


def test_enter_en_formulario_acepta_con_lo_escrito(pagina):
    _abrir(pagina, "HubUI.formulario({titulo: 'Proyecto nuevo', campos: ["
                   "{nombre: 'nombre', etiqueta: 'Nombre'}, {nombre: 'ruta', etiqueta: 'Ruta'}]})")
    pagina.locator("dialog[open] input[name=nombre]").fill("demo")
    campo = pagina.locator("dialog[open] input[name=ruta]")
    campo.fill("/srv/demo")
    campo.press("Enter")
    assert _resultado(pagina) == {"nombre": "demo", "ruta": "/srv/demo"}


def test_enter_en_formulario_respeta_un_campo_obligatorio_vacio(pagina):
    """Enter ya no cancela, pero tampoco se salta la validación del navegador."""
    _abrir(pagina, "HubUI.formulario({titulo: 't', campos: ["
                   "{nombre: 'nombre', etiqueta: 'Nombre', requerido: true}]})")
    pagina.locator("dialog[open] input[name=nombre]").press("Enter")
    assert pagina.locator("dialog[open]").count() == 1
    pagina.locator("dialog[open] button.declinar").click()
    assert _resultado(pagina) is None
