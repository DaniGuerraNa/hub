"""El juego de colores del hub y de sus módulos (C-0561, decisión 498).

Lo que se comprueba aquí es el contrato con los módulos: qué archivos deja el
hub en `HUB_HOME/colores/`, con qué forma, y qué pasa cuando faltan o están
rotos. Que la interfaz nueva los pinte bien lo miran `test_interfaz.py` y
`test_css_componentes.py`.
"""

from __future__ import annotations

import json
import re
import threading

import pytest

from hub import colores, interfaz, web


def test_el_catalogo_de_la_interfaz_es_el_de_todo_el_hub():
    """Un solo catálogo: si la interfaz tuviera el suyo, un juego nuevo
    llegaría al hub y no a los módulos, o al revés."""
    assert interfaz.COLORES is colores.JUEGOS
    assert interfaz.DE_FABRICA == colores.DE_FABRICA
    assert colores.DE_FABRICA in colores.JUEGOS


def test_cada_juego_es_solo_colores():
    for clave, juego in colores.JUEGOS.items():
        assert re.fullmatch(r"[a-z][a-z0-9-]*", clave), clave
        for token, valor in juego.tokens.items():
            assert token.startswith("--") and not token.startswith(("--marco-", "--r-", "--letra-")), (clave, token)
            assert re.fullmatch(r"#[0-9a-f]{6}|rgba\(\d+,\d+,\d+,\.\d+\)", valor), (clave, token, valor)


def test_sin_archivo_el_de_todo_es_el_de_fabrica():
    assert not (colores.carpeta() / "elegido.json").exists()
    assert colores.elegido_global() == colores.DE_FABRICA


@pytest.mark.parametrize("contenido", ["", "no es json", "[]", '{"juego": 3}', '{"juego": "fosforito"}',
                                       '{"otra": "brasa"}'])
def test_un_elegido_roto_o_desconocido_cae_en_el_de_fabrica(contenido):
    colores.carpeta().mkdir(parents=True, exist_ok=True)
    (colores.carpeta() / "elegido.json").write_text(contenido, encoding="utf-8")
    assert colores.elegido_global() == colores.DE_FABRICA


def test_elegir_para_todo_lo_guarda_y_deja_el_catalogo_para_los_modulos():
    colores.poner_global("brasa")
    assert json.loads((colores.carpeta() / "elegido.json").read_text(encoding="utf-8")) == {"juego": "brasa"}
    assert colores.elegido_global() == "brasa"
    assert (colores.carpeta() / "juegos.css").is_file()
    # Sin temporales a medio escribir al lado.
    assert sorted(p.name for p in colores.carpeta().iterdir()) == ["elegido.json", "juegos.css"]


@pytest.mark.parametrize("clave", ["", "fosforito", "Brasa", "../brasa", None])
def test_para_todo_no_se_guarda_lo_que_no_esta_en_el_catalogo(clave):
    with pytest.raises(ValueError):
        colores.poner_global(clave)
    assert not colores.carpeta().exists()


def test_el_catalogo_exportado_tiene_un_bloque_por_juego_con_todos_sus_tokens():
    """La forma que leen los módulos (y la copia de Pizarra de cada uno):
    `[data-colores="<clave>"] { --token: valor; … }`, una declaración por
    línea, el de fábrica también como `:root`."""
    texto = (colores.exportar() / "juegos.css").read_text(encoding="utf-8")
    bloques = dict(re.findall(r'\[data-colores="([\w-]+)"\]\s*\{(.*?)\n\}', texto, re.S))
    assert list(bloques) == [colores.DE_FABRICA, *(c for c in colores.JUEGOS if c != colores.DE_FABRICA)]
    for clave, cuerpo in bloques.items():
        tokens = dict(re.findall(r"^\s*(--[\w-]+):\s*([^;]+);$", cuerpo, re.M))
        assert tokens == colores.JUEGOS[clave].tokens, clave
        assert "color-scheme: dark;" in cuerpo
    assert re.search(r'(?m)^:root, \[data-colores="' + colores.DE_FABRICA + r'"\] \{$', texto)
    # Lo que se exporta es lo mismo que pinta el hub: no hay dos versiones.
    assert colores.css() in texto


def test_exportar_no_toca_lo_que_eligio_quien_lo_usa():
    colores.poner_global("brasa")
    colores.exportar()
    assert colores.elegido_global() == "brasa"


def test_al_arrancar_la_web_deja_el_catalogo_para_los_modulos():
    from fastapi.testclient import TestClient
    assert not (colores.carpeta() / "juegos.css").exists()
    with TestClient(web.app):
        pass
    assert 'data-colores="brasa"' in (colores.carpeta() / "juegos.css").read_text(encoding="utf-8")


def test_si_no_puede_escribir_el_catalogo_la_web_arranca_igual(monkeypatch):
    from fastapi.testclient import TestClient

    def roto():
        raise PermissionError("sin permiso")
    monkeypatch.setattr(colores, "exportar", roto)
    with TestClient(web.app) as http:
        assert http.get("/guia").status_code == 200


def test_quien_lee_mientras_se_reescribe_nunca_ve_medio_archivo():
    """Un módulo sirve `juegos.css` en cada carga: si lo pilla a mitad de
    escribir, esa carga sale sin colores."""
    colores.exportar()
    entero = (colores.carpeta() / "juegos.css").read_text(encoding="utf-8")
    parar = threading.Event()
    vistos: list[str] = []

    def leer():
        while not parar.is_set():
            vistos.append((colores.carpeta() / "juegos.css").read_text(encoding="utf-8"))

    hilo = threading.Thread(target=leer)
    hilo.start()
    try:
        for _ in range(60):
            colores.exportar()
    finally:
        parar.set()
        hilo.join()
    assert vistos and all(v == entero for v in vistos)


def test_un_elegido_que_es_una_tuberia_o_un_enlace_no_cuelga_ni_se_sigue(tmp_path):
    """Lo lee `hub-web` en cada pantalla: una tubería ahí colgaba la petición."""
    colores.carpeta().mkdir(parents=True, exist_ok=True)
    ajeno = tmp_path / "ajeno.json"
    ajeno.write_text('{"juego": "brasa"}', encoding="utf-8")
    (colores.carpeta() / "elegido.json").symlink_to(ajeno)
    assert colores.elegido_global() == colores.DE_FABRICA
    (colores.carpeta() / "elegido.json").unlink()
    import os
    os.mkfifo(colores.carpeta() / "elegido.json")
    hecho: list[str] = []
    hilo = threading.Thread(target=lambda: hecho.append(colores.elegido_global()), daemon=True)
    hilo.start()
    hilo.join(3)
    assert hecho == [colores.DE_FABRICA]
