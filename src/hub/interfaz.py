"""Qué interfaz ve cada aparato: la de siempre o la nueva, en vista previa (C-0169).

La interfaz nueva entra detrás de un interruptor **por aparato y apagado de
fábrica**: una cookie con una lista cerrada de valores. Sin ella —o con un
valor que no se conoce— se sirve la de siempre, sin un byte de diferencia.
Así se puede probar en el teléfono sin tocar el PC, y volver atrás es borrar
una cookie, no deshacer un despliegue.

No es un ajuste de `secretario.yml` ni de la base: la interfaz no es de
ningún módulo, y lo que elige un aparato no tiene por qué valer para otro.

🔴 **Módulo hoja, con fecha de salida.** Cuando el dueño dé por buena la
interfaz nueva pantalla a pantalla, la de siempre se retira y con ella este
módulo, el entorno doble de `web.py`, `POST /interfaz` y el bloque del pie de
la guía. Nada más debería importar de aquí. El catálogo de colores vive en
`colores.py` (C-0561): aquí sólo queda la cookie con que un aparato elige el
suyo, y `POST /interfaz/colores` no se retira con la de siempre.
"""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path

from . import colores

COOKIE = "hub_interfaz"
CLASICA = "clasica"
NUEVA = "nueva"
#: Lista cerrada: lo que no esté aquí no se guarda ni se obedece.
INTERFACES = (CLASICA, NUEVA)

#: Lo que dura la elección en un aparato. Larga a propósito: quien la enciende
#: no quiere que se le apague sola al mes; se apaga con su botón.
DIAS_DE_COOKIE = 365


COOKIE_COLORES = "hub_colores"
#: El catálogo es el de todo el hub y sus módulos (`colores.JUEGOS`, decisión
#: 498): estos nombres quedan para quien ya los usaba.
Juego = colores.Juego
COLORES = colores.JUEGOS
DE_FABRICA = colores.DE_FABRICA

_PLANTILLAS = Path(__file__).parent / "templates"


def carpeta(interfaz: str) -> Path:
    """Dónde viven las plantillas que una interfaz pone por delante de las de siempre."""
    return _PLANTILLAS / interfaz


def disponible() -> bool:
    """¿Están las plantillas de la interfaz nueva en esta instalación?

    Viaja con lo que se publica (C-0454), pero una copia a la que le falten
    sus plantillas no puede dar un 500 al buscarlas: donde no están, el
    interruptor no se ofrece y la cookie no se obedece.
    """
    return (carpeta(NUEVA) / "base.html").is_file()


def valida(valor: object) -> bool:
    return isinstance(valor, str) and valor in INTERFACES


def elegida(cookies: Mapping[str, str] | None) -> str:
    """La interfaz de este aparato. Ausente, desconocida o no instalada → la de siempre."""
    valor = (cookies or {}).get(COOKIE)
    return NUEVA if valor == NUEVA and disponible() else CLASICA


def colores_validos(valor: object) -> bool:
    return colores.valido(valor)


def colores_del_aparato(cookies: Mapping[str, str] | None) -> str | None:
    """Lo que eligió este aparato por su cuenta, o `None` si sigue al de todo."""
    valor = (cookies or {}).get(COOKIE_COLORES)
    return valor if colores_validos(valor) else None


def colores_elegidos(cookies: Mapping[str, str] | None) -> str:
    """El juego de colores de este aparato: el suyo, y sin él (o con uno que
    no se conoce) el «para todo» de la instalación (C-0561).

    Sólo lo mira la interfaz nueva: con la de siempre ni la cookie ni el de
    todo pintan nada.
    """
    return colores_del_aparato(cookies) or colores.elegido_global()
