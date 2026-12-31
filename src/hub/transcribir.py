"""Pasar a texto un audio, en casa.

🔴 **En casa y no en un servicio de fuera** (decisión 221). Lo que hay en estos
archivos es la voz de alguien —la madre de quien usa el hub, para el primer
encargo— describiendo su negocio: mandarla a transcribir a un tercero saca de la
máquina justo lo que la regla dura 22 protege, y lo haría en el formato más
íntimo que tiene este sistema.

🔴 **Y el hub no depende de whisper.** El transcriptor es un comando externo que
se declara en `encargos.yml`, por dos motivos que apuntan al mismo sitio:

- Este repo se publica y se instala en máquinas ajenas. Meter `faster-whisper`
  en las dependencias haría que quien sólo quiere el índice de proyectos se
  bajara doscientos megas de modelos que no va a usar.
- El modelo que va bien depende de la máquina. Medido aquí: `small` tarda 4,7 s
  en 105 s de audio y `base` 1,6 s. Elegir por él sería inventar su hardware.

Si no está configurado no se adivina nada y **el audio no se pierde**: se queda
aparcado con la razón escrita, que es lo que permite arreglarlo y volver a
intentarlo en vez de descubrir un hueco tres días después.
"""

from __future__ import annotations

import contextlib
import io
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path
from typing import BinaryIO, NamedTuple

# Un audio largo transcribe lento, y el relé no puede quedarse colgado en él: es
# el mismo proceso que atiende a todo el mundo. Medido con `small`, 105 s de
# audio son 4,7 s; este tope cubre un audio de diez minutos con margen de sobra.
TOPE_SEGUNDOS = 300

# El código con que NUESTRO guion dice «lo oí y no había nada»: lo fija
# `scripts/transcribir-whisper.py`. Leído como fallo, un dictado de silencio
# enseñaba «salió con código 3» y un audio mudo de un encargo se reintentaba
# hasta rendirse por plazo (C-0150). Sólo vale para ese guion (C-0186): otro
# programa declarado en `encargos.yml` no ha firmado ese contrato, y un 3 suyo
# es un fallo como cualquier otro código.
CODIGO_NADA = 3


def _guion() -> Path:
    """El transcriptor del hub. Una ruta y no tres: la usan el de por omisión,
    el servidor rápido y el contrato del código 3."""
    from . import config

    return config.RAIZ_REPO / "scripts" / "transcribir-whisper.py"


def _habla_nuestro_contrato(partes: list[str]) -> bool:
    """Si lo que se ejecuta es nuestro guion, con los argumentos que sean.

    Por el nombre del archivo y no por la ruta entera: la forma documentada
    lo declara relativo (`scripts/transcribir-whisper.py`), y una copia del
    guion en otra carpeta sigue hablando su contrato. Más estricto es lo que
    hace falta para el servidor (`_python_del_servidor`), que lo SUSTITUYE.
    """
    return any(Path(p).name == _guion().name for p in partes)


class SinTranscriptor(RuntimeError):
    """No hay comando configurado. Lleva dentro la línea que hay que escribir."""


class NoSeEntendio(RuntimeError):
    """Se ejecutó y no salió texto. No es lo mismo que no haber podido."""


def por_omision() -> list[str] | None:
    """El Whisper que ya trae Reuniones, si está preparado (decisión 295).

    No es depender de él: es no pedirle a nadie que instale dos veces lo mismo.
    El procesado de Reuniones lleva `faster-whisper` en su entorno, y quien lo
    preparó ya tiene un transcriptor que funciona en su máquina. Lo declarado
    en `encargos.yml` manda sobre esto.
    """
    from . import componentes

    python = componentes.carpeta("reuniones") / ".venv" / "bin" / "python"
    guion = _guion()
    if python.is_file() and guion.is_file():
        return [str(python), str(guion), "{audio}"]
    return None


def comando(ajustes: dict | None = None) -> list[str]:
    """Qué se ejecuta para transcribir, con `{audio}` donde va el archivo.

    Se admite una cadena o una lista. La lista es lo correcto —una cadena con un
    espacio en una ruta se parte por donde no es— pero la cadena es lo que uno
    escribe la primera vez, así que se acepta y se parte con `shlex`.
    """
    trozo = (ajustes or {}).get("transcripcion") or {}
    crudo = trozo.get("comando") or por_omision()
    if not crudo:
        raise SinTranscriptor(
            "no hay transcriptor. Lo más fácil: prepara Reuniones (su pantalla "
            "lo hace contigo), que trae Whisper, y el hub lo usa solo. O "
            "declara uno en `encargos.yml`:\n\n"
            "    transcripcion:\n"
            "      comando: [\"/ruta/a/python\", \"scripts/transcribir-whisper.py\", \"{audio}\"]"
        )
    partes = shlex.split(crudo) if isinstance(crudo, str) else [str(x) for x in crudo]
    if not any("{audio}" in p for p in partes):
        raise SinTranscriptor(
            "el comando de transcripción no dice dónde va el archivo: "
            "falta «{audio}» en alguno de sus argumentos"
        )
    return partes


def transcribir(ruta: Path, ajustes: dict | None = None) -> str:
    """El texto del audio. Levanta en vez de devolver vacío, y la diferencia importa.

    «No se pudo transcribir» y «se transcribió y no dijo nada» llevan a cosas
    distintas: lo primero se arregla y se reintenta, lo segundo se le pregunta a
    la persona. Devolver `""` en los dos casos los haría indistinguibles justo
    donde hay que distinguirlos.
    """
    from . import procesos

    ruta = Path(ruta)
    if not ruta.is_file():
        raise SinTranscriptor(f"no existe el audio «{ruta}»")

    partes = comando(ajustes)
    linea = [p.replace("{audio}", str(ruta)) for p in partes]
    try:
        # Fuera del servicio que lo pide (C-0637): Whisper en frío ocupa ~1 GB,
        # y dentro del tope de memoria de la web o de un relé el kernel lo mata.
        salida = procesos.correr_fuera(linea, timeout=TOPE_SEGUNDOS)
    except FileNotFoundError as exc:
        raise SinTranscriptor(f"no se pudo ejecutar «{linea[0]}»: {exc}") from exc
    except subprocess.TimeoutExpired as exc:
        raise SinTranscriptor(
            f"la transcripción pasó de {TOPE_SEGUNDOS} s y se cortó"
        ) from exc

    if salida.returncode == CODIGO_NADA and _habla_nuestro_contrato(partes):
        raise NoSeEntendio("no se entendió nada en el audio")
    if salida.returncode != 0:
        # El stderr entero, no un resumen: lo que falla aquí suele ser un modelo
        # que no está descargado o un ffmpeg que falta, y esos mensajes traen el
        # remedio dentro.
        raise SinTranscriptor(
            f"el transcriptor salió con código {salida.returncode}: "
            f"{(salida.stderr or '').strip()[:500]}"
        )

    return _validar(salida.stdout or "")


def _validar(texto: str) -> str:
    texto = texto.strip()
    if not texto:
        raise NoSeEntendio("el transcriptor no devolvió texto")
    if alucinacion(texto):
        raise NoSeEntendio(f"no se oyó a nadie hablar (Whisper inventó «{texto[:60]}»)")
    return texto


# ── Whisper cargado (decisión 325) ──────────────────────────────────────────
# Sólo para el transcriptor por omisión, el de Reuniones: uno declarado en
# `encargos.yml` es del dueño y se respeta tal cual.

#: Lo que se espera a que el servidor conteste una frase dictada.
ESPERA_SERVIDOR_S = 60
#: Y lo que se le suma por cada MB de audio (C-0621): media hora de voz tarda
#: más de esos 60 s, y rendirse la mandaba entera a la CPU, que tampoco acaba.
ESPERA_POR_MB_S = 10
#: Tras arrancarlo, cuánto se tarda en volver a intentarlo si no aparece.
REARRANQUE_S = 30
#: Lo que espera una frase a que acabe de cargar el servidor que ya arranca,
#: antes de irse por el camino frío (C-0292). El frío carga OTRO modelo en la
#: CPU (2,4-3,3 s, decisión 325) mientras el primero se carga: dos cargas a la
#: vez. La carga en la GPU no está medida; 8 s es el tope del informe.
ESPERA_ARRANQUE_S = 8


def _python_del_servidor(ajustes: dict) -> str | None:
    """Con qué intérprete puede servir el Whisper cargado, o None si no puede.

    Lo declarado en `encargos.yml` manda (325): el servidor sólo lo sustituye
    si lo declarado es NUESTRO guion, sin más argumentos que el audio, porque
    entonces hace lo mismo —modelo e idioma por omisión— y sólo cambia cuánto
    tarda (2,6 s frente a ~1 s, medido el 5-nov, C-0155). Con otro guion u
    otro `--modelo`, lo declarado y por su camino.
    """
    if not (ajustes.get("transcripcion") or {}).get("comando"):
        return ""   # nada declarado: el de por omisión
    try:
        partes = comando(ajustes)
    except SinTranscriptor:
        return None
    guion = _guion()
    if len(partes) == 3 and partes[2] == "{audio}" and Path(partes[1]).resolve() == guion.resolve():
        return partes[0]
    return None


#: Lo que se espera a que el servidor conteste una orden (estado, apagar).
ESPERA_ORDEN_S = 3


def cabe_el_socket(enchufe: Path) -> bool:
    """Un socket de Unix no admite rutas de más de ~104 bytes: con un HUB_HOME
    muy hondo el servidor no podría escuchar."""
    return len(str(Path(enchufe).resolve()).encode()) <= 100


def pedir(enchufe: Path, pedido: dict | str, espera: float = ESPERA_SERVIDOR_S, *,
          quien: dict | None = None) -> dict | None:
    """Una petición al servidor de Whisper cargado y su respuesta (C-0312).

    El único cliente de su socket: el dictado, `estado_servidor`,
    `apagar_servidor` y el banco de dictado pasan por aquí. `pedido` es un
    diccionario (va en una línea JSON) o la ruta del audio sola, que es lo que
    entiende un servidor de antes de C-0159. Devuelve la respuesta, o None si
    no hay nadie escuchando o no contestó a tiempo.

    `quien`, si se pasa, recibe al conectar el pid y el uid de quien escucha
    (`SO_PEERCRED`, lo da el núcleo y no el servidor) y su huella: para
    apagarlo hay que saber quién es antes de que se vaya."""
    import json
    import socket
    import struct

    from . import procesos

    linea = pedido if isinstance(pedido, str) else json.dumps(pedido, ensure_ascii=False)
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(espera)
            c.connect(str(enchufe))
            if quien is not None:
                pid, uid, _ = struct.unpack("3i", c.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED,
                                                               struct.calcsize("3i")))
                quien.update({"pid": pid, "uid": uid, "huella": procesos.huella(pid)})
            c.sendall((linea + "\n").encode())
            respuesta = json.loads(c.makefile("r", encoding="utf-8").readline())
    except (OSError, ValueError):
        return None
    return respuesta if isinstance(respuesta, dict) else None


def interprete_del_servidor() -> str | None:
    """Con qué intérprete se arranca el servidor de Whisper (C-0312): «» es
    el de por omisión (el de Reuniones), una ruta es el de lo declarado en
    `encargos.yml` si es nuestro guion tal cual, y None si lo declarado es
    otro programa: entonces no hay servidor, porque lo declarado manda (325)."""
    return _python_del_servidor(_ajustes())


def _servidor(ruta: Path, python: str = "", idioma: str = "es", medidas: dict | None = None,
              con_glosario: dict | None = None) -> str | None:
    """El texto por el servidor con Whisper cargado, o None si no está (y
    entonces se arranca para la próxima: esta frase va por el camino de siempre).

    `medidas`, si se pasa, recibe lo que el servidor midió de esa frase
    (C-0246): tiempos y duraciones, nunca el texto."""
    carpeta = ruta.parent
    enchufe = carpeta / "whisper.sock"
    # Con un HUB_HOME muy hondo el servidor no podría escuchar, y se sigue por
    # el camino de siempre.
    if not cabe_el_socket(enchufe):
        return None
    if not enchufe.exists():
        _esperar_al_que_carga(carpeta, enchufe)
    if enchufe.exists():
        # El español sin glosario va como siempre, la ruta sola: un servidor de
        # antes de C-0159 que siga cargado lo entiende. Con glosario va como
        # diccionario; uno de antes de C-0036 lo ignora y sus medidas lo dicen.
        pedido = str(ruta.resolve()) if idioma == "es" else {"ruta": str(ruta.resolve()), "idioma": idioma}
        if con_glosario:
            pedido = {"ruta": str(ruta.resolve()), "idioma": idioma, "glosario": con_glosario}
        respuesta = pedir(enchufe, pedido, ESPERA_SERVIDOR_S + ESPERA_POR_MB_S * (ruta.stat().st_size >> 20))
        if respuesta is None:
            enchufe.unlink(missing_ok=True)   # un socket huérfano de un servidor muerto
        if respuesta and "texto" in respuesta:
            if medidas is not None and isinstance(respuesta.get("medidas"), dict):
                medidas.update(respuesta["medidas"])
            return respuesta["texto"]
        if respuesta and idioma != "es":
            return None   # un servidor viejo que no sabe de idiomas: por el camino de siempre
    _arrancar_si_toca(enchufe, python)
    return None


def _marca(enchufe: Path) -> Path:
    """Donde deja su huella el servidor de `enchufe` (`whisper.arrancando`
    para el del dictado, C-0292)."""
    return Path(enchufe).with_suffix(".arrancando")


def _huella_de(marca: Path) -> dict | None:
    import json

    try:
        huella = json.loads(marca.read_text(encoding="utf-8") or "null")
    except (OSError, ValueError):
        return None
    return huella if isinstance(huella, dict) else None


def _escribir_marca(marca: Path, huella: dict | None) -> None:
    """La marca, sólo para el dueño (600) aunque ya existiera de antes."""
    import json
    import os

    fd = os.open(marca, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps(huella))
    os.chmod(marca, 0o600)


def _escucha(enchufe: Path) -> bool:
    """Si alguien escucha en el socket. Que exista el archivo no lo dice: tras
    un `kill -9` o un reinicio queda el archivo y nadie detrás (C-0312)."""
    import socket

    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as c:
            c.settimeout(0.5)
            c.connect(str(enchufe))
        return True
    except OSError:
        return False


def _arrancar_si_toca(enchufe: Path, python: str = "") -> bool:
    """Arranca el servidor si no está ni se arrancó hace poco. Devuelve si lo arrancó.

    La marca `whisper.arrancando` lleva la huella del proceso que carga
    (C-0292): quien llega mientras tanto le espera sólo si sigue vivo. Pasado
    `REARRANQUE_S` tampoco se relanza mientras esa huella siga viva: es el que
    está sirviendo. Un socket que existe y no escucha es un huérfano: se quita
    y se arranca otro. Que dos lleguen a la vez lo resuelve el cerrojo de
    `arrancar_servidor`."""
    import time

    from . import procesos

    marca = _marca(enchufe)
    try:
        reciente = time.time() - marca.stat().st_mtime < REARRANQUE_S
    except OSError:
        reciente = False
    # La huella viva antes que el socket: entre `bind` y `listen` el socket
    # existe y aún no acepta, y no es un huérfano.
    if reciente or procesos.vivo(_huella_de(marca)):
        return False
    if enchufe.exists():
        if _escucha(enchufe):
            return False
        enchufe.unlink(missing_ok=True)
    huella = _arrancar_servidor(enchufe, python) if python else _arrancar_servidor(enchufe)
    if not marca.exists():
        # No se lanzó nada (no hay con qué): que no se reintente en cada frase.
        _escribir_marca(marca, None)
    return huella is not None


def _esperar_al_que_carga(carpeta: Path, enchufe: Path) -> None:
    """Si hay un servidor cargando (lo arrancó `calentar` al empezar a grabar,
    o la frase de antes), espera a su socket hasta `ESPERA_ARRANQUE_S`, y sólo
    mientras el proceso siga vivo (C-0292): uno que no arranca —sin
    faster-whisper— no puede costar la espera entera en cada frase."""
    import json
    import time

    from . import procesos

    marca = carpeta / "whisper.arrancando"
    try:
        if time.time() - marca.stat().st_mtime >= REARRANQUE_S:
            return
        huella = json.loads(marca.read_text(encoding="utf-8") or "null")
    except (OSError, ValueError):
        return
    if not isinstance(huella, dict):
        return
    limite = time.monotonic() + ESPERA_ARRANQUE_S
    while time.monotonic() < limite and procesos.vivo(huella):
        if enchufe.exists():
            # El socket existe desde `bind` y acepta desde `listen`, justo
            # después: un `connect` en ese hueco fallaría y se tomaría por huérfano.
            time.sleep(0.05)
            return
        time.sleep(0.1)


def calentar() -> str:
    """Que el Whisper cargado esté listo para la frase que se empieza a dictar (C-0292).

    Lo llama `POST /api/voz/calentar` al empezar a grabar: la frase dura uno o
    dos segundos como poco, y la carga queda casi tapada. Uno de cada cuatro
    dictados llegaba con el servidor ya apagado (se apaga a los 15 min) y se
    pagaba entero en la CPU, cargando el modelo. Devuelve en qué quedó:
    «listo», «arrancando» o «no» (lo declarado no es nuestro guion, o no hay
    transcriptor: nada que calentar).
    """
    from . import config

    python = interprete_del_servidor()
    if python is None or (not python and not por_omision()):
        return "no"
    if eleccion() == APAGADO:
        return "apagado"   # nada lo carga sin un gesto suyo (C-0313)
    carpeta = config.HUB_HOME / "voz"
    carpeta.mkdir(parents=True, exist_ok=True)
    enchufe = carpeta / "whisper.sock"
    if not cabe_el_socket(enchufe):
        return "no"
    if enchufe.exists() and _escucha(enchufe):
        # Uno vivo con otro modelo que el elegido (lo dejó otro proceso) se
        # sustituye: dos modelos a la vez en la GPU no caben siempre.
        cargado = estado_servidor(enchufe)
        if cargado is None or cargado.get("modelo") == eleccion():
            return "listo"
        try:
            # Con la espera de siempre: si entra una frase, se la deja acabar.
            apagar_servidor(enchufe)
        except RuntimeError as exc:
            print(f"[voz] no se pudo cambiar el Whisper cargado ({cargado.get('modelo')}): {exc}", flush=True)
            return "listo"
    _arrancar_si_toca(enchufe, python)
    return "arrancando"


def _arrancar_servidor(enchufe: Path, python: str = "") -> dict | None:
    """El servidor del dictado, con el modelo que eligió el dueño (C-0313).

    🔴 El único sitio por el que arranca el del dictado: con «apagado» no
    arranca nada, tampoco al calentar. `small` va como siempre (GPU si
    puede); los demás piden la GPU sin caer a la CPU, porque turbo en la CPU
    tardaría más que el camino frío y nadie lo sabría."""
    modelo = eleccion()
    if modelo == APAGADO:
        return None
    if modelo == MODELO_DE_SIEMPRE:
        return arrancar_servidor(enchufe, python=python)
    return arrancar_servidor(enchufe, python=python, modelo=modelo, dispositivo="cuda")


# ── El modelo del dictado lo elige el dueño (C-0313, decisión 452) ─────────
# Junto al micrófono: `small`, turbo o apagado. Nada lo cambia solo: ni la
# carga sube de modelo ni el ocio cambia la elección (se apaga el proceso a
# los 15 min, como siempre, y vuelve con el mismo modelo). Apagado no deja sin
# dictado: cada frase va por el camino frío, `small` en la CPU.

MODELO_DE_SIEMPRE = "small"
#: Los que se ofrecen, en este orden. Medidos con el banco el 24-nov:
#: turbo, la mitad de errores por ~25 ms más en la GPU.
MODELOS_DICTADO = ("small", "large-v3-turbo")
APAGADO = "apagado"
NOMBRES_MODELO = {"small": "Ligero (small)", "large-v3-turbo": "Preciso (turbo, en la GPU)",
                  APAGADO: "Apagado (por la CPU, más lento)"}
#: Lo que se espera a que el modelo elegido quede cargado: turbo tarda ~2,4 s
#: con el disco caliente; frío, bastante más.
ESPERA_CARGA_S = 90
#: Cuánto vale lo que se miró de qué modelos hay descargados.
DISPONIBLES_VALE_S = 300


def _carpeta_voz() -> Path:
    from . import config

    return config.HUB_HOME / "voz"


def _enchufe_dictado() -> Path:
    return _carpeta_voz() / "whisper.sock"


def eleccion() -> str:
    """El modelo que eligió el dueño, o `small` si nunca eligió (lo de antes)."""
    import json

    try:
        modelo = json.loads((_carpeta_voz() / "eleccion.json").read_text(encoding="utf-8")).get("modelo")
    except (OSError, ValueError, AttributeError):
        return MODELO_DE_SIEMPRE
    return modelo if modelo in MODELOS_DICTADO or modelo == APAGADO else MODELO_DE_SIEMPRE


def _guardar_eleccion(modelo: str) -> None:
    """En un json de `HUB_HOME/voz/` (600, escritura atómica): la web no
    reescribe un yml que el dueño edita a mano."""
    import json
    import os

    carpeta = _carpeta_voz()
    carpeta.mkdir(parents=True, exist_ok=True)
    tmp = carpeta / "eleccion.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(json.dumps({"modelo": modelo}))
    os.replace(tmp, carpeta / "eleccion.json")


def _sin_selector() -> str:
    """Por qué no se puede elegir el modelo, o «» si se puede."""
    try:
        python = interprete_del_servidor()
    except SinTranscriptor:
        python = None
    if python is None:
        return ("el dictado usa el transcriptor declarado en encargos.yml, que no es el del hub: "
                "el modelo lo elige ese comando")
    if not python and not por_omision():
        return "no hay Whisper instalado: prepara Reuniones, que lo trae"
    return ""


def _python_dictado() -> str:
    """Con qué intérprete se mira, se sirve y se baja el modelo del dictado:
    el del servidor o, si no hay nada declarado, el de Reuniones. «» si no hay."""
    return interprete_del_servidor() or (por_omision() or [""])[0]


def disponibles() -> dict:
    """Qué modelos del dictado están ya descargados, `{modelo: bool}`, o {} si
    no se pudo mirar. Pregunta al intérprete del servidor sin bajar nada; lo
    recuerda unos minutos por `recordar.por_tiempo` (C-0496), que lanzarlo
    cuesta ~0,3 s. Un fallo no se recuerda: la vez siguiente vuelve a mirar."""
    return _mirados() or {}


def _mirados() -> dict | None:
    """Como `disponibles`, pero None si no se pudo mirar: «no pude mirarlo» no
    es «no está» (regla dura 13), y un botón de «Descargar» sobre un modelo
    que ya está enseña a no hacer caso del menú (C-0505)."""
    from . import recordar

    if _sin_selector():
        return None
    python = _python_dictado()
    try:
        # Con el instante en que acabó la última descarga en la clave: la acaba
        # otro proceso, y sin esto el modelo recién bajado seguiría gris hasta
        # que caducara lo recordado aquí, cinco minutos (C-0505). No cambia
        # mientras baja: sólo una vez, al acabar.
        hay = recordar.por_tiempo(("transcribir.disponibles", python, _fin_de_descarga()),
                                  lambda: _mirar_disponibles(python), DISPONIBLES_VALE_S)
    except (OSError, ValueError, IndexError, subprocess.SubprocessError) as exc:
        print(f"[transcribir] no pude mirar qué modelos de Whisper hay: {exc}", flush=True)
        return None
    # `por_tiempo` comparte lo que guarda: quien recibe esto puede tocarlo.
    return dict(hay)


def _mirar_disponibles(python: str) -> dict:
    """Lo que dice el intérprete del servidor; lanza si no contesta bien, para
    que `por_tiempo` no guarde un fallo como si fuera «no hay ninguno»."""
    import json

    from . import config

    salida = subprocess.run(
        [python, str(config.RAIZ_REPO / "scripts" / "transcribir-servidor.py"),
         "--disponibles", *MODELOS_DICTADO],
        capture_output=True, text=True, timeout=30, check=True).stdout
    return {m: bool(v) for m, v in json.loads(salida.strip().splitlines()[-1]).items() if m in MODELOS_DICTADO}


# ── Bajar un modelo del dictado desde el menú (C-0505) ───────────────────────
# Un modelo sin descargar salía gris y sólo lo decía un `title`. Se baja sólo
# cuando el dueño pulsa el botón: ni elegir, ni calentar, ni el arranque lo
# bajan nunca. Con el mismo intérprete que lo va a servir, en segundo plano y
# de uno en uno, a la caché de siempre de Hugging Face. Al acabar queda
# elegible y no se elige solo. Dos archivos en `voz/`, cada uno con un solo
# escritor: `descarga.json` lo escribe el hub al lanzarla (qué y su huella) y
# `descarga.avance` el guion al acabar (cómo). Derivados: perderlos sólo
# borra lo que enseña el menú; la verdad es el modelo en disco (regla dura 1).

#: Lo que pesa cada modelo en disco, sumando los archivos de su snapshot en la
#: caché de Hugging Face de la PC del dueño, medido el 27-nov: turbo
#: (`mobiuslabsgmbh/faster-whisper-large-v3-turbo`, revisión 0a363e91…) y
#: small (`Systran/faster-whisper-small`, 536b0662…). Sale en el botón.
TAMANO_MODELO = {"small": 486_212_372, "large-v3-turbo": 1_621_665_983}
#: Los que sólo van en la GPU (`_arrancar_servidor` no los deja caer a la CPU):
#: sin GPU, bajarlos sólo lleva a un `elegir` que falla.
SOLO_GPU = ("large-v3-turbo",)


def _descarga_ruta(nombre: str) -> Path:
    return _carpeta_voz() / nombre


def _leer_json(ruta: Path) -> dict:
    import json

    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return datos if isinstance(datos, dict) else {}


def _fin_de_descarga() -> float | None:
    """Cuándo acabó la última descarga, o None si ninguna acabó."""
    fin = _leer_json(_descarga_ruta("descarga.avance")).get("fin")
    return fin if isinstance(fin, (int, float)) else None


def descarga() -> dict | None:
    """La descarga en curso o la última, o None si nunca hubo ninguna.

    `estado`: `bajando`, `hecha` o `fallo` (con `error` en una frase); `desde`,
    cuándo empezó (epoch). Un proceso que murió sin decir cómo acabó es un
    fallo: se cortó, y volver a pulsar sigue donde iba. Un final escrito
    antes de que empezara ésta es de otra vez, y no cuenta."""
    from . import procesos

    lanzada = _leer_json(_descarga_ruta("descarga.json"))
    modelo = lanzada.get("modelo")
    if modelo not in MODELOS_DICTADO:
        return None
    desde = lanzada.get("desde")
    desde = desde if isinstance(desde, (int, float)) else None
    final = _leer_json(_descarga_ruta("descarga.avance"))
    fin = final.get("fin")
    # El final que quedó de la vez anterior (un fallo, o la misma descarga
    # hecha y borrada a mano) no es el de ésta: sin esto, reintentar salía
    # «fallo» con el error viejo nada más pulsar, el botón volvía y el
    # cerrojo dejaba lanzar otra encima (C-0505, revisor).
    if final.get("modelo") != modelo or desde is None or not isinstance(fin, (int, float)) or fin < desde:
        final = {}
    estado, error = "bajando", ""
    if final.get("estado") in ("hecha", "fallo"):
        estado, error = final["estado"], str(final.get("error") or "")
    elif not procesos.vivo(lanzada.get("huella")):
        estado = "fallo"
        error = "la descarga se cortó; vuelve a pulsar Descargar y sigue donde iba"
    return {"modelo": modelo, "nombre": NOMBRES_MODELO[modelo], "estado": estado, "error": error,
            "desde": desde, "total": TAMANO_MODELO.get(modelo)}


def descargar(modelo: str) -> dict:
    """Empieza a bajar `modelo` en segundo plano y devuelve `descarga()`.

    🔴 Una sola a la vez: bajo el cerrojo de `voz/descarga.json` se mira si la
    anterior sigue viva, y su huella se escribe antes de soltarlo. Fuera del
    cgroup de quien la lanza (`procesos.desasir`, decisión 344): reiniciar
    `hub-web` no la corta. `ValueError` si el modelo no es del dictado, no hay
    selector, no se pudo mirar qué hay, ya está, pide una GPU que no hay o ya
    hay otra bajando."""
    import json
    import os
    import time

    from . import config, maquina, procesos

    if modelo not in MODELOS_DICTADO:
        raise ValueError(f"modelo desconocido: {modelo!r}")
    motivo = _sin_selector()
    if motivo:
        raise ValueError(motivo)
    hay = _mirados()
    if hay is None:
        raise ValueError("no pude comprobar qué modelos hay descargados: no bajo nada a ciegas")
    if hay.get(modelo):
        raise ValueError(f"{NOMBRES_MODELO[modelo]} ya está descargado: elígelo en el menú")
    if modelo in SOLO_GPU and maquina.gpu_memoria() is None:
        raise ValueError(f"{NOMBRES_MODELO[modelo]} necesita una GPU NVIDIA, y en esta máquina no la veo")
    python = _python_dictado()
    if not python:
        raise ValueError("no hay Whisper instalado: prepara Reuniones, que lo trae")
    carpeta = _carpeta_voz()
    carpeta.mkdir(parents=True, exist_ok=True)
    marca = _descarga_ruta("descarga.json")
    with _cerrojo(marca):
        actual = descarga()
        if actual and actual["estado"] == "bajando":
            raise ValueError(f"ya se está bajando {actual['nombre']}: de uno en uno")
        orden = [python, str(config.RAIZ_REPO / "scripts" / "transcribir-servidor.py"),
                 "--descargar", modelo, "--avance", str(_descarga_ruta("descarga.avance"))]
        # Antes de lanzarla: su final tiene que ser posterior para contar.
        desde = time.time()
        registro = _abrir_registro_servidor(carpeta)
        try:
            lanzado = procesos.desasir(orden, salida=registro)
        except OSError as exc:
            raise ValueError(f"no se pudo empezar a bajar {NOMBRES_MODELO[modelo]}: {exc}") from exc
        finally:
            registro.close()   # el hijo ya heredó su copia
        huella = procesos.huella(lanzado.pid) if getattr(lanzado, "pid", None) else None
        tmp = marca.with_name(marca.name + ".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(json.dumps({"modelo": modelo, "huella": huella, "desde": desde}))
        os.replace(tmp, marca)
    print(f"[voz] bajando {modelo}", flush=True)
    return descarga()


# ── El glosario del dictado del dueño (C-0036, decisión 453) ─────────────
# Lo que turbo aún falla son nombres propios y términos técnicos (24-nov:
# Tailscale→Tilescale, Claude→Cloud, SQLite WAL→«modo Wild»). Se le dan a
# Whisper en cada frase. Lo compone `glosario()`: el archivo del dueño o, si
# no existe, esta base genérica, más los proyectos activos del registro
# leídos en el momento. Sólo para el dictado del dueño: encargos, orquestador
# y Telegram son voces de otras personas y transcriben sin él.

#: Genérica: viaja al repo público, así que nada de nadie (test_producto_limpio).
GLOSARIO_BASE = (
    "Claude", "Claude Code", "Codex", "Fable", "Opus", "Sonnet", "Whisper", "hub", "secretario",
    "orquestador", "slot", "tmux", "commit", "merge", "push", "pull request", "rebase", "worktree",
    "branch", "main", "deploy", "endpoint", "middleware", "WebSocket", "frontend", "backend", "bug",
    "test", "pytest", "Docker", "VPS", "logs", "SQLite", "WAL", "Tailscale", "GPU", "changelog",
    "pyproject", "snapshotter", "lienzos", "kit", "Python", "JavaScript", "JSON", "YAML", "GitHub",
    # C-0594. Cada término de más deja fuera nombres de proyectos (`TOPE_GLOSARIO`):
    # sólo entra lo que Whisper no escribe bien solo.
    "MCP", "Kiro", "Jira", "AWS", "Lambda", "Ollama",
)
#: «Se escribió X, quiso decir Y», después de Whisper (C-0594, decisión 517): el
#: glosario va una vez al principio y pasados unos 30 s deja de pesar, así que
#: «Claude» salía «Cloud» en los dictados largos del banco. Con la misma sintaxis que una línea
#: de `voz/glosario.txt` (`leer_pares`). Distinguen mayúsculas: «el cloud» es la nube
#: y «Cloud», casi siempre, Claude. Genéricos, como la base: viajan al repo público.
PARES_BASE = (
    "Cloud → Claude !Google Cloud !AWS Cloud !Microsoft Cloud !Azure Cloud !Oracle Cloud !IBM Cloud !Alibaba Cloud"
    " !Adobe Cloud !Creative Cloud !Sales Cloud !Jira Cloud !i Cloud !Cloud de Google !Cloud de AWS !Cloud Run"
    " !Cloud Storage !Cloud SQL !Cloud Function !Cloud Functions !Cloud Build !Cloud Shell !Cloud Computing"
    " !Cloud Native !Cloud Watch !Cloud Formation !Cloud Front !Cloud Trail !Cloud Flare",
    "MSP → MCP !proveedor MSP !proveedor de MSP !proveedores MSP !proveedores de MSP !proveedores MSPs"
    " !proveedores de MSPs",
    "Quiro → Kiro",
    # «Gira a la derecha» empieza frase; «la Gira», con artículo, es la de un grupo.
    "Gira → Jira !al empezar !la Gira !una Gira",
    "Tilescale → Tailscale",
)
#: Cómo se le da a Whisper: «hotwords», «prompt» (initial_prompt) o None (sin
#: glosario). Lo fija el banco de dictado, no una preferencia: se activa sólo
#: lo que baja el WER sin subir las palabras inventadas ni empeorar las frases
#: que no llevan ningún término del glosario ni las cortas.
#: Medido el 24-nov con turbo en la GPU y el banco (`medir --largos`): en 40
#: frases sueltas, sin glosario 5,6 % de WER y 1 palabra inventada, con él
#: 4,3 % y 0, igual en los dos modos (en menos de 30 s van al mismo sitio del
#: contexto, `get_prompt`). En un dictado de 2,5 min, `hotwords` se repite en
#: cada tramo de 30 s y le quita sitio a lo dicho: 38,6 % y 42 palabras
#: perdidas de 262; `prompt` sólo va al principio: 5,0 % y ninguna (sin
#: glosario, 6,1 %). Uno de cada tres dictados pasa de 30 s.
GLOSARIO_MODO: str | None = "prompt"
GLOSARIO_MODOS = ("hotwords", "prompt")
#: En caracteres: el hub no tiene el tokenizador, y faster-whisper recorta los
#: `hotwords` en silencio a la mitad de su contexto. Se recorta la cola, que es
#: lo menos del dueño (sus términos van primero, los proyectos después).
TOPE_GLOSARIO = 500


def ruta_glosario() -> Path:
    return _carpeta_voz() / "glosario.txt"


#: La excepción que no es una frase: no corregir la palabra con que empieza una.
AL_EMPEZAR = "al empezar"


class Par(NamedTuple):
    """`mal` se cambia por `bien`, salvo dentro de una frase de `excepto` y,
    con `al_empezar`, salvo que sea la primera palabra de una frase."""
    mal: str
    bien: str
    excepto: tuple[str, ...] = ()
    al_empezar: bool = False


#: «→» y las que salen del teclado o del autocorrector: `->`, `-->`, `=>`, `–>`.
_FLECHA = re.compile(r"→|[-=–—]+>")
#: Lo que en un par delata una nota, unas comillas o una lista: escrito tal cual
#: acabaría en lo dictado, así que la línea no vale. El último caso, un trozo sin
#: ninguna letra («Claude # nota», «Cloud -»).
_NO_ES_TEXTO = re.compile(r"""[,;()"«»“”]|[.:]$|(?:^|\s)[^\w\s]+(?:\s|$)""")


def _es_par(linea: str) -> bool:
    return bool(_FLECHA.search(linea))


def leer_pares(lineas) -> tuple[list[Par], list[str]]:
    """Los pares de unas líneas `mal → bien !excepción !excepción`, y las que no
    se entienden. Se perdona la viñeta de delante y la nota `# …` de detrás. Una
    excepción que no contiene `mal` no protegería nunca nada: esa línea entera no
    corrige, en vez de corregir de más."""
    pares, malas = [], []
    for linea in lineas:
        lados = _FLECHA.split(re.sub(r"^\s*[-*•]\s+|\s#.*$", "", linea))
        mal = " ".join(lados[0].split())
        bien, *excepto = (" ".join(x.split()) for x in lados[-1].split("!"))
        frases = tuple(x for x in excepto if x and x.casefold() != AL_EMPEZAR)
        if (len(lados) != 2 or not mal or not bien or any(_NO_ES_TEXTO.search(x) for x in (mal, bien, *frases))
                or any(mal.casefold() not in x.casefold() for x in frases)):
            malas.append(linea)
            continue
        pares.append(Par(mal, bien, frases, any(x.casefold() == AL_EMPEZAR for x in excepto)))
    return pares, malas


def _como_palabra(frase: str) -> str:
    """La frase como palabra completa. Un compuesto con guion («Cloud-native»)
    es otra palabra; los espacios de dentro, los que sean."""
    return r"(?<!\w)(?<!\w-)" + r"\s+".join(map(re.escape, frase.split())) + r"(?!\w)(?!-\w)"


def empieza_frase(texto: str, donde: int) -> bool:
    # Hacia atrás y sin copiar lo de delante: se pregunta por cada palabra de un dictado.
    fin = donde
    while fin and texto[fin - 1].isspace():
        fin -= 1
    if not fin or "\n" in texto[fin:donde] or texto[fin - 1] in ".?!…:¿¡«“\"'(—–":
        return True
    return texto[fin - 1] == "-" and (fin == 1 or texto[fin - 2].isspace())   # suelto, no el de un compuesto


def aplicar_pares(texto: str, pares: list[Par]) -> tuple[str, int]:
    """El texto con los pares aplicados, y cuántas palabras cambió (C-0594).

    Todo se mira sobre el texto original y de una pasada: un par no corrige lo
    que acaba de escribir otro. Distingue mayúsculas en `mal`, no en las
    excepciones, que Whisper escribe de las dos formas. El plural de unas siglas
    («MSPs») va con ellas, salvo que tenga su propio par; el de una palabra no
    («las Giras»). Un par de una palabra a sí misma la deja como está."""
    por_mal = {f"{p.mal}s": p._replace(mal=f"{p.mal}s", bien=f"{p.bien}s")
               for p in pares if p.mal.isupper() and p.bien.isupper()}
    por_mal |= {p.mal: p for p in pares}
    if not por_mal:
        return texto, 0
    protegido = [(p.mal, m.start(), m.end()) for p in por_mal.values() for x in p.excepto
                 for m in re.finditer(_como_palabra(x), texto, re.IGNORECASE)]
    cambios = 0

    def cambiar(m: re.Match) -> str:
        nonlocal cambios
        par = por_mal[" ".join(m.group().split())]
        if (par.al_empezar and empieza_frase(texto, m.start())
                or any(mal == par.mal and a <= m.start() and m.end() <= b for mal, a, b in protegido)):
            return m.group()
        cambios += par.bien != par.mal
        return par.bien

    # El más largo primero: «Cloud Code» manda sobre «Cloud».
    todos = "|".join(_como_palabra(mal) for mal in sorted(por_mal, key=len, reverse=True))
    return re.sub(todos, cambiar, texto), cambios


def _lineas_del_glosario() -> list[str] | None:
    """Las líneas con algo del archivo del dueño, o None si no hay archivo."""
    try:
        # `utf-8-sig`: un BOM de un editor no se cuela en el primer término.
        lineas = ruta_glosario().read_text(encoding="utf-8-sig").splitlines()
    except FileNotFoundError:
        return None
    return [l.strip() for l in lineas if l.strip() and not l.strip().startswith("#")]


def _componer(lineas: list[str] | None, proyectos: list[str]) -> dict:
    """El glosario que sale de esas líneas (`glosario`). Pura."""
    import hashlib

    sueltos, suyos, pares_mal = [], [], []
    sustituye = lineas == []   # vaciarlo es cómo se quita la lista de base
    for l in lineas or ():
        if _es_par(l):
            leidos, malas = leer_pares([l])
            suyos += leidos
            pares_mal += malas
            sueltos += [p.bien for p in leidos]
        elif l.startswith("+"):
            if termino := l[1:].strip():
                sueltos.append(termino)
        else:
            sueltos.append(l)
            sustituye = True
    propios = sueltos if sustituye else [*GLOSARIO_BASE, *sueltos]
    # La lista (su archivo o la base) primero y los proyectos detrás: el
    # recorte va por la cola. Medido el 24-nov: con los proyectos delante, el
    # recorte dejaba fuera los términos técnicos y el glosario no mejoraba
    # nada (5,6 % → 5,8 %); lo que se dicta son sobre todo esos términos.
    unicos: dict[str, str] = {}
    for t in [*propios, *proyectos]:
        unicos.setdefault(t.casefold(), t)
    todos = list(unicos.values())
    elegidos: list[str] = []
    largo = 0
    for t in todos:
        extra = len(t) + (2 if elegidos else 0)
        if largo + extra + 1 > TOPE_GLOSARIO:   # +1, el punto final
            break   # por la cola: lo de después es lo menos suyo
        elegidos.append(t)
        largo += extra
    fuera = todos[len(elegidos):]
    # Con su punto final: sin él, Whisper dejaba de puntuar el final de las
    # frases (medido el 24-nov) y la tilde de una frase sin términos se perdía.
    texto = ", ".join(elegidos) + ("." if elegidos else "")
    pares = {p.mal: p for p in [*leer_pares(PARES_BASE)[0], *suyos]}   # el suyo, encima del de base
    return {"texto": texto, "terminos": len(elegidos), "terminos_lista": elegidos, "recortado": bool(fuera),
            "fuera": fuera, "huella": hashlib.sha256(texto.encode()).hexdigest()[:8],
            "pares": list(pares.values()), "pares_mal": pares_mal,
            "de": {"origen": "base" if lineas is None else "archivo" if sustituye else "base y archivo",
                   "proyectos": len(proyectos)}}


def glosario() -> dict:
    """El glosario que lleva el dictado ahora mismo. No escribe nada.

    `{texto, terminos, terminos_lista, recortado, fuera, huella, pares,
    pares_mal, de: {origen, proyectos}}`; `fuera`, lo que no cabe. En el
    archivo, por línea (`#` comenta):

    - `Término`: con uno solo así, el archivo sustituye a la base entera, y así
      se puede quitar uno que estorbe. Vacío o sólo con comentarios, también.
    - `+ Término`: se suma a la base (518). Es lo que escribe «Aceptar».
    - Con flecha, un par (`leer_pares`), y a Whisper sólo va su destino. Se SUMAN
      siempre a `PARES_BASE`: un archivo de antes de que existieran no los tiene
      y tiene que corregir igual. Uno con la misma palabra sustituye al de base,
      y a sí misma (`MSP → MSP`) lo apaga: sigue en `pares`, para que mande
      sobre el plural."""
    from . import registry

    try:
        lineas = _lineas_del_glosario()
    except (OSError, UnicodeDecodeError) as exc:
        # Editado a mano en otra codificación: el dictado sigue con la base, y se dice. Por
        # stderr: en la orden `dictar`, stdout es el texto y nada más.
        print(f"[voz] no pude leer {ruta_glosario().name} ({exc}): uso la lista de base", file=sys.stderr, flush=True)
        lineas = None
    return _componer(lineas, registry.nombres_activos())


#: Lo primero de un `glosario.txt` que nace al aceptar una palabra: quien lo abra a
#: mano tiene que saber que una línea sin «+» le quita la lista de base.
CABECERA_AL_ANADIR = ("# Lo que añades al dictado. «+ Término» se suma a la lista de base; con una sola línea\n"
                      "# sin «+» ni flecha, este archivo la sustituye entera. «mal → bien» corrige después.\n")


def anadir_al_glosario(linea: str) -> list[str]:
    """Añade al archivo una línea `+ Término` o un par, detrás de lo que haya y
    sin tocarlo; si ya estaba, nada. Devuelve los términos que dejan de caber.

    `ValueError` si la línea no es una de esas dos —una suelta sustituiría la
    base entera—, si no se puede leer el archivo o si el término no cabría."""
    import os

    from . import registry

    linea = linea.strip()
    es_par = _es_par(linea)
    # `splitlines` parte también por \u2028, \x85 o \x0b, y la segunda mitad sería una línea suelta.
    if len(linea.splitlines()) != 1 or not linea.isprintable() or (leer_pares([linea])[1] if es_par else not re.match(r"\+\s*\w", linea)):
        raise ValueError("eso no es un término ni una corrección que se pueda añadir al glosario")
    ruta = ruta_glosario()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with _cerrojo(ruta):
        try:
            lineas = _lineas_del_glosario()
        except (OSError, UnicodeDecodeError) as exc:
            raise ValueError(f"no puedo leer {ruta.name}, así que no lo toco: {exc}") from exc
        proyectos = registry.nombres_activos()
        antes, despues = _componer(lineas, proyectos), _componer([*(lineas or ()), linea], proyectos)
        if not es_par and linea[1:].strip().casefold() not in {t.casefold() for t in despues["terminos_lista"]}:
            raise ValueError(f"la lista que se le da a Whisper está llena ({TOPE_GLOSARIO} caracteres): "
                             f"quita algún término de {ruta.name} antes de añadir otro")
        if linea not in (lineas or ()):
            # Sólo se añade: lo que escribió a mano, con sus saltos y su codificación, no se reescribe.
            crudo = ruta.read_bytes() if ruta.exists() else None
            delante = CABECERA_AL_ANADIR if crudo is None else "\n" if crudo and not crudo.endswith(b"\n") else ""
            fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            try:
                resto = f"{delante}{linea}\n".encode()
                while resto:
                    resto = resto[os.write(fd, resto):]
            except OSError:
                # Disco lleno a media línea: «Clou» sería un término suelto y sustituiría la base.
                if crudo is None:
                    ruta.unlink()
                else:
                    os.ftruncate(fd, len(crudo))
                raise
            finally:
                os.close(fd)
    return [t for t in despues["fuera"] if t not in antes["fuera"]]


def quitar_del_glosario(linea: str) -> None:
    """Quita del archivo esa línea, tal cual la escribió `anadir_al_glosario`; si no
    está, nada. El resto queda igual, y el archivo se cambia entero o no se cambia.

    Si no queda más que la cabecera que se puso al nacer, se borra: un archivo sin
    ninguna línea significa «sin lista de base». Vacío sin ella es que el dueño lo
    quiso así, y así se queda."""
    import os

    ruta = ruta_glosario()
    with _cerrojo(ruta):
        ruta = ruta.resolve()   # un enlace sigue siéndolo: se cambia el archivo al que apunta
        try:
            texto = ruta.read_bytes().decode()
        except FileNotFoundError:
            return
        except (OSError, UnicodeDecodeError) as exc:
            raise ValueError(f"no puedo leer {ruta.name}, así que no lo toco: {exc}") from exc
        lineas = texto.splitlines(keepends=True)
        quedan = [l for l in lineas if l.strip().removeprefix("\ufeff") != linea.strip()]
        if len(quedan) == len(lineas):
            return
        if "".join(quedan).strip() == CABECERA_AL_ANADIR.strip():
            ruta.unlink()
            return
        tmp = ruta.with_name(f".{ruta.name}.{os.getpid()}")
        try:
            with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
                f.write("".join(quedan).encode())
            os.replace(tmp, ruta)
        finally:
            tmp.unlink(missing_ok=True)


def sembrar_glosario() -> bool:
    """Escribe la base en `voz/glosario.txt` (600) para editarla, si aún no
    existe. Devuelve si la escribió."""
    import os

    ruta = ruta_glosario()
    if ruta.exists():
        return False
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("# Glosario del dictado: un término por línea. Este archivo sustituye a la lista\n"
                "# de base; los proyectos activos se añaden solos. Tope: 500 caracteres en total.\n"
                "# Si sólo quieres sumar a la lista de base, deja aquí únicamente líneas «+ Término».\n")
        f.write("\n".join(GLOSARIO_BASE) + "\n")
        # Comentados: ya se aplican solos, y así siguen llegando los que cambien en la base.
        f.write("#\n# Correcciones: «lo que se escribió → lo que quisiste decir !salvo en esta frase».\n"
                f"# Distinguen mayúsculas; «!{AL_EMPEZAR}» no toca la primera palabra de una frase.\n"
                "# Éstas ya se aplican. Para cambiar una, quítale el «#» y edítala; para apagarla,\n"
                "# escribe la palabra hacia sí misma: MSP → MSP. Las tuyas, una por línea, se suman.\n")
        f.write("".join(f"# {linea}\n" for linea in PARES_BASE))
    return True


def eleccion_dictado() -> dict:
    """Sólo lo elegido, para el rótulo del menú cerrado: no lanza nada."""
    return {"eleccion": eleccion(), "selector": not _sin_selector()}


def estado_dictado(gpu: bool = False) -> dict:
    """Lo que enseña el menú del modelo, junto al micrófono.

    `cargado` es lo que dice el servidor que hay en memoria (None si no hay
    ninguno o está ocupado con una frase). `gpu`, sólo si se pide: lanza
    `nvidia-smi`. La memoria es la de toda la GPU, medida al momento: la que
    ocupa cada modelo bajo WSL2 no la da el driver (regla 13)."""
    from . import maquina

    motivo = _sin_selector()
    # La descarga ANTES que lo descargado: si acaba entre las dos lecturas, el
    # modelo sale ya elegible y no «hecha» y gris a la vez (C-0505).
    bajando = descarga() if not motivo else None
    mirados = _mirados() if not motivo else None
    hay = mirados or {}
    estado = {
        "eleccion": eleccion(),
        "selector": not motivo,
        "motivo": motivo,
        "modelos": [{"modelo": m, "nombre": NOMBRES_MODELO[m], "disponible": bool(hay.get(m)),
                     "tamano": TAMANO_MODELO.get(m), "solo_gpu": m in SOLO_GPU}
                    for m in MODELOS_DICTADO] + [{"modelo": APAGADO, "nombre": NOMBRES_MODELO[APAGADO],
                                                  "disponible": not motivo}],
        "cargado": estado_servidor(_enchufe_dictado()) if not motivo else None,
        "descarga": bajando,
        # Sin poder mirarlo, nada sale «sin descargar» ni se ofrece bajar.
        "mirado": mirados is not None,
    }
    # Escucha y no contesta al estado: está con una frase. No es «ninguno en
    # memoria» (regla 13).
    estado["ocupado"] = bool(not motivo and estado["cargado"] is None and _escucha(_enchufe_dictado()))
    if gpu:
        medida = maquina.gpu_memoria()
        estado["gpu"] = {"usada_mb": medida[0], "total_mb": medida[1]} if medida else None
    return estado


def _esperar_carga(enchufe: Path, huella: dict | None, espera: float = ESPERA_CARGA_S) -> bool:
    """Si el servidor recién lanzado llega a escuchar antes de morir o de `espera`."""
    import time

    from . import procesos

    limite = time.monotonic() + espera
    while time.monotonic() < limite:
        if _escucha(enchufe):
            return True
        if not procesos.vivo(huella):
            return _escucha(enchufe)
        time.sleep(0.1)
    return False


def elegir(modelo: str) -> dict:
    """Cambia el modelo del dictado y devuelve `estado_dictado()` (C-0313).

    🔴 Cambiar o apagar mata el servidor ANTES de contestar: soltar la memoria
    de la GPU es que el proceso muera. Con un modelo, espera a que cargue: si
    no carga (la GPU no está, no cabe), lanza `RuntimeError` y la elección
    vuelve a la de antes, sin caer a la CPU a escondidas."""
    if modelo not in MODELOS_DICTADO and modelo != APAGADO:
        raise ValueError(f"modelo desconocido: {modelo!r}")
    motivo = _sin_selector()
    if motivo:
        raise ValueError(motivo)
    if modelo != APAGADO and not disponibles().get(modelo):
        raise ValueError(f"{NOMBRES_MODELO[modelo]} no está descargado en esta máquina")
    anterior = eleccion()
    enchufe = _enchufe_dictado()
    if modelo == anterior and modelo != APAGADO and (estado_servidor(enchufe) or {}).get("modelo") == modelo:
        return estado_dictado()   # ya está: recargarlo serían segundos de GPU para nada
    # 🔴 La elección se guarda ANTES de apagar: una frase que llegue en el hueco
    # arranca ya el modelo nuevo, y no uno viejo que nadie volvería a ver (C-0313).
    _guardar_eleccion(modelo)
    try:
        apagar_servidor(enchufe)
    except RuntimeError:
        _guardar_eleccion(anterior)
        raise
    if modelo != APAGADO:
        huella = _arrancar_servidor(enchufe, interprete_del_servidor() or "")
        # Sin huella puede ser que otro (esa frase) ya lo esté cargando: se le espera a él.
        if not _esperar_carga(enchufe, huella or _huella_de(_marca(enchufe))):
            _guardar_eleccion(anterior)
            with contextlib.suppress(RuntimeError):
                apagar_servidor(enchufe, ESPERA_ORDEN_S)
            raise RuntimeError(f"no se pudo cargar {NOMBRES_MODELO[modelo]}: la elección sigue en "
                               f"«{NOMBRES_MODELO[anterior]}». El motivo está en voz/servidor.log")
        print(f"[voz] dictado con {modelo}", flush=True)
    return estado_dictado()


#: Lo que se acepta como modelo o tipo de cálculo: un nombre (`large-v3-turbo`,
#: `int8_float16`) o la carpeta de un modelo; nunca algo que empiece por «-» y
#: el guion leyera como otra opción.
_VALOR_SERVIDOR = re.compile(r"^[\w.][\w./-]{0,79}$")
DISPOSITIVOS = ("auto", "cuda", "cpu")


def arrancar_servidor(enchufe: Path, *, python: str = "", modelo: str = "small", tipo: str | None = None,
                      dispositivo: str = "auto", ocioso: int = 900) -> dict | None:
    """Lanza el servidor de Whisper en `enchufe` y devuelve la huella del
    proceso, o None si no se lanzó (C-0312).

    `python` vacío es el de por omisión (el de Reuniones). Sólo lo que no es
    lo de siempre va en la línea: el servidor del dictado se lanza igual que
    antes. Vuelve en el acto: el socket aparece cuando el modelo está cargado
    y caliente. El servidor sólo transcribe audios de la carpeta de su socket.
    """
    from . import config, procesos

    if not _VALOR_SERVIDOR.match(str(modelo)):
        raise ValueError(f"modelo no válido: {modelo!r}")
    if tipo is not None and not _VALOR_SERVIDOR.match(str(tipo)):
        raise ValueError(f"tipo de cálculo no válido: {tipo!r}")
    if dispositivo not in DISPOSITIVOS:
        raise ValueError(f"dispositivo no válido: {dispositivo!r} (uno de {', '.join(DISPOSITIVOS)})")
    linea = [python] if python else por_omision()
    if not linea:
        return None
    guion = config.RAIZ_REPO / "scripts" / "transcribir-servidor.py"
    orden = [linea[0], str(guion), str(enchufe)]
    if modelo != "small":
        orden += ["--modelo", modelo]
    if tipo:
        orden += ["--tipo", tipo]
    if dispositivo != "auto":
        orden += ["--dispositivo", dispositivo]
    if int(ocioso) != 900:
        orden += ["--ocioso", str(int(ocioso))]
    # Lo arrancan servicios (secretario, encargos, el orquestador): fuera de su
    # cgroup, o el modelo cargado moriría con el primer reinicio (decisión 344).
    # Con su registro (C-0246): sin él, «cargado en cuda/cpu» y sus errores iban
    # a ninguna parte y no se sabía si la GPU había caído a CPU.
    #
    # 🔴 En exclusiva, y con la marca escrita ANTES de lanzar (C-0312): dos
    # llamadas a la vez arrancaban dos servidores; el segundo hacía
    # `unlink`+`bind` y el primero, al salir, borraba el socket del vivo. Bajo
    # el cerrojo se mira si ya hay uno —escuchando, o cargando con su huella
    # viva— y entonces no se lanza otro.
    marca = _marca(enchufe)
    with _cerrojo(enchufe):
        if _escucha(enchufe) or procesos.vivo(_huella_de(marca)):
            return None
        _escribir_marca(marca, None)
        registro = None
        try:
            registro = _abrir_registro_servidor(enchufe.parent)
            lanzado = procesos.desasir(orden, salida=registro)
            pid = getattr(lanzado, "pid", None)
            huella = procesos.huella(pid) if pid else None
        except OSError as exc:
            # En voz alta (C-0124): sin servidor cada dictado carga el modelo de
            # cero y sigue funcionando, sólo que más lento y sin decir por qué.
            print(f"[transcribir] no arrancó el servidor de Whisper ({linea[0]}): {exc}", flush=True)
            return None
        finally:
            if registro is not None:
                registro.close()   # el hijo ya heredó su copia
        # Su huella junto al socket: mientras carga aún no hay socket, y por
        # ella lo encuentran quien le espera y `apagar_servidor`.
        if huella:
            _escribir_marca(marca, huella)
    return huella


def _cerrojo(enchufe: Path):
    """Un cerrojo por socket (`flock` sobre `<socket>.cerrojo`, 600): vale
    entre procesos y entre hilos, porque cada llamada abre el suyo."""
    import contextlib
    import fcntl
    import os

    @contextlib.contextmanager
    def tomado():
        fd = os.open(Path(enchufe).with_suffix(".cerrojo"), os.O_WRONLY | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            fcntl.flock(fd, fcntl.LOCK_UN)
            os.close(fd)
    return tomado()


def estado_servidor(enchufe: Path) -> dict | None:
    """Qué tiene cargado el servidor de `enchufe`: `{modelo, tipo, dispositivo,
    pid, s_carga}`, o None si no hay servidor, está ocupado o es uno de antes
    de C-0312 que no entiende la orden."""
    enchufe = Path(enchufe)
    if not enchufe.exists():
        return None
    respuesta = pedir(enchufe, {"orden": "estado"}, ESPERA_ORDEN_S)
    if not respuesta or "error" in respuesta or "modelo" not in respuesta:
        return None
    return respuesta


def _es_el_guion(pid: int) -> bool:
    """Si lo que corre con ese pid es nuestro servidor de Whisper. Se mira
    antes de mandar una señal: la huella dice que es el mismo proceso que
    escuchaba, esto que ese proceso es el que se quiere parar."""
    try:
        partes = Path(f"/proc/{int(pid)}/cmdline").read_bytes().split(b"\0")
    except OSError:
        return False
    return any(Path(p.decode(errors="replace")).name == "transcribir-servidor.py" for p in partes)


def _esperar_que_muera(huella: dict | None, segundos: float) -> bool:
    import time

    from . import procesos

    limite = time.monotonic() + segundos
    while procesos.vivo(huella):
        if time.monotonic() >= limite:
            return False
        time.sleep(0.05)
    return True


def apagar_servidor(enchufe: Path, espera: float = ESPERA_SERVIDOR_S) -> bool:
    """Apaga el servidor de Whisper de `enchufe` y suelta su memoria (C-0312).

    Devuelve True si había uno y ya no está, False si no había ninguno, y
    lanza `RuntimeError` si no se pudo (dicho, regla 21). Primero se le pide
    con la orden `apagar`, que espera en su cola hasta `espera` (lo que tarda
    una frase: atiende de una en una, y no se corta lo que alguien dicta); si
    no contesta o es uno de antes que no la entiende, SIGTERM al pid que dio
    su socket (`SO_PEERCRED`), comprobado con su huella y con que sea nuestro
    guion: 🔴 por pid y nunca por patrón. Uno que aún carga no tiene socket:
    se le encuentra por la huella de su marca (`whisper.arrancando`, C-0292).
    """
    import os
    import signal

    from . import procesos

    enchufe = Path(enchufe)
    marca = _marca(enchufe)
    quien: dict = {}
    respuesta = pedir(enchufe, {"orden": "apagar"}, espera, quien=quien) if enchufe.exists() else None
    huella = quien.get("huella") if quien.get("uid") == os.getuid() else None
    if huella is None and not quien:
        huella = _huella_de(marca)
    habia = bool(respuesta) or procesos.vivo(huella)
    if respuesta and respuesta.get("ok"):
        apagado = _esperar_que_muera(huella, ESPERA_ORDEN_S) if huella else True
    else:
        apagado = not procesos.vivo(huella)
    if not apagado:
        if not _es_el_guion(huella["pid"]):
            raise RuntimeError(f"lo que escucha en {enchufe.name} (pid {huella['pid']}) no es el servidor "
                               "de Whisper: no se le manda ninguna señal")
        try:
            os.kill(huella["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
        except PermissionError as exc:
            raise RuntimeError(f"sin permiso para parar el servidor de Whisper (pid {huella['pid']}): {exc}") from exc
        if not _esperar_que_muera(huella, ESPERA_ORDEN_S):
            raise RuntimeError(f"el servidor de Whisper (pid {huella['pid']}) no se apagó con SIGTERM")
    # Muerto por una señal no borra su socket, y su marca ya no espera a nadie.
    enchufe.unlink(missing_ok=True)
    # 🔴 La marca, sólo si es la de éste (o de nadie vivo): si entretanto otro
    # empezó a cargar, es la suya, y sin ella un tercero lanzaría un segundo
    # servidor que dejaría al primero huérfano en la GPU (C-0313).
    otra = _huella_de(marca)
    if otra is None or otra == huella or not procesos.vivo(otra):
        marca.unlink(missing_ok=True)
    return habia


#: Las últimas líneas que se guardan del registro del servidor de Whisper.
LINEAS_REGISTRO_SERVIDOR = 200


def _abrir_registro_servidor(carpeta: Path):
    """`voz/servidor.log` abierto para añadir, acotado a las últimas líneas.

    Se acota al arrancar —el servidor es de vida corta, se apaga solo por
    ocioso— y así no crece sin fin. Lo que escribe el servidor es su arranque
    y sus errores, nunca lo dictado.
    """
    import os

    ruta = carpeta / "servidor.log"
    try:
        lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        lineas = []
    if len(lineas) > LINEAS_REGISTRO_SERVIDOR:
        ruta.write_text("\n".join(lineas[-LINEAS_REGISTRO_SERVIDOR:]) + "\n", encoding="utf-8")
    # Sólo para el dueño (600), también uno que viniera de antes.
    os.close(os.open(ruta, os.O_WRONLY | os.O_CREAT, 0o600))
    os.chmod(ruta, 0o600)
    return open(ruta, "a", encoding="utf-8")


# 🔴 Lo que Whisper «oye» en el silencio o el ruido: frases de los subtítulos
# con que se entrenó. Medido el 2026-10-24: un tono sin voz salió como
# «Subtítulos por la comunidad de Amara.org» y, con la conversación continua
# del secretario, se mandó como mensaje del dueño. Sólo se descarta si el
# texto ENTERO es una de éstas: dentro de una frase real no se toca.
_ALUCINACIONES = (
    "subtitulos por la comunidad de amara org", "subtitulos realizados por la comunidad de amara org",
    "subtitulado por la comunidad de amara org", "subtitles by the amara org community",
    "gracias por ver", "gracias por ver el video", "gracias por vernos", "muchas gracias por ver el video",
    "suscribete", "suscribete al canal", "no olvides suscribirte", "thank you for watching",
    "thanks for watching", "musica", "aplausos", "silencio", "risas",
)


def alucinacion(texto: str) -> bool:
    import unicodedata
    t = unicodedata.normalize("NFKD", texto.lower())
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = " ".join(re.sub(r"[^\w\s]", " ", t).split())
    return not t or t in _ALUCINACIONES


# Varios minutos de voz en webm: el tope de una toma del banco de dictado.
LIMITE_AUDIO = 25 * 1024 * 1024
#: El tope de un dictado: unas tres horas a lo que graba el navegador (1 MB por
#: minuto). Eran 25 MB, y media hora de indicaciones se rechazó y se perdió (C-0621).
LIMITE_DICTADO = 200 * 1024 * 1024
#: Los formatos que se aceptan; lo demás se guarda como `webm`. Los usa
#: también el banco de dictado (C-0312).
EXTENSIONES = {"webm", "ogg", "m4a", "mp4", "wav", "mp3"}


IDIOMAS = ("es", "en")


def _ajustes() -> dict:
    """Lo declarado en `encargos.yml`: el dictado y `calentar` miran lo mismo."""
    from . import config

    if config.encargos_yml().is_file():
        return config.leer_yaml(config.encargos_yml().read_text(encoding="utf-8")) or {}
    return {}


def dictado(datos: bytes | BinaryIO, nombre: str, idioma: str = "es", medidas: dict | None = None, *,
            usar_glosario: bool = True, conservar_si_falla: bool = True) -> str:
    """El texto de lo que se dictó en la web, para la terminal.

    `datos` son los bytes o un archivo abierto, que se copia a trozos: un
    dictado llega a 200 MB y la web tiene un tope de memoria (C-0637).

    El audio se escribe en `HUB_HOME/voz/` para poder transcribirlo y se borra
    en cuanto sale bien: es la voz de alguien explicando su trabajo, y ya está
    en texto. Si falla —también si pasa del tope— se queda diez días (`podar_dictados`, decisión 362), con
    lo que se puede reintentar o mirar qué pasó. Nada sale de la máquina
    (decisión 221).

    `medidas`, si se pasa, se rellena con `camino`, `ms_whisper` y lo que se
    sepa de modelo, dispositivo y duraciones (C-0246), también cuando falla.
    Nunca lleva el texto.

    `usar_glosario=False` para la voz de otra persona: el glosario es el
    vocabulario de quien usa este hub (453), y en un audio que alguien le
    mandó sólo empuja a oír sus palabras donde no están. `conservar_si_falla=False`
    cuando el audio ya está guardado en otro sitio (un adjunto del estudio,
    C-0525): una segunda copia en `voz/` sería guardar su voz dos veces.
    """
    import time

    from . import config

    audio = io.BytesIO(datos) if isinstance(datos, bytes) else datos
    pesa = audio.seek(0, io.SEEK_END)
    audio.seek(0)
    if not pesa:
        raise ValueError("el audio llegó vacío")
    if idioma not in IDIOMAS:
        raise ValueError(f"idioma no admitido: {idioma}")
    extension = (nombre.rsplit(".", 1)[-1] if "." in nombre else "webm").lower()
    if extension not in EXTENSIONES:
        extension = "webm"
    carpeta = config.HUB_HOME / "voz"
    carpeta.mkdir(parents=True, exist_ok=True)
    ruta = carpeta / f"{time.strftime('%y%m%d-%H%M%S')}-{time.time_ns() % 10**6}.{extension}"
    # 🔴 Primero se guarda y después se mira si vale (C-0621): el navegador suelta
    # el audio en cuanto se le contesta, y ésta es la única copia que queda.
    with ruta.open("wb") as copia:
        shutil.copyfileobj(audio, copia)
    if medidas is not None and conservar_si_falla:
        medidas["guardado"] = ruta.name
    try:
        if pesa > LIMITE_DICTADO:
            raise ValueError(f"el audio pasa de {LIMITE_DICTADO >> 20} MB, el tope de un dictado")
        texto = _dictar_guardado(ruta, idioma, medidas, usar_glosario)
        if medidas is not None:
            medidas.pop("guardado", None)   # salió bien: el audio ya se borró
        return texto
    except BaseException:
        if not conservar_si_falla:
            ruta.unlink(missing_ok=True)
        raise


def _contar_vocabulario(texto: str) -> bool:
    """Que el vocabulario aprenda de este dictado (518). Nunca lo rompe ni lo
    frena: lo que falle se dice, sin una palabra de lo dictado (regla 22).
    Devuelve si la base se dejó escribir: ocupada, no se espera por ella dos veces."""
    import sqlite3

    try:
        from . import vocabulario
        vocabulario.apuntar(texto)
    except Exception as exc:  # noqa: BLE001 — contar es un extra: el texto ya está
        detalle = f": {exc}" if isinstance(exc, (sqlite3.Error, OSError)) else ""
        print(f"[voz] no se pudo contar el vocabulario ({type(exc).__name__}{detalle})", file=sys.stderr, flush=True)
        return not isinstance(exc, sqlite3.OperationalError)
    return True


def _registrar_dictado(texto: str, medidas: dict) -> None:
    """Que quede constancia de que se dictó, sin lo que se dijo (521). Como
    `_contar_vocabulario`: nunca rompe el dictado ni dice una palabra de él."""
    import sqlite3

    try:
        from . import vocabulario
        vocabulario.registrar_dictado(origen=medidas.get("origen"), palabras=len(texto.split()),
                                      s_audio=medidas.get("s_audio"), pares=medidas.get("pares"),
                                      modelo=medidas.get("modelo"))
    except Exception as exc:  # noqa: BLE001 — registrar es un extra: el texto ya está
        detalle = f": {exc}" if isinstance(exc, (sqlite3.Error, OSError)) else ""
        print(f"[voz] no se pudo registrar el dictado ({type(exc).__name__}{detalle})", file=sys.stderr, flush=True)


def _dictar_guardado(ruta: Path, idioma: str, medidas: dict | None, usar_glosario: bool) -> str:
    """La transcripción del audio ya escrito en `voz/`; lo borra si sale bien."""
    import time

    ajustes = _ajustes()
    python = _python_del_servidor(ajustes)
    if python is None and idioma != "es":
        # Otro transcriptor declarado no sabe de idiomas: transcribiría en el
        # suyo sin decirlo, y en el modo inglés eso es texto inventado.
        ruta.unlink(missing_ok=True)
        raise ValueError("el transcriptor declarado en encargos.yml no sabe cambiar de idioma; "
                         "para el inglés, usa el del hub (scripts/transcribir-whisper.py)")
    medidas = {} if medidas is None else medidas
    t0 = time.perf_counter()
    del_dueno = glosario() if usar_glosario and idioma == "es" else None
    # El glosario, sólo con nuestro guion (servidor o frío) y en español: otro
    # transcriptor declarado no sabe de él (C-0036).
    con_glosario = None
    if del_dueno and del_dueno["texto"] and GLOSARIO_MODO and python is not None:
        con_glosario = {"modo": GLOSARIO_MODO, "texto": del_dueno["texto"]}
    # Con «apagado» ni se pregunta ni se arranca: por la CPU (C-0313).
    rapido = (None if python is None or eleccion() == APAGADO
              else _servidor(ruta, python, idioma, medidas, con_glosario))
    if rapido is not None:
        medidas["camino"] = "servidor"
        medidas.setdefault("ms_whisper", round((time.perf_counter() - t0) * 1000))
    else:
        # «declarado»: el comando es del dueño y se respeta; «frio»: nuestro
        # guion, cargando el modelo de cero en cada frase.
        medidas["camino"] = "declarado" if python is None else "frio"
    if rapido is None and idioma != "es":
        ajustes = {**ajustes, "transcripcion": {"comando": comando(ajustes) + ["--idioma", idioma]}}
    if rapido is None and con_glosario:
        # La misma frase sale igual por el camino frío: mismo glosario. Sin
        # transcriptor, `transcribir` lo dirá con su error de siempre.
        with contextlib.suppress(SinTranscriptor):
            ajustes = {**ajustes, "transcripcion": {"comando": comando(ajustes) + [
                f"--glosario-modo={con_glosario['modo']}", f"--glosario={con_glosario['texto']}"]}}
            medidas["glosario"] = con_glosario["modo"]
    if rapido is not None:
        texto = _validar(rapido)
    else:
        t1 = time.perf_counter()
        try:
            texto = transcribir(ruta, ajustes)
        finally:
            medidas["ms_whisper"] = round((time.perf_counter() - t1) * 1000)
        if python is not None:
            medidas.setdefault("dispositivo", "cpu")   # lo que usa nuestro guion
    if del_dueno:
        # Los pares van sobre el texto: valen con cualquier transcriptor (517).
        texto, medidas["pares"] = aplicar_pares(texto, del_dueno["pares"])
    if usar_glosario:   # su voz, también en inglés; un audio que alguien le mandó, no
        t1 = time.perf_counter()
        if not del_dueno or _contar_vocabulario(texto):
            _registrar_dictado(texto, medidas)
        medidas["ms_vocabulario"] = round((time.perf_counter() - t1) * 1000)
    ruta.unlink(missing_ok=True)
    return texto



#: Quién pidió el dictado: lo manda el cliente y se valida contra esta lista.
#: `aparte` es un programa personal de esta máquina que dicta por la orden de
#: abajo, como el estudio (C-0538).
ORIGENES = ("secretario", "terminal", "tablero", "estudio", "aparte")


def origen_valido(origen: str | None) -> str:
    return origen if origen in ORIGENES else "desconocido"


def linea_de_medidas(medidas: dict) -> str:
    """Una línea `clave=valor` para el journal, sin texto dictado (regla 22).

    Sólo pasa una lista cerrada de claves: lo que no esté aquí no sale, así que
    un campo nuevo con texto no llega al journal por descuido. Del texto vale
    el número de caracteres y nada más.
    """
    claves = ("resultado", "origen", "camino", "modelo", "dispositivo", "glosario", "pares",
              "ms_total", "ms_whisper", "ms_vocabulario", "s_audio", "s_voz", "rehechos", "caracteres")
    partes = [f"{k}={medidas.get(k, '-')}" for k in claves]
    return "[voz] " + " ".join(p.replace("\n", " ") for p in partes)


#: Lo que se queda un audio de dictado que falló. Basta para mirar qué pasó o
#: reintentarlo a mano; después es la voz de alguien guardada sin que nadie lo
#: pidiera (decisión 362, como lo pegado en la terminal en la 288).
DICTADO_CADUCA_DIAS = 10


def podar_dictados(ahora: float | None = None) -> int:
    """Borra los audios de `HUB_HOME/voz/` de más de diez días. Devuelve cuántos.

    Va en el ciclo lento. Sólo audio, por su extensión: en la misma carpeta
    viven el socket y la marca del Whisper cargado, que no son de nadie.
    """
    import time

    from . import config

    carpeta = config.HUB_HOME / "voz"
    if not carpeta.is_dir():
        return 0
    limite = (time.time() if ahora is None else ahora) - DICTADO_CADUCA_DIAS * 86400
    borrados = 0
    for archivo in carpeta.iterdir():
        if archivo.suffix.lstrip(".").lower() not in EXTENSIONES or not archivo.is_file():
            continue
        try:
            if archivo.stat().st_mtime < limite:
                archivo.unlink()
                borrados += 1
        except FileNotFoundError:
            pass   # lo borró a la vez un dictado que acabó bien
    return borrados


# ── la orden, para el estudio y los programas aparte (C-0525, decisión 488; C-0538) ──
#
# El estudio es un kit aparte, en otro puerto: no entra por `/api/voz` (su
# origen no se admite nunca, 162) ni lleva su propio Whisper. Lanza esto con
# el python del hub. Lo que sale por stdout es el texto y nada más; stderr
# lleva la línea de medidas (sin texto, regla 22) y, si falla, una frase.

#: Los códigos de salida de `dictar`: el estudio dice una cosa distinta en cada uno.
SALIDA_AUDIO_INVALIDO = 2
SALIDA_SIN_TRANSCRIPTOR = 4


def main(argv: list[str] | None = None) -> int:
    import argparse
    import json
    import time

    ap = argparse.ArgumentParser(prog="python -m hub.transcribir",
                                 description="Pasar a texto un audio con el Whisper del hub, en esta máquina.")
    sub = ap.add_subparsers(dest="orden", required=True)
    d = sub.add_parser("dictar", help="el texto de un audio, por stdout")
    d.add_argument("ruta", type=Path)
    d.add_argument("--adjunto", action="store_true",
                   help="un audio que alguien mandó: sin el glosario y sin copia en voz/ si falla")
    d.add_argument("--idioma", choices=IDIOMAS, default="es")
    # Quién dicta, para el registro: el estudio por omisión (así su kit sigue
    # igual) o un programa aparte de esta máquina (C-0538).
    d.add_argument("--origen", choices=("estudio", "aparte"), default="estudio")
    sub.add_parser("estado", help="el modelo elegido, el descargado y el cargado, en JSON")
    sub.add_parser("calentar", help="cargar el Whisper antes de la frase")
    args = ap.parse_args(argv)

    if args.orden == "estado":
        print(json.dumps(estado_dictado(), ensure_ascii=False))
        return 0
    if args.orden == "calentar":
        print(calentar())
        return 0
    try:
        datos = args.ruta.read_bytes()
    except OSError:
        print("No encuentro el audio.", file=sys.stderr)
        return SALIDA_AUDIO_INVALIDO
    medidas: dict = {"origen": args.origen}
    t0 = time.perf_counter()
    try:
        texto = dictado(datos, args.ruta.name, args.idioma, medidas,
                        usar_glosario=not args.adjunto, conservar_si_falla=not args.adjunto)
    except ValueError as exc:
        medidas["resultado"] = "invalido"
        print(linea_de_medidas(medidas), file=sys.stderr)
        print(f"El audio no vale: {exc}.", file=sys.stderr)
        return SALIDA_AUDIO_INVALIDO
    except NoSeEntendio:
        medidas["resultado"] = "nada"
        print(linea_de_medidas(medidas), file=sys.stderr)
        print("No se oyó nada que pasar a texto.", file=sys.stderr)
        return CODIGO_NADA
    except (SinTranscriptor, RuntimeError, OSError) as exc:
        medidas["resultado"] = "fallo"
        print(linea_de_medidas(medidas), file=sys.stderr)
        print(f"No se pudo pasar a texto: {exc}", file=sys.stderr)
        return SALIDA_SIN_TRANSCRIPTOR
    medidas.update(resultado="ok", caracteres=len(texto), ms_total=round((time.perf_counter() - t0) * 1000))
    print(linea_de_medidas(medidas), file=sys.stderr)
    sys.stdout.write(texto)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
