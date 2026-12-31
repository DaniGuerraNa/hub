"""Adaptador de tmux.

Modelo espejo: tmux sigue siendo la fuente de verdad de qué está abierto. El hub
observa y lanza. La terminal embebida (decisión 34) se engancha a tmux con
`attach`; no le quita a tmux el papel de quien hospeda los procesos.
"""

from __future__ import annotations

import os
import re
import shlex
import socket
import subprocess
import termios
from collections.abc import Iterable
from pathlib import Path

from . import procesos

# session | window | pane | pane_id | cwd | título | comando | activo
_FORMATO = (
    "#{session_name}\t#{window_index}\t#{pane_index}\t#{pane_id}\t"
    "#{pane_current_path}\t#{pane_title}\t#{pane_current_command}\t#{pane_active}\t"
    # El nombre de la ventana y si lo puso alguien (C-0479): con ellos el
    # muestreo nombra la ventana igual que la pestaña (`etiqueta_de_ventana`).
    # Al final, para no mover los de antes. Delante, la marca de quien le puso
    # el nombre de su sesión (`nombre_sesion`, C-0610).
    "#{@hub_nombre}\t#{window_name}\t#{automatic-rename}"
)

# Claude Code antepone un glifo de estado al título ("⠂ Continuar con los
# pendientes", "✳ Debugar lambda"). Se limpia sin tocar acentos ni signos de
# apertura del español.
_GLIFO_INICIAL = re.compile(r"^[^\w¿¡«\"'(\[]+", re.UNICODE)

# Ese glifo no es decoración: es la ÚNICA señal de actividad que da Claude Code
# sin leer la pantalla entera, y llega gratis porque `list-panes` ya la trae.
# Mientras piensa gira un spinner del bloque braille (⠂ ⠐ …); cuando no, pone
# otra cosa (✳). Medido en esta máquina: 240 títulos con ✳ contra 60 braille.
#
# 🔴 El glifo NO distingue "terminó" de "te está esperando con una pregunta":
# los dos son ✳. Para eso haría falta leer el contenido del panel.
_BRAILLE = (0x2800, 0x28FF)

# Shells: un panel con una de estas no está corriendo un asistente, así que su
# título no dice nada de actividad.
SHELLS = {"bash", "zsh", "sh", "fish"}


# Prefijo de las sesiones espejo que crea el hub para la terminal embebida.
# Son sesiones AGRUPADAS: comparten las mismas ventanas que la original, así que
# si no se excluyen, `list-panes -a` cuenta cada panel dos veces.
PREFIJO_ESPEJO = "hub-"


# Todo destino que venga de la URL pasa por aquí antes de tocar la línea de
# comandos de tmux. Un nombre de sesión sin validar es inyección.
NOMBRE_VALIDO = re.compile(r"^[\w.\-]+$")

# Un id de panel de tmux es siempre `%<número>`. Es la clave con la que se
# valida el único panel donde se permite escribir (regla dura 15).
PANEL_VALIDO = re.compile(r"^%\d+$")


class TmuxNoDisponible(RuntimeError):
    pass


class DestinoInvalido(ValueError):
    pass


def validar_sesion(session: str) -> str:
    """El nombre, si cabe en `NOMBRE_VALIDO`; si no, `DestinoInvalido`. Lo que
    llega de una URL acaba en la línea de órdenes de tmux (regla dura 9)."""
    if not isinstance(session, str) or not NOMBRE_VALIDO.match(session):
        raise DestinoInvalido(session)
    return session


def validar_panel(pane_id: str) -> str:
    """El id, si es `%N`; si no, `DestinoInvalido` (regla dura 9). Un id de
    panel no es un nombre: con `%` sólo se apunta a un panel, nunca a una sesión."""
    if not isinstance(pane_id, str) or not PANEL_VALIDO.match(pane_id):
        raise DestinoInvalido(pane_id)
    return pane_id


def orden_base() -> list[str]:
    """`tmux`, o `tmux -L <socket>` si se pidió un servidor aparte.

    🔴 `HUB_HOME` aísla el disco pero **no aísla tmux**: hasta que existió esto,
    correr los tests en una máquina con trabajo abierto creaba y mataba sesiones
    en el servidor de tmux real del usuario. Pasó durante la auditoría —una
    prueba dejó una sesión suelta que hubo que borrar a mano—, y un proyecto que
    se publica no puede pedirle a nadie que ejecute sus tests a ciegas.

    `-L` levanta un servidor de tmux distinto, con su propio socket: lo que pasa
    ahí dentro no toca ni ve las sesiones de nadie.

    Se lee en cada llamada y no al importar, para que un test pueda ponerlo sin
    recargar el módulo.
    """
    # `aparte` y no `socket`: este módulo importa el módulo `socket` y una
    # variable con ese nombre lo sombrearía dentro de la función.
    aparte = os.environ.get("HUB_TMUX_SOCKET")
    # 🔴 `-f /dev/null`: el servidor aparte NO lee el `~/.tmux.conf` de quien
    # ejecuta. Con tmux-continuum ahí, cada servidor nuevo restauraba las
    # sesiones reales del usuario —también el de pruebas—, así que un test
    # encontraba una sesión `encargos` que no había creado y no la limpiaba:
    # sus ventanas se acumulaban de una ejecución a otra hasta tumbarlo (264).
    return ["tmux", "-L", aparte, "-f", "/dev/null"] if aparte else ["tmux"]


# Órdenes que pueden CREAR el servidor de tmux. No importan por lo que hacen,
# sino por de quién queda colgando el servidor que arrancan.
_PUEDEN_CREAR_SERVIDOR = {"new-session", "new"}

# El cgroup propio lo da `procesos` (decisión 344, que generaliza ésta). Aquí
# sólo se envuelve lo que puede crear el servidor, con `run` y no con `Popen`:
# tmux vuelve en el acto y su salida hace falta.
def _hay_donde_desasir() -> bool:
    return procesos.puede_desasir()


def _correr(args: list[str], entrada: str | None = None) -> str:
    orden = [*orden_base(), *args]

    # 🔴 El servidor de tmux hereda el cgroup de quien lo arranca (decisión 153).
    # `hub-web` corre bajo systemd, y systemd mata el cgroup entero al parar o
    # reiniciar una unidad: si el servidor nace ahí dentro, una caída de la web
    # se lleva por delante TODAS las sesiones de trabajo. Pasó el 2026-09-04 —
    # tres abortos de `hub-web` en 81 segundos, tres servidores de tmux muertos.
    # Envolver sólo lo que puede crear el servidor basta: si ya existe, ninguna
    # otra orden lo re-parenta.
    desasida = args and args[0] in _PUEDEN_CREAR_SERVIDOR and _hay_donde_desasir()
    if desasida:
        orden = [*procesos.prefijo_scope(), *orden]

    try:
        salida = subprocess.run(
            orden, input=entrada, capture_output=True, text=True,
            timeout=10, check=False,
        )
    except FileNotFoundError as exc:  # tmux no instalado
        raise TmuxNoDisponible("tmux no está en el PATH") from exc

    # Si el que falló fue `systemd-run`, se repite a pelo. No puede duplicar una
    # sesión: cuando no consigue montar el scope, ni siquiera llega a ejecutar
    # la orden. Y quedarse sin terminal por no poder aislar un cgroup sería
    # cambiar un riesgo por una avería.
    if desasida and salida.returncode != 0:
        try:
            salida = subprocess.run(
                [*orden_base(), *args], input=entrada, capture_output=True,
                text=True, timeout=10, check=False,
            )
        except FileNotFoundError as exc:
            raise TmuxNoDisponible("tmux no está en el PATH") from exc
    if salida.returncode != 0:
        err = salida.stderr.strip()
        # 🔴 «error connecting to …» es lo que dice tmux cuando el SOCKET no
        # existe, que es el estado normal de quien acaba de instalar el hub y
        # todavía no ha abierto ninguna sesión. Faltaba en esta lista, así que
        # se convertía en `RuntimeError` y tumbaba `/trabajo` —la pantalla
        # principal— a 500 desnudo.
        #
        # No se detectó nunca porque en la máquina de quien lo escribió siempre
        # hay tmux corriendo: apareció al clonar el producto en limpio y
        # arrancarlo, que es exactamente lo que hará quien lo reciba. Quitar
        # tmux del PATH tampoco lo destapaba —eso da `FileNotFoundError`, que
        # sí estaba cubierto—: hay que tenerlo instalado y sin servidor.
        sin_servidor = (
            "no server running" in err
            or "failed to connect" in err
            or "error connecting" in err
            or "no such file or directory" in err.lower()
        )
        if sin_servidor:
            raise TmuxNoDisponible(err)
        raise RuntimeError(f"tmux {' '.join(args)} falló: {err}")
    return salida.stdout


def version() -> str | None:
    """La versión de tmux de esta máquina (`tmux -V`): None si no está, y ""
    si está pero no se pudo leer (no es lo mismo, y decir «no está» mentiría).

    Para el texto de una incidencia (C-0468). No necesita servidor, y va por
    el adaptador como toda orden de tmux. Sólo pasa algo con forma de versión
    («3.4», «3.3a», «next-3.6»): lo demás que dijera no sale de aquí."""
    try:
        salida = _correr(["-V"])
    except TmuxNoDisponible:
        return None
    except (RuntimeError, subprocess.SubprocessError) as exc:
        # Regla dura 21: lo que falla de tmux se dice, no se traga.
        print(f"[tmux] no se pudo leer su versión: {exc}", flush=True)
        return ""
    m = re.fullmatch(r"tmux\s+([\w.+-]{1,20})", salida.strip())
    return m.group(1) if m else ""


# La época del servidor, para las dos lecturas que la sacan: `servidor` y el
# último campo de `listar_ventanas`. Tienen que dar el mismo valor, y por eso
# es una sola cadena (C-0581).
_FORMATO_EPOCA = "#{pid}:#{start_time}"
_EPOCA_VALIDA = re.compile(r"\d+:\d+")


def servidor() -> str | None:
    """La época del servidor de tmux, «pid:inicio»; sin servidor, None.

    Si cambia entre dos snapshots, hubo un reinicio: es como se detecta que se
    perdió una sesión de trabajo sin depender de ningún hook. Y con ella van
    `binding` y `descartado`, porque un `%N` sólo es la misma ventana mientras
    viva su servidor.

    🔴 No basta el pid (C-0581, decisión 511): tras reiniciar WSL los pid
    vuelven a empezar, y el servidor nuevo tuvo el mismo que uno anterior. El
    corte no se vio y adoptó los vínculos de aquél, cuyos `%N` eran otras
    ventanas. El arranque (`#{start_time}`, en segundos) los distingue.
    """
    try:
        epoca = _correr(["display-message", "-p", _FORMATO_EPOCA]).strip()
    except TmuxNoDisponible:
        return None
    return epoca if _EPOCA_VALIDA.fullmatch(epoca) else None


def _titulo_por_defecto() -> set[str]:
    """tmux pone el hostname como título cuando nadie lo setea."""
    host = socket.gethostname()
    return {host.lower(), host.split(".")[0].lower()}


def limpiar_titulo(titulo: str) -> str:
    return _GLIFO_INICIAL.sub("", titulo).strip()


def tiene_glifo_estado(titulo: str) -> bool:
    """Si el título lo está escribiendo algo que reporta estado, o sea Claude.

    Se pregunta por el glifo y no por `pane_current_command` porque el comando
    no es de fiar en los dos sentidos: hay quien arranca el asistente por un
    envoltorio (`node`, un alias) y hay paneles con `vim` o `python` que no
    reportan nada. Sin esto, un panel con vim se pintaba «detenido» y mandaba a
    mirar un sitio donde no había pasado nada.
    """
    return bool(titulo) and limpiar_titulo(titulo) != titulo


def es_spinner(titulo: str) -> bool:
    """Si el título viene con el spinner de Claude Code, o sea: está pensando.

    Toma el título entero y no el carácter suelto a propósito: quien la llama
    tiene un `pane_title`, y hacerle recortar el primer carácter es una forma
    fácil de equivocarse con un título vacío.
    """
    if not titulo:
        return False
    return _BRAILLE[0] <= ord(titulo[0]) <= _BRAILLE[1]


def inferir_etiqueta(titulo: str, cwd: str, comando: str) -> str:
    """Etiqueta legible del panel.

    Claude Code ya escribe en `pane_title` una descripción viva de lo que hace la
    sesión, así que cuando existe es mejor que cualquier cosa que podamos inferir.
    Para shells sueltas se compone con carpeta + comando + rama de git.
    """
    limpio = limpiar_titulo(titulo)
    if limpio and limpio.lower() not in _titulo_por_defecto():
        return limpio

    carpeta = Path(cwd).name or cwd
    partes = [carpeta]
    if comando and comando not in SHELLS:
        partes.append(comando)
    rama = rama_git(cwd)
    if rama:
        partes.append(rama)
    return " · ".join(partes)


def rama_git(cwd: str) -> str | None:
    try:
        salida = subprocess.run(
            ["git", "-C", cwd, "branch", "--show-current"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
    except (FileNotFoundError, subprocess.SubprocessError):
        return None
    rama = salida.stdout.strip()
    return rama or None


def listar_paneles(incluir_espejos: bool = False) -> list[dict]:
    """Todos los paneles del servidor, sin importar quién los abrió.

    Las sesiones espejo del hub se excluyen por defecto: comparten ventanas con
    la sesión original y duplicarían cada panel.
    """
    try:
        crudo = _correr(["list-panes", "-a", "-F", _FORMATO])
    except TmuxNoDisponible:
        return []

    paneles = []
    for linea in crudo.splitlines():
        campos = linea.split("\t")
        if len(campos) < 8:
            continue
        session, window, pane, pane_id, cwd, titulo, comando, activo = campos[:8]
        if not incluir_espejos and session.startswith(PREFIJO_ESPEJO):
            continue
        paneles.append(
            {
                "session": session,
                "window_idx": int(window) if window.isdigit() else 0,
                "pane_idx": int(pane) if pane.isdigit() else 0,
                "pane_id": pane_id,
                "cwd": cwd,
                "titulo": titulo,
                "comando": comando,
                "activo": activo == "1",
                # Sin los campos (tmux viejo) se asume automático, como en
                # `listar_ventanas`: es el caso común.
                # Por el final: van los últimos a propósito, y un tabulador en
                # el título del panel desplazaría un índice contado desde el
                # principio (revisor de C-0479).
                "nombre_ventana": campos[-2] if len(campos) > 9 else "",
                "a_mano": len(campos) > 9 and campos[-1] == "0",
                "marca": campos[-3] if len(campos) > 10 else "",
            }
        )
    return paneles


_FORMATO_VENTANA = (
    "#{window_index}\t#{window_name}\t#{window_active}\t#{window_panes}\t"
    "#{pane_current_command}\t#{pane_title}\t#{pane_current_path}\t"
    # `automatic-rename` distingue un nombre puesto a mano de uno que inventa
    # tmux: renombrar una ventana lo apaga solo. Verificado contra tmux.
    "#{automatic-rename}\t"
    # El ancho real de la ventana. La vista lo compara con el suyo: si no
    # coinciden se pierden caracteres al final de cada línea, y sin este dato
    # no hay forma de verlo.
    "#{window_width}\t"
    # El panel activo y el servidor: con ellos se cierra la ventana (396), y
    # salen de la misma llamada que el índice. Al final, para no mover los de
    # antes. El servidor es su época, la misma cadena que `servidor()` (C-0581).
    "#{pane_id}\t" + _FORMATO_EPOCA + "\t#{@hub_nombre}"
)


# 🔴 Transitorio, como `dados` (C-0479): los nombres fijos con que el hub abría
# sus propias ventanas con `-n` —el orquestador, el asistente, los agentes
# del inventario—. Sin esto, las cinco ventanas de tareas viejas del
# orquestador salían en «Sin organizar» como «orquestador», las cinco iguales
# (medido el 24-nov en la instancia de prueba). `test_nombre_de_ventana`
# comprueba que siguen casando con `orquestador.VENTANA`, `asistente.VENTANA` y
# los `nombre_ventana="…"` fijos de `agentes.py`.
_NOMBRES_DEL_HUB = frozenset({"orquestador", "asistente", "agente", "capa-base",
                              "nuevo-proyecto", "nuevo-kit"})
_PREFIJOS_DEL_HUB = ("agente:", "mantenedor:")


def etiqueta_de_ventana(nombre: str, a_mano: bool, titulo: str, cwd: str,
                        comando: str, dados: Iterable[str] = (), marcada: bool = False) -> str:
    """El nombre visible de una ventana: la única puerta (C-0479, decisión 454).

    Lo pone el dueño o nadie. Si la renombró él, manda su nombre; si no, el
    título que pinta Claude Code o, en una shell, carpeta + comando + rama
    (`inferir_etiqueta`). La pestaña y el árbol de Trabajo salen de aquí, y
    por eso dicen lo mismo de la misma ventana.

    `a_mano` es `#{automatic-rename}` apagado, y eso sólo prueba que alguien
    le puso nombre: un `-n` también lo apaga, y el hub abría así todas las
    suyas con el nombre del slot. Desde C-0479 las abre con el nombre como
    `automatic-rename-format`, que lo deja encendido; las ya abiertas siguen
    apagadas, y tmux-resurrect conserva ese «off» al restaurar.

    🔴 `dados` es TRANSITORIO: los nombres que el hub ponía con `-n` a esas
    ventanas viejas —el de su sesión y el de su slot—, para no tomarlos por
    un nombre del dueño; los fijos de sus propias ventanas (`_NOMBRES_DEL_HUB`)
    van siempre. Sobra cuando ya no quede ninguna ventana abierta antes de
    C-0479. Un dueño que renombre una ventana justo con el nombre de
    su slot verá el título: es el precio, y es raro. `marcada` lo evita: el
    nombre es el de su sesión y se sabe que lo puso él (C-0610).
    """
    if a_mano and nombre and (marcada or not _lo_puso_el_hub(nombre, dados)):
        return nombre
    return inferir_etiqueta(titulo, cwd, comando)


def lo_puso_el(nombre: str, dados: Iterable[str] = ()) -> bool:
    """Si ese nombre de ventana lo escribió el dueño, y no el hub ni un programa."""
    return bool(nombre) and nombre not in SHELLS and not _lo_puso_el_hub(nombre, dados)


def _lo_puso_el_hub(nombre: str, dados: Iterable[str] = ()) -> bool:
    return (nombre in set(dados) or nombre in _NOMBRES_DEL_HUB
            or nombre.startswith(_PREFIJOS_DEL_HUB))


def listar_ventanas(session: str, dados: dict[int, Iterable[str]] | None = None) -> list[dict]:
    """Ventanas de una sesión, con la etiqueta de su panel activo.

    `dados`, por índice de ventana, los nombres que el hub le pudo poner sin
    que fueran del dueño (el de su slot); el de la sesión va siempre. Ver
    `etiqueta_de_ventana`."""
    validar_sesion(session)
    try:
        crudo = _correr(["list-windows", "-t", f"={session}", "-F", _FORMATO_VENTANA])
    except (TmuxNoDisponible, RuntimeError):
        return []

    ventanas = []
    for linea in crudo.splitlines():
        campos = linea.split("\t")
        if len(campos) < 7:
            continue
        indice, nombre, activa, paneles, comando, titulo, cwd = campos[:7]
        # Sin el campo (tmux viejo) se asume automático, que es el caso común.
        automatico = campos[7] != "0" if len(campos) > 7 else True
        idx = int(indice) if indice.isdigit() else 0
        suyos = {session, *((dados or {}).get(idx) or ())}
        marcada = len(campos) > 11 and bool(campos[11])
        etiqueta = etiqueta_de_ventana(nombre, not automatico, titulo, cwd, comando, suyos, marcada)
        ventanas.append(
            {
                "indice": idx,
                "nombre": nombre,
                "activa": activa == "1",
                "paneles": int(paneles) if paneles.isdigit() else 1,
                "comando": comando,
                # Un nombre puesto a mano MANDA sobre el título de Claude Code.
                # Antes no: renombrar guardaba bien el nombre en tmux y la
                # pestaña seguía pintando `pane_title`, que Claude Code
                # reescribe cada pocos segundos. El renombrado funcionaba y
                # parecía roto, que es la peor combinación.
                "etiqueta": etiqueta,
                "renombrada": not automatico and bool(nombre) and (marcada or not _lo_puso_el_hub(nombre, suyos)),
                "ancho": int(campos[8]) if len(campos) > 8 and campos[8].isdigit() else None,
                "cwd": cwd,
                "pane_id": campos[9] if len(campos) > 9 else "",
                "servidor": (campos[10] if len(campos) > 10 and _EPOCA_VALIDA.fullmatch(campos[10])
                             else None),
            }
        )
    return ventanas


# El último fallo de tmux al leer la actividad, para decirlo una vez por racha
# y no en cada carga de /trabajo (regla 21, revisión cruzada de C-0352).
_FALLO_DE_ACTIVIDAD: str | None = None


def actividad_de_ventanas() -> tuple[int | None, dict[tuple[str, int], dict]]:
    """Cuándo arrancó el servidor y, por ventana, cuándo tuvo actividad y qué
    corre AHORA en cada uno de sus paneles: `{(sesión, índice): {"actividad":
    segundos desde 1970, "paneles": [{"pane_id", "pid", "comando"}]}}`. Sin
    servidor, `(None, {})`.

    `window_activity` lo mueve cualquier salida del panel —el prompt al nacer,
    el eco de lo que se teclea—; medido en tmux 3.4 (C-0352): una shell recién
    abierta queda en su segundo de creación hasta que alguien escribe. El
    comando es `pane_current_command` en el instante de leer, no el de la
    muestra, que puede tener 20 s (revisión cruzada): dentro del margen del
    arranque, lanzar algo en una shell no la saca por la actividad, y sí por
    esto. Sólo lectura, una llamada, y sin las sesiones espejo, que comparten
    ventanas con la suya.
    """
    try:
        crudo = _correr(["list-panes", "-a", "-F",
                         "#{start_time}\t#{session_name}\t#{window_index}\t#{window_activity}\t"
                         "#{pane_id}\t#{pane_pid}\t#{pane_current_command}"])
    except TmuxNoDisponible:
        return None, {}   # sin servidor no hay ventanas: nada que decir
    except RuntimeError as exc:
        # Se dice, una vez por racha: tragárselo dejaba la lista de shells sin
        # usar vacía sin que nada dijera por qué (regla 21).
        global _FALLO_DE_ACTIVIDAD
        if str(exc) != _FALLO_DE_ACTIVIDAD:
            print(f"[tmux] no se pudo leer la actividad de las ventanas: {exc}", flush=True)
            _FALLO_DE_ACTIVIDAD = str(exc)
        return None, {}
    _decir_que_vuelve()
    arranque, ventanas = None, {}
    for linea in crudo.splitlines():
        campos = linea.split("\t")
        if len(campos) < 7 or not all(c.isdigit() for c in (campos[0], campos[2], campos[3], campos[5])):
            continue
        if campos[1].startswith(PREFIJO_ESPEJO):
            continue
        arranque = int(campos[0])
        ventana = ventanas.setdefault((campos[1], int(campos[2])), {"actividad": int(campos[3]), "paneles": []})
        ventana["paneles"].append({"pane_id": campos[4], "pid": int(campos[5]), "comando": campos[6]})
    return arranque, ventanas


def _decir_que_vuelve() -> None:
    """El final de una racha de fallos de `actividad_de_ventanas`, dicho."""
    global _FALLO_DE_ACTIVIDAD
    if _FALLO_DE_ACTIVIDAD is not None:
        print("[tmux] la actividad de las ventanas vuelve a leerse", flush=True)
        _FALLO_DE_ACTIVIDAD = None


# Directorios de usuario que systemd NO pone en el PATH y que sí están en el de
# una shell de login. Se añaden a mano a todo lo que el hub lanza.
_BIN_DE_USUARIO = ("~/.local/bin", "~/.npm-global/bin", "~/bin")


def path_de_usuario(extra: str | None = None) -> str:
    """El PATH que debe ver lo que el hub lanza, con `extra` delante si se pasa.

    🔴 Salió de un fallo real y silencioso. `hub-web` corre bajo **systemd de
    usuario**, cuyo PATH es `/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:
    /sbin:/bin` — sin `~/.local/bin`. Todo lo que el hub abría en tmux heredaba
    ese PATH mutilado, así que el asistente no encontraba su propio comando
    `hub` y contestaba, muy convencido: *«hub no está en el PATH de esta sesión;
    prueba abrir el chat desde la interfaz del hub»* — que es exactamente de
    donde venía.

    No se ve probando a mano porque una shell interactiva sí tiene el PATH bueno:
    el mismo comando funciona escrito por el usuario y falla lanzado por el hub.
    """
    partes = [extra] if extra else []
    partes += [str(Path(d).expanduser()) for d in _BIN_DE_USUARIO]
    actual = os.environ.get("PATH", "")
    vistos: list[str] = []
    for parte in [*partes, *actual.split(os.pathsep)]:
        if parte and parte not in vistos:
            vistos.append(parte)
    return os.pathsep.join(vistos)


def con_entorno(comando: str, entorno: dict[str, str] | None) -> str:
    """`comando` con su entorno DENTRO, por `env`.

    🔴 `-e PATH=…` de tmux no llega al proceso: medido el 2-nov con tmux
    3.4 (C-0041), una ventana pedida con el PATH de `hub-web` y
    `-e PATH=<el del usuario>` arrancó `/usr/bin/claude` 2.1.112 en vez del
    `claude` 2.1.280 del dueño. Es el fallo de la decisión 231, que se había
    arreglado en `abrir_ventana` y seguía vivo en las otras tres primitivas.
    Por eso el entorno va aquí, en un solo sitio, para todas.

    Medido otra vez el 6-nov (C-0058, `test_tmux_entorno.py`): tmux pone el
    PATH del CLIENTE que da la orden, con comando y sin él; otra variable por
    `-e` sí llega. Sin comando no se manda nada: la shell de login lee su
    perfil, y su PATH sale igual con `-e PATH` que sin él. Las primitivas ya no
    llevan `-e`, y su `entorno` sólo sirve con comando.
    """
    if not entorno:
        return comando
    asignaciones = " ".join(shlex.quote(f"{k}={v}") for k, v in entorno.items())
    return f"env {asignaciones} {comando}"


def literal(texto: str) -> str:
    """Un nombre o una ruta tal cual, sin que tmux lo lea como formato (C-0078).

    `-c` y `-n` de `new-window`/`new-session`/`respawn-pane`, `rename-window` y
    `select-pane -T` expanden formatos, y `#(orden)` en un formato **ejecuta**
    la orden. Medido con tmux 3.4 en un servidor aparte (3-nov): una ruta
    `#(touch x)` en `-c` crea `x`; en `-n` el nombre se queda vacío (se
    evalúa) y en una de dos mediciones también lo creó. `##` es el `#` literal
    en los cinco. El
    `-e` no expande y no se escapa. Lo que pase por aquí puede venir de una
    carpeta clonada, del nombre de un slot o de un cwd restaurado (reglas 9-10).
    """
    return texto.replace("#", "##")


def _nombre_sin_fijar(destino: str, nombre: str) -> list[str]:
    """Lo que se encadena a la orden que crea una ventana con `-n` para que su
    nombre no cuente como puesto a mano (C-0479, decisión 454).

    `-n` apaga `automatic-rename`, igual que un `rename-window`, y
    `etiqueta_de_ventana` no podía distinguir el nombre que pone el hub del
    que pone el dueño. Con el nombre como `automatic-rename-format` y el
    renombrado automático encendido, tmux enseña el mismo nombre en su barra
    y la ventana sigue contando como automática; si el dueño la renombra,
    tmux lo apaga solo. Medido con tmux 3.4 en un servidor aparte (24-nov):
    `##` sale `#`, `#(` sin escapar EJECUTA la orden y escapado con `literal`
    no, y sin `-t` el `set-option` cae en la ventana activa del cliente, no
    en la recién creada: por eso va el destino explícito.
    """
    formato = literal(nombre)
    return [";", "set-option", "-w", "-t", destino, "automatic-rename-format", formato,
            ";", "set-option", "-w", "-t", destino, "automatic-rename", "on"]


def nueva_ventana(
    session: str,
    ruta: str | None = None,
    nombre: str | None = None,
    comando: str | None = None,
    entorno: dict[str, str] | None = None,
    a_mano: bool = False,
) -> int | None:
    """Crea una ventana y devuelve su índice, para poder navegar hasta ella.

    `a_mano` sólo si el nombre lo escribió el dueño: entonces cuenta como suyo
    y manda sobre el título (`etiqueta_de_ventana`). Si lo pone el hub, no.

    Sin `ruta` se abre donde está la ventana actual de esa sesión, que es lo que
    significa «una ventana más aquí». 🔴 Sin el `-c`, tmux hereda el cwd de quien
    creó la SESIÓN: para todo lo que abre el hub eso es `hub-web`, que corre bajo
    systemd desde el directorio del hub. El botón daba una shell en el código del
    hub en vez de en el proyecto, y no había nada en la pantalla que lo explicara.
    """
    validar_sesion(session)
    args = ["new-window", "-P", "-F", "#{window_index}", *al_final(session)]
    # `-c` admite un formato de tmux, resuelto contra el destino: es el idioma
    # de tmux para «aquí mismo» y evita una consulta extra.
    args += ["-c", literal(ruta) if ruta else "#{pane_current_path}"]
    if nombre:
        args += ["-n", literal(nombre)]
    if comando:
        args.append(con_entorno(comando, entorno))
    # En la misma orden: `new-window` sin `-d` deja la nueva como la actual de
    # su sesión, y `=sesión:` es ella.
    if nombre and not a_mano:
        args += _nombre_sin_fijar(f"={session}:", nombre)
    salida = _correr(args).strip()
    return int(salida) if salida.isdigit() else None


def existe_sesion(session: str) -> bool:
    validar_sesion(session)
    try:
        _correr(["has-session", "-t", f"={session}"])
        return True
    except (RuntimeError, TmuxNoDisponible):
        return False


def nueva_sesion(
    session: str,
    ruta: str | None = None,
    nombre_ventana: str | None = None,
    comando: str | None = None,
    entorno: dict[str, str] | None = None,
    conservar: bool = False,
    a_mano: bool = False,
) -> None:
    """Crea la sesión desasida. `a_mano`, como en `nueva_ventana`.

    El comando va aquí y no en un `send-keys` posterior a propósito: `new-session`
    lo arranca **como** el proceso de la ventana, sin pasar por una shell cuyo
    prompt habría que adivinar. Es la diferencia entre lanzar un proceso y
    teclear en una terminal ajena (decisión 22).
    """
    validar_sesion(session)
    args = ["new-session", "-d", "-s", session]
    if ruta:
        args += ["-c", literal(ruta)]
    if nombre_ventana:
        args += ["-n", literal(nombre_ventana)]
    if comando:
        args.append(con_entorno(comando, entorno))
    if nombre_ventana and not a_mano:
        args += _nombre_sin_fijar(f"={session}:", nombre_ventana)
    # Ver `abrir_ventana`: aquí importa aún más, porque una sesión cuyo único
    # comando muere desaparece ENTERA, y con ella cualquier forma de mirar.
    if conservar:
        args += [";", "set-option", "-p", "-t", f"={session}:", "remain-on-exit", "on"]
    _correr(args)


def panel_de_sesion(session: str) -> str:
    """El panel activo de una sesión: lo que `new-session -d` no devuelve.

    🔴 **`list-panes`, no `display-message`.** `display-message -p -t "=sesión"
    "#{pane_id}"` devuelve una línea VACÍA: con un destino de sesión no hay panel
    con el que resolver el formato, y da igual que haya un cliente atacado —se
    midió con y sin—. Es prima hermana de la decisión 21: otro comando de tmux
    que acepta el prefijo `=` y luego no hace lo que parece.

    El síntoma no era un error, y por eso duró: `slots.abrir()` sólo entra aquí
    cuando **no hay servidor de tmux**, o sea en una instalación recién hecha
    (decisión 151). La ventana se abría bien, así que parecía funcionar; lo que
    no pasaba era el `vincular()` de después, y el slot se quedaba sin su
    ventana. Justo el caso que la decisión 151 existía para arreglar, y justo el
    que no se ve en una máquina donde siempre hay tmux abierto.
    """
    validar_sesion(session)
    paneles = _correr(["list-panes", "-t", f"={session}", "-F", "#{pane_id}"]).split()
    return paneles[0] if paneles else ""


def renombrar_ventana(session: str, indice: int, nombre: str) -> None:
    validar_sesion(session)
    _correr(["rename-window", "-t", f"={session}:{int(indice)}", literal(nombre)])


def poner_nombre(pane_id: str, nombre: str) -> str:
    """El nombre de una sesión, en su ventana, y cómo le quedó: tmux escapa
    algunos signos. Por el panel y no por el índice, que tmux reasigna."""
    validar_panel(pane_id)
    # `--`: un nombre que empieza por guion no es una opción.
    _correr(["rename-window", "-t", pane_id, "--", literal(nombre)])
    return _correr(["display-message", "-p", "-t", pane_id, "#{window_name}"]).rstrip("\n")


def marcar_nombre(pane_id: str, marca: str) -> None:
    """De qué sesión es el nombre que lleva la ventana (`nombre_sesion`)."""
    validar_panel(pane_id)
    _correr(["set-option", "-w", "-t", pane_id, "@hub_nombre", marca])


def soltar_nombre(pane_id: str) -> None:
    """La ventana vuelve a llamarse como diga lo que corre dentro."""
    validar_panel(pane_id)
    _correr(["set-option", "-w", "-t", pane_id, "automatic-rename", "on"])
    quitar_marca(pane_id)


def quitar_marca(pane_id: str) -> None:
    """El nombre se queda, pero ya no es el de una sesión."""
    validar_panel(pane_id)
    _correr(["set-option", "-w", "-u", "-t", pane_id, "@hub_nombre"])


class ServidorDistinto(RuntimeError):
    """El panel salió del muestreo de un servidor de tmux que ya no es el de
    ahora: su `%N` puede ser hoy otra ventana."""


def cerrar_ventana_de(pane_id: str, epoca: str | None) -> bool:
    """Mata la ventana que contiene `pane_id` y todo lo que corra dentro.
    Acción destructiva (decisión 396).

    Por el panel y no por `sesión:índice`: tmux reasigna los índices libres,
    y el segundo clic sobre una fila vieja mataba otra ventana. Con `%N`, si
    el panel ya no existe tmux falla en vez de elegir otra: devuelve False
    («ya estaba cerrada»). `epoca` es la del servidor del muestreo con el
    que se pintó lo que se pulsó (`servidor()`); los `%N` se reutilizan al
    reiniciar tmux, y si no coincide no se cierra nada (`ServidorDistinto`).
    Se compara como texto: con el pid a secas, una página pintada antes de
    reiniciar WSL pasaba con el mismo pid y mataba otra ventana (C-0581)."""
    validar_panel(pane_id)
    actual = servidor()
    if actual is None:
        return False  # sin servidor no queda ninguna ventana abierta
    if epoca is None or str(epoca) != str(actual):
        raise ServidorDistinto("tmux se reinició desde que se pintó esta página")
    try:
        _correr(["kill-window", "-t", pane_id])
    except RuntimeError as exc:
        if "can't find pane" in str(exc):
            return False
        raise
    return True


def seleccionar_ventana(destino: str, indice: int) -> None:
    """Cambia la ventana activa de `destino`.

    Se usa contra la sesión ESPEJO, nunca contra la real: así moverte por la UI
    no arrastra de ventana a quien esté atacado en la terminal nativa.
    """
    validar_sesion(destino)
    _correr(["select-window", "-t", f"={destino}:{int(indice)}"])


# ── Las sesiones espejo de la terminal embebida (las usa `terminal`) ─────────


def listar_sesiones() -> list[tuple[str, int, int]]:
    """(nombre, clientes atacados, epoch de creación) de cada sesión."""
    crudo = _correr(["list-sessions", "-F", "#{session_name}\t#{session_attached}\t#{session_created}"])
    sesiones = []
    for linea in crudo.splitlines():
        partes = linea.split("\t")
        if len(partes) < 3:
            continue
        try:
            sesiones.append((partes[0], int(partes[1] or 0), int(partes[2] or 0)))
        except ValueError:
            continue
    return sesiones


def agrupar_sesion(origen: str, nombre: str) -> None:
    """Crea `nombre` en el grupo de `origen`: mismas ventanas, tamaño propio.

    🔴 tmux NO falla si `origen` no existe: lee `-t` como el nombre de un
    grupo y lo crea, con una shell vacía en el cwd de quien llama. Quien llama
    comprueba antes que exista (`terminal.crear_espejo`)."""
    validar_sesion(origen)
    validar_sesion(nombre)
    _correr(["new-session", "-d", "-t", origen, "-s", nombre])


def ajustar_ventana_a_quien_mira(session: str, indice: int) -> None:
    """`aggressive-resize` en esa ventana, y sin `-g`: con `-g` la opción queda
    puesta en todo el servidor, también en las sesiones del dueño."""
    validar_sesion(session)
    _correr(["set-window-option", "-t", f"={session}:{int(indice)}", "aggressive-resize", "on"])


def clientes_y_grupo() -> list[tuple[str, str]]:
    """(sesión del cliente, grupo de esa sesión) de cada cliente atacado."""
    crudo = _correr(["list-clients", "-F", "#{client_session}\t#{session_group}"])
    return [(p[0], p[1]) for p in (l.split("\t") for l in crudo.splitlines()) if len(p) >= 2]


def grupo_de_sesion(session: str) -> str:
    """El grupo de la sesión, o "" si no está agrupada.

    🔴 **`=sesión:`, con los dos puntos.** Con `-t =sesión` a secas
    `display-message` devuelve una línea VACÍA para `#{session_group}` —medido
    en tmux 3.4, con y sin cliente atacado—, prima de lo de `panel_de_sesion`.
    Vacía, `terminal._hay_otro_espectador` contestaba siempre «nadie» y la
    ventana se encogía con la terminal del dueño mirándola (C-0087)."""
    validar_sesion(session)
    return _correr(["display-message", "-p", "-t", f"={session}:", "#{session_group}"]).strip()


def activar_raton(session: str) -> None:
    """La rueda entra en el copy-mode. `mouse` es opción de sesión: sólo ésa.

    Sin `=`: `set-option` es el único que NO acepta ese prefijo («no such
    session: =hub-…»), y callado el síntoma era «el scroll no va» (regla dura
    21). El nombre ya pasó por `validar_sesion`."""
    validar_sesion(session)
    _correr(["set-option", "-t", session, "mouse", "on"])


def matar_sesion(session: str) -> None:
    """Mata la sesión entera. Acción destructiva: hoy sólo la usan los espejos."""
    validar_sesion(session)
    _correr(["kill-session", "-t", f"={session}"])


def escribir_titulo(pane_id: str, titulo: str) -> None:
    """Escribe la etiqueta de vuelta a tmux para que aparezca en la status bar."""
    validar_panel(pane_id)
    _correr(["select-pane", "-t", pane_id, "-T", literal(titulo)])


def al_final(session: str) -> list[str]:
    """Dónde va una ventana nueva: detrás de la última de su sesión.

    🔴 Sin esto tmux le da el número libre más bajo, y tras cerrar una la
    siguiente se colaba en ese hueco, a media lista: no se veía cuál era la
    última que se abrió (21-oct). Y no se renumera al cerrar, a propósito: la
    terminal se reconecta y los enlaces apuntan por número de ventana, y
    renumerar los haría caer en otra sin que nada lo dijera.
    """
    validar_sesion(session)
    return ["-a", "-t", f"={session}:{{end}}"]


def abrir_ventana(ruta: str, nombre: str, comando: str | None = None,
                  session: str | None = None,
                  conservar: bool = False,
                  entorno: dict[str, str] | None = None,
                  a_mano: bool = False) -> str:
    """Abre una ventana nueva en la ruta del slot.

    La UI LANZA terminales, no las hospeda: sin PTY, sin rendering, sin resize.
    `a_mano`, como en `nueva_ventana`.
    """
    args = ["new-window", "-P", "-F", "#{pane_id}", "-c", literal(ruta), "-n", literal(nombre)]
    # 🔴 Sin `-e PATH=`: se probó y NO llega al proceso —la ventana nueva sale
    # con el PATH del CLIENTE que la pide, que desde systemd es el del servicio
    # y encuentra otro `claude` (decisión 231)—. El PATH va DENTRO del comando
    # con `env`, que es lo que la regla dura 18 ya prescribía para el primer
    # panel de una sesión; ver `slots.abrir`.
    if session:
        args += al_final(session)
    if comando:
        args.append(con_entorno(comando, entorno))
    # 🔴 `remain-on-exit` en la MISMA orden que crea la ventana, no en otra
    # después: un comando que muere al instante cerraría la ventana entre las
    # dos y se llevaría el motivo (decisión 231). `new-window` deja la ventana
    # nueva como actual de su sesión, y `-t =sesion:` es esa ventana.
    if conservar and session:
        args += [";", "set-option", "-p", "-t", f"={session}:", "remain-on-exit", "on"]
    if nombre and not a_mano and session:
        args += _nombre_sin_fijar(f"={session}:", nombre)
    pane_id = _correr(args).strip()
    # Sin sesión no hay destino que nombrar en la misma orden: va después, por
    # el panel. Si la ventana muere entre las dos, sólo queda su nombre mal
    # contado, y se dice (regla 21).
    if nombre and not a_mano and not session and PANEL_VALIDO.match(pane_id):
        try:
            _correr(_nombre_sin_fijar(pane_id, nombre)[1:])
        except (RuntimeError, TmuxNoDisponible) as exc:
            print(f"[tmux] no se pudo dejar automático el nombre de {pane_id}: {exc}", flush=True)
    return pane_id


def panel_enfocado(excluir: set[str] | None = None) -> str | None:
    """El panel donde el usuario estuvo escribiendo más recientemente.

    **`pane_active` no sirve para esto**, y la primera versión de este diseño lo
    daba por bueno: medido contra su tmux, `#{pane_active}` vale 1 en el panel
    activo de **cada** ventana —diez paneles abiertos, diez «activos»—. Con eso,
    una nota sin destino explícito caía en cualquiera.

    Lo que sí distingue es `client_activity`: el epoch de la última vez que se
    usó cada cliente atacado. Con sus tres pantallas daba 1787937361 (hace 9 min),
    1787937266 y 1787872737 (hace 18 h), que separa perfectamente dónde está de
    dónde estuvo ayer.

    Del cliente más reciente se toma su sesión, y de ella el panel activo de su
    ventana activa. Si ese cliente está en una sesión espejo del hub, el pane_id
    que sale es el **real**: las espejo comparten ventanas con la original, así
    que el id es el mismo y la atribución funciona igual.
    """
    excluir = excluir or set()
    try:
        crudo = _correr(["list-clients", "-F", "#{client_activity}\t#{client_session}"])
    except (TmuxNoDisponible, RuntimeError):
        return None

    candidatos = []
    for linea in crudo.splitlines():
        campos = linea.split("\t")
        if len(campos) < 2 or not campos[0].strip().isdigit():
            continue
        sesion = campos[1].strip()
        if not sesion or sesion in excluir or not NOMBRE_VALIDO.match(sesion):
            continue
        candidatos.append((int(campos[0]), sesion))

    # Del más reciente al más antiguo, y se prueba hasta que uno resuelva: la
    # lista de clientes puede traer sesiones que ya no existen.
    for _, sesion in sorted(candidatos, reverse=True):
        panel = _panel_activo_de(sesion)
        if panel:
            return panel
    return None


def _panel_activo_de(session: str) -> str | None:
    """El panel activo de la ventana activa de una sesión.

    Con `list-panes` y un filtro, y **no** con `display-message -t =<sesión>`:
    ese devuelve una línea vacía para `#{pane_id}` —comprobado—, así que la
    resolución fallaba en silencio y ninguna nota encontraba nunca su slot.
    """
    try:
        salida = _correr([
            "list-panes", "-t", f"={session}", "-s", "-F", "#{pane_id}",
            "-f", "#{&&:#{window_active},#{pane_active}}",
        ])
    except (TmuxNoDisponible, RuntimeError):
        return None
    primero = salida.strip().splitlines()
    return primero[0].strip() if primero else None


def panel_a_la_vista(session: str) -> str | None:
    """El panel que enseña ahora mismo esa sesión, o `None` si no se puede saber."""
    validar_sesion(session)
    return _panel_activo_de(session)


def titulo_panel(pane_id: str) -> str | None:
    """El `pane_title` crudo, con su glifo de estado. None si el panel murió.

    🔴 **Se pide el `pane_id` junto al título y se comprueba que coincide**, y
    no es puntillismo: `display-message -t %999` sobre un panel que ya no existe
    **sale con código 0 y devuelve una cadena vacía**. Medido el 18-sep, no
    supuesto. Sin esta comprobación esta función nunca devolvía `None`, así que
    la rama «el panel ya no existe» de `entrega.quien_hay` era **código muerto**:
    un panel cerrado se rechazaba igual —porque `tui.detectar` tampoco encuentra
    a nadie— pero con el motivo equivocado, y quien leyera el registro buscaría
    un agente que se salió a una shell donde lo que había era una ventana
    cerrada. Dos averías distintas contadas como la misma.
    """
    validar_panel(pane_id)
    try:
        salida = _correr(
            ["display-message", "-p", "-t", pane_id, "#{pane_id}\t#{pane_title}"]
        )
    except (TmuxNoDisponible, RuntimeError):
        return None
    visto, _, titulo = salida.partition("\t")
    return titulo.strip() if visto.strip() == pane_id else None


def comando_de_panel(pane_id: str) -> str:
    """El proceso en primer plano del panel. Cadena vacía si no se puede leer.

    Es la señal FUERTE sobre qué hay dentro: lo reporta tmux del tty, no lo
    pinta la aplicación. Sirve para afirmar («aquí corre `codex`»), nunca para
    negar: quien arranca un agente por un envoltorio o un alias hace que esto
    diga `node` o `sh` con el agente perfectamente vivo — ver `tiene_glifo_estado`.
    """
    validar_panel(pane_id)
    try:
        return _correr(
            ["display-message", "-p", "-t", pane_id, "#{pane_current_command}"]
        ).strip()
    except (TmuxNoDisponible, RuntimeError):
        return ""


def modo_de_entrada(pane_id: str) -> dict | None:
    """Cómo lee ahora lo que se teclea el programa de ese panel. Sólo lee.

    `None` si no se puede saber, que no es lo mismo que «no hay nada raro».

    🔴 Se le pregunta al terminal (`tcgetattr` de su tty), no a tmux ni a xterm.
    La señal que parecía obvia, si el programa pidió el pegado con marcas, no
    distingue nada: tmux 3.4 se lo declara al navegador siempre y
    `#{bracket_paste_flag}` sale vacío. Medido el 30-dic con programas reales
    (C-0639):

        cat, input() de python, una shell que arranca   canónico, con eco
        read -s, sudo, getpass, ssh-keygen              canónico, SIN eco: una clave
        bash en su prompt, python, vim, less            ni canónico ni eco

    En modo canónico el terminal de Linux junta el renglón él mismo y tira lo
    que pase de 4.095 bytes. Dentro de un `ssh` el tty de aquí está siempre en
    crudo: una clave que pida la otra máquina no se ve.

    `historial`: líneas que se ha subido en el modo de copia de tmux, o `None` si
    no está abierto. Con él abierto, lo tecleado no llega al programa.
    `pid`: el del panel.
    """
    validar_panel(pane_id)
    try:
        crudo = _correr(["display-message", "-p", "-t", pane_id,
                         "#{pane_id}\t#{pane_tty}\t#{alternate_on}\t#{pane_in_mode}\t#{scroll_position}\t#{pane_pid}"])
    except (TmuxNoDisponible, RuntimeError):
        return None
    # `rstrip` sólo del salto: los últimos campos pueden venir vacíos.
    visto, tty, alterna, en_modo, subido, pid = (crudo.rstrip("\n").split("\t") + [""] * 6)[:6]
    if visto != pane_id or not tty.startswith("/dev/"):
        return None
    try:
        # `O_NOCTTY`: `hub-web` corre sin terminal propio, y abrir uno sin esto
        # se lo daría. `O_NONBLOCK`: no quedarse esperando a nadie.
        fd = os.open(tty, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            locales = termios.tcgetattr(fd)[3]
        finally:
            os.close(fd)
    except (OSError, termios.error):
        return None
    return {
        "canonico": bool(locales & termios.ICANON),
        "eco": bool(locales & termios.ECHO),
        "pantalla_completa": alterna == "1",
        "historial": (int(subido) if subido.isdigit() else 0) if en_modo not in ("", "0") else None,
        "pid": int(pid) if pid.isdigit() else None,
    }


def panel_muerto(pane_id: str) -> bool:
    """Si el proceso del panel ya terminó (y la ventana sigue por `remain-on-exit`)."""
    validar_panel(pane_id)
    return _correr(["display-message", "-p", "-t", pane_id, "#{pane_dead}"]).strip() == "1"


def conservar_al_morir(pane_id: str, conservar: bool) -> None:
    """`remain-on-exit` sobre UN panel: que morir deje el error a la vista.

    Sin esto, un comando que falla al arrancar cierra la ventana y se lleva el
    motivo: el hub lo daba por abierto y nadie veía el «option … is invalid»
    (decisión 231). Se enciende sólo mientras se comprueba el arranque y se
    apaga después, para que salir de un agente a mano siga cerrando la ventana.
    """
    validar_panel(pane_id)
    _correr(["set-option", "-p", "-t", pane_id, "remain-on-exit", "on" if conservar else "off"])


def matar_panel(pane_id: str) -> None:
    """Mata un panel y lo que corre dentro. Acción destructiva: sólo sobre
    paneles que abrió el hub (el de un entrevistador, el de una tarea), nunca
    sobre una ventana de trabajo del dueño."""
    validar_panel(pane_id)
    _correr(["kill-pane", "-t", pane_id])


def pid_del_panel(pane_id: str) -> int | None:
    """El proceso raíz del panel: el que tmux arrancó, no lo que corre encima."""
    validar_panel(pane_id)
    salida = _correr(["display-message", "-p", "-t", pane_id, "#{pane_pid}"]).strip()
    return int(salida) if salida.isdigit() else None


def relanzar_panel(pane_id: str, ruta: str, comando: str,
                   entorno: dict[str, str] | None = None) -> None:
    """Mata lo que corre en el panel y arranca `comando` en el MISMO panel.

    El mismo y no uno nuevo porque el id del panel es lo que casa al slot, a
    las esperas del orquestador y a la pestaña de /trabajo: con `respawn-pane`
    ninguno se entera de que debajo cambió el proceso (decisión 268).
    """
    validar_panel(pane_id)
    args = ["respawn-pane", "-k", "-t", pane_id, "-c", literal(ruta)]
    args.append(con_entorno(comando, entorno))
    _correr(args)


def capturar_panel(pane_id: str, unir_lineas: bool = False,
                   con_historia: bool = False) -> str:
    """Lo que se ve en el panel ahora mismo. Cadena vacía si no se puede leer.

    `unir_lineas` pide `-J`, que junta las líneas que el terminal partió por
    ancho. Hace falta para **buscar** un texto: un comando de 37 caracteres en
    un panel de 30 sale cortado en dos y no casa con la cadena que se escribió.
    """
    validar_panel(pane_id)
    try:
        # `con_historia` pide también el scrollback (`-S -`). Hace falta para
        # leer lo que escribió un proceso que murió: el rótulo «Pane is dead»
        # que pinta tmux desplaza su salida fuera de la pantalla visible
        # (medido: sin `-S` la captura traía sólo el rótulo).
        return _correr(["capture-pane", "-p", *(["-J"] if unir_lineas else []),
                        *(["-S", "-"] if con_historia else []),
                        "-t", pane_id])
    except (TmuxNoDisponible, RuntimeError):
        return ""


# Nombre del búfer de tmux que usa el hub. Fijo y propio: `load-buffer` sin `-b`
# apila en la pila global y pisaría lo que el usuario tenga copiado a mano.
BUFER = "hub-asistente"


# Lo que se quita de un texto antes de pegarlo: C0 entero menos `\t` y `\n`,
# `DEL` y C1 entero. `\r` no llega aquí: se normaliza antes.
_DE_CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f]")
_FIN_DE_LINEA = re.compile(r"\r\n?")


def limpiar_pegado(texto: str) -> tuple[str, int]:
    """El texto sin caracteres de control, y cuántos se quitaron (C-0428).

    🔴 `paste-buffer -p` envuelve el texto en `ESC[200~` … `ESC[201~`, y la TUI
    de dentro se fía de esas dos marcas para saber qué es pegado y qué es
    alguien tecleando. **tmux no filtra un `ESC[201~` que venga dentro del
    texto.** Medido con tmux 3.4, en un panel propio que vuelca en crudo lo que
    recibe: `hola ESC[201~ \\r Texto fuera del marco` llegó con DOS fines de
    pegado, y lo de detrás del primero —el `\\r`, que es un Enter, y el resto—
    como teclas sueltas. En un mensaje de fuera eso es teclear en la sesión de
    otro, sin marco (reglas duras 15 y 22).

    No se busca la secuencia `ESC[201~`: se quita **todo** carácter de control
    (U+0000–U+001F, U+007F y U+0080–U+009F) menos el tabulador y el salto de
    línea. Una lista de secuencias prohibidas siempre va por detrás de la
    siguiente; sin `ESC` —ni U+009B, el `CSI` de un solo carácter— no hay
    secuencia que empezar, y a un mensaje de texto no le hace falta ninguno.

    `\\r\\n` y `\\r` son finales de línea (un formulario web, un texto de
    Windows) y se vuelven `\\n` ANTES de quitar: quitarlos sin más pegaría una
    línea con la siguiente. Eso no cuenta como quitar. Al panel le llega igual
    que cualquier otro salto: `paste-buffer` saca cada LF como CR, pero dentro
    del pegado.

    La cuenta existe para decirlo (regla dura 21): un mensaje al que se le
    quitó algo y nadie lo apunta es un mensaje cambiado a escondidas.

    Función pura y aquí, en el adaptador, para que haya una sola copia: la usa
    `entrega.entregar` (la puerta) y otra vez `pegar_en_panel` (segunda red).
    """
    return _DE_CONTROL.subn("", _FIN_DE_LINEA.sub("\n", texto))


def pegar_en_panel(pane_id: str, texto: str, enter: bool = True) -> int:
    """Escribe un texto en un panel como si se hubiera pegado, y lo despacha.

    Devuelve cuántos caracteres de control quitó del texto (`limpiar_pegado`):
    lo normal es 0.

    🔴 Sólo se llama sobre el panel del asistente, y quien llama debe haberlo
    validado por id (regla dura 15). Aquí no se comprueba de quién es el panel:
    esta capa es el adaptador de tmux y no conoce esa política.

    **`send-keys` con el texto no sirve**, y no es una preferencia de estilo:
    Claude Code despacha con Enter, así que un mensaje de tres líneas se enviaría
    como tres mensajes sueltos y el tercero contestaría al primero. `load-buffer`
    + `paste-buffer` entrega el bloque entero; el Enter va después y aparte, ya
    con el mensaje completo en el prompt.

    🔴 **`-p` no es opcional.** Se comprobó contra el asistente real: sin él, un
    `paste-buffer` normal manda los saltos de línea como pulsaciones de Enter y
    el mensaje se parte igual que con `send-keys` —«Preséntate en una frase» y
    «y di qué no puedes hacer» llegaron como dos mensajes, y el segundo contestó
    fuera de contexto—. `-p` envuelve el texto en *bracketed paste*, que es como
    la TUI distingue un pegado de alguien tecleando.

    El texto viaja por **stdin**, no en la línea de comandos: es texto libre del
    usuario y puede tener cualquier cosa dentro, incluidas comillas.

    🔴 **Y va limpio de caracteres de control** (C-0428): `-p` pone las marcas
    del pegado pero no quita las que traiga el texto. Aquí es la segunda red
    —`entrega.entregar` ya lo limpió— y la única para quien no pasa por esa
    puerta: `abrir_en`, restaurar, el asistente e `/intercambio`.
    """
    validar_panel(pane_id)
    texto, quitados = limpiar_pegado(texto)
    _correr(["load-buffer", "-b", BUFER, "-"], entrada=texto)
    # `-d` borra el búfer tras pegarlo: no deja el mensaje colgando en la pila.
    _correr(["paste-buffer", "-b", BUFER, "-p", "-t", pane_id, "-d"])
    if enter:
        enter_en_panel(pane_id)
    return quitados


def enter_en_panel(pane_id: str) -> None:
    """Sólo la tecla Enter, sin texto. Despacha lo que ya esté escrito."""
    tecla_en_panel(pane_id, "Enter")


# Las únicas teclas que el hub puede pulsar. Es una lista cerrada a propósito:
# `send-keys` acepta cualquier cosa, incluido texto entero, y ahí es donde vive
# el peligro que describe la decisión 22. Con esto, lo peor que puede llegar a
# un panel por esta puerta es un dígito o un Escape.
TECLAS_PERMITIDAS = frozenset({"Enter", "Escape", *(str(d) for d in range(10))})


def tecla_en_panel(pane_id: str, tecla: str) -> None:
    """Pulsa UNA tecla de la lista cerrada en un panel.

    Existe aparte de `pegar_en_panel` porque **el pegado no sirve para un menú**:
    se comprobó contra el cuadro de permisos de Claude Code, y un `1` entregado
    por `paste-buffer -p` no selecciona nada —el *bracketed paste* está pensado
    para campos de texto, y un menú espera una pulsación—. Con `send-keys` el
    dígito sí elige la opción.
    """
    validar_panel(pane_id)
    if tecla not in TECLAS_PERMITIDAS:
        raise DestinoInvalido(f"tecla no permitida: {tecla!r}")
    _correr(["send-keys", "-t", pane_id, tecla])
