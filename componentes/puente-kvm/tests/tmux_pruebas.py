"""Los servidores de tmux de las pruebas: con nombre de esta pasada, y sin restos.

🔴 Cada prueba va a un tmux suyo (`PUENTE_TMUX_SOCKET`), y ni `kill-server`
basta —tmux 3.4 deja el archivo del socket en `/tmp/tmux-<uid>/`— ni apagar al
acabar basta: una pasada matada con SIGKILL (un `timeout`, un agente cortado)
no corre ningún `finally`. Con un nombre sólo de uuid no se podía saber si
quien lo creó seguía vivo, así que nada los recogía: el 10-dic había cientos.

Por eso el nombre lleva el pid de la pasada (`puente-pruebas-<pid>-<uuid8>`):
al empezar se barren los de pasadas muertas y al acabar la pasada falla si
deja uno suyo (C-0564 del hub).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import uuid
from pathlib import Path

PREFIJO = "puente-pruebas-"
_NOMBRE = re.compile(rf"^{re.escape(PREFIJO)}(\d+)-[0-9a-f]{{8}}$")


def nombre() -> str:
    """Uno nuevo, de esta pasada: el pid dice de quién es; el uuid, de qué prueba."""
    return f"{PREFIJO}{os.getpid()}-{uuid.uuid4().hex[:8]}"


def ruta_del_socket(zocalo: str) -> Path:
    """Donde lo pone tmux para `-L <zocalo>`: `$TMUX_TMPDIR` o `/tmp`, y dentro `tmux-<uid>`."""
    return Path(os.environ.get("TMUX_TMPDIR") or "/tmp") / f"tmux-{os.getuid()}" / zocalo


def apagar(zocalo: str) -> None:
    """`kill-server` sobre ese socket y fuera su archivo.

    🔴 Sólo con un nombre de pruebas: con `default`, o con el del puente de
    verdad, cerraría las sesiones de quien corre las pruebas."""
    if not zocalo.startswith(PREFIJO):
        raise ValueError("sólo se apaga un servidor de pruebas")
    if shutil.which("tmux"):
        # Sin servidor, `kill-server` falla y no pasa nada: era lo que se quería.
        subprocess.run(["tmux", "-L", zocalo, "kill-server"], capture_output=True, check=False, timeout=10)
    ruta_del_socket(zocalo).unlink(missing_ok=True)


def propio(request) -> str:
    """Un nombre nuevo con su apagado ya registrado: lo que el test haga después,
    aunque reviente a medias, no lo deja encendido."""
    zocalo = nombre()
    request.addfinalizer(lambda: apagar(zocalo))
    return zocalo


def pid_del_nombre(zocalo: str) -> int | None:
    """El pid de `puente-pruebas-<pid>-<uuid8>`, o None si no tiene esa forma.

    Lo que no casa no se toca nunca: ni `default`, ni el del puente de verdad,
    ni los de antes, sólo con uuid, de los que no se sabe quién los creó."""
    hallado = _NOMBRE.match(zocalo)
    return int(hallado.group(1)) if hallado else None


def _vivo(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True  # existe, aunque sea de otro
    return True


def sockets() -> list[str]:
    try:
        return sorted(p.name for p in ruta_del_socket("x").parent.iterdir())
    except FileNotFoundError:
        return []


def barrer_huerfanos() -> list[str]:
    """Apaga y borra los de pasadas que ya no existen; los de una viva se respetan
    (puede ser otra pasada corriendo a la vez)."""
    barridos = []
    for zocalo in sockets():
        pid = pid_del_nombre(zocalo)
        if pid is None or pid <= 0 or _vivo(pid):
            continue
        apagar(zocalo)
        barridos.append(zocalo)
    return barridos


def de_esta_pasada(pid: int | None = None) -> list[str]:
    """Los que siguen en `/tmp/tmux-<uid>` con el pid dado (por omisión, el de este proceso)."""
    pid = os.getpid() if pid is None else pid
    return [z for z in sockets() if pid_del_nombre(z) == pid]
