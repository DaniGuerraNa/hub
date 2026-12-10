"""El juego de colores del hub y de sus módulos (C-0561, decisión 498).

Un solo catálogo para todo lo que se ve: la interfaz nueva del hub y los
módulos que se abren desde él (el Puente KVM, el estudio, el gimnasio…). Cada
juego son sus tokens con los nombres de siempre (`--lienzo`, `--superficie`,
`--acento`…), y nada más: ni medidas, ni radios, ni reglas propias.

Dos alcances, y ninguno pisa al otro:

- **Para todo** (`elegido_global`, `poner_global`): uno por instalación. Es
  el que ve un aparato que no ha elegido nada, en el hub y en cada módulo.
- **En este aparato**: en el hub, la cookie de `interfaz`; en cada módulo, su
  `localStorage`. Lo elige quien mira, y gana al de todo.

Los módulos no le piden nada al hub por HTTP: leen desde su servidor los
archivos que deja `exportar` en `HUB_HOME/colores/` y los sirven en su propio
origen. Una URL del hub dejaría al módulo sin estilo con el hub parado y le
rompería la cáscara sin red; una copia del catálogo en cada módulo se queda
atrás en cuanto entra un juego nuevo (C-0562).

- `juegos.css`: un bloque `[data-colores="<clave>"]` por juego (el de fábrica,
  con `:root,` delante). **Derivado**: se rehace cada vez que arranca
  `hub-web`, así que editarlo a mano no dura.
- `elegido.json`: `{"juego": "<clave>"}`. **Fuente**: sólo vive ahí; la copia
  diaria no lo lleva, y perderlo vuelve a Pizarra, que es como viene.

Se llama «colores» porque «estilo» ya es el catálogo de `estilos.py` (285),
«paleta» la de órdenes y «tema» el de las notas.
"""

from __future__ import annotations

import contextlib
import json
import os
import stat
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import config


@dataclass(frozen=True)
class Juego:
    """Un juego de colores: su nombre y sus tokens, en el orden en que se escriben."""

    nombre: str
    tokens: dict[str, str] = field(hash=False)

    @property
    def lienzo(self) -> str:
        """Lo único que hace falta fuera del CSS: el `theme-color`, que el
        navegador lee antes que la hoja."""
        return self.tokens["--lienzo"]


# ── Pizarra (C-0169) ─────────────────────────────────────────────────────────
# El juego que eligió el dueño: «la que menos cambia el juego actual». Es el
# de siempre afinado: el lienzo un punto menos negro (menos contraste duro en
# muchas horas), los tonos de atención menos saturados y el texto un pelo más
# bajo.
#
# `--borde` no venía en la maqueta, que casi no tiene rayas. El candidato era
# el tono de `--superficie2`, y medido no vale: sobre `--superficie2` da 1,00
# (las pastillas y los menús se quedaban sin contorno) y sobre `--superficie`
# 1,13 contra el 1,27 de la de siempre. Éste conserva sus dos proporciones:
# 1,38 sobre el lienzo y 1,27 sobre la superficie.
#
# `--texto-4`: el de la maqueta (#66748a) perdía contraste frente al de
# siempre: 3,83 sobre el lienzo contra 4,34. Éste lo iguala o lo mejora en las
# tres superficies: 4,47 sobre el lienzo, 4,13 sobre la superficie y 3,67
# sobre `--superficie2` (la de siempre, 4,34, 4,02 y 3,64).
_PIZARRA = {
    "--lienzo": "#11161d",
    "--lienzo-hondo": "#0c1016",   # lo que queda por debajo del lienzo: la barra del teléfono
    "--superficie": "#171e27",
    "--superficie2": "#1f2832",
    "--elevado": "#2a3441",
    "--velo": "rgba(6,9,13,.62)",
    "--borde": "#27313d",
    "--texto": "#e1e7ef",
    "--texto-2": "#b4c0d0",
    "--texto-3": "#8997ab",
    "--texto-4": "#717f95",
    "--acento": "#4fbcd4",
    "--acento-tinta": "#05222a",
    "--acento-hover": "#6fcde2",
    "--acento-suave": "rgba(79,188,212,.10)",   # dónde estás, sin gastar el acento sólido
    "--alerta": "#f09a9a",
    "--ok": "#7fcf9c",
    "--espera": "#f0b062",
    "--riesgo": "#f09a9a",
    "--neutro": "#8592a5",
}

# ── Brasa (C-0169, fase 1b) ──────────────────────────────────────────────────
# La opción A de la maqueta: superficies cálidas con un punto de ciruela y el
# acento albaricoque.
#
# Tres valores no son los de la maqueta, medidos con la vara de Pizarra:
# - `--borde` no venía: éste da 1,38 sobre el lienzo y 1,27 sobre la
#   superficie, las proporciones de la de siempre.
# - `--texto-4` era #6e6973, 3,46 sobre el lienzo: éste da 4,43, 4,10 y 3,68
#   en las tres superficies (Pizarra: 4,47, 4,13 y 3,67).
# - `--espera` era el mismo albaricoque del acento, y con él cada botón
#   principal parecía una alerta y «te pregunta» un enlace. Va a un mostaza:
#   es lo más lejos del acento que queda dentro de «ámbar = te espera».
_BRASA = {
    "--lienzo": "#141318",
    "--lienzo-hondo": "#0f0e12",
    "--superficie": "#1c1b21",
    "--superficie2": "#25242b",
    "--elevado": "#302e37",
    "--velo": "rgba(9,8,12,.62)",
    "--borde": "#2f2e36",
    "--texto": "#f0ebe5",
    "--texto-2": "#c6c0b9",
    "--texto-3": "#9a939c",
    "--texto-4": "#807a83",
    "--acento": "#f2b880",
    "--acento-tinta": "#2b1907",
    "--acento-hover": "#f7c999",
    "--acento-suave": "rgba(242,184,128,.10)",
    "--alerta": "#ee9d9d",
    "--ok": "#93cfa5",
    "--espera": "#e6c84f",
    "--riesgo": "#ee9d9d",
    "--neutro": "#8e8994",
}

#: El catálogo, cerrado. Un juego nuevo es su entrada aquí, con TODOS los
#: tokens del de fábrica (uno que faltara se heredaría de él: una pantalla
#: cálida con rayas frías). Todos oscuros (decisión 39).
JUEGOS: dict[str, Juego] = {
    "pizarra": Juego("Pizarra", _PIZARRA),
    "brasa": Juego("Brasa", _BRASA),
}
#: Con el que se pinta quien no ha elegido nada: el que eligió el dueño.
DE_FABRICA = "pizarra"


def valido(clave: object) -> bool:
    return isinstance(clave, str) and clave in JUEGOS


def _bloque(clave: str, juego: Juego) -> str:
    # Varias líneas y una declaración por línea: así lo cuentan y lo leen
    # `tests/test_css_componentes.py` y los módulos que buscan sus bloques.
    selector = f':root, [data-colores="{clave}"]' if clave == DE_FABRICA else f'[data-colores="{clave}"]'
    lineas = [f"  {token}: {valor};" for token, valor in juego.tokens.items()]
    # Son oscuros: que los controles del navegador (barras, selectores) lo sepan
    # también dentro de un módulo, donde la hoja del hub no está.
    lineas.append("  color-scheme: dark;")
    return selector + " {\n" + "\n".join(lineas) + "\n}"


def css() -> str:
    """Los bloques de todo el catálogo, el de fábrica el primero.

    El de fábrica lleva `:root,` delante: es lo que se ve si nadie pone
    `data-colores`. A igual peso gana el orden, así que los demás van detrás
    para poder pisarlo.
    """
    orden = [DE_FABRICA, *(c for c in JUEGOS if c != DE_FABRICA)]
    return "\n".join(_bloque(c, JUEGOS[c]) for c in orden)


def carpeta() -> Path:
    """`HUB_HOME/colores/`. Se lee `config.HUB_HOME` en cada llamada: los tests lo cambian."""
    return Path(config.HUB_HOME) / "colores"


def _leer(ruta: Path, tope: int = 4096) -> str | None:
    """El texto de un archivo normal pequeño, o `None`.

    Se lee en cada pantalla: sin seguir un enlace y sin bloquear al abrir,
    porque una tubería en su sitio colgaba la petición. Se mira el MISMO
    descriptor que se lee, y no más de lo que cabe.
    """
    try:
        fd = os.open(ruta, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return None
        datos = os.read(fd, tope + 1)
        return None if len(datos) > tope else datos.decode("utf-8")
    except (OSError, UnicodeDecodeError):
        return None
    finally:
        os.close(fd)


def elegido_global() -> str:
    """El juego «para todo» de esta instalación. Sin archivo, roto o con una
    clave que ya no está en el catálogo → el de fábrica: un archivo malo no
    puede dejar la interfaz sin colores."""
    try:
        datos = json.loads(_leer(carpeta() / "elegido.json") or "null")
    except ValueError:
        return DE_FABRICA
    clave = datos.get("juego") if isinstance(datos, dict) else None
    return clave if valido(clave) else DE_FABRICA


def _escribir(ruta: Path, texto: str) -> None:
    """Entero o nada: un módulo que lee a la vez ve el de antes o el nuevo,
    nunca medio archivo (lo que da un `write_text`, que trunca primero)."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=ruta.parent,
                                      prefix=ruta.name + ".", suffix=".tmp", delete=False)
    try:
        tmp.write(texto)
        tmp.flush()
        os.fsync(tmp.fileno())
        tmp.close()
        # Lo leen los servicios de los módulos, que son del mismo usuario; no
        # hay nada que esconder, pero sí nada que escribir desde fuera.
        os.chmod(tmp.name, 0o644)
        os.replace(tmp.name, ruta)
    except BaseException:
        with contextlib.suppress(OSError):
            os.unlink(tmp.name)
        raise


CABECERA = """/* Los juegos de colores del hub, para sus módulos.
   Lo escribe hub-web al arrancar y al elegir colores «para todo»: no lo
   edites, se rehace. El que eligió el hub está en elegido.json. */
"""


def exportar() -> Path:
    """Deja `juegos.css` en `HUB_HOME/colores/` y devuelve la carpeta.

    No toca `elegido.json`: es la fuente, y sin él los módulos ya caen en el
    de fábrica igual que el hub.
    """
    destino = carpeta()
    _escribir(destino / "juegos.css", CABECERA + css() + "\n")
    return destino


def poner_global(clave: str) -> None:
    """Elige el juego «para todo». Una clave fuera del catálogo no se guarda."""
    if not valido(clave):
        raise ValueError(f"no hay ningún juego de colores «{clave}»")
    _escribir(carpeta() / "elegido.json", json.dumps({"juego": clave}) + "\n")
    # Tras elegir, el catálogo que leen los módulos tiene que estar: si el hub
    # arrancó sin poder escribirlo, éste es el segundo intento.
    exportar()
