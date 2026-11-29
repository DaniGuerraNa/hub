"""Que nada frene a quien no programa: un botón o «Resolver con Claude», nunca «córrela en una terminal» (C-0509 #2, decisión 479).

Lo de `actualizar.sh` (el asistente opcional y los servicios opcionales ya no
cortan) se prueba ejecutándolo en `test_informes_disparo.py` y
`test_version.py`; el botón de un servicio parado, en `test_informes_disparo.py`.
"""

from __future__ import annotations

import json
import time

import pytest
from fastapi.testclient import TestClient

from hub import actualizacion, componentes, config, salud, web
from hub import agentes

CASA = {"origin": "http://127.0.0.1:8787"}


@pytest.fixture
def cliente():
    return TestClient(web.app)


def test_si_no_se_puede_lanzar_desde_aqui_se_ofrece_resolver_con_claude(cliente, monkeypatch):
    monkeypatch.setattr(actualizacion, "cambios_locales", lambda raiz=None: [])
    monkeypatch.setattr(actualizacion, "_con_systemd", lambda: True)
    monkeypatch.setattr(actualizacion.procesos, "puede_desasir", lambda: False)

    r = cliente.post("/actualizaciones/aplicar", headers=CASA, follow_redirects=False)

    assert "resolver=1" in r.headers["location"]
    assert "terminal" not in r.headers["location"].lower()
    html = cliente.get(r.headers["location"]).text
    assert "Resolver con Claude" in html and 'value="actualizacion"' in html


def test_una_actualizacion_que_fallo_ofrece_resolver_con_claude(cliente, monkeypatch):
    d = actualizacion.carpeta()
    (d / "inicio.json").write_text(json.dumps({"t": int(time.time()) - 60}))
    (d / "resultado.json").write_text(json.dumps({"rc": 1, "t": int(time.time())}))
    (d / "registro.log").write_text("✗ algo falló\n")
    html = cliente.get("/actualizaciones").text
    assert "falló" in html and "Resolver con Claude" in html


def test_con_cambios_sin_guardar_tambien(cliente, monkeypatch):
    monkeypatch.setattr(actualizacion, "cambios_locales", lambda raiz=None: [" M README.md"])
    html = cliente.get("/actualizaciones").text
    assert "cambios sin guardar" in html and "Resolver con Claude" in html


def test_sin_nada_que_resolver_no_sale(cliente, monkeypatch):
    monkeypatch.setattr(actualizacion, "cambios_locales", lambda raiz=None: [])
    # El botón, no la frase: el «qué trae» de la versión puede nombrarlo.
    assert 'id="resolver"' not in cliente.get("/actualizaciones").text


def test_resolver_con_claude_abre_la_ventana_en_el_clon_con_su_encargo(cliente, monkeypatch):
    from hub import slots, tmux
    abiertas = []
    monkeypatch.setattr(slots, "abrir_en", lambda ruta, nombre, sesion, texto: abiertas.append((ruta, nombre, agentes.linea_completa(texto))) or "%9")
    monkeypatch.setattr(tmux, "listar_paneles", lambda: [{"pane_id": "%9", "window_idx": 2}])

    r = cliente.post("/componentes/preparar", data={"nombre": "actualizacion"}, headers=CASA, follow_redirects=False)

    assert r.status_code == 303 and "/trabajo" in r.headers["location"]
    [(ruta, nombre, texto)] = abiertas
    assert ruta == str(config.RAIZ_REPO) and nombre == "preparar-actualizacion"
    assert "scripts/actualizar.sh" in texto and "no uses sudo" in texto
    assert "--permission-mode manual" in texto or "manual" in texto


def test_maquina_pinta_el_boton_y_no_solo_la_orden(cliente, monkeypatch):
    monkeypatch.setattr(salud, "hay_systemd_de_usuario", lambda: True)
    monkeypatch.setattr(salud, "_estado", lambda n: {"activo": "inactive" if n == "hub-snapshotter" else "active",
                                                     "habilitado": True})
    html = cliente.get("/maquina").text
    assert 'action="/salud/levantar"' in html and 'value="hub-snapshotter"' in html
    assert "Arrancarlo" in html


def test_ningun_texto_del_hub_manda_a_una_terminal_para_actualizar():
    for archivo in (config.RAIZ_REPO / "src" / "hub").rglob("*.py"):
        texto = archivo.read_text(encoding="utf-8")
        assert "Córrela en una terminal:" not in texto, archivo
