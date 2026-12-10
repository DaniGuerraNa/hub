"""Los colores del hub en el puente, medidos en un Chromium de verdad (decisión 498 del hub).

A 390 y a 1280 px, con Pizarra, con Brasa, con lo elegido en el aparato y sin
la carpeta del hub. Las capturas quedan en `PUENTE_CAPTURAS` si se define.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from puente_kvm import muestras
from puente_kvm.simulador import Simulador

from .test_navegador import en_marcha, navegador  # noqa: F401 — la fixture

playwright = pytest.importorskip("playwright.sync_api")

LIENZO = {"pizarra": "#11161d", "brasa": "#141318"}


def _rgb(hexa: str) -> str:
    return "rgb({}, {}, {})".format(*(int(hexa[i:i + 2], 16) for i in (1, 3, 5)))


def _exportar_del_hub(elegido: str | None) -> None:
    """Lo que deja el hub: una copia de su `juegos.css` tal como lo escribe
    (`hub.colores.exportar`, 0.26), con Pizarra y Brasa."""
    texto = (Path(__file__).parent / "colores_del_hub.css").read_text(encoding="utf-8")
    carpeta = Path(os.environ["HUB_HOME"]) / "colores"
    carpeta.mkdir(parents=True, exist_ok=True)
    (carpeta / "juegos.css").write_text(texto, encoding="utf-8")
    if elegido:
        (carpeta / "elegido.json").write_text(json.dumps({"juego": elegido}), encoding="utf-8")


def _captura(p, nombre: str) -> None:
    carpeta = os.environ.get("PUENTE_CAPTURAS")
    if carpeta:
        Path(carpeta).mkdir(parents=True, exist_ok=True)
        p.screenshot(path=str(Path(carpeta) / f"{nombre}.png"), full_page=True)


def _fondo(p) -> str:
    return p.evaluate("getComputedStyle(document.body).backgroundColor")


@pytest.mark.parametrize("ancho", [390, 1280])
@pytest.mark.parametrize("hub", [None, "pizarra", "brasa"])
def test_cada_pagina_sale_con_los_colores_del_hub(navegador, hub, ancho):  # noqa: F811
    if hub:
        _exportar_del_hub(hub)
    esperado = hub or "pizarra"
    contexto = navegador.new_context(viewport={"width": ancho, "height": 860})
    p = contexto.new_page()
    errores = []
    p.on("pageerror", lambda e: errores.append(str(e)))
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        for ruta in ("/panel", "/ajustes"):
            p.goto(base + ruta)
            assert p.evaluate("document.documentElement.dataset.colores") == esperado
            assert _fondo(p) == _rgb(LIENZO[esperado]), ruta
            _captura(p, f"puente{ruta.replace('/', '-')}-{hub or 'sin-hub'}-{ancho}")
    contexto.close()
    assert errores == []


def test_lo_elegido_en_el_aparato_gana_al_hub_y_vuelve_a_los_del_hub(navegador):  # noqa: F811
    _exportar_del_hub("pizarra")
    contexto = navegador.new_context(viewport={"width": 1280, "height": 860})
    p = contexto.new_page()
    errores = []
    p.on("pageerror", lambda e: errores.append(str(e)))
    with en_marcha(Simulador(lineas=["x"])) as base:
        p.goto(base + "/")      # el espacio: el marco y la terminal
        marco = p.frame(name="marco")
        marco.goto(base + "/ajustes")
        sel = marco.locator("#colores-aparato")
        assert sel.input_value() == "hub"
        assert [o.strip() for o in sel.locator("option").all_inner_texts()] == ["Los del hub (Pizarra)", "Pizarra", "Brasa"]
        sel.select_option("brasa")
        assert marco.evaluate("document.documentElement.dataset.colores") == "brasa"
        # El espacio de alrededor también, sin recargar (evento `storage`), y su terminal.
        p.wait_for_function("document.documentElement.dataset.colores === 'brasa'")
        assert _fondo(p) == _rgb(LIENZO["brasa"])
        _captura(p, "puente-espacio-brasa-propio-1280")
        # Se recuerda al volver.
        p.goto(base + "/panel")
        assert p.evaluate("document.documentElement.dataset.colores") == "brasa"
        assert p.evaluate("localStorage.getItem('puente-colores')") == "brasa"
        # «Los del hub» vuelve a seguir al hub.
        p.goto(base + "/ajustes")
        p.locator("#colores-aparato").select_option("hub")
        assert p.evaluate("document.documentElement.dataset.colores") == "pizarra"
        assert p.evaluate("localStorage.getItem('puente-colores')") is None
    contexto.close()
    assert errores == []


def test_una_eleccion_que_ya_no_esta_en_el_catalogo_sigue_al_hub(navegador):  # noqa: F811
    _exportar_del_hub("brasa")
    contexto = navegador.new_context(viewport={"width": 1280, "height": 860})
    p = contexto.new_page()
    with en_marcha(Simulador(lineas=["x"])) as base:
        p.goto(base + "/panel")
        p.evaluate("localStorage.setItem('puente-colores', 'fosforito')")
        p.goto(base + "/ajustes")
        assert p.evaluate("document.documentElement.dataset.colores") == "brasa"
        assert p.locator("#colores-aparato").input_value() == "hub"
    contexto.close()


def test_la_terminal_cambia_con_los_colores(navegador):  # noqa: F811
    _exportar_del_hub("pizarra")
    contexto = navegador.new_context(viewport={"width": 1280, "height": 860})
    p = contexto.new_page()
    with en_marcha(Simulador(lineas=["x"])) as base:
        p.goto(base + "/")
        p.wait_for_selector("#terminal .xterm-viewport")
        antes = p.evaluate("getComputedStyle(document.querySelector('#terminal .xterm-viewport')).backgroundColor")
        p.evaluate("localStorage.setItem('puente-colores', 'brasa'); document.documentElement.setAttribute('data-colores', 'brasa');"
                   "window.dispatchEvent(new Event('puente-colores'))")
        p.wait_for_function("getComputedStyle(document.querySelector('#terminal .xterm-viewport')).backgroundColor !== "
                            + json.dumps(antes))
        despues = p.evaluate("getComputedStyle(document.querySelector('#terminal .xterm-viewport')).backgroundColor")
        assert antes == _rgb("#0c1016") and despues == _rgb("#0f0e12"), (antes, despues)
    contexto.close()
