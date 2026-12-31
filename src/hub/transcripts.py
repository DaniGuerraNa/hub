"""Lectura de los transcripts de Claude Code.

Es la base del asistente: su historial no se almacena en
ninguna parte: **es** el transcript JSONL que Claude Code ya escribe. El hub lo
lee y lo pinta. Nada se duplica (principio 1: el hub indexa, no copia).

La razón de que esto exista como módulo aparte del asistente es el factor de
reducción. Medido con este filtro sobre los cinco transcripts más grandes de la
una máquina real (2026-08-28): de 14,2 MB a 108 KB (135×) en el mejor caso, y de
7,9 MB a 507 KB (16×) en el peor, que es una sesión larguísima de conversación
donde casi todo el volumen ya era texto humano. **El peor caso cabe holgado en
una ventana de contexto**, y por eso el asistente no necesita un modelo grande
para contestar «qué se hizo ayer en tal proyecto»: filtrar es determinista y es
trabajo del hub; resumir es del modelo.

(El plan original decía «173×» sobre una estimación previa. No se reproduce con
el filtro real, que además conserva uuid y timestamp por mensaje. Regla dura 13:
la cifra se corrige, no se defiende.)

Tres niveles, para que quien pregunta decida cuánto baja:

    índice     — qué sesiones hubo, cuándo y de qué van
    esqueleto  — todo el texto humano y del modelo, sin ruido de herramientas
    zoom       — el detalle crudo de un tramo, cuando el esqueleto no basta

Un transcript se está escribiendo mientras se lee: la última línea puede estar a
medias. Aquí eso nunca es un error, sólo una línea menos.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from . import modelos, recordar, tiempos
from .ganchos import cupo as _cupo
from .models import Proyecto

# Sólo estos dos tipos de línea cuentan qué pasó. El resto —`mode`,
# `permission-mode`, `file-history-snapshot`, `attachment`, `system`,
# `last-prompt`, `queue-operation`…— es maquinaria de la sesión.
TIPOS_UTILES = ("user", "assistant")


_NO_ALFANUMERICO = re.compile(r"[^a-zA-Z0-9]")

# Cuánto texto de una herramienta se conserva en la línea colapsada. Lo que
# importa es reconocer la acción, no reproducirla.
ANCHO_HERRAMIENTA = 60


def slug_de(ruta: str) -> str:
    """Nombre del directorio de transcripts para una ruta de trabajo.

    Cada carácter no alfanumérico pasa a `-`. Comprobado contra el disco:
    `/mnt/c/Users/ana_/proyectos/tienda` → `-mnt-c-Users-ana--proyectos-tienda`.
    La doble `--` sale de `ana_/`: **dos caracteres no alfanuméricos seguidos
    son dos guiones, no uno.** No se colapsan, y colapsarlos hacía que el hub
    buscara los transcripts en un directorio que no existe.
    """
    return _NO_ALFANUMERICO.sub("-", str(Path(ruta).expanduser()).rstrip("/"))


def raiz() -> Path:
    """Donde Claude Code guarda sus transcripts: un directorio por ruta de trabajo.

    🔴 La única puerta (C-0049). Había tres raíces y sólo una leía
    `HUB_TRANSCRIPTS`, que `INSTALAR.md` documenta: quien la ponía veía Consumo
    e Inventario en una carpeta y /contexto, las conversaciones y el
    orquestador en otra. Se lee en cada llamada y no al importar, como
    `tmux.orden_base`: una constante se quedaría con la respuesta vieja, y la
    suite la apunta a una carpeta que no existe para no leer los transcripts
    reales de quien la ejecuta.
    """
    declarado = os.environ.get("HUB_TRANSCRIPTS")
    return Path(declarado) if declarado else Path.home() / ".claude" / "projects"


def directorio_de(cwd: str) -> Path:
    """El directorio de transcripts de una ruta de trabajo, exista o no.

    Se armaba a mano (raíz más `slug_de`) en cuatro sitios (C-0091): el día
    que Claude Code cambie cómo nombra la carpeta, se cambia aquí.
    """
    return raiz() / slug_de(cwd)


def directorios_de(proyecto: Proyecto) -> list[Path]:
    """Los directorios de transcripts de un proyecto: uno por ruta suya.

    Un proyecto se trabaja desde varias rutas —se orquesta desde `/mnt/c` y su
    código vive en `~/dev`— y cada una tiene su propio directorio.
    """
    vistos: dict[str, Path] = {}
    for ruta in proyecto.todas_las_rutas():
        camino = directorio_de(ruta)
        if camino.is_dir():
            vistos[camino.name] = camino
    return list(vistos.values())


# --------------------------------------------------------------------------- #
# Lectura cruda
# --------------------------------------------------------------------------- #


def leer_lineas(ruta: Path) -> Iterator[dict[str, Any]]:
    """Las líneas del JSONL ya parseadas, saltándose las rotas.

    Una línea a medio escribir es lo normal cuando la sesión está viva, y una
    sesión viva es justo el caso que más interesa mirar. Reventar ahí dejaría al
    asistente ciego sobre lo que está pasando ahora mismo.
    """
    try:
        with ruta.open(encoding="utf-8") as f:
            for linea in f:
                linea = linea.strip()
                if not linea:
                    continue
                try:
                    dato = json.loads(linea)
                except (json.JSONDecodeError, ValueError):
                    continue
                if isinstance(dato, dict):
                    yield dato
    except OSError:
        return


def escrito_a_mano(desde: float) -> Iterator[str]:
    """Lo que la persona escribió en sus sesiones tocadas desde `desde` (epoch),
    un mensaje cada vez y sin repetir los de una sesión retomada o bifurcada.

    Sólo lo que Claude Code marca como `origin: human`: ni avisos del sistema, ni
    subagentes, ni lo que lanza un programa (`claude -p`). Lo que lleva un
    pegado o es una orden (`/…`) tampoco es algo que ella dijera."""
    vistos: set[int] = set()
    for directorio in _todos_los_directorios():
        for ruta in jsonl_de(directorio):
            if mtime(ruta) < desde:
                continue
            for d in leer_lineas(ruta):
                origen = d.get("origin")
                if (d.get("type") != "user" or not isinstance(origen, dict) or origen.get("kind") != "human"
                        or d.get("isMeta") or d.get("isSidechain")):
                    continue
                texto = _texto_de(d).strip()
                if not texto or texto[0] in "</" or "<pasted_content" in texto or hash(texto) in vistos:
                    continue
                vistos.add(hash(texto))
                yield texto


def ruta_de_sesion(session_id: str, directorios: list[Path] | None = None) -> Path | None:
    """Localiza el archivo de una sesión. None si el id no es válido o no está."""
    # Un id de sesión es el nombre de un archivo: si viene de una URL y no se
    # valida, `../../..` sale del directorio de transcripts. Es un UUID, el
    # mismo criterio que al reanudar (`modelos.es_sesion`, C-0092).
    if not modelos.es_sesion(session_id):
        return None
    for directorio in directorios if directorios is not None else _todos_los_directorios():
        candidato = directorio / f"{session_id}.jsonl"
        if candidato.is_file():
            return candidato
    return None


def _todos_los_directorios() -> list[Path]:
    carpeta = raiz()
    if not carpeta.is_dir():
        return []
    try:
        return sorted(d for d in carpeta.iterdir() if d.is_dir())
    except OSError:
        return []


# --------------------------------------------------------------------------- #
# Nivel 1 — índice
# --------------------------------------------------------------------------- #


@tiempos.medido
def resumir_sesion(ruta: Path) -> dict[str, Any] | None:
    """Ficha de una sesión sin bajar a su contenido.

    El título no se inventa ni se pide a un modelo: Claude Code ya escribe
    líneas `ai-title` con el que él mismo puso. Si hay varias —una sesión larga
    cambia de tema— manda la última.

    Para sacarla hay que leer el archivo entero, y una sesión larga pesa
    megas: se recuerda mientras el archivo no cambie (`recordar.por_archivo`,
    C-0310). Es la única ficha recordada del hub —los slots y el asistente la
    piden por `conversaciones.ficha`, que delega aquí—, y cada quien recibe
    su copia, porque `listar_sesiones` le añade el proyecto.
    """
    return recordar.por_archivo(ruta, _resumir, copia=dict)


def _resumir(ruta: Path) -> dict[str, Any] | None:
    inicio = fin = None
    titulo = rama = cwd = None
    mensajes = 0
    humanos = 0
    primera = None

    for dato in leer_lineas(ruta):
        tipo = dato.get("type")
        if tipo == "ai-title":
            titulo = dato.get("aiTitle") or titulo
            continue
        if tipo not in TIPOS_UTILES or dato.get("isSidechain"):
            continue
        ts = dato.get("timestamp")
        if ts:
            inicio = inicio or ts
            fin = ts
        rama = dato.get("gitBranch") or rama
        cwd = cwd or dato.get("cwd")
        mensajes += 1
        if tipo == "user" and _texto_de(dato):
            humanos += 1
            # Lo primero que se le pidió: es como la recuerda una persona
            # cuando aún no hay título. Lo que empieza por «<» lo escribe
            # Claude Code (avisos de comandos, recordatorios), no quien la usa.
            texto = _texto_de(dato)
            if primera is None and not texto.startswith("<"):
                primera = " ".join(texto.split())[:140]

    if not mensajes:
        return None

    return {
        "id": ruta.stem,
        "titulo": titulo,
        "primera": primera,
        "inicio": inicio,
        "fin": fin,
        "duracion_min": _duracion_min(inicio, fin),
        "mensajes": mensajes,
        "turnos": humanos,
        "rama": rama,
        "cwd": cwd,
        "bytes": _tamano(ruta),
    }


@tiempos.medido
def listar_sesiones(
    proyectos: list[Proyecto],
    proyecto_id: str | None = None,
    desde: str | None = None,
    limite: int = 30,
) -> list[dict[str, Any]]:
    """Índice de sesiones, de la más reciente a la más vieja.

    `desde` es una fecha ISO y se aplica sobre el mtime del archivo **antes** de
    abrirlo. Es lo que hace que preguntar por «ayer» no cueste leer los 15 MB de
    todo lo demás.
    """
    corte = _a_epoch(desde)
    candidatos: list[tuple[float, Path, str | None]] = []

    for proyecto in proyectos:
        if proyecto_id and proyecto.id != proyecto_id:
            continue
        for directorio in directorios_de(proyecto):
            for archivo in jsonl_de(directorio):
                tocado = mtime(archivo)
                if corte is not None and tocado < corte:
                    continue
                candidatos.append((tocado, archivo, proyecto.id))

    candidatos.sort(key=lambda c: c[0], reverse=True)

    sesiones = []
    for _, archivo, dueno in candidatos[: max(0, limite)]:
        ficha = resumir_sesion(archivo)
        if ficha:
            ficha["proyecto_id"] = dueno
            sesiones.append(ficha)
    return sesiones


def jsonl_de(directorio: Path) -> list[Path]:
    try:
        return [a for a in directorio.iterdir() if a.is_file() and a.suffix == ".jsonl"]
    except OSError:
        return []


# --------------------------------------------------------------------------- #
# Nivel 2 — esqueleto
# --------------------------------------------------------------------------- #


def esqueleto(ruta: Path, limite: int | None = None, desde_uuid: str | None = None,
              tapar: Callable[[str], str] | None = None) -> dict[str, Any]:
    """La conversación sin el ruido: todo el texto, las herramientas en una línea.

    Qué se tira y por qué:
      `isSidechain`  — son subagentes; su conversación no es esta conversación.
      `thinking`     — razonamiento intermedio, no lo que se dijo ni lo que se hizo.
      `tool_result`  — la salida de una herramienta, que es el 99 % del volumen.
      el `input`     — de una llamada sólo queda su nombre y su argumento clave.

    Qué se conserva íntegro: **todo el texto** de `user` y `assistant`. Es lo
    único que cuenta qué pasó, y recortarlo sería resumir, que no es de este lado.

    `desde_uuid` devuelve sólo lo posterior a ese mensaje, que es como el chat
    pide lo nuevo sin releer la conversación entera en cada sondeo.

    `tapar` pasa por el argumento de cada herramienta ANTES de que la etiqueta
    lo recorte (el secretario tapa llaves, C-0419): recortada, una llave ya no
    casa con su patrón y saldría a medias. Sólo por ése: el resto de la entrada
    (lo que escribe un Write, por ejemplo) no se enseña y tapar el transcript
    entero lo hacía veinte veces más lento. El texto no se recorta aquí: quien
    lo enseñe lo tapa.
    """
    todos: list[dict[str, Any]] = []
    corte = -1

    for dato in leer_lineas(ruta):
        if dato.get("type") not in TIPOS_UTILES or dato.get("isSidechain"):
            continue
        mensaje = _condensar(dato, tapar)
        if not mensaje:
            continue
        todos.append(mensaje)
        if desde_uuid and mensaje["uuid"] == desde_uuid:
            # El uuid marca lo ya visto: se descarta él y todo lo anterior.
            corte = len(todos) - 1

    # Si el uuid no aparece, `corte` sigue en -1 y se devuelve la conversación
    # entera: la sesión se limpió o se compactó bajo los pies del chat, y
    # repintarlo todo es preferible a dejarlo en blanco.
    mensajes = todos[corte + 1:] if corte >= 0 else todos

    if limite is not None and limite >= 0:
        mensajes = mensajes[-limite:]

    return {"id": ruta.stem, "mensajes": mensajes}


def respuesta_tras(ruta: Path, marca: str, hasta_el_siguiente: bool = False) -> str | None:
    """Lo que dijo el asistente después del ÚLTIMO mensaje del usuario que
    lleva `marca`, junto. None si la marca no está en esa conversación.

    La usan el orquestador (su marca es única por espera) y el secretario
    (`[Del secretario…]`, la misma siempre: la última es la de ahora). Era
    código del orquestador; dos copias serían dos lecturas que se separan.

    `hasta_el_siguiente` corta en el siguiente mensaje del usuario: en la
    sesión del dueño, él sigue escribiendo después, y lo que la sesión le
    conteste a él no es la respuesta al secretario (revisor de C-0225)."""
    mensajes = esqueleto(ruta)["mensajes"]
    inicio = next((i for i in range(len(mensajes) - 1, -1, -1)
                   if mensajes[i].get("rol") == "user" and marca in (mensajes[i].get("texto") or "")), None)
    if inicio is None:
        return None
    textos = []
    for m in mensajes[inicio + 1:]:
        if hasta_el_siguiente and m.get("rol") == "user" and (m.get("texto") or "").strip():
            break
        if m.get("rol") == "assistant" and (m.get("texto") or "").strip():
            textos.append(m["texto"])
    return "\n\n".join(textos).strip()


def _condensar(dato: dict[str, Any], tapar: Callable[[str], str] | None = None) -> dict[str, Any] | None:
    """Un mensaje reducido a texto + herramientas. None si no queda nada."""
    texto = _texto_de(dato)
    herramientas = _herramientas_de(dato, tapar)
    if not texto and not herramientas:
        return None
    return {
        "uuid": dato.get("uuid"),
        "rol": dato.get("type"),
        "ts": dato.get("timestamp"),
        "texto": texto,
        "herramientas": herramientas,
    }


def _bloques(dato: dict[str, Any]) -> list[dict[str, Any]]:
    """Los bloques de contenido, ya venga como lista o como string plano.

    `user.message.content` es **string** cuando el usuario escribe y **lista** cuando
    lleva `tool_result`. `assistant.message.content` es siempre lista. Normalizar
    aquí evita que cada consumidor se acuerde de las dos formas.
    """
    contenido = (dato.get("message") or {}).get("content")
    if isinstance(contenido, str):
        return [{"type": "text", "text": contenido}]
    if isinstance(contenido, list):
        return [b for b in contenido if isinstance(b, dict)]
    return []


def _texto_de(dato: dict[str, Any]) -> str:
    partes = [b.get("text", "") for b in _bloques(dato) if b.get("type") == "text"]
    return "\n".join(p for p in partes if p).strip()


def _herramientas_de(dato: dict[str, Any], tapar: Callable[[str], str] | None = None) -> list[str]:
    return [
        etiqueta_herramienta(b.get("name", "?"), b.get("input"), tapar)
        for b in _bloques(dato)
        if b.get("type") == "tool_use"
    ]


# El argumento que identifica cada herramienta, en orden de preferencia. Sin
# esto la línea colapsada diría sólo «Edit», que no distingue una edición de otra.
ARGUMENTO_CLAVE = ("file_path", "command", "pattern", "path", "url", "description",
                   "query", "notebook_path", "prompt")


def etiqueta_herramienta(nombre: str, entrada: Any, tapar: Callable[[str], str] | None = None) -> str:
    """Una llamada a herramienta en ~60 caracteres: `[Bash: uv run pytest]`.
    `tapar`, antes de recortar (ver `esqueleto`)."""
    if not isinstance(entrada, dict):
        return f"[{nombre}]"
    for clave in ARGUMENTO_CLAVE:
        valor = entrada.get(clave)
        if isinstance(valor, str) and valor.strip():
            resumen = " ".join((tapar(valor) if tapar else valor).split())
            if len(resumen) > ANCHO_HERRAMIENTA:
                resumen = resumen[: ANCHO_HERRAMIENTA - 1] + "…"
            separador = " " if clave == "file_path" else ": "
            return f"[{nombre}{separador}{resumen}]"
    return f"[{nombre}]"


# --------------------------------------------------------------------------- #
# Nivel 3 — zoom
# --------------------------------------------------------------------------- #


def zoom(ruta: Path, desde: str | None = None, hasta: str | None = None) -> dict[str, Any]:
    """El tramo crudo entre dos uuids, con lo que el esqueleto descarta.

    Es la válvula de escape: cuando el esqueleto dice «aquí hubo 14 ediciones» y
    hace falta saber cuáles. Se pide por tramo justamente para que el volumen no
    vuelva por la puerta de atrás.
    """
    dentro = desde is None
    lineas: list[dict[str, Any]] = []

    for dato in leer_lineas(ruta):
        if dato.get("type") not in TIPOS_UTILES:
            continue
        uuid = dato.get("uuid")
        if not dentro:
            if uuid == desde:
                dentro = True
            else:
                continue
        lineas.append(_crudo(dato))
        if hasta and uuid == hasta:
            break

    return {"id": ruta.stem, "desde": desde, "hasta": hasta, "lineas": lineas}


def _crudo(dato: dict[str, Any]) -> dict[str, Any]:
    """Como viene, menos los campos de transporte que no dicen nada al leerlo."""
    mensaje = dato.get("message") or {}
    return {
        "uuid": dato.get("uuid"),
        "rol": dato.get("type"),
        "ts": dato.get("timestamp"),
        "sidechain": bool(dato.get("isSidechain")),
        "modelo": mensaje.get("model"),
        "contenido": _bloques(dato),
    }


# --------------------------------------------------------------------------- #
# Ocupación de la ventana de contexto — vía B
# --------------------------------------------------------------------------- #

# Lo que ocupa la ventana es la entrada del último turno, cacheada o no. La
# salida no cuenta: ya está dentro de la entrada del turno siguiente.
CAMPOS_ENTRADA = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")


def ultima_ocupacion(ruta: Path) -> dict[str, Any] | None:
    """Tokens ocupados según el último `usage` del transcript.

    Es el **respaldo** de la medición de contexto, no la vía principal: la exacta
    es el JSON que Claude Code pasa al statusline, que es el
    número que enseña `/context`. Esta se calcula y funciona sin configurar nada,
    pero necesita saber el tamaño de la ventana del modelo para dar un
    porcentaje. Verificado contra el transcript real: 363.229 tokens.
    """
    ultimo = None
    for dato in leer_lineas(ruta):
        if dato.get("type") != "assistant" or dato.get("isSidechain"):
            continue
        mensaje = dato.get("message") or {}
        uso = mensaje.get("usage")
        if isinstance(uso, dict):
            ultimo = (uso, mensaje.get("model"), dato.get("timestamp"))

    if not ultimo:
        return None

    uso, modelo, ts = ultimo
    tokens = sum(int(uso.get(c) or 0) for c in CAMPOS_ENTRADA)
    return {"tokens": tokens, "modelo": modelo, "medido_en": ts, "origen": "transcript"}


# --------------------------------------------------------------------------- #
# Subagentes de una sesión
# --------------------------------------------------------------------------- #

#: Quién está vivo lo dice `ganchos/cupo.py`, que es quien los frena: así la
#: pantalla y el freno cuentan lo mismo (535).
#: Sin escribir una línea en este tiempo, un subagente ya no cuenta como vivo.
#: Una herramienta larga (una suite de tests) calla unos minutos; lo que pasa
#: de esto es uno que se interrumpió sin acabar y no va a escribir más.
SUBAGENTE_QUIETO_S = _cupo.QUIETO_S


def _ultima_linea(ruta: Path, sirve: Callable[[dict[str, Any]], bool] = lambda d: True) -> dict[str, Any] | None:
    """La última línea entera del JSONL que `sirve`, leyendo sólo su cola."""
    try:
        with ruta.open("rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 262_144))
            lineas = f.read().splitlines()
    except OSError:
        return None
    for crudo in reversed(lineas):
        try:
            dato = json.loads(crudo)
        except ValueError:
            continue   # la última puede estar a medio escribir
        if isinstance(dato, dict) and dato.get("type") in TIPOS_UTILES and sirve(dato):
            return dato
    return None


#: Hasta dónde se lee la cola buscando el último mensaje (C-0565). Detrás del
#: último mensaje van líneas pequeñas (estado, coste, modo), pero antes de él
#: puede haber copias de la petición de cientos de KB.
_COLA_MAXIMA = 4 * 1024 * 1024


def ultima_actividad(ruta: Path) -> float | None:
    """Cuándo se escribió el último mensaje de la conversación, en segundos
    desde 1970, o None si no se sabe (C-0565).

    El `timestamp` de la última línea `user` o `assistant` que no sea
    `isMeta` ni `isSidechain` (lo de un subagente no es uso del dueño). Ni la
    fecha del archivo ni la actividad de tmux: medido en 2.1.322, un
    `--resume` deja el mismo id de sesión y ninguna línea nueva, pero cambia
    la fecha del archivo, y al salir añade cinco líneas que no son mensajes;
    la ventana de tmux se mueve con la línea de estado. Lee sólo la cola,
    doblándola hasta `_COLA_MAXIMA`, y se recuerda mientras el archivo no
    cambie (`recordar.por_archivo`)."""
    return recordar.por_archivo(ruta, _ultima_actividad)


def _ultima_actividad(ruta: Path) -> float | None:
    try:
        with ruta.open("rb") as f:
            f.seek(0, 2)
            tamano = f.tell()
            cola = 262_144
            while True:
                f.seek(max(0, tamano - cola))
                lineas = f.read().splitlines()
                if tamano > cola:
                    lineas = lineas[1:]   # la primera puede estar cortada
                for crudo in reversed(lineas):
                    try:
                        dato = json.loads(crudo)
                    except ValueError:
                        continue   # la última puede estar a medio escribir
                    if (isinstance(dato, dict) and dato.get("type") in TIPOS_UTILES
                            and not dato.get("isMeta") and not dato.get("isSidechain")):
                        sello = dato.get("timestamp")
                        cuando = _a_epoch(sello) if isinstance(sello, str) else None
                        if cuando is not None:
                            return cuando
                if tamano <= cola or cola >= _COLA_MAXIMA:
                    return None
                cola *= 2
    except OSError:
        return None


def _acabado(dato: dict[str, Any] | None) -> bool:
    """Su última línea es la respuesta final: texto, sin herramientas, `end_turn`."""
    if not dato or dato.get("type") != "assistant":
        return False
    mensaje = dato.get("message") or {}
    bloques = mensaje.get("content") if isinstance(mensaje.get("content"), list) else []
    return mensaje.get("stop_reason") in ("end_turn", "stop_sequence") and not any(
        isinstance(b, dict) and b.get("type") == "tool_use" for b in bloques)


#: Lo que no se lee como frase: código y enlaces, donde un «?» no pregunta.
_NO_ES_FRASE = re.compile(r"```.*?(?:```|$)|`[^`\n]*`|https?://\S+", re.S)


def acaba_preguntando(ruta: Path) -> bool:
    """Si la última respuesta de la sesión termina con una pregunta (C-0629).

    Sólo sale un sí o un no, nunca el texto: lo usa lo que se manda al teléfono
    (regla dura 22). Se miran los dos últimos párrafos, porque tras la pregunta
    suele ir una aclaración. Medido el 23-dic en 2067 finales: 413 preguntan."""
    return recordar.por_archivo(ruta, _acaba_preguntando) or False


def _acaba_preguntando(ruta: Path) -> bool:
    dato = _ultima_linea(ruta, lambda d: not d.get("isMeta") and not d.get("isSidechain"))
    bloques = ((dato or {}).get("message") or {}).get("content")
    if not isinstance(bloques, list) or dato["type"] != "assistant":
        return False
    # Un menú de opciones sin contestar: su llamada es lo último que hay.
    if any(isinstance(b, dict) and b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion" for b in bloques):
        return True
    if not _acabado(dato):
        return False
    texto = "\n\n".join(str(b.get("text") or "") for b in bloques if isinstance(b, dict) and b.get("type") == "text")
    parrafos = [p for p in re.split(r"\n\s*\n", _NO_ES_FRASE.sub(" ", texto)) if p.strip()]
    return any("?" in p for p in parrafos[-2:])


def subagentes_vivos(ruta: Path, ahora: float | None = None) -> list[dict[str, Any]]:
    """Los subagentes que la sesión de `ruta` tiene trabajando ahora (C-0166).

    Claude Code deja cada uno en `<sesión>/subagents/agent-<id>.jsonl`, con su
    `agent-<id>.meta.json` al lado (`agentType`, `description`). Medido el
    6-nov en 2.1.280 sobre una sesión con siete: los que habían terminado
    acababan en un `assistant` con `end_turn` y sólo texto; los vivos, en una
    herramienta o en su resultado. Vivo es eso **y** haber escrito hace menos
    de `SUBAGENTE_QUIETO_S`: uno interrumpido no llega a escribir su final.

    Devuelve `{"id", "tipo", "que"}` del más reciente al más viejo; `tipo` es
    el `agentType` tal cual (el rol lo decide quien pinta) e `id` el de su
    archivo, para que quien pinta sepa cuál llega y cuál se va (C-0220)."""
    ahora = time.time() if ahora is None else ahora
    return [_ficha_de_subagente(jsonl) for cuando, jsonl in _archivos_de_subagentes(ruta)
            if ahora - cuando <= SUBAGENTE_QUIETO_S and _cupo.vivo(str(jsonl), ahora)]


#: Hasta cuándo se enseña un subagente que ya terminó, y cuántos como mucho.
SUBAGENTE_RECIENTE_S, SUBAGENTES_RECIENTES = 24 * 3600, 12


def subagentes_recientes(ruta: Path, ahora: float | None = None) -> list[dict[str, Any]]:
    """Los de `subagentes_vivos` y los que acabaron hace poco (C-0604).

    A cada uno le suma `estado` —«trabaja», «listo», o «parado» si calló sin
    escribir su final—, `segundos` (lo que lleva, o lo que tardó) y `tokens`:
    lo que ocupaba su contexto en su último mensaje, no lo que gastó en total.
    None si no se pudo leer. Los vivos van todos; de los otros, los
    `SUBAGENTES_RECIENTES` últimos."""
    ahora = time.time() if ahora is None else ahora
    vivos, otros = [], []
    for cuando, jsonl in _archivos_de_subagentes(ruta):
        if ahora - cuando > SUBAGENTE_RECIENTE_S:
            break                                 # van del más reciente al más viejo
        ultima = _ultima_linea(jsonl)
        acabado = _acabado(ultima)
        vivo = _cupo.vivo(str(jsonl), ahora)
        if not vivo and len(otros) >= SUBAGENTES_RECIENTES:
            continue
        inicio = _inicio_de(jsonl)
        dato = {**_ficha_de_subagente(jsonl),
                "estado": "trabaja" if vivo else "listo" if acabado else "parado",
                "segundos": round(max(0, (ahora if vivo else cuando) - inicio)) if inicio else None,
                # El vivo suele acabar en el resultado de una herramienta, que
                # no lleva la cuenta: la lleva su mensaje anterior.
                "tokens": _contexto_de(ultima) or _contexto_de(_ultima_linea(jsonl, _contexto_de))}
        (vivos if vivo else otros).append(dato)
    return vivos + otros


def _archivos_de_subagentes(ruta: Path) -> list[tuple[float, Path]]:
    """`(cuándo escribió, archivo)`, del más reciente al más viejo."""
    carpeta = ruta.with_suffix("") / "subagents"
    if not carpeta.is_dir():
        return []
    return sorted(((mtime(j), j) for j in map(Path, _cupo.fichas(str(carpeta)))), key=lambda x: -x[0])


def _ficha_de_subagente(jsonl: Path) -> dict[str, Any]:
    try:
        meta = json.loads(jsonl.with_suffix(".meta.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = {}
    return {"id": jsonl.stem.removeprefix("agent-"), "tipo": str(meta.get("agentType") or ""),
            "que": " ".join(str(meta.get("description") or "").split())[:80]}


def _inicio_de(jsonl: Path) -> float | None:
    """Cuándo empezó: la hora de su primera línea."""
    try:
        with jsonl.open("rb") as f:
            dato = json.loads(f.readline())
        return datetime.fromisoformat(str(dato["timestamp"]).replace("Z", "+00:00")).timestamp()
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _contexto_de(dato: dict[str, Any] | None) -> int | None:
    uso = ((dato or {}).get("message") or {}).get("usage") if isinstance((dato or {}).get("message"), dict) else None
    if not isinstance(uso, dict):
        return None
    partes = [uso.get(k) for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                                   "output_tokens")]
    return sum(p for p in partes if isinstance(p, int)) or None


# --------------------------------------------------------------------------- #
# Utilidades
# --------------------------------------------------------------------------- #


def _tamano(ruta: Path) -> int:
    try:
        return ruta.stat().st_size
    except OSError:
        return 0


def mtime(ruta: Path) -> float:
    try:
        return ruta.stat().st_mtime
    except OSError:
        return 0.0


def _a_epoch(cuando: str | None) -> float | None:
    if not cuando:
        return None
    try:
        momento = datetime.fromisoformat(cuando.replace("Z", "+00:00"))
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=timezone.utc)
    return momento.timestamp()


def _duracion_min(inicio: str | None, fin: str | None) -> int | None:
    """Cuánto duró la sesión. Es el dato del caso de uso rector: dejaste un
    proyecto trabajando y quieres saber qué salió de aquellas 7 h 51 min."""
    a, b = _a_epoch(inicio), _a_epoch(fin)
    if a is None or b is None:
        return None
    return max(0, round((b - a) / 60))
