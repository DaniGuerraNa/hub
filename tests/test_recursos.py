"""Qué hay encendido y de quién es (C-0604). Casi todo con procesos de verdad."""

from __future__ import annotations

import contextlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

from hub import config, db, orquestador, procesos, recordar, recursos, recursos_lentos
from hub.reloj import ahora

# De esta pasada: con una fija, dos suites a la vez en la misma máquina se
# verían los procesos la una a la otra.
SESION = f"{os.getpid():08x}-2222-3333-4444-555555555555"
OTRA = "99999999-2222-3333-4444-555555555555"


@pytest.fixture(autouse=True)
def _en_fresco():
    recordar.olvidar()
    yield
    recordar.olvidar()


@pytest.fixture
def lanzar():
    """Lanza algo como lo haría una sesión: con su marca en el entorno."""
    vivos = []

    def _lanzar(*orden, sesion=SESION, cwd=None, **extra):
        entorno = {**{k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}, **extra}
        if sesion:
            entorno["CLAUDE_CODE_SESSION_ID"] = sesion
        p = subprocess.Popen(orden, env=entorno, cwd=cwd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                             start_new_session=True)   # para apagar también a sus hijos
        vivos.append(p)
        return p

    yield _lanzar
    for p in vivos:
        with contextlib.suppress(ProcessLookupError):
            os.killpg(p.pid, signal.SIGKILL)
        p.wait()
        # Sus hijos tardan un instante en irse, y la prueba siguiente los vería.
        with contextlib.suppress(ProcessLookupError):
            while True:
                os.killpg(p.pid, 0)
                time.sleep(0.01)


@pytest.fixture
def sesiones(tmp_path, monkeypatch):
    carpeta = tmp_path / "sessions"
    carpeta.mkdir()
    monkeypatch.setattr(orquestador, "sesiones_de_claude", lambda: carpeta)

    def _apuntar(sid, pid, nombre, arranque=None):
        (carpeta / f"{pid}.json").write_text(json.dumps(
            {"sessionId": sid, "pid": pid, "name": nombre, "procStart": arranque}), encoding="utf-8")

    return _apuntar


def _puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _puerto(n):
    con = db.abrir()
    try:
        return recursos.puerto(con, n)
    finally:
        con.close()


def _esperar_puerto(n: int) -> None:
    fin = time.monotonic() + 10
    while time.monotonic() < fin:
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", n)) == 0:
                return
        time.sleep(0.05)
    raise AssertionError(f"nadie escuchó en {n}")


def _proceso(pid, padre=1, sesion=SESION, programa="node", argumentos=(), puertos=(), hace=3600, **mas):
    return pid, {"pid": pid, "padre": padre, "arranque": str(pid), "desde": 1_000_000 - hace, "programa": programa,
                 "argumentos": list(argumentos), "sesion": sesion, "pid_claude": None, "puertos": list(puertos),
                 "servicio": None, "carpeta": "/x", "gastado": 0, "disco": (0, 0),
                 "sitios": [(n, "L") for n in puertos], **mas}


def _armar(*procs, sesiones=None):
    return recursos.armar(dict(procs), sesiones or {}, 1_000_000)


# ── Con procesos de verdad ───────────────────────────────────────────────────


def test_un_servidor_que_dejo_una_sesion_sale_con_su_puerto_y_su_dueno(lanzar, sesiones):
    n = _puerto_libre()
    p = lanzar(sys.executable, "-m", "http.server", str(n), "--bind", "127.0.0.1")
    _esperar_puerto(n)
    sesiones(SESION, os.getpid(), "Catálogo", procesos.huella(os.getpid())["arranque"])
    r = _puerto(n)
    assert r["estado"] == "ocupado"
    cosa = r["cosa"]
    assert (cosa["tipo"], cosa["tecnologia"], cosa["puertos"]) == ("servidor", "Python", [n])
    assert (cosa["sesion"], cosa["sesion_nombre"], cosa["sesion_viva"]) == (SESION, "Catálogo", True)
    assert cosa["huella"] == procesos.huella(p.pid) and cosa["ram_mb"] > 0
    assert abs(time.time() - datetime.fromisoformat(cosa["desde"]).timestamp()) < 30


def test_una_llave_en_la_orden_o_en_el_entorno_no_sale_por_ningun_lado(lanzar, sesiones, capsys, monkeypatch):
    """🔴 Regla dura 5: la línea de comandos y el entorno llevan llaves."""
    n = _puerto_libre()
    codigo = f"import http.server as h; h.HTTPServer(('127.0.0.1',{n}), h.SimpleHTTPRequestHandler).serve_forever()"
    lanzar(sys.executable, "-c", codigo, "--token", "sk-secreto-en-la-orden", "https://ana:clave-en-url@x/llave.sh",
           API_KEY="secreto-en-el-entorno")
    for resto in (["-c", "sleep 30; :", "tras-una-opcion.sh"], ["-c", "sleep 30; :", "--clave=tras-otra.py"]):
        lanzar("bash", *resto)
    monkeypatch.setattr(recursos, "MINIMO_S", -5)
    time.sleep(0.2)
    recordar.olvidar()
    _esperar_puerto(n)
    assert _puerto(n)["cosa"], "si no sale, la prueba no probaría nada"
    recursos.main(["lista", "--todo"])
    todo = json.dumps(recursos.leer(), ensure_ascii=False) + capsys.readouterr().out
    for secreto in ("sk-secreto", "secreto-en-el-entorno", "clave-en-url", "llave.sh", "serve_forever", "tras-"):
        assert secreto not in todo


@pytest.mark.parametrize(("wsl", "visto", "estado"), [
    (True, "", "libre-aquí"), (True, "ahora", "libre"), (True, "hace días", "libre-aquí"), (False, "", "libre")])
def test_un_puerto_se_da_por_libre_si_se_miraron_los_dos_lados(con, monkeypatch, wsl, visto, estado):
    """Con WSL, lo que ocupa Windows no se nota desde aquí (medido el 22-dic).
    «Libre» a secas exige haber mirado los dos lados."""
    monkeypatch.setattr(recursos, "leer", lambda: {"cosas": [], "ajenos": [], "puertos_leidos": True, "wsl": wsl})
    if visto:
        con.execute("INSERT INTO puerto_windows VALUES (25565, 'java', ?)", (ahora() if visto == "ahora" else "2026-11-01T10:00:00+00:00",))
    con.execute("INSERT INTO servicio (contenedor, estado, puertos, medido_en) VALUES ('db', 'running', '0.0.0.0:5433->5432/tcp', ?),"
                " ('parado', 'exited', '0.0.0.0:5434->5432/tcp', ?)", (ahora(), ahora()))
    assert recursos.puerto(con, 81)["estado"] == recursos.puerto(con, 5434)["estado"] == estado
    assert (recursos.puerto(con, 25565)["otro"] == "java, en Windows") is bool(visto)
    r = recursos.puerto(con, 5433)
    assert (r["estado"], r["otro"]) == ("ocupado", "el contenedor db")


@pytest.mark.parametrize("malo", [0, 70000, -1])
def test_un_puerto_imposible_se_rechaza(malo, capsys):
    with pytest.raises(ValueError):
        _puerto(malo)
    assert recursos.main(["puerto", str(malo)]) == 2


def test_quien_recibe_lo_leido_puede_cambiarlo_sin_estropear_lo_recordado(monkeypatch):
    monkeypatch.setattr(recursos, "_medir", lambda: {"cosas": [{"nombre": "a"}]})
    recursos.leer()["cosas"].clear()
    assert recursos.leer()["cosas"] == [{"nombre": "a"}]


def _proc_falso(raiz, *, pss=b"Pss: 2048 kB\n", tcp=True):
    """Un `/proc` con un proceso (el 5, de otro usuario no se puede fingir) y
    dos puertos: el 80, suyo; el 53, de nadie que se vea."""
    fd = raiz / "5" / "fd"
    fd.mkdir(parents=True)
    (raiz / "stat").write_text("cpu 1 1 1 1\nbtime 1000\n")
    if tcp:
        (raiz / "net").mkdir()
        fila = "  0: 0100007F:{:04X} 00000000:0000 0A 0 0 0 0 0 {}\n"
        (raiz / "net" / "tcp").write_text("cabecera\n" + fila.format(80, 111) + fila.format(53, 222))
    (raiz / "5" / "stat").write_text("5 (node) S 1 " + "0 " * 17 + "300 0\n")
    (raiz / "5" / "smaps_rollup").write_bytes(b"Rss: 9999 kB\n" + pss)
    (fd / "3").symlink_to("socket:[111]")
    return raiz


def test_el_puerto_de_otro_usuario_esta_ocupado_y_sin_leerlos_no_se_dice_libre(tmp_path, monkeypatch):
    todos, ajenos = recursos._procesos(_proc_falso(tmp_path / "a"))
    assert todos[5]["puertos"] == [80] and ajenos == {53}
    assert recursos._procesos(_proc_falso(tmp_path / "b", tcp=False))[1] is None
    base = {"cosas": [], "ajenos": [53]}
    monkeypatch.setattr(recursos_lentos, "windows", lambda con: None)
    for leidos, n, estado in ((True, 53, "ocupado"), (True, 81, "libre-aquí"), (False, 81, "no-se-sabe")):
        monkeypatch.setattr(recursos, "leer", lambda leidos=leidos: {**base, "wsl": True, "puertos_leidos": leidos})
        assert _puerto(n)["estado"] == estado


def test_la_memoria_es_la_parte_que_le_toca_y_no_cuenta_lo_compartido_dos_veces(tmp_path):
    assert recursos._memoria_kb(_proc_falso(tmp_path / "a") / "5") == 2048
    assert recursos._memoria_kb(tmp_path / "no-esta") == 0


def test_sin_proc_se_dice_y_no_se_da_por_vacio(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(recursos, "PROC", tmp_path)
    with pytest.raises(recursos.NoSePuede):
        recursos.leer()
    assert recursos.main(["lista"]) == 2 and "Linux" in capsys.readouterr().err


# ── Qué es, y qué nombre sale ────────────────────────────────────────────────


@pytest.mark.parametrize("orden", [
    ["curl", "https://ana:x@h/privado/llave-de-ana.sh"], ["mitool", "login", "S3cr3to.pl"], ["vim", "clientes/acme.py"],
    ["python3", "-c", "x", "llave.py"], ["bash", "--rcfile", "llave.sh"],
    ["bash", "-s", "token-abc.sh"], ["perl", "-E", "x.pl"]])
def test_solo_sale_el_nombre_de_un_guion_si_lo_corre_un_interprete(orden):
    assert recursos._guion_de(_proceso(1, programa=orden[0], argumentos=orden)[1]) is None


@pytest.mark.parametrize(("orden", "esperada"), [
    (["python3", "migrar.py", "postgres"], "Python"), (["node", "lanzar.js", "claude"], "Node"),
    (["git", "checkout", "next"], "Otro"), (["python", "-m", "uvicorn", "x:app"], "Uvicorn"),
    (["python", "-u", "manage.py", "runserver"], "Django"), (["postgres", "-D", "/x"], "PostgreSQL")])
def test_la_tecnologia_sale_de_lo_que_corre_y_no_de_una_palabra_suelta(orden, esperada):
    assert recursos.tecnologia(_proceso(1, programa=orden[0], argumentos=orden)[1])[0] == esperada


def test_un_circulo_de_padres_no_cuelga_la_lectura():
    assert len(_armar(_proceso(10, 11), _proceso(11, 10))) >= 1


# ── Lo que gasta cada sesión ─────────────────────────────────────────────────


@pytest.fixture
def lecturas(monkeypatch, tmp_path):
    """Lecturas seguidas del procesador, con el reloj y el equipo a mano. Cada
    una pasa 100 pulsos del equipo, 30 de ellos ocupados."""
    raiz, estado = tmp_path, {"reloj": 100.0, "n": 0}
    monkeypatch.setattr(recursos, "PROC", raiz)
    monkeypatch.setattr(recursos, "_antes", {})
    monkeypatch.setattr(recursos.time, "monotonic", lambda: estado["reloj"])

    def leer(*procs, grupo, espera=5.0):
        estado["n"] += 1
        estado["reloj"] += espera
        (raiz / "stat").write_text(f"cpu {30 * estado['n']} 0 0 {70 * estado['n']} 0 0 0 0\n")
        # 10 sectores leídos y 20 escritos por lectura, y los que repetirían la cuenta.
        (raiz / "diskstats").write_text("".join(f" 8 0 {d} 1 0 {10 * estado['n']} 0 1 0 {20 * estado['n']} 0 0 0 0\n"
                                                for d in ("sda", "sda1", "loop0", "dm-0", "ram0")))
        return recursos._gasto(dict(procs), {SESION: set(grupo)})

    return leer


def test_el_procesador_solo_se_dice_comparando_dos_lecturas_cercanas_pero_no_pegadas(lecturas):
    assert lecturas(_proceso(5, gastado=0), grupo={5}) == ({}, {}), "con una sola lectura no hay cifra"
    assert lecturas(_proceso(5, gastado=10, disco=(500, 1000)), grupo={5}) == (
        {SESION: {"cpu": 10.0, "lee": 100, "escribe": 200}}, {"cpu": 30.0, "lee": 1024, "escribe": 2048})
    assert lecturas(_proceso(5, gastado=11), grupo={5}, espera=0.01) == ({}, {}), "contra hace un instante es ruido"
    assert lecturas(_proceso(5, gastado=20), grupo={5}, espera=600) == ({}, {}), "contra hace diez minutos, tampoco"


def test_una_orden_corta_cuenta_aunque_naciera_despues_de_la_lectura_anterior(lecturas):
    lecturas(_proceso(5, gastado=100), grupo={5})
    nacida = _proceso(6, 5, gastado=8)
    assert lecturas(_proceso(5, gastado=100), nacida, grupo={5, 6})[0][SESION]["cpu"] == 8.0
    # Muere: su padre recoge 8 de antes y 4 de ahora. Sólo 4 son nuevos.
    assert lecturas(_proceso(5, gastado=112), grupo={5})[0][SESION]["cpu"] == 4.0


def test_si_muere_y_nadie_lo_recoge_no_se_le_quita_a_los_demas(lecturas):
    lecturas(_proceso(5, gastado=100), _proceso(6, 1, gastado=50), grupo={5, 6})
    assert lecturas(_proceso(5, gastado=109), grupo={5})[0][SESION]["cpu"] == 9.0


def test_lo_que_escribe_en_el_disco_una_orden_corta_se_mide_de_verdad(lanzar, sesiones, tmp_path):
    """Cada `dd` nace y muere entre dos lecturas: su padre recoge lo que hizo."""
    if subprocess.run(["findmnt", "-no", "FSTYPE", "-T", str(tmp_path)], capture_output=True, text=True).stdout.strip() in ("tmpfs", "overlay", ""):
        pytest.skip("la carpeta de pruebas no está en un disco")
    (tmp_path / "s.sh").write_text("read x; for i in 1 2 3 4; do dd if=/dev/zero of=f bs=1M count=10 conv=fsync 2>/dev/null; done; echo ya; sleep 60")
    p = subprocess.Popen(["bash", "s.sh"], cwd=tmp_path, stdin=subprocess.PIPE, stdout=subprocess.PIPE, start_new_session=True)
    try:
        sesiones(SESION, p.pid, "Copia", procesos.huella(p.pid)["arranque"])
        recursos._medir()
        # El reloj de la medición y no otro: con la máquina cargada, medir tarda.
        antes = recursos._antes["cuando"]
        p.stdin.write(b"\n")
        p.stdin.flush()
        assert p.stdout.readline() == b"ya\n"
        time.sleep(1.1)
        d = recursos._medir()
        escrito = d["sesiones"][SESION]["escribe"] * (recursos._antes["cuando"] - antes)
        assert escrito == pytest.approx(40 * 2**20, rel=0.15)
        assert d["maquina"]["escribe"] >= d["sesiones"][SESION]["escribe"] * 0.8
    finally:
        os.killpg(p.pid, signal.SIGKILL)
        p.wait()


def test_un_bucle_de_ordenes_cortas_de_verdad_no_sale_a_cero(lanzar, sesiones, monkeypatch):
    p = lanzar("bash", "-c", "while :; do python3 -Ic 'for i in range(3*10**6): pass'; done", sesion=None)
    sesiones(SESION, p.pid, "Compila", procesos.huella(p.pid)["arranque"])
    recursos._medir()
    time.sleep(1.5)
    cpu = recursos._medir()["sesiones"][SESION]["cpu"]
    assert cpu > 40 / os.cpu_count(), "ocupa casi un núcleo entero"


def test_a_una_sesion_se_le_cuenta_su_claude_lo_que_cuelga_y_lo_que_dejo_suelto():
    todos = dict([_proceso(1, 0, sesion=None), _proceso(77, 1, sesion=None, programa="claude"),
                  _proceso(78, 77, sesion=None), _proceso(90, 1), _proceso(91, 1, sesion=OTRA),
                  _proceso(92, 1, sesion="de-antes-del-clear", pid_claude=77)])
    vivas = {SESION: {"pid": 77, "viva": True, "arranque": "77"}, OTRA: {"pid": 5, "viva": False}}
    assert recursos._de_cada_sesion(todos, vivas) == {SESION: {77, 78, 90, 92}}


def test_a_una_suma_de_memoria_le_falta_un_trozo_y_entonces_no_es_la_suma(lanzar, sesiones, monkeypatch):
    n = _puerto_libre()
    lanzar(sys.executable, "-m", "http.server", str(n), "--bind", "127.0.0.1")
    _esperar_puerto(n)
    monkeypatch.setattr(recursos, "_memoria_kb", lambda carpeta: None)
    assert _puerto(n)["cosa"]["ram_mb"] is None


@pytest.mark.parametrize(("dato", "sale"), [
    ({"rate_limits": {"seven_day": {"used_percentage": 47.6, "resets_at": 4e9}}}, 48),
    ({"rate_limits": {"seven_day": {"used_percentage": 47.6, "resets_at": 1}}}, None), ({}, None), ("roto", None)])
def test_la_semana_solo_sale_si_alguien_la_apunta_y_sigue_siendo_esta(dato, sale, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))
    assert recursos._medir()["maquina"]["semana"] is None
    (tmp_path / "ultimo-uso.json").write_text(json.dumps(dato) if dato != "roto" else "{")
    assert recursos._medir()["maquina"]["semana"] == sale


# ── Cómo se juntan los procesos ──────────────────────────────────────────────


def test_cada_uno_que_escucha_es_una_cosa_y_dice_quien_lo_sostiene():
    """La demo olvidada del laboratorio: un guion que sostiene dos servidores."""
    cosas = _armar(
        _proceso(10, programa="bash", argumentos=["bash", "beta-local.sh", "--demo"]),
        _proceso(11, 10, argumentos=["node", "nube/servidor-local.mjs"], puertos=[8818]),
        _proceso(12, 10, programa="python3", argumentos=["python3", "servidor.py"], puertos=[8817, 8819]),
        _proceso(13, 11, argumentos=["node", "ayudante.mjs"]))
    assert [(c["nombre"], c["puertos"], c["lanzador"]) for c in cosas] == [
        ("servidor-local.mjs", [8818], "beta-local.sh"), ("servidor.py", [8817, 8819], "beta-local.sh")]
    assert cosas[0]["procesos"] == 2, "lo que cuelga del servidor es suyo"


def test_la_orden_que_se_esta_ejecutando_ahora_no_es_algo_encendido():
    for hace, sale in ((2, 0), (15, 0), (25, 1)):
        assert len(_armar(_proceso(10, programa="bash", argumentos=["bash", "-c", "ls"], hace=hace))) == sale
    assert _armar(_proceso(10, puertos=[3000], hace=2)), "un servidor sí, desde el primer segundo"


def test_lo_que_corre_dentro_de_una_shell_dice_que_es():
    (cosa,) = _armar(_proceso(10, programa="bash", argumentos=["bash", "-c", "npm run dev"]),
                     _proceso(11, 10, programa="npm", argumentos=["npm", "run", "dev"]),
                     _proceso(12, 11, argumentos=["node", "/a/node_modules/vite/bin/vite.js"]))
    assert (cosa["tecnologia"], cosa["tipo"], cosa["procesos"]) == ("Vite", "script", 3)


def test_un_navegador_sigue_siendo_navegador_aunque_escuche():
    (cosa,) = _armar(_proceso(10, programa="chrome", argumentos=["/opt/chrome", "--headless"], puertos=[9222]))
    assert (cosa["tipo"], cosa["puertos"]) == ("navegador", [9222])


def test_las_ventanas_de_un_tmux_abierto_por_una_sesion_no_son_de_ella():
    """El servidor de tmux guarda el entorno de quien lo abrió y se lo da a
    cada panel, también a los que abre la persona días después. Pero si ahí
    dentro algo escucha, tiene que salir: su puerto no está libre."""
    tmux = _proceso(10, programa="tmux: server")
    assert _armar(tmux, _proceso(11, 10, programa="bash"), _proceso(12, 11, programa="vim")) == []
    (cosa,) = _armar(tmux, _proceso(11, 10, programa="bash"), _proceso(12, 11, puertos=[3000]))
    assert (cosa["puertos"], cosa["sesion"], cosa["en_tmux"]) == ([3000], None, True)


def test_un_claude_dentro_de_un_tmux_si_es_dueno_de_lo_que_abre():
    (cosa,) = _armar(_proceso(10, sesion=OTRA, programa="tmux: server"), _proceso(11, 10, sesion=OTRA, programa="claude"),
                     _proceso(12, 11, puertos=[3000]))
    assert cosa["sesion"] == SESION


def test_un_navegador_que_borro_su_entorno_es_de_quien_lo_lanzo_y_sale_entero():
    """Chromium pone a cero `/proc/<pid>/environ` al arrancar (visto el 22-dic)."""
    def chrome(pid, padre, **mas):
        return _proceso(pid, padre, sesion=None, programa="chrome", argumentos=["/opt/chrome"], **mas)

    guion = _proceso(10, programa="node", argumentos=["node", "mide.mjs"])
    hijos = [chrome(12, 11), chrome(13, 12)]
    cosas = _armar(guion, chrome(11, 10), *hijos)              # por tubería, como Playwright
    assert [(c["tipo"], c["procesos"], c["sesion"]) for c in cosas] == [("script", 1, SESION), ("navegador", 3, SESION)]
    assert cosas[1]["lanzador"] == "mide.mjs"
    (suelto,) = _armar(chrome(11, 1, puertos=[9222]), *hijos)   # su lanzador ya murió
    assert (suelto["tipo"], suelto["procesos"], suelto["sesion"], suelto["puertos"]) == ("navegador", 3, None, [9222])


def test_el_recogedor_de_fallos_de_chromium_no_es_una_cosa_aparte():
    assert _armar(_proceso(10, 1, sesion=None, programa="chrome_crashpad"), _proceso(11, 1, programa="chrome_crashpad")) == []


def test_varios_que_abren_el_mismo_puerto_cada_uno_son_un_servidor_repartido():
    padre = _proceso(10, programa="node", argumentos=["node", "cluster.js"])
    cosas = _armar(padre, *(_proceso(n, 10, argumentos=["node", "w.js"], puertos=[3000]) for n in (11, 12, 13)))
    assert [(c["puertos"], c["procesos"]) for c in cosas if c["puertos"]] == [([3000], 3)]


def test_lo_que_cuelga_de_un_claude_y_escucha_es_suyo_aunque_no_lleve_marca():
    vivas = {SESION: {"pid": 77, "nombre": "Pagos", "viva": True, "arranque": "77"}}
    (cosa,) = _armar(_proceso(77, 1, sesion=None, programa="claude"), _proceso(78, 77, sesion=None, puertos=[3000]),
                     _proceso(79, 77, sesion=None), sesiones=vivas)
    assert (cosa["sesion"], cosa["puertos"]) == (SESION, [3000])


def test_los_trabajadores_que_comparten_un_puerto_son_un_solo_servidor(lanzar):
    n = _puerto_libre()
    codigo = ("import os,socket,time; s=socket.create_server(('127.0.0.1',%d)); os.fork(); os.fork(); "
              "time.sleep(60)" % n)
    p = lanzar(sys.executable, "-c", codigo)
    _esperar_puerto(n)
    time.sleep(0.2)
    (cosa,) = [c for c in recursos.leer()["cosas"] if n in c["puertos"]]
    assert (cosa["procesos"], cosa["huella"]["pid"]) == (4, p.pid)


@pytest.mark.skipif(not shutil.which("npm"), reason="sin npm")
def test_npm_no_deja_una_cosa_falsa_al_lado_de_su_servidor(lanzar, tmp_path, monkeypatch):
    """npm se renombra a «npm run dev»: no se reconocía y salía como «Otro»."""
    n = _puerto_libre()
    (tmp_path / "s.js").write_text(f"require('http').createServer().listen({n},'127.0.0.1')")
    (tmp_path / "package.json").write_text('{"name":"x","scripts":{"dev":"node s.js"}}')
    monkeypatch.setattr(recursos, "MINIMO_S", -5)
    lanzar("npm", "--prefix", str(tmp_path), "run", "dev")
    _esperar_puerto(n)
    suyas = [c for c in recursos.leer()["cosas"] if c["sesion"] == SESION]
    assert [(c["nombre"], c["puertos"]) for c in suyas] == [("s.js", [n])]



def test_un_servicio_sale_con_su_nombre_y_no_como_sin_declarar():
    (cosa,) = _armar(_proceso(10, sesion=None, programa="python", puertos=[8787], servicio="hub-web"))
    assert (cosa["servicio"], cosa["nombre"], cosa["sesion"]) == ("hub-web", "hub-web", None)
    (cosa,) = _armar(_proceso(10, programa="python", puertos=[8787], servicio="hub-web"))
    assert cosa["servicio"] is None, "lo que abrió una sesión es de la sesión"
    assert recursos._servicio_de("0::/user.slice/user@1000.service/app.slice/hub-web.service\n") == "hub-web"
    assert recursos._servicio_de("0::/user.slice/user@1000.service/claude.slice/x.scope\n") is None


def test_lo_que_no_es_de_nadie_y_no_escucha_no_sale():
    assert _armar(_proceso(10, sesion=None, programa="vim")) == []


# ── Apagar y dejar (526) ─────────────────────────────────────────────────────


@pytest.fixture
def registro(tmp_path, monkeypatch):
    """Un registro con un proyecto que no se toca nunca y otro normal."""
    for nombre in ("libre", "vedado"):
        (tmp_path / nombre).mkdir()
    yml = tmp_path / "projects.yml"
    yml.write_text(f"""proyectos:
  - {{id: libre, nombre: Libre, rutas: [{tmp_path}/libre], guardrail: ask}}
  - {{id: vedado, nombre: Vedado, rutas: [{tmp_path}/vedado], guardrail: never}}
""")
    monkeypatch.setenv("HUB_PROJECTS_YML", str(yml))
    return tmp_path


def _sirve(lanzar, carpeta, antes="", **extra):
    n = _puerto_libre()
    p = lanzar(sys.executable, "-c", _codigo(n, antes), cwd=carpeta, **extra)
    _esperar_puerto(n)
    recordar.olvidar()
    return p, _puerto(n)["cosa"]


def _apagar(clave, todo=False):
    """Como el botón: primero se pregunta y luego se confirma lo que se vio."""
    return recursos.apagar(clave, todo=todo, firma=recursos.plan_de_apagado(clave)["todo" if todo else "uno"]["firma"])


def _codigo(puerto, antes="", sitio="127.0.0.1"):
    return f"import signal,socket,subprocess,sys,time\n{antes}\ns=socket.create_server(('{sitio}',{puerto}))\ntime.sleep(60)"


def test_apagar_se_lleva_esa_cosa_y_ninguna_otra(lanzar, registro):
    p, cosa = _sirve(lanzar, registro / "libre")
    otro, _ = _sirve(lanzar, registro / "libre")
    r = _apagar(cosa["clave"])
    assert (r["apagado"], r["libres"], r["motivo"]) == (True, cosa["puertos"], "")
    assert p.wait(2) == -signal.SIGTERM and otro.poll() is None
    assert _puerto(cosa["puertos"][0])["estado"].startswith("libre"), "lo recordado ya no vale"
    assert recursos.apagar(cosa["clave"], firma="")["motivo"] == "Ya no estaba encendido."


def test_la_hora_en_que_nacio_es_la_de_verdad(lanzar):
    """Con un segundo de error, lo abierto parecía anterior a su orden."""
    antes = time.time()
    p = lanzar("sleep", "30")
    assert antes - 0.05 <= recursos._procesos()[0][p.pid]["desde"] <= time.time() + 0.05


def test_un_pid_reciclado_no_recibe_la_senal(lanzar, registro):
    p, _ = _sirve(lanzar, registro / "libre")
    assert recursos.apagar(f"{p.pid}:1", firma="")["motivo"] == "Ya no estaba encendido."
    recursos._pedir_que_termine({"pid": p.pid, "arranque": "1"})
    time.sleep(0.1)
    assert p.poll() is None


def test_quien_no_se_quiere_ir_sigue_y_se_dice(lanzar, registro, monkeypatch):
    monkeypatch.setattr(recursos, "ESPERA_S", 0.3)
    p, cosa = _sirve(lanzar, registro / "libre", antes="signal.signal(signal.SIGTERM, signal.SIG_IGN)")
    r = _apagar(cosa["clave"])
    assert r["apagado"] is False and "sigue encendido" in r["motivo"] and p.poll() is None and r["libres"] == []


# Lo que no se toca, aunque esté escondido (los casos que encontró el revisor)


def _vedado(registro, forma):
    (registro / "vedado" / "s.py").write_text("import time\ntime.sleep(60)")
    if forma == "su carpeta":
        return ["-c", "import time; time.sleep(60)"], registro / "vedado"
    if forma == "la ruta de su guion":
        return [str(registro / "vedado" / "s.py")], registro / "libre"
    if forma == "dentro de un argumento":
        return ["-c", "import time; time.sleep(60)", f"cat {registro}/vedado/x; cd /y{'/..' * 20}"], registro / "libre"
    if forma in ("por un enlace", "un guion enlazado"):
        (registro / "libre" / "carpeta").symlink_to(registro / "vedado")
        (registro / "libre" / "enl.py").symlink_to(registro / "vedado" / "s.py")
        return ["carpeta/s.py" if forma == "por un enlace" else "enl.py"], registro / "libre"
    if forma == "un programa del PATH":
        (registro / "vedado" / "bin").mkdir()
        shutil.copy(shutil.which("sleep"), registro / "vedado" / "bin" / "serv")
        (registro / "libre" / "bin").symlink_to(registro / "vedado" / "bin")
        return ["-c", f"import os; os.environ['PATH'] = '{registro}/libre/bin'; os.execlp('serv', 'serv', '60')"], registro / "libre"
    if forma == "pegada a una opción corta":
        (registro / "libre" / "enl").symlink_to(registro / "vedado")
        return ["-c", "import time; time.sleep(60)", f"-C{registro}/libre/enl"], registro / "libre"
    if forma == "pegada a su opción":
        return ["-c", "import time; time.sleep(60)", "--dir=../vedado/x"], registro / "libre"
    if forma == "una ruta relativa":
        return ["../vedado/s.py"], registro / "libre"
    # Su padre está fuera y se lo lleva al terminar.
    return ["-c", "import subprocess,sys,time; subprocess.Popen([sys.executable,'-c','import time;time.sleep(60)'],"
                  f"cwd='{registro}/vedado'); time.sleep(60)"], registro / "libre"


@pytest.mark.parametrize("enlace", [False, True])
@pytest.mark.parametrize("forma", ["su carpeta", "la ruta de su guion", "una ruta relativa", "dentro de un argumento", "por un enlace", "un guion enlazado",
                                   "pegada a su opción", "pegada a una opción corta", "un programa del PATH", "un hijo suyo"])
def test_lo_de_un_proyecto_que_no_se_toca_nunca_no_se_apaga(lanzar, registro, forma, enlace):
    if enlace:   # en el registro está escrito por otro camino
        (registro / "atajo").symlink_to(registro / "vedado")
        yml = registro / "projects.yml"
        yml.write_text(yml.read_text().replace(f"{registro}/vedado", f"{registro}/atajo"))
    orden, cwd = _vedado(registro, forma)
    p = lanzar(sys.executable, *orden, cwd=cwd)
    time.sleep(0.2)
    with pytest.raises(recursos.NoSeApaga, match="Vedado"):
        recursos.plan_de_apagado(_clave(p))
    with pytest.raises(recursos.NoSeApaga, match="Vedado"):
        recursos.apagar(_clave(p), firma=_clave(p))
    assert p.poll() is None


def _clave(p):
    return f"{p.pid}:{procesos.huella(p.pid)['arranque']}"


@pytest.mark.parametrize("roto", ["{{ roto", None])
def test_si_no_se_sabe_que_esta_vedado_no_se_apaga_nada(lanzar, registro, roto):
    p, cosa = _sirve(lanzar, registro / "libre")
    yml = registro / "projects.yml"
    yml.unlink() if roto is None else yml.write_text(roto)
    with pytest.raises(recursos.NoSeApaga, match="registro"):
        recursos.apagar(cosa["clave"], firma=cosa["clave"])
    assert p.poll() is None


@pytest.mark.parametrize("con_ficha", [True, False])
def test_un_claude_dentro_de_otra_orden_la_protege_entera(lanzar, registro, sesiones, con_ficha):
    """`timeout 300 claude …`: la señal se la pasa `timeout`, y el Claude, que
    es una sesión aparte, no salía entre lo que se iba a apagar."""
    falso = registro / "claude"
    shutil.copy(shutil.which("sleep"), falso)
    p = lanzar("bash", "-c", f"timeout 50 {falso} 40; :", cwd=registro / "libre")
    time.sleep(0.3)
    claude = procesos.hijos(procesos.hijos(p.pid)[0])[0]
    if con_ficha:
        sesiones(OTRA, claude, "Otra", procesos.huella(claude)["arranque"])
    with pytest.raises(recursos.NoSeApaga, match="Claude"):
        recursos.apagar(_clave(p), firma=_clave(p))
    assert p.poll() is None and procesos.vivo(procesos.huella(claude))


def test_el_grep_que_trae_claude_no_es_un_claude():
    grep = _proceso(1, programa="claude.exe", argumentos=["ugrep", "-G", "x"])[1]
    assert recursos.tecnologia(grep)[0] == "Otro"
    for suyo in (["claude"], ["node", "/x/node_modules/@anthropic-ai/claude-code/cli.js"], ["/x/claude.exe", "--resume"]):
        assert recursos.tecnologia(_proceso(1, programa="claude", argumentos=suyo)[1])[0] == "Claude Code"


def test_dos_sesiones_en_el_mismo_puerto_de_direcciones_distintas_son_dos_cosas(lanzar, registro):
    n = _puerto_libre()
    a = lanzar(sys.executable, "-c", _codigo(n), cwd=registro / "libre")
    b = lanzar(sys.executable, "-c", _codigo(n, sitio="127.0.0.2"), cwd=registro / "libre", sesion=OTRA)
    _esperar_puerto(n)
    time.sleep(0.2)
    r = _apagar(_clave(a))
    assert a.wait(2) == -signal.SIGTERM and b.poll() is None
    assert r["libres"] == [] and "sigue abierto" in r["motivo"], "el puerto lo tiene todavía el otro"


@pytest.mark.parametrize("cambio", [
    {"programa": "tmux: server"}, {"servicio": "hub-web", "sesion": None}, {"carpeta": None},
    {"argumentos": [f"{config.RAIZ_REPO}/.venv/bin/python", "-m", "hub.snapshotter"], "programa": "python"}])
def test_un_tmux_un_servicio_o_el_propio_hub_no_se_apagan_desde_aqui(cambio):
    p = {**_proceso(10)[1], **cambio}
    p["tecnologia"] = recursos.tecnologia(p)
    with pytest.raises(recursos.NoSeApaga):
        recursos._comprobar_que_se_puede(p, {}, {10: p}, [])
    sano = {**_proceso(10)[1], "tecnologia": ("Node", "script"), "carpeta": str(config.RAIZ_REPO), "argumentos": ["sqlite3", "hub.db"]}
    recursos._comprobar_que_se_puede(sano, {}, {10: sano}, [("/otra", "Otro")])
    with pytest.raises(recursos.NoSeApaga):
        recursos._comprobar_que_se_puede(sano, {10: "x"}, {10: sano}, [])


def test_de_lo_que_depende_el_hub_no_se_apaga():
    todos = recursos._marcar(recursos._procesos()[0], {})
    for pid in (os.getpid(), os.getppid()):
        with pytest.raises(recursos.NoSeApaga):
            recursos._comprobar_que_se_puede(todos[pid], {}, todos, [])


# Lo que se confirma es lo que se apaga


def test_apagar_solo_lo_de_abajo_dice_que_volvio_y_apagar_todo_se_lleva_al_guion(lanzar, registro):
    n = _puerto_libre()
    (registro / "libre" / "s.py").write_text(_codigo(n))
    guion = registro / "libre" / "sostiene.sh"
    guion.write_text(f"while :; do {sys.executable} s.py; done")
    p = lanzar("bash", str(guion), cwd=registro / "libre")
    _esperar_puerto(n)
    recordar.olvidar()
    cosa = _puerto(n)["cosa"]
    assert recursos.plan_de_apagado(cosa["clave"])["lanzador"] == "sostiene.sh"
    r = _apagar(cosa["clave"])
    assert r["libres"] == [] and "sigue abierto" in r["motivo"]
    recordar.olvidar()
    r = _apagar(_puerto(n)["cosa"]["clave"], todo=True)
    assert r["libres"] == [n] and p.wait(2) == -signal.SIGTERM


def test_la_pregunta_nombra_todo_lo_que_caeria_y_si_cambia_no_se_apaga_nada(lanzar, registro):
    """Un guion dentro de otro: el servidor de dentro no comparte con el de
    fuera el guion más cercano, y no se nombraba."""
    libre, (a, b, c) = registro / "libre", (_puerto_libre() for _ in range(3))
    for nombre, n in (("a.py", a), ("b.py", b), ("c.py", c)):
        (libre / nombre).write_text(_codigo(n))
    (libre / "dentro.sh").write_text(f"{sys.executable} b.py & while [ ! -e ya ]; do sleep 0.05; done; {sys.executable} c.py & wait")
    (libre / "fuera.sh").write_text(f"{sys.executable} a.py & bash dentro.sh & wait")
    p = lanzar("bash", "fuera.sh", cwd=libre)
    for n in (a, b):
        _esperar_puerto(n)
    recordar.olvidar()
    clave = _puerto(a)["cosa"]["clave"]
    plan = recursos.plan_de_apagado(clave)
    assert plan["uno"]["otras"] == [] and any(f":{b}" in x for x in plan["todo"]["otras"])
    (libre / "ya").touch()                                  # nace otro entre la pregunta y el clic
    _esperar_puerto(c)
    with pytest.raises(recursos.NoSeApaga, match="cambiado"):
        recursos.apagar(clave, todo=True, firma=plan["todo"]["firma"])
    assert p.poll() is None
    assert _apagar(clave, todo=True)["apagado"] and p.wait(2) == -signal.SIGTERM
    for n in (a, b, c):
        assert _puerto(n)["estado"].startswith("libre")


@pytest.mark.parametrize("orden", [("-c", "bash dev.sh; :"), ("dev.sh",)])
def test_lo_que_no_escucha_tambien_se_nombra_y_si_nace_otro_no_se_apaga(lanzar, registro, orden):
    """Dos guiones de una misma orden salen juntos en la lista, y sólo se
    preguntaba por uno."""
    libre, n = registro / "libre", _puerto_libre()
    (libre / "srv.py").write_text(_codigo(n))
    for nombre in ("entrena.py", "otro.py"):
        (libre / nombre).write_text("import time; time.sleep(60)")
    py = sys.executable
    (libre / "dev.sh").write_text(f"{py} srv.py & {py} entrena.py & while [ ! -e ya ]; do sleep 0.05; done; {py} otro.py & wait")
    p = lanzar("bash", *orden, cwd=libre)
    _esperar_puerto(n)
    recordar.olvidar()
    clave = _puerto(n)["cosa"]["clave"]
    plan = recursos.plan_de_apagado(clave)
    assert plan["uno"]["otras"] == [] and plan["todo"]["otras"] == ["entrena.py"]
    time.sleep(0.2)
    assert recursos.plan_de_apagado(clave) == plan, "un bucle que relanza lo mismo no la cambia"
    (libre / "ya").touch()
    time.sleep(0.4)
    with pytest.raises(recursos.NoSeApaga, match="cambiado"):
        recursos.apagar(clave, todo=True, firma=plan["todo"]["firma"])
    assert p.poll() is None and _apagar(clave, todo=True)["apagado"]


def test_dos_que_se_llaman_igual_se_cuentan(lanzar, registro):
    libre = registro / "libre"
    for d in "abc":
        (libre / d).mkdir()
        (libre / d / "s.py").write_text("import time; time.sleep(60)")
    py = sys.executable
    p = lanzar("bash", "-c", f"{py} a/s.py & {py} b/s.py & while [ ! -e ya ]; do sleep 0.05; done; {py} c/s.py & wait", cwd=libre)
    time.sleep(0.2)
    plan = recursos.plan_de_apagado(_clave(p))
    assert plan["uno"]["otras"] == ["s.py (son 2)"]
    (libre / "ya").touch()
    time.sleep(0.3)
    with pytest.raises(recursos.NoSeApaga, match="cambiado"):
        recursos.apagar(_clave(p), firma=plan["uno"]["firma"])


def test_algo_que_no_se_reconoce_no_se_nombra_dos_veces(lanzar, registro):
    p = lanzar(shutil.which("sleep"), "60", cwd=registro / "libre")
    raro = registro / "raro"
    shutil.copy(shutil.which("sleep"), raro)
    q = lanzar("bash", "-c", f"{raro} 60; :", cwd=registro / "libre")
    time.sleep(0.2)
    for x in (p, q):
        assert recursos.plan_de_apagado(_clave(x))["uno"]["otras"] == []


@pytest.mark.parametrize("clave", ["²:1", "", ":", "x:1"])
def test_una_clave_rara_es_algo_que_no_esta(clave):
    with pytest.raises(recursos.NoSeApaga, match="Ya no está"):
        recursos.plan_de_apagado(clave)


def test_se_avisa_primero_a_quien_sostiene_a_los_demas(lanzar, registro, monkeypatch):
    """Si se fuera antes el de abajo, el de arriba lo repondría."""
    p = lanzar("bash", "-c", "bash -c 'sleep 60; :'; :", cwd=registro / "libre")
    time.sleep(0.2)
    orden = []
    monkeypatch.setattr(recursos, "_pedir_que_termine", lambda h: orden.append(h["pid"]))
    monkeypatch.setattr(recursos, "ESPERA_S", 0)
    _apagar(_clave(p))
    hijo = procesos.hijos(p.pid)[0]
    assert orden == [p.pid, hijo, procesos.hijos(hijo)[0]]


def test_lo_que_ya_no_es_lo_mismo_no_se_da_por_apagado(lanzar, registro):
    """Una orden que por fin abre su servidor deja de ser una cosa: es quien lo
    sostiene. Sigue viva, y decir «ya no estaba» sería mentira."""
    n = _puerto_libre()
    (registro / "libre" / "s.py").write_text(_codigo(n))
    p = lanzar("bash", "-c", f"sleep 0.4; {sys.executable} s.py; :", cwd=registro / "libre")
    time.sleep(0.1)
    firma = recursos.plan_de_apagado(_clave(p))["uno"]["firma"]
    _esperar_puerto(n)
    with pytest.raises(recursos.NoSeApaga, match="cambiado"):
        recursos.apagar(_clave(p), firma=firma)
    assert p.poll() is None


def test_por_la_web_llega_lo_que_se_confirmo_y_un_cuerpo_raro_no_apaga(monkeypatch, con):
    from fastapi.testclient import TestClient

    from hub import web
    llamadas = []
    monkeypatch.setattr(recursos, "apagar", lambda clave, **k: llamadas.append((clave, k)) or {"apagado": True})
    monkeypatch.setattr(recursos, "quedarse", lambda con, clave, si=True: llamadas.append((clave, si)))
    monkeypatch.setattr(recursos, "plan_de_apagado", lambda clave: {"uno": clave})
    c = TestClient(web.app)
    assert c.get("/api/agentes/apagar?clave=1:2").json() == {"ok": True, "uno": "1:2"}
    c.post("/api/agentes/apagar", json={"clave": "1:2", "todo": True, "firma": "f"})
    c.post("/api/agentes/apagar", json={"clave": "1:2", "todo": "si"})
    c.post("/api/agentes/quedarse", json={"clave": "1:2", "si": False})
    c.post("/api/agentes/quedarse", json={"clave": "1:2"})
    assert llamadas == [("1:2", {"todo": True, "firma": "f"}), ("1:2", {"todo": False, "firma": ""}), ("1:2", False), ("1:2", True)]
    assert c.post("/api/agentes/apagar", json=[]).status_code >= 400
    assert c.post("/api/agentes/apagar", json={"clave": "1:2"}, headers={"Origin": "https://malo.example"}).status_code >= 400
    assert len(llamadas) == 4


def test_apagar_solo_lo_llaman_la_web_y_la_vigilancia():
    """Ni el secretario, ni el orquestador, ni nada que actúe solo (regla dura 3)."""
    fuente = Path(recursos.__file__).parent
    usan = {a.name for a in fuente.rglob("*.py") if re.search(r"recursos\.(apagar|quedarse)[(,]", a.read_text(encoding="utf-8"))}
    assert usan == {"web.py", "vigilancia.py"}
    assert "quedarse(" not in (fuente / "vigilancia.py").read_text(encoding="utf-8")
    vigila = {a.name for a in fuente.rglob("*.py") if "vigilancia.vuelta(" in a.read_text(encoding="utf-8")}
    assert vigila == {"snapshotter.py"}, "sólo el latido, y sólo si el dueño lo encendió (536)"


def test_lo_que_decides_dejar_se_recuerda_mientras_viva(con, lanzar, registro):
    p, cosa = _sirve(lanzar, registro / "libre")
    recursos.quedarse(con, cosa["clave"])
    assert recursos.se_quedan(con) == {cosa["clave"]}
    recursos.quedarse(con, cosa["clave"], si=False)
    assert recursos.se_quedan(con) == set()
    recursos.quedarse(con, cosa["clave"])
    p.kill()
    p.wait()
    q, otra = _sirve(lanzar, registro / "libre")
    recursos.quedarse(con, otra["clave"])
    assert recursos.se_quedan(con) == {otra["clave"]}, "la del que murió ya no dice nada"
    with pytest.raises(ValueError):
        recursos.quedarse(con, cosa["clave"])


# ── De qué sesión es ─────────────────────────────────────────────────────────


def test_una_sesion_cerrada_se_dice_cerrada_y_conserva_su_nombre(sesiones):
    muerto = subprocess.Popen(["true"])
    muerto.wait()
    sesiones(OTRA, muerto.pid, "Rediseño", "1")
    s = recursos.sesiones()
    assert s[OTRA] == {"pid": muerto.pid, "nombre": "Rediseño", "viva": False, "arranque": None, "carpeta": ""}
    (cosa,) = _armar(_proceso(10, sesion=OTRA, puertos=[8802]), sesiones=s)
    assert cosa["sesion_viva"] is False
    assert "Rediseño (cerrada)" in recursos._linea(cosa)


def test_un_pid_reutilizado_no_resucita_a_una_sesion(sesiones):
    sesiones(SESION, os.getpid(), "Vieja", "1")
    assert recursos.sesiones()[SESION]["viva"] is False


def test_tras_un_clear_lo_que_lanzo_sigue_siendo_de_su_claude():
    """`/clear` cambia el id de la conversación y no el proceso: sin mirar el
    pid de su Claude, todo lo anterior parecería de una sesión cerrada."""
    def con_claude_de(arranque):
        vivas = {OTRA: {"pid": 77, "nombre": "Catálogo", "viva": True, "arranque": arranque}}
        (cosa,) = _armar(_proceso(500, pid_claude=77, puertos=[3000]), sesiones=vivas)
        return cosa["sesion"], cosa["sesion_viva"], cosa["sesion_nombre"]

    assert con_claude_de("400") == (OTRA, True, "Catálogo")
    # Un 77 que arrancó después que la cosa es otro Claude con el pid reciclado.
    assert con_claude_de("600") == (SESION, False, None)


def test_una_ficha_vieja_sin_su_arranque_no_da_por_viva_a_quien_heredo_su_numero(sesiones, lanzar):
    p = lanzar("sleep", "30")
    sesiones(SESION, p.pid, "Vieja")
    assert recursos.sesiones()[SESION]["viva"] is False


@pytest.mark.parametrize("roto", ["", "[]", "{}", '{"sessionId": 1}', '{"sessionId": "a", "pid": "x"}'])
def test_un_archivo_de_sesion_roto_no_tumba_el_inventario(roto, tmp_path, monkeypatch):
    monkeypatch.setattr(orquestador, "sesiones_de_claude", lambda: tmp_path)
    (tmp_path / "1.json").write_text(roto)
    assert recursos.sesiones() == {}
