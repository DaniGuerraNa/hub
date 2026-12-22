"""Una terminal abierta desde fuera se cierra cuando deja de tener permiso (C-0602).

La puerta de la terminal sólo se miraba al abrirla: quitar un aparato perdido, o
cerrar la terminal remota, dejaba viva la que ya estaba abierta —una shell— hasta
que se cortara sola. Aquí se abre una de verdad, contra el tmux de la pasada, se
le quita el permiso y se mira que se cierra con el código que la pantalla sabe
explicar y que no queda ni su espejo.

🔴 Y la otra mitad, que es la lección de la decisión 178: la de casa no se toca
nunca, quiten lo que quiten.
"""

from __future__ import annotations

import queue
import shutil
import threading
import time

import pytest
import yaml
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from hub import acceso, tmux, web
from test_acceso import FUERA, _dar_de_alta

SESION = "corte"
#: Holgado para una máquina cargada; lo que se espera son `VIGILAR_TERMINAL_S`.
PLAZO_S = 10.0
#: El de verdad: las pruebas lo acortan.
CADA_S = web.VIGILAR_TERMINAL_S

pytestmark = pytest.mark.skipif(not shutil.which("tmux"), reason="hace falta tmux")


@pytest.fixture(autouse=True)
def _rapido_y_con_el_interruptor_limpio(monkeypatch):
    monkeypatch.setattr(web, "VIGILAR_TERMINAL_S", 0.05)
    acceso.abrir_terminal_remota(False)
    yield
    acceso.abrir_terminal_remota(False)


@pytest.fixture
def sesion(tmp_path):
    tmux._correr(["new-session", "-d", "-s", SESION, "-c", str(tmp_path)])
    yield SESION
    tmux._correr(["kill-session", "-t", f"={SESION}"])


@pytest.fixture
def fuera():
    """Un teléfono dado de alta que entra por el nombre de la red privada."""
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}), encoding="utf-8")
    cliente = TestClient(web.app, base_url=f"https://{FUERA}")
    cliente.cookies.set(acceso.COOKIE, _dar_de_alta(cliente, "Móvil"))
    acceso.abrir_terminal_remota(True)
    return cliente


def _escuchar(ws) -> queue.Queue:
    """Lee el socket en su hilo: lo que llega, y al final el código de cierre.

    En un hilo porque el `receive` del arnés espera para siempre, y un test que
    se cuelga no dice que la terminal siguió abierta."""
    cola: queue.Queue = queue.Queue()

    def leer():
        try:
            while True:
                cola.put(ws.receive_bytes())
        except WebSocketDisconnect as fin:
            cola.put(fin.code)
        except Exception as exc:  # noqa: BLE001 — que el test lo vea, no el hilo
            cola.put(exc)

    threading.Thread(target=leer, daemon=True).start()
    return cola


def _codigo_de_cierre(cola: queue.Queue, plazo: float = PLAZO_S):
    fin = time.monotonic() + plazo
    while (falta := fin - time.monotonic()) > 0:
        try:
            dicho = cola.get(timeout=falta)
        except queue.Empty:
            break
        if not isinstance(dicho, bytes):
            return dicho
    return None


def _espejos() -> list[str]:
    return [n for n, _, _ in tmux.listar_sesiones() if n.startswith(tmux.PREFIJO_ESPEJO)]


def _abrir(cliente, sesion, **cabeceras):
    return cliente.websocket_connect(f"/ws/terminal/{sesion}", headers=cabeceras)


def test_quitar_el_aparato_cierra_la_terminal_que_ya_tenia_abierta(fuera, sesion):
    with _abrir(fuera, sesion, host=FUERA) as ws:
        cola = _escuchar(ws)
        assert isinstance(cola.get(timeout=PLAZO_S), bytes), "la terminal no llegó a abrirse"
        assert _espejos()
        assert acceso.revocar(str(acceso.dispositivos()[0]["id"]))
        assert _codigo_de_cierre(cola) == web.CIERRE_SIN_APARATO
        assert not _espejos(), "se cerró el socket pero la shell siguió atacada"


def test_cerrar_la_terminal_remota_cierra_la_que_ya_estaba_abierta(fuera, sesion):
    with _abrir(fuera, sesion, host=FUERA) as ws:
        cola = _escuchar(ws)
        assert isinstance(cola.get(timeout=PLAZO_S), bytes)
        acceso.abrir_terminal_remota(False)
        assert _codigo_de_cierre(cola) == web.CIERRE_TERMINAL_CERRADA
        assert not _espejos()


def test_con_permiso_la_de_fuera_sigue_abierta_y_se_puede_teclear(fuera, sesion):
    """Cortar de más sería igual de caro: es la terminal que usa quien viaja."""
    with _abrir(fuera, sesion, host=FUERA) as ws:
        cola = _escuchar(ws)
        assert _codigo_de_cierre(cola, 0.5) is None
        ws.send_bytes(b"echo sigue-$((40+2))\r")
        visto, fin = b"", time.monotonic() + PLAZO_S
        while b"sigue-42" not in visto and time.monotonic() < fin:
            visto += cola.get(timeout=PLAZO_S)
        assert b"sigue-42" in visto


def test_la_de_casa_no_se_corta_nunca(fuera, sesion):
    """🔴 Decisión 178. Ni sin aparatos, ni con la terminal remota cerrada, ni
    con el archivo de acceso roto: por casa no se pide nada, tampoco después."""
    with _abrir(TestClient(web.app), sesion) as ws:
        cola = _escuchar(ws)
        assert isinstance(cola.get(timeout=PLAZO_S), bytes)
        acceso.revocar(str(acceso.dispositivos()[0]["id"]))
        acceso.abrir_terminal_remota(False)
        acceso.archivo().write_text("hosts: [", encoding="utf-8")
        assert _codigo_de_cierre(cola, 0.8) is None
        assert _espejos()


def test_se_vuelve_a_mirar_cada_pocos_segundos():
    assert 0 < CADA_S <= 5
