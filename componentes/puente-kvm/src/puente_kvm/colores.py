"""Los colores del puente: los del hub, leídos de su carpeta y servidos desde aquí.

Decisión 498 del hub (C-0561): el hub y sus módulos tienen un solo catálogo de
juegos de colores. El hub lo deja en `HUB_HOME/colores/`:

- `juegos.css`: un bloque `[data-colores="<clave>"]` por juego con sus tokens
  (`--lienzo`, `--superficie`, `--texto`, `--acento`…), los mismos nombres que
  usa `app.css`;
- `elegido.json`: `{"juego": "<clave>"}`, el que eligió quien usa el hub
  «para todo».

El puente los lee desde su servidor —nunca el navegador de la carpeta del hub,
ni pidiéndoselos al hub por HTTP— y los sirve en su propio origen
(`/colores.css`, y `/movil/colores.css` en el puerto del teléfono): así se ve
igual con el hub parado. Si el hub no los ha dejado (no está, o es de antes),
se usa la copia de Pizarra que trae el puente. Aquí nunca se escribe.

Cada aparato puede elegir los suyos (Ajustes → Colores, o al pie de la página
del teléfono): «Los del hub» —de fábrica— o uno del catálogo. Lo elegido vive
en el navegador (`localStorage`, `puente-colores`), no aquí.
"""

from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path

AQUI = Path(__file__).parent
COPIA = AQUI / "static" / "colores-pizarra.css"
DE_FABRICA = "pizarra"
#: Un catálogo de colores no pasa de unas decenas de KB: más es otro archivo.
TOPE = 256 * 1024
_JUEGO = re.compile(r'\[data-colores="([a-z0-9][a-z0-9-]{0,30})"\]')


def carpeta() -> Path:
    """`HUB_HOME/colores/`. `HUB_HOME` llega por el entorno del servicio; sin él,
    el sitio de siempre del hub."""
    hub = os.environ.get("HUB_HOME") or str(Path.home() / ".local/share/hub")
    return Path(hub).expanduser() / "colores"


#: Lo único que puede traer la hoja: bloques de tokens con su selector, y
#: comentarios. Ni `<` (va dentro de `<style>` en otros módulos), ni `@import`,
#: ni `url(`, ni una regla que no sea de tokens.
_COMENTARIO = re.compile(r"/\*.*?\*/", re.S)
_HOJA_VALIDA = re.compile(
    r'\s*(?:(?::root\s*,\s*)?\[data-colores="[a-z0-9][a-z0-9-]{0,30}"\]\s*\{'
    r"(?:\s*(?:--[a-z0-9-]+\s*:\s*[#a-zA-Z0-9(),.%\s-]+|color-scheme\s*:\s*(?:dark|light))\s*;)*"
    r"\s*\}\s*)+")


def leer(ruta: Path, tope: int) -> str | None:
    """El texto de `ruta` si es un archivo normal de como mucho `tope` bytes.

    Sin seguir un enlace (un enlace a otro archivo lo serviría entero, también
    al teléfono) y sin quedarse colgado en una tubería: se abre sin bloquear,
    se mira el MISMO descriptor que se lee, y no se lee más de lo que cabe.
    """
    try:
        fd = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        datos = b""
        while len(datos) <= tope:
            trozo = os.read(fd, tope + 1 - len(datos))
            if not trozo:
                break
            datos += trozo
        return None if len(datos) > tope else datos.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        os.close(fd)


def valida(texto: str) -> bool:
    """¿Es sólo bloques `[data-colores="clave"] { --token: valor; … }`?"""
    if "<" in texto or "@" in texto or "url(" in texto.lower() or "\\" in texto:
        return False
    return bool(_HOJA_VALIDA.fullmatch(_COMENTARIO.sub("", texto)))


def hoja() -> str:
    """La hoja de juegos del hub si es un archivo normal, cabe y sólo trae
    bloques de tokens; si no, la copia."""
    texto = leer(carpeta() / "juegos.css", TOPE)
    if texto is not None and valida(texto):
        return texto
    return COPIA.read_text(encoding="utf-8")


def juegos(texto: str | None = None) -> list[str]:
    """Las claves de los juegos de la hoja, en su orden y sin repetir."""
    return list(dict.fromkeys(_JUEGO.findall(texto if texto is not None else hoja())))


def elegido(claves: list[str]) -> str:
    """El que eligió el hub, si está en la hoja; si no, Pizarra (o el primero)."""
    try:
        datos = json.loads(leer(carpeta() / "elegido.json", 4096) or "null")
        if isinstance(datos, dict) and datos.get("juego") in claves:
            return datos["juego"]
    except ValueError:
        pass
    return DE_FABRICA if DE_FABRICA in claves or not claves else claves[0]


def nombre(clave: str) -> str:
    return clave.replace("-", " ").capitalize()


def para_la_pagina() -> dict:
    """Lo que pinta `<html>`: el del hub y los que se pueden elegir aquí."""
    claves = juegos()
    return {"hub": elegido(claves), "juegos": [{"clave": c, "nombre": nombre(c)} for c in claves],
            "claves": " ".join(claves)}
