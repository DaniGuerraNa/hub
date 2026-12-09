"""«Reuniones para Claude» en el panel, ejecutado en un Chromium de verdad (decisión 494 del hub).

Ella abre el panel con su botón o se le abre solo cuando Claude lo pide; marca
qué partes de qué reunión comparte y guarda; lo que ya está compartido sale
marcado, y al quitarlo se le dice que lo leído no se borra. El motivo de
Claude se ve como texto. Sin el hub, un mensaje claro.
"""

import json

import pytest

from puente_kvm import compartir, movil, muestras, reunion
from puente_kvm.simulador import Simulador

from .conftest import puerto_libre
from .hub_falso import HubFalso, ejemplo
from .hub_falso import en_marcha as hub_en_marcha
from .test_navegador import en_marcha, navegador, pagina  # noqa: F401 — los fixtures

pytest.importorskip("playwright.sync_api")

ID = "20261208-153000-kvm"


@pytest.fixture
def con_hub(monkeypatch):
    puerto = puerto_libre()
    monkeypatch.setattr(movil, "PUERTO_HUB", puerto)
    hub = HubFalso(reunion.raiz())
    ejemplo(hub)
    with hub_en_marcha(hub, puerto):
        yield hub


def _partes(id_=ID):
    try:
        return json.loads((reunion.raiz() / id_ / compartir.ARCHIVO).read_text())["partes"]
    except FileNotFoundError:
        return None


def test_se_comparte_y_se_quita_desde_el_panel_y_lo_compartido_sale_marcado(pagina, con_hub):
    with en_marcha(Simulador(lineas=muestras.procedimiento(20))) as base:
        pagina.goto(base + "/panel")
        pagina.click("#reuniones-abrir")
        lista = pagina.locator(".reuniones-lista")
        lista.wait_for()
        assert lista.locator(".reunion-item").count() == 4
        primera = lista.locator('[data-reunion="20261208-170000-kvm"]')
        assert "grabando" in primera.inner_text()
        compartida = lista.locator(f'[data-reunion="{ID}"]')
        assert "Revisión del cierre de mes" in compartida.inner_text() and "1 h 00 min" in compartida.inner_text()
        # Lo ya compartido, marcado.
        assert compartida.locator('[data-parte="transcripcion"]').is_checked()
        assert compartida.locator('[data-parte="resumen"]').is_checked()
        assert not compartida.locator('[data-parte="fotos"]').is_checked()
        assert "Reunión sin título" in lista.locator('[data-reunion="20261207-100000-kvm"]').inner_text()
        # Quitar algo ya compartido avisa de que lo leído se queda en su conversación.
        assert not pagina.locator(".reuniones-quitar").is_visible()
        compartida.locator('[data-parte="resumen"]').uncheck()
        assert pagina.locator(".reuniones-quitar").is_visible()
        assert "Lo que Claude ya leyó no se borra de su conversación" in pagina.locator(".reuniones-quitar").inner_text()
        compartida.locator('[data-parte="fotos"]').check()
        lista.locator('[data-reunion="20261207-100000-kvm"] [data-parte="transcripcion"]').check()
        pagina.get_by_role("button", name="Guardar").click()
        pagina.locator(".dialogo-reuniones").wait_for(state="detached")
        assert _partes() == ["transcripcion", "fotos"]
        assert _partes("20261207-100000-kvm") == ["transcripcion"]
        assert _partes("20261206-091500-kvm") is None  # la que no se tocó no se escribe
        # Reabierto, sale como quedó; quitarlo todo borra el archivo.
        pagina.click("#reuniones-abrir")
        fila = pagina.locator(f'.reuniones-lista [data-reunion="{ID}"]')
        fila.wait_for()
        assert fila.locator('[data-parte="fotos"]').is_checked()
        for parte in ("transcripcion", "fotos"):
            fila.locator(f'[data-parte="{parte}"]').uncheck()
        pagina.get_by_role("button", name="Guardar").click()
        pagina.locator(".dialogo-reuniones").wait_for(state="detached")
        assert _partes() is None
    assert pagina.errores == []


def test_cuando_claude_la_pide_se_abre_sola_con_su_motivo_como_texto(pagina, con_hub):
    import httpx

    with en_marcha(Simulador(lineas=muestras.procedimiento(20))) as base:
        pagina.goto(base + "/panel")
        pagina.wait_for_timeout(500)
        motivo = '<img src=x onerror="window.roto=1">para ver la explicación ' + "x" * 400
        r = httpx.post(base + "/api/reuniones/pedido", json={"motivo": motivo})
        assert r.status_code == 200, r.text
        dialogo = pagina.locator(".dialogo-reuniones")
        dialogo.wait_for(timeout=5000)
        texto = dialogo.locator(".dialogo-motivo").inner_text()
        assert "<img src=x" in texto and "para ver la explicación" in texto
        assert dialogo.locator("img").count() == 0 and pagina.evaluate("window.roto") is None
        assert len(texto) < 360  # el motivo llega cortado a 300
        assert pagina.locator("#reuniones-pedido").is_visible()  # la tarjeta también lo dice
        # Esc lo cierra sin decidir: el pedido sigue abierto y la tarjeta ofrece elegir.
        pagina.keyboard.press("Escape")
        assert dialogo.count() == 0
        assert httpx.get(base + "/api/estado").json()["reuniones_pedido"] is not None
        pagina.locator("#reuniones-pedido button").click()
        dialogo.locator(".reuniones-lista").wait_for()
        pagina.get_by_role("button", name="Ahora no").click()
        dialogo.wait_for(state="detached")
        pid = r.json()["id"]
        assert httpx.get(base + f"/api/reuniones/pedido/{pid}").json()["estado"] == "descartado"
        pagina.wait_for_timeout(1500)
        assert not pagina.locator("#reuniones-pedido").is_visible()
    assert pagina.errores == []


def test_sin_hub_el_panel_lo_dice_con_un_mensaje_claro(pagina, monkeypatch):
    monkeypatch.setattr(movil, "PUERTO_HUB", puerto_libre())
    with en_marcha(Simulador(lineas=muestras.procedimiento(20))) as base:
        pagina.goto(base + "/panel")
        pagina.click("#reuniones-abrir")
        estado = pagina.locator(".reuniones-estado")
        estado.locator("text=El hub no contesta").wait_for(timeout=5000)
        assert "riesgo" in estado.get_attribute("class")
        assert pagina.locator(".dialogo-reuniones .cta").is_hidden()  # sin lista, nada que guardar
        pagina.get_by_role("button", name="Cancelar").click()
        assert pagina.locator(".dialogo-reuniones").count() == 0
    # El 503 de la lista lo apunta la consola del navegador; ningún error de JavaScript.
    assert [e for e in pagina.errores if "503" not in e] == []


def test_desde_otra_pagina_del_espacio_un_aviso_lleva_al_panel(pagina, con_hub):
    import httpx

    with en_marcha(Simulador(lineas=muestras.procedimiento(20))) as base:
        pagina.goto(base + "/?ver=/claude")
        pagina.wait_for_timeout(2000)
        httpx.post(base + "/api/reuniones/pedido", json={"motivo": "para el documento"})
        aviso = pagina.locator(".aviso-flotante")
        aviso.wait_for(timeout=5000)
        assert "Claude te pide una reunión" in aviso.inner_text()
        aviso.get_by_role("button", name="Elegir").click()
        marco = pagina.frame_locator("#marco")
        marco.locator(".dialogo-reuniones .dialogo-motivo").wait_for(timeout=8000)
        assert "para el documento" in marco.locator(".dialogo-motivo").inner_text()
    assert pagina.errores == []
