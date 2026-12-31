"""Los subagentes no tienen un número: sólo se frena al que no cabe en la memoria (C-0611, 535; C-0616, 539)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time

import pytest

from hub import ajustes_claude, config, cupo, orquestador, transcripts
from hub.ganchos import cupo as gancho

A, B = (f"{x * 8}-0000-4000-8000-{x * 12}" for x in "ab")


@pytest.fixture
def cl(con, tmp_path, monkeypatch):
    """Una carpeta de Claude Code con dos sesiones abiertas, y el hook corrido de verdad."""
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "hub")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    (tmp_path / "claude" / "sessions").mkdir(parents=True)
    arranque = gancho._arranque(os.getpid())
    monkeypatch.setattr(orquestador, "sesiones_de_claude", lambda: tmp_path / "claude" / "sessions")

    def apunta(s, estado="idle", desde=time.time() - 3599):
        (tmp_path / "claude" / "sessions" / f"{s[0]}.json").write_text(json.dumps(
            {"pid": os.getpid(), "procStart": arranque, "sessionId": s, "startedAt": (time.time() - 3600) * 1000, "status": estado, "statusUpdatedAt": desde * 1000, "cwd": "/"}))
    for s in (A, B):
        apunta(s)

    class Cl:
        estado = staticmethod(apunta)
        ajustes = tmp_path / "claude" / "settings.json"

        def sin_memoria(self, falta=True):
            """Windows casi lleno, dicho por el hub; o con sitio de sobra."""
            cupo.archivo().parent.mkdir(parents=True, exist_ok=True)
            cupo.archivo().write_text(json.dumps({"formato": 2, "orden": "PREGUNTA", "pc": {"suma_mb": 0 if falta else 10**6, "medido": time.time()}}))

        def ram(self, hace=0, **frenadas):
            r = cupo.archivo().with_name("ram.json")
            r.write_text(json.dumps({"parte": "Memoria: ahora te tocan 9 GB.", "sesiones": {{"A": A, "B": B}[s]: {"nivel": 2, "frena": "ya te pasaste" if n else ""} for s, n in frenadas.items()}}))
            os.utime(r, (time.time() - hace,) * 2)

        def corre(self, evento, yo=A, entorno=None, **mas):
            r = subprocess.run([sys.executable, "-I", "-S", str(ajustes_claude.CUPO), str(cupo.archivo().parent)], capture_output=True, text=True, timeout=10, check=True,
                               input=json.dumps({"hook_event_name": evento, "session_id": yo, "cwd": "/", **mas}), env={"CLAUDE_CONFIG_DIR": str(tmp_path / "claude"), **(entorno or {})})
            assert not r.stderr
            return json.loads(r.stdout)["hookSpecificOutput"] if r.stdout else {}

        def lanza(self, uso, yo=A, nace=True, tool="Agent", **mas):
            """Pide uno; si le dejan, nace. Devuelve por qué no, o vacío."""
            sale = self.corre("PreToolUse", yo, tool_name=tool, tool_use_id=uso, **mas)
            assert sale.get("permissionDecision") in (None, "deny"), "nunca «allow»: se saltaría los permisos"
            if not sale and nace:
                self.ficha(uso, yo)
            return sale.get("permissionDecisionReason", "")

        def ficha(self, uso, yo=A, hace=0, ultima=None, sub="", **meta):
            d = tmp_path / "claude" / "projects" / "-x" / yo / "subagents" / sub
            d.mkdir(parents=True, exist_ok=True)
            (d / f"agent-{uso}.meta.json").write_text(json.dumps({"agentType": "x", "toolUseId": uso, **meta}))
            j = d / f"agent-{uso}.jsonl"
            j.write_text(json.dumps(ultima or {"type": "assistant", "message": {"role": "assistant", "stop_reason": "tool_use", "content": [{"type": "tool_use"}]}}) + "\n")
            os.utime(j, (time.time() - hace,) * 2)
            return j

        def acaba(self, uso, yo=A):
            self.ficha(uso, yo, finished=True)
    monkeypatch.setattr(gancho, "libre_mb", lambda pc=None, real=gancho.libre_mb: real(pc) if pc and pc["suma_mb"] == 0 else (30000, 3000))
    x = Cl()
    x.sin_memoria(False)
    return x


def test_no_hay_un_numero_y_sin_memoria_no_arranca_el_siguiente(cl):
    assert [cl.lanza(f"t{i}") for i in range(25)] == [""] * 25
    cl.sin_memoria()
    dice = cl.lanza("t25")
    assert "a la PC le queda poca memoria (0,0 GB)" in dice and "No lo reintentes" in dice and "PREGUNTA" in dice
    assert "No cabe otro" in cl.lanza("w", tool="Workflow", nace=False)
    assert "Haz tú esta parte" in cl.lanza("t26", agent_id="a1"), "uno anidado no puede quedarse esperando"


def test_la_que_se_paso_de_su_parte_no_lanza_mas_y_las_otras_si(cl):
    cl.ram(A=True, B=False)
    assert cl.lanza("a0") == "", "el primero arranca siempre"
    assert "ya te pasaste" in cl.lanza("a") and cl.lanza("b", yo=B) == ""
    cl.ram(hace=gancho.VALE_S + 5, A=True)
    assert cl.lanza("a") == "", "con el hub parado, lo último que dijo no la frena para siempre"


def test_sin_memoria_el_primero_pasa_y_el_resto_de_la_tanda_no(cl):
    """Una cuenta mala no deja a nadie sin trabajar (547), ni una tanda entera pasa por ser «el primero»."""
    cl.sin_memoria()
    assert "No cabe otro" in cl.lanza("w", tool="Workflow", nace=False), "un workflow son muchos"
    assert "Ahora lanza sólo uno" in cupo.decir(A)
    assert cl.lanza("t0", nace=False) == "" and "No cabe otro" in cl.lanza("t1", nace=False), "aún sin ficha, ya cuenta"
    assert "Ahora no lances más" in cupo.decir(A)
    cl.ficha("t0")
    os.utime(cupo.archivo().with_name("dicho") / f"primero-{A}", (time.time() - gancho.NACE_S - 1,) * 2)
    assert "No cabe otro" in cl.lanza("t1")
    cl.acaba("t0")
    assert cl.lanza("t2") == ""


def test_de_una_tanda_que_pregunta_a_la_vez_pasa_exactamente_uno(cl, tmp_path):
    """Ocho hooks de verdad a la vez, con la marca sin hacer y con la marca caducada."""
    cl.sin_memoria()
    marca = cupo.archivo().with_name("dicho") / f"primero-{A}"
    entrada = json.dumps({"hook_event_name": "PreToolUse", "session_id": A, "cwd": "/", "tool_name": "Agent"})
    salida = tmp_path / "ya"
    # Esperan todos a la misma señal: arrancar Python dura más que la carrera.
    guion = ("import os, runpy, sys, time\nwhile not os.path.exists(sys.argv[1]): time.sleep(0.0005)\n"
             "sys.argv = sys.argv[2:]\nrunpy.run_path(sys.argv[0], run_name='__main__')")
    for ronda in range(12):
        salida.unlink(missing_ok=True)
        if ronda % 2:
            os.utime(marca, (time.time() - gancho.NACE_S - 1,) * 2)
        else:
            marca.unlink(missing_ok=True)
        ps = [subprocess.Popen([sys.executable, "-I", "-S", "-c", guion, str(salida), str(ajustes_claude.CUPO), str(cupo.archivo().parent)],
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, env={"CLAUDE_CONFIG_DIR": str(tmp_path / "claude")}) for _ in range(8)]
        for p in ps:
            p.stdin.write(entrada)
            p.stdin.close()
        time.sleep(0.15)
        salida.touch()
        dicen = [p.stdout.read() for p in ps]
        for p in ps:
            p.wait()
            p.stdout.close()
        assert sum(not d for d in dicen) == 1, (ronda, sum(not d for d in dicen))


def test_se_le_explica_una_vez_y_a_las_que_ya_estaban_abiertas_tambien(cl):
    dice = cl.corre("SessionStart")["additionalContext"]
    assert "no hay un número máximo" in dice and "PREGUNTA" in dice and "no es un fallo" in dice
    assert cl.corre("UserPromptSubmit") == {} and cl.corre("PostToolBatch") == {}
    viejo = cupo.archivo().with_name("dicho") / f"cupo-{B}.json"
    viejo.write_text('{"n": 3}')
    assert "no hay un número máximo" in cl.corre("UserPromptSubmit", yo=B)["additionalContext"], "la que tenía un número se entera de que ya no"
    assert cl.corre("UserPromptSubmit", yo=B, agent_id="a1") == {} and cl.corre("UserPromptSubmit", yo=B) == {}


def test_la_memoria_se_reparte_entre_las_que_trabajan_segun_su_prioridad(con, cl):
    from hub import recursos
    con.execute("INSERT INTO equipo (id, nombre, icono, color, prioridad, orden) VALUES ('p','P','rayo',0,3,0), ('q','Q','rayo',0,1,1)")
    con.execute("INSERT INTO equipo_sesion (sesion, equipo_id, lider) VALUES (?, 'p', 1), (?, 'q', 1)", (A, B))

    def toca(s):
        return cupo.parte(12, s, cupo.trabajando(recursos.sesiones()), cupo.pesos(con))
    assert (toca(A), toca(B), toca(None)) == (12, 12, 12), "nadie trabaja: a la que empiece le toca todo"
    cl.estado(A, "busy")
    assert (toca(A), toca(B)) == (12, 3), "3 partes contra 1"
    cl.estado(B, "shell")
    assert (toca(A), toca(B)) == (9, 3)
    cl.estado(B, desde=time.time() - 5)
    assert toca(A) == 9, "entre dos mensajes no se le da su parte a otra"
    cl.estado(B, desde=time.time() - cupo.SIGUE_S - 1)
    assert toca(A) == 12


def test_preguntar_dice_como_va_y_lo_mismo_que_hara_el_hook(cl):
    cl.lanza("t0")
    cl.ram(A=False)
    dice = cupo.decir(A)
    assert "te tocan 9 GB" in dice and "Tienes 1 en marcha" in dice and "sin límite de número" in dice and "Caben más" in dice
    assert "hay 1" in cupo.decir("")
    cl.sin_memoria()
    assert "Ahora no lances más: a la PC le queda poca memoria" in cupo.decir(A)
    cupo.archivo().unlink()
    assert "Tienes 1 en marcha" in cupo.decir(A)


def test_a_los_agentes_del_hub_y_a_claude_p_no_les_toca_y_si_falla_deja_pasar(cl):
    cl.sin_memoria()
    cl.ficha("t0")
    assert cl.lanza("t", nace=False)
    assert not cl.corre("PreToolUse", tool_name="Agent", tool_use_id="t", cwd=str(config.HUB_HOME / "orquestador"))
    assert not cl.corre("PreToolUse", tool_name="Agent", tool_use_id="t", entorno={"CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})
    cupo.archivo().write_text('{"formato": 1, "general": 1, "total": 1, "sesiones": {}, "orden": "PREGUNTA", "pc": null}')
    assert not cl.corre("PreToolUse", tool_name="Agent", tool_use_id="t"), "el archivo de la versión anterior no estorba"
    cupo.archivo().write_text("{roto")
    assert not cl.corre("PreToolUse", tool_name="Agent", tool_use_id="t")


def test_ponerlo_y_quitarlo_deja_los_ajustes_como_estaban(cl):
    for antes in ({"model": "opus"}, {"env": {}}, {"env": {"OTRA": "1"}}):
        cl.ajustes.write_text(json.dumps(antes))
        ajustes_claude.poner("cupo")
        assert ajustes_claude.estado()["cupo"] and json.loads(cl.ajustes.read_text()).get("env") == antes.get("env")
        ajustes_claude.quitar("cupo")
        assert json.loads(cl.ajustes.read_text()) == antes and not ajustes_claude.estado()["cupo"]


def test_la_web_enciende_el_freno_solo_desde_la_pc(con, cl, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from hub import db, web
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(tmp_path / "hub.db"))
    c = TestClient(web.app)
    assert not c.post("/api/cupo", json={"general": 4, "total": None}).json()["ok"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert "sólo se enciende desde la PC" in c.post("/api/cupo", json={"avisa": True}).json()["error"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: True)
    assert c.post("/api/cupo", json={"avisa": True}).json()["ok"] and ajustes_claude.estado()["cupo"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert c.post("/api/cupo", json={"avisa": False}).json()["ok"] and not ajustes_claude.estado()["cupo"]


INTERRUMPIDO = {"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": "[Request interrupted by user for tool use]"}]}}
FINAL = {"type": "assistant", "message": {"role": "assistant", "stop_reason": "end_turn", "content": [{"type": "text", "text": "ok"}]}}


def test_no_quedan_plazas_fantasma(cl):
    """Medido con 2.1.354: el parado acaba en «[Request interrupted…», el de un
    workflow no lleva `finished`, y al reanudar uno su ficha deja de llevarlo."""
    cl.ficha("parado", ultima=INTERRUMPIDO)
    cl.ficha("workflow", ultima=FINAL, sub="workflows/wf_1")
    cl.ficha("callado", hace=gancho.QUIETO_S + 5)
    cl.ficha("de-otro-proceso", hace=0)
    assert len(gancho.en_marcha(A)) == 1 and gancho.en_marcha(A, time.time() + 5) == set()
    cl.ficha("workflow2", sub="workflows/wf_1")
    assert len(gancho.en_marcha(A)) == 2


def test_agentes_y_el_freno_cuentan_lo_mismo(cl, tmp_path):
    cl.ficha("uno")
    cl.ficha("dos", ultima=INTERRUMPIDO)
    cl.ficha("tres", sub="workflows/wf_1")
    ruta = tmp_path / "claude" / "projects" / "-x" / f"{A}.jsonl"
    assert len(transcripts.subagentes_vivos(ruta)) == len(gancho.en_marcha(A)) == 2


def test_vienen_encendidas_una_vez_y_si_las_quita_no_vuelven(con, cl, monkeypatch, tmp_path):
    from hub import db
    monkeypatch.setattr(db, "conectar", lambda *a: _SinCerrar(con))
    assert ajustes_claude.estrenar() == ["semana", "cupo", "ram"] and cupo.archivo().exists()
    assert ajustes_claude.estrenar() == []
    ajustes_claude.quitar("cupo")
    assert ajustes_claude.estrenar() == [] and ajustes_claude.estado()["semana"] and not ajustes_claude.estado()["cupo"]
    ajustes_claude.quitar()
    assert ajustes_claude.estrenar() == [] and not ajustes_claude.estado()["semana"]
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "no-hay"))
    ajustes_claude._estrenadas().unlink()
    assert ajustes_claude.estrenar() == [] and not (tmp_path / "no-hay").exists(), "sin Claude Code no crea su carpeta"


class _SinCerrar:
    def __init__(self, con):
        self._con = con

    def __getattr__(self, n):
        return getattr(self._con, n)

    def close(self):
        pass
