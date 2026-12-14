"""El agente abre en el navegador de la PC las pantallas del hub que pide el secretario."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture
def agente(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_LOG", str(tmp_path / "agente.log"))
    monkeypatch.setenv("REUNIONES_HUB", "http://127.0.0.1:8787")
    spec = importlib.util.spec_from_file_location("agente_abrir", RAIZ / "agente" / "agente.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    abiertas = []
    # El navegador es lo único que no se abre de verdad en un test.
    monkeypatch.delattr(m.os, "startfile", raising=False)
    import webbrowser
    monkeypatch.setattr(webbrowser, "open", abiertas.append)
    m.ABIERTAS = abiertas
    return m


def test_abre_la_ruta_pegada_a_la_direccion_del_hub(agente):
    assert agente.abrir("/trabajo?slot=3") is True
    assert agente.ABIERTAS == ["http://127.0.0.1:8787/trabajo?slot=3"]


@pytest.mark.parametrize("ruta", ["https://malo.example/x", "//malo.example/x", "trabajo", "/\\\\malo\\x"])
def test_una_url_de_fuera_no_se_abre(agente, ruta):
    assert agente.abrir(ruta) is False
    assert agente.ABIERTAS == []


# ── desde la 0.4.0: páginas web y archivos (decisión 505 del hub) ─────────────

def test_sin_tipo_sigue_siendo_una_pantalla_del_hub(agente):
    assert agente.abrir_pedido({"ruta": "/respaldo"}) is True
    assert agente.ABIERTAS == ["http://127.0.0.1:8787/respaldo"]


def test_una_pagina_http_o_https_se_abre_tal_cual(agente):
    assert agente.abrir_pedido({"tipo": "web", "ruta": "https://es.wikipedia.org/wiki/Puebla"}) is True
    assert agente.ABIERTAS == ["https://es.wikipedia.org/wiki/Puebla"]


@pytest.mark.parametrize("url", [
    "ms-settings:privacy", "file:///C:/Windows/System32/calc.exe", "search-ms:query=x", "javascript:alert(1)",
    "https://usuario@malo.example/", "https://", "http://bien.example/ con espacio", "https://bien.example/\x00",
    "\\\\servidor\\x", "ftp://servidor/x", "HTTPS://bien.example\\..\\x",
    # Invisibles y sitios con letras de otro alfabeto: no dicen lo que parecen.
    "https://bien.example/\u202egpj.exe", "https://bi\u200ben.example/", "https://xn--pple-43d.com\u00a0/",
    "https://\u0430pple.com/",
])
def test_una_direccion_que_no_es_http_o_https_limpia_no_se_abre(agente, url):
    assert agente.abrir_pedido({"tipo": "web", "ruta": url}) is False
    assert agente.ABIERTAS == []


@pytest.fixture
def disco(agente, monkeypatch):
    """Un disco de Windows de mentira: lo que hay y lo que se abre."""
    hay = {"C:\\Users\\yo\\Downloads\\manual.pdf": "archivo", "C:\\Users\\yo\\Downloads\\juego.exe": "archivo",
           "C:\\Users\\yo\\Downloads\\a.lnk": "archivo", "C:\\Users\\yo\\Downloads\\hoja.xlsm": "archivo",
           "C:\\Users\\yo\\Downloads": "carpeta", "C:\\Users\\yo\\Downloads\\fotos, 2024": "carpeta"}
    abiertos, lanzados = [], []
    monkeypatch.setattr(agente.os.path, "isfile", lambda r: hay.get(r) == "archivo")
    monkeypatch.setattr(agente.os.path, "isdir", lambda r: hay.get(r) == "carpeta")
    monkeypatch.setattr(agente.os, "startfile", abiertos.append, raising=False)
    monkeypatch.setattr(agente.subprocess, "Popen", lambda args, **k: lanzados.append(args))
    return abiertos, lanzados


def test_un_pdf_se_abre_con_su_programa_y_una_carpeta_como_con_doble_clic(agente, disco):
    abiertos, lanzados = disco
    assert agente.abrir_pedido({"tipo": "archivo", "ruta": "C:\\Users\\yo\\Downloads\\manual.pdf"}) is True
    # Como la manda el hub: con la barra al final. Y con una coma en el nombre,
    # que `explorer.exe` leería como separador de sus opciones.
    assert agente.abrir_pedido({"tipo": "archivo", "ruta": "C:\\Users\\yo\\Downloads\\"}) is True
    assert agente.abrir_pedido({"tipo": "archivo", "ruta": "C:\\Users\\yo\\Downloads\\fotos, 2024\\"}) is True
    assert abiertos == ["C:\\Users\\yo\\Downloads\\manual.pdf", "C:\\Users\\yo\\Downloads",
                        "C:\\Users\\yo\\Downloads\\fotos, 2024"]
    assert lanzados == []


@pytest.mark.parametrize("ruta", [
    "C:\\Users\\yo\\Downloads\\juego.exe", "C:\\Users\\yo\\Downloads\\a.lnk", "C:\\Users\\yo\\Downloads\\hoja.xlsm",
    "C:\\Users\\yo\\Downloads\\no-esta.pdf", "\\\\servidor\\c$\\x.pdf", "\\\\?\\C:\\x.pdf", "Downloads\\manual.pdf",
    "C:\\Users\\yo\\Downloads\\manual.pdf:flujo.exe", "C:/Users/yo/Downloads/manual.pdf",
    "C:\\Users\\yo\\Downloads\\..\\Downloads\\juego.exe",
])
def test_un_ejecutable_un_acceso_directo_o_una_ruta_rara_no_se_abre(agente, disco, ruta):
    abiertos, lanzados = disco
    assert agente.abrir_pedido({"tipo": "archivo", "ruta": ruta}) is False
    assert abiertos == [] and lanzados == []


def test_la_lista_de_extensiones_no_lleva_nada_que_se_ejecute(agente):
    for mala in (".exe", ".bat", ".cmd", ".vbs", ".js", ".wsf", ".hta", ".lnk", ".url", ".msi", ".reg", ".scr",
                 ".jar", ".appref-ms", ".settingcontent-ms", ".library-ms", ".docm", ".xlsm", ".pptm", ".doc",
                 ".xls", ".ppt", ".html", ".svg", ".ps1", ".com", ".pif", ".cpl"):
        assert mala not in agente.EXTENSIONES_DE_VER


def test_un_tipo_desconocido_no_abre_nada(agente):
    assert agente.abrir_pedido({"tipo": "programa", "ruta": "C:\\Windows\\notepad.exe"}) is False
    assert agente.ABIERTAS == []
