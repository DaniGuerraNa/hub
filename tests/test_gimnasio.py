"""La app de gimnasio como herramienta opcional del hub (decisión 499), y lo
común de los kits con servicio que comparte con el laboratorio (500).

Lo que se protege: que apagada —como viene— no salga en ningún menú ni se le
pregunte nada; que sólo cuente como viva la app que dice ser ella, y que de su
salud sólo pasen la versión, si tiene con qué estimar y su puerto de fuera
(nunca el de casa, ni nada de lo que registra); que «Preparar con Claude» la
traiga del catálogo de kits del hub (es pública: sin pedir una dirección); que
publicarla siempre pida permiso y nunca publique el puerto de casa; y que el
laboratorio, ya sobre la misma pieza, siga diciendo lo mismo.
"""

from __future__ import annotations

import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from hub import api, componentes, gimnasio, informes_esquema, kit_servicio, kits, navegacion, opcionales, web
from test_arquitecturas import ventanas  # noqa: F401  (fixture)
from test_puente import de_fuera_con_alta  # noqa: F401  (fixture)

SRC = Path(__file__).resolve().parents[1] / "src" / "hub"
ORIGEN = {"origin": "http://127.0.0.1:8787"}

#: Lo que contesta la app de verdad (`GET /api/salud`, 0.5.0), con lo que el
#: hub no debe dejar pasar (`ultima_copia`, `ok`).
SALUD = {"ok": True, "programa": "registro-gym", "version": "0.5.0", "claude": True, "estimador": True,
         "ultima_copia": "2026-12-10", "fuera": {"puerto": 8843}}


@pytest.fixture
def cliente():
    return TestClient(web.app)


@pytest.fixture
def encendida():
    opcionales.poner("gimnasio", True)


class _App(BaseHTTPRequestHandler):
    salud: dict = {}
    vistos: list = []

    def do_GET(self):  # noqa: N802
        type(self).vistos.append((self.command, self.path))
        crudo = json.dumps(self.salud).encode() if self.path == "/api/salud" else b"{}"
        self.send_response(200 if self.path == "/api/salud" else 404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(crudo)))
        self.end_headers()
        self.wfile.write(crudo)

    def log_message(self, *a):
        pass


@pytest.fixture
def app_falsa(monkeypatch):
    servidores: list = []

    def montar(salud=None):
        manejador = type("A", (_App,), {"salud": SALUD if salud is None else salud, "vistos": []})
        servidor = ThreadingHTTPServer(("127.0.0.1", 0), manejador)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        servidores.append(servidor)
        monkeypatch.setenv("REGISTRO_GYM_PUERTO", str(servidor.server_address[1]))
        return manejador
    yield montar
    for s in servidores:
        s.shutdown()
        s.server_close()


@pytest.fixture
def con_systemd(monkeypatch):
    from hub import salud
    monkeypatch.setattr(salud, "hay_systemd_de_usuario", lambda: True)


@pytest.fixture
def kit_en_disco(tmp_path, monkeypatch):
    carpeta = tmp_path / "registro-gym" / "0.5"
    carpeta.mkdir(parents=True)
    monkeypatch.setattr(gimnasio, "kit", lambda: carpeta)
    return carpeta


def _seccion(html: str, id_: str) -> str:
    trozo = html[html.index(f'id="{id_}"'):]
    return trozo[:trozo.index("</section>")]


# ───────────────────────────── apagada, no se nota ─────────────────────────────


def test_viene_apagada_marcada_como_experimental_y_se_enciende_por_su_cuenta():
    o = opcionales.OPCIONALES["gimnasio"]
    assert o.experimental and o.ruta == "/gimnasio" and o.icono == "pesa"
    assert not opcionales.encendida("gimnasio")
    assert opcionales.poner("gimnasio", True) == {"gimnasio"}
    assert not opcionales.encendida("arquitecturas")


def test_apagada_no_sale_en_los_menus_ni_en_el_mapa_de_la_guia_y_encendida_si(cliente):
    assert 'href="/gimnasio"' not in cliente.get("/reuniones").text
    assert "/gimnasio" not in json.dumps(cliente.get("/api/guia").json()["mapa"])
    herramientas = lambda rail: next(s for s in navegacion.con_cifras(rail)  # noqa: E731
                                     if s["clave"] == "herramientas")
    assert "/gimnasio" not in [p["ruta"] for p in herramientas({})["pantallas"]]
    opcionales.poner("gimnasio", True)
    assert 'href="/gimnasio"' in cliente.get("/reuniones").text
    assert "/gimnasio" in json.dumps(cliente.get("/api/guia").json()["mapa"])
    assert "/gimnasio" in [p["ruta"] for p in herramientas({"opcionales": ["gimnasio"]})["pantallas"]]


def test_la_guia_la_ofrece_con_su_marca_de_experimental_y_un_formulario_normal(cliente):
    html = cliente.get("/guia").text
    tarjeta = html[html.index('id="opcional-gimnasio"'):]
    tarjeta = tarjeta[:tarjeta.index("</form>")]
    assert "Gimnasio: apagado" in tarjeta and "Experimental" in tarjeta
    r = cliente.post("/opcionales", data={"clave": "gimnasio", "encendida": "si"}, headers=ORIGEN,
                     follow_redirects=False)
    assert r.status_code == 303 and opcionales.encendida("gimnasio")


def test_tecleada_a_mano_apagada_dice_donde_se_enciende_y_no_le_pregunta(cliente, monkeypatch):
    monkeypatch.setattr(gimnasio, "estado", lambda *a, **k: pytest.fail("apagada no se le pregunta"))
    r = cliente.get("/gimnasio")
    assert r.status_code == 200
    assert "Apagado en esta instalación" in r.text and 'href="/guia#opcionales"' in r.text


def test_el_rail_y_las_demas_pantallas_no_le_preguntan(cliente, encendida, monkeypatch):
    monkeypatch.setattr(gimnasio, "estado", lambda *a, **k: pytest.fail("sólo /gimnasio le pregunta"))
    for ruta in ("/", "/reuniones", "/guia"):
        assert cliente.get(ruta).status_code == 200, ruta


def test_solo_la_costura_de_lectura_le_pregunta_a_la_app():
    pregunta = re.compile(r"\bgimnasio\.estado\b|from\s+\.+gimnasio\s+import[^\n]*\bestado\b|\b_g\.estado\(")
    sin_docs = {str(a.relative_to(SRC)): re.sub(r'""".*?"""|#[^\n]*', "", a.read_text(encoding="utf-8"), flags=re.S)
                for a in SRC.rglob("*.py")}
    assert not sorted(n for n, codigo in sin_docs.items() if n != "gimnasio.py" and pregunta.search(codigo))
    # Le pregunta `api._kit_con_servicio`, por el módulo del kit: nadie más lo llama.
    assert sorted(n for n, codigo in sin_docs.items() if "_kit_con_servicio(" in codigo) == ["api.py"]


def test_sus_datos_no_viven_en_el_hub():
    """Lo que registra es de la app (499): el hub no abre su carpeta ni su base."""
    codigo = re.sub(r'""".*?"""|#[^\n]*', "", (SRC / "gimnasio.py").read_text(encoding="utf-8"), flags=re.S)
    for prohibido in ("registro.db", "registro-gym/", "REGISTRO_GYM_HOME", "sqlite", "open(", "HUB_HOME"):
        assert prohibido not in codigo, prohibido


# ───────────────────────────── qué deja pasar de su salud ─────────────────────────────


def test_contesta_con_su_version_su_estimador_y_su_puerto_de_fuera_y_nada_mas(app_falsa):
    falsa = app_falsa()
    e = gimnasio.estado()
    assert e == {"vivo": True, "motivo": None, "version": "0.5.0", "estimador": "listo", "fuera": 8843}
    assert set(e) <= set(gimnasio.CLAVES)
    assert falsa.vistos == [("GET", "/api/salud")]


def test_sin_claude_lo_dice(app_falsa):
    app_falsa({**SALUD, "claude": False, "estimador": False})
    assert gimnasio.estado()["estimador"] == "sin-claude"
    assert "no estima" in gimnasio.ESTIMADOR["sin-claude"]


def test_otro_programa_en_su_puerto_no_cuenta_como_la_app(app_falsa):
    app_falsa({**SALUD, "programa": "lab-arquitecturas"})
    e = gimnasio.estado()
    assert not e["vivo"] and e["motivo"] == "contesta otro programa, no la app de gimnasio"
    assert set(e) == {"vivo", "motivo"}


def test_una_version_un_estimador_o_un_puerto_de_fuera_raros_no_pasan(app_falsa):
    app_falsa({**SALUD, "version": "<script>", "estimador": "sí", "fuera": {"puerto": "8843"}})
    e = gimnasio.estado()
    assert e["vivo"] and "version" not in e and "estimador" not in e and "fuera" not in e


def test_un_puerto_de_fuera_que_es_el_de_casa_no_pasa(app_falsa):
    falsa = app_falsa()
    falsa.salud = {**SALUD, "fuera": {"puerto": gimnasio.puerto()}}
    e = gimnasio.estado()
    assert e["vivo"] and "fuera" not in e


def test_no_contesta_al_momento_si_no_hay_nadie_en_su_puerto():
    e = gimnasio.estado()
    assert not e["vivo"] and e["motivo"]


@pytest.mark.parametrize("valor,esperado", [("8811", 8811), ("abc", 8790), ("0", 8790), ("70000", 8790)])
def test_el_puerto_sale_de_su_variable_y_uno_raro_vale_el_de_siempre(monkeypatch, valor, esperado):
    monkeypatch.setenv("REGISTRO_GYM_PUERTO", valor)
    assert gimnasio.puerto() == esperado


def test_la_pieza_comun_no_deja_pasar_una_clave_que_su_kit_no_pidio(app_falsa):
    app_falsa({**SALUD, "secreto": "x", "profesor": {"claude": True}})
    e = kit_servicio.estado("registro-gym", gimnasio.puerto())
    assert set(e) == {"vivo", "motivo", "version", "fuera"}


# ───────────────────────────── la pantalla ─────────────────────────────


def test_desde_la_pc_contestando_se_ofrece_abrirla_en_pestana_aparte(cliente, encendida, app_falsa):
    app_falsa()
    html = cliente.get("/gimnasio").text
    assert re.search(rf'<a class="boton cta" href="{re.escape(gimnasio.direccion())}" target="_blank" '
                     r'rel="noopener">Abrir la app</a>', html)
    assert "En marcha" in html and "versión 0.5.0" in html and "Estima calorías y lee el plan" in html
    assert "<iframe" not in html and html.count('class="boton cta"') == 1
    assert 'id="instalar"' not in html and "2026-12-10" not in html


def test_desde_fuera_contestando_se_abre_por_su_puerto_de_fuera(de_fuera_con_alta, encendida,  # noqa: F811
                                                               app_falsa):
    from test_acceso import FUERA
    app_falsa()
    html = de_fuera_con_alta.get("/gimnasio").text
    assert re.search(rf'<a class="boton cta" href="https://{re.escape(FUERA)}:8843/" target="_blank" '
                     r'rel="noopener">Abrir la app</a>', html)
    assert "127.0.0.1:" not in html


def test_una_version_sin_puerto_de_fuera_lo_dice_desde_fuera(de_fuera_con_alta, encendida,  # noqa: F811
                                                            app_falsa):
    app_falsa({k: v for k, v in SALUD.items() if k != "fuera"})
    r = de_fuera_con_alta.get("/gimnasio")
    assert "Esta app sólo se abre en la PC donde corre" in r.text and 'id="fuera"' not in r.text


#: Lo que la persona no tiene que escribir nunca (C-0503): van en el encargo.
COMANDOS = ("<code>", "systemctl", "journalctl", "kit.sh", "install.sh", "REGISTRO_GYM_PUERTO", "bash ",
            "tailscale")


def test_sin_contestar_ofrece_preparar_con_claude_desde_el_catalogo(cliente, encendida, con_systemd):
    assert gimnasio.en_catalogo(), "es un kit público: está en el kits.yml del hub"
    assert kits.version_publicada("registro-gym") == "0.5"
    tarjeta = _seccion(cliente.get("/gimnasio").text, "instalar")
    assert 'name="nombre" value="gimnasio"' in tarjeta and "Preparar con Claude</button>" in tarjeta
    assert "lo trae del catálogo de kits" in tarjeta and "repositorio privado" not in tarjeta
    for comando in COMANDOS:
        assert comando not in tarjeta, comando


def test_publicarla_sale_con_el_kit_en_disco_y_siempre_pidiendo_permiso(cliente, encendida, app_falsa,
                                                                        kit_en_disco):
    app_falsa()
    tarjeta = _seccion(cliente.get("/gimnasio").text, "fuera")
    assert 'name="nombre" value="gimnasio-fuera"' in tarjeta and "(el 8843;" in tarjeta
    assert "Aquí siempre te pide permiso" in tarjeta and 'value="sin-preguntar"' not in tarjeta
    for comando in COMANDOS:
        assert comando not in tarjeta, comando


def test_con_una_version_publicada_mas_nueva_ofrece_actualizarla(cliente, encendida, app_falsa, monkeypatch):
    app_falsa({**SALUD, "version": "0.4.0"})
    monkeypatch.setattr(kits, "version_publicada", lambda id_kit, fresca=False: "0.5")
    tarjeta = _seccion(cliente.get("/gimnasio").text, "actualizar")
    assert "Corre la 0.4.0 y hay publicada la 0.5" in tarjeta and "Lo que registraste no se toca" in tarjeta
    assert 'name="nombre" value="gimnasio"' in tarjeta


# ───────────────────────────── «Preparar con Claude» ─────────────────────────────


def test_preparar_abre_claude_en_el_clon_con_el_encargo_del_catalogo_y_sin_enter(
        cliente, encendida, ventanas, monkeypatch):  # noqa: F811
    from hub import config
    monkeypatch.delenv("REGISTRO_GYM_PUERTO", raising=False)
    r = cliente.post("/componentes/preparar", data={"nombre": "gimnasio"}, headers=ORIGEN,
                     follow_redirects=False)
    assert r.headers["location"] == "/trabajo?session=hub&ventana=4"
    ruta, nombre, _, texto = ventanas[0]
    assert ruta == str(config.RAIZ_REPO) and nombre == "preparar-gimnasio" and not texto.endswith("\n")
    for frase in ("bash scripts/kit.sh instalar registro-gym", "install.sh\" --puerto 8790",
                  "--sin-servicio --puerto 8790", "systemctl --user restart registro-gym",
                  "http://127.0.0.1:8790/api/salud", '"programa": "registro-gym"', "la de kits.yml",
                  "no uses sudo", "Gimnasio del hub", "Volver a mirar"):
        assert frase in texto, frase
    assert "repositorio privado" not in texto and "kit.sh declarar" not in texto


def test_publicarla_abre_claude_en_el_kit_pidiendo_permiso_y_solo_con_su_puerto_de_fuera(
        cliente, encendida, ventanas, kit_en_disco, monkeypatch):  # noqa: F811
    monkeypatch.delenv("REGISTRO_GYM_PUERTO", raising=False)
    assert "gimnasio-fuera" in componentes.DE_RED
    cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                 data={"nombre": "gimnasio-fuera", "permisos": "sin-preguntar"})
    ruta, nombre, _, texto = ventanas[0]
    assert ruta == str(kit_en_disco) and nombre == "preparar-gimnasio-fuera"
    assert "--permission-mode manual" in texto and "bypassPermissions" not in texto
    for frase in ("http://127.0.0.1:8790/api/salud", "tailscale serve --bg --https=N http://127.0.0.1:N",
                  "Nunca publiques el puerto 8790", "Nunca tailscale funnel", "dado de alta"):
        assert frase in texto, frase


def test_apagada_preparar_no_abre_nada(cliente, ventanas):  # noqa: F811
    r = cliente.post("/componentes/preparar", data={"nombre": "gimnasio"}, headers=ORIGEN,
                     follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/gimnasio") and ventanas == []


def test_el_asistente_ve_sus_pasos_solo_encendida_y_sin_preguntarle(con_systemd, monkeypatch):
    monkeypatch.setattr(gimnasio, "estado", lambda *a, **k: pytest.fail("el asistente no le pregunta"))
    assert api.componentes()["gimnasio"] == {"encendida": False, "pantalla": "/gimnasio"}
    opcionales.poner("gimnasio", True)
    a = api.componentes()["gimnasio"]
    assert a["encendida"] and [p["id"] for p in a["pasos"]] == ["kit", "systemd"]


def test_sus_informes_de_preparar_no_se_pierden():
    for de in ("gimnasio", "gimnasio-fuera"):
        assert de in informes_esquema.PREPARABLES
        assert informes_esquema.limpiar({"clase": "preparar", "de": de, "resultado": "mal",
                                         "id": "c" * 32})["de"] == de


def test_hub_componentes_cuenta_el_gimnasio_y_su_ayuda_lo_nombra(con_systemd, capsys, monkeypatch):
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader
    ruta = Path(__file__).resolve().parents[1] / "semillas" / "asistente" / "bin" / "hub"
    cargador = SourceFileLoader("hub_cli_de_prueba_gimnasio", str(ruta))
    cli = module_from_spec(spec_from_loader(cargador.name, cargador))
    cargador.exec_module(cli)
    monkeypatch.setattr(gimnasio, "estado", lambda *a, **k: pytest.fail("el asistente no le pregunta"))
    monkeypatch.setattr(cli, "pedir", lambda camino, cuerpo=None: api.componentes())
    cli.cmd_componentes([])
    assert "gimnasio: herramienta opcional apagada" in capsys.readouterr().out
    opcionales.poner("gimnasio", True)
    cli.cmd_componentes([])
    salida = capsys.readouterr().out
    assert "gimnasio: sin preparar · /gimnasio" in salida and "El kit «registro-gym» está en esta máquina" in salida
    ayuda = re.sub(r"\s+", " ", cli.__doc__)
    assert "el laboratorio de arquitecturas y el gimnasio" in ayuda
    assert "/arquitecturas y /gimnasio" in re.sub(r"\s+", " ", cli.cmd_componentes.__doc__)
