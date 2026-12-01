"""El gestor de archivos: abrir, subir, pegar, renombrar, mover y editar (C-0526, decisión 489).

Es experimental, viene apagado, y es **la única puerta del hub que lee el
contenido de una carpeta indexada o escribe en ella**. `navegador` sigue
siendo inventario —nombres y rutas— y conserva su garantía estructural: lo
que este módulo hace no está allí, está aquí, y aquí cada función empieza por
`_exigir`, la comprobación pegada al borde.

🔴 **Qué deroga, y por qué se hace a sabiendas.** La primera regla del hub es
que indexa y nunca toca dentro de un proyecto ajeno; la decisión 203 decía que
el navegador no lee, no escribe y no ejecuta; la 69, que los proyectos son de
sólo lectura. Lo pidió el dueño el 30-nov: que «Archivos» funcione como el
explorador de Windows, encendido a sabiendas. Por eso:

1. **Es la mano del dueño, no el hub actuando.** Sólo lo llama la web. Ni el
   secretario, ni el orquestador, ni una CLI, ni el MCP: el contenido no pasa
   por `api.py` para que lo que se monte sobre `api` no herede «leer
   cualquier archivo».
2. **Desde fuera, detrás de la terminal remota, también para leer.** Escribir
   en un repo equivale a ejecutar —un `Makefile`, un `package.json`, el propio
   código del hub, que es una raíz más— y leer un `.env` desde un teléfono
   perdido es el caso de la decisión 160. El aparato dado de alta ya lo exige
   la puerta de la web; aquí se exige el interruptor (163).
3. **Nunca pisa en silencio y no borra.** Subir no sobrescribe (`-2`); mover y
   renombrar fallan si el destino existe; guardar compara la huella de lo que
   se abrió con lo que hay. Borrar no existe (69): una papelera copiaría
   proyectos dentro del hub, que es justo lo que la primera regla prohíbe.
4. **Lo que nunca, ni encendido:** los proyectos con guardrail `never` (regla
   dura 7), las llaves por nombre o por carpeta (`hub.llaves`: una red, no una
   promesa), el interior de `.git` y `HUB_HOME` entero, cuyos datos tienen sus
   propias puertas.
5. **HTML y SVG nunca en línea**: en el mismo origen que la terminal serían un
   XSS con una shell detrás. En línea sólo imágenes raster, con `nosniff` y
   `sandbox`, como `/intercambio/ver`; el texto se pinta escapado en la página;
   lo demás se descarga.

Cada escritura deja una línea en `HUB_HOME/gestor/registro.jsonl`: qué, cuándo,
desde qué aparato y la huella antes y después, nunca el contenido. 🔴 Es un
dato que sólo vive ahí (regla dura 1): la copia diaria no lo lleva.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import sqlite3
import stat
import tempfile
import threading
import time
from pathlib import Path

from . import acceso, api, config, ideas, intercambio, llaves, navegador, opcionales

CLAVE = "editar-archivos"

#: Lo que se abre como texto para editarlo. Más grande se descarga: un
#: `<textarea>` con 2 MB ya cuesta en un teléfono, y un log de 200 MB no se
#: edita en el navegador.
TOPE_TEXTO = 2 * 1024 * 1024

#: Lo que se sube de una vez: el mismo tope que el intercambio, y por lo mismo
#: (no llenar el disco de casa estando lejos).
LIMITE = intercambio.LIMITE

#: Lo que nunca se abre ni se escribe, en cualquier tramo de la ruta. En
#: minúsculas y comparado en minúsculas: en `/mnt/c` no se distinguen, y
#: `repo/.GIT/hooks` es la misma carpeta que `repo/.git/hooks` (revisor de C-0526).
CARPETAS_VEDADAS = {".git"}

_cerrojo_registro = threading.Lock()
# Un guardado a la vez por archivo: dos pestañas que guardan a la vez pasarían
# las dos la comprobación de la huella, y la segunda pisaría a la primera.
_cerrojo_guardar = threading.Lock()
_por_ruta: dict[str, threading.Lock] = {}


class Apagado(Exception):
    """El gestor no está encendido, o desde fuera falta la terminal remota."""


class NoPermitido(ValueError):
    """La ruta o la operación caen fuera de lo que el gestor hace."""


class CambioDebajo(Exception):
    """El archivo cambió en el disco desde que se abrió: no se pisa."""


def encendido() -> bool:
    return opcionales.experimental(CLAVE)


def puede(*, de_casa: bool) -> bool:
    """Si el gestor se ofrece en esta petición: encendido y, desde fuera, con la
    terminal remota abierta (decisión 163; el aparato lo exige la puerta)."""
    return encendido() and (de_casa or acceso.terminal_remota())


def _exigir(con: sqlite3.Connection, ruta: str, *, de_casa: bool) -> Path:
    """La ruta resuelta y confinada, o la excepción que diga por qué no.

    🔴 El orden importa: el interruptor, después resolver (que es lo que quita
    `..` y los enlaces) y sólo entonces mirar dónde ha caído.
    """
    if not puede(de_casa=de_casa):
        raise Apagado("el gestor de archivos no está disponible aquí")
    try:
        destino, _, _ = api.resolver_en_confin(con, ruta, respetar_never=True)
    except api.ProyectoNever as exc:
        raise NoPermitido(f"{exc}: ahí sólo se ven los nombres") from None
    except navegador.FueraDeRaiz as exc:
        raise NoPermitido(str(exc)) from None
    hub_home = Path(config.HUB_HOME).expanduser().resolve()
    if destino == hub_home or destino.is_relative_to(hub_home):
        raise NoPermitido("eso son datos del hub: tienen sus propias pantallas")
    if any(parte.lower() in CARPETAS_VEDADAS for parte in destino.parts):
        raise NoPermitido("el interior de .git no se abre ni se cambia desde aquí")
    if llaves.en_carpeta_llave(destino.parts):
        raise NoPermitido("esa carpeta guarda llaves: no se abre")
    if llaves.es_llave(destino.name):
        raise NoPermitido(f"«{destino.name}» parece una llave: no se abre")
    return destino


def _carpeta(con, ruta: str, *, de_casa: bool) -> Path:
    destino = _exigir(con, ruta, de_casa=de_casa)
    if not destino.is_dir():
        raise NoPermitido("eso no es una carpeta")
    return destino


def _archivo(con, ruta: str, *, de_casa: bool) -> Path:
    destino = _exigir(con, ruta, de_casa=de_casa)
    if not destino.is_file():
        raise NoPermitido("eso no es un archivo, o ya no existe")
    return destino


def nombre_valido(nombre: str) -> str:
    """El nombre tal cual lo escribió, si se puede usar; si no, `NoPermitido`.

    Al revés que el intercambio (`intercambio.nombre_seguro`), aquí no se
    sanea: es su carpeta, y «Factura enero.pdf» se tiene que llamar así. Lo que
    no vale se dice: separadores, vacío, `.`/`..`, oculto (no se listaría) o
    más largo de lo que el disco acepta. Una llave tampoco se crea.
    """
    limpio = str(nombre or "").strip()
    if not limpio or limpio in (".", "..") or any(c in limpio for c in "/\\\0"):
        raise NoPermitido(f"«{nombre}» no vale como nombre")
    if limpio.startswith("."):
        raise NoPermitido("un nombre que empieza por punto quedaría oculto en la lista")
    if len(limpio.encode("utf-8")) > 255:
        raise NoPermitido("el nombre es demasiado largo")
    if llaves.es_llave(limpio):
        raise NoPermitido(f"«{limpio}» parece una llave: no se crea desde aquí")
    return limpio


def huella(datos: bytes) -> str:
    """Lo que identifica un contenido: con ella se sabe si cambió debajo."""
    return hashlib.sha256(datos).hexdigest()


def _registrar(que: str, aparato: str, **datos) -> None:
    """Una línea por escritura, sin contenido. Si no se puede apuntar, la
    escritura ya está hecha: no se deshace, pero se dice en el log del servicio."""
    linea = {"cuando": time.time(), "que": que, "aparato": aparato, **datos}
    try:
        carpeta = Path(config.HUB_HOME) / "gestor"
        carpeta.mkdir(parents=True, exist_ok=True)
        with _cerrojo_registro, (carpeta / "registro.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    except OSError as exc:
        print(f"[gestor] no se pudo apuntar «{que}» en el registro: {exc}", flush=True)


# ───────────────────────────── leer ─────────────────────────────


def abrir(con: sqlite3.Connection, ruta: str, *, de_casa: bool) -> dict:
    """Qué es el archivo y cómo se enseña: `texto` (con su contenido y su
    huella, para editarlo), `imagen` (en línea por `servir`) u `otro` (se
    descarga). Con las migas del navegador, para volver."""
    destino = _archivo(con, ruta, de_casa=de_casa)
    tamano = destino.stat().st_size
    confin = api.confin(con)
    datos = {"ruta": str(destino), "nombre": destino.name, "tamano": tamano,
             "carpeta": str(destino.parent), "migas": navegador.migas(destino, confin)}
    if destino.suffix.lower() in ideas.TIPOS_IMAGEN:
        return {**datos, "tipo": "imagen"}
    if tamano <= TOPE_TEXTO:
        bruto = destino.read_bytes()
        if b"\0" not in bruto:
            try:
                texto = bruto.decode("utf-8")
            except UnicodeDecodeError:
                texto = None
            if texto is not None:
                return {**datos, "tipo": "texto", "texto": texto, "huella": huella(bruto)}
    motivo = "es más grande de lo que se edita aquí" if tamano > TOPE_TEXTO else "no es texto"
    return {**datos, "tipo": "otro", "motivo": motivo}


def servir(con: sqlite3.Connection, ruta: str, *, de_casa: bool, bajar: bool = False) -> tuple[Path, str, dict]:
    """El archivo para la respuesta: `(ruta, tipo, cabeceras)`.

    En línea sólo raster, con el tipo puesto aquí y no adivinado, y `nosniff`
    + `sandbox`, igual que `/intercambio/ver`. Todo lo demás, y lo que se pide
    para bajar, va como descarga con `octet-stream`: un HTML o un SVG servido
    en línea en este origen sería un XSS con la terminal detrás.
    """
    destino = _archivo(con, ruta, de_casa=de_casa)
    tipo = ideas.TIPOS_IMAGEN.get(destino.suffix.lower())
    if tipo and not bajar:
        return destino, tipo, {"X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"}
    return destino, "application/octet-stream", {"X-Content-Type-Options": "nosniff"}


# ──────────────────────────── escribir ────────────────────────────


def _escribir_al_lado(destino: Path, datos: bytes, modo: int | None) -> None:
    """Aparte, al disco y renombrado: un corte a mitad deja el de antes.

    🔴 El temporal lo crea `mkstemp` (`O_EXCL`, nombre al azar): uno de nombre
    previsible abierto con «wb» sigue un enlace que un repo clonado puede
    traer ya puesto, y escribiría fuera del confín (revisor de C-0526).
    """
    fd, nombre = tempfile.mkstemp(dir=destino.parent, prefix=f".{destino.name}.", suffix=".gestor.tmp")
    aparte = Path(nombre)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
            f.flush()
            os.fsync(f.fileno())
        if modo is not None:
            os.chmod(aparte, modo)
        os.replace(aparte, destino)
    finally:
        aparte.unlink(missing_ok=True)


def guardar_texto(con: sqlite3.Connection, ruta: str, texto: str, huella_abierta: str, *,
                  de_casa: bool, aparato: str) -> str:
    """Guarda lo editado y devuelve la huella nueva.

    `CambioDebajo` si lo que hay en el disco ya no es lo que se abrió: otra
    pestaña, una sesión de Claude o un `git pull` lo cambió entre medias, y
    guardar encima borraría eso sin decirlo. Conserva el modo del archivo
    (un guion ejecutable sigue siéndolo) y sus saltos de línea: el formulario
    del navegador los manda como `\\r\\n`, y un archivo de `\\n` no puede
    volver con `\\r\\n` en cada línea.
    """
    destino = _archivo(con, ruta, de_casa=de_casa)
    if len(texto.encode("utf-8")) > TOPE_TEXTO:
        raise NoPermitido("es más grande de lo que se edita aquí")
    with _cerrojo_guardar:
        cerrojo = _por_ruta.setdefault(str(destino), threading.Lock())
    with cerrojo:
        bruto = destino.read_bytes()
        antes = huella(bruto)
        if not huella_abierta or antes != huella_abierta:
            raise CambioDebajo("el archivo cambió desde que lo abriste: vuelve a abrirlo antes de guardar")
        texto = texto.replace("\r\n", "\n").replace("\r", "\n")
        if b"\r\n" in bruto:
            texto = texto.replace("\n", "\r\n")
        nuevo = texto.encode("utf-8")
        _escribir_al_lado(destino, nuevo, stat.S_IMODE(destino.stat().st_mode))
    despues = huella(nuevo)
    _registrar("guardar", aparato, ruta=str(destino), huella_antes=antes, huella_despues=despues,
               tamano=len(nuevo))
    return despues


def subir(con: sqlite3.Connection, carpeta: str, nombre: str, datos: bytes, *,
          de_casa: bool, aparato: str, pegado: bool = False) -> Path:
    """Deja un archivo en esa carpeta sin pisar ninguno: el segundo «foto.jpg»
    es «foto-2.jpg» (`intercambio.libre`). Lo pegado del portapapeles se
    llama `pegado-<fecha>-<hora>.png`, como en el resto del hub."""
    base = _carpeta(con, carpeta, de_casa=de_casa)
    if len(datos) > LIMITE:
        raise NoPermitido(f"pesa más de {intercambio.tamano(LIMITE)}")
    if pegado:
        nombre = intercambio.nombre_de_pegado(nombre)
    destino = intercambio.libre(nombre, base=base, sanear=nombre_valido)
    # `x`: si entre elegir el nombre y abrirlo apareció otro igual, falla en
    # vez de pisarlo.
    try:
        with destino.open("xb") as f:
            f.write(datos)
    except FileExistsError:
        raise NoPermitido(f"«{destino.name}» apareció mientras se subía: inténtalo otra vez") from None
    _registrar("subir", aparato, ruta=str(destino), huella_despues=huella(datos),
               tamano=len(datos))
    return destino


def crear_carpeta(con: sqlite3.Connection, carpeta: str, nombre: str, *, de_casa: bool, aparato: str) -> Path:
    base = _carpeta(con, carpeta, de_casa=de_casa)
    destino = base / nombre_valido(nombre)
    try:
        destino.mkdir()
    except FileExistsError:
        raise NoPermitido(f"ya hay algo que se llama «{destino.name}»") from None
    _registrar("carpeta", aparato, ruta=str(destino))
    return destino


def _sin_seguir_el_ultimo(con, ruta: str, *, de_casa: bool) -> Path:
    """La ruta con su carpeta resuelta y su último tramo tal cual.

    Para mover y renombrar: lo que se arrastró es la fila, y si la fila es un
    enlace se mueve el enlace, no aquello a lo que apunta —que puede estar en
    otra carpeta y no salía en la lista— (revisor de C-0526). Las mismas
    paredes que `_exigir`, sobre la carpeta y sobre el nombre.
    """
    crudo = Path(ruta).expanduser()
    if crudo.name in ("", ".", ".."):
        raise NoPermitido("eso no se puede mover")
    padre = _exigir(con, str(crudo.parent), de_casa=de_casa)
    if crudo.name.lower() in CARPETAS_VEDADAS or llaves.en_carpeta_llave([crudo.name]):
        raise NoPermitido("eso no se mueve desde aquí")
    if llaves.es_llave(crudo.name):
        raise NoPermitido(f"«{crudo.name}» parece una llave: no se toca")
    return padre / crudo.name


def _sin_pisar(desde: Path, hacia: Path) -> None:
    """Mueve sin pisar nunca, tampoco si el destino aparece en el último instante.

    Un archivo (o un enlace) va con `link` + `unlink`: `link` falla si el
    destino existe, al revés que `rename`, que lo pisaría en silencio. Una
    carpeta no admite enlaces duros: va con `rename`, que sobre otra carpeta
    con algo dentro falla y sobre un archivo también; el hueco que queda es
    una carpeta vacía que aparezca justo entonces.
    """
    if not desde.is_dir() or desde.is_symlink():
        try:
            os.link(desde, hacia, follow_symlinks=False)
        except FileExistsError:
            raise NoPermitido(f"ya hay algo que se llama «{hacia.name}» ahí") from None
        except OSError as exc:
            if exc.errno not in (errno.EPERM, errno.ENOTSUP, errno.EOPNOTSUPP, errno.EMLINK):
                raise
        else:
            os.unlink(desde)
            return
    if hacia.exists() or hacia.is_symlink():
        raise NoPermitido(f"ya hay algo que se llama «{hacia.name}» ahí")
    os.rename(desde, hacia)


def mover(con: sqlite3.Connection, origen: str, carpeta_destino: str, nombre: str = "", *,
          de_casa: bool, aparato: str) -> Path:
    """Mueve o renombra (renombrar es mover a la misma carpeta con otro nombre).

    Nunca pisa: si el destino existe, falla. Tampoco mueve una carpeta que sea
    o contenga una raíz declarada —desaparecería de `projects.yml` por debajo,
    y con ella un proyecto `never` entero— ni la que contenga `HUB_HOME`, ni
    una carpeta dentro de sí misma. Entre discos distintos no mueve: eso sería
    copiar y borrar, y borrar no se hace desde aquí. Mover una carpeta lleva lo
    que tenga dentro, también una llave, sin abrirla ni leerla (489).
    """
    desde = _sin_seguir_el_ultimo(con, origen, de_casa=de_casa)
    if not desde.exists() and not desde.is_symlink():
        raise NoPermitido("eso ya no existe")
    if desde.is_dir() and not desde.is_symlink():
        hub_home = Path(config.HUB_HOME).expanduser().resolve()
        if any(raiz == desde or raiz.is_relative_to(desde) for raiz in [*api.confin(con), hub_home]):
            raise NoPermitido("dentro hay una ruta de projects.yml o los datos del hub: eso no se mueve desde aquí")
    base = _carpeta(con, carpeta_destino, de_casa=de_casa)
    hacia = base / nombre_valido(nombre or desde.name)
    if hacia == desde:
        return desde
    if desde.is_dir() and not desde.is_symlink() and hacia.is_relative_to(desde):
        raise NoPermitido("una carpeta no se puede mover dentro de sí misma")
    if hacia.exists() or hacia.is_symlink():
        raise NoPermitido(f"ya hay algo que se llama «{hacia.name}» ahí")
    try:
        _sin_pisar(desde, hacia)
    except OSError as exc:
        if exc.errno == errno.EXDEV:
            raise NoPermitido("está en otro disco: moverlo sería copiar y borrar, y aquí no se borra") from None
        raise NoPermitido(f"no se pudo mover: {exc.strerror or exc}") from None
    _registrar("mover", aparato, ruta=str(desde), destino=str(hacia))
    return hacia
