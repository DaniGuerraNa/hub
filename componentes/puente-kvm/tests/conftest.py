import socket

import pytest

from . import tmux_pruebas


def puerto_libre() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(autouse=True, scope="session")
def _barrer_tmux_de_pasadas_muertas():
    """Antes de nada, los tmux de pruebas de pasadas que murieron sin apagarlos
    (un `kill -9` no corre ningún finalizador). Los de una pasada viva, no."""
    tmux_pruebas.barrer_huerfanos()


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session, exitstatus):
    """La pasada falla si deja un tmux suyo encendido o su socket.

    Corre después de los finalizadores: lo que siga aquí con el pid de esta
    pasada lo creó una prueba que no lo apagó. Se dice cuál, se apaga para que
    no se acumule, y la pasada sale en rojo aunque todo lo demás pasara."""
    restos = tmux_pruebas.de_esta_pasada()
    if not restos:
        return
    for zocalo in restos:
        tmux_pruebas.apagar(zocalo)
    texto = ("tmux de pruebas sin apagar al acabar: " + ", ".join(restos)
             + ". Usa `tmux_pruebas.propio(request)`, que registra su apagado al crearlo.")
    informe = session.config.pluginmanager.get_plugin("terminalreporter")
    if informe:
        informe.write_line(texto, red=True)
    else:
        print(texto)
    session.exitstatus = 1


@pytest.fixture(autouse=True)
def hogar_aparte(tmp_path, monkeypatch, request):
    """Cada prueba con su propia carpeta de datos y su archivo de contraseña: nunca los de verdad.

    Y sin los ajustes de usuario de Claude Code de quien las corre
    (`CLAUDE_CONFIG_DIR` vacío): lo que la sesión toma de ellos depende de lo
    que haya ahí, y una prueba no puede depender de eso.

    Y con un puerto propio: si en el equipo hay un puente en marcha (el 8794),
    ninguna prueba le pregunta nada. Y sin el `INVOCATION_ID` de quien las
    corre: lanzadas desde una unidad de systemd, el puente de prueba creería
    ser el de esa unidad y ofrecería reiniciarla.

    🔴 Y con su propio servidor de tmux, con una bash dentro en vez de Claude:
    una página de prueba se engancha a la conversación al cargar, y en el
    servidor de siempre era la de verdad del puente de quien corre las pruebas
    (o, si no había, abría un `claude` real). Las que necesitan otra cosa (un
    `claude` de mentira) ponen el suyo encima.

    Con el pid de la pasada en el nombre y su apagado —servidor y socket—
    registrado al crearlo (`tmux_pruebas`).
    """
    from puente_kvm import config

    tmux = tmux_pruebas.propio(request)
    monkeypatch.delenv("INVOCATION_ID", raising=False)
    monkeypatch.delenv("PUENTE_SERVICIO", raising=False)
    monkeypatch.setenv("PUENTE_HOME", str(tmp_path / "puente"))
    # Y sin el hub de quien las corre: los colores se leen de `HUB_HOME/colores/`.
    monkeypatch.setenv("HUB_HOME", str(tmp_path / "hub"))
    monkeypatch.setenv("PUENTE_ENTORNO", str(tmp_path / "config" / "entorno"))
    monkeypatch.setenv("PUENTE_TMUX_SOCKET", tmux)
    monkeypatch.setenv("PUENTE_TERMINAL_ORDEN", "exec bash --norc --noprofile")
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude-de-la-persona"))
    monkeypatch.setattr(config, "PUERTO", puerto_libre())
    return tmp_path / "puente"
