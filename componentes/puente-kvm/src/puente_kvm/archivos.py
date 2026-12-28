"""Pasar un archivo entre la persona y su Claude, por el Intercambio del hub
(decisión 543 del hub, C-0632).

Ella puede estar lejos de esta PC, con sólo el teléfono. Claude le deja un
archivo suyo de `trabajo/` en el Intercambio (`dejar_archivo`), ella lo baja
con el teléfono y lo manda al Mac como quiera; o lo sube ella al Intercambio,
eligiendo «Puente KVM · para Claude», y Claude lo copia a `trabajo/archivos/`
(`recoger_archivo`). Al Mac no se sube ni se le baja nada desde aquí.

Quien guarda, lista y sirve es el hub (`movil.al_hub`): el puente no conoce su
carpeta. Aquí se decide qué puede salir —un archivo de `trabajo/`, y sólo de
ahí— y dónde cae lo que entra. Las reuniones viven fuera de `trabajo/`, así que
no pueden salir por aquí.

Y la persona ve, baja y sube esos mismos archivos sin salir del puente (decisión
544 del hub, C-0633): `/api/archivos`, sólo esas dos carpetas y sin borrar.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import config

RUTA_HUB = "/api/intercambio/puente"
#: Las dos carpetas, como las llama el hub en sus rutas (544).
CARPETAS = ("de-claude", "para-claude")
#: El límite del Intercambio del hub: se mira antes de leer el archivo entero.
LIMITE = 64 * 1024 * 1024
#: Lo que se tarda como mucho en pasar 64 MB por loopback y escribirlos.
ESPERA_S = 60.0
#: Lo que el formulario de una subida añade al archivo: separadores y cabeceras.
MARGEN_FORMULARIO = 16 * 1024
#: Los nombres que da el hub, ya limpios. Otra cosa no se le pide ni se escribe.
_NOMBRE = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,130}")


class NoSePuede(ValueError):
    """Ese archivo no sale o no entra, y por qué, dicho para Claude."""


def carpeta() -> Path:
    return config.trabajo() / "archivos"


def para_dejar(ruta: object) -> Path:
    """El archivo de `trabajo/` que se va a dejar. Sigue enlaces y `..`: lo que
    cuenta es adónde lleva. Esta herramienta no pregunta, y sin esta puerta
    saldría cualquier archivo del equipo."""
    if not isinstance(ruta, str) or not ruta.strip():
        raise NoSePuede("falta la ruta del archivo")
    p = Path(ruta.strip()).expanduser()
    if not p.is_absolute():
        p = config.espacio() / p
    real = p.resolve()
    if not real.is_relative_to(config.trabajo().resolve()):
        raise NoSePuede(f"sólo dejo archivos de {config.trabajo()}: si lo hiciste tú, cópialo ahí")
    if not real.is_file():
        raise NoSePuede(f"no hay ningún archivo en {ruta}")
    tamano = real.stat().st_size
    if not tamano:
        raise NoSePuede("ese archivo está vacío")
    if tamano > LIMITE:
        raise NoSePuede(f"pesa {tamano / 1024 / 1024:.0f} MB y el Intercambio admite {LIMITE // 1024 // 1024} MB")
    return real


def nombre_valido(nombre: object) -> bool:
    return isinstance(nombre, str) and bool(_NOMBRE.fullmatch(nombre))


def guardar(nombre: str, datos: bytes) -> Path:
    """Lo que ella subió, en `trabajo/archivos/`, sin pisar uno de antes."""
    if not nombre_valido(nombre):
        raise NoSePuede("ese nombre no es de un archivo del Intercambio")
    base = carpeta()
    base.mkdir(parents=True, exist_ok=True)
    tronco, punto, extension = nombre.partition(".")
    for n in range(1, 1000):
        destino = base / (nombre if n == 1 else f"{tronco}-{n}{punto}{extension}")
        try:
            with destino.open("xb") as f:
                f.write(datos)
            return destino
        except FileExistsError:
            continue
    raise NoSePuede(f"hay demasiados archivos llamados «{nombre}» en {base}")


def lista(datos: object, clave: str = "archivos") -> list[dict]:
    """La del hub, con sólo lo que hace falta y con nombres que valen."""
    crudos = datos.get(clave) if isinstance(datos, dict) else None
    return [{"nombre": a["nombre"], "bytes": a.get("bytes"), "cuando": a.get("cuando")}
            for a in crudos if isinstance(a, dict) and nombre_valido(a.get("nombre"))] if isinstance(crudos, list) else []
