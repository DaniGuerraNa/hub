"""Las pruebas no dejan servidores de tmux ni sockets (C-0564 del hub).

Cada prueba abre un tmux suyo, y el 10-dic había cientos de sockets
`puente-pruebas-*` muertos en `/tmp/tmux-<uid>`: el nombre sólo de uuid no
decía si quien lo creó seguía vivo, `kill-server` deja el archivo, y una pasada
matada con SIGKILL no apaga nada. Con tmux de verdad y un `-L` propio.
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from . import tmux_pruebas

hay_tmux = pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")


def _arrancar(zocalo: str) -> None:
    subprocess.run(["tmux", "-L", zocalo, "-f", "/dev/null", "new-session", "-d", "-s", "x"],
                   check=True, timeout=10)


def _responde(zocalo: str) -> bool:
    return subprocess.run(["tmux", "-L", zocalo, "list-sessions"], capture_output=True, timeout=10).returncode == 0


def _pid_muerto() -> int:
    hijo = subprocess.Popen(["true"])
    hijo.wait()
    return hijo.pid


@pytest.fixture
def servidores():
    """Los tmux que arranca la prueba, apagados al acabar pase lo que pase: se
    apuntan antes de arrancarlos."""
    nombres: list[str] = []
    yield nombres
    for zocalo in nombres:
        tmux_pruebas.apagar(zocalo)


def test_el_tmux_de_cada_prueba_lleva_el_pid_de_la_pasada():
    socket = os.environ["PUENTE_TMUX_SOCKET"]
    assert tmux_pruebas.pid_del_nombre(socket) == os.getpid()
    assert tmux_pruebas.nombre() != tmux_pruebas.nombre()


@pytest.mark.parametrize("zocalo, pid", [
    ("puente-pruebas-123-0a1b2c3d", 123),
    ("puente-pruebas-0a1b2c3d", None),       # los de antes, sólo con uuid
    ("puente-pruebas-123-0a1b2c", None),
    ("puente-pruebas-123-0a1b2c3d-x", None),
    ("default", None),
    ("puente-medir-8800", None),
])
def test_solo_se_reconoce_como_de_las_pruebas_un_nombre_con_el_pid_y_el_uuid(zocalo, pid):
    assert tmux_pruebas.pid_del_nombre(zocalo) == pid


def test_apagar_se_niega_con_un_nombre_que_no_es_de_pruebas():
    with pytest.raises(ValueError):
        tmux_pruebas.apagar("default")


@hay_tmux
def test_apagar_quita_el_servidor_y_su_socket():
    """`kill-server` solo deja el archivo del socket (tmux 3.4)."""
    zocalo = tmux_pruebas.nombre()
    try:
        _arrancar(zocalo)
        assert tmux_pruebas.ruta_del_socket(zocalo).exists()
    finally:
        tmux_pruebas.apagar(zocalo)
    assert not _responde(zocalo)
    assert not tmux_pruebas.ruta_del_socket(zocalo).exists()


@hay_tmux
def test_el_barrido_apaga_y_borra_el_tmux_de_una_pasada_muerta(servidores):
    zocalo = f"puente-pruebas-{_pid_muerto()}-c0564aaa"
    servidores.append(zocalo)
    _arrancar(zocalo)

    assert zocalo in tmux_pruebas.barrer_huerfanos()

    assert not _responde(zocalo)
    assert not tmux_pruebas.ruta_del_socket(zocalo).exists()


@hay_tmux
def test_el_barrido_respeta_el_tmux_de_una_pasada_que_sigue_viva(servidores):
    viva = subprocess.Popen(["sleep", "60"])
    try:
        zocalo = f"puente-pruebas-{viva.pid}-c0564bbb"
        servidores.append(zocalo)
        _arrancar(zocalo)

        assert zocalo not in tmux_pruebas.barrer_huerfanos()

        assert _responde(zocalo)
    finally:
        viva.kill()
        viva.wait()


@hay_tmux
def test_una_pasada_que_deja_su_tmux_sale_en_rojo_diciendo_cual_y_no_lo_deja(tmp_path):
    """Una pasada de verdad, en un pytest aparte con la guardia de `conftest.py`:
    su única prueba pasa, pero deja un tmux suyo encendido."""
    raiz = Path(__file__).resolve().parent.parent
    (tmp_path / "conftest.py").write_text(
        "import sys\n"
        f"sys.path.insert(0, {str(raiz)!r})\n"
        "from tests.conftest import _barrer_tmux_de_pasadas_muertas, pytest_sessionfinish  # noqa: F401\n")
    (tmp_path / "test_olvida.py").write_text(
        "import subprocess\n"
        "from tests import tmux_pruebas\n"
        "def test_deja_su_tmux_encendido():\n"
        "    subprocess.run(['tmux', '-L', tmux_pruebas.nombre(), '-f', '/dev/null',\n"
        "                    'new-session', '-d', '-s', 'x'], check=True, timeout=10)\n")
    entorno = {k: v for k, v in os.environ.items() if k not in ("PUENTE_TMUX_SOCKET", "PYTEST_ADDOPTS")}

    r = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q",
                        "--rootdir", str(tmp_path), str(tmp_path)],
                       cwd=tmp_path, env=entorno, capture_output=True, text=True, timeout=120)

    salida = r.stdout + r.stderr
    assert "1 passed" in salida, salida
    assert r.returncode == 1, salida
    assert "tmux de pruebas sin apagar" in salida and "puente-pruebas-" in salida
    # Y no lo deja: ningún socket con el pid de esa pasada, ya muerta.
    sobran = [z for z in tmux_pruebas.sockets()
              if (pid := tmux_pruebas.pid_del_nombre(z)) and pid != os.getpid() and not tmux_pruebas._vivo(pid)]
    assert not sobran, sobran
