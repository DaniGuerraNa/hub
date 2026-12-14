"""La suite no espera lo que no hace falta esperar ni deja basura al acabar (C-0325).

Una suite más rápida se corre más, y lo que deja en `/tmp` se va comiendo el
disco de quien la ejecuta: medido el 11-nov, cada pasada dejaba 0,8-1,0 GB en
`/tmp/pytest-of-*` y un socket de tmux muerto por cada servidor de pruebas
(144 en `/tmp/tmux-<uid>`). Aquí está lo que lo evita, para que no se pierda
sin que nadie se entere.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

import arnes_tmux
from arnes_js import ejecutar
from hub import entrevistador


def test_un_temporizador_tardio_no_se_espera_y_si_revienta_el_test_falla_igual(tmp_path):
    """El aviso que se va a los 5 s costaba 5,5 s de reloj por test: node
    seguía vivo hasta que vencía. Se adelanta el reloj, pero lo que valía
    esperar —que un error en ese temporizador tumbe el test— se conserva."""
    t0 = time.monotonic()
    with pytest.raises(AssertionError, match="vencio el de cinco segundos"):
        ejecutar("setTimeout(() => { throw new Error('vencio el de cinco segundos'); }, 5000);",
                 tmp_path)
    assert time.monotonic() - t0 < 2


def test_el_reloj_adelantado_respeta_el_orden_y_la_hora_de_cada_temporizador(tmp_path):
    """Adelantar no es ejecutar en cualquier orden: el de 1 s va antes que el
    de 3 s aunque se programara después, y `Date.now()` avanza con ellos (hay
    pantallas que deciden por el tiempo pasado, como el chat del secretario)."""
    guion = """
      const orden = []; const t0 = Date.now();
      setTimeout(() => orden.push('tres'), 3000);
      setTimeout(() => { orden.push('uno');
                         setTimeout(() => orden.push('uno-y-medio'), 500); }, 1000);
      setTimeout(() => { throw new Error('fin ' + JSON.stringify(
        { orden, paso: Date.now() - t0 >= 4990 })); }, 5000);
    """
    with pytest.raises(AssertionError) as fallo:
        ejecutar(guion, tmp_path)
    assert 'fin {"orden":["uno","uno-y-medio","tres"],"paso":true}' in str(fallo.value)


def test_lo_que_se_cancela_no_se_ejecuta_al_adelantar(tmp_path):
    r = ejecutar("""
      const asa = setTimeout(() => { throw new Error('no debia correr'); }, 4000);
      clearTimeout(asa);
    """, tmp_path)
    assert r["errores"] == []
    assert 4000 in r["temporizadores"]


def test_la_espera_de_arranque_de_un_agente_no_se_paga_en_cada_test():
    """`entrevistador.ESPERA_ARRANQUE` (1,5 s) se pagaba en cada ventana que
    abría un test de verdad. El único que necesita la espera real —el que
    comprueba que una ventana que muere al arrancar se dice— la pide con la
    marca `espera_de_arranque_real`."""
    assert entrevistador.ESPERA_ARRANQUE == 0


@pytest.mark.espera_de_arranque_real
def test_quien_lleva_la_marca_tiene_la_espera_de_arranque_de_verdad():
    assert entrevistador.ESPERA_ARRANQUE > 0


def test_el_servidor_de_tmux_de_la_suite_es_de_esta_pasada():
    """Uno por proceso: así al acabar se puede apagar y borrar su socket sin
    tumbar las sesiones de otra pasada que use el mismo nombre a la vez."""
    assert os.environ["HUB_TMUX_SOCKET"].endswith(f"-{os.getpid()}")


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")
def test_apagar_un_tmux_de_pruebas_quita_el_servidor_y_su_socket():
    """`kill-server` deja el archivo del socket: medido con tmux 3.4, también
    cuando el servidor se va solo al cerrarse su última sesión."""
    zocalo = f"hub-tests-apagar-{os.getpid()}"
    subprocess.run(["tmux", "-L", zocalo, "-f", "/dev/null", "new-session", "-d", "-s", "x"],
                   check=True, timeout=10)
    ruta = arnes_tmux.ruta_del_socket(zocalo)
    assert ruta.exists()

    arnes_tmux.apagar(zocalo)

    vivo = subprocess.run(["tmux", "-L", zocalo, "list-sessions"], capture_output=True, timeout=10)
    assert vivo.returncode != 0
    assert not ruta.exists()


def test_apagar_un_tmux_que_no_existe_no_falla():
    arnes_tmux.apagar(f"hub-tests-nunca-arrancado-{os.getpid()}")


def test_lo_temporal_de_un_test_que_pasa_se_borra_al_acabar(request):
    """Sólo se guarda lo de los que fallan, que es lo que alguien mira."""
    assert request.config.getini("tmp_path_retention_policy") == "failed"


# ── lo que deja una pasada matada con SIGKILL (C-0564) ───────────────────────
# Al acabar se apaga todo, pero una pasada que muere de un `kill -9` (un
# `timeout`, un agente cortado) no corre ningún `finally`: el 10-dic había 412
# sockets muertos y un servidor vivo. Se barre al empezar y se falla al acabar.

def _arrancar(zocalo: str) -> None:
    subprocess.run(["tmux", "-L", zocalo, "-f", "/dev/null", "new-session", "-d", "-s", "x"],
                   check=True, timeout=10)


def _responde(zocalo: str) -> bool:
    return subprocess.run(["tmux", "-L", zocalo, "list-sessions"],
                          capture_output=True, timeout=10).returncode == 0


def _pid_muerto() -> int:
    hijo = subprocess.Popen(["true"])
    hijo.wait()
    return hijo.pid


@pytest.fixture
def servidores():
    """Los tmux que arranca el test, apagados al acabar pase lo que pase: se
    apuntan antes de arrancarlos."""
    nombres: list[str] = []
    yield nombres
    for zocalo in nombres:
        arnes_tmux.apagar(zocalo)


def test_el_servidor_de_la_pasada_lleva_el_prefijo_aunque_se_pida_otro_nombre():
    """Con `HUB_TMUX_SOCKET=revisor556` el nombre perdía `hub-tests-` y ningún
    barrido lo habría reconocido como de la suite."""
    pid = os.getpid()
    assert arnes_tmux.nombre("revisor556") == f"hub-tests-revisor556-{pid}"
    assert arnes_tmux.nombre("hub-tests") == f"hub-tests-{pid}"
    assert arnes_tmux.nombre("") == f"hub-tests-{pid}"
    assert os.environ["HUB_TMUX_SOCKET"].startswith("hub-tests-")


@pytest.mark.parametrize("zocalo, pid", [
    ("hub-tests-123", 123),
    ("hub-tests-revisor556-123", 123),
    ("hub-pantallas-77", 77),
    ("hub-medir-9", 9),
    ("default", None),
    ("revisor556", None),
    ("cerrar-panel-123", None),
    ("hub-tests-7f3a", None),
    ("hub-tests-123-inv", None),
])
def test_solo_se_reconoce_como_de_la_suite_un_nombre_con_su_prefijo_y_el_pid_al_final(zocalo, pid):
    assert arnes_tmux._pid_del_nombre(zocalo, arnes_tmux.PREFIJOS) == pid


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")
def test_el_barrido_apaga_y_borra_el_tmux_de_una_pasada_muerta(servidores):
    zocalo = f"hub-tests-c0564-huerfano-{_pid_muerto()}"
    servidores.append(zocalo)
    _arrancar(zocalo)
    assert _responde(zocalo)

    assert zocalo in arnes_tmux.barrer_huerfanos()

    assert not _responde(zocalo)
    assert not arnes_tmux.ruta_del_socket(zocalo).exists()


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")
def test_el_barrido_respeta_el_tmux_de_una_pasada_que_sigue_viva(servidores):
    """Otra pasada corriendo a la vez: su servidor es suyo y lo está usando."""
    viva = subprocess.Popen(["sleep", "60"])
    try:
        zocalo = f"hub-tests-c0564-vivo-{viva.pid}"
        servidores.append(zocalo)
        _arrancar(zocalo)

        assert zocalo not in arnes_tmux.barrer_huerfanos()

        assert _responde(zocalo)
    finally:
        viva.kill()
        viva.wait()


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")
def test_el_barrido_no_toca_un_tmux_sin_el_prefijo_ni_uno_sin_el_pid_al_final(servidores):
    """Un `-L` de quien corre la suite que acabe en un número de un proceso
    muerto no es de la suite; uno con el prefijo pero sin pid, tampoco se sabe
    de quién es."""
    muerto = _pid_muerto()
    ajeno, sin_pid = f"c0564-ajeno-{muerto}", f"hub-tests-c0564-{muerto}-sin-pid"
    servidores.extend([ajeno, sin_pid])
    _arrancar(ajeno)
    _arrancar(sin_pid)

    barridos = arnes_tmux.barrer_huerfanos()

    assert ajeno not in barridos and sin_pid not in barridos
    assert _responde(ajeno) and _responde(sin_pid)


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")
def test_la_guardia_ve_el_tmux_que_sigue_con_el_pid_de_la_pasada(servidores):
    zocalo = arnes_tmux.nombre("c0564-guardia")
    servidores.append(zocalo)
    _arrancar(zocalo)
    assert zocalo in arnes_tmux.de_esta_pasada()

    arnes_tmux.apagar(zocalo)

    assert zocalo not in arnes_tmux.de_esta_pasada()


@pytest.mark.skipif(not shutil.which("tmux"), reason="tmux no disponible")
def test_una_pasada_que_deja_su_tmux_sale_en_rojo_diciendo_cual_y_no_lo_deja(tmp_path):
    """La pasada de verdad, en un pytest aparte con el `conftest.py` de la suite:
    su único test pasa, pero deja un tmux suyo encendido."""
    pruebas = Path(__file__).parent
    (tmp_path / "conftest.py").write_text(
        "import importlib.util, sys\n"
        f"sys.path[:0] = [{str(pruebas)!r}, {str(pruebas.parent / 'src')!r}]\n"
        f"_spec = importlib.util.spec_from_file_location('conftest_del_hub', {str(pruebas / 'conftest.py')!r})\n"
        "_real = importlib.util.module_from_spec(_spec)\n"
        "_spec.loader.exec_module(_real)\n"
        "_tmux_aparte = _real._tmux_aparte\n"
        "pytest_sessionfinish = _real.pytest_sessionfinish\n")
    (tmp_path / "test_olvida.py").write_text(
        "import subprocess, arnes_tmux\n"
        "def test_deja_su_tmux_encendido():\n"
        "    subprocess.run(['tmux', '-L', arnes_tmux.nombre('c0564-olvidado'), '-f', '/dev/null',\n"
        "                    'new-session', '-d', '-s', 'x'], check=True, timeout=10)\n")
    entorno = {k: v for k, v in os.environ.items() if k not in ("HUB_TMUX_SOCKET", "PYTEST_ADDOPTS")}

    r = subprocess.run([sys.executable, "-m", "pytest", "-p", "no:cacheprovider", "-q",
                        "--rootdir", str(tmp_path), str(tmp_path)],
                       cwd=tmp_path, env=entorno, capture_output=True, text=True, timeout=120)

    salida = r.stdout + r.stderr
    assert "1 passed" in salida, salida
    assert r.returncode == 1, salida
    assert "hub-tests-c0564-olvidado-" in salida
    assert not [z for z in arnes_tmux._sockets() if z.startswith("hub-tests-c0564-olvidado-")]
