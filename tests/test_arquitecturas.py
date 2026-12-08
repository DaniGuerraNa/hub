"""El laboratorio de arquitecturas como herramienta opcional del hub (decisión 492).

Lo que se protege: que apagado —como viene— no salga en ningún menú ni se le
pregunte nada; que sólo cuente como vivo el programa que dice ser él, y que de
su salud sólo pasen la versión, si el profesor tiene `claude` y su puerto de
fuera; que su dirección de casa sólo se dé desde la PC donde corre y, desde
otro aparato, sólo el enlace a su puerto de fuera por el nombre por el que se
entró (493); que «Preparar con Claude» salga donde hay una terminal a mano; que
publicarlo siempre pida permiso y nunca publique el puerto de casa; y que su
repositorio privado se declare por la puerta de los kits, con las credenciales
de git de la persona, sin que su dirección quede nunca en lo que se publica.
"""

from __future__ import annotations

import json
import re
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from hub import api, arquitecturas, componentes, config, informes_esquema, kits, navegacion, opcionales, web
from test_puente import de_fuera_con_alta  # noqa: F401  (fixture)

SRC = Path(__file__).resolve().parents[1] / "src" / "hub"
ORIGEN = {"origin": "http://127.0.0.1:8787"}

#: Lo que contesta el laboratorio de verdad (`GET /api/salud`, kit 0.1).
SALUD = {"programa": "lab-arquitecturas", "version": "0.1", "profesor": {"claude": True}}


@pytest.fixture
def cliente():
    return TestClient(web.app)


@pytest.fixture
def encendido():
    opcionales.poner("arquitecturas", True)


class _Lab(BaseHTTPRequestHandler):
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
def lab_falso(monkeypatch):
    servidores: list = []

    def montar(salud=None):
        manejador = type("L", (_Lab,), {"salud": SALUD if salud is None else salud, "vistos": []})
        servidor = ThreadingHTTPServer(("127.0.0.1", 0), manejador)
        threading.Thread(target=servidor.serve_forever, daemon=True).start()
        servidores.append(servidor)
        monkeypatch.setenv("ARQUITECTURAS_PUERTO", str(servidor.server_address[1]))
        return manejador
    yield montar
    for s in servidores:
        s.shutdown()
        s.server_close()


@pytest.fixture
def con_systemd(monkeypatch):
    from hub import salud
    monkeypatch.setattr(salud, "hay_systemd_de_usuario", lambda: True)


# ───────────────────────────── apagada, no se nota ─────────────────────────────


def test_viene_apagada_marcada_como_experimental_y_se_enciende_por_su_cuenta():
    o = opcionales.OPCIONALES["arquitecturas"]
    assert o.experimental and o.ruta == "/arquitecturas"
    assert not opcionales.OPCIONALES["estudio"].experimental
    assert "arquitecturas" not in opcionales.EXPERIMENTALES
    assert not opcionales.encendida("arquitecturas")
    assert opcionales.poner("arquitecturas", True) == {"arquitecturas"}
    assert not opcionales.encendida("estudio")


def test_apagada_no_sale_en_los_menus_ni_en_el_mapa_de_la_guia_y_encendida_si(cliente):
    assert 'href="/arquitecturas"' not in cliente.get("/reuniones").text
    assert "/arquitecturas" not in json.dumps(cliente.get("/api/guia").json()["mapa"])
    herramientas = lambda rail: next(s for s in navegacion.con_cifras(rail)  # noqa: E731
                                     if s["clave"] == "herramientas")
    assert "/arquitecturas" not in [p["ruta"] for p in herramientas({})["pantallas"]]
    opcionales.poner("arquitecturas", True)
    assert 'href="/arquitecturas"' in cliente.get("/reuniones").text
    assert "/arquitecturas" in json.dumps(cliente.get("/api/guia").json()["mapa"])
    rail = {"opcionales": ["arquitecturas"]}
    assert "/arquitecturas" in [p["ruta"] for p in herramientas(rail)["pantallas"]]


def test_la_guia_la_ofrece_con_su_marca_de_experimental_y_un_formulario_normal(cliente):
    html = cliente.get("/guia").text
    tarjeta = html[html.index('id="opcional-arquitecturas"'):]
    tarjeta = tarjeta[:tarjeta.index("</form>")]
    assert "Laboratorio de arquitecturas: apagado" in tarjeta and "Experimental" in tarjeta
    assert "repositorio" in tarjeta
    r = cliente.post("/opcionales", data={"clave": "arquitecturas", "encendida": "si"},
                     headers=ORIGEN, follow_redirects=False)
    assert r.status_code == 303 and opcionales.encendida("arquitecturas")


def test_tecleada_a_mano_apagada_dice_donde_se_enciende_y_no_le_pregunta(cliente, monkeypatch):
    monkeypatch.setattr(arquitecturas, "estado", lambda *a, **k: pytest.fail("apagado no se le pregunta"))
    r = cliente.get("/arquitecturas")
    assert r.status_code == 200
    assert "Apagado en esta instalación" in r.text and 'href="/guia#opcionales"' in r.text


def test_el_rail_y_las_demas_pantallas_no_le_preguntan(cliente, encendido, monkeypatch):
    monkeypatch.setattr(arquitecturas, "estado", lambda *a, **k: pytest.fail("sólo /arquitecturas le pregunta"))
    for ruta in ("/", "/reuniones", "/guia"):
        assert cliente.get(ruta).status_code == 200, ruta


def test_solo_la_costura_de_lectura_le_pregunta_al_laboratorio():
    pregunta = re.compile(r"\barquitecturas\.estado\b|from\s+\.+arquitecturas\s+import[^\n]*\bestado\b"
                          r"|\b_a\.estado\(")
    fuera = []
    for a in SRC.rglob("*.py"):
        codigo = re.sub(r'""".*?"""|#[^\n]*', "", a.read_text(encoding="utf-8"), flags=re.S)
        if a.name not in ("api.py", "arquitecturas.py") and pregunta.search(codigo):
            fuera.append(str(a.relative_to(SRC)))
    assert not fuera, fuera


# ───────────────────────────── la pregunta al laboratorio ─────────────────────────────


def test_contesta_con_su_version_y_su_profesor_y_nada_mas(lab_falso):
    falso = lab_falso({**SALUD, "ruta": "/SECRETO", "misiones": ["SECRETO"]})
    e = arquitecturas.estado()
    assert e == {"vivo": True, "motivo": None, "version": "0.1", "profesor": "listo"}
    assert set(e) <= set(arquitecturas.CLAVES)
    assert falso.vistos == [("GET", "/api/salud")]


def test_sin_claude_el_profesor_lo_dice(lab_falso):
    lab_falso({**SALUD, "profesor": {"claude": False}})
    assert arquitecturas.estado()["profesor"] == "sin-claude"


def test_otro_programa_en_su_puerto_no_cuenta_como_el_laboratorio(lab_falso):
    lab_falso({"vivo": True, "version": "0.16"})
    e = arquitecturas.estado()
    assert e["vivo"] is False and e["motivo"] == "contesta otro programa, no el laboratorio"


def test_una_version_o_un_profesor_raros_no_pasan(lab_falso):
    lab_falso({"programa": "lab-arquitecturas", "version": "0.1 SECRETO", "profesor": "listo"})
    e = arquitecturas.estado()
    assert e == {"vivo": True, "motivo": None}


def test_no_contesta_al_momento_si_no_hay_nadie_en_su_puerto():
    antes = time.monotonic()
    e = arquitecturas.estado()
    assert time.monotonic() - antes < 1
    assert e == {"vivo": False, "motivo": "no hay nada escuchando en su puerto"}


def test_en_las_pruebas_nunca_le_pregunta_al_laboratorio_de_verdad():
    assert arquitecturas.puerto() == 1


@pytest.mark.parametrize("valor, esperado", [("8822", 8822), ("", 8799), ("no", 8799), ("70000", 8799)])
def test_el_puerto_sale_de_su_variable_y_uno_raro_vale_el_de_siempre(monkeypatch, valor, esperado):
    monkeypatch.setenv("ARQUITECTURAS_PUERTO", valor)
    assert arquitecturas.puerto() == esperado
    assert arquitecturas.direccion() == f"http://127.0.0.1:{esperado}"


# ───────────────────────────── la pantalla ─────────────────────────────


def test_desde_la_pc_contestando_se_ofrece_abrirlo_en_pestana_aparte(cliente, encendido, lab_falso):
    lab_falso()
    html = cliente.get("/arquitecturas").text
    base = arquitecturas.direccion()
    assert re.search(rf'<a class="boton cta" href="{re.escape(base)}" target="_blank" rel="noopener">'
                     r"Abrir el laboratorio</a>", html)
    assert "En marcha" in html and "versión 0.1" in html and "El profesor está listo" in html
    assert "<iframe" not in html and html.count('class="boton cta"') == 1
    assert 'id="instalar"' not in html


def test_desde_fuera_se_ve_como_esta_pero_no_se_ofrece_abrir(de_fuera_con_alta, encendido,  # noqa: F811
                                                            lab_falso):
    lab_falso()
    r = de_fuera_con_alta.get("/arquitecturas")
    assert r.status_code == 200 and "En marcha" in r.text
    assert "Abrir el laboratorio" not in r.text and "127.0.0.1:" not in r.text
    assert "direccion" not in api.arquitecturas(local=False)


#: Lo que la persona no tiene que escribir nunca (C-0503): van en el encargo.
COMANDOS = ("<code>", "systemctl", "journalctl", "kit.sh", "install.sh", "ARQUITECTURAS_PUERTO", "bash ",
            "ls-remote", "gh auth")


def _instalar(html: str) -> str:
    trozo = html[html.index('id="instalar"'):]
    return trozo[:trozo.index("</section>")]


def test_sin_contestar_y_sin_kit_ofrece_preparar_con_claude_porque_es_privado(cliente, encendido, con_systemd):
    """De fábrica no está en el catálogo —su repositorio es privado—, y aun
    así se ofrece el botón: la sesión pide la dirección y lo declara."""
    assert not arquitecturas.en_catalogo()
    r = cliente.get("/arquitecturas")
    assert "No contesta" in r.text and "Cuando conteste" in r.text
    tarjeta = _instalar(r.text)
    assert 'action="/componentes/preparar"' in tarjeta and 'name="nombre" value="arquitecturas"' in tarjeta
    assert "te pedirá la dirección del repositorio" in tarjeta
    assert re.search(r'class="prep-paso\s+siguiente" id="prep-kit"', tarjeta)
    for comando in COMANDOS:
        assert comando not in tarjeta, comando


def test_desde_fuera_con_la_terminal_cerrada_ve_los_pasos_y_por_que_no_hay_boton(  # noqa: F811
        de_fuera_con_alta, encendido, con_systemd):
    tarjeta = _instalar(de_fuera_con_alta.get("/arquitecturas").text)
    assert 'id="prep-kit"' in tarjeta and "Preparar con Claude</button>" not in tarjeta
    assert "hace falta la terminal remota abierta" in tarjeta and 'href="/acceso"' in tarjeta


def test_desde_fuera_con_la_terminal_remota_abierta_sale_preparar(  # noqa: F811
        de_fuera_con_alta, encendido, con_systemd, monkeypatch):
    """El tester con el hub en un servidor nunca es «de casa» (493): la
    ventana nace en el servidor y la lanza con Enter por la terminal web, que
    ya le exige aparato e interruptor."""
    from hub import acceso
    monkeypatch.setattr(acceso, "_terminal_remota", True)
    tarjeta = _instalar(de_fuera_con_alta.get("/arquitecturas").text)
    assert "Preparar con Claude</button>" in tarjeta and 'name="nombre" value="arquitecturas"' in tarjeta
    assert "terminal remota" not in tarjeta


# ───────────────────────────── abrirlo desde fuera (493) ─────────────────────────────

#: Lo que contesta el laboratorio 0.2: además, el puerto de su segundo socket.
SALUD_FUERA = {**SALUD, "version": "0.2", "fuera": {"puerto": 8841}}


def test_su_salud_trae_el_puerto_de_fuera_y_solo_si_es_un_puerto(lab_falso, monkeypatch):
    lab_falso(SALUD_FUERA)
    assert arquitecturas.estado()["fuera"] == 8841
    for raro in ("8841", True, 0, 70000, None, [8841], {"puerto": "8841"}):
        lab_falso({**SALUD, "fuera": {"puerto": raro} if not isinstance(raro, dict) else raro})
        assert "fuera" not in arquitecturas.estado(), raro


def test_un_puerto_de_fuera_que_es_el_de_casa_no_pasa(lab_falso):
    """Es el que se publica en la red privada: el de casa no pregunta por el
    aparato, y publicarlo abriría el laboratorio a cualquiera de la red."""
    falso = lab_falso()
    falso.salud = {**SALUD, "fuera": {"puerto": arquitecturas.puerto()}}
    e = arquitecturas.estado()
    assert e["vivo"] and "fuera" not in e


def test_desde_fuera_contestando_se_abre_por_su_puerto_de_fuera_y_el_nombre_por_el_que_se_entro(  # noqa: F811
        de_fuera_con_alta, encendido, lab_falso):
    from test_acceso import FUERA
    lab_falso(SALUD_FUERA)
    html = de_fuera_con_alta.get("/arquitecturas").text
    assert re.search(rf'<a class="boton cta" href="https://{re.escape(FUERA)}:8841/" target="_blank" '
                     r'rel="noopener">Abrir el laboratorio</a>', html)
    assert "127.0.0.1:" not in html and html.count('class="boton cta"') == 1


def test_el_enlace_de_fuera_nunca_sale_desde_casa_ni_sin_un_nombre_de_fuera(lab_falso, encendido):
    lab_falso(SALUD_FUERA)
    assert "abrir_fuera" not in api.arquitecturas(local=True, nombre_de_fuera="hub.ejemplo.ts.net")
    assert "abrir_fuera" not in api.arquitecturas(local=False)
    assert api.arquitecturas(local=False, nombre_de_fuera="hub.ejemplo.ts.net")["abrir_fuera"] == \
        "https://hub.ejemplo.ts.net:8841/"


def test_una_version_sin_puerto_de_fuera_dice_que_hay_que_actualizarla(de_fuera_con_alta, encendido,  # noqa: F811
                                                                       lab_falso):
    lab_falso()
    r = de_fuera_con_alta.get("/arquitecturas")
    assert "Abrir el laboratorio</a>" not in r.text and "127.0.0.1:" not in r.text
    assert "Este laboratorio sólo se abre en la PC donde corre: no tiene puerto para otros aparatos" in r.text
    assert 'id="fuera"' not in r.text


def _fuera(html: str) -> str:
    trozo = html[html.index('id="fuera"'):]
    return trozo[:trozo.index("</section>")]


@pytest.fixture
def kit_en_disco(tmp_path, monkeypatch):
    carpeta = tmp_path / "lab-arquitecturas" / "0.2"
    carpeta.mkdir(parents=True)
    monkeypatch.setattr(arquitecturas, "kit", lambda: carpeta)
    return carpeta


def test_publicarlo_sale_con_la_terminal_a_mano_y_siempre_pidiendo_permiso(  # noqa: F811
        de_fuera_con_alta, encendido, lab_falso, kit_en_disco, monkeypatch):
    from hub import acceso
    lab_falso(SALUD_FUERA)
    tarjeta = _fuera(de_fuera_con_alta.get("/arquitecturas").text)
    assert "Preparar con Claude</button>" not in tarjeta and 'href="/acceso"' in tarjeta
    monkeypatch.setattr(acceso, "_terminal_remota", True)
    tarjeta = _fuera(de_fuera_con_alta.get("/arquitecturas").text)
    assert 'name="nombre" value="arquitecturas-fuera"' in tarjeta and "Preparar con Claude</button>" in tarjeta
    assert "Aquí siempre te pide permiso" in tarjeta and 'value="sin-preguntar"' not in tarjeta
    for comando in COMANDOS + ("tailscale",):
        assert comando not in tarjeta, comando


def test_sin_el_kit_en_disco_no_se_ofrece_publicarlo(cliente, encendido, lab_falso):
    lab_falso(SALUD_FUERA)
    assert 'id="fuera"' not in cliente.get("/arquitecturas").text


def test_publicarlo_abre_claude_en_el_kit_pidiendo_permiso_y_solo_con_su_puerto_de_fuera(
        cliente, encendido, ventanas, kit_en_disco, monkeypatch):
    monkeypatch.delenv("ARQUITECTURAS_PUERTO", raising=False)
    assert "arquitecturas-fuera" in componentes.DE_RED
    r = cliente.post("/componentes/preparar", headers=ORIGEN, follow_redirects=False,
                     data={"nombre": "arquitecturas-fuera", "permisos": "sin-preguntar"})
    assert r.headers["location"].startswith("/trabajo?session=hub&ventana=4")
    ruta, nombre, _, texto = ventanas[0]
    assert ruta == str(kit_en_disco) and nombre == "preparar-arquitecturas-fuera"
    assert "--permission-mode manual" in texto and "bypassPermissions" not in texto
    for frase in ("http://127.0.0.1:8799/api/salud", '"fuera": {"puerto": N}',
                  "tailscale serve --bg --https=N http://127.0.0.1:N", "tailscale serve status",
                  "Nunca publiques el puerto 8799", "Nunca tailscale funnel", "0.0.0.0", "no uses sudo",
                  "pantalla Acceso", "dado de alta"):
        assert frase in texto, frase


def test_publicarlo_sin_el_kit_instalado_no_abre_nada(cliente, encendido, ventanas, monkeypatch):
    monkeypatch.setattr(arquitecturas, "kit", lambda: None)
    r = cliente.post("/componentes/preparar", data={"nombre": "arquitecturas-fuera"}, headers=ORIGEN,
                     follow_redirects=False)
    assert r.headers["location"].startswith("/arquitecturas") and ventanas == []


def test_el_estudio_no_se_publica():
    """Su web crea y corre apps con Claude: publicarla es otra decisión (493)."""
    assert not componentes.KITS_CON_SERVICIO["estudio"].publicable
    assert "estudio-fuera" not in componentes.ENCARGOS and "estudio-fuera" not in componentes.DE_RED
    with pytest.raises(KeyError):
        componentes._encargo("estudio-fuera")


def test_con_una_version_publicada_mas_nueva_ofrece_actualizarlo(cliente, encendido, lab_falso, monkeypatch):
    lab_falso()
    monkeypatch.setattr(kits, "version_publicada", lambda id_kit, fresca=False: "0.3")
    trozo = cliente.get("/arquitecturas").text
    trozo = trozo[trozo.index('id="actualizar"'):]
    assert "0.3" in trozo and 'name="nombre" value="arquitecturas"' in trozo


# ───────────────────────────── preparar con Claude ─────────────────────────────


@pytest.fixture
def ventanas(monkeypatch):
    from hub import agentes, slots, tmux

    abiertas: list = []
    monkeypatch.setattr(slots, "abrir_en", lambda ruta, nombre, sesion, texto: abiertas.append(
        (ruta, nombre, sesion, agentes.linea_completa(texto))) or "%9")
    monkeypatch.setattr(tmux, "listar_paneles", lambda: [{"pane_id": "%9", "window_idx": 4}])
    return abiertas


def test_preparar_abre_claude_en_el_clon_con_el_encargo_del_repo_privado_y_sin_enter(
        cliente, encendido, ventanas, monkeypatch):
    monkeypatch.delenv("ARQUITECTURAS_PUERTO", raising=False)
    r = cliente.post("/componentes/preparar", data={"nombre": "arquitecturas"}, headers=ORIGEN,
                     follow_redirects=False)
    assert r.headers["location"] == "/trabajo?session=hub&ventana=4"
    ruta, nombre, sesion, texto = ventanas[0]
    assert ruta == str(config.RAIZ_REPO) and nombre == "preparar-arquitecturas"
    assert "claude" in texto and not texto.endswith("\n")
    for frase in ("pídeme la dirección del repositorio", "GIT_TERMINAL_PROMPT=0 git ls-remote --tags",
                  "gh auth setup-git", "Nunca me pidas una contraseña ni un token",
                  "bash scripts/kit.sh declarar lab-arquitecturas <dirección>",
                  "bash scripts/kit.sh instalar lab-arquitecturas", "install.sh\" --puerto 8799",
                  "--sin-servicio --puerto 8799", "systemctl --user restart lab-arquitecturas",
                  "http://127.0.0.1:8799/api/salud", '"programa": "lab-arquitecturas"',
                  "no uses sudo", "Laboratorio de arquitecturas del hub", "Volver a mirar"):
        assert frase in texto, frase


def test_el_encargo_del_estudio_no_lleva_el_paso_del_repo_privado(monkeypatch):
    monkeypatch.delenv("ESTUDIO_PUERTO", raising=False)
    estudio = componentes._encargo("estudio")
    assert "repositorio privado" not in estudio and "kit.sh declarar" not in estudio
    assert "--puerto" not in estudio and '"vivo": true' in estudio


def test_apagado_preparar_no_abre_nada(cliente, ventanas):
    r = cliente.post("/componentes/preparar", data={"nombre": "arquitecturas"}, headers=ORIGEN,
                     follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/arquitecturas") and ventanas == []


def test_el_asistente_ve_sus_pasos_solo_encendido_y_sin_preguntarle(con_systemd, monkeypatch):
    monkeypatch.setattr(arquitecturas, "estado", lambda *a, **k: pytest.fail("el asistente no le pregunta"))
    assert api.componentes()["arquitecturas"] == {"encendida": False, "pantalla": "/arquitecturas"}
    opcionales.poner("arquitecturas", True)
    a = api.componentes()["arquitecturas"]
    assert a["encendida"] and not a["listo"] and [p["id"] for p in a["pasos"]] == ["kit", "systemd"]


def test_sus_informes_de_preparar_no_se_pierden():
    assert "arquitecturas" in informes_esquema.PREPARABLES
    assert informes_esquema.limpiar({"clase": "preparar", "de": "arquitecturas", "resultado": "mal",
                                     "id": "c" * 32})["de"] == "arquitecturas"


# ───────────────────────────── el kit privado ─────────────────────────────


def _repo_con_etiquetas(tmp_path: Path, *etiquetas: str) -> str:
    """Un repositorio de verdad con sus etiquetas, para `git ls-remote`."""
    repo = tmp_path / "lab-repo"
    repo.mkdir()
    git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], check=True, capture_output=True)  # noqa: E731
    git("init", "-q")
    (repo / "kit.yml").write_text('id: lab-arquitecturas\nversion: "0.1"\n')
    git("add", ".")
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "uno")
    for e in etiquetas:
        git("tag", e)
    return str(repo)


def test_declarar_un_kit_propio_lo_pone_en_el_catalogo_de_esta_instalacion_y_conserva_los_demas():
    propio = config.HUB_HOME / "kits.yml"
    propio.write_text(yaml.safe_dump({"kits": [{"id": "otro", "version": "1.0",
                                                "origen": "https://ejemplo.invalid/otro.git"}]}))
    kits.declarar_propio("lab-arquitecturas", "https://ejemplo.invalid/alguien/lab-arquitecturas.git")
    kits.declarar_propio("lab-arquitecturas", "git@ejemplo.invalid:alguien/lab-arquitecturas.git")
    datos = yaml.safe_load(propio.read_text())
    assert [k["id"] for k in datos["kits"]] == ["otro", "lab-arquitecturas"]
    assert datos["kits"][1] == {"id": "lab-arquitecturas", "version": "ultima",
                                "origen": "git@ejemplo.invalid:alguien/lab-arquitecturas.git"}
    assert arquitecturas.en_catalogo()
    # El del repo no se toca: la dirección no va nunca en lo que se publica.
    assert "lab-arquitecturas" not in (config.RAIZ_REPO / "kits.yml").read_text()


@pytest.mark.parametrize("origen", ["https://yo:token@ejemplo.invalid/a/b.git", "--upload-pack=x",
                                    "/una/carpeta", "https://ejemplo.invalid/a b", ""])
def test_una_direccion_con_credenciales_o_que_no_es_un_repo_no_se_declara(origen):
    with pytest.raises(kits.KitInvalido):
        kits.declarar_propio("lab-arquitecturas", origen)
    assert not (config.HUB_HOME / "kits.yml").exists()


def test_un_catalogo_propio_que_no_se_entiende_no_se_pisa():
    propio = config.HUB_HOME / "kits.yml"
    propio.write_text("kits: [esto no\n")
    with pytest.raises(kits.KitInvalido):
        kits.declarar_propio("lab-arquitecturas", "https://ejemplo.invalid/a/lab.git")
    assert propio.read_text() == "kits: [esto no\n"


def test_la_ultima_etiqueta_se_lee_del_repositorio_y_se_apunta_una_hora(tmp_path, monkeypatch):
    monkeypatch.setenv("HUB_BUSCAR_VERSIONES", "1")
    origen = _repo_con_etiquetas(tmp_path, "v0.1", "v0.2", "v0.10", "v1.0.0", "otra")
    assert kits.ultima_etiqueta(origen) == "0.10"
    apuntado = (config.HUB_HOME / "kits-etiquetas.json").read_text()
    assert origen not in apuntado
    subprocess.run(["git", "-C", origen, "tag", "v0.11"], check=True)
    assert kits.ultima_etiqueta(origen) == "0.10"          # dentro de la hora, lo apuntado
    assert kits.ultima_etiqueta(origen, forzar=True) == "0.11"


def test_sin_buscar_versiones_ni_red_solo_vale_lo_apuntado(tmp_path):
    origen = _repo_con_etiquetas(tmp_path, "v0.1")
    assert kits.ultima_etiqueta(origen) is None             # conftest: HUB_BUSCAR_VERSIONES=0
    assert kits.ultima_etiqueta(origen, forzar=True) == "0.1"
    assert kits.ultima_etiqueta(origen, red=False) == "0.1"


def test_sin_acceso_al_repositorio_no_lanza_ni_pregunta_por_la_terminal(tmp_path):
    antes = time.monotonic()
    assert kits.ultima_etiqueta(str(tmp_path / "no-existe"), forzar=True) is None
    assert time.monotonic() - antes < 20


def test_con_version_ultima_se_instala_la_etiqueta_mas_alta_y_la_que_corre_se_compara_con_dos_numeros(
        tmp_path):
    origen = _repo_con_etiquetas(tmp_path, "v0.1", "v0.2")
    (config.HUB_HOME / "kits.yml").write_text(yaml.safe_dump(
        {"kits": [{"id": "lab-arquitecturas", "version": "ultima", "origen": origen}]}))
    destino = kits.instalar_del_catalogo("lab-arquitecturas")
    assert destino == kits.ruta_de("lab-arquitecturas", "0.2") and (destino / "kit.yml").is_file()
    assert arquitecturas.kit() == destino
    assert kits.version_nueva("lab-arquitecturas", "0.1.0") == "0.2"
    assert kits.version_nueva("lab-arquitecturas", "0.2") is None
    assert kits.version_nueva("lab-arquitecturas", "rara") is None
    assert kits.estado_en_catalogo("lab-arquitecturas", kits.catalogo()["lab-arquitecturas"], [])["estado"] \
        == "instalado"


def test_kit_sh_declarar_lo_apunta_y_kit_sh_instalar_trae_la_ultima(tmp_path, capsys):
    from hub import kits_cli
    origen = _repo_con_etiquetas(tmp_path, "v0.1")
    assert kits_cli.main(["declarar", "lab-arquitecturas", "/no/vale"]) == 1
    (config.HUB_HOME / "kits.yml").write_text(yaml.safe_dump(
        {"kits": [{"id": "lab-arquitecturas", "version": "ultima", "origen": origen}]}))
    assert kits_cli.main(["instalar", "lab-arquitecturas"]) == 0
    assert "lab-arquitecturas 0.1" in capsys.readouterr().out


def test_un_clonado_sin_credenciales_dice_sin_acceso_y_no_espera_a_la_terminal():
    assert kits.causa_de_git("fatal: could not read Username for 'https://github.com': "
                             "terminal prompts disabled") == "sin_acceso_repo"
    codigo = (SRC / "kits.py").read_text(encoding="utf-8")
    instalar = codigo[codigo.index("def instalar("):codigo.index("def causa_de_git(")]
    assert '"GIT_TERMINAL_PROMPT": "0"' in instalar

