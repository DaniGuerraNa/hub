"""Cuánta RAM y cuántos hilos les deja a sus sesiones de Claude (C-0604, 530)."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from hub import config, procesos, recursos, reparto, snapshotter

AGRUPAR, LIMITAR = procesos.agrupar, procesos.limitar      # conftest las apaga: la suite no toca a nadie

GB = 1024


@pytest.fixture
def grupo(tmp_path, monkeypatch):
    """Un `claude.slice` de mentira que se comporta como el de verdad: lo que
    acepta systemd aparece en sus archivos."""
    def escribe(nombre, texto):
        (tmp_path / nombre).write_text(texto, encoding="ascii")

    escribe("memory.max", str(40 * GB * 1024**2))
    escribe("memory.high", str(36 * GB * 1024**2))
    escribe("cpu.max", "max 100000")
    escribe("memory.stat", f"anon {5 * 1024**3}\nfile {30 * 1024**3}\nshmem 0")
    ordenes: list[dict] = []

    def limitar(unidad, *, alto_mb=None, hilos=None, peso=None, timeout=5):
        assert unidad == "claude.slice"
        ordenes.append({"alto_mb": alto_mb, "hilos": hilos})
        if limitar.falla:
            return False
        if alto_mb is not None:
            escribe("memory.high", str(alto_mb * 1024**2))
        if hilos is not None:
            escribe("cpu.max", f"{hilos * 100000} 100000" if hilos else "max 100000")
        return True

    limitar.falla = False
    limitar.ordenes, limitar.escribe = ordenes, escribe
    monkeypatch.setattr(reparto, "_carpeta", lambda: tmp_path)
    monkeypatch.setattr(procesos, "limitar", limitar)
    monkeypatch.setattr(recursos, "sesiones", dict)
    monkeypatch.setattr(os, "cpu_count", lambda: 24)
    monkeypatch.setattr(reparto, "_espera", {"hasta": 0.0, "fallos": 0})
    return limitar


def test_lo_que_decide_vale_al_momento_y_se_ve(con, grupo):
    reparto.poner(con, ram_mb=32 * GB, hilos=16)
    e = reparto.estado(con)
    assert (e["ram_mb"], e["hilos"], e["puesto"], e["usa_mb"]) == (32 * GB, 16, True, 5 * GB)


def test_el_lanzador_lo_pisa_y_el_latido_lo_repone(con, grupo):
    reparto.poner(con, ram_mb=32 * GB, hilos=16)
    grupo.escribe("memory.high", str(36 * GB * 1024**2))
    assert reparto.estado(con)["puesto"] is False
    grupo.ordenes.clear()
    assert reparto.cumplir(con) is True and reparto.cumplir(con) is False
    # Sólo lo que cambió, y una sola vez.
    assert grupo.ordenes == [{"alto_mb": 32 * GB, "hilos": None}]


def test_sin_nada_decidido_el_latido_no_toca_nada(con, grupo):
    assert reparto.cumplir(con) is False and grupo.ordenes == []


def test_quitarlo_devuelve_lo_que_ponia_el_lanzador(con, grupo):
    reparto.poner(con, ram_mb=32 * GB, hilos=16)
    reparto.poner(con, ram_mb=None, hilos=24)
    assert (reparto._mb("memory.high"), reparto._hilos_puestos()) == (36 * GB, None)
    grupo.ordenes.clear()
    assert reparto.cumplir(con) is False and grupo.ordenes == []


def test_bajar_de_lo_que_ya_usan_se_confirma(con, grupo):
    with pytest.raises(reparto.Apretado, match="5,0 GB"):
        reparto.poner(con, ram_mb=4 * GB, hilos=None)
    assert grupo.ordenes == [] and reparto.estado(con)["ram_mb"] is None
    reparto.poner(con, ram_mb=4 * GB, hilos=None, aunque=True)
    assert reparto.estado(con)["puesto"]


@pytest.mark.parametrize("pide", [{"ram_mb": 41 * GB, "hilos": None}, {"ram_mb": 100, "hilos": None},
                                  {"ram_mb": None, "hilos": 0}, {"ram_mb": None, "hilos": 25}])
def test_lo_que_no_cabe_se_rechaza(con, grupo, pide):
    with pytest.raises(reparto.NoSePuede):
        reparto.poner(con, **pide)
    assert grupo.ordenes == []


def test_si_systemd_no_quiere_se_queda_lo_de_antes_y_no_se_le_insiste(con, grupo):
    reparto.poner(con, ram_mb=32 * GB, hilos=None)
    grupo.falla = True
    with pytest.raises(reparto.NoSePuede, match="como estaba"):
        reparto.poner(con, ram_mb=20 * GB, hilos=None)
    assert reparto.estado(con)["ram_mb"] == 32 * GB
    grupo.escribe("memory.high", "max")
    grupo.ordenes.clear()
    with pytest.raises(OSError):
        reparto.cumplir(con)
    assert reparto.cumplir(con) is False and len(grupo.ordenes) == 1


def test_un_fallo_del_tope_no_para_el_latido(con, monkeypatch, capsys):
    hechos = []
    monkeypatch.setattr(snapshotter.reparto, "cumplir", lambda _c: (_ for _ in ()).throw(OSError("colgado")))
    for modulo, nombre in ((snapshotter.salud, "latir"), (snapshotter, "un_ciclo"), (snapshotter, "ciclo_mensajes"),
                           (snapshotter.orquestador, "bombear")):
        monkeypatch.setattr(modulo, nombre, lambda *_a, **_k: None)
    monkeypatch.setattr(snapshotter.maquina, "escanear_ups", lambda _c, *_a: hechos.append("sai"))
    snapshotter.vuelta(con, snapshotter.CADA_CUANTOS_CICLOS_EL_SAI)
    assert hechos == ["sai"] and "colgado" in capsys.readouterr().out


def test_cuenta_las_que_quedan_fuera_del_grupo(con, grupo, monkeypatch):
    monkeypatch.setattr(recursos, "sesiones", lambda: {"a": {"pid": os.getpid(), "viva": True}, "b": {"pid": 1, "viva": False}})
    dentro = "/claude.slice/" in Path("/proc/self/cgroup").read_text(encoding="ascii")
    assert reparto.estado(con)["fuera"] == (0 if dentro else 1)


# ── La puerta de systemd ─────────────────────────────────────────────────────


@pytest.mark.parametrize("unidad", ["hub-web.service", "user.slice", "claude-techo-1.scope.d", "claude-techo-x.scope", "-.slice", "claude.slice "])
def test_a_nada_que_no_sea_de_claude_se_le_pone_limite(unidad):
    with pytest.raises(ValueError):
        LIMITAR(unidad, hilos=1)


def test_el_tope_que_mata_no_se_toca_en_ningun_sitio():
    codigo = re.sub(r'""".*?"""|#[^\n]*', "", Path(procesos.__file__).read_text(encoding="utf-8"), flags=re.S)
    assert "MemoryMax" not in codigo


def test_con_systemd_de_verdad_se_pone_en_marcha_y_se_quita(monkeypatch):
    """En un grupo propio: nunca en el de las sesiones de quien prueba."""
    if not procesos.puede_desasir():
        pytest.skip("sin systemd de usuario")
    unidad = f"hubprueba{os.getpid()}.slice"
    monkeypatch.setattr(procesos, "_LIMITABLE", re.compile(re.escape(unidad)))
    monkeypatch.setattr(procesos, "limitar", LIMITAR)
    monkeypatch.setattr(reparto, "GRUPO", unidad)
    p = subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--slice={unidad}", "sleep", "60"])
    try:
        fin = time.monotonic() + 10
        while not reparto._carpeta().is_dir() and time.monotonic() < fin:
            time.sleep(0.05)
        if not (reparto._carpeta() / "memory.high").exists():
            pytest.skip("sin el control de memoria delegado")
        assert procesos.limitar(unidad, alto_mb=512, hilos=2)
        assert (reparto._mb("memory.high"), reparto._hilos_puestos()) == (512, 2)
        assert procesos.limitar(unidad, hilos=0) and reparto._hilos_puestos() is None
        assert reparto._mb("memory.high") == 512
    finally:
        p.kill()
        p.wait()
        subprocess.run(["systemctl", "--user", "stop", unidad], check=False, capture_output=True)
        subprocess.run(["systemctl", "--user", "revert", unidad], check=False, capture_output=True)


# ── La prioridad de cada equipo ──────────────────────────────────────────────

_A, _B = ("aaaaaaaa-0000-4000-8000-aaaaaaaaaaaa", "bbbbbbbb-0000-4000-8000-bbbbbbbbbbbb")


@pytest.fixture
def pesos(con, tmp_path, monkeypatch):
    """Dos sesiones, cada una en su grupo; sólo la primera tiene equipo."""
    puestos: dict[str, int] = {}

    def limitar(unidad, *, alto_mb=None, hilos=None, peso=None, timeout=5):
        if limitar.falla:
            return False
        puestos[unidad] = peso
        (tmp_path / unidad / "cpu.weight").write_text(str(peso))
        return True

    limitar.falla = False
    for n in ("1", "2"):
        (tmp_path / f"claude-techo-{n}.scope").mkdir()
    monkeypatch.setattr(procesos, "limitar", limitar)
    monkeypatch.setattr(reparto, "puede_hilos", lambda: True)
    monkeypatch.setattr(reparto, "_techo", lambda pid: (f"claude-techo-{pid}.scope", tmp_path / f"claude-techo-{pid}.scope"))
    monkeypatch.setattr(reparto, "_espera_peso", {"hasta": 0.0, "fallos": 0})
    monkeypatch.setattr(recursos, "sesiones", lambda: {_A: {"pid": 1, "viva": True}, _B: {"pid": 2, "viva": True}})

    def prioridad(cual):
        con.execute("DELETE FROM equipo_sesion")
        con.execute("DELETE FROM equipo")
        if cual:
            con.execute("INSERT INTO equipo (id, nombre, icono, color, prioridad, orden) VALUES ('e','E','rayo',0,?,0)", (cual,))
            con.execute("INSERT INTO equipo_sesion (sesion, equipo_id, lider, rol, nombre) VALUES (?,'e',1,'','')", (_A,))

    limitar.puestos, limitar.prioridad = puestos, prioridad
    return limitar


def test_la_prioridad_del_equipo_es_su_parte_del_procesador(con, pesos):
    pesos.prioridad(3)
    assert reparto.pesar(con) == 1 and pesos.puestos == {"claude-techo-1.scope": 300}
    assert reparto.pesar(con) == 0, "si ya está, no se llama a systemd"
    pesos.prioridad(1)
    reparto.pesar(con)
    assert pesos.puestos["claude-techo-1.scope"] == 30


def test_al_salir_del_equipo_vuelve_a_lo_de_siempre(con, pesos):
    pesos.prioridad(3)
    reparto.pesar(con)
    pesos.prioridad(None)
    assert reparto.pesar(con) == 1 and pesos.puestos["claude-techo-1.scope"] == 100


def test_si_systemd_no_contesta_no_se_insiste_en_cada_latido(con, pesos):
    pesos.prioridad(3)
    pesos.falla = True
    with pytest.raises(OSError):
        reparto.pesar(con)
    assert reparto.pesar(con) == 0


def test_una_maquina_sin_ese_control_cuenta_como_fallo(con, pesos, monkeypatch):
    """systemd dice que sí y no cambia nada: se repetía en cada latido."""
    monkeypatch.setattr(procesos, "limitar", lambda *a, **k: True)
    pesos.prioridad(3)
    with pytest.raises(OSError):
        reparto.pesar(con)
    assert reparto.pesar(con) == 0


def test_que_falle_el_procesador_no_deja_sin_reponer_la_ram(con, grupo, monkeypatch):
    monkeypatch.setattr(reparto, "_espera_peso", {"hasta": time.monotonic() + 600, "fallos": 5})
    reparto.poner(con, ram_mb=32 * GB, hilos=None)
    grupo.escribe("memory.high", str(36 * GB * 1024**2))
    assert reparto.cumplir(con) is True


def test_si_solo_entra_la_mitad_se_devuelve(con, grupo, monkeypatch):
    """Sin control de procesador, systemd acepta y los hilos no cambian."""
    de_verdad = procesos.limitar
    monkeypatch.setattr(procesos, "limitar", lambda u, **k: de_verdad(u, alto_mb=k.get("alto_mb")))
    with pytest.raises(reparto.NoSePuede, match="como estaba"):
        reparto.poner(con, ram_mb=20 * GB, hilos=16)
    assert reparto._mb("memory.high") == 36 * GB and reparto.estado(con)["ram_mb"] is None


# ── La que se abrió sin el lanzador (C-0617, 540) ────────────────────────────

DE_TMUX = "/user.slice/user-{u}.slice/user@{u}.service/app.slice/app-tmux.slice/tmux-spawn-1.scope"


@pytest.fixture
def sueltas(con, tmp_path, monkeypatch):
    """`pon(…)` abre una sesión, que es un proceso de verdad en un grupo de mentira."""
    grupos: dict[int, str] = {}
    vivas: dict[str, dict] = {}
    procesos_, movidos = [], []
    (tmp_path / "grupo").mkdir()
    (tmp_path / "grupo" / "memory.max").write_text(str(40 * GB * 1024**2))      # el máximo de su lanzador
    monkeypatch.setattr(reparto, "_sigue_al_salir", lambda: True)
    monkeypatch.setattr(reparto, "_carpeta", lambda: tmp_path / "grupo")
    monkeypatch.setattr(reparto, "_espera_grupo", {"hasta": 0.0, "fallos": 0})
    monkeypatch.setattr(reparto, "_cgroup", lambda p: grupos.get(p, "").format(u=os.getuid()))
    monkeypatch.setattr(recursos, "sesiones", lambda: vivas)
    monkeypatch.setattr(procesos, "hijos", lambda p: [])
    monkeypatch.setattr(procesos, "puede_desasir", lambda: True)

    class Sueltas:
        falla = False

        def pon(self, nombre, grupo=DE_TMUX, entrada="cli", carpeta="/", **entorno):
            p = subprocess.Popen(["sleep", "60"], env=entorno)
            procesos_.append(p)
            grupos[p.pid] = grupo
            vivas[nombre] = {"pid": p.pid, "viva": True, "arranque": procesos.huella(p.pid)["arranque"], "entrada": entrada, "carpeta": carpeta}
            return p

        def movidos(self):
            return [m[0] for m in movidos]

    x = Sueltas()
    x.grupos, x.vivas, x.carpeta = grupos, vivas, tmp_path / "grupo"

    def agrupar(unidad, grupo, pids, **_k):
        movidos.append((pids, unidad, grupo))
        if x.falla is True or x.falla in pids:
            return False
        for p in pids:
            grupos[p] = f"/user.slice/{grupo}/{unidad}"
        return True
    monkeypatch.setattr(procesos, "agrupar", agrupar)
    yield x
    for p in procesos_:
        p.kill()
        p.wait()


def test_la_que_se_abrio_sin_el_lanzador_entra_una_vez(con, sueltas):
    a = sueltas.pon("a")
    assert reparto.recoger(con) == 1 and sueltas.movidos() == [[a.pid]]
    assert reparto.recoger(con) == 0 and len(sueltas.movidos()) == 1


@pytest.mark.parametrize("como", [
    {"grupo": "/user.slice/user-{u}.slice/user@{u}.service/claude.slice/claude-techo-9.scope"},
    {"grupo": "/user.slice/user-{u}.slice/user@{u}.service/app.slice/claude-techo-9.scope"},
    {"grupo": "/user.slice/user-{u}.slice/user@{u}.service/app.slice/hub-secretario.service"},
    {"grupo": "/system.slice/otro.scope"},
    {"entrada": "sdk-cli"},
    {"CLAUDE_SIN_TECHO": "1"}, {"CLAUDE_SIN_SLICE": "1"},
])
def test_no_se_mete_a_quien_ya_tiene_su_sitio_ni_a_quien_el_dejo_fuera(con, sueltas, como):
    sueltas.pon("a", **como)
    assert reparto.recoger(con) == 0 and sueltas.movidos() == []


def test_los_agentes_del_hub_no_entran(con, sueltas):
    sueltas.pon("a", carpeta=str(config.HUB_HOME / "orquestador"))
    assert reparto.recoger(con) == 0 and sueltas.movidos() == []


def test_sin_grupo_no_se_le_pone_limite_a_nadie_salvo_que_el_ya_decidiera_uno(con, sueltas):
    (sueltas.carpeta / "memory.max").write_text("max")
    sueltas.pon("b")
    assert reparto.recoger(con) == 0, "un grupo que no limita nada: crearlo se quedó a medias (547)"
    shutil.rmtree(sueltas.carpeta)
    sueltas.pon("a")
    assert reparto.recoger(con) == 0 and sueltas.movidos() == []
    con.execute("INSERT INTO reparto (ambito, ram_mb) VALUES ('todo', 20480)")
    assert reparto.recoger(con) == 2


def test_se_lleva_lo_que_abrio_pero_no_lo_que_tiene_grupo_propio(con, sueltas, monkeypatch):
    a = sueltas.pon("a")
    arbol = {a.pid: [101, 102], 101: [103]}
    monkeypatch.setattr(procesos, "hijos", lambda p: arbol.get(p, []))
    sueltas.grupos.update({101: DE_TMUX, 103: DE_TMUX, 102: "/user.slice/run-r1.scope"})
    reparto.recoger(con)
    assert sorted(sueltas.movidos()[0]) == sorted([a.pid, 101, 103])


def test_si_systemd_no_quiere_no_se_le_insiste_en_cada_latido(con, sueltas):
    a, b = sueltas.pon("a"), sueltas.pon("b")
    sueltas.falla = a.pid
    with pytest.raises(OSError):
        reparto.recoger(con)
    assert sueltas.movidos() == [[a.pid], [a.pid], [b.pid]], "que una no pueda no deja fuera a la otra"
    assert reparto.recoger(con) == 0 and len(sueltas.movidos()) == 3


def test_desde_una_pestana_de_wsl_sin_tmux_tambien_entra(con, sueltas):
    sueltas.pon("a", grupo="/init.scope")
    assert reparto.recoger(con) == 1


def test_un_hijo_que_acaba_a_mitad_no_la_deja_fuera(con, sueltas, monkeypatch):
    sueltas.pon("a")
    hace, veces = procesos.agrupar, []
    monkeypatch.setattr(procesos, "agrupar", lambda *a, **k: bool(veces.append(1)) if not veces else hace(*a, **k))
    assert reparto.recoger(con) == 1


def test_el_latido_las_recoge_antes_de_poner_el_tope_y_un_fallo_no_lo_para(con, monkeypatch, capsys):
    hechos = []
    for modulo, nombre in ((snapshotter.salud, "latir"), (snapshotter, "un_ciclo"), (snapshotter, "ciclo_mensajes"), (snapshotter.orquestador, "bombear")):
        monkeypatch.setattr(modulo, nombre, lambda *_a, **_k: None)

    def recoger(_c):
        hechos.append("recoger")
        raise OSError("colgado")
    monkeypatch.setattr(snapshotter.reparto, "recoger", recoger)
    monkeypatch.setattr(snapshotter.reparto, "cumplir", lambda _c: hechos.append("cumplir"))
    snapshotter.vuelta(con, 1)
    assert hechos == ["recoger", "cumplir"] and "grupo de Claude: colgado" in capsys.readouterr().out


def test_la_que_se_cerro_mientras_tanto_no_es_un_fallo(con, sueltas, monkeypatch):
    a, b = sueltas.pon("a"), sueltas.pon("b")
    hace = procesos.agrupar

    def agrupar(unidad, grupo, pids, **k):
        if a.pid in pids:
            a.kill()
            a.wait()
            return False
        return hace(unidad, grupo, pids, **k)
    monkeypatch.setattr(procesos, "agrupar", agrupar)
    assert reparto.recoger(con) == 1 and sueltas.movidos() == [[b.pid]]


@pytest.fixture
def pruebas(sueltas):
    """`lanza(…)` hace un grupo suelto con un proceso de verdad dentro."""
    hechos = []

    def lanza(*, entorno, cual="run-u1.scope", orden=("sleep", "60"), **topes):
        p = subprocess.Popen(orden, env=entorno)
        hechos.append(p)
        d = sueltas.carpeta.parent / "app.slice" / cual
        d.mkdir(parents=True, exist_ok=True)
        with open(d / "cgroup.procs", "a", encoding="ascii") as f:
            f.write(f"{p.pid}\n")
        for a in ("memory.max", "memory.high", "memory.swap.max"):
            (d / a).write_text(topes.get(a.replace(".", "_"), "max"), encoding="ascii")
        time.sleep(0.05)        # que ya sea él, y no la copia de esta prueba
        return p
    yield lanza
    for p in hechos:
        p.kill()
        p.wait()


DENTRO = "/user.slice/user-{u}.slice/user@{u}.service/claude.slice/claude-techo-9.scope"


def test_lo_que_lanza_en_un_grupo_suelto_entra_con_los_topes_que_llevaba(con, sueltas, pruebas, monkeypatch):
    sueltas.pon(_A, grupo=DENTRO)
    a = pruebas(entorno={"CLAUDE_CODE_SESSION_ID": _A}, memory_max="3221225472")
    b = pruebas(entorno={"SIN": "dueño"}, memory_max="3221225472")       # el hijo de un navegador, que borra su entorno
    con_que, hace = [], procesos.agrupar
    monkeypatch.setattr(procesos, "agrupar", lambda *x, **k: bool(con_que.append(k.get("topes"))) or hace(*x, **k))
    assert reparto.recoger(con) == 1 and sueltas.movidos() == [[a.pid, b.pid]]
    assert con_que == [{"MemoryMax": 3221225472, "CPUWeight": 30}]
    assert f"/claude.slice/claude-suelto-{a.pid}.scope" in reparto._cgroup(a.pid)


@pytest.mark.parametrize("como", [
    {"entorno": {"OTRO": "1"}}, {"entorno": {"CLAUDE_CODE_SESSION_ID": _B}}, {"entorno": {"CLAUDE_CODE_SESSION_ID": _A, "CLAUDE_SIN_TECHO": "1"}},
    {"entorno": {"CLAUDE_CODE_SESSION_ID": _A}, "cual": "mi-servidor.scope"},
])
def test_un_grupo_suelto_que_no_es_de_una_sesion_suya_se_queda(con, sueltas, pruebas, como):
    sueltas.pon(_A, grupo=DENTRO)
    pruebas(**como)
    assert reparto.recoger(con) == 0 and sueltas.movidos() == []


def test_un_tmux_abierto_por_una_sesion_no_se_mueve(con, sueltas, pruebas, tmp_path):
    sueltas.pon(_A, grupo=DENTRO)
    (tmp_path / "tmux").symlink_to("/usr/bin/sleep")
    pruebas(entorno={"CLAUDE_CODE_SESSION_ID": _A}, orden=(str(tmp_path / "tmux"), "60"))
    assert reparto.recoger(con) == 0 and sueltas.movidos() == []


@pytest.mark.parametrize("unidad, grupo", [("hub-web.service", "claude.slice"), ("claude-techo-1.scope", "user.slice"), ("claude-techo-x.scope", "claude.slice")])
def test_no_se_junta_nada_en_otro_sitio(unidad, grupo):
    with pytest.raises(ValueError):
        AGRUPAR(unidad, grupo, [os.getpid()])


def test_con_systemd_de_verdad_se_mueve_en_marcha_con_su_hijo(con, monkeypatch):
    """En un grupo propio, con procesos de la prueba: nunca con una sesión de quien prueba."""
    if not procesos.puede_desasir():
        pytest.skip("sin systemd de usuario")
    grupo = f"hubprueba{os.getpid()}.slice"
    monkeypatch.setattr(procesos, "_AGRUPABLE", (re.compile(r"claude-techo-\d+\.scope"), re.compile(re.escape(grupo))))
    monkeypatch.setattr(procesos, "agrupar", AGRUPAR)
    monkeypatch.setattr(reparto, "GRUPO", grupo)
    monkeypatch.setattr(reparto, "_espera_grupo", {"hasta": 0.0, "fallos": 0})
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    p = subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", "--collect", "bash", "-c", "sleep 61 & systemd-run --user --scope --quiet --collect sleep 62 & echo ya; wait"],
                         env=entorno, stdout=subprocess.PIPE, text=True)
    try:
        assert p.stdout.readline() == "ya\n"
        fin = time.monotonic() + 10

        def aparte():
            return [h for h in procesos.hijos(p.pid) or [] if reparto._cgroup(h) != reparto._cgroup(p.pid)]
        while not aparte() and time.monotonic() < fin:
            time.sleep(0.05)
        otro = aparte()[0]
        monkeypatch.setattr(recursos, "sesiones", lambda: {"a": {"pid": p.pid, "viva": True, "arranque": procesos.huella(p.pid)["arranque"], "entrada": "cli", "carpeta": "/"}})
        con.execute("INSERT INTO reparto (ambito, ram_mb) VALUES ('todo', 20480)")
        assert reparto.recoger(con) == 1 and p.poll() is None
        dentro = [h for h in procesos.hijos(p.pid) if f"/{grupo}/" in reparto._cgroup(h)]
        assert f"/{grupo}/claude-techo-{p.pid}.scope" in reparto._cgroup(p.pid) and dentro and otro not in dentro
        assert reparto.recoger(con) == 0
    finally:
        for h in procesos.hijos(p.pid) or []:
            os.kill(h, 9)
        p.kill()
        p.wait()
        p.stdout.close()
        subprocess.run(["systemctl", "--user", "stop", grupo], check=False, capture_output=True)


def test_con_systemd_de_verdad_lo_suelto_se_mueve_en_marcha_y_conserva_su_tope(con, monkeypatch):
    if not procesos.puede_desasir():
        pytest.skip("sin systemd de usuario")
    grupo = f"hubprueba{os.getpid()}s.slice"
    monkeypatch.setattr(procesos, "_AGRUPABLE", (re.compile(r"claude-suelto-\d+\.scope"), re.compile(re.escape(grupo))))
    monkeypatch.setattr(procesos, "agrupar", AGRUPAR)
    monkeypatch.setattr(reparto, "GRUPO", grupo)
    unidad = f"run-hubprueba{os.getpid()}.scope"
    p = subprocess.Popen(["systemd-run", "--user", "--scope", "--quiet", "--collect", f"--unit={unidad}", "-p", "MemoryMax=300M", "sleep", "60"], env={**os.environ, "CLAUDE_CODE_SESSION_ID": _A})
    try:
        base = reparto._carpeta().parent
        carpeta, fin = base / "app.slice" / unidad, time.monotonic() + 10
        while not (carpeta / "memory.max").exists() and time.monotonic() < fin:
            time.sleep(0.05)
        if not (carpeta / "memory.max").exists():
            pytest.skip("sin el control de memoria delegado")
        de_verdad = reparto._cgroup
        monkeypatch.setattr(reparto, "_cgroup", lambda x: f"/{grupo}/x" if x == 1 else de_verdad(x))
        monkeypatch.setattr(type(base), "glob", lambda *_a: [carpeta])      # sólo lo de esta prueba
        # Como en marcha: un latido tras otro. Con la máquina cargada el proceso puede no
        # haber entrado aún en su grupo, o systemd tardar más de lo que se le espera, y
        # entonces se mueve igual pero ese latido no lo cuenta (medido el 31-dic).
        while f"/{grupo}/" not in de_verdad(p.pid) and time.monotonic() < fin:
            reparto._meter_sueltos({_A: {"pid": 1, "viva": True, "entrada": "cli", "carpeta": "/"}})
            time.sleep(0.05)
        assert p.poll() is None
        assert f"/{grupo}/claude-suelto-{p.pid}.scope" in de_verdad(p.pid)
        assert (base / grupo / f"claude-suelto-{p.pid}.scope" / "memory.max").read_text().strip() == str(300 * 1024**2)
    finally:
        p.kill()
        p.wait()
        subprocess.run(["systemctl", "--user", "stop", grupo], check=False, capture_output=True)
