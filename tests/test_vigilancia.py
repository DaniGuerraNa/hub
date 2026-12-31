"""El hub reparte la memoria entre las que trabajan y vigila que se respete (C-0612, 536)."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from hub import ajustes_claude, config, cupo, juego, maquina, orquestador, recordar, recursos, reparto, vigilancia

A, B = (f"{os.getpid():08x}-0000-4000-8000-{x * 12}" for x in "ab")
OCUPA = "import sys,time;x=bytearray(int(sys.argv[1])*2**20)\nfor i in range(0,len(x),4096): x[i]=1\nprint('ya',flush=True);time.sleep(90)"


@pytest.fixture
def ses(con, tmp_path, monkeypatch):
    """Dos sesiones de mentira, cada una un proceso, y lo que lanzan de verdad."""
    monkeypatch.setattr(config, "HUB_HOME", tmp_path / "hub")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setenv("HUB_PROJECTS_YML", str(tmp_path / "projects.yml"))
    (tmp_path / "projects.yml").write_text("proyectos: []\n")
    (tmp_path / "libre").mkdir()
    carpeta = tmp_path / "claude" / "sessions"
    carpeta.mkdir(parents=True)
    monkeypatch.setattr(orquestador, "sesiones_de_claude", lambda: carpeta)
    monkeypatch.setattr(vigilancia, "_apurada", lambda con: "")
    monkeypatch.setattr(reparto, "para_claude_mb", lambda con: 400)
    monkeypatch.setattr(vigilancia, "MINIMO_MB", 100)
    monkeypatch.setattr(vigilancia, "_fino", lambda: False)      # las cifras no dependen de quien corre la prueba
    monkeypatch.setattr(maquina, "en_wsl", lambda: True)
    vigilancia._pc.update(medido=None, malas=0, cerro=None, techo=None, crece=None)
    for d in (vigilancia._nivel, vigilancia._seguidas, vigilancia._sordos, vigilancia._negadas, vigilancia._cerradas):
        d.clear()
    vivos = []

    def lanza(*orden, sesion=None, cwd=tmp_path / "libre"):
        entorno = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        if sesion:
            entorno["CLAUDE_CODE_SESSION_ID"] = sesion
        p = subprocess.Popen(orden, env=entorno, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, start_new_session=True)
        vivos.append(p)
        return p

    class Ses:
        def ocupa(self, mb, sesion=A, antes="", **k):
            p = lanza(sys.executable, "-c", antes + OCUPA, str(mb), sesion=sesion, **k)
            assert p.stdout.readline() == "ya\n"
            return p

        def fija(self, mb, sesion=A):
            con.execute("INSERT OR REPLACE INTO reparto (ambito, ram_mb) VALUES (?,?)", (f"s:{sesion}", mb))

        def modo(self, modo):
            reparto.poner_vigilancia(con, modo)

        def dice(self, evento="PostToolBatch", yo=A, **mas):
            r = subprocess.run([sys.executable, "-I", "-S", str(ajustes_claude.RAM), str(vigilancia.archivo().parent)], capture_output=True, text=True, timeout=10, check=True,
                               input=json.dumps({"hook_event_name": evento, "session_id": yo, "cwd": "/", **mas}), env={})
            assert not r.stderr
            return json.loads(r.stdout)["hookSpecificOutput"]["additionalContext"] if r.stdout else ""

        def vueltas(self, n=1):
            salen = []
            for _ in range(n):
                recordar.olvidar()
                salen.append(vigilancia.vuelta(con))
            return salen
    for s in (A, B):
        p = lanza("sleep", "90")
        arranque = open(f"/proc/{p.pid}/stat").read().rsplit(")", 1)[1].split()[19]
        (carpeta / f"{p.pid}.json").write_text(json.dumps({"sessionId": s, "pid": p.pid, "name": "sesión", "procStart": arranque, "cwd": "/", "status": "busy"}))
    Ses.lanza = staticmethod(lanza)
    yield Ses()
    for p in vivos:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        p.stdout.close()


def _sigue(p):
    time.sleep(0.05)
    return p.poll() is None


def test_la_que_pasa_de_lo_que_el_le_fijo_pierde_lo_mayor_a_la_segunda_medida(con, ses):
    ses.modo("cerrar")
    ses.fija(200)
    chico, grande = ses.ocupa(110), ses.ocupa(160)
    ajeno = ses.ocupa(130, sesion=B)
    assert ses.vueltas() == [""] and _sigue(grande), "un pico no es pasarse"
    assert "160" not in ses.vueltas()[0] and not _sigue(grande) and grande.returncode == -signal.SIGTERM
    assert _sigue(chico) and _sigue(ajeno) and ses.vueltas(3) == ["", "", ""], "con cerrar uno bastó"
    (f,) = vigilancia.cierres(con)
    assert f["motivo"] == "limite" and f["limite_mb"] == 200 and f["hecho"] == 1 and 155 <= f["mb"] <= 180


def test_avisando_no_se_cierra_nada_y_apagado_no_se_dice_nada(con, ses):
    ses.fija(100)
    p = ses.ocupa(160)
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p) and vigilancia.cierres(con) == []
    dice = ses.dice()
    assert "te avisa al 80 %; no cierra nada" in dice and "Suelta lo que no uses" in dice and "0,2 GB de 0,1 GB" in dice
    ses.modo("apagado")
    ses.vueltas()
    assert ses.dice() == "El hub de tu usuario ya no vigila tu memoria." and ses.dice(yo=B) == ""


def test_la_parte_se_presta_mientras_sobre_y_se_cierra_cuando_falta(con, ses, monkeypatch):
    """Repartir no es racionar: con sitio de sobra, pasarse sólo se avisa."""
    ses.modo("cerrar")
    monkeypatch.setattr(vigilancia, "DETALLE_MB", 50)       # la parte más pequeña de verdad es de 1 GB
    monkeypatch.setattr(vigilancia, "_repartir", lambda con, vivas, mb: ([{"clave": f"s:{s}", "sesiones": [s], "limite": 100, "apuro": 100, "tope": 100, "fijo": False} for s in vivas], 100))
    a, b = ses.ocupa(130), ses.ocupa(210, sesion=B)
    monkeypatch.setattr(reparto, "para_claude_mb", lambda con: 1000)
    assert ses.vueltas(3) == ["", "", ""] and "Si falta para las demás" in ses.dice()
    monkeypatch.setattr(reparto, "para_claude_mb", lambda con: 400)
    assert ses.vueltas()[0] and _sigue(a) and not _sigue(b), "la que más se pasó de lo suyo"
    assert "tu parte eran 0,1 GB y hacía falta memoria para las demás" in ses.dice("UserPromptSubmit", yo=B)


def test_reparte_lo_que_hay_por_prioridad_y_descuenta_lo_fijo(con, ses, monkeypatch):
    GB = 1024
    monkeypatch.setattr(reparto, "para_claude_mb", lambda con: 36 * GB)
    monkeypatch.setattr(vigilancia, "MINIMO_MB", 2048)
    vivas = {s: {"viva": True, "estado": "busy", "carpeta": "/"} for s in "abcd"}
    con.execute("INSERT INTO equipo (id, nombre, icono, color, prioridad, orden) VALUES ('p','P','rayo',0,3,0), ('q','Q','rayo',0,1,1)")
    con.execute("INSERT INTO equipo_sesion (sesion, equipo_id, lider) VALUES ('a', 'p', 1), ('d', 'q', 1)")

    def toca(**mb):
        return {g["clave"]: g["limite"] / GB for g in vigilancia._repartir(con, vivas, mb)[0]}
    assert toca() == {"s:a": 13, "s:b": 9, "s:c": 9, "s:d": 4}
    con.execute("INSERT INTO reparto (ambito, ram_mb) VALUES ('s:b', ?)", (16 * GB,))
    assert toca() == {"s:b": 16, "s:a": 10, "s:c": 6, "s:d": 3}
    # Un equipo con la suya y una sesión dentro con otra: no se descuenta dos veces.
    con.execute("DELETE FROM reparto")
    con.execute("INSERT INTO reparto (ambito, ram_mb) VALUES ('e:p', ?), ('s:a', ?)", (12 * GB, 10 * GB))
    assert toca() == {"s:a": 10, "e:p": 12, "s:b": 9, "s:c": 9, "s:d": 4}
    # Una parada que ocupa: eso ya no se reparte.
    con.execute("DELETE FROM reparto")
    vivas["c"]["estado"] = "idle"
    assert toca(c=12 * GB)["s:b"] == 8 and toca(c=12 * GB)["s:c"] == 9


def test_en_un_apuro_no_espera_y_no_toca_a_la_que_esta_dentro_de_su_parte(con, ses, monkeypatch):
    ses.modo("cerrar")
    monkeypatch.setattr(vigilancia, "_apurada", lambda con: "linux")
    p, q = ses.ocupa(130), ses.ocupa(140, sesion=B)
    assert ses.vueltas(2) == ["", ""] and _sigue(p) and _sigue(q), "quien se come la memoria es otro"
    ses.fija(100, sesion=B)
    assert ses.vueltas()[0] and not _sigue(q) and _sigue(p) and vigilancia.cierres(con)[0]["motivo"] == "apuro"


def test_en_un_apuro_si_de_la_primera_no_se_puede_cerrar_nada_sigue_con_la_otra(con, ses, monkeypatch):
    ses.modo("cerrar")
    monkeypatch.setattr(vigilancia, "_apurada", lambda con: "linux")
    ses.fija(100)
    ses.fija(100, sesion=B)
    p, q = ses.ocupa(250), ses.ocupa(140, sesion=B)
    recursos.quedarse(con, _clave_de(p))
    assert ses.vueltas()[0] and _sigue(p) and not _sigue(q)


def _clave_de(p, sesion=A):
    return next(c["clave"] for c in recursos.de_sesiones(0)[sesion]["cosas"] if c["clave"].startswith(f"{p.pid}:"))


SIRVE = OCUPA.replace("print('ya',flush=True)", "import socket;s=socket.create_server(('127.0.0.1',0));print('ya',flush=True)")


def test_lo_que_se_queda_sigue_quedandose_al_recargarse(con, ses, tmp_path):
    """nodemon, `node --watch`: el servidor cambia de proceso y su vigilante no."""
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "hijo.py").write_text(SIRVE)
    (tmp_path / "recarga.py").write_text(f"import subprocess,sys\nwhile True: subprocess.run([sys.executable,{str(tmp_path / 'hijo.py')!r},'180'])")
    p = ses.lanza(sys.executable, str(tmp_path / "recarga.py"), sesion=A)
    assert p.stdout.readline() == "ya\n"
    servidor = next(c for c in recursos.de_sesiones(0)[A]["cosas"] if c["tipo"] == "servidor")
    recursos.quedarse(con, servidor["clave"])
    ses.vueltas()
    os.kill(int(servidor["clave"].split(":")[0]), signal.SIGTERM)
    assert p.stdout.readline() == "ya\n"
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p)
    (nueva,) = recursos.se_quedan(con)
    assert nueva != servidor["clave"] and nueva == next(c["clave"] for c in recursos.de_sesiones(0)[A]["cosas"] if c["tipo"] == "servidor"), "se ve marcado el nuevo"
    recursos.quedarse(con, nueva, si=False)
    assert ses.vueltas()[0] and not _sigue(p), "y si él lo quita, ya no se guarda"


def test_lo_que_se_queda_sigue_quedandose_si_abre_el_puerto_despues(con, ses, tmp_path):
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "s.py").write_text(OCUPA.replace("time.sleep(90)", f"import os,socket\nwhile not os.path.exists({str(tmp_path / 'abre')!r}): time.sleep(.02)\ns=socket.create_server(('127.0.0.1',0));print('abierto',flush=True);time.sleep(90)"))
    p = ses.lanza("bash", "-c", f"{sys.executable} {tmp_path / 's.py'} 180; true", sesion=A)
    assert p.stdout.readline() == "ya\n"
    recursos.quedarse(con, _clave_de(p))
    ses.vueltas()
    (tmp_path / "abre").touch()
    assert p.stdout.readline() == "abierto\n"
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p)
    assert recursos.se_quedan(con) == {c["clave"] for c in recursos.de_sesiones(0)[A]["cosas"] if c["tipo"] == "servidor"}


def test_la_marca_no_salta_a_lo_que_el_no_marco(con, ses, tmp_path):
    """`concurrently` con dos `nodemon`: el marcado se cae y tarda en volver."""
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "h.py").write_text(SIRVE)
    (tmp_path / "nodemon.py").write_text(f"import os,subprocess,sys,time\nwhile True:\n while os.path.exists(sys.argv[1]): time.sleep(.02)\n subprocess.run([sys.executable,{str(tmp_path / 'h.py')!r},sys.argv[2]])")
    (tmp_path / "ambos.py").write_text(f"import subprocess,sys,time\nfor a in (('back.para','160'),('front.para','60')): subprocess.Popen([sys.executable,{str(tmp_path / 'nodemon.py')!r},{str(tmp_path)!r}+'/'+a[0],a[1]])\ntime.sleep(90)")
    p = ses.lanza(sys.executable, str(tmp_path / "ambos.py"), sesion=A)
    assert p.stdout.readline() == p.stdout.readline() == "ya\n"
    back, front = (c["clave"] for c in sorted((c for c in recursos.de_sesiones(0)[A]["cosas"] if c["tipo"] == "servidor"), key=lambda c: -c["mb"]))
    recursos.quedarse(con, back)
    ses.vueltas()
    (tmp_path / "back.para").touch()
    os.kill(int(back.split(":")[0]), signal.SIGTERM)
    time.sleep(0.2)
    ses.vueltas(2)
    assert front not in recursos.se_quedan(con)
    (tmp_path / "back.para").unlink()
    assert p.stdout.readline() == "ya\n"
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p)
    (nueva,) = recursos.se_quedan(con)
    assert nueva not in (back, front)


def test_la_marca_no_salta_al_hermano_que_se_recarga_mientras_lo_marcado_esta_caido(con, ses, tmp_path):
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "h.py").write_text(SIRVE)
    (tmp_path / "vigila.py").write_text(f"import os,subprocess,sys,time\nx={{}}\nwhile True:\n for m in ('90','91'):\n  if (m not in x or x[m].poll() is not None) and not os.path.exists({str(tmp_path)!r}+'/para'+m): x[m]=subprocess.Popen([sys.executable,{str(tmp_path / 'h.py')!r},m])\n time.sleep(.02)")
    p = ses.lanza(sys.executable, str(tmp_path / "vigila.py"), sesion=A)
    assert p.stdout.readline() == p.stdout.readline() == "ya\n"
    por = {Path(f"/proc/{c['clave'].split(':')[0]}/cmdline").read_text().split("\0")[2]: c["clave"] for c in recursos.de_sesiones(0)[A]["cosas"] if c["tipo"] == "servidor"}
    recursos.quedarse(con, por["90"])
    ses.vueltas()
    (tmp_path / "para90").touch()
    os.kill(int(por["90"].split(":")[0]), signal.SIGTERM)
    time.sleep(0.1)
    ses.vueltas()
    os.kill(int(por["91"].split(":")[0]), signal.SIGTERM)       # el otro se recarga: es nuevo, y no es él
    assert p.stdout.readline() == "ya\n"
    ses.vueltas(2)
    assert recursos.se_quedan(con) == {por["90"]} and _sigue(p), "espera, protegido"


def test_dos_que_se_quedan_con_el_mismo_guion_y_se_desmarca_uno(con, ses, tmp_path):
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "h.py").write_text(SIRVE)
    (tmp_path / "dos.py").write_text(f"import subprocess,sys,time\nx=[None,None]\nwhile True:\n for i,m in enumerate(('150','90')):\n  if x[i] is None or x[i].poll() is not None: x[i]=subprocess.Popen([sys.executable,{str(tmp_path / 'h.py')!r},m])\n time.sleep(.02)")
    p = ses.lanza(sys.executable, str(tmp_path / "dos.py"), sesion=A)
    assert p.stdout.readline() == p.stdout.readline() == "ya\n"
    uno, otro = [c["clave"] for c in recursos.de_sesiones(0)[A]["cosas"] if c["tipo"] == "servidor"]
    recursos.quedarse(con, uno)
    recursos.quedarse(con, otro)
    os.kill(int(otro.split(":")[0]), signal.SIGTERM)
    assert p.stdout.readline() == "ya\n"
    recordar.olvidar()
    recursos.quedarse(con, uno, si=False)
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p)


def test_lo_de_una_sesion_que_trabaja_en_un_proyecto_vedado_no_cae_aunque_corra_en_otra_carpeta(con, ses, tmp_path):
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "vedado").mkdir()
    (tmp_path / "projects.yml").write_text(f"proyectos:\n  - {{id: v, nombre: Vedado, rutas: [{tmp_path}/vedado], guardrail: never}}\n")
    for f in (tmp_path / "claude" / "sessions").glob("*.json"):
        f.write_text(json.dumps({**json.loads(f.read_text()), "cwd": str(tmp_path / "vedado")}))
    p = ses.ocupa(160)
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p)


def test_si_lo_sostiene_un_guion_cierra_el_guion_y_dice_todo_lo_que_cayo(con, ses, tmp_path):
    ses.modo("cerrar")
    ses.fija(200)
    ses.dice("SessionStart")
    (tmp_path / "h.py").write_text(SIRVE)
    (tmp_path / "todo.py").write_text(f"import subprocess,sys,time\nfor m in ('150','40'): subprocess.Popen([sys.executable,{str(tmp_path / 'h.py')!r},m])\ntime.sleep(90)")
    p = ses.lanza(sys.executable, str(tmp_path / "todo.py"), sesion=A)
    assert p.stdout.readline() == p.stdout.readline() == "ya\n"
    ses.vueltas(2)
    (f,) = vigilancia.cierres(con)
    assert not _sigue(p) and "todo.py" in f["con_ello"] and "h.py" in f["con_ello"] and f"y con ello {f['con_ello']}" in ses.dice()


def test_lo_que_dijiste_que_se_queda_y_lo_de_un_proyecto_vedado_no_cae(con, ses, tmp_path, capsys):
    ses.modo("cerrar")
    ses.fija(100)
    (tmp_path / "vedado").mkdir()
    (tmp_path / "projects.yml").write_text(f"proyectos:\n  - {{id: v, nombre: Vedado, rutas: [{tmp_path}/vedado], guardrail: never}}\n")
    dejado, vedado, otro = ses.ocupa(200), ses.ocupa(180, cwd=tmp_path / "vedado"), ses.ocupa(110)
    recursos.quedarse(con, _clave_de(dejado))
    ses.vueltas(4)
    assert _sigue(dejado) and _sigue(vedado) and not _sigue(otro)
    assert capsys.readouterr().out.count("no se cierra") == 2, "se dice por qué, y una sola vez"


def test_sin_poder_leer_el_registro_no_se_cierra_nada(con, ses, tmp_path):
    ses.modo("cerrar")
    ses.fija(100)
    p = ses.ocupa(160)
    (tmp_path / "projects.yml").unlink()
    assert ses.vueltas(3) == ["", "", ""] and _sigue(p), "no se sabe si es de un proyecto vedado"


def test_el_que_no_hace_caso_se_dice_y_no_se_le_insiste(con, ses, monkeypatch):
    monkeypatch.setattr(recursos, "ESPERA_S", 0.2)
    ses.modo("cerrar")
    ses.fija(100)
    terco = ses.ocupa(200, antes="import signal;signal.signal(signal.SIGTERM,signal.SIG_IGN)\n")
    assert "no hizo caso" in ses.vueltas(2)[1] and _sigue(terco) and ses.vueltas(2) == ["", ""]
    assert len(vigilancia.cierres(con)) == 1 and "no hizo caso" in ses.dice("SessionStart")


def test_si_vuelve_a_levantarlo_una_y_otra_vez_se_deja(con, ses, monkeypatch):
    monkeypatch.setattr(vigilancia, "SEGUIDAS", 1)
    ses.modo("cerrar")
    ses.fija(100)
    for _ in range(vigilancia.RELANZA):
        p = ses.ocupa(150)
        assert ses.vueltas()[0] and not _sigue(p)
    p = ses.ocupa(150)
    assert ses.vueltas() == [""] and _sigue(p)


def test_la_cache_de_archivos_no_cuenta(con, ses, tmp_path):
    (tmp_path / "gordo").write_bytes(b"x" * 200 * 2**20)
    p = ses.ocupa(1, antes=f"import mmap;f=open({str(tmp_path / 'gordo')!r},'rb');m=mmap.mmap(f.fileno(),0,prot=mmap.PROT_READ);sum(m[i] for i in range(0,len(m),4096))\n")
    assert _sigue(p) and recursos.de_sesiones(0)[A]["mb"] < 60


def test_a_cada_una_se_le_explica_una_vez_y_luego_solo_lo_que_cambia(con, ses, monkeypatch):
    ses.modo("cerrar")
    ses.vueltas()
    dice = ses.dice("SessionStart")
    assert "reparte la de la máquina entre las sesiones que están trabajando" in dice and "código 143" in dice and "Nunca te cierra a ti" in dice and "ahora te tocan 1 GB" in dice
    assert ses.dice() == "" and ses.dice("UserPromptSubmit") == ""
    d = json.loads(vigilancia.archivo().read_text())
    d["sesiones"][A].update(mb=9000, parte="Memoria: ahora te tocan 9 GB.")
    vigilancia.archivo().write_text(json.dumps(d))
    assert ses.dice() == "" and ses.dice("UserPromptSubmit") == "Memoria: ahora te tocan 9 GB."
    d["sesiones"][A].update(mb=5000, parte="Memoria: ahora te tocan 5 GB.")
    vigilancia.archivo().write_text(json.dumps(d))
    assert ses.dice() == "Memoria: ahora te tocan 5 GB.", "que le toque bastante menos sí se dice a mitad de un turno"


def test_el_cierre_se_le_explica_a_la_sesion_y_a_su_subagente_una_vez(con, ses):
    ses.modo("cerrar")
    ses.fija(100)
    ses.dice("SessionStart")
    ses.ocupa(160)
    ses.vueltas(2)
    for quien in ({}, {"agent_id": "abc123"}):
        dice = ses.dice(**quien)
        assert "El hub cerró «" in dice and "tu usuario te fijó 0,1 GB" in dice and "No lo relances igual" in dice
        assert "El hub cerró" not in ses.dice(**quien)
    assert "El hub cerró" not in ses.dice(yo=B)


def test_la_web_solo_la_sube_desde_la_pc(con, ses, monkeypatch, tmp_path):
    from fastapi.testclient import TestClient

    from hub import db, web
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(tmp_path / "hub.db"))
    c = TestClient(web.app)
    monkeypatch.setattr(web, "_desde_casa", lambda r: False)
    assert "desde la PC" in c.post("/api/vigilancia", json={"modo": "cerrar"}).json()["error"] and reparto.vigilancia(con) == "avisar"
    assert c.post("/api/vigilancia", json={"modo": "apagado"}).json()["ok"] and not ajustes_claude.estado()["ram"]
    monkeypatch.setattr(web, "_desde_casa", lambda r: True)
    assert c.post("/api/vigilancia", json={"modo": "cerrar"}).json()["ok"] and reparto.vigilancia(con) == "cerrar" and ajustes_claude.estado()["ram"]
    assert not c.post("/api/vigilancia", json={"modo": "matar"}).json()["ok"]
    # Si no se le puede decir a nadie, tampoco se enciende.
    c.post("/api/vigilancia", json={"modo": "avisar"})
    Path(os.environ["CLAUDE_CONFIG_DIR"], "settings.json").write_text('{"disableAllHooks": true}')
    assert not c.post("/api/vigilancia", json={"modo": "cerrar"}).json()["ok"] and reparto.vigilancia(con) == "avisar"
    reparto.poner_vigilancia(con, "cerrar")
    assert c.post("/api/vigilancia", json={"modo": "avisar"}).json()["ok"] and reparto.vigilancia(con) == "avisar", "dejar de cerrar no falla nunca"


def test_bailando_en_el_limite_se_avisa_una_vez(con, ses, monkeypatch):
    ses.fija(1000)
    ses.vueltas()
    ses.dice("SessionStart")
    dichos = []
    for mb in (1010, 980, 1010, 980, 1010):
        monkeypatch.setattr(recursos, "de_sesiones", lambda n, mb=mb: {A: {"nombre": "x", "carpeta": "/", "mb": mb, "cosas": []}})
        ses.vueltas()
        dichos.append(bool(ses.dice()))
    assert dichos == [True, False, False, False, False]


# ── Con Windows debajo (C-0614, decisión 537) ──

GB = 1024


@pytest.fixture
def win(con, monkeypatch):
    """`win(libre, vm)`: lo que mediría Windows ahora, en GB, con Linux usando 4 de 47."""
    monkeypatch.setattr(maquina, "_meminfo", lambda: {"MemTotal": 47.0, "MemAvailable": 43.0})
    monkeypatch.setattr(maquina, "en_wsl", lambda: True)
    monkeypatch.setattr(vigilancia, "_fino", lambda: False)
    vigilancia._pc.update(medido=None, malas=0, cerro=None, techo=None, crece=None)
    # La memoria de verdad de quien corre la prueba no pinta nada aquí.
    monkeypatch.setattr(vigilancia, "_cupo", SimpleNamespace(libre_mb=lambda: (30000, 1500)))
    monkeypatch.setattr(reparto, "cerca_del_tope", lambda parte: False)
    turno = iter(range(170, 0, -1))

    def pone(libre, vm, hace=None, total=63):
        cuando = datetime.fromtimestamp(time.time() - (next(turno) if hace is None else hace), timezone.utc).isoformat()
        for k, v in (("ram_total", total), ("ram_libre", libre), ("ram_vm", vm)):
            con.execute("INSERT OR REPLACE INTO maquina (clave, valor, unidad, medido_en) VALUES (?,?,'MB',?)", (f"win.{k}", v * GB, cuando))
    return pone


def test_lo_reservado_por_linux_cuenta_como_libre(con, win):
    win(21, 10)
    pc = maquina.memoria_pc(con)
    assert (pc["windows"], pc["linux"], pc["reservada"], pc["libre"]) == (32 * GB, 4 * GB, 6 * GB, 21 * GB)
    assert pc["disponible"] == 27 * GB and reparto.cabe_mb(con, 2 * GB) == 28 * GB
    win(16, 15)
    assert reparto.cabe_mb(con, 2 * GB) == 28 * GB, "que Linux reserve más no cambia lo que cabe"


@pytest.mark.parametrize("medida", [{"hace": 200}, {"hace": -60}, {"vm": 0}, {"libre": 60}])
def test_una_medida_vieja_futura_sin_linux_o_que_no_cuadra_no_se_usa(con, win, medida):
    win(**{"libre": 1, "vm": 5, **medida})
    assert maquina.memoria_pc(con) is None and reparto.cabe_mb(con, 0) is None and vigilancia._apurada(con) == ""


def test_abrir_un_juego_encoge_las_partes_sin_cerrar_y_al_cerrarlo_vuelven(con, win, monkeypatch):
    monkeypatch.setattr(reparto, "para_claude_mb", lambda con: 32 * GB)
    win(30, 10)
    assert vigilancia._para_repartir(con, GB) == 32 * GB
    win(15, 10)
    assert vigilancia._para_repartir(con, GB) == 20 * GB and vigilancia._apurada(con) == "", "de dos en dos"
    win(30, 10)
    assert [vigilancia._para_repartir(con, GB) for _ in range(3)] == [20 * GB] * 3, "la misma medida, mirada tres veces, es una"
    win(30, 10)
    assert vigilancia._para_repartir(con, GB) == 32 * GB
    monkeypatch.setattr(reparto, "_usa_mb", lambda: None)
    assert reparto.cabe_mb(con) is None, "sin saber cuánto ocupa Claude no se encoge nada"


def test_una_sesion_no_se_pasa_porque_se_abra_un_juego(con, ses, win, monkeypatch):
    """La vuelta entera: la parte encoge y se le avisa, pero no se le cierra nada."""
    real = recursos.de_sesiones
    monkeypatch.setattr(recursos, "de_sesiones", lambda n: {s: {**m, "mb": m["mb"] * 50, "cosas": [{**c, "mb": c["mb"] * 50} for c in m["cosas"]]} for s, m in real(50).items()})
    monkeypatch.setattr(vigilancia, "MINIMO_MB", 2048)
    monkeypatch.setattr(reparto, "para_claude_mb", lambda con: 20 * GB)
    monkeypatch.setattr(maquina, "_meminfo", lambda: {"MemTotal": 47.0, "MemAvailable": 27.0})
    ses.modo("cerrar")
    p, q = ses.ocupa(180), ses.ocupa(125, sesion=B)
    for _ in range(3):
        win(2.5, 20)
        assert ses.vueltas(2) == ["", ""]
    d = json.loads(vigilancia.archivo().read_text())["sesiones"][A]
    assert _sigue(p) and _sigue(q) and d["mb"] < 9 * GB and d["nivel"] == 2 and "vas en" in d["aviso"]


def test_por_windows_solo_se_cierra_con_dos_medidas_malas_y_una_cosa_por_medida(con, win):
    win(1, 4.5)
    assert [vigilancia._apurada(con) for _ in range(3)] == ["", "", ""], "una medida, mirada tres veces, es una"
    win(1, 4.5)
    assert vigilancia._apurada(con) == "windows"
    vigilancia._pc["cerro"] = vigilancia._pc["medido"]
    assert vigilancia._apurada(con) == "", "hasta medir otra vez no se sabe si bastó"
    win(1, 4.5)
    assert vigilancia._apurada(con) == "windows"
    win(1, 12)
    assert vigilancia._apurada(con) == "", "Linux tiene de sobra para devolverle"
    win(1, 4.5, hace=179)
    vigilancia._windows_mal(maquina.memoria_pc(con))
    vigilancia._pc["medido"] = datetime.fromtimestamp(time.time() - 3600, timezone.utc).isoformat()
    win(1, 4.5, hace=0)
    assert vigilancia._apurada(con) == "", "una mala de hace una hora no cuenta como la anterior"


def test_a_un_subagente_tambien_se_le_dice_que_no_si_a_windows_no_le_queda(con, win):
    from hub.ganchos import cupo as gancho
    win(1, 5)
    cupo.publicar(con)
    pc = json.loads(cupo.archivo().read_text())["pc"]
    assert pc["suma_mb"] == 6 * GB
    libre, falta = gancho.libre_mb({**pc, "suma_mb": 1})
    assert libre < falta and gancho.libre_mb({"suma_mb": 1, "medido": time.time() - 200}) == gancho.libre_mb()


def test_el_que_se_paso_solo_deja_de_lanzar_subagentes_si_no_sobra_memoria(con, ses, monkeypatch):
    """De punta a punta: la medida, `ram.json` y el freno de `ganchos/cupo.py` (539)."""
    from hub.ganchos import cupo as gancho
    carpeta = str(vigilancia.archivo().parent)

    def frena(s):
        return gancho.no_cabe({}, carpeta, s)
    monkeypatch.setattr(gancho, "libre_mb", lambda pc=None: (30000, 1500))
    monkeypatch.setattr(vigilancia, "DETALLE_MB", 50)
    monkeypatch.setattr(vigilancia, "_repartir", lambda con, vivas, mb: ([{"clave": f"s:{s}", "sesiones": [s], "limite": 100, "apuro": 100, "tope": {A: 200, B: 300}[s], "fijo": False} for s in vivas], 100))
    ses.modo("avisar")
    ses.ocupa(250)
    ses.vueltas()
    assert vigilancia._nivel[f"s:{A}"] == 2 and frena(A) == "", "pasada de su parte, pero queda sitio: se le presta"
    ses.ocupa(100, sesion=B)
    ses.vueltas()
    assert "no sobra" in frena(A) and frena(B) == ""
    vieja = time.time() - 60
    os.utime(vigilancia.archivo(), (vieja, vieja))
    ses.vueltas()
    assert os.stat(vigilancia.archivo()).st_mtime > vieja + 30, "aunque nada cambie, se nota que el hub sigue mirando"


def test_al_frenar_dice_de_quien_es_el_limite(con, ses, monkeypatch):
    from hub.ganchos import cupo as gancho
    monkeypatch.setattr(gancho, "libre_mb", lambda pc=None: (30000, 1500))
    con.execute("INSERT INTO equipo (id, nombre, icono, color, prioridad, orden) VALUES ('p','P','rayo',0,3,0)")
    con.execute("INSERT INTO equipo_sesion (sesion, equipo_id, lider) VALUES (?, 'p', 1)", (B,))
    con.execute("INSERT INTO reparto (ambito, ram_mb) VALUES ('e:p', 100)")
    ses.fija(100)
    ses.ocupa(160), ses.ocupa(160, sesion=B)
    ses.vueltas()
    carpeta = str(vigilancia.archivo().parent)
    assert "ya te pasaste de los 0,1 GB que fijó tu usuario" == gancho.no_cabe({}, carpeta, A)
    assert "tu equipo ya se pasó" in gancho.no_cabe({}, carpeta, B)


def test_en_equipos_se_ve_lo_que_le_toca_a_las_que_entran_al_reparto(con, ses, monkeypatch):
    grupo = lambda s, **mas: {"clave": f"s:{s}", "sesiones": [s], "limite": 5120, "apuro": 5120, "tope": 5120, "fijo": False, **mas}      # noqa: E731
    monkeypatch.setattr(vigilancia, "_repartir", lambda con, vivas, mb: ([grupo(A, entra=True), grupo(B, entra=False)], 5120))
    ses.modo("avisar")
    ses.vueltas()
    assert vigilancia.tocan() == {A: 5120}, "la parada no tiene parte: se la dan al trabajar"
    viejo = time.time() - vigilancia.VIEJO_S - 5
    os.utime(vigilancia.archivo(), (viejo, viejo))
    assert vigilancia.tocan() == {}, "sin latido no se enseña una cifra vieja"
    ses.modo("apagado")
    ses.vueltas()
    assert vigilancia.tocan() == {}


def test_al_jugar_se_le_dice_a_cada_una_que_no_abra_nada_en_windows_y_al_acabar_tambien(con, ses, monkeypatch):
    ses.modo("apagado")
    ses.vueltas()
    ses.dice("UserPromptSubmit")
    monkeypatch.setattr(juego, "puesto", lambda con: True)
    ses.vueltas()
    assert "no abras nada en Windows" in ses.dice() and ses.dice() == "", "a mitad de un turno, y una vez"
    monkeypatch.setattr(juego, "puesto", lambda con: False)
    ses.vueltas()
    assert "ya terminó de jugar" in ses.dice()
