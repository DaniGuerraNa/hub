"""Para qué es cada cosa encendida, y lo que el hub añade a Claude Code (C-0604)."""

import json
import os
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone

import pytest

from hub import ajustes_claude, api, declarado, procesos, recursos

NACIO = datetime(2026, 12, 22, 10, 0, 0, tzinfo=timezone.utc)
LLAVE = "sk-ant-api03-" + "x" * 40


def _cosa(**mas):
    return {"clave": "1:1", "nombre": "web.py", "lanzador": None, "puertos": [8802], "sesion": "s1",
            "desde": NACIO.isoformat(), **mas}


def _nota(antes=1.0, **mas):
    return {"t": NACIO.timestamp() - antes, "s": "s1", "a": None, "k": None, "d": "x", "p": set(), "g": set(), "f": True, **mas}


# ── El hook ──────────────────────────────────────────────────────────────────


def _hook(destino, entrada):
    return subprocess.run([sys.executable, "-I", "-S", str(ajustes_claude.GANCHO), str(destino)], input=entrada,
                          capture_output=True, text=True, timeout=10)


def test_el_hook_apunta_lo_justo_y_no_la_orden(tmp_path):
    e = {"session_id": "s1", "agent_id": "ab1", "agent_type": "Explore", "tool_name": "Bash", "tool_input": {
        "command": f"TOKEN={LLAVE} PIN=4821 python3 /x/privado/web.py --puerto 8802 --max 70000 & cat otro.py", "description": "Levantar la\n maqueta"}}
    r = _hook(tmp_path / "b", json.dumps(e))
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")
    n = json.loads((tmp_path / "b").read_text())
    assert n.pop("t") == pytest.approx(time.time(), abs=5)
    assert n == {"s": "s1", "a": "ab1", "k": "Explore", "d": "Levantar la maqueta", "p": [8802], "g": ["web.py"], "f": True}
    assert (tmp_path / "b").stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("entrada", ["", "no es json", "[]", '{"tool_input": 3}', "null"])
def test_el_hook_nunca_estorba(tmp_path, entrada):
    for destino in (tmp_path / "b", tmp_path / "no-existe" / "b"):
        r = _hook(destino, entrada)
        assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


# ── Casar la orden con lo que abrió ──────────────────────────────────────────


@pytest.mark.parametrize(("notas", "sale"), [
    ([_nota(d="suya", p={8802})], "suya"),
    ([_nota(60, d="por el guion", g={"web.py"}), _nota(2, d="otra cosa")], "por el guion"),
    ([_nota(9, d="vieja", p={8802}), _nota(1, d="la última", p={8802})], "la última"),
    ([_nota(1, d="pegada")], "pegada"),
    ([_nota(1, d="una", a="a1"), _nota(2, d="otra", a="a2")], None),         # adivinar no vale
    # Mirar si el puerto está libre, que es lo que pide la regla, no es abrirlo.
    ([_nota(5, d="mirar", p={8802}, f=False), _nota(1, d="Levantar", a="a1")], "Levantar"),
    ([_nota(1, d="Levantar", a="a1", p={8802}), _nota(0, d="comprobar", a="a2", p={8802}, f=False)], "Levantar"),
    ([_nota(1, d="uno", a="a1", p={8802}), _nota(0, d="otro", a="a2", p={8802})], None),
    ([_nota(1, d="sólo mira", f=False)], None), ([_nota(1, d="una"), _nota(2, d="otra")], None),
    ([_nota(9, d="Correr el guion", g={"web.py"}, f=False)], "Correr el guion"),
    ([_nota(30, d="lejos")], None), ([_nota(300, d="lejísimos", p={8802})], None),
    ([_nota(-5, d="después", p={8802})], None), ([_nota(1, s="s2", d="de otra", p={8802})], None), ([], None)])
def test_se_casa_con_la_orden_que_lo_abrio_y_si_no_esta_claro_no_se_dice(notas, sale):
    n = declarado.casar(_cosa(), notas)
    assert (n and n["d"]) == sale


def test_vale_tambien_el_guion_que_lo_sostiene():
    antes = (NACIO - timedelta(minutes=15)).isoformat()
    dev = _cosa(lanzador="dev.sh", lanzador_desde=antes)
    # Lo relanzó su guion: la orden que pasaba por ahí no tuvo que ver.
    assert declarado.casar(dev, [_nota(1, d="Ver el estado de git")]) is None
    assert declarado.casar(dev, [_nota(1, d="git"), _nota(901, d="con su guion", g={"dev.sh"})])["d"] == "con su guion"


@pytest.mark.parametrize(("orden", "p", "g", "f"), [
    ("recursos puerto 8802", [8802], [], False), ("curl -s localhost:8802/x?a=1&b=2", [8802], [], False),
    ("npm run dev &", [], [], True), ("PORT=5173 nohup npm run dev > l 2>&1", [5173], [], True),
    ("cat web.py && grep x a.js", [], [], False), ("cd /x && ./dev.sh 2>&1 | tee l", [], ["dev.sh"], False),
    ("timeout 30 python3 -u a/b.py &> l", [], ["b.py"], False), ("python3 -m http.server 8000 &", [8000], [], True),
    ("(uv run --no-sync c.py &)", [], ["c.py"], True), ("make x && make y || true", [], [], False)])
def test_el_hook_distingue_abrir_de_mirar(tmp_path, orden, p, g, f):
    _hook(tmp_path / "b", json.dumps({"session_id": "s", "tool_input": {"command": orden}}))
    n = json.loads((tmp_path / "b").read_text())
    assert (n["p"], n["g"], n["f"]) == (p, g, f)


def test_lo_ya_sabido_no_cambia_de_dueno(con, encendido):
    _apuntar({"d": "Levantar", "a": "ab1", "k": "Plan", "p": [8802]})
    declarado.recoger(con)
    declarado.buzon().unlink()
    _apuntar({"d": "Otra cosa", "a": "zz9", "k": "Explore", "p": [8802]})
    declarado.recoger(con)
    c = _dicho(con, encendido)
    assert (c["para_que"], c["agente"]) == ("Levantar", "ab1")


@pytest.fixture
def encendido(monkeypatch):
    """Una cosa que vive de verdad (este mismo proceso), abierta ahora."""
    h = procesos.huella(os.getpid())
    cosas = [_cosa(clave=f"{h['pid']}:{h['arranque']}", desde=datetime.now(timezone.utc).isoformat(timespec="seconds"))]
    monkeypatch.setattr(recursos, "leer", lambda: {"cosas": [dict(c) for c in cosas]})
    return cosas


def _apuntar(*notas):
    declarado.buzon().parent.mkdir(parents=True, exist_ok=True)
    with declarado.buzon().open("a") as f:
        for n in notas:
            f.write(json.dumps({"t": time.time(), "s": "s1", "a": None, "k": None, "d": "", "p": [], "g": [], "f": True, **n}) + "\n")
        f.write('{"t": 1, "s"\nbasura\n')


def _dicho(con, cosas):
    declarado.anadir(con, cosas)
    return cosas[0]


def test_se_sabe_al_momento_y_sigue_sabiendose_cuando_el_buzon_ya_no_esta(con, encendido):
    _apuntar({"d": f"Servir la maqueta con {LLAVE}", "a": "ab1", "k": "Explore", "p": [8802]})
    c = _dicho(con, encendido)
    assert c["para_que"].startswith("Servir la maqueta") and LLAVE not in c["para_que"]
    assert (c["agente"], c["agente_tipo"], c["motivo"]) == ("ab1", "Explore", "")
    declarado.recoger(con)
    declarado.buzon().unlink()
    c = _dicho(con, encendido)
    assert c["para_que"].startswith("Servir la maqueta") and c["agente"] == "ab1"
    assert LLAVE not in "\n".join(con.iterdump())


def test_lo_que_ya_no_vive_se_olvida_y_el_buzon_gira_sin_perder_nada(con, encendido, monkeypatch):
    monkeypatch.setattr(declarado, "GIRAR", 10)
    con.execute("INSERT INTO encendido_dicho (clave, para_que, cuando) VALUES ('999999:1', 'x', 'x')")
    _apuntar({"d": "uno", "p": [8802]})
    declarado.recoger(con)
    assert [f["para_que"] for f in con.execute("SELECT para_que FROM encendido_dicho")] == ["uno"]
    assert not declarado.buzon().exists() and [n["d"] for n in declarado._notas()] == ["uno"]


def test_sin_hook_no_pasa_nada(con, encendido):
    assert declarado.recoger(con) == 0
    assert _dicho(con, encendido)["para_que"] == ""


def test_claude_dice_para_que_es_y_por_que_se_queda_solo_de_lo_suyo(con, encendido):
    _apuntar({"d": "Arrancar", "a": "ab1", "k": "Plan", "p": [8802]})
    declarado.recoger(con)
    declarado.decir(con, "s1", puerto=8802, se_queda="  Para que lo pruebes  mañana ")
    c = _dicho(con, encendido)
    assert (c["para_que"], c["motivo"], c["agente"]) == ("Arrancar", "Para que lo pruebes mañana", "ab1")
    declarado.decir(con, "s1", guion="web.py", para_que="La maqueta")
    c = _dicho(con, encendido)
    assert (c["para_que"], c["motivo"]) == ("La maqueta", "Para que lo pruebes mañana")
    for sesion in ("s2", ""):
        with pytest.raises(LookupError):
            declarado.decir(con, sesion, puerto=8802, para_que="x")
    with pytest.raises(LookupError, match="web.py :8802"):
        declarado.decir(con, "s1", puerto=9999, para_que="x")
    for motivo in ("", ".", "ok", "-- --"):
        with pytest.raises(ValueError):
            declarado.decir(con, "s1", puerto=8802, se_queda=motivo)


@pytest.mark.parametrize("recogido", [False, True])
def test_decir_por_que_se_queda_antes_de_que_se_recoja_no_pierde_lo_apuntado(con, encendido, recogido):
    """Visto con un Claude de verdad: lo declaró a los diez segundos."""
    _apuntar({"d": "Arrancar", "a": "ab1", "k": "Plan", "p": [8802]})
    declarado.decir(con, "s1", puerto=8802, se_queda="La prueba")
    if recogido:
        declarado.recoger(con)
        declarado.buzon().unlink()
    c = _dicho(con, encendido)
    assert (c["para_que"], c["motivo"], c["agente"], c["agente_tipo"]) == ("Arrancar", "La prueba", "ab1", "Plan")


def test_desde_la_terminal_la_sesion_sale_de_su_marca(encendido, monkeypatch, capsys):
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    orden = ["declarar", "--puerto", "8802", "--se-queda", "Lo pidió él"]
    assert recursos.main(orden) == 2 and "sesión de Claude" in capsys.readouterr().err
    monkeypatch.setenv("CLAUDE_CODE_SESSION_ID", "s1")
    assert recursos.main(orden) == 0 and "Apuntado" in capsys.readouterr().out
    assert recursos.main(["declarar", "--puerto", "9", "--se-queda", "x"]) == 2


def test_lo_que_su_claude_explico_deja_de_estar_por_revisar(con, monkeypatch, encendido):
    encendido[0].update(servicio=None, sesion_viva=False, en_tmux=False, tecnologia="Python", sesion_nombre=None)
    monkeypatch.setattr(recursos, "leer", lambda: {"cosas": [dict(c) for c in encendido], "sesiones": {}, "ajenos": []})
    assert api.agentes(con)["cosas"][0]["por_revisar"] is True
    declarado.decir(con, "s1", puerto=8802, para_que="La maqueta")
    assert api.agentes(con)["cosas"][0]["por_revisar"] is True, "decir qué es no es decir por qué se queda"
    declarado.decir(con, "s1", puerto=8802, se_queda="Lo está probando")
    c = api.agentes(con)["cosas"][0]
    assert c["por_revisar"] is False and c["motivo"] == "Lo está probando"


# ── Poner y quitar ───────────────────────────────────────────────────────────


@pytest.fixture
def claude(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    (tmp_path / "claude").mkdir()
    return tmp_path / "claude"


SUYO = {"model": "opus", "permissions": {"deny": ["Bash(rm:*)"]}, "hooks": {
    "Stop": [{"hooks": [{"type": "command", "command": "avisa.sh"}]}],
    "PreToolUse": [{"matcher": "Bash", "hooks": [{"type": "command", "command": "suyo.sh"}]}, {"matcher": "Edit", "hooks": []}]}}


@pytest.mark.parametrize("antes", [None, {}, {"model": "opus"}, SUYO])
def test_ponerlo_y_quitarlo_deja_lo_suyo_como_estaba(claude, antes):
    ajustes = claude / "settings.json"
    if antes is not None:
        ajustes.write_text(json.dumps(antes))
    assert ajustes_claude.estado()["puesto"] is False
    ajustes_claude.poner()
    ajustes_claude.poner()                                      # dos veces no pone dos
    puesto = json.loads(ajustes.read_text())
    assert ajustes_claude.estado() == {"puesto": True, "gancho": True, "regla": True, "error": "", "equipos": "no", "semana": False, "cupo": False, "ram": False}
    assert str(puesto).count("ganchos/encendido.py") == str(ajustes_claude._orden()).count("ganchos/encendido.py")
    for clave in ("model", "permissions"):
        assert puesto.get(clave) == (antes or {}).get(clave)
    if antes is SUYO:
        assert puesto["hooks"]["Stop"] == SUYO["hooks"]["Stop"] and puesto["hooks"]["PreToolUse"][:2] == SUYO["hooks"]["PreToolUse"]
    assert ajustes_claude.quitar() is True
    copia = declarado.buzon().with_name("settings-antes-del-hub.json")
    if antes:
        assert json.loads(copia.read_text()) == antes and copia.stat().st_mode & 0o777 == 0o600
    assert {x.name for x in claude.iterdir()} == {"settings.json", "rules"}, "no deja nada suelto"
    assert json.loads(ajustes.read_text()) == (antes or {})
    assert not (claude / "rules" / "hub.md").exists() and ajustes_claude.estado()["puesto"] is False


@pytest.mark.parametrize("roto", ["{ // comentario\n}", "[]", '{"hooks": []}', '{"hooks": {"PreToolUse": {}}}',
                                  '{"hooks": {"PreToolUse": [{"hooks": 5}]}}', '{"hooks": {"PreToolUse": [3]}}'])
def test_unos_ajustes_que_no_se_entienden_no_se_tocan(claude, roto):
    (claude / "settings.json").write_text(roto)
    for hacer in (ajustes_claude.poner, ajustes_claude.quitar):
        with pytest.raises(ajustes_claude.NoSeEntiende):
            hacer()
    assert (claude / "settings.json").read_text() == roto and not (claude / "rules").exists()
    e = ajustes_claude.estado()
    assert e["puesto"] is False and "no se ha tocado" in e["error"]


def test_unos_ajustes_enlazados_siguen_siendo_un_enlace(claude, tmp_path):
    (tmp_path / "repo.json").write_text("{}")
    (claude / "settings.json").symlink_to(tmp_path / "repo.json")
    ajustes_claude.poner()
    assert (claude / "settings.json").is_symlink() and "encendido.py" in (tmp_path / "repo.json").read_text()


def test_una_regla_escrita_a_mano_no_se_borra_ni_se_pisa(claude):
    (claude / "rules").mkdir()
    (claude / "rules" / "hub.md").write_text("# Lo mío\n")
    with pytest.raises(ajustes_claude.NoSeEntiende, match="hub.md"):
        ajustes_claude.poner()
    ajustes_claude.quitar()
    assert (claude / "rules" / "hub.md").read_text() == "# Lo mío\n"


def test_lo_que_el_retoque_en_la_regla_no_se_pierde(claude):
    ajustes_claude.poner()
    regla = claude / "rules" / "hub.md"
    regla.write_text(regla.read_text() + "\n- MÍA: nunca el 5432.\n")
    assert ajustes_claude.estado()["puesto"] is True
    ajustes_claude.poner()
    assert "MÍA" in regla.read_text()
    assert ajustes_claude.quitar() is False and "MÍA" in regla.read_text()
    assert ajustes_claude.estado()["gancho"] is False


def test_una_regla_de_una_version_anterior_se_pone_al_dia(claude, monkeypatch):
    monkeypatch.setattr(ajustes_claude, "REGLA", "# Otra\n\nvieja {hub}\n")
    ajustes_claude.poner()
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    assert ajustes_claude.estado()["regla"] is False
    ajustes_claude.poner()
    assert ajustes_claude.estado()["puesto"] is True


def test_si_claude_code_lo_cambia_a_la_vez_no_se_pisa(claude, monkeypatch):
    ajustes = claude / "settings.json"
    ajustes.write_text('{"model": "opus"}')
    veces, de_verdad = [], os.fsync

    def _cambia(fd):
        de_verdad(fd)
        if len(veces) < 2:
            veces.append(1)
            ajustes.write_text('{"model": "sonnet", "n": %d}' % len(veces))
    monkeypatch.setattr(ajustes_claude.os, "fsync", _cambia)
    ajustes_claude.poner()
    assert json.loads(ajustes.read_text())["model"] == "sonnet" and ajustes_claude.estado()["puesto"]


def test_medio_emoji_o_una_regla_rara_no_tumban_nada(claude):
    (claude / "settings.json").write_text('{"x": "\\ud83d"}')
    ajustes_claude.poner()
    assert json.loads((claude / "settings.json").read_text())["x"] == "\ud83d"
    (claude / "rules" / "hub.md").write_bytes("# Mío ñ".encode("latin-1"))
    assert ajustes_claude.estado()["regla"] is False


def test_ponerlo_sólo_desde_la_pc_y_quitarlo_desde_cualquiera(claude, monkeypatch):
    from fastapi.testclient import TestClient

    from hub import web
    c = TestClient(web.app)
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert "sólo se pone desde la PC" in c.post("/api/agentes/declara", json={"si": True}).json()["error"]
    assert not (claude / "settings.json").exists()
    monkeypatch.setattr(web, "_desde_casa", lambda r: True)
    assert c.post("/api/agentes/declara", json={"si": True}).json()["ok"] and ajustes_claude.estado()["puesto"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert c.post("/api/agentes/declara", json={}).json()["ok"] and not ajustes_claude.estado()["gancho"]


def test_la_orden_de_la_regla_apunta_en_este_hub(claude, tmp_path):
    """Una sesión no tiene HUB_HOME: sin decirlo, se apuntaba en otra base y
    respondía «Apuntado». Y un `signal.py` de su carpeta no se cuela."""
    from hub import config
    ajustes_claude.poner()
    orden = (claude / "rules" / "hub.md").read_text().split("`")[1].replace(" puerto N", " puerto 9")
    (tmp_path / "signal.py").write_text("raise SystemExit('el de la carpeta')")
    entorno = {k: v for k, v in os.environ.items() if k != "HUB_HOME"} | {"HOME": str(tmp_path)}
    r = subprocess.run(["sh", "-c", orden], cwd=tmp_path, env=entorno, capture_output=True, text=True, timeout=30)
    assert r.returncode == 0, r.stderr
    assert (config.HUB_HOME / "hub.db").exists() and not (tmp_path / ".local").exists()


def test_la_orden_puesta_funciona_de_verdad_y_calla_si_el_hub_ya_no_esta(claude, monkeypatch, tmp_path):
    ajustes_claude.poner()
    entrada = json.dumps({"session_id": "s1", "tool_input": {"command": "x :8802", "description": "d"}})
    def corre(orden):
        return subprocess.run(["sh", "-c", orden], input=entrada, capture_output=True, text=True, timeout=10)
    r = corre(json.loads((claude / "settings.json").read_text())["hooks"]["PreToolUse"][0]["hooks"][0]["command"])
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "") and declarado._notas()[0]["p"] == {8802}
    monkeypatch.setattr(ajustes_claude, "GANCHO", tmp_path / "ya no" / "encendido.py")
    r = corre(ajustes_claude._orden())
    assert (r.returncode, r.stdout, r.stderr) == (0, "", "")


def test_la_regla_dice_ordenes_que_existen(claude, capsys):
    ajustes_claude.poner()
    texto = (claude / "rules" / "hub.md").read_text()
    assert "-P -m hub.recursos puerto N" in texto and len(texto) < 1200, "se lee en cada sesión"
    with pytest.raises(SystemExit) as fin:
        recursos.main(["declarar", "--help"])
    assert fin.value.code == 0
    ayuda = capsys.readouterr().out
    for opcion in ("--puerto", "--guion", "--se-queda"):
        assert opcion in texto and opcion in ayuda
