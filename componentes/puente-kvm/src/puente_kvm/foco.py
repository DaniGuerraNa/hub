"""Mirar antes de teclear, exigido por el puente y no sólo pedido (C-0533 del hub).

El 1-dic, en un Mac de verdad, Claude encadenó clic en una pestaña, Cmd+F, Cmd+A
y un patrón sin mirar entre medias. La pestaña aún cargaba, el buscador no se
abrió, Cmd+A seleccionó el archivo entero y el patrón lo sustituyó; el editor
(Databricks) guarda solo. La regla 2 de su `CLAUDE.md` ya decía «mira antes de
teclear»: una regla escrita se puede saltar con prisa; ésta no.

Dos preguntas sobre cada atajo, con su forma canónica (`hid.Pulsacion`, así
«command+A» y «cmd+a» son lo mismo):

- ¿**pide mirar**? Lo que puede escribir, borrar o cambiar dónde se escribe
  (teclear, Cmd+A, Enter, Tab, Retroceso, pegar…) sólo va si Claude ha mirado
  la pantalla desde lo último que pudo mover el foco. La lista es de lo que
  **no** lo pide: moverse, buscar, copiar, deshacer y Esc no estropean nada.
- ¿**mueve el foco**? Tras un clic o un atajo así, lo visto antes ya no vale.
  Moverse por el texto, Cmd+A y copiar dejan el foco donde estaba.
"""
from __future__ import annotations

from . import hid

_FLECHAS = {hid.TECLAS[t] for t in ("up", "down", "left", "right")}
_NAVEGAR = _FLECHAS | {hid.TECLAS[t] for t in ("pageup", "pagedown", "home", "end")}
_HORIZONTAL = {hid.TECLAS["left"], hid.TECLAS["right"]}


def _moverse(p: hid.Pulsacion) -> str | None:
    """«libre» si sólo mueve el cursor o selecciona; «salta» si no escribe pero
    puede llevar el foco a otro sitio; None si no es moverse.

    Con modificadores, moverse deja de ser inofensivo (lo vio el revisor): en
    el editor de Databricks ⌥↑/⌥↓ mueven la línea y ⇧⌥↓ la duplica, y
    Ctrl+←/→ cambia de Escritorio. Libres sólo: sin nada o con ⇧, y ⌥(⇧)←/→,
    que salta de palabra en palabra. ⌘ con una flecha no escribe, pero en el
    Finder ⌘↓ abre lo seleccionado: no pide mirar y mueve el foco."""
    if p.tecla not in _NAVEGAR:
        return None
    m = p.modificadores
    if m & ~hid.SHIFT == 0:
        return "libre"
    if m & ~hid.SHIFT == hid.ALT and p.tecla in _HORIZONTAL:
        return "libre"
    if m & ~hid.SHIFT == hid.GUI and p.tecla in _FLECHAS:
        return "salta"
    return None


#: Lo que no puede estropear un archivo, esté donde esté el foco: abre o
#: recorre el buscador, copia, deshace una vez (que es justo con lo que se
#: arregla un error) o cierra lo abierto.
NO_PIDEN_MIRAR = frozenset({"escape", "cmd+f", "cmd+g", "cmd+shift+g", "cmd+c", "cmd+z", "cmd+shift+z", "cmd+tab"})

#: Deshacer muchas veces en el editor equivocado deshace el trabajo de la
#: persona, y el editor lo guarda solo.
DESHACER = frozenset({"cmd+z", "cmd+shift+z"})

#: No cambian dónde está el foco.
NO_MUEVEN_EL_FOCO = frozenset({"cmd+a", "cmd+c"})


def pide_mirar(atajo: str, veces: int = 1) -> bool:
    """Si el atajo puede escribir o borrar donde esté el foco. Uno que no se
    entiende lo rechaza después `hid`; aquí cuenta como que pide mirar."""
    try:
        p = hid.combinacion(atajo)
    except ValueError:
        return True
    if _moverse(p):
        return False
    nombre = str(p)
    if nombre in DESHACER and veces > 1:
        return True
    return nombre not in NO_PIDEN_MIRAR


def mueve_el_foco(atajo: str) -> bool:
    try:
        p = hid.combinacion(atajo)
    except ValueError:
        return False
    if _moverse(p) == "libre":
        return False
    return str(p) not in NO_MUEVEN_EL_FOCO


def motivo(ultimo: str) -> str:
    """Lo que se le dice a Claude cuando no ha mirado."""
    return (f"Antes de teclear, mira la pantalla: desde lo último que pudo mover el foco ({ultimo}) no la "
            "has visto, y lo que teclees iría a donde esté el foco, quizá el editor (un Cmd+A ahí selecciona "
            "el archivo entero). Haz ver_pantalla —basta la zona donde esperas el foco—, comprueba que está "
            "donde crees y vuelve a intentarlo.")
