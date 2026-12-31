"""Las tomas de una reunión: si el agente se reinicia mientras graba, sigue en
otro archivo (`reunion-2.wav`, `micro-2.wav`) en vez de pisar el primero
(C-0583 del hub). Aquí se sabe cuáles hay y en qué segundo de la reunión
empieza cada una.

Se unen al leerlas, sin escribir un archivo nuevo: así no se borra ninguna, no
hace falta el doble de disco y no se topa con los 4 GB de un WAV.
"""
import re
from pathlib import Path

from . import carpeta

PISTAS = ("reunion", "micro")
_ARCHIVO = re.compile(r"(reunion|micro)(?:-(\d+))?\.(wav|opus)")


def nombres(c: Path, pista: str | None = None) -> list[str]:
    """Las pistas que hay, sin extensión y en orden: `reunion`, `reunion-2`, `micro`…"""
    hay = {(PISTAS.index(m[1]), int(m[2] or 1)) for p in c.iterdir() if (m := _ARCHIVO.fullmatch(p.name))
           and pista in (None, m[1])}
    return [PISTAS[i] if n == 1 else f"{PISTAS[i]}-{n}" for i, n in sorted(hay)]


def cuando(c: Path) -> dict[int, tuple[float, float | None]]:
    """`{toma: (inicio, fin)}` en hora del reloj, de `meta.json`. Sin `tomas`
    —lo normal— hay una, que es la reunión entera."""
    meta = carpeta.leer(c / "meta.json") or {}
    if not meta.get("tomas"):
        return {1: (float(meta["inicio"]), meta.get("fin"))} if meta.get("inicio") is not None else {}
    return {int(t["n"]): (float(t["inicio"]), t.get("fin")) for t in meta["tomas"]}


def de(c: Path, pista: str) -> list[tuple[Path, float]]:
    """`[(archivo, segundo en que empieza)]` de una pista, en orden."""
    from .comprimir import audio, duracion
    horas = cuando(c)
    inicio = min((i for i, _ in horas.values()), default=0.0)
    out: list[tuple[Path, float]] = []
    for nombre in nombres(c, pista):
        ruta = audio(c, nombre)
        n = int(nombre.partition("-")[2] or 1)
        if n in horas:
            desfase = horas[n][0] - inicio
        elif out:       # sin su hora (un meta.json rehecho): detrás de la anterior
            desfase = out[-1][1] + max(0.0, duracion(out[-1][0]))
        else:
            desfase = 0.0
        out.append((ruta, max(0.0, desfase)))
    return out
