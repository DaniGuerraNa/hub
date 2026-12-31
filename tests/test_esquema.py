"""El hook que hace valer el organigrama dentro de cada Claude (C-0603, 532).

Se prueba como corre de verdad: el guion aparte, con lo que Claude Code le da."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from hub import ajustes_claude, declarado

A, B, C, D = (f"{x * 8}-0000-4000-8000-{x * 12}" for x in "abcd")


class Claude:
    """Una carpeta de Claude Code con las sesiones A, B, C y D abiertas."""

    def __init__(self, raiz: Path):
        self.casa, self.hub = raiz / "claude", raiz / "encendido"
        (self.casa / "sessions").mkdir(parents=True)
        self.hub.mkdir()
        self.arranque = Path(f"/proc/{os.getpid()}/stat").read_text().rsplit(")", 1)[1].split()[19]
        for i, (s, n) in enumerate({A: "lider", B: "sub", C: "web", D: "otra"}.items()):
            self.abre(i, s, n)
        self.esquema({A: {"v": "1", "dice": "Eres el líder", "habla": [B], "contesta": [C]}, B: {"v": "2", "dice": "Tu líder", "habla": [A], "contesta": []}})

    def abre(self, i, sesion, nombre, arranque=None):
        (self.casa / "sessions" / f"{i}.json").write_text(json.dumps({"pid": os.getpid(), "procStart": arranque or self.arranque, "sessionId": sesion, "startedAt": 1000 * (time.time() - 60),
                                                                      "name": nombre, "messagingSocketPath": f"/run/{i}.sock"}))

    def esquema(self, sesiones):
        (self.hub / "esquema.json").write_text(json.dumps({"formato": 1, "sesiones": sesiones}))

    def corre(self, evento, yo=A, aplica=True, **mas):
        entrada = {"hook_event_name": evento, "session_id": yo, "transcript_path": str(self.casa / f"{yo}.jsonl"), **mas}
        r = subprocess.run([sys.executable, "-I", "-S", str(ajustes_claude.ESQUEMA), str(self.hub), *(["aplica"] if aplica else [])],
                           input=json.dumps(entrada), capture_output=True, text=True, timeout=10, check=False,
                           env={"CLAUDE_CONFIG_DIR": str(self.casa), "CLAUDE_PID": str(os.getpid())})
        assert r.returncode in (0, 2), r.stderr
        return r.returncode, json.loads(r.stdout)["hookSpecificOutput"] if r.stdout else {}, r.stderr

    def manda(self, a, yo=A, aplica=True, clase="name", **mas):
        codigo, sale, _ = self.corre("PreToolUse", yo, aplica, tool_name="SendMessage", tool_input={"to": a, "recipient_kind": clase, "message": "SECRETO"}, **mas)
        return "deny" if codigo == 2 else sale.get("permissionDecision")

    def dicho(self, yo=A, evento="UserPromptSubmit", **mas):
        return self.corre(evento, yo, **mas)[1].get("additionalContext", "")

    def recados(self):
        ruta = self.hub / "recados.jsonl"
        return [json.loads(x) for x in ruta.read_text().splitlines()] if ruta.exists() else []


@pytest.fixture
def cl(tmp_path):
    return Claude(tmp_path)


def test_pasa_lo_conectado_y_lo_demas_no(cl):
    assert cl.manda("sub") == "allow" and cl.manda("otra") == "deny" and cl.manda("sub", yo=D) == "deny"
    assert [(n["a"], n["ok"]) for n in cl.recados()] == [(B, True), (D, False), (B, False)]
    assert "SECRETO" not in (cl.hub / "recados.jsonl").read_text()


def test_por_su_direccion_y_por_su_referencia_es_la_misma(cl):
    assert cl.manda("uds:/run/1.sock") == "allow" and cl.manda("sub [a1b2]") == "allow" and cl.manda(B) == "allow"
    assert cl.manda("uds:/run/3.sock") == "deny"


def test_contesta_solo_a_quien_le_escribio(cl):
    assert cl.manda("web") == "deny"
    (cl.hub / "recados.jsonl").write_text(json.dumps({"t": time.time(), "q": "recado", "s": C, "a": A, "ok": True}) + "\n")
    assert cl.manda("web") == "allow"


def test_un_mensaje_que_no_salio_no_da_derecho_a_contestar(cl):
    (cl.hub / "recados.jsonl").write_text(json.dumps({"t": time.time(), "q": "recado", "s": C, "a": A, "ok": False, "m": "x"}) + "\n")
    assert cl.manda("web") == "deny"


def test_con_sus_subagentes_habla_siempre(cl):
    sub = cl.casa / D / "subagents"
    sub.mkdir(parents=True)
    (sub / "agent-a1b2c3.meta.json").write_text(json.dumps({"name": "web"}))
    (sub / "agent-d4.meta.json").write_text(json.dumps({"name": "revisor", "finished": True}))
    assert cl.manda("revisor", yo=D) is None
    # Se llama igual que otra sesión: Claude Code se lo da al subagente.
    assert cl.manda("web", yo=D) is None and cl.manda("a1b2c3", yo=D) is None and cl.manda("main", yo=D) is None
    assert cl.manda("xyz", yo=D, clase="agent") is None and cl.recados() == []


def test_un_nombre_repetido_solo_pasa_si_puede_con_todas(cl):
    cl.abre(3, D, "sub")
    assert cl.manda("sub") == "deny"
    cl.esquema({A: {"habla": [B, D], "contesta": []}})
    assert cl.manda("sub") == "allow"


def test_fuera_de_esta_maquina_o_cerrada_no_sale(cl):
    cl.abre(1, B, "sub", arranque="1")      # otro proceso heredó su número
    assert cl.manda("sub") == "deny" and cl.manda("bridge:cse_01") == "deny" and cl.manda("") == "deny" and cl.manda("*") == "deny"


@pytest.mark.parametrize("contenido", [None, "", "[]", '{"sesiones": 3}'])
def test_sin_saber_la_regla_no_sale_nada_a_otra_sesion(cl, contenido):
    ruta = cl.hub / "esquema.json"
    ruta.unlink() if contenido is None else ruta.write_text(contenido)
    assert cl.manda("sub") == "deny" and cl.manda("main") is None


def test_si_el_hook_revienta_el_mensaje_no_sale_y_lo_demas_sigue(cl):
    cl.esquema({A: {"habla": 7}})
    assert cl.manda("sub") == "deny" and cl.manda("sub", aplica=False) is None
    cl.esquema({A: 7})
    assert cl.corre("UserPromptSubmit")[0] == 0


def test_dos_que_se_contestan_solas_tienen_tope(cl):
    assert [cl.manda("sub") if i % 2 else cl.manda("lider", yo=B) for i in range(13)] == ["allow"] * 12 + ["deny"]
    viejo = [{**n, "t": n["t"] - 3700} for n in cl.recados()]
    (cl.hub / "recados.jsonl").write_text("".join(json.dumps(n) + "\n" for n in viejo))
    assert cl.manda("sub") == "allow"


def test_mirando_no_impide_nada_y_apunta_lo_que_no_tocaba(cl):
    assert cl.manda("otra", aplica=False) is None and cl.manda("sub", aplica=False) is None
    assert [(n["ok"], n.get("o")) for n in cl.recados()] == [(False, 1), (True, None)]
    (cl.hub / "esquema.json").unlink()
    cl.manda("otra", aplica=False)
    assert len(cl.recados()) == 2, "sin organigrama no hay nada que apuntar"


def test_le_dice_lo_suyo_una_vez_y_cuando_cambia(cl):
    assert cl.dicho() == "Eres el líder" and cl.dicho() == "" and cl.dicho(evento="PostToolBatch") == ""
    cl.esquema({A: {"v": "9", "dice": "Ahora otra cosa"}})
    assert cl.dicho(evento="PostToolBatch") == "Ahora otra cosa"
    cl.esquema({})
    assert "quitó" in cl.dicho() and cl.dicho() == ""


def test_al_reabrir_o_resumir_lo_vuelve_a_decir(cl):
    cl.dicho()
    assert cl.dicho(evento="SessionStart", source="compact") == "Eres el líder" and cl.dicho() == ""


def test_a_quien_no_esta_en_el_organigrama_no_le_dice_nada(cl):
    assert cl.dicho(yo=D) == "" and not (cl.hub / "dicho").exists()


def test_un_subagente_no_gasta_el_aviso_de_su_sesion(cl):
    assert cl.dicho(agent_id="x", evento="PostToolBatch") == "" and cl.dicho() == "Eres el líder"


def test_clear_se_apunta_para_que_la_nueva_herede(cl):
    cl.corre("SessionStart", yo=D, source="clear")
    cl.corre("SessionStart", yo=D, source="resume")
    assert [(n["q"], n["s"], n["p"]) for n in cl.recados()] == [("clear", D, f"{os.getpid()}:{cl.arranque}")]


# ── Ponerlo y quitarlo ───────────────────────────────────────────────────────


@pytest.fixture
def ajustes(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    return tmp_path / "settings.json"


@pytest.mark.parametrize("antes", [None, {"model": "opus"}, {"crossSessionInbound": "refuse", "hooks": {"SessionStart": [{"hooks": [{"command": "suyo"}]}]}}])
def test_aplicar_y_quitar_deja_los_ajustes_como_estaban(ajustes, antes):
    if antes is not None:
        ajustes.write_text(json.dumps(antes))
    ajustes_claude.poner("equipos")
    d = json.loads(ajustes.read_text())
    assert ajustes_claude.estado()["equipos"] == "observa" and d.get("crossSessionInbound") == (antes or {}).get("crossSessionInbound")
    for _ in range(2):
        ajustes_claude.poner("equipos", aplica=True)
    d = json.loads(ajustes.read_text())
    assert ajustes_claude.estado()["equipos"] == "aplica" and d["crossSessionInbound"] == "accept"
    assert [h["onFailure"] for g in d["hooks"]["PreToolUse"] for h in g["hooks"]] == ["block"]
    ajustes_claude.poner("equipos")
    assert json.loads(ajustes.read_text()).get("crossSessionInbound") == (antes or {}).get("crossSessionInbound")
    ajustes_claude.poner("equipos", aplica=True)
    ajustes_claude.quitar("equipos")
    assert json.loads(ajustes.read_text()) == (antes or {}) and ajustes_claude.estado()["equipos"] == "no"


def test_freno_y_permiso_entran_en_una_sola_escritura(ajustes, monkeypatch):
    """Entre medias, cualquier sesión le hablaría a cualquiera."""
    vistos = []
    de_verdad = ajustes_claude._escribir

    def mira(ruta, datos, *a, **k):
        if ruta.name == "settings.json":
            vistos.append(json.loads(datos))
        return de_verdad(ruta, datos, *a, **k)

    monkeypatch.setattr(ajustes_claude, "_escribir", mira)
    ajustes_claude.poner("equipos", aplica=True)
    ajustes_claude.quitar("equipos")
    assert [("crossSessionInbound" in v, " aplica" in json.dumps(v)) for v in vistos] == [(True, True), (False, False)]


def test_si_el_lo_cambio_despues_se_respeta(ajustes):
    ajustes_claude.poner("equipos", aplica=True)
    d = json.loads(ajustes.read_text())
    ajustes.write_text(json.dumps({**d, "crossSessionInbound": "refuse"}))
    assert ajustes_claude.estado()["equipos"] == "a medias"
    ajustes_claude.quitar("equipos")
    assert json.loads(ajustes.read_text())["crossSessionInbound"] == "refuse"


def test_las_dos_piezas_no_se_estorban_y_quitar_se_lleva_las_dos(ajustes):
    ajustes_claude.poner()
    ajustes_claude.poner("equipos", aplica=True)
    e = ajustes_claude.estado()
    assert e["puesto"] and e["equipos"] == "aplica"
    ajustes_claude.quitar("encendido")
    assert ajustes_claude.estado()["equipos"] == "aplica" and not ajustes_claude.estado()["puesto"]
    ajustes_claude.poner()
    ajustes_claude.quitar()
    assert json.loads(ajustes.read_text()) == {}
    assert not declarado.buzon().with_name("mensajes-antes-del-hub.json").exists()


def test_lo_que_se_pone_corre_tal_cual(ajustes):
    """La orden escrita en los ajustes, no una parecida."""
    ajustes_claude.poner("equipos", aplica=True)
    d = json.loads(ajustes.read_text())
    orden = d["hooks"]["PreToolUse"][0]["hooks"][0]["command"]
    r = subprocess.run(["bash", "-c", orden], input=json.dumps({"hook_event_name": "PreToolUse", "session_id": A, "tool_input": {"to": "quien sea"}}),
                       capture_output=True, text=True, timeout=10, check=False)
    assert r.returncode == 0 and '"deny"' in r.stdout


# ── Lo que encontró el revisor ───────────────────────────────────────────────


def test_un_subagente_ya_terminado_no_abre_paso_a_una_sesion_con_su_nombre(cl):
    sub = cl.casa / A / "subagents"
    sub.mkdir(parents=True)
    ficha = sub / "agent-x1.meta.json"
    ficha.write_text(json.dumps({"name": "otra", "finished": True}))
    assert cl.manda("otra") == "deny" and cl.recados()[-1]["ok"] is False
    ficha.write_text(json.dumps({"name": "otra"}))
    assert cl.manda("otra") is None, "en marcha: es el suyo"
    os.utime(ficha, (time.time() - 3600,) * 2)      # de antes de un apagón y un --resume
    assert cl.manda("otra") == "deny"


def test_team_lead_solo_pasa_si_no_es_el_nombre_de_una_sesion(cl):
    assert cl.manda("team-lead") is None
    cl.abre(3, D, "team-lead")
    assert cl.manda("team-lead") == "deny"


def test_al_girar_el_registro_no_se_olvida_quien_escribio(cl):
    (cl.hub / "recados.antes").write_text(json.dumps({"t": time.time(), "q": "recado", "s": C, "a": A, "ok": True}) + "\n")
    assert cl.manda("web") == "allow"


def test_a_un_proyecto_que_no_se_toca_se_le_dice_por_eso(cl):
    cl.esquema({A: {"habla": [], "contesta": []}, B: {"habla": [], "veda": 1}})
    assert cl.manda("sub") == "deny" and "no tocar nunca" in cl.recados()[-1]["m"]


def _entrada(ajustes):
    return json.loads(ajustes.read_text()).get("crossSessionInbound")


def test_el_permiso_no_se_queda_sin_su_freno(ajustes, monkeypatch, tmp_path):
    nota = declarado.buzon().with_name("mensajes-antes-del-hub.json")
    ajustes_claude.poner("equipos", aplica=True)
    nota.unlink()                                   # se perdió: sólo avisar, y quitar
    ajustes_claude.poner("equipos")
    assert _entrada(ajustes) is None and ajustes_claude.estado()["equipos"] == "observa"
    ajustes_claude.poner("equipos", aplica=True)
    with monkeypatch.context() as m:                # lo quita otra instalación
        m.setattr(declarado, "buzon", lambda: tmp_path / "otra" / "ordenes.jsonl")
        ajustes_claude.quitar("equipos")
    assert _entrada(ajustes) is None


def test_si_alguien_quita_el_hook_a_mano_se_ve_y_se_arregla(ajustes):
    ajustes_claude.poner("equipos", aplica=True)
    ajustes.write_text(json.dumps({"crossSessionInbound": "accept"}))
    assert ajustes_claude.estado()["equipos"] == "a medias"
    ajustes_claude.quitar("equipos")
    assert json.loads(ajustes.read_text()) == {} and ajustes_claude.estado()["equipos"] == "no"


def test_con_todos_los_hooks_apagados_no_se_aplica_nada(ajustes):
    ajustes.write_text('{"disableAllHooks": true}')
    with pytest.raises(ajustes_claude.NoSeEntiende, match="disableAllHooks"):
        ajustes_claude.poner("equipos", aplica=True)
    assert json.loads(ajustes.read_text()) == {"disableAllHooks": True}
    ajustes.write_text("{}")
    ajustes_claude.poner("equipos", aplica=True)
    ajustes.write_text(json.dumps({**json.loads(ajustes.read_text()), "disableAllHooks": True}))
    assert ajustes_claude.estado()["equipos"] == "a medias"


@pytest.mark.parametrize("raro", [{"Stop": [{"hooks": 5}]}, {"Stop": "x"}, {"Notification": [3]}])
def test_unos_ajustes_con_forma_rara_no_se_tocan(ajustes, raro):
    ajustes.write_text(json.dumps({"hooks": raro}))
    assert ajustes_claude.estado()["error"]
    for hacer in (ajustes_claude.poner, ajustes_claude.quitar):
        with pytest.raises(ajustes_claude.NoSeEntiende):
            hacer()
    assert json.loads(ajustes.read_text()) == {"hooks": raro}
