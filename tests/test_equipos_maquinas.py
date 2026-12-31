"""Lo mismo en máquinas distintas (C-0641, decisión 547): la que ya lo usa, con su
lanzador y Windows medido, no nota nada; y en las demás la cifra es verdad.

`systemctl` y `busctl` son de mentira y van delante en el PATH: lo que se les pide
aparece en los archivos de un grupo de mentira. Nada de esto toca la máquina."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from hub import ajustes_claude, cupo, db, juego, maquina, procesos, recursos, reparto, vigilancia
from hub.ganchos import cupo as gancho

AGRUPAR, LIMITAR, ABRIR = procesos.agrupar, procesos.limitar, procesos.abrir_grupo      # conftest las apaga

GB = 1024
A, B, C = (f"{x * 8}-0000-4000-8000-{x * 12}" for x in "abc")

FALSO = r'''#!%s -IS
import os, sys
g, orden = os.environ["FALSO_GRUPO"], sys.argv[1:]
with open(os.environ["FALSO_DIARIO"], "a") as f:
    f.write(" ".join([os.path.basename(sys.argv[0]), *orden]) + "\n")
if os.path.exists(os.environ["FALSO_DIARIO"] + ".falla") or "set-property" in orden and os.path.exists(os.environ["FALSO_DIARIO"] + ".no-pone"):
    sys.exit(1)
sin_cpu = os.path.exists(os.environ["FALSO_DIARIO"] + ".sin-cpu")
def pon(n, t):
    with open(os.path.join(g, n), "w") as f:
        f.write(t)
if "start" in orden and not os.path.isdir(g):
    os.mkdir(g)
    for n, t in (("memory.max", "max"), ("memory.high", "max"), ("cpu.max", "max 100000"), ("memory.stat", "anon 0\nshmem 0")):
        if n != "cpu.max" or not sin_cpu:
            pon(n, t)
if "set-property" in orden:
    for x in orden:
        k, _, v = x.partition("=")
        if k == "MemoryHigh":
            pon("memory.high", "max" if v == "infinity" else str(int(v[:-1]) * 1024**2))
        if k == "CPUQuota" and not sin_cpu:
            pon("cpu.max", f"{int(v[:-1]) * 1000} 100000" if v else "max 100000")
''' % sys.executable


class Maquina:
    def __init__(self, con, tmp_path, monkeypatch):
        self.con, self.mp, self.raiz = con, monkeypatch, tmp_path
        self.grupo, self.diario = tmp_path / "usuario" / "claude.slice", tmp_path / "diario"
        self.grupo.parent.mkdir()
        (self.grupo.parent / "cgroup.controllers").write_text("cpu memory pids\n")
        bin_ = tmp_path / "bin"
        bin_.mkdir()
        for n in ("systemctl", "busctl"):
            (bin_ / n).write_text(FALSO)
            (bin_ / n).chmod(0o755)
        monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("FALSO_GRUPO", str(self.grupo))
        monkeypatch.setenv("FALSO_DIARIO", str(self.diario))
        monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
        monkeypatch.setattr(procesos, "limitar", LIMITAR)
        monkeypatch.setattr(procesos, "agrupar", AGRUPAR)
        monkeypatch.setattr(procesos, "abrir_grupo", ABRIR)
        monkeypatch.setattr(procesos, "_puede", True)
        monkeypatch.setattr(reparto, "_carpeta", lambda: self.grupo)
        for e in ("_espera", "_espera_peso", "_espera_grupo"):
            monkeypatch.setattr(reparto, e, {"hasta": 0.0, "fallos": 0})
        monkeypatch.setattr(os, "cpu_count", lambda: 24)
        monkeypatch.setattr(reparto, "_sigue_al_salir", lambda: True)
        self.sesiones: dict[str, dict] = {}
        self.mb: dict[str, int] = {}
        monkeypatch.setattr(recursos, "sesiones", lambda: self.sesiones)
        monkeypatch.setattr(recursos, "de_sesiones", lambda n: {s: {"nombre": s[:1], "carpeta": "/", "mb": mb, "cosas": []} for s, mb in self.mb.items()})
        monkeypatch.setattr(recursos, "repasar_marcas", lambda con, pasar=False: None)
        vigilancia._pc.update(medido=None, malas=0, cerro=None, techo=None, crece=None)
        for d in (vigilancia._nivel, vigilancia._seguidas, vigilancia._sordos, vigilancia._negadas, vigilancia._cerradas):
            d.clear()

    def memoria(self, total, disponible):
        """`/proc/meminfo`, en GB, para el hub y para el hook."""
        self.mp.setattr(maquina, "_meminfo", lambda: {"MemTotal": float(total), "MemAvailable": float(disponible)})
        self.mp.setattr(reparto, "total_mb", lambda: round(total * GB))
        texto = f"MemTotal: {round(total * GB * GB)} kB\nMemFree: 1 kB\nMemAvailable: {round(disponible * GB * GB)} kB\n"
        self.mp.setattr(gancho, "open", lambda r, *a, **k: io.StringIO(texto) if r == "/proc/meminfo" else open(r, *a, **k), raising=False)
        return self

    def es_wsl(self, si):
        self.mp.setattr(os, "uname", lambda: os.uname_result(("Linux", "x", "6.18.33.2-microsoft-standard-WSL2" if si else "6.8.0-generic", "", "x86_64")))
        return self

    def windows(self, total, libre, vm, hace=0):
        cuando = datetime.fromtimestamp(time.time() - hace, timezone.utc).isoformat()
        for k, v in (("ram_total", total), ("ram_libre", libre), ("ram_vm", vm)):
            self.con.execute("INSERT OR REPLACE INTO maquina (clave, valor, unidad, medido_en) VALUES (?,?,'MB',?)", (f"win.{k}", round(v * GB), cuando))
        return self

    def lanzador(self, maximo=40948, alto=36853, usa=5):
        self.grupo.mkdir()
        for n, t in (("memory.max", str(maximo * GB**2)), ("memory.high", str(alto * GB**2)), ("cpu.max", "max 100000"), ("memory.stat", f"anon {usa * GB**3}\nshmem 0")):
            (self.grupo / n).write_text(t)
        return self

    def abre(self, sesion, mb=300, estado="busy"):
        self.sesiones[sesion] = {"pid": 2**22 + len(self.sesiones), "viva": True, "estado": estado, "carpeta": "/", "arranque": "1", "entrada": "cli", "nombre": sesion[:1]}
        self.mb[sesion] = mb
        return self

    def dice(self):
        vigilancia.vuelta(self.con)
        return json.loads(vigilancia.archivo().read_text())

    def sin_systemd(self):
        (self.grupo.parent / "cgroup.controllers").unlink()
        self.mp.setattr(procesos, "_puede", False)
        return self

    def sin_cpu(self):
        """Ubuntu 22.04: a su usuario sólo le deja la memoria, y systemd acepta lo demás sin hacerlo."""
        (self.grupo.parent / "cgroup.controllers").write_text("memory pids\n")
        (self.raiz / "diario.sin-cpu").touch()
        return self

    def falla(self, si=True, que="falla"):
        (self.raiz / f"diario.{que}").touch() if si else (self.raiz / f"diario.{que}").unlink()

    def pedido(self):
        return self.diario.read_text().splitlines() if self.diario.exists() else []


@pytest.fixture
def pc(con, tmp_path, monkeypatch):
    return Maquina(con, tmp_path, monkeypatch)


# ── La que ya lo usa: con lanzador, WSL medido y 48 GB. 🔴 Aquí nada cambia ───


@pytest.fixture
def dueno(pc):
    pc.memoria(47, 38).es_wsl(True).windows(63, 21, 14).lanzador()
    return pc.abre(A, 2 * GB).abre(B, 1 * GB)


def test_con_lanzador_el_tope_va_de_4_a_39_y_quitarlo_deja_lo_del_lanzador(con, dueno):
    e = reparto.estado(con)
    assert {k: e[k] for k in ("ram_mb", "hilos", "disponible", "usa_mb", "maximo_mb", "maximo_hilos", "minimo_mb")} == {
        "ram_mb": None, "hilos": None, "disponible": True, "usa_mb": 5 * GB, "maximo_mb": 40948, "maximo_hilos": 24, "minimo_mb": 4096}
    with pytest.raises(reparto.NoSePuede, match="La RAM va de 4 a 39 GB."):
        reparto.poner(con, ram_mb=3 * GB, hilos=None)
    assert dueno.pedido() == []
    reparto.poner(con, ram_mb=32 * GB, hilos=16)
    assert dueno.pedido() == ["systemctl --user set-property --runtime claude.slice MemoryHigh=32768M CPUQuota=1600%"]
    assert reparto.estado(con)["puesto"] and reparto.para_claude_mb(con) == 32 * GB
    reparto.poner(con, ram_mb=None, hilos=24)
    assert dueno.pedido()[1:] == ["systemctl --user set-property --runtime claude.slice MemoryHigh=36853M CPUQuota="]


def test_con_lanzador_lo_que_se_le_dice_a_cada_una_es_lo_de_siempre(con, dueno):
    reparto.poner(con, ram_mb=32 * GB, hilos=None)
    reparto.poner_vigilancia(con, "cerrar")
    d = dueno.dice()
    assert reparto.cabe_mb(con, 3 * GB) == 28 * GB
    assert (d["mb"], d["sesiones"][A]["mb"], d["sesiones"][B]["parte"]) == (9 * GB, 14 * GB, "Memoria: ahora te tocan 14 GB.")
    assert d["frase"] == ("Memoria: el hub de tu usuario reparte la de la máquina entre las sesiones que están trabajando, según su prioridad. Cuenta lo que abras y lo de tus subagentes; "
                          "el hub lo mide cada 20 segundos y te avisa al 80 %; si la pasas y sobra memoria, no pasa nada; si falta para las demás, cierra lo que más ocupe de la que más se haya pasado de su parte. "
                          "Nunca te cierra a ti, y te dice qué cerró y por qué. Planea con eso: pruebas por partes, lo pesado de uno en uno y los servidores cerrados al acabar. "
                          "Si algo tuyo termina solo, con «Terminated» o código 143, puede ser esto: no lo relances igual.")
    dueno.windows(63, 8, 14)
    assert dueno.dice()["sesiones"][A]["mb"] == 7 * GB, "Windows usa más: de 2 en 2 GB"
    dueno.windows(63, 0.5, 9.5)
    assert dueno.dice()["sesiones"][A]["mb"] == 1 * GB, "y nunca menos de 1"


def test_con_lanzador_el_freno_de_subagentes_pide_lo_mismo(con, dueno):
    cupo.publicar(con)
    pc = json.loads(cupo.archivo().read_text())["pc"]
    assert gancho.libre_mb() == (38 * GB, 4812) and gancho.libre_mb(pc) == (26 * GB, 3000)
    dueno.memoria(47, 4.6)
    assert gancho.libre_mb() == (4710, 4812) and vigilancia._apurada(con) == "linux"
    dueno.memoria(47, 38).windows(63, 1.9, 9.05)
    assert vigilancia._apurada(con) == ""
    dueno.windows(63, 1.9, 9.06)
    assert vigilancia._apurada(con) == "windows", "menos de 2 GB en dos medidas"


def test_con_lanzador_jugar_deja_un_tercio_de_los_hilos_y_no_crea_nada(con, dueno):
    juego.poner(con, True)
    assert reparto.cumplir(con) and juego.estado(con)["puesto"]["hilos"] == 8 and juego.reserva_mb(con) == 10 * GB
    assert dueno.pedido() == ["systemctl --user set-property --runtime claude.slice CPUQuota=800%"]
    juego.poner(con, False)
    assert reparto.cumplir(con) and dueno.pedido()[1:] == ["systemctl --user set-property --runtime claude.slice CPUQuota="]


def test_con_wsl_sin_medir_y_lanzador_se_reparte_lo_de_antes(con, pc):
    pc.memoria(47, 10).es_wsl(True).lanzador(alto=32 * GB).abre(A)
    assert reparto.cabe_mb(con, 300) is None and pc.dice()["sesiones"][A]["mb"] == 32 * GB


def test_los_ajustes_que_ya_tiene_no_se_tocan(con, pc):
    """Las órdenes que hay en su `settings.json` siguen siendo las que el hub espera."""
    g, carpeta = ajustes_claude.CUPO, cupo.archivo().parent
    assert ajustes_claude._entradas("cupo")[-1] == ("PreToolUse", {"matcher": "Agent|Workflow", "hooks": [
        {"type": "command", "command": f"[ ! -r {g} ] || python3 -I -S {g} {carpeta}", "timeout": 5}]})


# ── Las demás: Linux sin Windows ni lanzador, con otros servicios ────────────


@pytest.mark.parametrize("total, falta", [(1.9, 389), (3.8, 778), (7.8, 1500), (15.6, 1597), (47, 4812)])
def test_lo_libre_que_se_pide_escala_con_la_maquina(total, falta):
    assert gancho.hace_falta_mb(round(total * GB)) == falta


@pytest.mark.parametrize("total, libre, toca", [
    (1.9, 1.3, 1.0),        # recién puesta
    (1.9, 0.6, 0.5),        # con una base de datos al lado: antes decía «2 GB»
    (3.8, 1.4, 0.8),        # antes, 3
    (7.8, 6.5, 5.0),
    (7.8, 2.0, 0.7),        # antes, 6 o 7 aunque sólo quedaran 2
])
def test_en_un_linux_con_otros_servicios_no_se_promete_mas_de_lo_que_cabe(con, pc, total, libre, toca):
    pc.memoria(total, libre).es_wsl(False).abre(A, 300)
    d = pc.dice()
    assert d["sesiones"][A]["mb"] == round(toca * GB) and d["sesiones"][A]["mb"] <= libre * GB + 300
    assert f"te tocan {vigilancia._gb(d['sesiones'][A]['mb'])}." in d["sesiones"][A]["parte"]
    assert libre * GB > gancho.hace_falta_mb(round(total * GB)) and not vigilancia._apurada(con)


def test_entre_varias_se_divide_lo_que_cabe(con, pc):
    pc.memoria(7.8, 3.5).es_wsl(False).abre(A).abre(B).abre(C)
    d = pc.dice()["sesiones"]
    assert sum(x["mb"] for x in d.values()) <= 3.5 * GB + 900 - 1500 and {x["mb"] for x in d.values()} == {round(0.8 * GB)}


def test_baja_al_momento_y_solo_sube_en_otro_minuto(con, pc, monkeypatch):
    hoy = {"t": 1000.0}
    monkeypatch.setattr(vigilancia.time, "monotonic", lambda: hoy["t"])
    pc.memoria(7.8, 6.5).es_wsl(False)
    alto = vigilancia._para_repartir(con, 300)
    pc.memoria(7.8, 3)
    bajo = vigilancia._para_repartir(con, 300)
    assert bajo < alto
    pc.memoria(7.8, 7)          # con un margen, que con lo justo no se sube
    assert [vigilancia._para_repartir(con, 300) for _ in range(3)] == [bajo] * 3
    hoy["t"] += 59
    assert vigilancia._para_repartir(con, 300) == bajo, "un minuto entero, no el cambio de minuto"
    hoy["t"] += 1
    assert vigilancia._para_repartir(con, 300) == alto


@pytest.mark.parametrize("total, libre, ruido", [(7.8, 2.0, 150), (3.8, 1.5, 100), (1.9, 0.9, 80), (47, 20, 700)])
def test_con_lo_que_respiran_los_demas_servicios_la_cifra_no_baila(con, pc, monkeypatch, total, libre, ruido):
    import random
    hoy, azar = {"t": 0.0}, random.Random(7)
    monkeypatch.setattr(vigilancia, "time", SimpleNamespace(monotonic=lambda: hoy["t"], time=lambda: 1_800_000_000 + hoy["t"]))
    pc.es_wsl(False).abre(A, 300)
    dichas = []
    for _ in range(540):        # tres horas
        hoy["t"] += 20
        pc.memoria(total, libre + azar.uniform(-ruido, ruido) / GB)
        dichas.append(vigilancia._para_repartir(con, 300))
    cambios = sum(a != b for a, b in zip(dichas, dichas[1:]))
    assert cambios <= 4 and min(dichas[-100:]) > 0, cambios


def test_lo_que_esta_en_el_disco_no_cuenta_como_sitio(con, pc, monkeypatch):
    pc.memoria(7.8, 2.0).es_wsl(False).abre(A, 3300)
    monkeypatch.setattr(recursos, "de_sesiones", lambda n: {A: {"nombre": "a", "carpeta": "/", "mb": 3300, "swap": 3000, "cosas": []}})
    d = pc.dice()["sesiones"][A]
    assert d["mb"] == round(0.7 * GB) and d["nivel"] == 2 and "vas en 3,2 GB" in d["aviso"], "y sí cuenta como lo que usa"


@pytest.mark.parametrize("ociosas", [0, 2, 4, 5])
def test_las_que_estan_paradas_ocupan_aunque_sean_pequenas(con, pc, ociosas):
    """De verdad caben 0,8 GB. Con cuatro se decía 2,5."""
    pc.memoria(7.8, 2.0).es_wsl(False).abre(A, 300)
    for n in range(ociosas):
        pc.abre(f"{n:08d}-0000-4000-8000-000000000000", 450, "idle")
    d = pc.dice()["sesiones"]
    assert 0.5 * GB <= d[A]["mb"] <= 0.8 * GB + 1, d[A]["mb"] / GB
    assert all(d[s]["mb"] <= 0.8 * GB + 450 for s in d)


def test_que_otro_servicio_llene_la_maquina_no_cierra_nada_de_claude(con, pc, monkeypatch):
    """Encoger la parte avisa; para cerrar cuenta la entera (537)."""
    reparto.poner_vigilancia(con, "cerrar")
    monkeypatch.setattr(vigilancia, "_cerrar", lambda *a: pytest.fail("no se le puede cerrar nada"))
    pc.memoria(7.8, 0.5).es_wsl(False).abre(A, 2 * GB)
    for _ in range(4):
        d = pc.dice()
    assert vigilancia._apurada(con) == "linux" and d["sesiones"][A]["nivel"] == 2


def test_una_pc_pequena_con_wsl_no_oye_dos_gigas_donde_no_los_hay(con, pc):
    pc.memoria(3.8, 2.3).es_wsl(True).windows(7.8, 1.2, 2.5).abre(A, 300)
    assert reparto.cabe_mb(con, 300) == round(1.2 * GB + 2.5 * GB - 1.5 * GB) + 300 - GB
    assert pc.dice()["sesiones"][A]["mb"] <= 1.5 * GB
    cupo.publicar(con)
    libre, falta = gancho.libre_mb(json.loads(cupo.archivo().read_text())["pc"])
    assert libre >= falta and falta == round(7.8 * GB) // 5, "y un subagente arranca"


def test_en_una_maquina_pequena_llena_de_sesiones_no_se_cierra_a_quien_casi_no_ocupa(con, pc):
    pc.memoria(1.9, 0.5).es_wsl(False)
    vivas = {f"{n:08d}-0000-4000-8000-000000000000": {"viva": True, "estado": "busy", "carpeta": "/"} for n in range(6)}
    grupos, _ = vigilancia._repartir(con, vivas, dict.fromkeys(vivas, 250))
    assert {g["tope"] for g in grupos} == {vigilancia.PISO_MB} and all(g["limite"] < 512 for g in grupos)


# ── Lo que se añade a Claude Code: antes de escribir, que vaya a funcionar ───


@pytest.fixture
def casa(tmp_path, monkeypatch):
    """Una casa recién hecha: su `~/.claude`, y `claude` y `python3` donde se diga.
    El instalador corre dentro de `uv run`, que pone delante el `python3` del hub."""
    import shutil
    raiz = tmp_path / "casa"
    (raiz / ".claude").mkdir(parents=True)
    (raiz / "bin").mkdir()
    entorno = {"HOME": str(raiz), "HUB_HOME": str(raiz / "hub"), "PUENTE_HOME": str(raiz / "puente"), "PATH": f"{Path(sys.prefix) / 'bin'}{os.pathsep}{raiz / 'bin'}"}

    class Casa:
        ajustes = raiz / ".claude" / "settings.json"
        hub = raiz / "hub"

        def claude(self, version):
            (raiz / "bin" / "claude").write_text(f"#!{shutil.which('sh')}\necho '{version} (Claude Code)'\n")
            (raiz / "bin" / "claude").chmod(0o755)
            return self

        def python(self):
            (raiz / "bin" / "python3").symlink_to(os.path.realpath(sys.executable))
            return self

        def estrena(self):
            r = subprocess.run([sys.executable, "-P", "-m", "hub.ajustes_claude", "estrenar"], env=entorno, cwd=raiz, capture_output=True, text=True, timeout=60)
            assert "Traceback" not in r.stderr, r.stderr
            return r.returncode, r.stdout + r.stderr
    return Casa()


def test_estrenar_no_necesita_que_la_web_ya_haya_creado_sus_tablas(casa):
    """Al actualizar sin systemd, la base es la de la versión anterior."""
    casa.hub.mkdir()
    con = db.conectar(casa.hub / "hub.db")
    db.inicializar(con)
    for t in ("limite_semana", "reparto", "equipo_sesion", "equipo", "jugando", "cierre"):
        con.execute(f"DROP TABLE {t}")
    con.close()
    rc, dice = casa.claude("2.1.354").python().estrena()
    assert rc == 0 and dice.startswith("Añadido a tu Claude Code")


def test_con_la_base_rota_se_dice_en_una_frase_y_no_se_escribe(casa):
    casa.hub.mkdir()
    (casa.hub / "hub.db").write_text("esto no es una base " * 300)
    rc, dice = casa.claude("2.1.354").python().estrena()
    assert rc == 1 and dice.strip() and not casa.ajustes.exists()


def test_sin_ultimo_uso_ni_base_se_estrena_y_se_conserva_todo_lo_que_no_es_suyo(casa):
    ajeno = {"model": "opus", "permissions": {"deny": ["Bash(rm:*)"]}, "raro": {"é": [1, None]},
             "hooks": {"PostToolBatch": [{"hooks": [{"type": "command", "command": "suyo"}]}], "Stop": [{"matcher": "x", "hooks": []}]}}
    casa.ajustes.write_text(json.dumps(ajeno, ensure_ascii=False))
    rc, dice = casa.claude("2.1.354").python().estrena()
    assert rc == 0 and "si tu barra de estado lo apunta" in dice
    hoy = json.loads(casa.ajustes.read_text())
    ordenes = [h["command"] for gs in hoy["hooks"].values() for g in gs for h in g["hooks"]]
    assert ordenes.count("suyo") == 1 and sum("/hub/ganchos/" in o for o in ordenes) == 10
    for gs in hoy["hooks"].values():
        gs[:] = [g for g in gs if not any("/hub/ganchos/" in h["command"] for h in g["hooks"])]
    assert {**hoy, "hooks": {k: v for k, v in hoy["hooks"].items() if v}} == ajeno
    assert json.loads((casa.hub / "encendido" / "settings-antes-del-hub.json").read_text()) == ajeno
    assert casa.estrena() == (0, "")


def test_sin_settings_se_crea_solo_con_lo_del_hub(casa):
    assert casa.claude("2.1.183").python().estrena()[0] == 0
    assert set(json.loads(casa.ajustes.read_text())) == {"hooks"}


@pytest.mark.parametrize("version, python, dice", [
    ("2.1.354", False, "python3"),
    ("2.1.90", True, "es el 2.1.90 y hace falta el 2.1.183"),
    ("2.1.182", True, "hace falta el 2.1.183"),
    ("", True, "No se sabe qué Claude Code tienes"),
    (None, True, "No se sabe qué Claude Code tienes (no se encontró)"),
])
def test_si_no_iba_a_funcionar_no_se_escribe_nada_y_se_vuelve_a_intentar(casa, version, python, dice):
    casa.ajustes.write_text('{"model": "opus"}')
    if version is not None:
        casa.claude(version)
    if python:
        casa.python()
    rc, sale = casa.estrena()
    assert rc == 1 and dice in sale and sale.count("\n") == 1, sale
    assert casa.ajustes.read_text() == '{"model": "opus"}' and not (casa.hub / "encendido" / "estrenadas.json").exists()
    casa.claude("2.1.360")
    if python:
        assert casa.estrena()[0] == 0 and "ganchos" in casa.ajustes.read_text(), "al actualizar otra vez, sí"


def test_quien_lo_pulsa_puede_sin_saber_la_version_pero_no_con_una_vieja(con, tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.setattr(ajustes_claude, "_claude", lambda: (None, "no contestó en 3 s"))
    ajustes_claude.poner("ram")
    assert ajustes_claude.estado()["ram"]
    monkeypatch.setattr(ajustes_claude, "_claude", lambda: ((2, 1, 200), "2.1.200"))
    ajustes_claude.poner("equipos")
    with pytest.raises(ajustes_claude.NoSeEntiende, match="2.1.295"):
        ajustes_claude.poner("equipos", aplica=True)
    assert ajustes_claude.estado()["equipos"] == "observa"
    ajustes_claude.quitar()
    assert not ajustes_claude.estado()["ram"], "quitarlo no pide nada"


# ── Poner el primer tope sin lanzador ────────────────────────────────────────

DE_SSH = "/user.slice/user-{u}.slice/session-7.scope"


@pytest.mark.parametrize("wsl", [False, True])
@pytest.mark.parametrize("total, minimo, tope, dice", [(3.8, 1945, 3 * GB, "de 2 a 3 GB"), (7.8, 3993, 5 * GB, "de 4 a 7 GB")])
def test_sin_lanzador_el_primer_tope_crea_el_grupo_y_quitarlo_no_deja_nada(con, pc, total, minimo, tope, dice, wsl):
    pc.memoria(total, total - 0.5).es_wsl(wsl).abre(A, 300)
    e = reparto.estado(con)
    assert (e["disponible"], e["puede_crearse"], e["motivo"], e["minimo_mb"], e["usa_mb"]) == (False, True, "", minimo, 300)
    for mal in (900, 9 * GB):
        with pytest.raises(reparto.NoSePuede, match=dice):
            reparto.poner(con, ram_mb=mal, hilos=None)
    assert pc.pedido() == [] and not pc.grupo.exists(), "mirar y equivocarse no crea nada"
    reparto.poner(con, ram_mb=tope, hilos=None)
    assert pc.pedido() == ["systemctl --user start claude.slice", f"systemctl --user set-property --runtime claude.slice MemoryHigh={tope}M"]
    assert reparto.estado(con)["puesto"] and (pc.grupo / "memory.max").read_text() == "max", "nunca el que mata"
    assert f"tienen un tope de {vigilancia._gb(tope)}: al llegar, el sistema las frena" in pc.dice()["frase"]
    reparto.poner(con, ram_mb=None, hilos=None)
    assert (pc.grupo / "memory.high").read_text() == "max" and "las frena" not in pc.dice()["frase"]
    assert not any("stop" in x or "MemoryMax" in x for x in pc.pedido())


def test_en_una_de_2_gb_se_dice_por_que_no_hay_tope_de_ram_y_los_hilos_si(con, pc):
    pc.memoria(1.9, 1.4).es_wsl(False)
    assert reparto.estado(con)["ram_no"].startswith("Esta máquina tiene 1,9 GB")
    with pytest.raises(reparto.NoSePuede, match="Claude no podría trabajar"):
        reparto.poner(con, ram_mb=GB, hilos=None)
    assert reparto.poner(con, ram_mb=None, hilos=4) == "" and reparto.estado(con)["puesto"]


def test_sin_control_del_procesador_se_ofrece_la_memoria_y_no_se_pierde(con, pc, web_):
    pc.sin_cpu().abre(A)
    e = reparto.estado(con)
    assert e["puede_crearse"] and not e["puede_hilos"]
    with pytest.raises(reparto.NoSePuede, match="no se pueden limitar los hilos"):
        reparto.poner(con, ram_mb=None, hilos=8)
    assert pc.pedido() == []
    r = web_.post("/api/agentes/reparto", json={"ram_mb": 20 * GB, "hilos": 8}).json()
    assert r["ok"] and r["nota"].startswith("Guardada la memoria. En este Linux no se pueden limitar los hilos")
    e = reparto.estado(con)
    assert (e["ram_mb"], e["hilos"], e["puesto"]) == (20 * GB, None, True)
    # Jugando: no se promete, no se pide, y no estorba para cambiar la memoria.
    r = web_.post("/api/juego", json={"si": True}).json()
    assert r["ok"] and "El procesador no se le puede limitar aquí" in r["nota"] and juego.estado(con)["puesto"]["hilos"] is None
    antes = pc.pedido()
    assert [reparto.cumplir(con) for _ in range(5)] == [False] * 5 and reparto.pesar(con) == 0 and pc.pedido() == antes
    assert reparto.poner(con, ram_mb=16 * GB, hilos=None) == "" and reparto.estado(con)["puesto"]
    assert web_.post("/api/juego", json={"si": False}).json() == {"ok": True, "nota": ""} and not juego.quitando(con)
    assert not any("CPU" in x for x in pc.pedido())


def test_si_crear_el_grupo_se_queda_a_medias_no_se_mueve_a_nadie(con, pc, monkeypatch):
    pc.memoria(7.8, 7).es_wsl(False).abre(A)
    pc.falla(que="no-pone")
    with pytest.raises(reparto.NoSePuede, match="como estaba"):
        reparto.poner(con, ram_mb=5 * GB, hilos=None)
    assert pc.grupo.is_dir() and reparto.estado(con)["ram_mb"] is None
    monkeypatch.setattr(reparto, "_suelta", lambda s: pytest.fail("no hay nada decidido"))
    assert reparto.recoger(con) == 0


def test_un_fallo_al_apuntar_no_deja_un_tope_escondido(con, pc, monkeypatch):
    pc.memoria(7.8, 7).es_wsl(False)

    def roto(*a):
        raise OSError("disco lleno")
    de_verdad = reparto._apuntar
    monkeypatch.setattr(reparto, "_apuntar", roto)
    with pytest.raises(OSError):
        reparto.poner(con, ram_mb=5 * GB, hilos=None)
    assert (pc.grupo / "memory.high").read_text() == "max"
    monkeypatch.setattr(reparto, "_apuntar", de_verdad)
    reparto.poner(con, ram_mb=5 * GB, hilos=None)
    monkeypatch.setattr(reparto, "_apuntar", roto)
    with pytest.raises(OSError):
        reparto.poner(con, ram_mb=None, hilos=None)
    assert reparto.estado(con)["ram_mb"] == 5 * GB, "sigue apuntado: se ve, y el latido lo repone"
    assert reparto.cumplir(con) and reparto.estado(con)["puesto"]


def test_soltar_devuelve_todo_lo_que_puso_el_hub_y_con_lanzador_lo_suyo(con, pc, capsys):
    pc.memoria(47, 38).es_wsl(True).windows(63, 21, 14).lanzador()
    reparto.poner(con, ram_mb=20 * GB, hilos=16)
    juego.poner(con, True)
    reparto.cumplir(con)
    assert reparto.main(["soltar"]) == 0 and "No había" in capsys.readouterr().out, "sin base no se crea una"
    assert reparto.soltar(con) and not reparto.soltar(con)
    assert reparto._mb("memory.high") == 36853 and (pc.grupo / "cpu.max").read_text() == "max 100000"
    assert reparto._decidido(con) == {"ram_mb": None, "hilos": None} and juego._fila(con) is None


def test_sin_lanzador_soltar_por_la_orden_no_deja_nada(con, pc, capsys):
    from hub import config
    pc.memoria(7.8, 7).es_wsl(False)
    otra = db.abrir()
    reparto.poner(otra, ram_mb=5 * GB, hilos=8)
    assert reparto.main(["soltar"]) == 0 and "Quitado el tope" in capsys.readouterr().out and config.DB_PATH.exists()
    assert (pc.grupo / "memory.high").read_text() == "max" and (pc.grupo / "cpu.max").read_text() == "max 100000"
    reparto.poner(otra, ram_mb=5 * GB, hilos=8)
    pc.falla()
    assert reparto.main(["soltar"]) == 1 and "al reiniciar la máquina" in capsys.readouterr().err
    otra.close()
    for x in config.DB_PATH.parent.glob("hub.db*"):
        x.unlink()
    config.DB_PATH.write_bytes(b"no es una base" * 700)
    assert reparto.main(["soltar"]) == 1 and "al reiniciar la máquina" in capsys.readouterr().err, "una base rota se dice y se sigue"


def test_a_una_de_ssh_no_se_la_mueve_si_se_cerraria_al_salir(con, pc, monkeypatch):
    pc.memoria(7.8, 7).es_wsl(False).abre(A)
    monkeypatch.setattr(reparto, "_cgroup", lambda p: DE_SSH.format(u=os.getuid()))
    monkeypatch.setattr(os, "stat", lambda r, *a, real=os.stat, **k: real("/proc/self" if str(r).startswith("/proc/41943") else r, *a, **k))
    assert reparto.estado(con)["por_ssh"] == 0
    monkeypatch.setattr(reparto, "_sigue_al_salir", lambda: False)
    assert not reparto._suelta(pc.sesiones[A]) and reparto.estado(con)["por_ssh"] == 1


def test_bajar_de_lo_que_usan_se_confirma_antes_de_crear_nada(con, pc):
    """El grupo recién creado marca cero: se suma lo que usa cada sesión."""
    pc.memoria(7.8, 2).es_wsl(False).abre(A, 3 * GB).abre(B, 2 * GB)
    with pytest.raises(reparto.Apretado, match="5,0 GB"):
        reparto.poner(con, ram_mb=4 * GB, hilos=None)
    assert pc.pedido() == []
    reparto.poner(con, ram_mb=4 * GB, hilos=None, aunque=True)
    with pytest.raises(reparto.Apretado, match="5,0 GB"):
        reparto.poner(con, ram_mb=4 * GB, hilos=8)
    medidas = {A: {"ram_mb": 100, "viva": True, "carpeta": "/"}, B: {"ram_mb": None, "viva": True, "carpeta": "/"}}
    assert reparto.estado(con, medidas)["usa_mb"] == 100


def test_si_el_sistema_no_quiere_no_queda_apuntado(con, pc):
    pc.memoria(7.8, 7).es_wsl(False)
    pc.falla()
    with pytest.raises(reparto.NoSePuede, match="como estaba"):
        reparto.poner(con, ram_mb=5 * GB, hilos=None)
    assert reparto.estado(con)["ram_mb"] is None and not reparto.recoger(con)
    pc.falla(False)
    reparto.poner(con, ram_mb=5 * GB, hilos=None)
    pc.falla()
    with pytest.raises(reparto.NoSePuede):
        reparto.poner(con, ram_mb=6 * GB, hilos=None)
    assert reparto.estado(con)["ram_mb"] == 5 * GB


def test_sin_systemd_de_usuario_se_dice_por_que_y_lo_demas_vale(con, pc):
    pc.memoria(3.8, 3).es_wsl(False).sin_systemd().abre(A, 300)
    e = reparto.estado(con)
    assert not e["puede_crearse"] and "systemd de usuario" in e["motivo"] and e["usa_mb"] is None
    with pytest.raises(reparto.NoSePuede, match="Aquí no se puede poner un tope"):
        reparto.poner(con, ram_mb=3 * GB, hilos=None)
    reparto.poner(con, ram_mb=None, hilos=None)
    assert reparto.estado(con)["ram_mb"] is None and pc.pedido() == [] and not pc.grupo.exists()
    assert reparto.recoger(con) == 0 and not reparto.cumplir(con) and reparto.pesar(con) == 0
    assert "te tocan" in pc.dice()["sesiones"][A]["parte"]


@pytest.mark.parametrize("donde", [DE_SSH, "/user.slice/user-{u}.slice/user@{u}.service/app.slice/app-tmux.slice/tmux-spawn-1.scope", "/init.scope"])
def test_las_abiertas_entran_con_el_primer_tope_y_antes_no_se_las_toca(con, pc, monkeypatch, donde):
    pc.memoria(7.8, 7).es_wsl(donde == "/init.scope")
    p = subprocess.Popen(["sleep", "60"], env={})
    try:
        pc.sesiones[A] = {"pid": p.pid, "viva": True, "estado": "busy", "carpeta": "/", "arranque": procesos.huella(p.pid)["arranque"], "entrada": "cli"}
        dentro = "/user.slice/x/claude.slice/claude-techo-1.scope"
        monkeypatch.setattr(reparto, "_cgroup", lambda q: dentro if any("StartTransientUnit" in x for x in pc.pedido()) else donde.format(u=os.getuid()))
        assert reparto.recoger(con) == 0 and pc.pedido() == []
        reparto.poner(con, ram_mb=5 * GB, hilos=None)
        assert reparto.recoger(con) == 1 and reparto.recoger(con) == 0
        assert f"claude-techo-{p.pid}.scope fail 4 PIDs au 1 {p.pid} Slice s claude.slice" in pc.pedido()[-1]
        # Tras reiniciar la máquina no hay grupo, y lo decidido lo vuelve a crear.
        import shutil
        shutil.rmtree(pc.grupo)
        pc.diario.unlink()
        assert reparto.recoger(con) == 1
    finally:
        p.kill()
        p.wait()


@pytest.mark.parametrize("grupo", ["app.slice", "user.slice", "hub-web.service", "claude.slice.d", "claude-techo-1.scope", ""])
def test_no_se_crea_otro_grupo(grupo):
    with pytest.raises(ValueError):
        ABRIR(grupo)


# ── «Voy a jugar» sin lanzador ───────────────────────────────────────────────


@pytest.fixture
def web_(con, pc, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient

    from hub import web
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(tmp_path / "hub.db"))
    pc.memoria(47, 38).es_wsl(True).windows(63, 21, 14)
    return TestClient(web.app)


def test_jugar_en_wsl_sin_lanzador_crea_el_grupo_y_al_acabar_lo_suelta(con, pc, web_):
    assert web_.post("/api/juego", json={"si": True}).json() == {"ok": True, "nota": ""}
    assert pc.pedido() == ["systemctl --user start claude.slice", "systemctl --user set-property --runtime claude.slice CPUQuota=800%"]
    assert juego.estado(con)["puesto"]["hilos"] == 8
    assert web_.post("/api/juego", json={"si": False}).json()["ok"]
    assert (pc.grupo / "cpu.max").read_text() == "max 100000" and (pc.grupo / "memory.high").read_text() == "max"


def test_jugar_sin_systemd_aparta_la_memoria_y_no_promete_hilos(con, pc, web_):
    pc.sin_systemd()
    r = web_.post("/api/juego", json={"si": True}).json()
    assert r["ok"] and "El procesador no se le puede limitar aquí" in r["nota"]
    assert juego.estado(con)["puesto"]["hilos"] is None and juego.reserva_mb(con) == 10 * GB and pc.pedido() == []
    assert web_.post("/api/juego", json={"si": False}).json() == {"ok": True, "nota": ""}
    assert juego.estado(con)["puesto"] is None and not juego.quitando(con)


def test_en_un_linux_sin_windows_jugar_no_crea_nada(con, pc, web_):
    con.execute("DELETE FROM maquina")
    assert not web_.post("/api/juego", json={"si": True}).json()["ok"] and pc.pedido() == []


def test_si_la_maquina_se_reinicia_jugando_las_sesiones_vuelven_a_entrar(con, pc, monkeypatch):
    pc.memoria(47, 38).es_wsl(True).windows(63, 21, 14).abre(A)
    juego.poner(con, True)
    vistas = []
    monkeypatch.setattr(reparto, "_suelta", lambda s: bool(vistas.append(s)))
    monkeypatch.setattr(procesos, "vivo", lambda h: True)
    reparto.recoger(con)
    assert vistas, "sin grupo, pero jugando: se miran"


@pytest.mark.parametrize("ruta, cuerpo", [("/api/equipos/cumplir", {"modo": "aplica"}), ("/api/semana", {"avisa": True}), ("/api/cupo", {"avisa": True}), ("/api/vigilancia", {"modo": "cerrar"})])
def test_preguntarle_la_version_a_claude_no_para_el_hub(con, pc, web_, monkeypatch, ruta, cuerpo):
    """Si `claude` se cuelga son tres segundos: fuera del bucle que atiende a todos."""
    import asyncio

    from hub import web
    donde = []

    def version():
        try:
            asyncio.get_running_loop()
            donde.append("bucle")
        except RuntimeError:
            donde.append("hilo")
        return (2, 1, 354), "2.1.354"
    monkeypatch.setattr(ajustes_claude, "_claude", version)
    monkeypatch.setattr(web, "_desde_casa", lambda r: True)
    r = web_.post(ruta, json=cuerpo).json()
    assert r["ok"] and donde == ["hilo"], (r, donde)


def test_en_un_systemd_que_no_conoce_oompolicy_se_mueve_igual(monkeypatch):
    """Ubuntu 22.04 (systemd 249), medido: «Cannot set property OOMPolicy» y no entraba nadie."""
    ordenes = []

    def corre(orden, **_k):
        ordenes.append(orden)
        no = "OOMPolicy" in orden
        return subprocess.CompletedProcess(orden, int(no), b"", b"Call failed: Cannot set property OOMPolicy, or unknown property." if no else b"")

    monkeypatch.setattr(procesos, "puede_desasir", lambda: True)
    monkeypatch.setattr(procesos.subprocess, "run", corre)
    assert AGRUPAR("claude-techo-7.scope", "claude.slice", [7, 8], topes={"MemoryMax": 5})
    primera, segunda = (o[o.index("fail") + 1:] for o in ordenes)
    assert primera == ["5", *segunda[1:-1], "OOMPolicy", "s", "continue", "0"]
    assert segunda == ["4", "PIDs", "au", "2", "7", "8", "Slice", "s", "claude.slice", "CollectMode", "s", "inactive-or-failed",
                       "MemoryMax", "t", "5", "0"]


def test_si_systemd_se_niega_por_otra_cosa_no_se_insiste(monkeypatch):
    ordenes = []
    monkeypatch.setattr(procesos, "puede_desasir", lambda: True)
    monkeypatch.setattr(procesos.subprocess, "run",
                        lambda o, **_k: ordenes.append(o) or subprocess.CompletedProcess(o, 1, b"", b"No such process"))
    assert not AGRUPAR("claude-techo-7.scope", "claude.slice", [7]) and len(ordenes) == 1
