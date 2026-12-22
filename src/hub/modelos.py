"""Qué modelo usa cada cosa que el hub arranca.

Está en un módulo propio porque es una **política**, no un detalle de cada
sitio: lo que el hub lanza no elige modelo por su cuenta, y quien quiera saber
con qué corre su máquina mira aquí, no cinco archivos.

🔴 **Nada que arranque el hub pasa de Sonnet, salvo el orquestador** (257). El
techo es de FAMILIA, no de número (519). Sembrar la capa base, aplicar un kit o crear un proyecto es trabajo mecánico —copiar archivos declarados, escribir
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

A `claude` le llega el **id exacto** y nunca el alias (decisión 91): el alias
`sonnet` resolvió unas veces a Sonnet 4.6 y otras a Sonnet 5 en la misma tarde, y
son ventanas de 200k y de 1M. El fallo de arriba lo dio precisamente un alias.

**Qué id es lo sabe Claude Code, y se le pregunta** (decisión 519). Con los ids
escritos aquí, cada modelo nuevo pedía una versión del hub, y se quedó atrás.
`refrescar` pregunta a qué resuelve cada alias, lo apunta, y `actual` da ése o
el de `ALIAS`, el mayor. Los demás módulos nombran la familia («opus») y
`linea_claude` la convierte en id en el momento de lanzar.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import selectors
import shlex
import signal
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config

#: El que usan los agentes que lanza el hub (crear proyecto, aplicar kit, …).
#: Éste y los tres siguientes son alias: el id sale de `actual` al lanzar (519).
AGENTE = "sonnet"

# 🔴 La excepción, y con su fecha (decisión 257). El techo de Sonnet se puso
# cuando lo que el hub arrancaba era mecánico; el orquestador no lo es —parte
# una tarea en pasos, decide y le pide trabajo a las sesiones—, y las sesiones
# que abre hacen trabajo real de proyecto. Lo dijo él el 2026-09-22: *«esto sí
# necesita opus, no puede usar sonnet; esa regla era porque el alcance del hub
# en ese momento no era tan grande»*.
ORQUESTADOR = "opus"
SESION_ORQUESTADA = "opus"

#: El asistente. Mismo techo, decisión propia (74): *«por ahora dejemos sonnet
#: para el asistente, y vemos qué tal se comporta»*.
ASISTENTE = "sonnet"

#: Las FAMILIAS que el hub puede arrancar. Es un TECHO, no un catálogo: que una
#: no esté aquí no significa que no exista, significa que el hub no la lanza.
#: Añadir una por encima de Sonnet es una decisión suya, no un descuido.
PERMITIDOS = frozenset({"haiku", "sonnet", "opus"})

#: Desde qué versión de cada familia. Los anteriores a los de `ALIAS` siguen
#: valiendo por su id: los puede nombrar un `modelos.yml` propio o una sesión
#: ya abierta (C-0595). Por arriba, hasta el más nuevo que se conoce (`techo`).
MINIMO = {"haiku": (4, 5), "sonnet": (4, 6), "opus": (5, 5), "fable": (5, 2)}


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
A_PETICION = frozenset({"fable"})

#: Los alias que acepta `./orq`, para que el orquestador no tenga que saberse
#: el id, y el id que trae el hub para cada uno. Es el SUELO (519): `actual` da
#: éste salvo que Claude Code conozca uno posterior. Hace falta: la 2.1.183
#: contesta Opus 4.8, y la 2.1.280 mandaba `fable` a la 5-1. Que un alias esté
#: aquí no lo deja lanzar: lo para `bandera`.
ALIAS = {"opus": "claude-opus-5-6", "sonnet": "claude-sonnet-5-6", "haiku": "claude-haiku-5-5",
         "fable": "claude-fable-5-2"}

#: Para qué sirve cada uno, en una línea: lo lee el modelo del secretario al
#: elegir (405). Es la única descripción; otra lista sería otro catálogo.
PARA_QUE = {
    "haiku": "rápido y barato: un dato concreto, una sola fuente",
    "sonnet": "comparar varias fuentes o resumir algo con matices",
    "opus": "análisis de verdad: pros y contras, consecuencias, un plan",
    "fable": "el más capaz, y el que más gasta: sólo si el dueño lo pide por su nombre",
}

#: Quién usa cada uno, dicho para la persona: lo enseña Actualizaciones (519).
USA = {
    "haiku": "lo rápido del secretario: leer lo que llega, sacar notas y buscar en la web",
    "sonnet": "hablar con el secretario, el asistente y las ventanas de «Preparar con Claude»",
    "opus": "el orquestador y las sesiones que abre, y el secretario cuando algo es difícil",
    "fable": "sólo si se lo pides al secretario por su nombre",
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


# El id que acepta el hub: sin fecha, sin `[1m]` y sin prefijo de proveedor. Lo
# demás —un alias sin resolver, `us.anthropic.…`— no se sabe qué ventana ni qué
# modelo es, y no llega a una línea de comandos.
_ID = re.compile(rf"claude-({'|'.join(ALIAS)})-(0|[1-9][0-9]?)(?:-(0|[1-9][0-9]?))?")


def version_de(modelo: str) -> tuple[int, ...]:
    """«claude-opus-5-6» → (5, 6), para comparar como números y no como texto.
    Vacía si no es un id exacto."""
    m = _ID.fullmatch(modelo or "")
    return tuple(int(n) for n in m.groups()[1:] if n) if m else ()


def familia(modelo: str) -> str:
    """La familia de un alias o de un id exacto, que es también su alias
    («claude-fable-5-2» → «fable»); "" si no es ni lo uno ni lo otro."""
    modelo = (modelo or "").strip()
    if modelo.lower() in ALIAS:
        return modelo.lower()
    m = _ID.fullmatch(modelo)
    return m[1] if m else ""


def _admitido(modelo: str, familias: frozenset[str]) -> bool:
    """Si `modelo` es un id exacto de esas familias, no anterior a `MINIMO` ni
    posterior a `techo`: quien escribe el id suele ser el orquestador, y uno
    inventado («claude-opus-7») mataría la sesión que se relanza con él."""
    f, version = familia(modelo), version_de(modelo)
    return f in familias and bool(version) and MINIMO[f] <= version <= version_de(techo(f))


def resolver(modelo: str, *, a_peticion: bool = False) -> str:
    """Alias o id → id exacto, comprobado contra el techo. Con `a_peticion`
    (el dueño lo nombró, 405) vale también uno de `A_PETICION`."""
    modelo = (modelo or "").strip()
    if modelo.lower() in ALIAS:
        modelo = actual(modelo.lower())
    if a_peticion and _admitido(modelo, A_PETICION):
        return modelo
    bandera(modelo)
    return modelo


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
    Pide el id exacto: un alias tampoco pasa (91), eso lo traduce `resolver`.
    """
    if not _admitido(modelo, PERMITIDOS):
        desde = ", ".join(f"claude-{f}-{'-'.join(map(str, MINIMO[f]))}" for f in sorted(PERMITIDOS))
        raise ValueError(
            f"el hub no arranca «{modelo}»: fuera de la política de modelos. "
            f"Permitidos: {', '.join(sorted(PERMITIDOS))}, o su id exacto desde {desde}"
            + (" (ése sólo si el dueño lo pide por su nombre al secretario, 405)"
               if familia(modelo) in A_PETICION else "")
        )
    return f"--model {shlex.quote(modelo)}"


# ── El más nuevo de cada familia (decisión 519) ─────────────────────────────
#
# Medido el 21-dic con la 2.1.354, la 2.1.183 y la 2.1.112: con `--output-format
# stream-json --verbose`, lo primero que escribe `claude -p` es una línea `init`
# con el id exacto al que resuelve el alias, ANTES de llamar a la API. Con la API
# en un puerto cerrado sale igual, en 0,1-0,9 s, sin red, sin cuota y sin
# credenciales. `init` no valida nada: sirve para traducir un alias, no para
# saber si la cuenta tiene ese modelo. Lo re-mide `scripts/medir_claude.py` (L5).

#: Con el mismo binario se vuelve a preguntar cada día: `claude` puede ser un
#: envoltorio que no cambia aunque cambie lo que lanza.
CADA = timedelta(hours=24)
#: Lo que se espera la línea `init` de cada alias.
ESPERA_S = 5.0


class NoContesta(RuntimeError):
    """`claude` está, pero no dijo a qué modelo resuelve un alias."""


def _resueltos() -> Path:
    """Lo que contestó Claude Code. Derivado: se rehace preguntando."""
    return config.HUB_HOME / "modelos-resueltos.json"


def _eleccion() -> Path:
    """🔴 `{"seguir": false}` si eligió quedarse con los que trae el hub: sólo
    vive aquí (regla dura 1). Va aparte del otro, que lo reescribe el snapshotter."""
    return config.HUB_HOME / "modelos.json"


def _leer(ruta: Path) -> dict:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _escribir(ruta: Path, datos: dict) -> None:
    """De un golpe: un corte a mitad no puede dejarlo truncado."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    tmp = ruta.with_name(ruta.name + ".tmp")
    tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(ruta)


def siguiendo() -> bool:
    """Si se usa el más nuevo que conozca Claude Code. Así viene."""
    return _leer(_eleccion()).get("seguir") is not False


def seguir(si: bool) -> None:
    """El botón de Actualizaciones: el más nuevo, o los que trae el hub."""
    _escribir(_eleccion(), {"seguir": bool(si)})


def _dicho(alias: str, leido: dict) -> str:
    """Lo que Claude Code contestó por `alias`, tal cual; "" si nada."""
    dijo = leido.get("dijo")
    valor = dijo.get(alias) if isinstance(dijo, dict) else None
    return valor if isinstance(valor, str) else ""


def _mejora(alias: str, dicho: str) -> bool:
    """Si lo contestado vale: id exacto, de esa familia y no anterior al suelo."""
    return bool(version_de(dicho)) and familia(dicho) == alias and version_de(dicho) >= version_de(ALIAS[alias])


def actual(alias: str) -> str:
    """El id exacto que se lanza hoy por ese alias: el mayor entre el que trae
    el hub y el que conoce Claude Code. Nunca lanza: sin archivo, o con uno que
    no se entiende, el del hub. Se lee cada vez, para que `hub-web` y
    `hub-secretario` vean lo nuevo sin reiniciar."""
    suelo = ALIAS.get(alias, "")
    if not suelo or not siguiendo():
        return suelo
    dicho = _dicho(alias, _leer(_resueltos()))
    return dicho if _mejora(alias, dicho) else suelo


def techo(alias: str) -> str:
    """El más nuevo de esa familia que se sabe que existe. Como `actual`, pero sin
    mirar el botón: volver a los del hub no invalida lo que ya está abierto."""
    dicho = _dicho(alias, _leer(_resueltos()))
    return dicho if _mejora(alias, dicho) else ALIAS[alias]


def _init(salida, limite: float) -> dict | None:
    """La línea `init` de un stream-json, o None si no llegó antes de `limite`.

    Con `selectors` y no con `readline`: un hijo que se quede con la tubería
    abierta sin escribir dejaría colgado el ciclo lento."""
    pendiente = b""
    with selectors.DefaultSelector() as espera:
        espera.register(salida, selectors.EVENT_READ)
        while (queda := limite - time.monotonic()) > 0 and espera.select(queda):
            trozo = os.read(salida.fileno(), 65536)
            if not trozo:
                return None
            *lineas, pendiente = (pendiente + trozo).split(b"\n")
            for linea in lineas:
                with contextlib.suppress(ValueError):
                    datos = json.loads(linea)
                    if isinstance(datos, dict) and datos.get("subtype") == "init":
                        return datos
    return None


def preguntar(binario: str, alias: str, espera_s: float = ESPERA_S) -> tuple[str, str]:
    """A qué id resuelve `alias` ese `claude`, y su versión. Lanza `NoContesta`.

    🔴 Con su configuración y su carpeta temporales. Con la de verdad, matarlo
    deja huérfano `~/.claude/sessions/<pid>.json`, que el hub lee para saber
    qué sesiones hay (medido el 21-dic). `HOME` no se cambia: rompería un
    `claude` instalado con nvm o volta; por eso el del instalador nativo sí
    deja su `~/.local/state/claude/locks/<versión>.lock`, sin efecto conocido.

    Sin `CLAUDE*` ni `ANTHROPIC*` del entorno: `ANTHROPIC_DEFAULT_OPUS_MODEL`
    cambia la respuesta, y el modelo no se hereda del entorno (149)."""
    from . import tmux
    with tempfile.TemporaryDirectory(prefix="hub-modelos-", ignore_cleanup_errors=True) as aparte:
        entorno = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))} | {
            "PATH": tmux.path_de_usuario(), "CLAUDE_CONFIG_DIR": aparte, "CLAUDE_CODE_TMPDIR": aparte,
            # Nadie escucha ahí: lo que venga después de `init` no sale de la máquina.
            "ANTHROPIC_BASE_URL": "http://127.0.0.1:1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1", "DISABLE_AUTOUPDATER": "1"}
        try:
            p = subprocess.Popen(
                [binario, "-p", ".", "--model", alias, "--output-format", "stream-json", "--verbose",
                 "--no-session-persistence", "--tools", "", "--strict-mcp-config", "--setting-sources", ""],
                cwd=aparte, env=entorno, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                # Su grupo, para matarlo entero; no para que sobreviva al servicio (344).
                stderr=subprocess.DEVNULL, process_group=0)
        except OSError as exc:
            raise NoContesta(f"no se pudo ejecutar `claude`: {exc}") from exc
        try:
            init = _init(p.stdout, time.monotonic() + espera_s)
        finally:
            # Siempre: con `init` leído seguiría reintentando la red.
            with contextlib.suppress(ProcessLookupError):
                os.killpg(p.pid, signal.SIGKILL)
            p.stdout.close()
            with contextlib.suppress(subprocess.TimeoutExpired):
                p.wait(timeout=5)
    if not init or not isinstance(init.get("model"), str):
        raise NoContesta(f"Claude Code no dijo qué modelo es «{alias}»")
    return init["model"][:100], str(init.get("claude_code_version") or "")[:40]


def _huella(binario: str) -> list:
    real = os.path.realpath(binario)
    s = os.stat(real)
    return [real, s.st_mtime_ns, s.st_size]


def _reciente(cuando) -> bool:
    try:
        return timedelta(0) <= datetime.now(timezone.utc) - datetime.fromisoformat(cuando) < CADA
    except (TypeError, ValueError):
        return False


def refrescar() -> dict:
    """Pregunta a Claude Code por cada alias y lo apunta. Devuelve lo apuntado.

    🔴 Sólo la llama el ciclo lento del snapshotter: un escritor, y ni el
    latido ni quien lanza algo esperan por esto (regla dura 14). Casi siempre
    es un `stat`: pregunta si cambió el binario o si pasó `CADA`.

    Si un alias no contesta, para ahí y no escribe nada: vale lo de antes, y
    como la huella o la hora siguen viejas, la vuelta siguiente lo reintenta.
    Lo contestado se apunta tal cual, valga o no: lo juzga `actual`, y la
    pantalla dice por qué no se usa. No se compara con lo apuntado antes: si
    alguien vuelve a un Claude Code anterior, el hub baja con él, hasta el suelo."""
    from . import maquina
    previo = _leer(_resueltos())
    binario = maquina.encontrar("claude", de_usuario=True)
    if not binario:
        return previo
    huella = _huella(binario)
    if previo.get("huella") == huella and _reciente(previo.get("cuando")):
        return previo
    dijo, version = {}, ""
    for alias in ALIAS:
        dijo[alias], version = preguntar(binario, alias)
    datos = {"huella": huella, "version": version, "dijo": dijo,
             "cuando": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _escribir(_resueltos(), datos)
    return datos


def estado() -> dict:
    """Con qué modelo corre cada cosa y de dónde sale, para la pantalla.

    `origen`: `claude` (lo conoce tu Claude Code), `elegido` (te quedas con los
    del hub), `sin_preguntar`, `anterior` (tu Claude Code sólo llega hasta
    `conoce`) o `raro` (contestó algo que el hub no reconoce, `conoce` tal cual)."""
    leido, sigue = _leer(_resueltos()), siguiendo()
    familias = []
    for alias in ALIAS:
        dicho = _dicho(alias, leido)
        # Sólo para decirlo: la 2.1.183 contesta «claude-haiku-4-5-20251001».
        sin_fecha = re.sub(r"-20[0-9]{6}$", "", dicho)
        if not sigue:
            origen = "elegido"
        elif not dicho:
            origen = "sin_preguntar"
        elif _mejora(alias, dicho):
            origen = "claude"
        else:
            viejo = familia(sin_fecha) == alias and () < version_de(sin_fecha) < version_de(ALIAS[alias])
            origen = "anterior" if viejo else "raro"
        familias.append({"alias": alias, "nombre": legible(actual(alias)), "usa": USA[alias], "origen": origen,
                         "conoce": legible(sin_fecha) if origen == "anterior" else dicho})
    version = leido.get("version")
    return {"seguir": sigue, "version": version if isinstance(version, str) else "", "familias": familias}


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
#: lleva siempre un id exacto de una familia de `PERMITIDOS`.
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
