"""Un solo nombre por sesión, en todo el hub (C-0610, decisión 534).

Con tmux de verdad: que la marca se quede en la ventana y que soltarla devuelva
el nombre automático no se ve con un doble."""

from __future__ import annotations

import shutil

import pytest

import arnes_tmux
from hub import api, config, equipos, nombre_sesion, reparto, snapshotter, tmux
from hub.registry import Atribuidor

pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="sin tmux")
A, B = (f"{x * 8}-0000-4000-8000-{x * 12}" for x in "ab")


@pytest.fixture
def tm(tmp_path, monkeypatch, request):
    """Un servidor propio con tres ventanas: un Claude en la 0, otro en la 1 y nada en la 2."""
    zocalo = arnes_tmux.nombre("nombres")
    monkeypatch.setenv("HUB_TMUX_SOCKET", zocalo)
    request.addfinalizer(lambda: arnes_tmux.apagar(zocalo))
    tmux.nueva_sesion("s", str(tmp_path), "s")
    for _ in range(2):
        tmux.nueva_ventana("s", str(tmp_path))
    paneles = {p["window_idx"]: p["pane_id"] for p in tmux.listar_paneles()}
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "otra")
    claudes = {paneles[0]: A, paneles[1]: B}
    monkeypatch.setattr(snapshotter, "claude_por_panel", lambda: dict(claudes))

    class Tm:
        pane, viven = paneles, claudes

        def nombres(self):
            return {v["indice"]: v["etiqueta"] if v["renombrada"] else None for v in tmux.listar_ventanas("s")}
    return Tm()


def test_lo_que_pone_en_equipos_llega_a_la_pestana_y_vaciarlo_la_suelta(con, tm):
    equipos.apodar(con, A, "Lab")
    assert nombre_sesion.proyectar(con) == 1 and tm.nombres() == {0: "Lab", 1: None, 2: None}
    assert nombre_sesion.proyectar(con) == 0, "si ya lo tiene, no se toca"
    equipos.apodar(con, A, "")
    assert nombre_sesion.proyectar(con) == 1 and tm.nombres()[0] is None and nombre_sesion.proyectar(con) == 0


def test_renombrar_la_pestana_nombra_la_sesion_y_una_sin_claude_solo_la_ventana(con, tm):
    nombre_sesion.renombrar(con, "s", 1, "  Correos  nuevos ")
    nombre_sesion.renombrar(con, "s", 2, "consola")
    assert equipos.apodos(con) == {B: "Correos nuevos"} and tm.nombres() == {0: None, 1: "Correos nuevos", 2: "consola"}
    assert reparto.organigrama(con)["sesiones"][B]["apodo"] == "Correos nuevos"
    assert nombre_sesion.proyectar(con) == 0


def test_si_la_renombra_desde_tmux_ese_es_el_nombre_de_la_sesion(con, tm):
    equipos.apodar(con, A, "Lab")
    nombre_sesion.proyectar(con)
    tmux.renombrar_ventana("s", 0, "otro")
    assert nombre_sesion.proyectar(con) == 1 and equipos.apodos(con) == {A: "otro"} and tm.nombres()[0] == "otro"
    assert nombre_sesion.proyectar(con) == 0
    equipos.apodar(con, A, "Laboratorio")
    assert nombre_sesion.proyectar(con) == 1 and tm.nombres()[0] == "Laboratorio"


def test_las_que_ya_habia_nombrado_a_mano_pasan_a_equipos_menos_las_repetidas(con, tm):
    tmux.renombrar_ventana("s", 0, "Finanzas")
    tmux.renombrar_ventana("s", 1, "Trabajo")
    tmux.renombrar_ventana("s", 2, "Trabajo")
    assert nombre_sesion.proyectar(con) == 1 and equipos.apodos(con) == {A: "Finanzas"}
    tmux.renombrar_ventana("s", 2, "consola")
    assert nombre_sesion.proyectar(con) == 1 and equipos.apodos(con) == {A: "Finanzas", B: "Trabajo"}
    # Vaciarlo en Equipos vuelve al de Claude y no se vuelve a adoptar.
    equipos.apodar(con, A, "")
    assert nombre_sesion.proyectar(con) == 1 and tm.nombres()[0] is None
    assert nombre_sesion.proyectar(con) == 0 and equipos.apodos(con) == {B: "Trabajo"}


@pytest.mark.parametrize("nombre", ["s", "bash", "orquestador", "agente:x"])
def test_un_nombre_que_no_escribio_el_no_se_adopta(con, tm, nombre):
    tmux.renombrar_ventana("s", 0, nombre)
    assert nombre_sesion.proyectar(con) == 0 and equipos.apodos(con) == {}


@pytest.mark.parametrize("raro", ["a\\b", "50% #1", "Año «nuevo»", "x" * 80])
def test_un_nombre_que_tmux_escapa_no_crece_en_cada_latido(con, tm, raro):
    equipos.apodar(con, A, raro)
    nombre_sesion.proyectar(con)
    antes = equipos.apodos(con)
    assert [nombre_sesion.proyectar(con) for _ in range(3)] == [0, 0, 0] and equipos.apodos(con) == antes
    tmux.renombrar_ventana("s", 1, raro + "z")
    assert nombre_sesion.proyectar(con) == 1
    antes = equipos.apodos(con)
    assert [nombre_sesion.proyectar(con) for _ in range(3)] == [0, 0, 0] and equipos.apodos(con) == antes


def test_al_volver_en_otra_ventana_recupera_su_nombre(con, tm):
    equipos.apodar(con, A, "Lab")
    nombre_sesion.proyectar(con)
    tm.viven.clear()
    assert nombre_sesion.proyectar(con) == 0
    tm.viven[tm.pane[2]] = A
    assert nombre_sesion.proyectar(con) == 2 and tm.nombres() == {0: None, 1: None, 2: "Lab"}, "y la de antes ya no se llama así"


def test_si_otro_claude_ocupa_su_ventana_no_hereda_el_nombre(con, tm):
    equipos.apodar(con, A, "Lab")
    nombre_sesion.proyectar(con)
    tm.viven[tm.pane[0]] = "c" * 8 + A[8:]
    assert nombre_sesion.proyectar(con) == 1 and tm.nombres()[0] is None and nombre_sesion.proyectar(con) == 0


def test_renombrar_su_ventana_ya_cerrada_no_le_quita_el_nombre_al_volver(con, tm):
    equipos.apodar(con, A, "Lab")
    nombre_sesion.proyectar(con)
    del tm.viven[tm.pane[0]]
    nombre_sesion.renombrar(con, "s", 0, "consola")
    assert nombre_sesion.proyectar(con) == 0 and tm.nombres()[0] == "consola"
    tm.viven[tm.pane[0]] = A
    assert nombre_sesion.proyectar(con) == 1 and tm.nombres()[0] == "Lab"


def test_con_dos_claude_en_la_ventana_o_uno_del_hub_no_se_toca(con, tm, tmp_path, monkeypatch):
    otro = tmux._correr(["split-window", "-d", "-P", "-F", "#{pane_id}", "-t", tm.pane[0]]).strip()
    tm.viven[otro] = "c" * 8 + A[8:]
    equipos.apodar(con, A, "Lab")
    assert nombre_sesion.proyectar(con) == 0
    monkeypatch.setattr(config, "HUB_HOME", tmp_path)
    equipos.apodar(con, B, "Mío")
    assert nombre_sesion.proyectar(con) == 0


def test_llamarla_como_su_sesion_de_tmux_tambien_vale_y_la_muestra_dice_lo_mismo(con, tm):
    equipos.apodar(con, A, "s")
    nombre_sesion.proyectar(con)
    assert tm.nombres()[0] == "s"
    snapshotter.capturar(con, Atribuidor([]))
    p = api.panel_por_id(con, tm.pane[0])
    assert (p["etiqueta"], p["apodo"]) == ("s", "s") and api.panel_por_id(con, tm.pane[1])["apodo"] is None


@pytest.mark.parametrize("trampa", ["#(touch x)", "a#{pane_id}", "-t otra", "; kill-server"])
def test_un_nombre_raro_se_queda_literal(con, tm, trampa):
    equipos.apodar(con, A, trampa)
    nombre_sesion.proyectar(con)
    assert tm.nombres()[0] == trampa


def test_el_que_escribio_en_la_ventana_se_queda_aunque_entre_otro_claude(con, tm):
    tmux.renombrar_ventana("s", 0, "Servidores")
    assert nombre_sesion.proyectar(con) == 1 and equipos.apodos(con) == {A: "Servidores"}
    tm.viven[tm.pane[0]] = "c" * 8 + A[8:]
    nombre_sesion.proyectar(con)
    assert [nombre_sesion.proyectar(con) for _ in range(3)] == [0, 0, 0] and tm.nombres()[0] == "Servidores"


def test_si_no_se_pudo_guardar_el_nombre_no_se_pierde(con, tm, monkeypatch):
    tmux.renombrar_ventana("s", 0, "Servidores")
    with monkeypatch.context() as m:
        def ocupada(*a):
            raise RuntimeError("database is locked")
        m.setattr(equipos, "apodar", ocupada)
        nombre_sesion.proyectar(con)
    assert nombre_sesion.proyectar(con) == 1 and equipos.apodos(con) == {A: "Servidores"} and tm.nombres()[0] == "Servidores"


def test_claude_code_toma_el_nombre_en_su_siguiente_mensaje_y_un_rename_posterior_manda(con, tm, tmp_path, monkeypatch):
    """Con ese nombre se escriben las sesiones entre ellas: «a la ventana Lab le sigues hablando como Pingüinos»."""
    import json
    import os
    import subprocess
    import sys

    from hub import ajustes_claude, orquestador
    fichas = tmp_path / "sessions"
    fichas.mkdir()
    monkeypatch.setattr(orquestador, "sesiones_de_claude", lambda: fichas)
    arranque = open(f"/proc/{os.getpid()}/stat").read().rsplit(")", 1)[1].split()[19]

    def claude(nombre, quien):
        (fichas / "1.json").write_text(json.dumps({"sessionId": A, "pid": os.getpid(), "procStart": arranque, "name": nombre, "nameSource": quien, "cwd": "/"}))

    def dice(evento="UserPromptSubmit", **mas):
        r = subprocess.run([sys.executable, "-I", "-S", str(ajustes_claude.SEMANA), str(nombre_sesion.archivo().parent)], capture_output=True, text=True, timeout=10, check=True,
                           input=json.dumps({"hook_event_name": evento, "session_id": A, "cwd": "/", **mas}), env={})
        return json.loads(r.stdout)["hookSpecificOutput"].get("sessionTitle") if r.stdout else None
    claude("Pingüinos y gatos", "user")
    equipos.apodar(con, A, "Lab")
    nombre_sesion.proyectar(con)
    assert equipos.apodos(con)[A] == "Lab", "el de antes no pisa al de Equipos"
    assert dice("PostToolBatch") is None and dice(agent_id="x1") is None
    assert dice() == "Lab" and dice() is None, "una vez: no pisa lo que él ponga luego"
    claude("Lab", "hook")
    assert nombre_sesion.proyectar(con) == 0
    claude("Laboratorio", "user")
    assert nombre_sesion.proyectar(con) == 1 and equipos.apodos(con)[A] == "Laboratorio" and tm.nombres()[0] == "Laboratorio"
    claude("Título de Claude", "auto")
    nombre_sesion.proyectar(con)
    assert equipos.apodos(con)[A] == "Laboratorio", "uno que se inventa Claude no manda"
