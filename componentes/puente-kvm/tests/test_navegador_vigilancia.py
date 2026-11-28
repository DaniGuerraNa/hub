"""Ajustes → «Avisos de Teams en tu teléfono», ejecutado en un Chromium de verdad (C-0512 del hub).

La persona marca las dos zonas arrastrando sobre la captura y pulsa «Así se ve
sin nada nuevo»: lo que queda en los ajustes son esas zonas y la huella del
icono, y el recuadro se ve donde lo arrastró.
"""

import os

import pytest

from puente_kvm import config, muestras
from puente_kvm.simulador import FRANJA_AVISOS, ICONO_TEAMS, Simulador

from .test_navegador import en_marcha, navegador, pagina  # noqa: F401 — los fixtures

pytest.importorskip("playwright.sync_api")


def _arrastrar(pagina, zona, ancho_mac=1920):
    """Arrastra sobre la captura de la vigilancia rodeando `zona` (en píxeles del Mac).
    Con la captura entera a la vista: el botón que se pulsó antes puede haberla movido."""
    pagina.locator("#captura-vigilancia").evaluate("e => e.scrollIntoView({block: 'center'})")
    caja = pagina.locator("#captura-vigilancia").bounding_box()
    e = caja["width"] / ancho_mac
    x, y, w, h = zona
    pagina.mouse.move(caja["x"] + x * e, caja["y"] + y * e)
    pagina.mouse.down()
    pagina.mouse.move(caja["x"] + (x + w) * e, caja["y"] + (y + h) * e, steps=6)
    pagina.mouse.up()


def test_las_zonas_se_marcan_arrastrando_y_se_guardan_sin_capturas(pagina, hogar_aparte):
    sim = Simulador(lineas=muestras.procedimiento(40))
    with en_marcha(sim) as base:
        pagina.goto(base + "/ajustes")
        pagina.wait_for_function("document.getElementById('captura-vigilancia').naturalWidth > 0")
        assert "Apagada" in pagina.locator("#vigilancia-estado").inner_text()
        pagina.get_by_role("button", name="Marcar el icono de Teams").click()
        _arrastrar(pagina, ICONO_TEAMS)
        pagina.wait_for_function("!document.querySelector('[data-zona=insignia]').hidden")
        pagina.get_by_role("button", name="Marcar la franja de avisos").click()
        _arrastrar(pagina, FRANJA_AVISOS)
        pagina.wait_for_function("!document.querySelector('[data-zona=franja]').hidden")
        pagina.get_by_role("button", name="Así se ve sin nada nuevo").click()
        pagina.locator("#vigilancia-activa").check()
        pagina.wait_for_function("document.getElementById('vigilancia-estado').textContent.includes('Encendida')")
        texto = pagina.locator("#vigilancia-estado").inner_text()
        assert "Falta" not in texto, texto
        v = config.leer_ajustes()["vigilancia"]
        # Lo arrastrado, con el error de un píxel de pantalla a uno del Mac.
        for nombre, zona in (("insignia", ICONO_TEAMS), ("franja", FRANJA_AVISOS)):
            assert all(abs(a - b) <= 4 for a, b in zip(v[nombre], zona)), (nombre, v[nombre], zona)
        assert v["activa"] is True and set(v["limpia"]) == {"insignia"}
        # El recuadro se pinta encima del icono.
        caja = pagina.locator("[data-zona=insignia]").bounding_box()
        img = pagina.locator("#captura-vigilancia").bounding_box()
        assert abs((caja["x"] - img["x"]) / img["width"] * 1920 - ICONO_TEAMS[0]) < 8
        # «De ciertas personas» y la hora de la agenda (fase 3 y decisión 473 del hub).
        pagina.fill("#vigilancia-personas", "Ana Pérez\n  \nLuis Gómez")
        pagina.check("#vigilancia-solo")
        pagina.click("#vigilancia-personas-guardar")
        pagina.wait_for_function("document.getElementById('vigilancia-estado').textContent.length > 0")
        pagina.fill("#vigilancia-agenda", "08:30")
        pagina.click("#vigilancia-agenda-guardar")
        pagina.wait_for_timeout(400)
        v = config.leer_ajustes()["vigilancia"]
        assert v["personas"] == ["Ana Pérez", "Luis Gómez"] and v["solo_personas"] is True
        assert v["agenda_manana"] == "08:30"
        assert pagina.locator("#ocr-placa").inner_text() in ("sin lector", "lector instalado")
        if os.environ.get("PUENTE_CAPTURAS"):
            pagina.locator("#vigilancia").screenshot(path=os.path.join(os.environ["PUENTE_CAPTURAS"],
                                                                        "ajustes-vigilancia.png"))
    assert pagina.errores == []
    assert not [f for f in hogar_aparte.rglob("*") if f.suffix.lower() in (".png", ".jpg", ".jpeg")]
