"""El agente de Windows de Reuniones, de verdad, hablando con un hub de verdad.

No es un doble del agente: es su `agente.py`, en su proceso y con su bucle. Lo
inventado es Windows (`windows_falso/`: monitores, micro, la aplicación y
`proctap`). Y el hub es `web.app` servido por HTTP en un puerto libre, en el
proceso de la prueba, con los datos aparte de `conftest`."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn

from hub import web

AQUI = Path(__file__).resolve().parent
FALSO = AQUI / "windows_falso"
AGENTE_040 = AQUI / "datos" / "agente_reuniones_0_4_0.py"


def agente_nuevo() -> Path | None:
    """El `agente.py` que trae el componente, si sabe subir. `HUB_PRUEBA_AGENTE`
    dice otro; en el producto viene en `componentes/`, y donde se desarrolla, en
    el repo de al lado."""
    import re
    for p in (os.environ.get("HUB_PRUEBA_AGENTE"), AQUI.parent / "componentes/reuniones/agente/agente.py",
              Path.home() / "projects/reuniones/agente/agente.py"):
        if p and Path(p).is_file():
            v = re.search(r'^VERSION = "(\d+)\.(\d+)', Path(p).read_text(encoding="utf-8"), re.M)
            return Path(p) if v and (int(v[1]), int(v[2])) >= (0, 5) else None
    return None


@contextmanager
def hub_sirviendo(puerto: int = 0):
    """El puerto en el que contesta el hub mientras dura. Con `puerto`, en ése:
    para apagarlo y volver a encenderlo en el mismo sitio."""
    servidor = uvicorn.Server(uvicorn.Config(web.app, host="127.0.0.1", port=puerto, log_level="error",
                                             lifespan="off"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    espera(lambda: servidor.started, "que el hub arranque")
    try:
        yield servidor.servers[0].sockets[0].getsockname()[1]
    finally:
        servidor.should_exit = True
        hilo.join(10)


def espera(cosa, que: str, segundos: float = 20):
    fin = time.monotonic() + segundos
    while time.monotonic() < fin:
        if (r := cosa()):
            return r
        time.sleep(0.05)
    raise AssertionError(f"no pasó en {segundos} s: {que}")


class Agente:
    """Una instalación: `<base>/agente/agente.py`, con las grabaciones al lado."""

    def __init__(self, base: Path, programa: Path = AGENTE_040):
        self.base, self.carpeta = base, base / "agente"
        self.carpeta.mkdir(parents=True, exist_ok=True)
        shutil.copy(programa, self.carpeta / "agente.py")
        self.proceso = None

    @property
    def grabaciones(self) -> Path:
        return self.base / "grabaciones"

    def log(self) -> str:
        f = self.base / "agente.log"
        return f.read_text(encoding="utf-8") if f.exists() else ""

    def arrancar(self, hub: str, **entorno) -> "Agente":
        limpio = {k: v for k, v in os.environ.items() if not k.startswith("REUNIONES_")}
        self.proceso = subprocess.Popen(
            [sys.executable, str(self.carpeta / "agente.py")],
            env={**limpio, "REUNIONES_HUB": hub, "PYTHONPATH": str(FALSO), "PYTHONDONTWRITEBYTECODE": "1",
                 "PATH": f"{FALSO / 'bin'}:{os.environ['PATH']}",
                 "REUNIONES_CANDADO": str(self.base / "candado"), **entorno},
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return self

    def matar(self) -> None:
        """Como un cierre desde el Administrador de tareas: sin despedirse."""
        if self.proceso and self.proceso.poll() is None:
            self.proceso.kill()
            self.proceso.wait(10)
