"""Lo que un servicio lanza para que siga corriendo nace fuera de su cgroup (decisión 344, C-0148).

`start_new_session` cambiaba la sesión y no el cgroup: con
`KillMode=control-group`, reiniciar `hub-web` mató a medias el resumen de una
reunión. Desde pytest no se puede reiniciar una unidad, así que lo que se
comprueba es la causa: el proceso lanzado está en otro cgroup que quien lo
lanza.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

import arnes_tmux
from hub import procesos, tmux


def _cgroup(pid: int) -> str:
    return Path(f"/proc/{pid}/cgroup").read_text().strip()


@pytest.mark.skipif(not procesos.puede_desasir(), reason="sin systemd de usuario no hay scope que montar")
def test_lo_lanzado_queda_en_su_propio_cgroup_con_su_pid_y_su_salida(tmp_path):
    with open(tmp_path / "log", "w") as log:
        p = procesos.desasir(["sh", "-c", "echo hola; exec sleep 30"], cwd=tmp_path, salida=log)
    try:
        time.sleep(0.5)
        assert Path(f"/proc/{p.pid}/comm").read_text().strip() == "sleep", "el pid es el del comando"
        assert _cgroup(p.pid) != _cgroup(os.getpid())
        assert _cgroup(p.pid).endswith(".scope")
        assert (tmp_path / "log").read_text() == "hola\n"
    finally:
        p.kill()
        p.wait()


@pytest.mark.skipif(not procesos.puede_desasir(), reason="sin systemd de usuario no hay scope que montar")
def test_una_muerte_por_memoria_dentro_del_scope_no_para_el_scope_entero(tmp_path):
    """C-0592: el 2026-12-18 un proceso llegó a 43 GB dentro del scope del
    servidor de tmux; el kernel lo mató y systemd, con `OOMPolicy=stop` por
    omisión, paró el scope entero: cayeron todas las sesiones de trabajo."""
    p = procesos.desasir(["sleep", "30"], cwd=tmp_path)
    try:
        time.sleep(0.5)
        unidad = _cgroup(p.pid).rsplit("/", 1)[-1]
        politica = subprocess.run(["systemctl", "--user", "show", "-p", "OOMPolicy", "--value", unidad],
                                  capture_output=True, text=True, timeout=10).stdout.strip()
        assert politica == "continue"
    finally:
        p.kill()
        p.wait()


def test_sin_systemd_se_lanza_igual(monkeypatch, tmp_path):
    monkeypatch.setattr(procesos, "_puede", False)
    p = procesos.desasir(["true"], cwd=tmp_path)
    assert p.wait(timeout=5) == 0


# ── lanzar fuera y esperar el resultado (C-0637) ─────────────────────────────

con_systemd = pytest.mark.skipif(not procesos.puede_desasir(), reason="sin systemd de usuario no hay scope que montar")


def _muere(pid: int, segundos: float = 8.0) -> bool:
    limite = time.monotonic() + segundos
    while time.monotonic() < limite:
        if not Path(f"/proc/{pid}").exists() or (procesos._stat(pid) or ["Z"])[0] == "Z":
            return True
        time.sleep(0.05)
    return False


@pytest.fixture(params=[pytest.param(True, marks=con_systemd), False], ids=["con-systemd", "sin-systemd"])
def fuera_o_no(request, monkeypatch):
    """Con systemd corre en su cgroup; sin él, como un `subprocess.run`. Quien
    llama tiene que recibir lo mismo de las dos formas."""
    if not request.param:
        monkeypatch.setattr(procesos, "_puede", False)
    return request.param


def test_correr_fuera_devuelve_la_salida_el_error_y_el_codigo_por_separado(fuera_o_no):
    r = procesos.correr_fuera(["sh", "-c", "echo dicho; echo queja >&2; cat /proc/self/cgroup; exit 3"], timeout=20)
    assert r.returncode == 3 and r.stderr == "queja\n"
    dicho, cgroup = r.stdout.split("\n", 1)
    assert dicho == "dicho"
    assert (cgroup.strip() != _cgroup(os.getpid())) is fuera_o_no


def test_correr_fuera_dice_con_que_senal_murio(fuera_o_no):
    """El -9 de quien se queda sin memoria, no un código inventado por el envoltorio."""
    assert procesos.correr_fuera(["sh", "-c", "kill -9 $$"], timeout=20).returncode == -9


def test_correr_fuera_un_programa_que_no_existe_lo_dice_igual(fuera_o_no):
    with pytest.raises(FileNotFoundError):
        procesos.correr_fuera(["/no/existe/whisper"], timeout=20)


def test_correr_fuera_se_corta_al_pasar_su_tiempo(fuera_o_no, tmp_path):
    empieza = time.monotonic()
    with pytest.raises(subprocess.TimeoutExpired):
        procesos.correr_fuera(["sh", "-c", f"echo $$ > {tmp_path}/pid; exec sleep 60"], timeout=1)
    assert time.monotonic() - empieza < 10
    assert _muere(int((tmp_path / "pid").read_text()))


@con_systemd
def test_al_cortarlo_mueren_tambien_los_que_lanzo(tmp_path):
    """Un transcriptor declarado puede ser un guion que llama a otro programa."""
    with pytest.raises(subprocess.TimeoutExpired):
        procesos.correr_fuera(["sh", "-c", f"sleep 60 & echo $! > {tmp_path}/nieto; wait"], timeout=1)
    assert _muere(int((tmp_path / "nieto").read_text()))


@con_systemd
def test_si_muere_quien_espera_no_queda_huerfano(tmp_path):
    """🔴 Fuera del cgroup del servicio, systemd ya no lo mata al reiniciarlo, y
    un Whisper sin nadie que lea su texto es 1 GB de memoria para nada."""
    guion = f"from hub import procesos; procesos.correr_fuera(['sh', '-c', 'sleep 60 & echo $! > {tmp_path}/nieto; wait'], timeout=50)"
    padre = subprocess.Popen([sys.executable, "-c", guion])
    try:
        nieto = tmp_path / "nieto"
        limite = time.monotonic() + 15
        while time.monotonic() < limite and not (nieto.exists() and nieto.read_text().strip()):
            time.sleep(0.05)
        pid = int(nieto.read_text())
        assert procesos.vivo(procesos.huella(pid))
    finally:
        padre.kill()   # como lo mata el kernel, sin tiempo de despedirse
        padre.wait()
    assert _muere(pid)


@con_systemd
def test_y_aunque_no_se_entere_tiene_un_final(monkeypatch):
    """Sin `--pdeathsig` (un util-linux viejo) queda el plazo de `timeout`."""
    lanzadas = []

    class Falso(subprocess.Popen):
        def __init__(self, orden, **kw):
            lanzadas.append(orden)
            super().__init__(orden, **kw)

    monkeypatch.setattr(procesos, "_atado", lambda: [])
    monkeypatch.setattr(procesos.subprocess, "Popen", Falso)
    assert procesos.correr_fuera(["true"], timeout=20).returncode == 0
    orden = lanzadas[-1]
    assert orden[len(procesos.prefijo_scope()):] == ["timeout", "-k", "5", "35", "true"]


# ── lo que systemd escribe en el registro (C-0637) ──────────────────────────

def _dicho_en_el_registro(pid: int) -> str:
    """La descripción de su unidad: lo que systemd apunta al arrancarla y al pararla."""
    unidad = _cgroup(pid).rsplit("/", 1)[-1]
    return subprocess.run(["systemctl", "--user", "show", "-p", "Description", "--value", unidad],
                          capture_output=True, text=True, timeout=10).stdout


@con_systemd
@pytest.mark.parametrize("como", ["desasir", "correr_fuera", "tmux"])
def test_la_orden_no_acaba_en_el_registro_del_sistema(como, tmp_path, monkeypatch, request):
    """🔴 Sin descripción propia, `systemd-run` usa la orden entera, y systemd la
    escribe en el journal: el glosario del dictado, el nombre de quien habló en
    una reunión, el encargo con que se abre una sesión."""
    secreto = "PALABRA-QUE-NO-SE-APUNTA"
    dormir = ["sh", "-c", f"echo $$ > {tmp_path}/pid; exec sleep 30", secreto]
    if como == "desasir":
        p = procesos.desasir(dormir)
        request.addfinalizer(lambda: (p.kill(), p.wait()))
    elif como == "correr_fuera":
        hilo = threading.Thread(target=lambda: procesos.correr_fuera(dormir, timeout=30), daemon=True)
        hilo.start()
        request.addfinalizer(lambda: (os.kill(int((tmp_path / "pid").read_text()), 9), hilo.join(10)))
    else:
        zocalo = arnes_tmux.nombre("descripcion")
        request.addfinalizer(lambda: arnes_tmux.apagar(zocalo))
        monkeypatch.setenv("HUB_TMUX_SOCKET", zocalo)
        tmux._correr(["new-session", "-d", "-s", "demo", shlex.join(dormir)])
        (tmp_path / "pid").write_text(tmux._correr(["display-message", "-p", "#{pid}"]))
    limite = time.monotonic() + 10
    while time.monotonic() < limite and not ((tmp_path / "pid").exists() and (tmp_path / "pid").read_text().strip()):
        time.sleep(0.05)
    dicho = _dicho_en_el_registro(int((tmp_path / "pid").read_text()))
    assert dicho.startswith("Hub") and secreto not in dicho and str(tmp_path) not in dicho, dicho


# ── systemd anterior a la 253 (C-0637) ──────────────────────────────────────

@pytest.fixture
def systemd_viejo(tmp_path, monkeypatch):
    """El `systemd-run` 249 de Ubuntu 22.04: en un scope no admite `OOMPolicy`,
    y rechaza la orden entera. Lo demás se lo pasa al de verdad."""
    if not procesos.puede_desasir():
        pytest.skip("sin systemd de usuario no hay scope que montar")
    falso = tmp_path / "bin"
    falso.mkdir()
    (falso / "systemd-run").write_text(
        "#!/bin/sh\n"
        'for a; do case "$a" in OOMPolicy=*) echo "Unknown assignment: $a" >&2; exit 1 ;; esac; done\n'
        f'exec {shutil.which("systemd-run")} "$@"\n')
    (falso / "systemd-run").chmod(0o755)
    monkeypatch.setenv("PATH", f"{falso}:{os.environ['PATH']}")
    monkeypatch.setattr(procesos, "_puede", None)
    monkeypatch.setattr(procesos, "_oom", True)


def test_con_un_systemd_viejo_se_sigue_lanzando_fuera(systemd_viejo, tmp_path):
    """🔴 La sonda decía que no se podía, y todo se quedaba dentro del servicio:
    desde que tiene tope de memoria (546), con el mismo tope para todos."""
    assert procesos.puede_desasir()
    r = procesos.correr_fuera(["cat", "/proc/self/cgroup"], timeout=20)
    assert r.returncode == 0 and r.stdout.strip() != _cgroup(os.getpid()) and ".scope" in r.stdout
    p = procesos.desasir(["sleep", "30"], cwd=tmp_path)
    try:
        time.sleep(0.5)
        assert p.poll() is None and _cgroup(p.pid) != _cgroup(os.getpid())
    finally:
        p.kill()
        p.wait()


def test_con_un_systemd_viejo_tmux_tambien_nace_fuera(systemd_viejo, monkeypatch, request):
    """Las sesiones de trabajo de toda la máquina cuelgan de ese servidor."""
    zocalo = arnes_tmux.nombre("scope-viejo")
    request.addfinalizer(lambda: arnes_tmux.apagar(zocalo))
    monkeypatch.setenv("HUB_TMUX_SOCKET", zocalo)
    tmux._correr(["new-session", "-d", "-s", "demo"])
    pid = int(tmux._correr(["display-message", "-p", "#{pid}"]))
    assert _cgroup(pid) != _cgroup(os.getpid()) and _cgroup(pid).endswith(".scope")


def test_no_hereda_lo_que_systemd_le_da_al_servicio(monkeypatch, tmp_path):
    monkeypatch.setattr(procesos, "_puede", False)
    with open(tmp_path / "env", "w") as salida:
        p = procesos.desasir(["env"], env={"PATH": os.environ["PATH"], "NOTIFY_SOCKET": "/run/x",
                                           "INVOCATION_ID": "abc", "QUEDA": "1"}, salida=salida)
        p.wait(timeout=5)
    texto = (tmp_path / "env").read_text()
    assert "QUEDA=1" in texto and "NOTIFY_SOCKET" not in texto and "INVOCATION_ID" not in texto


def test_vivo_distingue_un_muerto_un_zombi_y_un_pid_reutilizado():
    p = subprocess.Popen(["sleep", "30"])
    h = procesos.huella(p.pid)
    assert procesos.vivo(h)
    assert not procesos.vivo({**h, "arranque": "1"}), "otro proceso con el mismo número no es éste"
    p.kill()
    time.sleep(0.3)
    assert not procesos.vivo(h), "un zombi sin recoger cuenta como muerto"
    p.wait()
    assert not procesos.vivo(h)
    assert not procesos.vivo(None) and procesos.huella(p.pid) is None


def test_la_sonda_de_systemd_no_se_repite(monkeypatch):
    """Se pregunta una vez por proceso, no en cada llamada: tmux la usa en
    su camino más caliente."""
    monkeypatch.setattr(procesos, "_puede", None)
    monkeypatch.setattr(procesos.shutil, "which", lambda _: "/usr/bin/systemd-run")
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/run/user/1000/bus")
    sondas = []
    monkeypatch.setattr(procesos.subprocess, "run",
                        lambda orden, **kw: sondas.append(orden) or subprocess.CompletedProcess(orden, 0, "", ""))
    assert procesos.puede_desasir() is True
    assert procesos.puede_desasir() is True
    assert len(sondas) == 1


# ── una shell en reposo (C-0352, revisión cruzada) ───────────────────────────
#
# tmux dice `bash` con `bash x.sh` o con un comando compuesto: el nombre no
# basta para decir «sin nada en marcha». Procesos de verdad, mirados en /proc.

SHELLS = frozenset({"bash", "sh"})


def _hijos(pid: int) -> list[int]:
    return [int(h) for t in Path(f"/proc/{pid}/task").iterdir()
            for h in Path(t, "children").read_text().split()]


def _esperar_hijo(pid: int) -> list[int]:
    limite = time.monotonic() + 3
    while time.monotonic() < limite:
        if hijos := _hijos(pid):
            return hijos
        time.sleep(0.02)
    raise AssertionError("el hijo no llegó a nacer")


def _lanzar(orden, entrada=b""):
    p = subprocess.Popen(orden, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if entrada:
        p.stdin.write(entrada)
        p.stdin.flush()
    return p


def test_una_shell_a_secas_sin_nada_debajo_esta_en_reposo():
    p = _lanzar(["bash", "--norc", "--noprofile"])
    try:
        time.sleep(0.1)
        assert procesos.shell_en_reposo(p.pid, SHELLS) is True
    finally:
        p.kill()
        p.wait()


def test_una_shell_con_algo_en_marcha_debajo_no_esta_en_reposo():
    p = _lanzar(["bash", "--norc", "--noprofile"], b"sleep 30\n")
    hijos = []
    try:
        hijos = _esperar_hijo(p.pid)
        assert procesos.shell_en_reposo(p.pid, SHELLS) is False
    finally:
        for h in hijos:   # por su pid, el que da /proc: nunca por patrón
            os.kill(h, 9)
        p.kill()
        p.wait()


@pytest.mark.parametrize("orden", [
    ["bash", "GUION"],                       # `bash x.sh`: un guion, aunque sólo haga `read`
    ["bash", "-c", "read x; read y"],         # un comando compuesto
    ["sleep", "30"],                         # no es una shell
])
def test_lo_que_tmux_llamaria_shell_pero_ejecuta_algo_no_esta_en_reposo(orden, tmp_path):
    guion = tmp_path / "x.sh"
    guion.write_text("read x\n", encoding="utf-8")
    p = _lanzar([str(guion) if a == "GUION" else a for a in orden])
    try:
        time.sleep(0.1)
        assert procesos.shell_en_reposo(p.pid, SHELLS) is False
    finally:
        p.kill()
        p.wait()


def test_lo_que_no_se_puede_leer_no_cuenta_como_en_reposo():
    p = subprocess.Popen(["true"])
    p.wait()
    assert procesos.shell_en_reposo(p.pid, SHELLS) is False


def test_un_fallo_pasajero_de_la_sonda_no_quita_la_proteccion(monkeypatch):
    """Sólo se lanza sin `OOMPolicy` si systemd se queja de ella: si no, el tope de
    un proceso volvería a llevarse todas las sesiones (C-0592)."""
    ordenes = []

    def corre(orden, **_k):
        ordenes.append(orden)
        raise subprocess.TimeoutExpired(orden, 10)

    monkeypatch.setattr(procesos, "_puede", None)
    monkeypatch.setattr(procesos, "_oom", True)
    monkeypatch.setenv("DBUS_SESSION_BUS_ADDRESS", "unix:path=/x")
    monkeypatch.setattr(procesos.shutil, "which", lambda _n: "/usr/bin/systemd-run")
    monkeypatch.setattr(procesos.subprocess, "run", corre)
    assert not procesos.puede_desasir() and len(ordenes) == 1
    assert "OOMPolicy=continue" in procesos.prefijo_scope()
