"""El asistente.

Es **un proyecto más** con `claude --model sonnet` corriendo en una ventana de
tmux. Lo único distinto es cómo se ve: el hub renderiza su transcript como chat
en vez de como terminal.

Para qué existe, en palabras de quien lo pidió: *«en la ventana del proyecto en el
que estoy tengo 50 % de contexto, estoy con el prompt grande; para no ensuciarlo
mejor uso el asistente, que es general»*. Es una herramienta de **consulta**: el
trabajo pesado ocurre en el proyecto, las preguntas sobre el sistema ocurren aquí.

Por qué tmux y no `claude -p --resume`, que es lo que decía el diseño original y
**queda revocado** (decisión 68): así salen gratis tres cosas que había que
construir. El historial ya existe —es el transcript JSONL, que se lee y se pinta,
sin almacenar ni un mensaje—. Compactar y limpiar ya existen: son `/compact` y
`/clear`. Y la sesión está viva de verdad, sin gestionar session-ids.

🔴 **Aquí vive la primera excepción acotada a la decisión 22** (la 70; después
vinieron la 164, la 199, la 254 y la ampliación de la regla dura 15, cada una
con su condición verificada). Escribir en un panel de
tmux está prohibido porque su estado se desconoce y unas teclas sueltas ejecutan
comandos reales. Este panel es distinto: lo crea el hub, sabe que dentro corre
`claude` y nada más, y cada escritura se valida contra su id (regla dura 15). La
excepción es **acotada a este panel**; nunca se extiende a uno de trabajo.
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any

from . import config, modelos, tmux
from .models import Proyecto

# La sesión y la ventana del asistente tienen nombre fijo. Es lo que permite
# localizarlo escaneando tmux en vez de guardar su pane_id en la base: los ids
# no sobreviven a un reinicio del servidor, y la regla dura 1 exige que todo lo
# que viva en SQLite se pueda reconstruir escaneando.
SESION = "asistente"
VENTANA = "asistente"

# Sonnet por decisión suya: *"por ahora dejemos sonnet para el asistente, y vemos
# qué tal se comporta"* (decisión 74). El hub sólo filtra; el trabajo de resumir
# 14 MB de transcript llega ya reducido a ~100 KB.
#
# Aquí se nombra la familia; a `claude` le llega el id EXACTO, que pone
# `linea_claude` al lanzar (decisiones 91 y 519): el alias resolvió unas veces a
# Sonnet 4.6 y otras a Sonnet 5 en la misma tarde, y sus ventanas son de 200k y
# 1M. Con el alias, el porcentaje de contexto cambiaba de escala sin que nada lo
# dijera.
#
# El valor vive en `modelos.py` con el resto de la política: el asistente y los
# agentes comparten techo, y un techo escrito en dos sitios se separa solo.
MODELO = modelos.ASISTENTE

# Tamaño de la ventana de contexto por modelo, para poder dar un porcentaje
# desde el primer mensaje, antes de que el statusline haya escrito nada.
#
# 🔴 Es el ÚLTIMO recurso, no la fuente: una tabla cableada envejece —salió un
# modelo nuevo y aquí no está—, así que lo medido siempre gana. El orden es
# statusline fresco → tamaño del último statusline del mismo modelo → esta
# tabla. Y si el modelo no está, no se inventa un porcentaje (regla dura 13):
# tampoco el de su familia, que Sonnet 4.6 y Sonnet 5 no caben lo mismo (519).
#
# Verificado contra el statusline de una máquina real el 2026-08-28:
# `claude-sonnet-5` reportó `context_window_size: 1000000`.
# Los tres de la 5.5/5.6, por el `contextWindow` de `claude -p` el 2026-12-21.
VENTANA_POR_MODELO = {
    "claude-sonnet-5-6": 1_000_000,
    "claude-opus-5-6": 1_000_000,
    "claude-haiku-5-5": 1_000_000,
    "claude-sonnet-5": 1_000_000,
    "claude-opus-5": 1_000_000,
    "claude-fable-5": 1_000_000,
    "claude-sonnet-4-6": 200_000,
    "claude-haiku-4-5": 200_000,
}

# Los mensajes que el hub se manda a sí mismo —hoy sólo el que pide las
# instrucciones de compactado— llevan este prefijo y no se pintan en el chat.
PREFIJO_INTERNO = "[hub:interno]"

# Estado del panel según el glifo del `pane_title`. Verificado muestreando tmux
# a 0,4 s: los paneles ociosos se quedan quietos en `✳` y el que trabaja cicla
# por el spinner braille (⠂⠐⠠…), que es todo el bloque U+2800–U+28FF.
GLIFO_LIBRE = "✳"

# Dónde deja el statusline del proyecto asistente su JSON de contexto. La
# variable la leen los dos lados —esto y `bin/contexto-statusline.sh`— y además
# se le pasa al asistente al arrancarlo (`comando_de_arranque`): antes sólo la
# leía el script, y con otro `HUB_HOME` cada lado miraba un archivo distinto y
# el porcentaje del chat desaparecía sin aviso.
ARCHIVO_CONTEXTO = Path(os.environ.get("HUB_CONTEXTO_FICHERO")
                        or config.HUB_HOME / "asistente-contexto.json")

# Pasado este tiempo el dato del statusline es de una sesión que ya no está
# viva. Mejor calcularlo del transcript que enseñar un número de ayer.
FRESCURA_CONTEXTO = 120


class AsistenteNoDisponible(RuntimeError):
    """No hay sesión del asistente y no se ha podido crear."""


class DestinoNoAutorizado(PermissionError):
    """🔴 Se intentó escribir en un panel que no es el del asistente (regla dura 15)."""


class AsistenteNoListo(ValueError):
    """El panel es el del asistente pero ahora no acepta un comando. `ValueError`
    para que los endpoints que ya lo atrapan lo devuelvan como error legible."""


# --------------------------------------------------------------------------- #
# Dónde vive
# --------------------------------------------------------------------------- #


def proyecto_asistente(proyectos: list[Proyecto]) -> Proyecto | None:
    """El proyecto declarado con `tipo: asistente` en `projects.yml`.

    Se busca por tipo y no por una ruta cableada para que mover el directorio
    sea editar una línea de YAML y no tocar código (decisión 75).
    """
    for p in proyectos:
        if p.tipo == "asistente":
            return p
    return None


def localizar() -> str | None:
    """El pane_id del asistente, escaneando tmux. None si no está abierto.

    Escanear en vez de recordar es lo que hace que sobreviva a un reinicio del
    servidor de tmux, a un `kill-session` y a un reinicio del hub, sin guardar
    estado que pudiera quedar apuntando a un panel ajeno —que es exactamente el
    accidente que la regla dura 15 existe para impedir.
    """
    for panel in tmux.listar_paneles(incluir_espejos=True):
        if panel["session"] == SESION and panel["comando"] == "claude":
            return panel["pane_id"]
    return None


def asegurar_sesion(proyectos: list[Proyecto], reanudar: str | None = None) -> dict[str, Any]:
    """Devuelve el panel del asistente, creándolo si hace falta.

    `reanudar` es el id de una conversación anterior: arranca con ella
    (decisión 290). Sólo cuenta si hay que crear el panel.
    """
    pane_id = localizar()
    if pane_id:
        return {"pane_id": pane_id, "session": SESION, "creada": False}

    proyecto = proyecto_asistente(proyectos)
    if not proyecto or not proyecto.asiento:
        raise AsistenteNoDisponible(
            "no hay ningún proyecto con `tipo: asistente` y asiento en projects.yml"
        )
    if not Path(proyecto.asiento).is_dir():
        raise AsistenteNoDisponible(f"el asiento del asistente no existe: {proyecto.asiento}")

    # La carpeta es del hub —la sembró él—, así que se acepta de antemano. Sin
    # esto, la primera vez Claude Code pregunta si confía en ella y el chat se
    # queda delante de un menú que desde la web no se puede contestar (265).
    from . import agentes
    agentes.confiar(Path(proyecto.asiento))

    try:
        if not tmux.existe_sesion(SESION):
            # El comando va en el propio `new-session`, no en un `send-keys`
            # después: así `claude` ES el proceso de la ventana y nunca se teclea
            # nada en una shell (decisión 22).
            tmux.nueva_sesion(SESION, proyecto.asiento, VENTANA,
                              comando_de_arranque(reanudar), _entorno(proyecto))
        else:
            tmux.nueva_ventana(SESION, proyecto.asiento, VENTANA,
                               comando_de_arranque(reanudar), _entorno(proyecto))
    except (tmux.TmuxNoDisponible, RuntimeError) as exc:
        raise AsistenteNoDisponible(str(exc)) from exc

    pane_id = _esperar_panel()
    if not pane_id:
        raise AsistenteNoDisponible("la ventana se creó pero `claude` no llegó a arrancar")
    return {"pane_id": pane_id, "session": SESION, "creada": True,
            "listo": _esperar_listo(pane_id)}


def _entorno(proyecto: Proyecto) -> dict[str, str]:
    """El `bin/` del asistente por delante, para que `hub` esté siempre a mano,
    y dónde escribe su contexto.

    Sin el PATH, el comando que el asistente necesita **no existe para él**: lo
    lanza `hub-web`, que corre bajo systemd y no tiene `~/.local/bin` en el
    PATH. Va dentro del comando (`tmux.con_entorno`): el `-e` de tmux no llega
    al proceso (decisión 339). `env` hace `exec`, así que
    `pane_current_command` sigue diciendo `claude` y `localizar()` lo ve.
    """
    return {"PATH": tmux.path_de_usuario(str(Path(proyecto.asiento) / "bin")),
            "HUB_CONTEXTO_FICHERO": str(ARCHIVO_CONTEXTO)}


def comando_de_arranque(reanudar: str | None = None) -> str:
    """`claude` en el modelo del asistente; el entorno lo pone `_entorno` (340)."""
    return modelos.linea_claude(MODELO, reanudar=reanudar or "").comando


# El chevron del cuadro de entrada de Claude Code. Es la señal de que la TUI ya
# acepta texto — y NO vale mirar `pane_current_command`, que es la trampa que
# se pagó aquí: medido, el proceso figura como `claude` a los 0,5 s pero el
# cuadro no aparece hasta los 2,0 s. Lo que se pegue en esos 1,5 s se lo traga
# la terminal sin dejar rastro: el mensaje simplemente no existe.
MARCA_LISTO = "❯"

# El cuadro de entrada va delimitado por dos reglas horizontales de guiones de
# caja, cada una del ancho del panel.
_GUION_CAJA = "─"
_ANCHO_MINIMO_REGLA = 10


# Lo que pinta Claude Code al pie de sus MENÚS. Medido en el diálogo de
# «¿confías en esta carpeta?» de una instalación limpia (13-oct):
#
#     ❯ No, exit
#       Yes, I trust this folder
#     Enter to confirm · Esc to cancel
#
# Ahí el `❯` es el cursor del menú, no el del cuadro de entrada.
#
# La 2.1.354 lo escribe de otra forma (C-0596, medido el 21-dic): «Trust this
# repository…?», «Yes, I trust this repository…» y el pie en minúsculas. Por
# eso se compara sin mayúsculas: pasar un menú por alto es pulsar «No, exit».
#
# «esc to exit» es el pie de /rewind, medido en 2.1.354 (C-0639).
_MARCAS_MENU = ("enter to confirm", "esc to cancel", "esc to exit", "yes, i trust this ")
_OPCION_MARCADA = re.compile(r"^\s*❯\s*(\d+)\.\s")


def _de_corrido(pantalla: str) -> str:
    """La pantalla en una sola línea, para buscar en ella frases enteras.

    🔴 A ancho de teléfono Claude Code parte el pie de sus menús. Medido a 40 y a
    44 columnas con la 2.1.354 (C-0639): el de una pregunta con opciones queda
    «… · Esc» y, debajo, «to cancel». Buscando línea a línea no había menú, el
    panel pasaba por listo y un Enter habría elegido la primera opción.
    """
    return " ".join(pantalla.split())


def _donde_cabe_un_menu(pantalla: str) -> str:
    """La parte de la pantalla en la que un menú puede estar abierto.

    Claude Code pinta sus menús EN LUGAR del cuadro de escribir, no encima. Así
    que con el cuadro a la vista —su borde, un «❯» justo debajo y otro borde
    cerrándolo— lo de arriba es la conversación y lo de dentro lo ha escrito una
    persona: ahí «esc to cancel» es una cita. Sólo queda lo que haya debajo.
    Medido en 2.1.354 con las dos vistas, con y sin barra de estado, de 34 a 100
    columnas (C-0639): permiso, pregunta, /model, /rewind, /resume y confianza.

    🔴 Si no se reconoce el cuadro, vale la pantalla entera: ante la duda es un
    menú, porque lo contrario es pulsar la primera opción de una pregunta. Y es
    duda un «❯ 4. …» entre dos rayas: puede ser la opción marcada de un menú
    cerrado por debajo con otra raya, y ahí cuenta también lo de dentro.
    """
    lineas = pantalla.splitlines()
    fin = max((i for i, l in enumerate(lineas) if _es_regla(l)), default=0)
    inicio = next((i for i in range(fin - 1, 0, -1)
                   if lineas[i].strip().startswith(MARCA_LISTO)), None)
    if inicio is None or not _es_borde_superior(lineas[inicio - 1]):
        return pantalla
    if _OPCION_MARCADA.match(lineas[inicio]):
        return "\n".join(lineas[inicio:])
    return "\n".join(lineas[fin + 1:])


def menu_abierto(pantalla: str) -> bool:
    """Si Claude Code enseña un menú en vez del cuadro de entrada.

    No todos llevan pie: «Switch model?», medido en 2.1.354, son sólo sus dos
    opciones, y el panel pasaba por listo. Sin el cuadro de escribir a la vista,
    una opción numerada con el «❯» y la siguiente debajo también son un menú."""
    donde = _donde_cabe_un_menu(pantalla)
    seguido = _de_corrido(donde).lower()
    return any(m in seguido for m in _MARCAS_MENU) or (donde == pantalla and _opciones_con_marca(donde))


def _opciones_con_marca(pantalla: str) -> bool:
    lineas = pantalla.splitlines()
    for i, linea in enumerate(lineas):
        if (marca := _OPCION_MARCADA.match(linea)) and any(
                re.match(rf"\s*{int(marca[1]) + 1}\.\s", x) for x in lineas[i + 1:i + 8]):
            return True
    return False


def que_pregunta(pantalla: str) -> str:
    """Qué menú es, dicho para quien tiene que contestarlo.

    Los dos que salen la primera vez en una máquina nueva, medidos en limpio el
    13 y el 14-oct. El del modo sin permisos sale UNA vez por máquina, en la
    primera sesión que lo pide —en la del autor se aceptó hace meses y nunca se
    vio—, y aceptarlo es una decisión de la persona: el hub no lo contesta.
    """
    pantalla = _de_corrido(pantalla)
    if "Bypass Permissions mode" in pantalla:
        return ("pide aceptar el modo sin permisos (sale una sola vez por máquina): "
                "acéptalo en su terminal si estás de acuerdo")
    if "yes, i trust this " in pantalla.lower():
        return "pregunta si confías en la carpeta: contéstalo en su terminal"
    return "está esperando que contestes algo en su pantalla"


def listo(pane_id: str) -> bool:
    """Si el cuadro de entrada de Claude Code ya está pintado y acepta texto.

    🔴 Con un menú en pantalla NO está listo, aunque haya un `❯`. Hasta el
    13-oct bastaba con el glifo, y en una instalación limpia la primera vez que
    se abría el asistente salía «¿confías en esta carpeta?» con «❯ No, exit»
    marcado: el hub lo daba por listo, pegaba el mensaje, pulsaba Enter, Claude
    Code se cerraba y tmux con él — en silencio. Aquí no pasaba nunca porque esa
    carpeta llevaba meses aceptada (decisión 265).
    """
    pantalla = tmux.capturar_panel(pane_id)
    return MARCA_LISTO in pantalla and not menu_abierto(pantalla)


# Marcas del diálogo de permisos de Claude Code. Salió probando de verdad: el
# asistente pidió `hub estado`, Claude Code abrió su cuadro de confirmación y el
# chat se quedó callado —ni ocupado ni contestando— porque desde la web no hay
# forma de pulsar «Yes». Sin detectarlo, el síntoma es que el asistente «no
# responde» y nada en la pantalla dice por qué.
_MARCAS_CONFIRMACION = (
    "Do you want to proceed?",
    "This command requires approval",
    "¿Quieres continuar?",
)


_LINEA_PREGUNTA = "Do you want to proceed?"

# Crear y editar un archivo (medidos el 9-nov en 2.1.280, C-0223): «Do you want
# to create nota.txt?» y «Do you want to make this edit to nota.txt?». Llevan
# el nombre en medio, así que van por patrón —sin exigir el «?» al final: un
# nombre largo parte la línea y la pantalla se lee sin unir—, y cuentan sólo
# con el menú debajo («1. Yes» y «Esc to cancel»): una respuesta que cite la
# pregunta no es el cuadro (revisor). Las opciones son las del de comandos:
# «1» es sí (pulsado al medir: creó el archivo) y Escape cancela.
_PREGUNTA_DE_ARCHIVO = re.compile(r"^\s*Do you want to (?:create|make this edit to)\b")
# La raya discontinua que enmarca el contenido del archivo en esos cuadros.
_RAYA_DE_CONTENIDO = "╌"


def _linea_de_la_pregunta(lineas: list[str]) -> int | None:
    """Dónde está la pregunta del cuadro de permisos, o None si no hay cuadro."""
    for i, linea in enumerate(lineas):
        if _LINEA_PREGUNTA in linea:
            return i
        if (_PREGUNTA_DE_ARCHIVO.match(linea) and any("1. Yes" in x for x in lineas[i + 1:i + 5])
                and any("Esc to cancel" in x for x in lineas[i + 1:i + 10])):
            return i
    return None



def _hay_cuadro(pantalla: str) -> bool:
    return (any(marca in pantalla for marca in _MARCAS_CONFIRMACION)
            or _linea_de_la_pregunta(pantalla.splitlines()) is not None)
_OPCION = "opcion"

# Las dos únicas respuestas que el hub ofrece. El «2. Yes, and don't ask again»
# se deja fuera **a propósito**: amplía los permisos del asistente de forma
# permanente, y eso se decide editando su `.claude/settings.json` a conciencia,
# no pulsando un botón en un chat.
#
# 🔴 «No» es Escape y NUNCA un número (decisión 272). Era «3», porque el cuadro
# tenía tres opciones y la tercera era «No». En 2.1.280, al leer fuera de su
# carpeta, el cuadro trae CUATRO: «1. Yes · 2. Yes, allow reading from… ·
# 3. Yes, and switch to auto mode · 4. No». Pulsar «No» en el chat habría
# autorizado el comando Y quitado los permisos para el resto de la sesión.
# Visto en la sala limpia del 16-oct. «Yes» sigue siendo la primera en todas
# las variantes medidas; «No» cambia de número, y Escape cancela en todas
# («Esc to cancel»).
RESPUESTAS = {"si": "1", "no": "Escape"}


def confirmacion_pendiente(pane_id: str | None = None) -> dict[str, Any] | None:
    """Qué permiso está pidiendo Claude Code, si es que pide alguno.

    Salió probando de verdad: el asistente lanzó `hub estado` y, **en paralelo**,
    un `which hub || ls …` para asegurarse de que el binario existía. Lo primero
    estaba preautorizado; lo segundo abrió el cuadro de permisos. Desde la web no
    hay forma de pulsar «Yes», así que la conversación se quedó colgada: ni
    ocupada, ni respondiendo, sin nada en pantalla que dijera por qué.

    Ampliar la lista de permitidos hasta cubrir cualquier cosa que un modelo
    pueda intentar es imposible, y abrirlos del todo sería saltarse el trato.
    Así que se enseña la petición y **decide el usuario**, que es exactamente para lo
    que el cuadro existe.

    Se lee de la pantalla, así que un cambio de la TUI lo deja ciego. Falla hacia
    None a propósito: una falsa alarma sería peor que no avisar.
    """
    pane_id = pane_id or localizar()
    if not pane_id:
        return None

    pantalla = tmux.capturar_panel(pane_id)
    if not _hay_cuadro(pantalla):
        return None

    lineas = pantalla.splitlines()
    corte = _linea_de_la_pregunta(lineas)
    corte = len(lineas) if corte is None else corte
    # Lo que pide va entre la última regla anterior a la pregunta y la pregunta.
    inicio = max((i for i, l in enumerate(lineas[:corte]) if _es_regla(l)), default=-1)
    peticion = [l.strip() for l in lineas[inicio + 1:corte]
                if l.strip() and set(l.strip()) != {_RAYA_DE_CONTENIDO}]
    # El consejo de Claude Code («Tip: auto mode handles these prompts… choose
    # "switch to auto mode" below») no es parte de lo que pide, y a quien
    # empieza le invita a quitarse los permisos. Puede ocupar varias líneas.
    texto = re.sub(r"^Tip:.*?\bbelow\b\.?$", "", "\n".join(peticion),
                   flags=re.MULTILINE | re.DOTALL)
    peticion = [l for l in texto.splitlines() if l.strip()]

    return {"pane_id": pane_id, "peticion": peticion, "respuestas": sorted(RESPUESTAS)}


def esperando_confirmacion(pane_id: str | None = None) -> bool:
    pane_id = pane_id or localizar()
    if not pane_id:
        return False
    return _hay_cuadro(tmux.capturar_panel(pane_id))


def responder_confirmacion(respuesta: str, pane_id: str | None = None) -> dict[str, Any]:
    """Contesta el cuadro de permisos con «sí, esta vez» o «no».

    🔴 Pasa por `_autorizar` como cualquier otra escritura (regla dura 15): es
    una tecla en un panel de tmux, y el hecho de que sea un solo carácter no la
    hace menos peligrosa en un panel equivocado.
    """
    tecla = RESPUESTAS.get(respuesta)
    if not tecla:
        raise ValueError(f"respuesta no permitida: {respuesta}. Son: {sorted(RESPUESTAS)}")

    destino = _autorizar(pane_id)
    if not esperando_confirmacion(destino):
        # Sin cuadro abierto, ese «1» se escribiría en el prompt como un mensaje.
        return {"ok": False, "motivo": "sin-confirmacion-pendiente", "pane_id": destino}

    # Va como TECLA, no como pegado: se comprobó contra el cuadro real y un `1`
    # entregado por `paste-buffer -p` no selecciona nada —el bracketed paste es
    # para campos de texto y un menú espera una pulsación—. El dígito elige y
    # confirma de una vez; un Enter detrás despacharía además lo que hubiera
    # escrito debajo.
    tmux.tecla_en_panel(destino, tecla)
    return {"ok": True, "respuesta": respuesta, "pane_id": destino}


def _es_regla(linea: str) -> bool:
    limpia = linea.strip()
    return len(limpia) >= _ANCHO_MINIMO_REGLA and set(limpia) == {_GUION_CAJA}


def _cuadro(pane_id: str) -> str:
    """Lo que hay escrito en el cuadro de entrada ahora mismo.

    Sirve para comprobar si un mensaje se despachó de verdad: si sigue ahí, no
    salió. Es una lectura de la pantalla y por tanto frágil ante un rediseño de
    la TUI, pero falla de forma **explícita** —devuelve vacío, y `despachar`
    trata «no veo el cuadro» como «no lo puedo confirmar», no como «se envió».

    Se busca **línea a línea**, no partiendo la pantalla por una cadena de
    guiones: la primera versión partía por `"─" * 10` y la regla real mide el
    ancho del panel —120 caracteres—, así que el `split` devolvía trozos vacíos
    entre medias y el cuadro salía siempre vacío. Efecto: todos los envíos se
    daban por despachados, incluido el que se quedó escrito en la pantalla.

    🔴 Y se ancla en el BORDE INFERIOR de la caja, no en «entre las dos últimas
    reglas». Medido el 2026-09-02 en dos paneles vivos a la vez:

        panel del asistente   reglas=[41, 43]   prompt=[42]   ← caja con dos bordes
        panel de trabajo      reglas=[36]       prompt=[35]   ← sólo el de abajo

    Con la versión anterior el segundo daba `len(reglas) < 2` y devolvía vacío
    **siempre**, así que `despachar` no podía confirmar nada ahí: falso negativo
    garantizado, no intermitente. Se descubrió estrenando el canal, porque el
    asistente era el único panel contra el que se había medido esto y el canal
    escribe en el de cualquier slot.

    Retroceder desde la última regla hasta el `❯` más cercano funciona en las dos
    formas, y de paso descarta los `❯` del historial —que no tienen una regla
    debajo— sin necesidad de contar líneas desde el final.
    """
    lineas = tmux.capturar_panel(pane_id).splitlines()
    reglas = [i for i, l in enumerate(lineas) if _es_regla(l)]
    if not reglas:
        return ""
    fin = reglas[-1]
    inicio = next(
        (i for i in range(fin - 1, -1, -1) if lineas[i].strip().startswith(MARCA_LISTO)),
        None,
    )
    if inicio is None:
        return ""
    contenido = "\n".join(lineas[inicio:fin])
    return contenido.replace(MARCA_LISTO, "").strip()


def despachar(pane_id: str, texto: str, intentos: int = 8, espera: float = 0.35,
              leer_cuadro=None, enter_a_ciegas: bool = True) -> bool:
    """Pulsa Enter hasta que el mensaje sale del cuadro de entrada.

    🔴 Existe por dos fallos medidos, no por precaución.

    El primero: en el **arranque en frío** la TUI se traga el Enter. El texto se
    queda escrito en el cuadro, la API contesta `enviado: true` y nadie se entera
    de que nunca se envió. Ya caliente no vuelve a pasar —se probó con esperas de
    0 s a 0,3 s y las cuatro despacharon—, así que no sirve una espera fija.

    El segundo, al arreglar el primero: comprobar «¿sigue el texto en el cuadro?»
    **justo después de pegar** da que no, porque la TUI todavía no ha repintado.
    El envío se daba por bueno con el mensaje intacto en pantalla. Por eso el
    orden aquí es: esperar a **ver** el texto dentro, y sólo entonces despachar.

    Se reintenta sólo la tecla, nunca el texto: pegar dos veces mandaría el
    mensaje duplicado, que es peor que no mandarlo.

    🔴 Y lo que se mira es si el cuadro está VACÍO, no si el texto sigue dentro.
    Medido el 2026-09-02 pegando un mensaje de siete líneas:

        cuadro='[Pasted text #1 +6 lines]'   ← lo que se ve
        busca ='Respuestas de «Prueba» por…'  ← lo que se buscaba

    Claude Code **colapsa un pegado multilínea** en ese marcador, así que buscar
    el texto literal no podía funcionar nunca — y toda respuesta del canal es
    multilínea, porque el marco añade líneas. El efecto era un falso negativo
    garantizado en cada entrega real: se escribía, salía, y se registraba como
    «no se pudo confirmar».

    «Entró algo y luego el cuadro se vació» comprueba lo mismo —que el Enter no
    se lo tragó la TUI— y no depende de cómo decida pintar el texto.
    """
    # `leer_cuadro` existe porque cada TUI pinta el suyo distinto y esto ya no
    # sirve sólo a Claude Code (decisión 200). Por omisión, el de siempre.
    mirar = leer_cuadro or _cuadro

    entro = False
    for _ in range(intentos):
        if mirar(pane_id):
            entro = True
            break
        time.sleep(espera)

    if not entro:
        # El cuadro sigue vacío: o la TUI cambió de aspecto y ya no se entiende,
        # o el pegado no llegó.
        #
        # 🔴 `enter_a_ciegas` decide qué hacer con eso, y no es un detalle. Aquí
        # no se sabe qué hay en pantalla: si fuera un diálogo de permisos, ese
        # Enter lo estaría respondiendo. Se permite sólo donde los diálogos
        # están medidos y se comprueban antes (`_MARCAS_CONFIRMACION`, o sea
        # Claude Code). Donde no, no se pulsa nada: quedarse corto es
        # recuperable, aprobar algo a ciegas no.
        if enter_a_ciegas:
            tmux.enter_en_panel(pane_id)
        return False

    for _ in range(intentos):
        tmux.enter_en_panel(pane_id)
        time.sleep(espera)
        if not mirar(pane_id):
            return True
    return False


def _esperar_panel(intentos: int = 20, espera: float = 0.25) -> str | None:
    """`claude` tarda un momento en aparecer como `pane_current_command`.

    Sin esta espera, `asegurar_sesion` devolvería None justo después de crear la
    ventana y la UI diría «no disponible» sobre un asistente que arrancó bien.
    """
    for _ in range(intentos):
        pane_id = localizar()
        if pane_id:
            return pane_id
        time.sleep(espera)
    return None


def _esperar_listo(pane_id: str, intentos: int = 40, espera: float = 0.25) -> bool:
    """Hasta 10 s a que la TUI acepte entrada. Medido: tarda ~2 s."""
    for _ in range(intentos):
        if listo(pane_id):
            return True
        time.sleep(espera)
    return False


# --------------------------------------------------------------------------- #
# Estado
# --------------------------------------------------------------------------- #


def ocupado(pane_id: str | None = None) -> bool | None:
    """Si el asistente está pensando. None si no se puede saber.

    None y False no son lo mismo: False autoriza a enviar, None dice que no hay
    panel del que leer. Colapsarlos haría que el chat enviara a un panel muerto.
    """
    pane_id = pane_id or localizar()
    if not pane_id:
        return None
    titulo = tmux.titulo_panel(pane_id)
    if titulo is None:
        return None
    # La lectura del glifo vive en `tmux` porque el punto de estado de la barra
    # de trabajo la necesita igual. Dos copias de este rango serían dos
    # definiciones de "está pensando" que pueden separarse sin que nada avise.
    #
    # 🔴 Y la pantalla, como segunda señal que sólo SUMA casos. Medido el
    # 2026-09-22 con Claude Code 2.1.280: una sesión corriendo un `python3 -c
    # 'time.sleep(100)'` tenía el título en `✳` —reposo— durante los cien
    # segundos, con «✻ Boondoggling… (26s · ↓ 136 tokens)» en pantalla; y el
    # orquestador recién abierto ni siquiera ponía título («DESKTOP»). Sólo con
    # el glifo, el orquestador daba por acabada a los 45 s una orden larga y
    # Detener no interrumpía nada porque «no estaba trabajando».
    return tmux.es_spinner(titulo) or trabajando_en_pantalla(pane_id)


# La línea de estado de Claude Code mientras trabaja, justo encima del cuadro:
# «✻ Boondoggling… (26s · ↓ 136 tokens)», «· Brewing… (1m 3s)». El verbo cambia
# y el glifo parpadea; lo estable es el «…» seguido del contador entre
# paréntesis. Al acabar dice «✻ Worked for 5s · done», sin «…»: no casa.
_LINEA_TRABAJANDO = re.compile(r"…\s*\((?:\d+h\s*)?(?:\d+m\s*)?\d+s\b")


# Lo que Claude Code pinta entre la línea de estado y el cuadro cuando la
# sesión lleva una lista de tareas: «⎿ ✔ Hecha», «◼ En curso», «◻ Pendiente» y,
# plegada, «… +3 pending». No es la línea de estado y no debe ocupar su sitio.
_LINEA_DE_TAREAS = re.compile(r"^(?:⎿\s*)?(?:[✔✓◼◻☐☒■□]\s|…\s*\+\d)")


def _es_borde_superior(linea: str) -> bool:
    """El borde de arriba del cuadro, con o sin el nombre de la sesión dentro.

    🔴 Medido el 9-nov con Claude Code 2.1.280: una sesión con nombre lo pinta
    en ese borde, «────── Hub remoto con control… ─», y `_es_regla` —guiones y
    nada más— no lo veía. El borde de abajo sigue siendo una regla limpia, que
    es en la que se anclan `_cuadro` y esto."""
    limpia = linea.strip()
    return _es_regla(linea) or (limpia.startswith(_GUION_CAJA * _ANCHO_MINIMO_REGLA)
                                and limpia.endswith(_GUION_CAJA))


def trabajando_en_pantalla(pane_id: str) -> bool:
    """Si la línea de estado de encima del cuadro dice que está trabajando.

    Sólo se mira el bloque justo encima del cuadro de entrada, nunca el
    historial: un «…(3s» en la salida de una herramienta de hace una hora no es
    trabajo de ahora. Del bloque se saltan las líneas de la lista de tareas:
    con una lista de tres, la línea de estado quedaba fuera de las cuatro que
    se miraban (medido el 9-nov, C-0222). Una tarea tan larga que el panel la
    parte en dos sí ocupa sitio con su segunda línea: con varias así podría
    volver a quedar fuera. No se ha visto en paneles de 160 columnas.
    """
    lineas = tmux.capturar_panel(pane_id).splitlines()
    reglas = [i for i, l in enumerate(lineas) if _es_regla(l)]
    if not reglas:
        return False
    prompt = next((i for i in range(reglas[-1] - 1, -1, -1)
                   if lineas[i].strip().startswith(MARCA_LISTO)), None)
    # El `❯` tiene que ser el del cuadro, con su borde encima. Con un cuadro de
    # permiso abierto no hay cuadro de entrada, y el `❯` más cercano es el de un
    # mensaje del historial: lo de encima es el turno anterior, y si citaba una
    # línea de estado («· Brewing… (1m 3s)») daba «trabajando» (revisor).
    if not prompt or not _es_borde_superior(lineas[prompt - 1]):
        return False
    tope = prompt - 1
    zona = []
    for linea in reversed(lineas[max(0, tope - 16):tope]):
        limpia = linea.replace("\xa0", " ").strip()
        if limpia and not _LINEA_DE_TAREAS.match(limpia):
            zona.append(limpia)
        if len(zona) == 4:
            break
    return any(_LINEA_TRABAJANDO.search(l) or "esc to interrupt" in l for l in zona)


def contexto(ruta_transcript: Path | None = None) -> dict[str, Any] | None:
    """Cuánto ocupa la ventana de contexto del asistente.

    El usuario lo pidió explícitamente: *"es muy importante mostrar el tamaño de la
    ventana de contexto del asistente para saber cuándo mandar un compact o
    clear"*. Sin esto, compactar es adivinar.

    **Vía A, la exacta:** el JSON que Claude Code pasa al comando de statusline
    trae `context_window.used_percentage`, que es el mismo número que enseña
    `/context`. El proyecto asistente lo vuelca a un archivo y aquí se lee.

    **Vía B, el respaldo:** se calcula del último `usage` del transcript. No
    necesita configurar nada, pero no conoce el tamaño de la ventana, así que da
    tokens y no porcentaje. Se usa cuando A falta o está vieja.
    """
    exacto = _contexto_del_statusline()
    if exacto:
        return exacto

    if ruta_transcript is None:
        return None

    from . import transcripts

    calculado = transcripts.ultima_ocupacion(ruta_transcript)
    if not calculado:
        return None

    # El tamaño de la ventana **no caduca aunque el dato sí**: es una propiedad
    # del modelo, no de la sesión. Así que se reaprovecha el último que dejó el
    # statusline —sin exigirle frescura— y la vía B también puede dar un
    # porcentaje, que es lo que se mira para decidir cuándo compactar.
    #
    # Se exige que el modelo coincida: Sonnet 4.6 tiene 200.000 y Sonnet 5
    # 1.000.000, así que aplicar el tamaño del otro daría un porcentaje cinco
    # veces equivocado — peor que no dar ninguno (regla dura 13).
    ventana = tamano_de_ventana(calculado.get("modelo"))
    calculado["ventana"] = ventana
    calculado["porcentaje"] = (
        round(calculado["tokens"] / ventana * 100, 1) if ventana else None
    )
    return calculado


def tamano_de_ventana(modelo: str | None) -> int | None:
    """Cuántos tokens caben, para poder dar el dato en porcentaje.

    Dos fuentes, y **lo medido gana**: primero lo que reportó el statusline para
    ese mismo modelo —dato real de esta máquina, y sigue valiendo aunque el
    archivo esté viejo, porque el tamaño es propiedad del modelo y no de la
    sesión—; y sólo si no lo hay, la tabla cableada.

    Se exige que el modelo coincida: Sonnet 4.6 son 200k y Sonnet 5 un millón,
    así que aplicar el tamaño del otro daría un porcentaje cinco veces
    equivocado. Si no se reconoce el modelo, no se inventa (regla dura 13).
    """
    if not modelo:
        return None
    medido, modelo_medido = _ventana_del_statusline()
    if medido and modelo_medido == modelo:
        return medido
    return VENTANA_POR_MODELO.get(modelo)


def _ventana_del_statusline() -> tuple[int | None, str | None]:
    """Tamaño de ventana y modelo del último statusline, sin mirar su edad."""
    try:
        datos = json.loads(ARCHIVO_CONTEXTO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    ventana = ((datos or {}).get("context_window") or {}).get("context_window_size")
    modelo = ((datos or {}).get("model") or {}).get("id")
    return (int(ventana) if ventana else None), modelo


def _contexto_del_statusline() -> dict[str, Any] | None:
    try:
        edad = time.time() - ARCHIVO_CONTEXTO.stat().st_mtime
        if edad > FRESCURA_CONTEXTO:
            return None
        datos = json.loads(ARCHIVO_CONTEXTO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None

    ventana = (datos or {}).get("context_window") or {}
    uso = ventana.get("current_usage") or {}
    porcentaje = ventana.get("used_percentage")
    tokens = sum(
        int(uso.get(c) or 0)
        for c in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    )
    if porcentaje is None and not tokens:
        return None

    return {
        "tokens": tokens or None,
        "porcentaje": round(float(porcentaje), 1) if porcentaje is not None else None,
        "ventana": ventana.get("context_window_size"),
        "modelo": (datos.get("model") or {}).get("id"),
        "origen": "statusline",
    }


# --------------------------------------------------------------------------- #
# Escritura — el único sitio del hub donde se escribe en un panel
# --------------------------------------------------------------------------- #


def _autorizar(pane_id: str | None) -> str:
    """🔴 Regla dura 15. El portero de la excepción a la decisión 22.

    Todo camino que escriba en tmux pasa por aquí. Un pane_id que no sea
    **exactamente** el del asistente vivo se rechaza, aunque venga de la UI: un
    panel de trabajo del usuario tiene estado desconocido, y pegarle texto seguido
    de un Enter ejecuta lo que sea que haya en su prompt.
    """
    real = localizar()
    if not real:
        raise AsistenteNoDisponible("el asistente no está abierto")
    if pane_id is not None and pane_id != real:
        raise DestinoNoAutorizado(
            f"{pane_id} no es el panel del asistente ({real}): el hub sólo escribe ahí"
        )
    return real


# La pantalla desde la que se pregunta, en la primera línea del mensaje. Sin
# ella «¿qué es esto?» no tiene respuesta posible: el asistente no ve la web
# (decisión 271). Va marcada como lo interno —el chat la quita al pintar— y no
# como un archivo aparte, porque así viaja pegada a la pregunta que la necesita.
PREFIJO_PANTALLA = "[hub:pantalla "
_RUTA_PANTALLA = re.compile(r"^/[\w\-./?=&%#+]{0,200}$")


def con_pantalla(texto: str, ruta: str = "", titulo: str = "") -> str:
    """El mensaje con la pantalla delante, si la ruta es una ruta del hub.

    Se valida: viene del navegador, y lo que se pega en el panel tiene que ser
    una línea corta y predecible, no lo que alguien quiera meter ahí.
    """
    if not ruta or not _RUTA_PANTALLA.match(ruta):
        return texto
    titulo = " ".join((titulo or "").replace("]", "").split())[:80]
    return f"{PREFIJO_PANTALLA}{ruta}{' · ' + titulo if titulo else ''}]\n{texto}"


# 🔴 Claude Code (medido en la 2.1.280) guarda un pegado de VARIAS líneas
# envuelto en `<pasted_content id="…">…</pasted_content id="…">`, con saltos
# delante; uno de una sola línea, tal cual. El chat manda todo por pegado
# (decisión 71), así que una respuesta en varias líneas se pintaba con las
# etiquetas y la línea de la pantalla a la vista. Sólo se quita cuando el
# mensaje ENTERO es un pegado: si la persona escribió algo alrededor, el
# envoltorio separa lo suyo de lo pegado y es información.
_PEGADO_ENTERO = re.compile(
    r'^\s*<pasted_content id="([^"<>]{1,40})">\n?(.*?)\n?</pasted_content id="\1">\s*$',
    re.DOTALL,
)


def sin_envoltorio_de_pegado(texto: str) -> str:
    m = _PEGADO_ENTERO.match(texto or "")
    return m.group(2) if m else texto


def sin_pantalla(texto: str) -> str:
    if (texto or "").startswith(PREFIJO_PANTALLA):
        return texto.split("\n", 1)[1] if "\n" in texto else ""
    return texto


def enviar(texto: str, pane_id: str | None = None, ruta: str = "",
           titulo: str = "") -> dict[str, Any]:
    """Manda un mensaje al asistente. Multilínea llega como UN solo mensaje."""
    if not texto.strip():
        raise ValueError("un mensaje vacío no se envía")
    texto = con_pantalla(texto, ruta, titulo)

    destino = _autorizar(pane_id)
    if not listo(destino):
        # Arrancando. Pegar aquí es perder el mensaje sin dejar rastro.
        return {"enviado": False, "motivo": "arrancando", "pane_id": destino}
    if ocupado(destino):
        # No se encola en una cola propia: Claude Code ya tiene la suya y
        # duplicarla haría que el hub creyera saber un orden que no controla.
        # Se dice que está ocupado y la UI decide.
        return {"enviado": False, "motivo": "ocupado", "pane_id": destino}

    # El Enter no va con el pegado: se pulsa después, cuando se ha visto que el
    # texto entró de verdad en el cuadro.
    tmux.pegar_en_panel(destino, texto, enter=False)
    despachado = despachar(destino, texto)
    return {"enviado": True, "pane_id": destino, "interno": es_interno(texto),
            "despachado": despachado}


def enviar_comando(cmd: str, argumento: str = "", pane_id: str | None = None) -> dict[str, Any]:
    """Un comando de barra (`/compact`, `/clear`) con su argumento opcional.

    La lista es cerrada a propósito. `/` abre en Claude Code un menú con todo lo
    que sepa hacer —incluido salirse—, y un comando llegado por HTTP no debería
    poder elegir de esa lista entera.
    """
    if cmd not in COMANDOS_PERMITIDOS:
        raise ValueError(f"comando no permitido: {cmd}")
    linea = f"/{cmd} {argumento}".strip() if argumento else f"/{cmd}"
    destino = _autorizar(pane_id)
    # 🔴 Las mismas comprobaciones que `enviar` (C-0079). Sin ellas, con el
    # cuadro de permisos abierto, el pegado no entra y el Enter de `despachar`
    # elige la opción marcada, que es «1. Yes»: «Limpiar» autorizaba el
    # comando que el asistente estaba pidiendo.
    if esperando_confirmacion(destino):
        raise AsistenteNoListo(f"/{cmd} no se manda: el asistente espera que contestes un permiso")
    if not listo(destino):
        raise AsistenteNoListo(f"/{cmd} no se manda: el asistente está arrancando o tiene un menú abierto")
    if ocupado(destino):
        raise AsistenteNoListo(f"/{cmd} no se manda: el asistente está trabajando; espera a que acabe")
    tmux.pegar_en_panel(destino, linea, enter=False)
    return {"enviado": True, "comando": cmd, "pane_id": destino,
            "despachado": despachar(destino, linea)}


COMANDOS_PERMITIDOS = frozenset({"compact", "clear"})


# --------------------------------------------------------------------------- #
# Mensajes internos
# --------------------------------------------------------------------------- #

# Lo que el hub le pide al asistente antes de compactar. Es el proceso que el usuario
# describió: *"que al darle compact, el propio chat genere un prompt que se
# adjuntará con el compact"*. Ni esta petición ni su respuesta se pintan.
PETICION_DE_COMPACTADO = (
    f"{PREFIJO_INTERNO} Vas a compactar tu propia conversación. Escribe SÓLO las "
    "instrucciones de compactado: qué conservar textualmente, qué se puede "
    "resumir y qué se puede tirar. Sin preámbulo y sin explicar qué vas a hacer; "
    "tu respuesta se pasa tal cual como argumento de /compact."
)


def es_interno(texto: str) -> bool:
    return texto.lstrip().startswith(PREFIJO_INTERNO)


# 🔴 Rastro que deja un comando de barra en el transcript, y que el chat pintaba.
#
# Al ejecutar `/clear` o `/compact`, Claude Code escribe en el `.jsonl` mensajes
# de **rol `user`** con los metadatos del comando: el aviso de que lo de abajo
# viene de un comando local, y el nombre del comando con sus argumentos. No los
# escribió nadie y no significan nada para quien mira el chat.
#
# Se veía justo donde peor sienta: limpiar dejaba una conversación que decía
# «vacía» y enseñaba dos bloques de XML, así que parecía que `/clear` había
# fallado. Y había funcionado — la sesión era nueva.
_META_DE_COMANDO = re.compile(
    r"^\s*<(local-command-caveat|local-command-stdout|command-name"
    r"|command-message|command-args)\b"
)


def es_meta_de_comando(texto: str) -> bool:
    return bool(_META_DE_COMANDO.match(texto or ""))


def ocultar_internos(mensajes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Quita del chat lo que no escribió nadie: lo que el hub se manda a sí mismo
    —con su respuesta— y el rastro que dejan los comandos de barra.

    Se marca por prefijo en el texto y no por una clave guardada porque el uuid
    lo asigna Claude Code, no el hub: no hay nada limpio que correlacionar. Es
    frágil a propósito, y su peor fallo es **cosmético** —aparece un mensaje que
    debía estar oculto—, nunca pérdida de datos. Si llega a molestar, la
    alternativa es una tabla que correlacione por texto y timestamp.

    🔴 El rastro de un comando NO activa `saltar_respuesta`, y la diferencia
    importa: a un mensaje interno le sigue una respuesta del asistente que
    tampoco debe verse, pero a un `/clear` no le contesta nadie. Tratarlos igual
    se comería el primer mensaje real de la conversación siguiente — y eso ya no
    sería cosmético.
    """
    visibles: list[dict[str, Any]] = []
    saltar_respuesta = False
    for mensaje in mensajes:
        if mensaje.get("rol") == "user":
            texto = sin_envoltorio_de_pegado(mensaje.get("texto") or "")
            if es_meta_de_comando(texto):
                continue
            if es_interno(texto):
                saltar_respuesta = True
                continue
            saltar_respuesta = False
            if texto != mensaje.get("texto") or texto.startswith(PREFIJO_PANTALLA):
                mensaje = {**mensaje, "texto": sin_pantalla(texto)}
        elif saltar_respuesta:
            saltar_respuesta = False
            continue
        visibles.append(mensaje)
    return visibles


def extraer_instrucciones(mensajes: list[dict[str, Any]]) -> str | None:
    """La respuesta del asistente a la petición de compactado, si ya llegó."""
    for i, mensaje in enumerate(mensajes):
        if mensaje.get("rol") == "user" and es_interno(sin_envoltorio_de_pegado(mensaje.get("texto") or "")):
            for siguiente in mensajes[i + 1:]:
                if siguiente.get("rol") == "assistant" and (siguiente.get("texto") or "").strip():
                    return siguiente["texto"].strip()
    return None


# --------------------------------------------------------------------------- #
# Escritura acotada — sólo dentro del hub
# --------------------------------------------------------------------------- #
#
# La escritura del asistente se separa por DESTINO, no por permiso (decisión 69):
#
#     tus proyectos → sólo lectura. Nunca escribe, nunca ejecuta.
#     el hub        → escribe: notas y slots.
#     borrar        → nunca. Sigue siendo tuyo (principio 9).
#
# Es lo que permite decir «sólo lectura» sin que el asistente sea inútil, y
# encaja con el principio 1: el hub no toca proyectos ajenos. Aquí no hay ninguna
# función de borrado, y añadir una no es «una más»: es cambiar el trato.


def escribir_nota(con, texto: str, slot_id: int | None = None) -> dict[str, Any]:
    """Deja una nota en un slot. Sin `slot_id`, resuelve por el panel enfocado.

    El usuario: *«si no especifico, que detecte la ruta y la ventana sobre la que estoy
    al momento de escribir»*.

    Cuando el panel enfocado no tiene slot, esto **no falla**: devuelve la
    sugerencia de crearlo con los datos ya resueltos, para que el asistente
    ofrezca crearlo en vez de contestar un error. Crear el slot sigue siendo una
    acción aparte y consciente — nombrar slots es lo único del sistema que no
    puede construirse solo.

    La respuesta dice **siempre en qué slot se escribió**. El panel enfocado es
    la mejor señal disponible, pero es una inferencia: si acierta el 95 % de las
    veces y no se dice cuál, el 5 % restante es una nota perdida en otro sitio.
    """
    from . import api

    texto = (texto or "").strip()
    if not texto:
        raise ValueError("una nota vacía no se guarda")

    if slot_id is None:
        resuelto = _slot_del_panel_enfocado(con)
        if not resuelto["slot_id"]:
            return {"ok": False, "motivo": "sin-slot", **resuelto}
        slot_id = resuelto["slot_id"]

    # Sin leer lo que ya dice: la nota es del dueño (decisión 512).
    slot = api.slot_para_agentes(con, slot_id)
    if not slot:
        return {"ok": False, "motivo": "slot-desconocido", "slot_id": slot_id}

    from . import slots
    anexada = slots.anexar_nota(con, slot_id, texto)
    con.commit()
    return {
        "ok": True,
        "slot_id": slot_id,
        "slot": slot["nombre"],
        "proyecto_id": slot["proyecto_id"],
        "anexada": anexada,
    }


def _slot_del_panel_enfocado(con) -> dict[str, Any]:
    """Dónde está trabajando el usuario ahora, traducido a slot si lo tiene."""
    from . import api

    # La sesión del asistente se excluye: una nota sobre en qué se está
    # trabajando no puede caer sobre el propio asistente.
    pane_id = tmux.panel_enfocado(excluir={SESION})
    if not pane_id:
        return {"slot_id": None, "pane_id": None, "sugerencia": None}

    for panel in api.paneles_abiertos(con):
        if panel["pane_id"] != pane_id:
            continue
        if panel["slot_id"]:
            return {"slot_id": panel["slot_id"], "pane_id": pane_id, "sugerencia": None}
        return {
            "slot_id": None,
            "pane_id": pane_id,
            "sugerencia": {
                "crear_slot": {
                    "proyecto_id": panel["proyecto_id"],
                    "nombre": panel["etiqueta"] or Path(panel["cwd"]).name,
                    "ruta": panel["cwd"],
                }
            },
        }
    return {"slot_id": None, "pane_id": pane_id, "sugerencia": None}


def crear_slot(con, proyecto_id: str, nombre: str, ruta: str | None = None) -> dict[str, Any]:
    """Crea un slot en el hub. Es lo único que el asistente crea, y no borra nada."""
    from . import api, slots

    nombre = (nombre or "").strip()
    if not nombre:
        raise ValueError("un slot sin nombre no sirve: el nombre ES la línea de trabajo")
    if not api.obtener_proyecto(con, proyecto_id):
        raise ValueError(f"proyecto desconocido: {proyecto_id}")

    slot_id = slots.crear(con, proyecto_id, nombre, ruta)
    con.commit()
    return {"ok": True, "slot_id": slot_id, "nombre": nombre, "proyecto_id": proyecto_id}


# --------------------------------------------------------------------------- #
# El transcript vivo
# --------------------------------------------------------------------------- #


def transcript_vivo(proyectos: list[Proyecto]) -> Path | None:
    """El JSONL de la sesión del asistente que se está escribiendo ahora.

    El más reciente por mtime: `/clear` abre un archivo nuevo y deja el viejo
    huérfano, así que el criterio tiene que ser cuál se está escribiendo, no cuál
    existe.
    """
    from . import transcripts

    proyecto = proyecto_asistente(proyectos)
    if not proyecto:
        return None

    candidatos: list[Path] = []
    for directorio in transcripts.directorios_de(proyecto):
        candidatos.extend(transcripts.jsonl_de(directorio))
    if not candidatos:
        return None
    return max(candidatos, key=transcripts.mtime)


def conversaciones_anteriores(proyectos: list[Proyecto], limite: int = 12) -> list[dict[str, Any]]:
    """Sus conversaciones, la más reciente primero, marcando la que está abierta.

    «Limpiar» no borra la anterior: Claude Code la deja entera en su archivo.
    Esto es lo que quien lo usa esperaba encontrar —un historial de chats como
    el de la web— y estaba ahí sin ninguna puerta (decisión 290).
    """
    from . import conversaciones, transcripts

    proyecto = proyecto_asistente(proyectos)
    if not proyecto:
        return []
    archivos: list[Path] = []
    for directorio in transcripts.directorios_de(proyecto):
        archivos.extend(transcripts.jsonl_de(directorio))
    vivo = transcript_vivo(proyectos)
    salida = []
    for archivo in sorted(archivos, key=transcripts.mtime, reverse=True):
        ficha = conversaciones.ficha(archivo)
        if not ficha or not ficha.get("turnos"):
            continue
        salida.append({**ficha, "actual": bool(vivo and archivo == vivo)})
        if len(salida) >= limite:
            break
    return salida


def retomar(proyectos: list[Proyecto], sesion: str) -> dict[str, Any]:
    """Vuelve a una conversación anterior en el mismo panel del asistente.

    🔴 Se relanza el panel con `claude --resume <id>`: lo que hubiera en curso
    se corta, y la UI lo confirma antes. Es el panel del hub, validado por id
    (regla dura 15), no una ventana de trabajo.
    """
    from . import transcripts

    ficha = next((c for c in conversaciones_anteriores(proyectos, limite=100)
                  if c["id"] == sesion), None)
    if not ficha:
        raise ValueError("esa conversación no es del asistente")
    proyecto = proyecto_asistente(proyectos)
    if ficha["actual"]:
        return {"ok": True, "ya_estaba": True}
    archivo = transcripts.ruta_de_sesion(sesion, transcripts.directorios_de(proyecto))
    pane_id = localizar()
    if pane_id:
        tmux.relanzar_panel(pane_id, proyecto.asiento, comando_de_arranque(sesion),
                            _entorno(proyecto))
        pane_id = _esperar_panel()
    else:
        pane_id = asegurar_sesion(proyectos, reanudar=sesion)["pane_id"]
    # El chat pinta el archivo escrito más recientemente, y `--resume` no lo
    # toca hasta el primer mensaje (medido): sin esto se seguiría viendo la
    # conversación que se acaba de dejar. Sólo la fecha, el contenido no.
    if archivo:
        os.utime(archivo)
    return {"ok": True, "pane_id": pane_id, "listo": bool(pane_id and _esperar_listo(pane_id))}


def conversacion(
    proyectos: list[Proyecto], desde_uuid: str | None = None
) -> dict[str, Any]:
    """Lo que el chat necesita para pintarse: mensajes, si está ocupado y contexto."""
    from . import transcripts

    ruta = transcript_vivo(proyectos)
    pane_id = localizar()

    mensajes: list[dict[str, Any]] = []
    sesion_id = None
    if ruta:
        crudo = transcripts.esqueleto(ruta, desde_uuid=desde_uuid)
        mensajes = ocultar_internos(crudo["mensajes"])
        sesion_id = crudo["id"]

    return {
        "abierto": bool(pane_id),
        "pane_id": pane_id,
        "session": SESION if pane_id else None,
        "sesion_id": sesion_id,
        "ocupado": ocupado(pane_id),
        # Sin esto, un cuadro de permisos deja al chat callado sin decir por qué.
        "confirmacion": confirmacion_pendiente(pane_id) if pane_id else None,
        "contexto": contexto(ruta),
        "mensajes": mensajes,
    }
