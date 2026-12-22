"""El hub lanza el modelo más nuevo de cada familia que conozca Claude Code (C-0598, decisión 519).

Con los ids escritos en el código, cada modelo nuevo pedía una versión del hub
y el hub se quedaba atrás. Aquí un `claude` falso contesta lo que cada test
quiere: la suite nunca lanza el de verdad (`conftest._sin_preguntar_a_claude`).
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
import tempfile
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from hub import agentes, api, asistente, config, maquina, modelos, orquestador, snapshotter, web
from hub.secretario import enrutador, investigar

#: La de verdad: `conftest` la sustituye en cada test, y esto se lee antes.
REFRESCAR = modelos.refrescar

# Contesta la línea `init` y se queda reintentando, como el de verdad.
FALSO = r'''#!{py}
import json, os, sys, time
aqui = os.path.dirname(os.path.realpath(__file__))
alias = sys.argv[sys.argv.index("--model") + 1]
with open(aqui + "/llamadas.jsonl", "a") as f:
    f.write(json.dumps({{"alias": alias, "args": sys.argv[1:], "pid": os.getpid(), "cwd": os.getcwd(),
                        "entorno": dict(os.environ)}}) + "\n")
modelo = json.load(open(aqui + "/contesta.json")).get(alias)
if modelo is None:
    time.sleep(60)
print(json.dumps({{"type": "system", "subtype": "hook_started"}}))
print("esto no es json")
if alias == "opus" and os.environ.get("ANTHROPIC_DEFAULT_OPUS_MODEL"):
    modelo = os.environ["ANTHROPIC_DEFAULT_OPUS_MODEL"]
print(json.dumps({{"type": "system", "subtype": "init", "model": modelo, "claude_code_version": "9.8.7"}}), flush=True)
time.sleep(60)
'''

DE_HOY = {"opus": "claude-opus-5-6", "sonnet": "claude-sonnet-5-6", "haiku": "claude-haiku-5-5",
          "fable": "claude-fable-5-2"}


def _vive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


@pytest.fixture
def claude(tmp_path, monkeypatch):
    carpeta = tmp_path / "claude-falso"
    carpeta.mkdir()
    binario = carpeta / "claude"
    binario.write_text(FALSO.format(py=sys.executable), encoding="utf-8")
    binario.chmod(0o755)
    temporales = tmp_path / "temporales"
    temporales.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temporales))
    monkeypatch.setattr(maquina, "encontrar", lambda nombre, **k: str(binario))
    registro = carpeta / "llamadas.jsonl"

    def contesta(**dicho):
        (carpeta / "contesta.json").write_text(json.dumps({**DE_HOY, **dicho}), encoding="utf-8")

    def llamadas():
        return [json.loads(l) for l in registro.read_text().splitlines()] if registro.exists() else []

    contesta()
    return SimpleNamespace(ruta=binario, contesta=contesta, llamadas=llamadas, temporales=temporales)


def _apuntado(**dijo):
    """Como si Claude Code ya hubiera contestado eso."""
    modelos._escribir(modelos._resueltos(), {"version": "9.8.7", "dijo": {**DE_HOY, **dijo}})


# ── Qué se adopta ────────────────────────────────────────────────────────────

def test_un_modelo_nuevo_se_usa_en_cuanto_claude_code_lo_conoce(claude):
    claude.contesta(opus="claude-opus-5-10", sonnet="claude-sonnet-6")
    REFRESCAR()
    # 5.10 es posterior a 5.6: se compara por números, no como texto.
    assert modelos.actual("opus") == "claude-opus-5-10" and modelos.actual("sonnet") == "claude-sonnet-6"
    assert modelos.actual("haiku") == modelos.ALIAS["haiku"]


@pytest.mark.parametrize("contesta", [
    "claude-opus-4-8", "claude-opus-5", "claude-opus-6-20270101", "claude-opus-6[1m]", "us.anthropic.claude-opus-6",
    "claude-sonnet-9", "opus", "claude-opus-6; rm -rf ~", "claude-opus-6\n", "claude-nuevo-9", "",
])
def test_lo_que_no_es_un_opus_posterior_no_cambia_el_que_trae_el_hub(contesta):
    """Las CLI viejas contestan modelos anteriores (la 2.1.183, Opus 4.8), con
    fecha, o el alias tal cual (medido el 21-dic)."""
    _apuntado(opus=contesta)
    assert modelos.actual("opus") == modelos.ALIAS["opus"]


def test_un_fable_sin_resolver_deja_el_del_hub():
    _apuntado(fable="fable")
    assert modelos.actual("fable") == modelos.ALIAS["fable"]


@pytest.mark.parametrize("contenido", [
    None, "", "{", "[]", "null", '{"dijo": []}', '{"dijo": {"opus": 7}}', '{"dijo": {"opus": ["x"]}}', "\x00\xff",
])
def test_sin_archivo_o_con_uno_roto_valen_los_del_hub(contenido):
    if contenido is not None:
        modelos._resueltos().write_bytes(contenido.encode("latin-1"))
    assert {a: modelos.actual(a) for a in modelos.ALIAS} == modelos.ALIAS
    assert modelos.estado()["familias"]


def test_los_que_trae_el_hub_cumplen_su_propia_politica():
    for alias, id_ in modelos.ALIAS.items():
        assert modelos.familia(id_) == alias and modelos.version_de(id_) >= modelos.MINIMO[alias]
    assert set(modelos.ALIAS) == set(modelos.MINIMO) == set(modelos.USA) == set(modelos.PARA_QUE)
    assert set(modelos.ALIAS) == modelos.PERMITIDOS | modelos.A_PETICION == set(investigar.TOPE_POR_FAMILIA)


# ── Cuándo pregunta ──────────────────────────────────────────────────────────

def test_con_el_mismo_binario_no_vuelve_a_preguntar_hasta_el_dia_siguiente(claude, monkeypatch):
    REFRESCAR()
    REFRESCAR()
    assert len(claude.llamadas()) == len(modelos.ALIAS)
    datos = json.loads(modelos._resueltos().read_text())
    datos["cuando"] = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    modelos._escribir(modelos._resueltos(), datos)
    REFRESCAR()
    assert len(claude.llamadas()) == 2 * len(modelos.ALIAS)


def test_si_cambia_el_binario_pregunta_otra_vez(claude):
    REFRESCAR()
    claude.contesta(opus="claude-opus-5-7")
    os.utime(claude.ruta, (1, 1))
    REFRESCAR()
    assert modelos.actual("opus") == "claude-opus-5-7"
    # Y si vuelve a uno anterior, el hub baja con él: no se queda con lo de antes.
    claude.contesta()
    os.utime(claude.ruta, (2, 2))
    REFRESCAR()
    assert modelos.actual("opus") == modelos.ALIAS["opus"]


def test_si_no_contesta_conserva_lo_anterior_y_lo_reintenta(claude, monkeypatch):
    claude.contesta(opus="claude-opus-5-7")
    REFRESCAR()
    antes = modelos._resueltos().read_bytes()
    os.utime(claude.ruta, (1, 1))
    claude.contesta(sonnet=None)
    real = modelos.preguntar
    monkeypatch.setattr(modelos, "preguntar", lambda b, a: real(b, a, 5 if a == "opus" else 0.5))
    with pytest.raises(modelos.NoContesta, match="sonnet"):
        REFRESCAR()
    assert modelos._resueltos().read_bytes() == antes and modelos.actual("opus") == "claude-opus-5-7"
    # Paró en el primero que calló: no espera por los demás.
    assert [ll["alias"] for ll in claude.llamadas()[len(modelos.ALIAS):]] == ["opus", "sonnet"]
    claude.contesta(opus="claude-opus-5-8")
    monkeypatch.setattr(modelos, "preguntar", real)
    REFRESCAR()
    assert modelos.actual("opus") == "claude-opus-5-8"


def test_sin_claude_code_no_escribe_nada_ni_falla(monkeypatch):
    monkeypatch.setattr(maquina, "encontrar", lambda nombre, **k: None)
    assert REFRESCAR() == {}
    assert not modelos._resueltos().exists() and modelos.actual("opus") == modelos.ALIAS["opus"]


# ── Cómo pregunta ────────────────────────────────────────────────────────────

def test_no_deja_procesos_ni_carpetas_y_no_toca_la_configuracion_de_nadie(claude, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", "/la/de/verdad")
    monkeypatch.setenv("CLAUDECODE", "1")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "llave")
    monkeypatch.setenv("ANTHROPIC_DEFAULT_OPUS_MODEL", "claude-opus-9-9")
    REFRESCAR()
    assert modelos.actual("opus") == modelos.ALIAS["opus"], "el modelo no se hereda del entorno (149)"
    assert [ll["alias"] for ll in claude.llamadas()] == list(modelos.ALIAS)
    for ll in claude.llamadas():
        e = ll["entorno"]
        assert not _vive(ll["pid"])
        assert e["CLAUDE_CONFIG_DIR"] == ll["cwd"] and ll["cwd"].startswith(str(claude.temporales))
        assert e["ANTHROPIC_BASE_URL"].startswith("http://127.0.0.1:")
        assert "ANTHROPIC_API_KEY" not in e and "CLAUDECODE" not in e
        assert e["HOME"] == os.environ["HOME"], "cambiarlo rompe un claude de nvm o volta"
    assert list(claude.temporales.iterdir()) == []


def test_un_hijo_que_se_queda_con_la_salida_abierta_no_cuelga_el_ciclo(tmp_path):
    """Matado el grupo, alguien de fuera de él puede seguir con la tubería."""
    binario = tmp_path / "claude"
    binario.write_text("#!/bin/sh\nsetsid sleep 3 &\nexit 1\n")
    binario.chmod(0o755)
    t0 = time.monotonic()
    with pytest.raises(modelos.NoContesta):
        modelos.preguntar(str(binario), "opus", 0.3)
    assert time.monotonic() - t0 < 2


def test_un_claude_que_no_arranca_se_dice_como_que_no_contesta(tmp_path):
    with pytest.raises(modelos.NoContesta, match="no se pudo ejecutar"):
        modelos.preguntar(str(tmp_path / "no-existe"), "opus")


def test_el_ciclo_lento_pregunta_y_si_no_contesta_no_es_un_fallo_del_hub(con, monkeypatch, capsys):
    from hub import busqueda, consumo, copia_base, informes, repos, reuniones, servicios
    from hub import version as _version
    snapshotter._RACHAS_LENTO.clear()
    monkeypatch.setattr(snapshotter.registry, "cargar", lambda: [])
    for modulo, nombre in ((repos, "escanear"), (servicios, "escanear"), (busqueda, "reindexar"),
                           (consumo, "escanear"), (maquina, "escanear"), (copia_base, "hacer"),
                           (_version, "buscar_remota"), (reuniones, "procesar_pendientes"), (informes, "ciclo")):
        monkeypatch.setattr(modulo, nombre, lambda *a, **k: None)
    monkeypatch.setattr(modelos, "refrescar", lambda: {"version": "9.8.7"})
    assert snapshotter.ciclo_lento(con)["modelos"] == {"version": "9.8.7"}

    def calla():
        raise modelos.NoContesta("Claude Code no dijo qué modelo es «opus»")
    monkeypatch.setattr(modelos, "refrescar", calla)
    fallos = {}
    r = snapshotter.ciclo_lento(con, al_paso=lambda paso, duro=None, fallo=None: fallos.update({paso: fallo}))
    assert r["modelos"] is None and fallos["modelos"] is None and "dictados" in r
    assert "se conserva lo anterior" in capsys.readouterr().out


# ── Lo que se lanza ──────────────────────────────────────────────────────────

def test_lo_siguiente_que_se_lanza_usa_el_nuevo_sin_reiniciar():
    assert enrutador.modelo("conversacion") == modelos.ALIAS["sonnet"]
    _apuntado(opus="claude-opus-5-7", sonnet="claude-sonnet-5-8", haiku="claude-haiku-5-9", fable="claude-fable-5-3")
    assert "--model claude-sonnet-5-8 " in agentes.comando("haz algo")
    assert "--model claude-sonnet-5-8" in asistente.comando_de_arranque()
    assert "--model claude-opus-5-7 " in orquestador.comando_de_arranque("hola").completa()
    assert enrutador.modelo("conversacion") == "claude-sonnet-5-8" and enrutador.modelo("triaje") == "claude-haiku-5-9"
    assert enrutador.modelo("investigar", "fable", a_peticion=True) == "claude-fable-5-3"
    assert investigar.tope("claude-opus-5-7") == investigar.TOPE_POR_FAMILIA["opus"]


def test_ningun_alias_llega_a_claude():
    """Decisión 91: el alias se traduce aquí, nunca en la CLI."""
    lineas = [modelos.linea_claude(m).comando for m in
              (modelos.AGENTE, modelos.ASISTENTE, modelos.ORQUESTADOR, modelos.SESION_ORQUESTADA, "haiku", "Opus")]
    for linea in lineas:
        partes = shlex.split(linea)
        assert modelos.version_de(partes[partes.index("--model") + 1]), linea
    for alias in modelos.ALIAS:
        with pytest.raises(ValueError):
            modelos.bandera(alias)


def test_una_sesion_abierta_con_un_modelo_anterior_se_sigue_pudiendo_ajustar():
    """Vale todo lo que hay entre `MINIMO` y `techo`: con una lista de ids, la 5.7 dejaba de valer en
    cuanto la CLI decía 5.8, y `orquestador.ajustar` lanzaba."""
    _apuntado(opus="claude-opus-5-8")
    for id_ in ("claude-opus-5-7", "claude-opus-5-5", "claude-sonnet-4-6"):
        assert modelos.resolver(id_) == id_, "un id pedido por su nombre no se cambia por el más nuevo"
    with pytest.raises(ValueError, match="fuera de la política"):
        modelos.resolver("claude-opus-4-8")


def test_quien_fija_un_id_en_su_modelos_yml_manda():
    from hub.secretario import memoria
    _apuntado(sonnet="claude-sonnet-5-8")
    (memoria.carpeta() / "modelos.yml").write_text("conversacion: claude-sonnet-5\n")
    assert enrutador.modelo("conversacion") == "claude-sonnet-5"
    assert enrutador.modelo("consultas") == "claude-sonnet-5-8"


def test_fable_no_se_lanza_solo_por_nuevo_que_sea_ni_vale_uno_anterior():
    _apuntado(fable="claude-fable-6")
    for m in ("fable", "claude-fable-6"):
        with pytest.raises(ValueError, match="sólo si el dueño lo pide"):
            modelos.linea_claude(m)
        assert modelos.resolver(m, a_peticion=True) == "claude-fable-6"
    with pytest.raises(ValueError):
        modelos.resolver("claude-fable-5-1", a_peticion=True)


def test_de_un_modelo_que_el_hub_no_conoce_no_se_inventa_la_ventana():
    """Sonnet 4.6 son 200k y Sonnet 5 un millón: la familia no lo dice (regla 13)."""
    assert asistente.tamano_de_ventana("claude-sonnet-5-8") is None


# ── El botón y la pantalla ───────────────────────────────────────────────────

@pytest.fixture
def cliente(monkeypatch):
    monkeypatch.setenv("HUB_BUSCAR_VERSIONES", "0")
    return TestClient(web.app)


def _bloque(cliente) -> str:
    html = cliente.get("/actualizaciones").text
    return " ".join(re.search(r'id="modelos">.*?</form>', html, re.S)[0].split())


def test_el_boton_se_queda_con_los_del_hub_y_vuelve_al_mas_nuevo(cliente):
    _apuntado(opus="claude-opus-5-7")
    html = _bloque(cliente)
    assert "Opus 5.7" in html and "9.8.7" in html and "Usar los que trae el hub" in html
    r = cliente.post("/actualizaciones/modelos", data={"seguir": "no"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].endswith("#modelos")
    assert modelos.actual("opus") == modelos.ALIAS["opus"]
    html = _bloque(cliente)
    assert "Opus 5.6" in html and "Opus 5.7" not in html and "Usar siempre el más nuevo" in html
    cliente.post("/actualizaciones/modelos", data={"seguir": "si"}, follow_redirects=False)
    assert modelos.actual("opus") == "claude-opus-5-7"


def test_un_valor_que_no_es_del_boton_no_cambia_nada(cliente):
    r = cliente.post("/actualizaciones/modelos", data={"seguir": "quizá"}, follow_redirects=False)
    assert r.status_code == 303 and "fugaz" not in r.headers["location"]
    assert not modelos._eleccion().exists()


def test_la_eleccion_sobrevive_a_que_se_vuelva_a_preguntar(claude):
    claude.contesta(opus="claude-opus-5-7")
    modelos.seguir(False)
    REFRESCAR()
    assert modelos.actual("opus") == modelos.ALIAS["opus"] and not modelos.siguiendo()
    assert modelos._eleccion() == config.HUB_HOME / "modelos.json"


def test_una_eleccion_perdida_o_rota_vuelve_al_mas_nuevo():
    _apuntado(opus="claude-opus-5-7")
    modelos._eleccion().write_text("{roto")
    assert modelos.actual("opus") == "claude-opus-5-7"


def test_la_pantalla_dice_por_que_no_subio_un_modelo(cliente):
    assert "Todavía no ha podido preguntárselo" in _bloque(cliente)
    _apuntado()
    assert "atrasado" not in _bloque(cliente) and "El que trae el hub:" not in _bloque(cliente)
    _apuntado(opus="claude-opus-4-8", haiku="claude-haiku-4-5-20251001", fable="<b>fable</b>")
    html = _bloque(cliente)
    assert "Claude Code atrasado" in html and "sólo llega a Opus 4.8" in html and "sólo llega a Haiku 4.5." in html
    assert "<b>fable" not in html, "lo que contesta un programa se escapa"
    assert {f["alias"]: f["origen"] for f in api.actualizaciones()["modelos"]["familias"]} == {
        "opus": "anterior", "sonnet": "claude", "haiku": "anterior", "fable": "raro"}


@pytest.mark.parametrize("inventado", ["claude-opus-7", "claude-opus-55", "claude-haiku-9", "claude-opus-5-06"])
def test_un_modelo_que_nadie_conoce_no_se_lanza(inventado):
    """Lo escribe el orquestador en `./orq ajustar`: relanzaría una sesión viva con él."""
    with pytest.raises(ValueError, match="fuera de la política"):
        modelos.linea_claude(inventado)


def test_volver_a_los_del_hub_no_invalida_la_sesion_abierta_con_el_mas_nuevo():
    _apuntado(opus="claude-opus-5-9")
    modelos.seguir(False)
    assert modelos.actual("opus") == modelos.ALIAS["opus"]
    assert modelos.resolver("claude-opus-5-9") == "claude-opus-5-9"


def test_un_archivo_con_ceros_o_que_marea_al_lector_deja_el_del_hub():
    _apuntado(opus="claude-opus-06")
    assert modelos.actual("opus") == modelos.ALIAS["opus"]
    modelos._resueltos().write_text("[" * 200_000)
    assert modelos.actual("opus") == modelos.ALIAS["opus"]
