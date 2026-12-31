"""Decidir las palabras del dictado, pulsando en un Chromium de verdad (C-0634).

El dueño aceptaba y recuperaba varias seguidas: cada clic repintaba el menú, que
se subía arriba y cerraba el plegable; y con la lista llena el motivo salía al
pie, donde no se veía, y «Aceptar» parecía trabado.
"""

from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import parse_qs

import pytest

from test_dialogos_navegador import pagina  # noqa: F401 — el Chromium
from test_modelo_dictado_js import ESTADO
from hub import web

pytestmark = pytest.mark.navegador

GUION = Path(web.__file__).parent / "static" / "modelo-dictado.js"

HTML = """<!doctype html><style>.menu-pop { height: 420px; overflow-y: auto; width: 300px; }
  .md-palabra { display: flex; height: 34px; } .md-palabra > span { flex: 1; } p { margin: 4px; }</style>
  <details data-modelo-dictado><summary data-md-resumen>Dictado</summary><div class="menu-pop">
  <div data-md-opciones></div><p class="md-nota" data-md-nota></p><div data-md-vocabulario hidden></div></div></details>"""


class Hub:
    """La lista como la lleva el hub: se ven cinco, y al decidir entra otra."""

    def __init__(self):
        self.pendientes = [f"palabra{n}" for n in range(9)]
        self.descartes = [(n, f"vieja{n}") for n in range(20)]
        self.enviados, self.error, self.tarda = [], "", 0.0

    def datos(self):
        return {"candidatos": [{"palabra": p, "propuesta": "", "veces": 3, "dictados": 3} for p in self.pendientes[:5]],
                "hay_mas": len(self.pendientes) > 5, "aprendido": True, "juez": {"encendido": True, "puede": True, "hizo": [
                    {"id": n, "palabra": p, "propuesta": "", "que": "descartada"} for n, p in self.descartes]}}

    def atender(self, ruta):
        q = ruta.request
        if "/api/voz/estado" in q.url:
            return ruta.fulfill(json=ESTADO)
        if q.method == "GET":
            return ruta.fulfill(json=self.datos())
        campos = {k: v[0] for k, v in parse_qs(q.post_data).items()}
        self.enviados.append(campos)
        time.sleep(self.tarda)
        if self.error:
            return ruta.fulfill(json={"ok": False, "error": self.error, **self.datos()})
        if "id" in campos:
            n = int(campos["id"])
            self.pendientes.insert(0, next(p for i, p in self.descartes if i == n))
            self.descartes = [d for d in self.descartes if d[0] != n]
        else:
            self.pendientes.remove(campos["palabra"])
        return ruta.fulfill(json={"ok": True, "dicho": "hecho", "aviso": "", **self.datos()})


@pytest.fixture
def menu(pagina):  # noqa: F811
    hub = Hub()
    p = pagina.context.browser.new_page()
    p.route("**/api/voz/**", hub.atender)
    p.route("http://hub.prueba/", lambda r: r.fulfill(body=HTML, content_type="text/html"))
    p.goto("http://hub.prueba/")
    p.add_script_tag(path=str(GUION))
    p.locator("summary").first.click()
    p.locator("[data-md-decide]").first.wait_for()
    yield p, hub
    p.close()


def _boton(p, palabra, rotulo):
    return p.locator(".md-palabra", has=p.get_by_text(palabra, exact=True)).get_by_role("button", name=rotulo)


def _donde(p, palabra):
    return p.locator(".md-palabra", has=p.get_by_text(palabra, exact=True)).last.bounding_box()["y"]


def test_se_aceptan_y_descartan_varias_seguidas_sin_que_se_muevan(menu):
    p, hub = menu
    hub.tarda = 0.2   # se pulsan más deprisa de lo que contesta el hub
    antes = [_donde(p, f"palabra{n}") for n in range(4)]
    _boton(p, "palabra0", "Aceptar").click()
    _boton(p, "palabra1", "Descartar").click()
    _boton(p, "palabra2", "Aceptar").click()
    p.get_by_role("button", name="palabra2").and_(p.get_by_text("Aceptada")).wait_for()
    assert [(e["palabra"], e["que"]) for e in hub.enviados] == [
        ("palabra0", "aceptada"), ("palabra1", "descartada"), ("palabra2", "aceptada")]
    assert [_donde(p, f"palabra{n}") for n in range(4)] == antes
    # Entran las siguientes detrás, y ninguna dos veces.
    assert p.locator("[data-md-por-revisar] .md-palabra > span").all_inner_texts() == [f"palabra{n}" for n in range(8)]


def test_un_doble_clic_no_manda_dos_ni_decide_otra(menu):
    p, hub = menu
    _boton(p, "palabra0", "Aceptar").dblclick()
    p.wait_for_timeout(300)
    assert [e["palabra"] for e in hub.enviados] == ["palabra0"]


def test_recuperar_varias_no_cierra_el_plegable_ni_sube_el_menu(menu):
    p, hub = menu
    p.get_by_text("Claude descartó 20").click()
    _boton(p, "vieja10", "Recuperar").scroll_into_view_if_needed()
    arriba, donde = p.evaluate("document.querySelector('.menu-pop').scrollTop"), _donde(p, "vieja10")
    assert arriba > 100
    for n in (10, 11, 12):
        _boton(p, f"vieja{n}", "Recuperar").click()
    p.wait_for_function("document.querySelectorAll('.md-palabra.hecha').length === 3")
    assert [e["id"] for e in hub.enviados] == ["10", "11", "12"]
    assert p.locator("details.plegable-menu").evaluate("d => d.open")
    assert abs(_donde(p, "vieja10") - donde) < 40, "sigue a la vista, donde se pulsó"
    assert p.locator("[data-md-por-revisar]").inner_text().count("vieja10") == 1, "y ya está por revisar"


def test_con_la_lista_llena_se_dice_junto_a_la_palabra_y_se_puede_seguir(menu):
    p, hub = menu
    hub.error = "la lista que se le da a Whisper está llena"
    _boton(p, "palabra3", "Aceptar").click()
    fallo = p.locator("[data-md-fallo]")
    fallo.wait_for()
    assert fallo.inner_text() == "No se guardó: la lista que se le da a Whisper está llena."
    assert 0 <= fallo.bounding_box()["y"] - _donde(p, "palabra3") < 60
    assert _boton(p, "palabra3", "Aceptar").is_enabled()
    hub.error = ""
    _boton(p, "palabra3", "Descartar").click()
    p.locator(".md-palabra.hecha").wait_for()
    assert fallo.count() == 0 and hub.enviados[-1]["que"] == "descartada"
