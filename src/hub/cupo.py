"""El reparto de la máquina entre las sesiones de Claude que están trabajando
(C-0611, C-0612 y C-0616, decisiones 535, 536 y 539).

El dueño pone **un límite global** de memoria y el hub lo reparte según la
prioridad de cada equipo (`parte`). Una que trabaja sola se lleva todo; al
ponerse otra, se divide. Quién vigila que se respete es `hub.vigilancia`.

**Los subagentes no tienen un número.** Lo que pesa es lo que abren, no ellos
(medido: un Claude con uno trabajando, 218 MB): cada sesión lanza los que
necesite mientras quepan en su memoria, y `ganchos/cupo.py` sólo frena al que no
cabe. Cuántos hay es información. Desde una sesión:

    python -P -m hub.cupo           cómo vas de memoria y cuántos tienes
"""

from __future__ import annotations

import json
import os
import shlex
import sqlite3
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

from . import config, juego, maquina
from .ganchos import cupo as gancho
from .reloj import instante

def archivo() -> Path:
    """Lo que lee el hook."""
    return config.HUB_HOME / "encendido" / "cupo.json"


#: Lo que pesa cada prioridad al repartir (`equipo.prioridad`). Sin equipo, normal.
PESOS = {3: 3, 2: 2, 1: 1}
NORMAL = 2
#: Una que acaba su turno sigue contando este rato: entre un mensaje y el
#: siguiente no se le da su parte a otra.
SIGUE_S = 600
#: Al abrirse también cambia de estado: eso no es haber trabajado.
ABRE_S = 30


def pesos(con: sqlite3.Connection) -> dict[str, int]:
    return {f["sesion"]: PESOS.get(f["prioridad"], NORMAL) for f in con.execute(
        "SELECT s.sesion, e.prioridad FROM equipo_sesion s JOIN equipo e ON e.id = s.equipo_id")}


def trabajando(sesiones: dict[str, dict[str, Any]]) -> set[str]:
    """Las que están en un turno, con algo de fondo o con subagentes, y las que
    lo estaban hace un momento. Los agentes del hub no entran al reparto. Sale
    entero de lo que Claude Code apunta: el latido y la web ven lo mismo."""
    def hace(x: dict[str, Any]) -> bool:
        desde, abierta = x.get("estado_desde"), x.get("abierta_desde")
        if not desde or not abierta:
            return False
        desde = instante(desde).timestamp()
        return time.time() - desde < SIGUE_S and desde - instante(abierta).timestamp() > ABRE_S

    return {s for s, x in sesiones.items() if x["viva"] and not del_hub(x) and (x.get("estado") in ("busy", "shell", "waiting") or hace(x))}


def del_hub(sesion: dict[str, Any]) -> bool:
    return bool(sesion.get("carpeta")) and Path(sesion["carpeta"]).is_relative_to(config.HUB_HOME)


def parte(total: float, sesion: str | None, activas: set[str], peso: dict[str, int]) -> float:
    """Lo que le toca a esa, contándola como si trabajara: quien pregunta va a
    empezar. Sin sesión, a una nueva."""
    suyo = peso.get(sesion or "", NORMAL)
    return total * suyo / (suyo + sum(peso.get(s, NORMAL) for s in activas if s != sesion))


def orden() -> str:
    casa = "" if config.HUB_HOME == Path.home() / ".local/share/hub" else f"HUB_HOME={shlex.quote(str(config.HUB_HOME))} "
    return f"{casa}{shlex.quote(str(Path(sys.prefix) / 'bin' / 'python'))} -P -m hub.cupo"


def publicar(con: sqlite3.Connection) -> bool:
    """Lo deja donde lo lee el hook, sólo si cambió. En el latido y tras cada
    cambio del dueño."""
    pc = maquina.memoria_pc(con)
    texto = json.dumps({"formato": 2, "orden": orden(),
                        # Lo que Windows tiene libre o dado a Linux (537): el hook le resta lo que Linux use entonces.
                        "pc": pc and {"suma_mb": pc["libre"] + pc["dada"] - juego.reserva_mb(con), "total_mb": pc["total"], "medido": instante(pc["medido_en"]).timestamp()}}, sort_keys=True)
    try:
        if archivo().read_text(encoding="utf-8") == texto:
            return False
    except OSError:
        pass
    archivo().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=archivo().parent, prefix="cupo.")      # nace 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, archivo())
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True


def decir(sesion: str) -> str:
    """Cómo va esa sesión, con lo mismo que mirará el hook. Sin sesión, todas."""
    from . import recursos

    vivos = {s: len(gancho.en_marcha(s, desde)) for s, desde in gancho.abiertas().items()}
    entre = f"entre todas las sesiones hay {sum(vivos.values())}"
    if not sesion:
        return f"Subagentes: sin límite de número; el límite es la memoria. Ahora {entre}."
    carpeta = str(archivo().parent)
    no = gancho.no_cabe(gancho.leer(str(archivo())) or {}, carpeta, sesion)
    ram = gancho.leer(str(archivo().with_name("ram.json"))) or {}
    va = (recursos.de_sesiones(0).get(sesion) or {}).get("mb")
    parte_ = ((ram.get("sesiones") or {}).get(sesion) or {}).get("parte") or ram.get("parte") or ("Memoria: sin repartir." if va is None else "Memoria:")
    return (f"{parte_}{'' if va is None else f' Vas en {va / 1024:.1f} GB.'.replace('.', ',', 1)}\n"
            f"Subagentes: sin límite de número. Tienes {vivos.get(sesion, 0)} en marcha; {entre}. "
            + ("Caben más mientras te quede memoria." if not no else f"Ahora no lances más: {no}." if not gancho.es_el_primero(sesion, carpeta) else f"Ahora lanza sólo uno: {no}."))


def main() -> int:
    print(decir(os.environ.get("CLAUDE_CODE_SESSION_ID", "")))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
