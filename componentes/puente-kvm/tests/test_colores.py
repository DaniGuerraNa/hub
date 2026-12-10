"""Los colores del puente son los del hub (decisión 498 del hub, C-0561).

El hub deja su catálogo en `HUB_HOME/colores/` (`juegos.css` y `elegido.json`);
el puente lo lee desde su servidor y lo sirve en su origen. Sin él, su copia
de Pizarra. Lo que se ve se mide en `test_navegador_colores.py`.
"""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from puente_kvm import colores, config
from puente_kvm.app import crear_app
from puente_kvm.movil import crear_app_movil
from puente_kvm.simulador import Simulador

AQUI = Path(__file__).resolve().parent.parent / "src" / "puente_kvm"

JUEGOS = """/* lo deja el hub */
:root, [data-colores="pizarra"] {
  --lienzo: #11161d;
  --acento: #4fbcd4;
}
[data-colores="brasa"] {
  --lienzo: #141318;
  --acento: #f2b880;
}
"""


def _hub(juegos: str | None = JUEGOS, elegido: str | None = None) -> Path:
    carpeta = Path(os.environ["HUB_HOME"]) / "colores"
    carpeta.mkdir(parents=True, exist_ok=True)
    if juegos is not None:
        (carpeta / "juegos.css").write_text(juegos, encoding="utf-8")
    if elegido is not None:
        (carpeta / "elegido.json").write_text(json.dumps({"juego": elegido}), encoding="utf-8")
    return carpeta


def test_sin_el_hub_usa_su_copia_de_pizarra():
    assert colores.hoja() == colores.COPIA.read_text(encoding="utf-8")
    assert colores.para_la_pagina() == {"hub": "pizarra", "juegos": [{"clave": "pizarra", "nombre": "Pizarra"}],
                                        "claves": "pizarra"}


def test_con_el_hub_sirve_su_catalogo_y_el_que_eligio():
    _hub(elegido="brasa")
    assert colores.hoja() == JUEGOS
    datos = colores.para_la_pagina()
    assert datos["hub"] == "brasa" and datos["claves"] == "pizarra brasa"
    assert [j["nombre"] for j in datos["juegos"]] == ["Pizarra", "Brasa"]


def test_un_elegido_que_no_esta_en_el_catalogo_o_roto_vale_pizarra():
    carpeta = _hub(elegido="fosforito")
    assert colores.para_la_pagina()["hub"] == "pizarra"
    (carpeta / "elegido.json").write_text("{roto", encoding="utf-8")
    assert colores.para_la_pagina()["hub"] == "pizarra"


def test_una_hoja_vacia_rara_o_enorme_no_se_sirve():
    for raro in ("", "body { color: red }", "[data-colores=\"x\"] {" + " " * (colores.TOPE + 1) + "}"):
        _hub(raro)
        assert colores.hoja() == colores.COPIA.read_text(encoding="utf-8"), raro[:30]


def test_la_copia_es_un_juego_completo_con_la_forma_del_hub():
    copia = colores.COPIA.read_text(encoding="utf-8")
    assert colores.juegos(copia) == ["pizarra"]
    tokens = re.findall(r"^\s*(--[\w-]+):", copia, re.M)
    for t in ("--lienzo", "--lienzo-hondo", "--superficie", "--superficie2", "--elevado", "--velo", "--borde",
              "--texto", "--texto-2", "--texto-3", "--texto-4", "--acento", "--acento-tinta", "--acento-hover",
              "--ok", "--espera", "--riesgo", "--neutro"):
        assert t in tokens, t


def test_el_puente_no_escribe_en_la_carpeta_del_hub():
    """Nunca: el catálogo es del hub (decisión 498)."""
    fuente = (AQUI / "colores.py").read_text(encoding="utf-8")
    assert not re.search(r"write_text|write_bytes|open\([^)]*['\"][wa]|mkdir|unlink|os\.replace|rename\(", fuente)
    colores.para_la_pagina()
    assert not (Path(os.environ["HUB_HOME"])).exists()


def test_la_web_y_el_telefono_sirven_los_colores_en_su_origen():
    _hub(elegido="brasa")
    app = crear_app(Simulador(lineas=["x"]), hosts={"testserver"})
    with TestClient(app) as http:
        r = http.get("/colores.css")
        assert r.status_code == 200 and r.text == JUEGOS and r.headers["content-type"].startswith("text/css")
        assert r.headers["cache-control"] == "no-cache"
        html = http.get("/panel").text
        assert '<html lang="es" data-colores="brasa" data-colores-hub="brasa" data-juegos="pizarra brasa">' in html
        assert html.index('src="/static/colores.js') < html.index('href="/colores.css"') < html.index("/static/app.css")
        assert 'data-colores-elegir' in http.get("/ajustes").text
        tel = TestClient(crear_app_movil(app))
        r = tel.get("/movil/colores.css")
        assert r.status_code == 200 and r.text == JUEGOS
        assert tel.get("/movil/colores.js").status_code == 200


def test_app_css_no_trae_ni_un_color_escrito():
    """Los colores son los del hub: uno escrito aquí no cambiaría con el juego.
    Sólo la sombra de lo que flota (el diálogo, los avisos, los menús)."""
    css = re.sub(r"/\*.*?\*/", "", (AQUI / "static" / "app.css").read_text(encoding="utf-8"), flags=re.S)
    culpables = [d.strip() for d in re.split(r"[;{}]", css)
                 if re.search(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(", d) and not d.strip().startswith("box-shadow")]
    assert not culpables, culpables


def test_la_terminal_toma_fondo_cursor_y_seleccion_de_los_colores():
    js = (AQUI / "static" / "espacio.js").read_text(encoding="utf-8")
    tema = js.split("theme: {")[1].split("},")[0]
    assert "background:" not in tema and "cursor:" not in tema and "selectionBackground" not in tema
    assert "...deLaPagina()" in tema and "'puente-colores'" in js


# ── lo que no se sirve aunque esté en la carpeta (revisión de C-0561) ────────

MALICIOSA = '[data-colores="x"] {\n  --lienzo: #000;\n}\n</style><script>alert(1)</script><style>\n'


@pytest.mark.parametrize("hoja", [
    MALICIOSA,
    '@import "https://otro.example/x.css";\n[data-colores="x"] {\n  --lienzo: #000;\n}\n',
    '[data-colores="x"] {\n  --lienzo: url(https://otro.example/x.png);\n}\n',
    '[data-colores="x"] {\n  --lienzo: #000;\n}\nbody { display: none }\n',
    '# [data-colores="x"]\nclave=secreta\n',
])
def test_una_hoja_que_no_es_solo_bloques_de_tokens_no_se_sirve(hoja):
    _hub(hoja)
    assert colores.hoja() == colores.COPIA.read_text(encoding="utf-8")


def test_un_enlace_en_lugar_de_la_hoja_no_se_sigue(tmp_path):
    ajeno = tmp_path / "ajeno.css"
    ajeno.write_text(JUEGOS, encoding="utf-8")
    carpeta = _hub(None)
    (carpeta / "juegos.css").symlink_to(ajeno)
    assert colores.hoja() == colores.COPIA.read_text(encoding="utf-8")


def test_una_tuberia_en_lugar_de_la_hoja_no_cuelga():
    import threading
    carpeta = _hub(None)
    os.mkfifo(carpeta / "juegos.css")
    os.mkfifo(carpeta / "elegido.json")
    hecho = []
    hilo = threading.Thread(target=lambda: hecho.append(colores.para_la_pagina()), daemon=True)
    hilo.start()
    hilo.join(3)
    assert hecho and hecho[0]["hub"] == "pizarra"
    assert colores.hoja() == colores.COPIA.read_text(encoding="utf-8")


def test_una_hoja_buena_con_comentarios_y_color_scheme_si_se_sirve():
    texto = (Path(__file__).parent / "colores_del_hub.css").read_text(encoding="utf-8")
    _hub(texto)
    assert colores.hoja() == texto
