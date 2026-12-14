"""Apagar un servidor de tmux de pruebas sin dejar rastro.

🔴 `kill-server` no basta: tmux 3.4 deja el archivo del socket en
`/tmp/tmux-<uid>/` también cuando su servidor se va solo al cerrar la última
sesión. Cada servidor de pruebas con nombre propio (uno por pasada, uno por
recorrido de pantallas) dejaba el suyo: el 11-nov había 144 muertos, y el
13-nov 147 sólo del recorrido de pantallas (C-0325).

🔴 Y apagar al acabar tampoco basta: una pasada matada con SIGKILL (un
`timeout`, un agente al que se le corta) no corre ningún `finally`. El 10-dic
había 412 sockets muertos y un servidor vivo de un recorrido ya terminado
(C-0564). Por eso cada nombre lleva el pid de la pasada que lo creó, la suite
barre al empezar los de pasadas muertas y falla al acabar si deja uno suyo.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path


# Los que crea la suite: el de la pasada y los de cada test (`hub-tests-`), el
# del recorrido de pantallas (`hub-pantallas-`) y el de `scripts/medir_claude.py`
# que corre `test_medir_claude.py` (`hub-medir-`). Todos acaban en `-<pid>`.
PREFIJOS = ("hub-tests-", "hub-pantallas-", "hub-medir-")


def nombre(etiqueta: str = "") -> str:
    """`hub-tests-<etiqueta>-<pid>`: el de un servidor de pruebas de esta pasada.

    El pid y no el nombre del test, que es el mismo en dos pasadas a la vez; y
    siempre con el prefijo, que es lo que el barrido reconoce."""
    etiqueta = etiqueta.removeprefix("hub-tests").strip("-")
    return f"hub-tests-{etiqueta}-{os.getpid()}" if etiqueta else f"hub-tests-{os.getpid()}"


def ruta_del_socket(zocalo: str) -> Path:
    """Donde lo pone tmux para `-L <zocalo>`: `$TMUX_TMPDIR` o `/tmp`, y dentro
    `tmux-<uid>`."""
    return Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / zocalo


def apagar(zocalo: str) -> None:
    """`kill-server` sobre ese socket y fuera su archivo.

    🔴 Sólo para servidores de pruebas con nombre propio: con `default`, o con
    el nombre del servidor de quien ejecuta la suite, esto le cerraría todas las
    sesiones. Por eso se niega a apagar uno sin nombre.
    """
    if not zocalo or zocalo == "default":
        raise ValueError("sólo se apaga un servidor de pruebas con nombre propio")
    if shutil.which("tmux"):
        # Sin servidor, `kill-server` falla y no pasa nada: era lo que se quería.
        subprocess.run(["tmux", "-L", zocalo, "kill-server"], capture_output=True,
                       check=False, timeout=10)
    try:
        ruta_del_socket(zocalo).unlink()
    except FileNotFoundError:
        pass


def _pid_del_nombre(zocalo: str, prefijos: tuple[str, ...]) -> int | None:
    """El pid del final de `<prefijo>…-<pid>`, o None si no es de la suite.

    🔴 Lo que no casa no se toca nunca: ni `default`, ni el servidor de quien
    corre la suite, ni un `-L` suyo que se llame parecido sin el pid detrás."""
    if not any(zocalo.startswith(p) for p in prefijos):
        return None
    hallado = re.search(r"-(\d+)$", zocalo)
    return int(hallado.group(1)) if hallado else None


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # existe, aunque sea de otro
    return True


def _sockets() -> list[str]:
    try:
        return sorted(p.name for p in ruta_del_socket("x").parent.iterdir())
    except FileNotFoundError:
        return []


def barrer_huerfanos(prefijos: tuple[str, ...] = PREFIJOS) -> list[str]:
    """Apaga y borra los servidores de pruebas cuya pasada ya no existe.

    Un pid vivo se respeta: puede ser otra pasada corriendo a la vez. Un pid
    reciclado por otro proceso hace que uno muerto parezca vivo y se quede
    hasta la siguiente vez; al revés no puede pasar, que es lo que importa."""
    barridos = []
    for zocalo in _sockets():
        pid = _pid_del_nombre(zocalo, prefijos)
        if pid is None or pid <= 0 or _vivo(pid):
            continue
        apagar(zocalo)
        barridos.append(zocalo)
    return barridos


def de_esta_pasada(prefijos: tuple[str, ...] = PREFIJOS, pid: int | None = None) -> list[str]:
    """Los sockets de la suite que siguen en `/tmp/tmux-<uid>` con el pid dado
    (por omisión, el de este proceso)."""
    pid = os.getpid() if pid is None else pid
    return [z for z in _sockets() if _pid_del_nombre(z, prefijos) == pid]
