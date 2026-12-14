"""En Trabajo se ofrece cerrar lo que lleva 14 días sin uso, también un Claude (C-0565, decisión 502).

Una shell cuenta por la actividad de tmux; un Claude, por el último mensaje
de su conversación, nunca por la fecha del archivo (un `--resume` la mueve
sin uso) ni por tmux (la línea de estado la mueve sola). Un Claude ocupado,
Codex, las sesiones del hub y lo de la tarea en curso no se ofrecen nunca.
"""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import pytest

from hub import api, asistente, db, entrega, orquestador, procesos, snapshotter, transcripts, tmux, tui
from hub.models import Proyecto
from hub.registry import Atribuidor

DIA = 86400
AHORA = 1_800_000_000.0           # el «ahora» de cada prueba
VIEJO = AHORA - 20 * DIA          # hace 20 días
RECIENTE = AHORA - 2 * DIA        # hace 2 días
CONV = "0a5d2b1e-1111-4222-8333-444455556666"


def _iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).isoformat().replace("+00:00", "Z")


def _transcript(lineas: list[dict]) -> Path:
    ruta = transcripts.directorio_de("/tmp/demo") / f"{CONV}.jsonl"
    ruta.parent.mkdir(parents=True, exist_ok=True)
    ruta.write_text("".join(json.dumps(x) + "\n" for x in lineas), encoding="utf-8")
    return ruta


def _mensaje(tipo: str, t: float, **mas) -> dict:
    return {"type": tipo, "timestamp": _iso(t), "sessionId": CONV,
            "message": {"role": tipo, "content": "hola"}, **mas}


@pytest.fixture
def con():
    """La base del hub de la prueba, la misma que abre la web (`config.DB_PATH`)."""
    c = db.abrir()
    yield c
    c.close()


@pytest.fixture
def escena(con, monkeypatch):
    """Una ventana con un Claude (`claude:0`, su conversación en la muestra),
    una shell suelta (`suelta:0`) y la del asistente del hub (con una shell)."""
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('demo','Demo','/tmp/demo')")
    con.commit()
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    monkeypatch.setattr(tmux, "rama_git", lambda cwd: None)
    paneles = [
        {"session": "claude", "window_idx": 0, "pane_idx": 0, "pane_id": "%1",
         "cwd": "/tmp/demo", "titulo": "✳ Arreglo", "comando": "claude", "activo": True},
        {"session": "suelta", "window_idx": 0, "pane_idx": 0, "pane_id": "%3",
         "cwd": "/tmp/demo", "titulo": "Otra", "comando": "bash", "activo": False},
        {"session": asistente.SESION, "window_idx": 0, "pane_idx": 0, "pane_id": "%4",
         "cwd": "/tmp/demo", "titulo": "x", "comando": "bash", "activo": False},
    ]
    monkeypatch.setattr(tmux, "listar_paneles", lambda *a, **k: paneles)
    monkeypatch.setattr(snapshotter, "claude_por_panel", lambda: {"%1": CONV})
    snapshotter.capturar(con, Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")]))
    # En el instante: tmux dice qué corre, y el Claude está libre.
    monkeypatch.setattr(procesos, "shell_en_reposo", lambda pid, shells: True)
    monkeypatch.setattr(entrega, "quien_hay", lambda pane: (tui.CLAUDE, ""))
    monkeypatch.setattr(entrega, "panel_apto", lambda pane: (True, ""))
    monkeypatch.setattr(orquestador, "viva", lambda: None)
    _sesion(monkeypatch)
    return con


def _sesion(monkeypatch, status="idle", conversacion=CONV, hijos=()):
    """Lo que Claude Code dice de sí mismo en `sessions/<pid>.json`, y los
    hijos de su proceso (`None`: no se pudieron leer)."""
    info = None if status is None else {"pid": 4242, "sessionId": conversacion, "status": status}
    monkeypatch.setattr(orquestador, "sesion_del_panel", lambda pane: info)
    monkeypatch.setattr(procesos, "hijos", lambda pid: None if hijos is None else list(hijos))


def _en_vivo(monkeypatch, actividad: float, comandos: dict | None = None):
    """tmux arrancó hace 30 días; todas las ventanas, con `actividad`."""
    vivos = {("claude", 0): [("%1", "claude")], ("suelta", 0): [("%3", "bash")],
             (asistente.SESION, 0): [("%4", "bash")], **(comandos or {})}
    ventanas = {clave: {"actividad": int(actividad), "paneles": [
        {"pane_id": p, "pid": 10 + i, "comando": c} for i, (p, c) in enumerate(ps)]}
        for clave, ps in vivos.items()}
    monkeypatch.setattr(tmux, "actividad_de_ventanas", lambda: (int(AHORA - 30 * DIA), ventanas))


def _salen(con) -> dict[tuple[str, int], dict]:
    r = api.ventanas_sin_uso(con, api.paneles_abiertos(con), ahora=AHORA)
    assert r["dias"] == api.DIAS_SIN_USO == 14
    return {(v["session"], v["ventana"]): v for v in r["ventanas"]}


# ── el último mensaje de una conversación ────────────────────────────────────


def test_la_ultima_actividad_es_el_ultimo_mensaje_y_no_lo_que_viene_detras(tmp_path):
    """Medido en 2.1.322: tras el último mensaje van líneas de estado, coste y
    modo, y las de un `--resume` y un `/exit` son de ésas. Un `user` con
    `isMeta` o de un subagente tampoco es uso."""
    ruta = _transcript([
        _mensaje("user", VIEJO - 60),
        _mensaje("assistant", VIEJO),
        {"type": "cost-state", "timestamp": _iso(RECIENTE)},
        _mensaje("user", RECIENTE, isMeta=True),
        _mensaje("assistant", RECIENTE, isSidechain=True),
        {"type": "permission-mode"},
    ])
    # Y la última, a medio escribir.
    with ruta.open("a", encoding="utf-8") as f:
        f.write('{"type": "assistant", "timestamp": "a medio escrib')
    assert transcripts.ultima_actividad(ruta) == pytest.approx(VIEJO)


def test_la_ultima_actividad_no_es_la_fecha_del_archivo(tmp_path):
    ruta = _transcript([_mensaje("assistant", VIEJO)])
    os.utime(ruta, (AHORA, AHORA))   # lo que hace un `--resume`
    assert transcripts.ultima_actividad(ruta) == pytest.approx(VIEJO)


def test_la_ultima_actividad_busca_mas_atras_si_la_cola_no_tiene_mensajes(tmp_path):
    relleno = {"type": "api-request-blob", "content": "x" * 300_000}
    ruta = _transcript([_mensaje("assistant", VIEJO), relleno, relleno])
    assert transcripts.ultima_actividad(ruta) == pytest.approx(VIEJO)


def test_sin_mensajes_no_hay_fecha(tmp_path):
    ruta = _transcript([{"type": "cost-state", "timestamp": _iso(VIEJO)}])
    assert transcripts.ultima_actividad(ruta) is None
    assert transcripts.ultima_actividad(tmp_path / "no-existe.jsonl") is None


def test_la_ultima_actividad_se_vuelve_a_leer_cuando_el_archivo_cambia(tmp_path):
    ruta = _transcript([_mensaje("assistant", VIEJO)])
    assert transcripts.ultima_actividad(ruta) == pytest.approx(VIEJO)
    with ruta.open("a", encoding="utf-8") as f:
        f.write(json.dumps(_mensaje("user", RECIENTE)) + "\n")
    assert transcripts.ultima_actividad(ruta) == pytest.approx(RECIENTE)


# ── qué ventanas se ofrecen ──────────────────────────────────────────────────


def test_una_shell_sin_actividad_en_catorce_dias_se_ofrece_y_una_mas_reciente_no(escena, monkeypatch):
    _en_vivo(monkeypatch, VIEJO)
    v = _salen(escena)[("suelta", 0)]
    assert (v["tipo"], v["pane_id"]) == ("shell", "%3")
    assert v["desde"]

    _en_vivo(monkeypatch, AHORA - 13 * DIA)
    assert ("suelta", 0) not in _salen(escena)


def test_tras_un_reinicio_ninguna_shell_sale_hasta_que_tmux_lleve_catorce_dias(escena, monkeypatch):
    """Lo de antes del arranque no se conoce: una ventana restaurada tiene la
    actividad del arranque, y el reloj empieza ahí."""
    arranque = AHORA - 3 * DIA
    ventanas = {("suelta", 0): {"actividad": int(arranque), "paneles": [
        {"pane_id": "%3", "pid": 10, "comando": "bash"}]}}
    monkeypatch.setattr(tmux, "actividad_de_ventanas", lambda: (int(arranque), ventanas))
    assert _salen(escena) == {}


def test_una_shell_que_corre_algo_ahora_no_se_ofrece(escena, monkeypatch):
    _en_vivo(monkeypatch, VIEJO, {("suelta", 0): [("%3", "sleep")]})
    assert ("suelta", 0) not in _salen(escena)
    _en_vivo(monkeypatch, VIEJO)
    monkeypatch.setattr(procesos, "shell_en_reposo", lambda pid, shells: False)
    assert ("suelta", 0) not in _salen(escena)


def test_un_claude_sin_un_mensaje_en_catorce_dias_se_ofrece_con_la_fecha_del_mensaje(escena, monkeypatch):
    """La actividad de tmux es de hoy (la línea de estado se repinta) y el
    archivo se tocó al reanudar: manda el último mensaje."""
    ruta = _transcript([_mensaje("user", VIEJO - 60), _mensaje("assistant", VIEJO),
                        {"type": "cost-state"}])
    os.utime(ruta, (AHORA, AHORA))
    _en_vivo(monkeypatch, AHORA)
    v = _salen(escena)[("claude", 0)]
    assert v["tipo"] == "claude"
    assert v["desde"] == api._hora_local(datetime.fromtimestamp(VIEJO, timezone.utc).isoformat())


@pytest.mark.parametrize("status", ["shell", "busy", "waiting", "otro", None])
def test_un_claude_que_no_dice_idle_no_se_ofrece(escena, monkeypatch, status):
    """`shell` es un turno acabado con trabajo de fondo vivo (un servidor que
    lanzó hace dos semanas) y la pantalla lo da por libre (decisión 270).
    Sin archivo de sesión, o con un estado que no se conoce, tampoco."""
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    _sesion(monkeypatch, status=status)
    assert ("claude", 0) not in _salen(escena)


@pytest.mark.parametrize("hijos", [[5150], None])
def test_un_claude_con_algun_proceso_hijo_no_se_ofrece(escena, monkeypatch, hijos):
    """Medido: un Claude ocioso no tiene hijos (17 de 17, sin MCP locales);
    uno con trabajo de fondo tiene el `bash` de su herramienta. Lo que no se
    puede leer cuenta como que los tiene."""
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    _sesion(monkeypatch, hijos=hijos)
    assert ("claude", 0) not in _salen(escena)


def test_tras_un_clear_cuenta_la_conversacion_nueva_y_no_la_de_la_muestra(escena, monkeypatch):
    """Medido en 2.1.322: `/clear` y `/resume <id>` cambian el `sessionId` en
    el acto; la muestra puede tener hasta 20 s y traer el viejo."""
    _transcript([_mensaje("assistant", VIEJO)])
    nueva = "0a5d2b1e-1111-4222-8333-777788889999"
    ruta = transcripts.directorio_de("/tmp/demo") / f"{nueva}.jsonl"
    ruta.write_text(json.dumps(_mensaje("user", RECIENTE)) + "\n", encoding="utf-8")
    _en_vivo(monkeypatch, VIEJO)
    _sesion(monkeypatch, conversacion=nueva)
    assert ("claude", 0) not in _salen(escena)

    ruta.unlink()   # una conversación en vivo que no se encuentra: sin fecha, no sale
    assert ("claude", 0) not in _salen(escena)


def test_un_claude_con_un_mensaje_reciente_no_se_ofrece(escena, monkeypatch):
    _transcript([_mensaje("assistant", VIEJO), _mensaje("user", RECIENTE)])
    _en_vivo(monkeypatch, VIEJO)
    assert ("claude", 0) not in _salen(escena)


def test_un_claude_sin_conversacion_conocida_no_se_ofrece(escena, monkeypatch):
    """Sin fecha defendible, no sale (regla 13)."""
    _en_vivo(monkeypatch, VIEJO)
    assert ("claude", 0) not in _salen(escena)
    _transcript([{"type": "cost-state", "timestamp": _iso(VIEJO)}])
    assert ("claude", 0) not in _salen(escena)


@pytest.mark.parametrize("motivo", ["está trabajando ahora mismo",
                                    "está esperando que alguien apruebe un permiso suyo",
                                    "Claude Code tiene un menú abierto"])
def test_un_claude_ocupado_o_preguntando_no_se_ofrece(escena, monkeypatch, motivo):
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    monkeypatch.setattr(entrega, "panel_apto", lambda pane: (False, motivo))
    assert ("claude", 0) not in _salen(escena)


def test_codex_u_otro_programa_no_se_ofrece(escena, monkeypatch):
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    monkeypatch.setattr(entrega, "quien_hay", lambda pane: (tui.CODEX, ""))
    assert ("claude", 0) not in _salen(escena)
    monkeypatch.setattr(entrega, "quien_hay", lambda pane: (None, "no hay agente"))
    assert ("claude", 0) not in _salen(escena)


def test_un_claude_con_subagentes_vivos_no_se_ofrece(escena, monkeypatch):
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    monkeypatch.setattr(transcripts, "subagentes_vivos",
                        lambda ruta, ahora=None: [{"id": "a", "tipo": "Explore", "que": "busca"}])
    assert ("claude", 0) not in _salen(escena)


def test_una_ventana_que_mezcla_un_claude_y_una_shell_no_se_ofrece(escena, monkeypatch):
    """La shell no tendría fecha: la actividad de tmux es de la ventana entera."""
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO, {("claude", 0): [("%1", "claude"), ("%9", "bash")]})
    assert ("claude", 0) not in _salen(escena)


def test_las_sesiones_del_hub_no_se_ofrecen(escena, monkeypatch):
    _en_vivo(monkeypatch, VIEJO)
    assert (asistente.SESION, 0) not in _salen(escena)


def test_lo_que_usa_la_tarea_en_curso_del_orquestador_no_se_ofrece(escena, monkeypatch):
    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    monkeypatch.setattr(orquestador, "viva", lambda: {
        "id": "t1", "esperas": [{"pane_id": "%1", "estado": "esperando"}], "abiertas": []})
    assert set(_salen(escena)) == {("suelta", 0)}


def test_lo_oculto_a_mano_no_se_ofrece(escena, monkeypatch):
    from hub import slots
    _en_vivo(monkeypatch, VIEJO)
    slots.ocultar(escena, "suelta", 0)
    assert ("suelta", 0) not in _salen(escena)


def test_sin_servidor_de_tmux_no_se_ofrece_nada(escena, monkeypatch):
    monkeypatch.setattr(tmux, "actividad_de_ventanas", lambda: (None, {}))
    assert api.ventanas_sin_uso(escena, api.paneles_abiertos(escena), ahora=AHORA) == {
        "dias": 14, "ventanas": []}


@pytest.mark.parametrize("cambio", ["trabaja", "fondo", "hijo"])
def test_al_cerrar_se_vuelve_a_mirar_y_un_claude_que_ya_no_esta_ocioso_se_deja(escena, monkeypatch, cambio):
    from fastapi.testclient import TestClient
    from hub import web

    _transcript([_mensaje("assistant", VIEJO)])
    _en_vivo(monkeypatch, VIEJO)
    assert set(_salen(escena)) == {("claude", 0), ("suelta", 0)}   # lo que se pintó
    original = api.ventanas_sin_uso
    monkeypatch.setattr(api, "ventanas_sin_uso", lambda con, paneles: original(con, paneles, ahora=AHORA))
    cerradas = []
    monkeypatch.setattr(web, "_cerrar_ventanas", lambda panes, servidor: (cerradas.extend(panes) or len(panes), ""))
    if cambio == "trabaja":
        monkeypatch.setattr(entrega, "panel_apto", lambda pane: (False, "está trabajando ahora mismo"))
    elif cambio == "fondo":
        _sesion(monkeypatch, status="shell")
    else:
        _sesion(monkeypatch, hijos=[5150])

    r = TestClient(web.app).post("/trabajo/cerrar-quietas", follow_redirects=False,
                                 data={"pane_id": ["%1", "%3"], "servidor": "100"})
    assert r.status_code == 303
    assert cerradas == ["%3"]



# ── las piezas de /proc y de `sessions/` ─────────────────────────────────────


def test_los_hijos_y_la_ascendencia_salen_de_proc():
    import subprocess
    import sys
    padre = subprocess.Popen([sys.executable, "-c",
                              "import subprocess,time; subprocess.Popen(['sleep','30']); time.sleep(30)"])
    try:
        import time
        limite = time.monotonic() + 5
        while time.monotonic() < limite and not procesos.hijos(padre.pid):
            time.sleep(0.05)
        [hijo] = procesos.hijos(padre.pid)
        assert procesos.hijos(hijo) == []
        assert procesos.desciende_de(hijo, padre.pid) and procesos.desciende_de(padre.pid, padre.pid)
        assert not procesos.desciende_de(padre.pid, hijo)
        assert procesos.hijos(2 ** 22 + 7) is None
    finally:
        for pid in procesos.hijos(padre.pid) or []:
            os.kill(pid, 15)
        padre.kill()
        padre.wait()


def test_la_sesion_del_panel_es_la_de_su_proceso_y_no_la_de_otro_con_el_mismo_numero(tmp_path, monkeypatch):
    """Con dos servidores de tmux, `%0` se repite: el sufijo del panel no
    basta, el proceso tiene que colgar del raíz del panel."""
    sesiones = tmp_path / "sesiones"
    sesiones.mkdir()
    yo = os.getpid()
    (sesiones / "1.json").write_text(json.dumps(
        {"pid": 1, "sessionId": "ajena", "status": "idle", "tmux": "otro:@0.%0"}), encoding="utf-8")
    monkeypatch.setattr(orquestador, "_sesiones_de_claude", lambda: sesiones)
    monkeypatch.setattr(tmux, "pid_del_panel", lambda pane: os.getppid())
    assert orquestador.sesion_del_panel("%0") is None

    (sesiones / f"{yo}.json").write_text(json.dumps(
        {"pid": yo, "sessionId": CONV, "status": "shell", "tmux": "m:@0.%0"}), encoding="utf-8")
    assert orquestador.sesion_del_panel("%0")["status"] == "shell"
