"""«Archivos» en la pantalla del puente, en un Chromium con forma de teléfono y por
la puerta de fuera (C-0633, decisión 544 del hub)."""

import pytest

from .test_fuera import publicado  # noqa: F401
from .test_navegador_fuera import chromium, conectada, desde_fuera  # noqa: F401 — los fixtures
from .test_navegador_telefono import captura

pytest.importorskip("playwright.sync_api")


def test_se_baja_y_se_sube_sin_cortar_el_mac_ni_la_terminal(desde_fuera, tmp_path):  # noqa: F811
    p, pub, url = desde_fuera
    pub.hub.terminal = True
    pub.hub.archivos["de-claude"]["informe-final.pdf"] = b"%PDF-1 informe"
    pub.hub.archivos["de-claude"]["conciliacion-de-movimientos-de-diciembre-con-notas.xlsx"] = b"x" * 3_400_000
    p.goto(url + "/")
    p.tap("#pestana-claude")
    conectada(p)
    p.evaluate("""() => { window.antes = [window.PuenteTerminal.conexion(), document.getElementById('marco').contentWindow];
                          document.getElementById('marco').contentWindow.sigue = 1; }""")
    p.tap("[data-archivos-abrir]:visible")
    fila = p.locator(".archivos-lista li", has_text="informe-final.pdf")
    fila.wait_for()
    with p.expect_download() as d:
        fila.get_by_role("link").tap()
    assert d.value.suggested_filename == "informe-final.pdf"
    captura(p, "archivos-panel")
    d.value.save_as(tmp_path / "bajado")
    assert (tmp_path / "bajado").read_bytes() == b"%PDF-1 informe"
    (tmp_path / "del mac.txt").write_text("hola")
    with p.expect_file_chooser() as elige:
        p.get_by_role("button", name="Subir un archivo").tap()
    elige.value.set_files(tmp_path / "del mac.txt")
    p.locator(".archivos-lista li", has_text="del-mac.txt").wait_for()
    assert "recoge del-mac.txt" in p.locator(".fugaz").inner_text()
    assert pub.hub.archivos["para-claude"] == {"del-mac.txt": b"hola"}
    p.get_by_role("button", name="Cerrar", exact=True).tap()
    assert p.locator(".dialogo-archivos").count() == 0
    assert p.evaluate("""() => window.PuenteTerminal.conexion() === window.antes[0] && window.PuenteTerminal.abierta()
                              && document.getElementById('marco').contentWindow.sigue === 1""")


def test_al_dejar_claude_uno_sale_el_aviso_y_abre_el_panel(desde_fuera):  # noqa: F811
    p, pub, url = desde_fuera
    p.goto(url + "/")
    p.wait_for_timeout(2500)  # la primera vuelta sólo mira por dónde va la bitácora
    pub.hub.archivos["de-claude"]["a.pdf"] = b"x"
    pub.principal.state.puente.bitacora.apuntar("archivos", "Claude te dejó «a.pdf»: está en Archivos", dejado="a.pdf")
    aviso = p.locator(".aviso-flotante")
    aviso.wait_for(timeout=8000)
    assert "Claude te dejó un archivo" in aviso.inner_text()
    aviso.get_by_role("button", name="Ver").tap()
    p.locator(".archivos-lista li", has_text="a.pdf").wait_for()
    # Con el panel abierto, el siguiente aparece solo y sin otro aviso.
    pub.hub.archivos["de-claude"]["b.pdf"] = b"x"
    pub.principal.state.puente.bitacora.apuntar("archivos", "Claude te dejó «b.pdf»: está en Archivos", dejado="b.pdf")
    p.locator(".archivos-lista li", has_text="b.pdf").wait_for(timeout=8000)
    assert aviso.count() == 0


def test_con_el_programa_de_antes_la_pagina_abre_y_dice_que_falta_reiniciar(desde_fuera):  # noqa: F811
    """Al actualizar con el puente ocupado no se reinicia: sirve ya estas pantallas."""
    p, pub, url = desde_fuera
    pub.principal.router.routes[:] = [r for r in pub.principal.router.routes
                                      if not getattr(r, "path", "").startswith("/api/archivos")]
    p.goto(url + "/")
    p.tap("[data-archivos-abrir]:visible")
    p.locator(".dialogo-archivos .aviso.riesgo").wait_for()
    assert "Reiniciar el puente" in p.locator(".dialogo-archivos .aviso.riesgo").inner_text()
    assert not p.locator(".archivos-cuerpo").is_visible()


def test_lo_que_dice_el_hub_se_lee_y_no_se_confunde_con_reiniciar(desde_fuera):  # noqa: F811
    p, pub, url = desde_fuera
    p.goto(url + "/")
    p.route("**/api/archivos", lambda r: r.fulfill(status=404, json={"detail": "El hub no lo hizo: el Puente KVM está apagado en el hub."}))
    p.tap("[data-archivos-abrir]:visible")
    mal = p.locator(".dialogo-archivos .aviso.riesgo")
    mal.wait_for()
    assert "apagado en el hub" in mal.inner_text() and "reiniciar" not in mal.inner_text()


def test_una_subida_con_la_red_muda_se_cancela_y_se_puede_otra(desde_fuera, tmp_path):  # noqa: F811
    p, pub, url = desde_fuera
    p.goto(url + "/")
    p.route("**/api/archivos", lambda r: None if r.request.method == "POST" else r.fallback())
    p.tap("[data-archivos-abrir]:visible")
    p.locator(".archivos-cuerpo").wait_for()
    (tmp_path / "a.txt").write_text("hola")
    p.set_input_files(".dialogo-archivos input[type=file]", tmp_path / "a.txt")
    p.get_by_role("button", name="Cancelar la subida").tap()
    assert "cancelaste" in p.locator(".fugaz").inner_text()
    p.unroute("**/api/archivos")
    p.set_input_files(".dialogo-archivos input[type=file]", tmp_path / "a.txt")
    p.locator(".archivos-lista li", has_text="a.txt").wait_for()


@pytest.mark.parametrize("ancho", [360, 390])
@pytest.mark.parametrize("pestana", ["mac", "claude"])
def test_el_boton_se_ve_en_las_dos_pestanas_sin_quitarle_sitio_a_parar(desde_fuera, ancho, pestana):  # noqa: F811
    p, pub, url = desde_fuera
    pub.hub.terminal = True
    p.set_viewport_size({"width": ancho, "height": 780})
    p.goto(url + "/")
    p.tap(f"#pestana-{pestana}")
    if pestana == "claude":
        conectada(p)
    p.wait_for_function("document.getElementById('placa-control').textContent !== '…'")
    p.wait_for_timeout(400)
    captura(p, f"archivos-{pestana}-{ancho}")
    def cajas():
        return p.evaluate("""() => ['.pestanas', '#placa-control', '.cabecera .peligro', '.terminal-caja', '#marco'].map((s) => {
            const r = document.querySelector(s).getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom].map(Math.round); })""")
    con = cajas()
    b = p.locator("[data-archivos-abrir]:visible")
    assert b.count() == 1
    caja = b.bounding_box()
    assert caja["x"] >= 0 and caja["x"] + caja["width"] <= ancho and caja["height"] >= 40
    if pestana == "claude":
        barra = p.evaluate("""() => [...document.querySelectorAll('.dock-barra .conv-boton, .dock-barra .placa, .dock-barra button')]
            .map((e) => e.getBoundingClientRect()).filter((r) => r.width).map((r) => [r.left, r.right]).sort((a, b) => a[0] - b[0])""")
        assert all(a[1] <= b[0] for a, b in zip(barra, barra[1:])), ("nada se tapa en su barra", barra)
    # Sin él, lo demás queda exactamente donde está.
    p.add_style_tag(content="[data-archivos-abrir] { display: none !important }")
    assert cajas() == con
    assert p.evaluate("document.documentElement.scrollWidth") <= ancho
