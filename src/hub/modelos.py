"""Qué modelo usa cada cosa que el hub arranca.

Está en un módulo propio porque es una **política**, no un detalle de cada
sitio: lo que el hub lanza no elige modelo por su cuenta, y quien quiera saber
con qué corre su máquina mira aquí, no cinco archivos.

🔴 **Nada que arranque el hub pasa de Sonnet, salvo el orquestador** (257). Sembrar la capa base, aplicar un
kit o crear un proyecto es trabajo mecánico —copiar archivos declarados, escribir
un `kits.yml`, medir deriva—, y decisión suya: *«nada del hub debería usar más de
sonnet, las operaciones no son complejas»*. Un modelo más caro ahí no hace el
trabajo mejor; sólo lo hace más caro y más lento.

🔴 **Y nunca se hereda el modelo del entorno.** `claude` sin `--model` toma el
`"model"` de `~/.claude/settings.json`, que es un ajuste del USUARIO para SUS
ventanas. Medido el 2026-09-03: con `"model": "fable"` ahí, cada ventana que
abría el hub nacía en `claude-fable-5-1` sin que nada lo dijera, y una de ellas
murió antes de empezar con «*There's an issue with the selected model (fable)*».
Un agente que el hub lanza y nadie mira no puede depender de un ajuste que
cambia por fuera.

Va el **id exacto** y no el alias (decisión 91): el alias `sonnet` resolvió unas
veces a Sonnet 4.6 y otras a Sonnet 5 en la misma tarde, y son ventanas de 200k y
de 1M. El fallo de arriba lo dio precisamente un alias.
"""

from __future__ import annotations

import json
import re
import shlex
from dataclasses import dataclass, field

#: El que usan los agentes que lanza el hub (crear proyecto, aplicar kit, …).
AGENTE = "claude-sonnet-5"

# 🔴 La excepción, y con su fecha (decisión 257). El techo de Sonnet se puso
# cuando lo que el hub arrancaba era mecánico; el orquestador no lo es —parte
# una tarea en pasos, decide y le pide trabajo a las sesiones—, y las sesiones
# que abre hacen trabajo real de proyecto. Lo dijo él el 2026-09-22: *«esto sí
# necesita opus, no puede usar sonnet; esa regla era porque el alcance del hub
# en ese momento no era tan grande»*. Sigue siendo id exacto (decisión 91).
ORQUESTADOR = "claude-opus-5-5"
SESION_ORQUESTADA = "claude-opus-5-5"

#: El asistente. Mismo techo, decisión propia (74): *«por ahora dejemos sonnet
#: para el asistente, y vemos qué tal se comporta»*.
ASISTENTE = "claude-sonnet-5"

#: Lo que el hub puede arrancar. Es un TECHO, no un catálogo: que un modelo no
#: esté aquí no significa que no exista, significa que el hub no lo lanza.
#: Añadir uno por encima de Sonnet es una decisión suya, no un descuido.
PERMITIDOS = frozenset(
    {
        "claude-sonnet-5",
        "claude-sonnet-4-6",
        "claude-haiku-4-5",
        "claude-opus-5-5",
    }
)


# Lo que el orquestador puede elegir para una sesión, y con qué esfuerzo. Lo
# decide él (decisión 268): *«dale la facultad de cambiar el modelo y el effort
# cuando lo vea necesario»*. El techo sigue siendo `PERMITIDOS`.
ESFUERZOS = ("low", "medium", "high", "xhigh", "max")
ESFUERZO_SESION_ORQUESTADA = "high"

# 🔴 Lo que el hub lanza SÓLO si el dueño lo pide por su nombre (decisión
# 405, 2026-11-11): *«quería que usara fable 5.2 para una investigación»*.
# Va aparte de `PERMITIDOS` a propósito: ahí lo heredarían el orquestador
# (sesiones de proyecto en un modelo que nadie eligió) y `modelos.yml`, y el
# techo existe para que un modelo por encima sea decisión suya (149). Sólo lo
# acepta `resolver(…, a_peticion=True)`; `bandera` y `linea_claude`, nunca.
# Que lo pidió él lo comprueba quien llama, con él en la conversación
# (`secretario.herramientas._nombrado`). Medido el 11-nov: pide Claude Code
# 2.1.322; la 2.1.280 lo rechaza (`unrecognized_model`) y su alias `fable`
# resolvía a 5-1.
A_PETICION = frozenset({"claude-fable-5-2"})

#: Los alias que acepta `./orq`, para que el orquestador no tenga que saberse
#: el id. Se traducen aquí al id exacto (decisión 91): el alias nunca llega a
#: `claude`. `fable` lo traduce el hub y no la CLI por lo mismo: la 2.1.280 lo
#: mandaba a la 5-1. Que esté aquí no lo deja lanzar: lo para `bandera`.
ALIAS = {"opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5", "haiku": "claude-haiku-4-5",
         "fable": "claude-fable-5-2"}

#: Para qué sirve cada uno, en una línea: lo lee el modelo del secretario al
#: elegir (405). Es la única descripción; otra lista sería otro catálogo.
PARA_QUE = {
    "haiku": "rápido y barato: un dato concreto, una sola fuente",
    "sonnet": "comparar varias fuentes o resumir algo con matices",
    "opus": "análisis de verdad: pros y contras, consecuencias, un plan",
    "fable": "el más capaz, y el que más gasta: sólo si el dueño lo pide por su nombre",
}

# 🔴 A qué porcentaje de la ventana compacta solo lo que arranca el orquestador
# (decisión 267). Por omisión Claude Code espera casi al borde: la sesión de
# la sesión de un proyecto llegó al 96 % sin compactar tras siete horas, y el
# dueño la paró: *«a partir de un umbral de 70 el contexto ya es demasiado y
# puede dar errores»*. Medido el 2026-10-16 en 2.1.280: con la variable a 4 el
# auto-compact saltó al 5-6 %.
COMPACTAR_AL = 70


def entorno_de_sesion() -> dict[str, str]:
    """Las variables con las que nace cada `claude` que arranca el orquestador."""
    return {"CLAUDE_AUTOCOMPACT_PCT_OVERRIDE": str(COMPACTAR_AL)}


def resolver(modelo: str, *, a_peticion: bool = False) -> str:
    """Alias o id → id exacto, comprobado contra el techo. Con `a_peticion`
    (el dueño lo nombró, 405) vale también uno de `A_PETICION`."""
    modelo = ALIAS.get((modelo or "").strip().lower(), (modelo or "").strip())
    if a_peticion and modelo in A_PETICION:
        return modelo
    bandera(modelo)
    return modelo


def alias_de(modelo: str) -> str:
    """El alias de un id exacto («claude-fable-5-2» → «fable»), o "" si no tiene."""
    return next((a for a, m in ALIAS.items() if m == modelo), "")


def legible(modelo: str) -> str:
    """El id como lo diría una persona: «claude-fable-5-2» → «Fable 5.2»."""
    partes = (modelo or "").removeprefix("claude-").split("-")
    return f"{partes[0].capitalize()} {'.'.join(partes[1:])}".strip() if partes[0] else ""


def bandera_esfuerzo(esfuerzo: str) -> str:
    if esfuerzo not in ESFUERZOS:
        raise ValueError(f"esfuerzo «{esfuerzo}» no válido. Válidos: {', '.join(ESFUERZOS)}")
    return f"--effort {esfuerzo}"


def bandera(modelo: str) -> str:
    """`--model <id>`, listo para pegar en una línea de comandos.

    Se comprueba contra `PERMITIDOS` aquí y no en quien llama: un modelo que se
    cuele por un parámetro tiene que morir en el mismo sitio que uno cableado.
    """
    if modelo not in PERMITIDOS:
        raise ValueError(
            f"el hub no arranca «{modelo}»: fuera de la política de modelos. "
            f"Permitidos: {', '.join(sorted(PERMITIDOS))}"
            + (" (ése sólo si el dueño lo pide por su nombre al secretario, 405)" if modelo in A_PETICION else "")
        )
    return f"--model {shlex.quote(modelo)}"


# ── La línea de `claude` (decisión 340) ─────────────────────────────────────
#
# Ocho sitios la armaban cada uno a su manera: tres metían su propio
# `env PATH=` además del de tmux, tres convertían el umbral de compactar en
# texto a mano, sólo uno validaba el `--resume` y uno podía sacar dos
# `--permission-mode`. Ahora la arma esto y nadie más
# (`test_solo_modelos_arma_la_linea_de_claude`).
#
# 🔴 **El PATH no es de la línea**: es de las primitivas de tmux
# (`tmux.con_entorno`, decisiones 81 y 339). Si la línea lo pusiera también,
# saldría dos veces, que es justo lo que se quitó.

#: Sin `--model`: sólo las ventanas del DUEÑO (sus slots y restaurar), que
#: eligen modelo él desde sus ajustes (decisión 149). Lo que el hub lanza solo
#: lleva siempre un id de `PERMITIDOS`.
HEREDA = None

#: Lo que acepta `--permission-mode`. `manual` lo rechaza la 2.1.112 (231):
#: está sólo porque `ajustar` repite el modo que midió en un proceso que ya
#: lo aceptó; ningún arranque nuevo del hub lo usa.
MODOS_PERMISO = ("default", "manual", "acceptEdits", "auto", "dontAsk", "plan", "bypassPermissions")

# El id que llega a una terminal es un UUID comprobado, no texto de la base.
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def es_sesion(sesion: str | None) -> bool:
    """Si es el id de una conversación de Claude Code. La única comprobación:
    la usan reanudar, la lista de conversaciones, el muestreo y los
    transcripts, que lo usan como nombre de archivo (C-0092)."""
    return bool(sesion) and bool(_UUID.match(sesion))


@dataclass(frozen=True)
class LineaClaude:
    """El comando y su entorno, por separado.

    Al lanzar, quien llama suma `entorno` al PATH y se lo da a la primitiva de
    tmux, que lo pone en un único `env`. Lo que se GUARDA en un slot (267) es
    `completa()`, para que una restauración lo vuelva a poner."""
    comando: str
    entorno: dict[str, str] = field(default_factory=dict)

    def completa(self) -> str:
        from . import tmux
        return tmux.con_entorno(self.comando, self.entorno)


def linea_claude(modelo: str | None, *, esfuerzo: str = "", permisos: str = "", reanudar: str = "",
                 prompt: str = "", compactar: bool = False, programa: str = "claude",
                 ajustes: dict | None = None, prompt_de: Path | None = None) -> LineaClaude:
    """La única forma de armar el `claude` que el hub lanza en tmux.

    `modelo` no tiene valor por omisión a propósito: heredar se escribe a la
    vista (`HEREDA`). El orden es fijo —programa, `--model`, `--effort`,
    `--permission-mode`, `--settings`, `--resume` y el prompt el último—, y la línea es
    siempre UN comando simple: `sh -c` hace `exec` del último, y así `claude`
    queda como proceso raíz del panel, que es de lo que dependen
    `tui.detectar` y `orquestador.ajustar` (200, 261, 268).

    `programa` sólo vale con `HEREDA`: es `HUB_COMANDO_CLAUDE` (266), una
    configuración de quien instala, nunca algo que llegue de una petición.

    `ajustes` va como `--settings '<json>'`, entre comillas de shell (regla
    dura 10). 🔴 Su `deny` vale también en una sesión interactiva y gana al
    `allow` del `settings.json` del proyecto: medido el 28-nov con la 2.1.322
    y `--permission-mode manual` (C-0517, decisión 468). Lo denegado no se
    puede aprobar desde el diálogo, así que aquí va sólo lo que nunca debe
    pasar; lo que ella puede aprobar no va ni en `allow` ni en `deny`.

    `prompt_de` pone el prompt como `"$(cat '<archivo>')"` en vez de en
    línea. 🔴 Lo escrito en una shell recién nacida, antes de que arranque
    readline, cabe en 4095 bytes (el búfer del terminal en modo canónico) y
    lo demás se pierde: el encargo del estudio sin pedir permiso ocupaba 4207
    y se cortaba sin su comilla de cierre (C-0524).
    """
    if programa != "claude" and modelo is not HEREDA:
        raise ValueError("un programa propio sólo para ventanas que heredan el modelo (266)")
    partes = [programa]
    if modelo is not HEREDA:
        partes.append(bandera(resolver(modelo)))
    if esfuerzo:
        partes.append(bandera_esfuerzo(esfuerzo))
    if permisos:
        if permisos not in MODOS_PERMISO:
            raise ValueError(f"modo de permisos «{permisos}» no válido. Válidos: {', '.join(MODOS_PERMISO)}")
        partes.append(f"--permission-mode {permisos}")
    if ajustes:
        partes.append(f"--settings {shlex.quote(json.dumps(ajustes, ensure_ascii=False, separators=(',', ':')))}")
    if reanudar:
        if not es_sesion(reanudar):
            raise ValueError(f"«{reanudar}» no es un id de conversación")
        partes.append(f"--resume {reanudar}")
    if prompt and prompt_de:
        raise ValueError("el prompt va en línea o en un archivo, no en los dos")
    if prompt:
        partes.append(shlex.quote(prompt))
    if prompt_de:
        partes.append(f'"$(cat {shlex.quote(str(prompt_de))})"')
    return LineaClaude(" ".join(partes), entorno_de_sesion() if compactar else {})


_BANDERAS_LEIDAS = {"--model": "modelo", "--effort": "esfuerzo", "--permission-mode": "permisos"}


def leer_linea(argv: list[str]) -> dict[str, str | None]:
    """La vuelta de `linea_claude`: modelo, esfuerzo y permisos de un `claude`
    ya lanzado (su `/proc/<pid>/cmdline`). Vive aquí, junto a quien la escribe,
    para que un cambio de formato rompa el test de ida y vuelta y no a
    `orquestador.ficha` en silencio (C-0093).

    Lee también lo que escribe una persona y el hub no: `--model=…` y
    `--dangerously-skip-permissions`. Lo que no está queda en None: medido, no
    supuesto (regla dura 13)."""
    datos: dict[str, str | None] = dict.fromkeys(_BANDERAS_LEIDAS.values())
    for i, arg in enumerate(argv):
        bandera_, igual, valor = arg.partition("=")
        if bandera_ in _BANDERAS_LEIDAS:
            if igual:
                datos[_BANDERAS_LEIDAS[bandera_]] = valor
            elif i + 1 < len(argv):
                datos[_BANDERAS_LEIDAS[bandera_]] = argv[i + 1]
    if "--dangerously-skip-permissions" in argv:
        datos["permisos"] = "bypassPermissions"
    return datos
