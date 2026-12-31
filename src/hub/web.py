"""UI web y endpoints JSON.

Renderizado en servidor con formularios normales: sin build de frontend y sin
estado de cliente. Agregar una función es tocar una plantilla y un endpoint
(decisión 23) — que es lo que hace que un agente de mantenimiento pueda crecerla
sin romperla.
"""

from __future__ import annotations

from pathlib import Path
from urllib.parse import quote, urlsplit

import asyncio
import contextlib
import html
import json
import os
import re
import shlex
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from typing import get_args

import jinja2
from fastapi import FastAPI, File, Form, Request, UploadFile, WebSocket, WebSocketDisconnect
from fastapi.responses import (FileResponse, HTMLResponse, JSONResponse,
                               PlainTextResponse, RedirectResponse, Response)
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.exception_handlers import http_exception_handler
from markupsafe import Markup
from starlette import formparsers
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES, GZipMiddleware

from . import consumo as _consumo_mod
from . import (acceso, agentes, ajustes_claude, api, asistente, busqueda, canal, catalogo, colores, cupo,
               comandos, config, conversaciones, db, encargos, entrega, entrevistador, equipos, extensiones, gestor,
               ideas, informes, insignias,
               interfaz, intercambio, juego, lienzos, maquetas, mensajeria, navegacion, navegador, nombre_sesion, opcionales, orquestador,
               programados, recursos, registry, reparto, restauracion, rele, rele_encargos, salud, semana, servicios,
               slots, snapshotter, terminal, tiempos, tmux, transcripts)
from . import agente_windows
from . import conexiones as conexiones_mod
from . import reuniones as reuniones_mod
from .models import Guardrail
from . import repos as repos_git

@contextlib.asynccontextmanager
async def _al_arrancar(_app: FastAPI):
    """Leer el registro antes de servir la primera pantalla.

    🔴 Sin esto el hub arranca CIEGO. Se vio instalando de cero: el registro
    recién sembrado declaraba dos proyectos y la portada decía «No hay proyectos
    en projects.yml» — un diagnóstico falso que manda a editar un archivo que
    está bien. La causa es que el único que sincronizaba el YAML con el índice
    era el snapshotter, y `hub-web` puede correr solo: es exactamente lo que
    imprime el instalador con `--sin-servicios`, donde el hub se quedaba así
    para siempre.

    Falla en silencio a propósito: un registro roto no puede impedir que
    arranque la web, porque la web es donde se lee el aviso de que está roto.

    Lo que sí la para: un `--host` que no sea de esta máquina (regla dura 8,
    C-0112). El unit arranca `uvicorn hub.web:app --host …` y no pasa por
    `main()`, así que se lee de la línea de órdenes.
    """
    config.exigir_loopback(_host_de_la_orden(sys.argv))
    try:
        con = db.abrir()
        try:
            registry.sincronizar(con, registry.cargar())
            con.commit()
        finally:
            con.close()
    except Exception as exc:  # noqa: BLE001 — arrancar es más importante
        print(f"[web] no se pudo leer el registro al arrancar: {exc}", flush=True)
    # El catálogo de colores que leen los módulos (decisión 498) es derivado:
    # se rehace en cada arranque, y así un juego nuevo les llega al actualizar.
    # Sin él, cada módulo cae en su copia de Pizarra: no para la web.
    try:
        colores.exportar()
    except Exception as exc:  # noqa: BLE001 — arrancar es más importante
        print(f"[web] no se pudieron dejar los colores para los módulos: {exc}", flush=True)
    yield


def _host_de_la_orden(argv: list[str], entorno: dict | None = None) -> str:
    """El `--host` con que se lanzó uvicorn; sin él, `UVICORN_HOST` (uvicorn
    también lo lee del entorno), y sin nada, su `127.0.0.1` por omisión."""
    for i, arg in enumerate(argv):
        if arg == "--host" and i + 1 < len(argv):
            return argv[i + 1]
        if arg.startswith("--host="):
            return arg.split("=", 1)[1]
    return (os.environ if entorno is None else entorno).get("UVICORN_HOST") or "127.0.0.1"


# Sin `/api/docs` ni `/redoc`: FastAPI los sirve cargando Swagger y Redoc de un
# CDN, y en el hub nada viene de fuera en tiempo de ejecución (CLAUDE.md). Queda
# `/openapi.json`, el esquema, que es lo que lee un script (C-0178).
app = FastAPI(title="Hub", docs_url=None, redoc_url=None, lifespan=_al_arrancar)

# ── Quién puede hablarle al hub ───────────────────────────────────────────────
#
# 🔴 Escuchar sólo en 127.0.0.1 protege de la RED, no del NAVEGADOR. Y esa
# distinción no es teórica: se midió en una instalación limpia. Cualquier página
# abierta en el navegador del usuario podía abrir
# `ws://127.0.0.1:8787/ws/terminal/<sesión>` y recibir el contenido del PTY —244
# bytes en la prueba— y escribir en él. Los navegadores permiten WebSockets entre
# orígenes y no aplican la restricción de lectura que sí aplican a `fetch`. Los
# nombres de sesión son adivinables, y con la cabecera `Host` sin validar se
# enumeran (DNS-rebinding).
#
# La defensa es comprobar el ORIGEN, y funciona por una asimetría que conviene
# tener escrita: `Origin` se falsifica trivialmente desde `curl`, pero **no
# desde el JavaScript de una página** — lo pone el navegador y es una cabecera
# prohibida. Como el vector es el navegador, validarla lo cierra entero.
#
# Que un proceso local con `curl` pueda saltárselo no es un hueco que tape la
# autenticación: quien puede ejecutar `curl` en esta máquina ya puede ejecutar
# `bash`. Por eso no hay token: no defendería de nada nuevo.
# 🔴 Desde el acceso remoto la lista deja de ser una constante: entrar por el
# nombre de la red privada tiene que valer, y ese nombre no se puede escribir
# aquí porque es distinto en cada máquina (decisión 162). Vive en `acceso.yml` y
# lo sirve `acceso.hosts()`, que **rechaza un comodín** en vez de admitirlo:
# volver a abrir el DNS-rebinding sería deshacer justo lo que esta lista cerró.
MUTAN = frozenset({"POST", "PUT", "PATCH", "DELETE"})

def _hosts_de_prueba() -> tuple[str, ...]:
    """`testserver`, el nombre con el que entra el arnés de Starlette.

    🔴 **Sólo bajo pytest.** Antes estaba en `allowed_hosts` sin condición y no
    importaba, porque pasar el `Host` no daba nada. Ahora sí: el nombre decide si
    hace falta dispositivo, así que un `testserver` admitido en producción sería
    una llave que abre la puerta desde fuera con sólo escribir una cabecera.
    """
    return ("testserver",) if "pytest" in sys.modules else ()

# Por dónde se entra sin haber dado de alta el dispositivo: **canjear** un
# código de alta, y los estáticos, que los pide el navegador antes de tener
# cookie y sin ellos la pantalla de alta se ve en blanco.
#
# 🔴 Con la barra final, y sólo para GET/HEAD. Las dos cosas a propósito, y
# ninguna es cosmética (decisión 183). Sin la barra, `"/acceso/alta"` también
# casaba con el **POST que CREA** un código, y ése era el agujero: un aparato
# cualquiera de la red privada pedía un alta, leía el código en la cabecera
# `Location` de la redirección y lo canjeaba. Se dio de alta a sí mismo.
SIN_PUERTA = ("/acceso/alta/", "/static/")

# Los métodos que no cambian nada. La exención de `SIN_PUERTA` se limita a
# éstos: crear algo nunca es un paso previo a poder entrar.
SOLO_MIRAN = frozenset({"GET", "HEAD"})


# 🔴 Lo único que un agente de Reuniones de otra máquina puede pedir sin ser un
# aparato dado de alta (decisión 545). Las rutas exactas y enteras, nunca el
# prefijo `/api/reuniones/`: ahí viven también las del puente, y un prefijo
# ancho ya abrió un agujero (183).
_RUTAS_DEL_AGENTE = re.compile(
    r"/api/reuniones/(?:latido|miniatura/[1-9]|subida/[0-9]{8}-[0-9]{6}/(?:plan|parte|cerrar))")


def _es_un_agente(request: Request) -> bool:
    """Un agente de otro Windows, en una de sus rutas y con su llave. La del de
    este equipo no cuenta: vive aquí y entra por casa. La ruta se mira en
    `scope`, que es la que ve el enrutador, y no en `request.url`, que la
    corta en un `?` que venga codificado dentro."""
    return (request.method == "POST" and _RUTAS_DEL_AGENTE.fullmatch(request.scope["path"]) is not None
            and agente_windows.reconocer(request.headers.get(reuniones_mod.CABECERA)) is not None)


def origen_permitido(origen: str | None, host: str | None = None) -> bool:
    """Se conserva el nombre porque lo usa el resto del módulo; la lista ahora
    es dinámica. El porqué entero está en `acceso.origen_permitido`."""
    # El arnés de pruebas entra como `testserver` y manda Origins de casa: ahí
    # no hay puerto que comparar (sólo existe bajo pytest).
    if host and acceso.nombre_de_host(host) in _hosts_de_prueba():
        host = None
    try:
        return acceso.origen_permitido(origen, host)
    except acceso.AccesoInvalido:
        # 🔴 Esto corre dentro de la puerta, donde no llega ningún manejador de
        # excepciones: con un `acceso.yml` mal escrito cada POST daba un 500,
        # «Generar el QR» incluido (C-0504). Como `_hosts_validos`: roto el
        # archivo, sólo valen los nombres de casa, y /acceso dice qué pasa.
        return acceso.origen_permitido(origen, host, nombres=acceso.HOSTS_LOCALES)


def _hosts_validos() -> tuple[str, ...]:
    # Un `acceso.yml` roto no puede dejar al hub inalcanzable: se sigue
    # entrando por casa, y /acceso dice qué pasa y lo arregla (C-0504).
    return (*acceso.hosts(tolerante=True), *_hosts_de_prueba())


# ── Registro de lo que importa (C-0245) ───────────────────────────────────────
#
# `hub-web` corre con `--no-access-log`: el 98 % del journal eran accesos «200
# OK» y sólo cabían seis días de historia. En su lugar, una línea cuando sirve:
# respuesta de error o petición lenta. ASGI puro y no `BaseHTTPMiddleware`, que
# retiene el cuerpo y rompería el streaming (SSE). Se mide hasta que **arranca**
# la respuesta, no hasta que acaba: una SSE dura lo que dura la pestaña y no es
# lentitud. Nunca se apunta la cadena de consulta ni el cuerpo.
#
# Y aquí se abre la cuenta de tiempos de la petición (C-0310, `hub.tiempos`):
# sale en la cabecera `Server-Timing` de toda respuesta que pasa la puerta y, si se apunta, al
# final de su línea. Va en este registro y no en `_la_puerta`: el registro ve
# el arranque de la respuesta ya comprimida (la compresión va por dentro de
# él), así que lo que añade no lo reescribe nadie después.
UMBRAL_LENTA_S = 1.0


def _con_server_timing(mensaje: dict, tramos: dict, segundos: float) -> dict:
    """El arranque de la respuesta con su `Server-Timing` añadido."""
    try:
        valor = tiempos.cabecera(tramos, total=segundos).encode("latin-1")
    except Exception:  # noqa: BLE001 - medir no puede romper la petición
        return mensaje
    return {**mensaje, "headers": [*mensaje.get("headers", ()), (b"server-timing", valor)]}


class _RegistroDeAcceso:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, recibir, enviar):
        if scope["type"] != "http":
            await self.app(scope, recibir, enviar)
            return
        inicio = time.monotonic()
        tramos = tiempos.empezar()
        dicho = False

        def apuntar(estado: int, nota: str = "") -> None:
            nonlocal dicho
            if dicho:
                return
            dicho = True
            ms = int((time.monotonic() - inicio) * 1000)
            try:
                medido = tiempos.resumen(tramos)
                print(f"[web] {scope.get('method', '?')} {scope.get('path', '?')} "
                      f"-> {estado} en {ms} ms{nota}" + (f" · {medido}" if medido else ""),
                      flush=True)
            except Exception:  # noqa: BLE001 - registrar no puede romper la petición
                pass

        async def enviar_midiendo(mensaje):
            nonlocal dicho
            if mensaje["type"] == "http.response.start":
                estado = mensaje.get("status", 0)
                segundos = time.monotonic() - inicio
                mensaje = _con_server_timing(mensaje, tramos, segundos)
                if estado >= 400 or segundos > UMBRAL_LENTA_S:
                    apuntar(estado)
                else:
                    dicho = True  # rápida y buena: no se dice nada
            await enviar(mensaje)

        try:
            await self.app(scope, recibir, enviar_midiendo)
        except Exception as exc:
            # `Exception` y no `BaseException`: una petición que el navegador
            # corta llega como `CancelledError`, y eso no es un 500.
            if not dicho:
                apuntar(500, f" (excepción {type(exc).__name__})")
            raise


# ── Una subida que no cabe no se recibe (C-0637) ──────────────────────────────
#
# Desde que `hub-web` tiene un tope de memoria (546), leer entero un archivo
# para decir que no cabe tumbaba la web con sus terminales. Donde va UN archivo
# se rechaza con lo que declara `Content-Length`, sin recibir nada; y si no lo
# dice o miente, se deja de recibir al pasarse. No están aquí, y a propósito:
# las que llevan varios (`/intercambio/subir`, `/archivos/subir`, el tablero),
# donde el que no cabe no impide los demás, y `/api/voz`, que guarda el dictado
# antes de rechazarlo (C-0621). Ésas reciben en disco —Starlette sólo deja en
# memoria el primer MB de cada archivo— y nunca lo leen entero de vuelta.


class _EnDisco(tempfile.SpooledTemporaryFile):
    """El temporal de Starlette, en `HUB_HOME/recibiendo/` y no en `/tmp`: en
    Ubuntu desde la 24.10, Fedora o Arch `/tmp` es memoria, que cuenta para el
    tope del servicio, y recibir 400 MB tumbaba la web.

    🔴 No con `TMPDIR` en la plantilla del servicio, que lo heredarían tmux y las
    sesiones, ni con `tempfile.tempdir`, que movería también los temporales con
    nombre. Éstos no lo tienen: desaparecen al cerrarse o si el proceso muere."""

    def __init__(self, max_size=0, **kw):
        carpeta = config.HUB_HOME / "recibiendo"
        carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
        super().__init__(max_size, dir=carpeta, **kw)


# Starlette no deja elegir la carpeta. Si al subirla de versión dejara de
# llamarlo así, lo dice `tests/test_subidas.py`, que mira dónde cae el archivo.
formparsers.SpooledTemporaryFile = _EnDisco

#: Lo que pesa el formulario además del archivo: cabeceras y campos de texto.
MARGEN_FORMULARIO = 1024 * 1024


def _tope_de(ruta: str):
    """`(límite en bytes, código, cuerpo de la respuesta)` de una ruta que
    recibe un solo archivo, o None. El cuerpo es función de los bytes que
    llegaban, con el mensaje que da la propia ruta al archivo que no le cabe."""
    from . import banco_dictado, transcribir

    if ruta == "/api/terminal/adjuntar":
        return intercambio.LIMITE, 400, lambda n: {"ok": False, "error": intercambio.no_cabe(n)}
    if ruta == "/api/secretario/adjuntar":
        return intercambio.LIMITE, 400, lambda n: {"ok": False, "error": _pasa_del_limite()}
    if ruta in ("/api/intercambio/puente", "/api/intercambio/puente/para-claude"):
        return intercambio.LIMITE, 413, lambda n: {"error": _pasa_del_limite()}
    if ruta == "/orquestador/audio":
        return orquestador.LIMITE_AUDIO, 200, lambda n: {"ok": False, "error": orquestador.AUDIO_LARGO}
    if ruta == "/api/voz/banco":
        return transcribir.LIMITE_AUDIO, 200, lambda n: {"ok": False, "error": banco_dictado.AUDIO_LARGO}
    return None


def _pasa_del_limite() -> str:
    return f"pasa del límite de {intercambio.tamano(intercambio.LIMITE)}"


class _TopeDeSubida:
    """ASGI puro, como el registro: tiene que ver los trozos según llegan."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, recibir, enviar):
        tope = _tope_de(scope["path"]) if scope["type"] == "http" and scope["method"] == "POST" else None
        if tope is None:
            await self.app(scope, recibir, enviar)
            return
        limite, estado, cuerpo = tope
        maximo = limite + MARGEN_FORMULARIO
        declarado = dict(scope["headers"]).get(b"content-length", b"")
        if declarado.isdigit() and int(declarado) > maximo:
            # uvicorn tira lo que siga llegando, así que quien sube recibe esto
            # y no una conexión cortada.
            await JSONResponse(cuerpo(int(declarado)), status_code=estado)(scope, recibir, enviar)
            return
        leido, cortada = 0, False

        async def recibir_contando():
            nonlocal leido, cortada
            if cortada:
                return {"type": "http.disconnect"}
            mensaje = await recibir()
            leido += len(mensaje.get("body", b""))
            cortada = leido > maximo
            # Para la ruta es como si se hubiera ido: cierra sus temporales.
            return {"type": "http.disconnect"} if cortada else mensaje

        async def enviar_si_sigue(mensaje):
            if not cortada:   # lo que diga del formulario a medias no le sirve a nadie
                await enviar(mensaje)

        try:
            await self.app(scope, recibir_contando, enviar_si_sigue)
        except Exception:
            if not cortada:
                raise
        if cortada:
            await JSONResponse(cuerpo(leido), status_code=estado)(scope, recibir, enviar)


app.add_middleware(_TopeDeSubida)   # la primera, o sea la de más adentro: ya pasó la puerta


# ── Comprimir lo que viaja (C-0278) ───────────────────────────────────────────
#
# Las pantallas salían sin comprimir: `/trabajo` 290 KB, `/intercambio` 750,
# cada una con su CSS en línea; desde el teléfono por la red privada se nota en
# cada navegación. Sólo a quien lo pide (`Accept-Encoding`): urllib —el agente
# de reuniones, los relés— y `curl` a secas siguen recibiendo lo de siempre.
# Va por DENTRO de las otras dos (se añade antes): `_la_puerta` es un
# `BaseHTTPMiddleware` y reenvía el cuerpo por trozos, y por fuera de ella la
# compresión no sabía el tamaño de nada —comprimía hasta una respuesta de 30
# bytes y quitaba el `Content-Length` de todas—. Sólo HTTP: el WebSocket de la
# terminal no pasa por aquí, y las SSE (`text/event-stream`), imágenes, audio y
# vídeo, y las respuestas parciales, ya las excluye Starlette. Lo que se baja
# de Intercambio (`octet-stream`) tampoco: suele ir ya comprimido, y
# recomprimirlo al vuelo quita el tamaño, que es lo que pinta el progreso.
# Nivel 6 y no 9: casi lo mismo de tamaño y bastante menos CPU por página.
app.add_middleware(
    GZipMiddleware, minimum_size=1024, compresslevel=6,
    exclude_content_types=(*DEFAULT_EXCLUDED_CONTENT_TYPES, "application/octet-stream"),
)
app.add_middleware(_RegistroDeAcceso)


@app.middleware("http")
async def _la_puerta(request: Request, siguiente):
    """Quién puede hablarle al hub: el nombre, el origen y el dispositivo.

    Las tres comprobaciones van en el mismo sitio y en este orden porque las
    tres empiezan a importar en el mismo instante —cuando el hub deja de ser
    sólo `localhost`— y soltar una sin las otras deja un hueco abierto.
    """
    host = request.headers.get("host")
    if not acceso.host_permitido(host, _hosts_validos()):
        # 🔴 En castellano y diciendo qué hacer. `TrustedHostMiddleware` contesta
        # «Invalid host header» y ya: medido el 2026-09-07, es literalmente lo
        # primero que se ve al abrir el hub desde el móvil por la red privada, y
        # no da ninguna pista de que falta un nombre en un archivo.
        nombre = acceso.nombre_de_host(host)
        # Sin reiniciar nada: `hosts()` se lee en cada petición. Y sin mandar a
        # editar un archivo: lo guarda el botón de Acceso (C-0504).
        return PlainTextResponse(
            f"El hub no acepta el nombre «{nombre}».\n\n"
            "En la PC del hub, abre la pantalla Acceso y pulsa «Usar este nombre». "
            "Tiene que ser el nombre exacto: aquí no se admiten comodines, porque "
            "sin validar el `Host` los nombres de sesión se pueden enumerar desde "
            "una página cualquiera.\n",
            status_code=400,
        )

    if request.method in MUTAN and not origen_permitido(request.headers.get("origin"), host):
        return JSONResponse(
            {"ok": False,
             "error": "petición rechazada: viene de otro sitio web"},
            status_code=403,
        )

    respuesta = _puerta_de_dispositivo(request)
    if respuesta is not None:
        return respuesta
    return await siguiente(request)



def _es_de_casa(host: str | None, cliente: str | None) -> bool:
    """Local de verdad, o el arnés de tests cuando corre bajo pytest.

    Hacen falta las dos cosas: el nombre por el que se entró y que la conexión
    venga de esta máquina. El nombre solo lo decide quien llama, y si el hub
    llegara a escuchar fuera de `127.0.0.1` (regla dura 8), una petición desde
    la red local con `Host: localhost` contaría como de casa y abriría la
    terminal sin alta (C-0112). Detrás de `tailscale serve` la conexión viene
    de loopback y el nombre es el de fuera: sigue pidiendo aparato, como antes.
    Medido el 3-nov: el navegador de Windows llega a WSL desde 127.0.0.1.
    """
    return ((acceso.es_host_local(host) or acceso.host_permitido(host, _hosts_de_prueba()))
            and acceso.es_cliente_local(cliente, _clientes_de_prueba()))


def _clientes_de_prueba() -> tuple[str, ...]:
    """`testclient`, la dirección con la que llama el arnés de Starlette; como
    `_hosts_de_prueba`, sólo bajo pytest."""
    return ("testclient",) if "pytest" in sys.modules else ()


def _ip(conexion) -> str | None:
    return conexion.client.host if conexion.client else None


def _esquema(request: Request) -> str:
    """Con qué esquema abrió el navegador el hub, no con cuál llegó a uvicorn.

    🔴 Detrás de `tailscale serve` el proxy corre en Windows y habla con el hub
    por `http://127.0.0.1:8787`, así que `request.url.scheme` dice **http**
    aunque el móvil haya escrito `https://`. Donde eso duele es en el QR del
    alta: se pintaría un enlace `http://` a un nombre que sólo se sirve por
    `https`, y el aparato no llegaría a ninguna parte — justo el paso que no se
    puede repetir desde fuera, porque para arreglarlo hay que estar en casa.

    Se cree a `X-Forwarded-Proto` sólo para construir enlaces y decidir si la
    cookie va marcada como segura. **Ninguna decisión de acceso depende de esta
    función**: una cabecera que pone quien llama no puede abrir ninguna puerta.
    """
    reenviado = (request.headers.get("x-forwarded-proto") or "").split(",")[0].strip().lower()
    if reenviado in ("http", "https"):
        return reenviado
    # Sin la cabecera: por un nombre de fuera sólo se llega por la red privada,
    # y ahí `tailscale serve` es https. Por casa, lo que diga la petición.
    if not _es_de_casa(request.headers.get("host"), _ip(request)):
        return "https"
    return request.url.scheme


def _puerta_de_dispositivo(request: Request):
    """Exige dispositivo dado de alta cuando se entra por un nombre de fuera.

    🔴 **Por el `Host` y no por la IP del cliente**, y no es un descuido. Con
    `tailscale serve` el proxy corre en Windows y se conecta al hub por
    `127.0.0.1`: mirando `request.client.host` **todo el tráfico remoto parece
    local**, así que esa comprobación daría una puerta que no cierra nada. El
    nombre por el que se ha entrado sí distingue, porque el nombre de la red
    privada no existe hasta que alguien lo pone en `acceso.yml`.

    🔴 **La exención de `SIN_PUERTA` es de sólo mirar.** La primera versión la
    daba por prefijo y para cualquier método, y eso incluía el POST que crea un
    código de alta: desde fuera se pedía un alta, se leía el código en la
    cabecera `Location` y se canjeaba acto seguido — el aparato se daba de alta
    a sí mismo y la puerta no cerraba nada (decisión 183).

    Lo que esto NO cubre, dicho en voz alta para que nadie lo dé por cubierto:
    un dispositivo que ya esté aprobado en la red privada puede pedir con `curl`
    y `Host: localhost` y pasar. La defensa ahí es el `tailnet lock` y la
    aprobación manual (decisión 158), no esta puerta. **La terminal tampoco se
    libra**: exige aparato e interruptor sólo cuando el `Host` es de fuera
    (decisión 178, que corrigió a la 173), así que un `Host: localhost` forjado
    también llega a ella. Ver `terminal_socket`.
    """
    if _es_de_casa(request.headers.get("host"), _ip(request)):
        return None
    if request.method in SOLO_MIRAN and request.url.path.startswith(SIN_PUERTA):
        return None
    dispositivo = acceso.reconocer(request.cookies.get(acceso.COOKIE))
    if dispositivo:
        acceso.marcar_uso(str(dispositivo.get("id")))
        return None
    if _es_un_agente(request):
        return None
    # «La máquina del hub» y no «la de casa»: puede ser una sin monitor a la que
    # sólo se llega por SSH desde la PC de trabajo, y ahí no hay QR que
    # escanear: el enlace se abre en el navegador de esa PC (C-0214).
    # 🔴 El comando va **entero y tal cual se escribe**. La primera versión decía
    # `hub-acceso alta "…"`, que no existe: no hay `[project.scripts]` en
    # `pyproject.toml` y el único `hub` del PATH es el CLI del asistente. Este es
    # el mensaje que se lee desde otro país, con el móvil fuera y sin poder
    # preguntar — mandar a un comando inventado deja sin salida justo ahí.
    return PlainTextResponse(
        "Este dispositivo no está dado de alta en el hub.\n\n"
        "En la PC del hub, abre la pantalla Acceso, pulsa «Generar el QR» y "
        "escanéalo con este aparato.\n\n"
        "Si esa máquina no tiene pantalla, en una terminal (o por SSH):\n\n"
        f"    cd {config.RAIZ_REPO}\n"
        "    uv run python -m hub.acceso alta \"Nombre del aparato\"\n\n"
        "Escanea el QR que imprime, o abre en este aparato el enlace que sale debajo. "
        "Si no hay nadie delante de esa máquina, quedan el escritorio remoto o SSH.\n",
        status_code=403,
    )

_AQUI = Path(__file__).parent


def _entorno(*delante: Path) -> Jinja2Templates:
    """Un entorno de plantillas: las de siempre, con `delante` por encima.

    Sin `delante` es el de toda la vida. Con una carpeta delante (C-0169), una
    plantilla que esté en ella gana a la del mismo nombre de `templates/`, y
    las demás se sirven tal cual: la interfaz nueva sólo trae su `base.html`,
    y las pantallas —que hacen `{% extends "base.html" %}`— la heredan sin
    tocarse. Esa base hereda a su vez de la de siempre por `@clasica/base.html`,
    que es como se nombra «la que hay debajo» sin que el cargador se devuelva
    a sí misma.
    """
    clasicas = _AQUI / "templates"
    if delante:
        cargador = jinja2.ChoiceLoader([
            jinja2.FileSystemLoader([*(str(c) for c in delante), str(clasicas)]),
            jinja2.PrefixLoader({"@clasica": jinja2.FileSystemLoader(str(clasicas))}),
        ])
        entorno = Jinja2Templates(env=jinja2.Environment(
            loader=cargador, autoescape=jinja2.select_autoescape()))
    else:
        entorno = Jinja2Templates(directory=str(clasicas))
    # Los dos formateadores viven en `consumo`, que es donde nacieron y el único
    # sitio que hoy los usa. Se registran aquí como globales de Jinja porque una
    # plantilla no importa módulos; si algún día los pide una segunda pantalla, se
    # mudan a su propio módulo y esta línea no cambia.
    entorno.env.globals["millones"] = _consumo_mod.millones
    entorno.env.globals["numero"] = _consumo_mod.numero
    entorno.env.globals["tamano"] = navegador.tamano
    # En qué sección y en qué pantalla se está: lo pregunta el marco nuevo.
    entorno.env.globals["seccion_de"] = navegacion.de_pantalla
    entorno.env.globals["pantalla_actual"] = navegacion.pantalla_actual
    # Los juegos de colores (decisión 498): la base nueva los pinta del
    # catálogo en vez de tenerlos escritos, y sin `interfaz` en el contexto
    # cae en el de fábrica. `Markup` porque van dentro de `<style>`: escapadas,
    # las comillas de `[data-colores="…"]` dejarían el selector roto.
    entorno.env.globals["colores_css"] = lambda: Markup(colores.css())
    entorno.env.globals["juegos_de_colores"] = colores.JUEGOS
    entorno.env.globals["colores_de_fabrica"] = colores.DE_FABRICA
    # Disponible en TODA plantilla sin pasarla por el contexto de cada vista: si
    # hubiera que acordarse de inyectarla, la vista que se olvide pinta el estado
    # mudo y nadie lo nota. El arnés de tests llama a la MISMA función sobre su
    # entorno, para no acabar probando plantillas distintas de las que se sirven.
    # Trae también el filtro `cuando` (`reloj.cuando`, C-0396): por eso se
    # registra allí y no aquí.
    insignias.registrar(entorno.env)
    return entorno


#: Un entorno por interfaz (C-0169). El de la nueva sólo existe donde están sus
#: plantillas; `interfaz.elegida` no la devuelve si no.
_PLANTILLAS: dict[str, Jinja2Templates] = {interfaz.CLASICA: _entorno()}
if interfaz.disponible():
    _PLANTILLAS[interfaz.NUEVA] = _entorno(interfaz.carpeta(interfaz.NUEVA))
#: El de siempre, con su nombre de siempre: lo usan el arnés de pruebas y quien
#: quiera leer una plantilla sin pasar por una petición.
plantillas = _PLANTILLAS[interfaz.CLASICA]


def _con_rail(datos: dict) -> dict:
    """Añade lo que necesita el raíl global a cualquier contexto de plantilla.

    Va por aquí y no por cada vista a propósito: el raíl sale en las siete
    pantallas, y si dependiera de que cada una se acordase de pasarlo, la que se
    olvidara se quedaría sin navegación y sin ningún error que lo dijera.
    """
    if "rail" in datos:
        return datos
    con = conexion()
    try:
        return {**datos, "rail": api.rail(con)}
    finally:
        con.close()


def _interfaz_de(request: Request) -> str:
    """Con qué interfaz se pinta esta petición: lo decide el aparato (C-0169),
    y sin su cookie, la de siempre. Los entornos se montan al arrancar: si las
    plantillas de la nueva llegan después, hasta el siguiente arranque se
    sigue sirviendo la de siempre."""
    elegida = interfaz.elegida(request.cookies)
    return elegida if elegida in _PLANTILLAS else interfaz.CLASICA


def _vista(request: Request, plantilla: str, datos: dict):
    datos = _con_rail(datos)
    # Va en el contexto para que la guía sepa qué botón ofrecer.
    elegida = _interfaz_de(request)
    estado = {"elegida": elegida,
              "disponible": interfaz.NUEVA in _PLANTILLAS and interfaz.disponible()}
    if elegida == interfaz.NUEVA:
        # Con qué colores (fase 1b; C-0561): sólo los usa la nueva, y el de
        # todo se lee del disco una vez por pantalla. La de siempre ni lo mira.
        de_todo = colores.elegido_global()
        del_aparato = interfaz.colores_del_aparato(request.cookies)
        estado.update(colores=del_aparato or de_todo, colores_global=de_todo,
                      colores_aparato=del_aparato, juegos=colores.JUEGOS)
    datos = {**datos, "interfaz": estado}
    # Pintar también cuesta (C-0310): sin su tramo, lo que tarda Jinja quedaba
    # en `Server-Timing` como un hueco sin nombre entre `total` y lo medido.
    with tiempos.tramo("pintar"):
        return _PLANTILLAS[elegida].TemplateResponse(request, plantilla, datos)


@app.post("/interfaz")
def interfaz_elegir(request: Request, cual: str = Form("", alias="interfaz"),
                    destino: str = Form("/")):
    """Enciende o apaga la interfaz nueva EN ESTE APARATO (C-0169).

    Es una cookie y nada más: no se guarda en la base ni en ningún archivo, y
    otro aparato no se entera. Volver a la de siempre la borra, que es dejarlo
    como viene de fábrica. Un valor que no está en la lista no se guarda.
    """
    if not interfaz.valida(cual):
        return _volver(destino, "No se conoce esa interfaz: no se ha cambiado nada.")
    if cual == interfaz.NUEVA and not (interfaz.disponible() and interfaz.NUEVA in _PLANTILLAS):
        return _volver(destino, "La interfaz nueva no está en esta instalación.")
    if cual == interfaz.CLASICA:
        respuesta = _volver(destino, "Has vuelto a la interfaz de siempre en este aparato.", fugaz=True)
        respuesta.delete_cookie(interfaz.COOKIE, path="/")
        return respuesta
    respuesta = _volver(destino, "Interfaz nueva encendida en este aparato. "
                                 "Se apaga en Ajustes → Guía.", fugaz=True)
    _cookie_de_aparato(request, respuesta, interfaz.COOKIE, cual)
    return respuesta


def _cookie_de_aparato(request: Request, respuesta, nombre: str, valor: str) -> None:
    """Deja en este aparato una elección de cómo se ve el hub (C-0169).

    Una sola forma de escribirlas, para que la interfaz y sus colores no
    acaben con atributos distintos.
    """
    respuesta.set_cookie(
        nombre, valor,
        max_age=interfaz.DIAS_DE_COOKIE * 24 * 3600,
        httponly=True,   # la página no la necesita: la lee el servidor al pintar
        samesite="lax",  # que no viaje en una petición nacida en otro sitio
        # Segura sólo si se entró por https, como la del alta: marcarla siempre
        # la tiraría al encenderla desde casa por http.
        secure=_esquema(request) == "https",
        path="/",
    )


@app.post("/interfaz/colores")
def interfaz_colores(request: Request, cual: str = Form("", alias="colores"),
                     alcance: str = Form("aparato"), destino: str = Form("/guia#interfaz")):
    """Elige el juego de colores (C-0169, fase 1b; C-0561).

    Dos alcances (decisión 498):
    - `aparato` (el de siempre): una cookie y nada más. `colores=hub` la borra,
      y el aparato vuelve a seguir al de todo.
    - `todo`: el de la instalación, que siguen el hub en cada aparato sin
      cookie y cada módulo en cada aparato que no eligió el suyo. Borra la
      cookie de éste: quien elige para todo quiere verlo aquí también.

    Un juego que no está en el catálogo, o un alcance que no se conoce, no se
    guarda.
    """
    if alcance not in ("aparato", "todo"):
        return _volver(destino, "No se conoce ese alcance: no se ha cambiado nada.")
    seguir = alcance == "aparato" and cual == "hub"
    if not (seguir or interfaz.colores_validos(cual)):
        return _volver(destino, "No se conocen esos colores: no se ha cambiado nada.")
    # Los colores son de la interfaz nueva: con la de siempre no pintan nada,
    # y decir «Colores de este aparato: Brasa» sería mentir.
    if interfaz.elegida(request.cookies) != interfaz.NUEVA or interfaz.NUEVA not in _PLANTILLAS:
        return _volver(destino, "Los colores se eligen con la interfaz nueva encendida en este aparato.")
    if alcance == "todo":
        try:
            colores.poner_global(cual)
        except OSError as exc:
            return _volver(destino, f"No se pudieron guardar los colores para todo: {exc}")
        respuesta = _volver(destino, f"Colores para todo el hub y sus módulos: {colores.JUEGOS[cual].nombre}.",
                            fugaz=True)
        respuesta.delete_cookie(interfaz.COOKIE_COLORES, path="/")
        return respuesta
    if seguir:
        nombre = colores.JUEGOS[colores.elegido_global()].nombre
        respuesta = _volver(destino, f"Este aparato vuelve a los colores de todo el hub: {nombre}.", fugaz=True)
        respuesta.delete_cookie(interfaz.COOKIE_COLORES, path="/")
        return respuesta
    respuesta = _volver(destino, f"Colores de este aparato: {colores.JUEGOS[cual].nombre}.", fugaz=True)
    _cookie_de_aparato(request, respuesta, interfaz.COOKIE_COLORES, cual)
    return respuesta


class _EstaticosSinCache(StaticFiles):
    """Estáticos que SIEMPRE se revalidan.

    Por defecto FastAPI manda `ETag` y `Last-Modified` pero no `Cache-Control`, y
    sin él el navegador aplica caché heurística: puede reutilizar el archivo sin
    preguntar. El síntoma es de los que cuestan una tarde — un arreglo en el JS
    no llega, la pantalla se comporta como la versión de antes, y el servidor
    tiene el archivo nuevo. Pasó el 2026-08-30 con el cierre de los menús: aquí
    funcionaba y en su navegador no.

    `no-cache` no significa «no guardes»: significa «revalida antes de usar». Con
    el ETag que ya se manda, la respuesta habitual es un 304 vacío. En una
    herramienta local eso no se nota, y a cambio el código que se sirve es
    siempre el que hay en disco.
    """

    async def get_response(self, path: str, scope):
        respuesta = await super().get_response(path, scope)
        # La fuente sí se guarda (C-0167): no cambia nunca —si cambiara,
        # cambiaría de nombre— y revalidarla en cada página era una ida y
        # vuelta antes de poder pintar el texto con ella. Por la red privada,
        # el teléfono pintaba con la de reserva y el texto saltaba al llegar.
        if path.endswith(".woff2"):
            respuesta.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            respuesta.headers["Cache-Control"] = "no-cache, must-revalidate"
        return respuesta


app.mount("/static", _EstaticosSinCache(directory=str(_AQUI / "static")), name="static")

# Lo que sólo tiene el hub de quien lo mantiene (decisión 477): en el producto,
# nada. Pasa por la misma puerta y el mismo `Origin` que lo demás. Sus rutas
# pintan y vuelven como las de aquí: `vista` y `volver` son su puerta (las
# privadas siguen siendo de este módulo; `test_puertas`).
for _rutas_especiales in extensiones.cargar().rutas:
    app.include_router(_rutas_especiales)


def conexion():
    # 🔴 `asegurar_home()` hace `mkdir` y estaba FUERA de toda guarda: con
    # `HUB_HOME` inexistente y su padre de sólo lectura —disco lleno, o un
    # primer arranque en un sitio donde no se puede escribir— las siete
    # pantallas daban 500 desnudo. Es literalmente el caso que `BaseIlegible`
    # dice cubrir, escapándose una línea antes de llegar a ella.
    try:
        config.asegurar_home()
    except OSError as exc:
        raise db.BaseIlegible(db.porque_no_abre(config.DB_PATH, exc)) from exc
    return db.abrir()


def _volver(destino: str = "/", aviso: str | None = None,
            fugaz: bool = False, hecho: bool = False) -> RedirectResponse:
    """Redirige, y si algo falló lo dice en la página de destino.

    🔴 Un `except: pass` alrededor de tmux esconde fallos que se manifiestan
    como bugs de UI (regla dura 21): «Lanzar» no abría nada en una máquina
    recién instalada y nadie lo supo hasta que otra persona lo probó. Lo que
    falla se dice en voz alta, en la pantalla a la que se vuelve.

    `fugaz` es para lo que salió bien («Encolada», «Detenida»): se lee una vez
    y se va solo, porque *«que siempre esté ahí no aporta nada»*. Un fallo no
    es fugaz nunca: se queda hasta que se cierra a mano.

    `hecho` es el caso de en medio: lo pedido se hizo, pero hay algo que
    decir y no se va solo («Apuntada, pero el adjunto no entró»). Con él, la
    página que no recarga (C-0167) sabe que puede vaciar el formulario: si lo
    dejara lleno, volver a pulsar lo haría dos veces.
    """
    # 🔴 Varias rutas reciben `destino` del formulario (`/slot/{id}/estado`,
    # `/oculto/mostrar`…): sólo se vuelve a un camino de este hub. `//otro` y
    # `/\otro` son otro sitio para el navegador aunque empiecen por `/`. Hoy no
    # se explota porque los POST exigen `Origin`, pero esto no puede depender
    # de aquello (C-0177).
    if not destino.startswith("/") or destino.startswith(("//", "/\\")):
        destino = "/"
    if aviso:
        separador = "&" if "?" in destino else "?"
        fragmento = ""
        if "#" in destino:
            destino, fragmento = destino.split("#", 1)
            fragmento = "#" + fragmento
        destino = (f"{destino}{separador}aviso={quote(aviso)}{'&fugaz=1' if fugaz else ''}"
                   f"{'&hecho=1' if hecho and not fugaz else ''}{fragmento}")
    return RedirectResponse(destino, status_code=303)


def vista(request: Request, plantilla: str, datos: dict):
    """`_vista` para las rutas de `extensiones` (decisión 477)."""
    return _vista(request, plantilla, datos)


def volver(destino: str = "/", aviso: str | None = None, fugaz: bool = False) -> RedirectResponse:
    """`_volver` para las rutas de `extensiones` (decisión 477)."""
    return _volver(destino, aviso, fugaz=fugaz)


@app.exception_handler(registry.YamlInvalido)
def _registro_invalido(request: Request, exc: Exception):
    """El registro está mal escrito: decir dónde, no dar un 500.

    `projects.yml` se edita a mano a propósito (decisión 7), así que
    equivocarse escribiéndolo es lo normal. Antes eso salía como `Internal
    Server Error` en las tres acciones que releen el archivo mientras las demás
    pantallas seguían enseñando datos viejos: ni te decía qué línea, ni que el
    problema fuera del archivo.
    """
    # 🔴 A `/api/…` se le contesta JSON, no una página.
    #
    # Devolver HTML aquí dejaba mudo al panel del asistente: su JavaScript hace
    # `r.json()`, se encontraba una página, y el error se perdía por el camino.
    # El hub SABÍA exactamente qué pasaba —«la clave conexiones está dos veces,
    # línea 282»— y esa frase no llegaba a ninguna pantalla. Hubo que ir a la
    # terminal a leer la conversación para enterarse de que el hub estaba roto.
    if request.url.path.startswith("/api/"):
        return JSONResponse(
            {"ok": False, "error": str(exc),
             "archivo": str(config.projects_yml())},
            status_code=422,
        )
    cuerpo = (
        "<!doctype html><meta charset=utf-8><title>Hub — registro inválido</title>"
        "<body style='font:14px/1.6 system-ui;max-width:70ch;margin:8vh auto;padding:0 5vw'>"
        "<h1 style='font-size:20px'>El registro no se puede leer</h1>"
        f"<pre style='white-space:pre-wrap'>{html.escape(str(exc))}</pre>"
        f"<p>Está en <code>{html.escape(str(config.projects_yml()))}</code>. Arréglalo con "
        "un editor y recarga: el hub no lo toca por su cuenta.</p></body>"
    )
    return HTMLResponse(cuerpo, status_code=422)


@app.exception_handler(acceso.AccesoInvalido)
def _acceso_invalido(request: Request, exc: Exception):
    """`acceso.yml` mal escrito en una acción que lo reescribe (dar de alta,
    quitar un aparato): de vuelta a Acceso, que dice qué está mal y ofrece
    arreglarlo (C-0504). No un 500: la persona no ha roto el hub, ha escrito
    mal un archivo. A `/api/…`, JSON, como `_registro_invalido`."""
    if request.url.path.startswith("/api/"):
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=422)
    return _volver("/acceso", "No se hizo: el archivo de acceso está mal escrito. "
                              "Abajo dice qué le pasa y cómo arreglarlo.")


class _CuerpoNoEsObjeto(Exception):
    """El cuerpo de una ruta JSON no es un objeto. No hereda de `ValueError`:
    los `except ValueError` de las rutas lo convertirían en otro mensaje."""


async def _objeto_json(request: Request) -> dict:
    """El cuerpo de una ruta JSON, que tiene que ser un objeto (`{"campo": …}`).

    Las rutas hacen `cuerpo.get(…)`, y con `[]`, `"texto"` o algo que no es
    JSON el hub contestaba 500 —«me he roto»— cuando quien se equivocó fue la
    llamada (C-0174). Excepción y no valor de vuelta para que cada ruta siga
    leyendo su cuerpo en una línea.
    """
    try:
        datos = await request.json()
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        raise _CuerpoNoEsObjeto
    return datos


@app.exception_handler(StarletteHTTPException)
async def _no_existe(request: Request, exc: StarletteHTTPException):
    """Una dirección que no lleva a nada, dicha en una página del hub (C-0300).

    Sólo un 404 pedido por el navegador como página: la API sigue contestando
    su JSON (lo leen scripts y el asistente) y un estático que falta sigue
    siendo un 404 a secas. Si el detalle lo escribió una ruta del hub —«Ese
    encargo no existe»— se enseña; el genérico de FastAPI, en inglés, no.
    Si pintar la página con su raíl falla (la base, por ejemplo), cae a lo de
    siempre: un 404 no puede convertirse en un 500.
    """
    ruta = request.url.path
    # 🔴 Tampoco bajo lo que la puerta deja pasar sin aparato (`SIN_PUERTA`,
    # decisión 183): `/acceso/alta/x/y` no casa con nada y pintaba esta página,
    # con su raíl y sus cifras, a un aparato sin alta. Quien no ha entrado sólo
    # recibe el 404 desnudo; la lista se sigue, por si crece.
    if (exc.status_code != 404 or ruta.startswith(("/api/", *SIN_PUERTA))
            or "text/html" not in request.headers.get("accept", "")):
        return await http_exception_handler(request, exc)
    motivo = exc.detail if isinstance(exc.detail, str) and exc.detail != "Not Found" else ""
    try:
        respuesta = await run_in_threadpool(_vista, request, "no_existe.html", {
            "titulo": "No existe", "seccion": "", "ruta": ruta, "motivo": motivo})
    except Exception as fallo:  # noqa: BLE001 — en voz alta y con el 404 de siempre
        print(f"[web] no se pudo pintar la página de «no existe»: {fallo}", flush=True)
        return await http_exception_handler(request, exc)
    respuesta.status_code = 404
    return respuesta


@app.exception_handler(_CuerpoNoEsObjeto)
def _cuerpo_no_es_objeto(request: Request, exc: Exception):
    return JSONResponse({"ok": False, "error": 'el cuerpo tiene que ser un objeto JSON: {"campo": valor}'},
                        status_code=400)


@app.exception_handler(db.BaseIlegible)
@app.exception_handler(sqlite3.DatabaseError)
def _indice_ilegible(request: Request, exc: Exception):
    """Cuando el índice no se puede leer, decirlo. No un 500 desnudo.

    Las siete pantallas leen la base, así que una `hub.db` corrupta las tumbaba
    todas a `Internal Server Error` — la pantalla que menos ayuda de todas las
    posibles, porque el remedio (renombrar un archivo) no se deduce de ahí.

    Se sirve 503 y no 500: el hub no está roto, está sin índice, y eso se
    arregla. El texto trae la orden exacta y la advertencia de que con la base
    se van las notas y los slots.
    """
    detalle = str(exc) if isinstance(exc, db.BaseIlegible) else db.porque_no_abre(
        config.DB_PATH, exc
    )
    cuerpo = (
        "<!doctype html><meta charset=utf-8><title>Hub — índice ilegible</title>"
        "<body style='font:14px/1.6 system-ui;max-width:70ch;margin:8vh auto;padding:0 5vw'>"
        "<h1 style='font-size:20px'>El índice del hub no se puede leer</h1>"
        f"<pre style='white-space:pre-wrap'>{html.escape(detalle)}</pre>"
        "<p>El registro (<code>projects.yml</code>) no está afectado: la base es "
        "sólo el índice.</p></body>"
    )
    return HTMLResponse(cuerpo, status_code=503)


@app.exception_handler(Exception)
async def _fallo_del_hub(request: Request, exc: Exception):
    """Lo que no esperaba ninguna ruta: una página propia y un informe (C-0509 y C-0510, decisión 479).

    Antes salía `Internal Server Error`, en inglés y sin salida: quien usa el
    hub no sabía si era culpa suya ni qué hacer, y quien lo mantiene no se
    enteraba. Ahora se apunta un informe sin datos de la persona (la clase de
    la excepción y los marcos de `src/hub/`, nunca el mensaje: decisión 475),
    y se le dice en llano qué pasó y dónde verlo. Starlette vuelve a lanzar la
    excepción después, así que el registro de `hub-web` la sigue teniendo
    entera. A `/api/…` y a quien no pide una página, JSON.
    """
    ruta = request.url.path
    informe = await run_in_threadpool(informes.apuntar, "web",
                                      de="api" if ruta.startswith("/api/") else "pantalla", exc=exc)
    texto = "El hub falló al hacer esto. No es algo que hicieras mal."
    if ruta.startswith(("/api/", *SIN_PUERTA)) or "text/html" not in request.headers.get("accept", ""):
        return JSONResponse({"ok": False, "error": texto, "informe": bool(informe)}, status_code=500)
    try:
        respuesta = await run_in_threadpool(_vista, request, "fallo.html", {
            "titulo": "Algo falló", "seccion": "", "informe": informe})
    except Exception as fallo:  # noqa: BLE001 — pintar con el raíl puede ser lo que falla
        print(f"[web] no se pudo pintar la página de fallo: {type(fallo).__name__}: {fallo}", flush=True)
        return HTMLResponse(
            "<!doctype html><meta charset=utf-8><title>Hub — algo falló</title>"
            "<body style='font:14px/1.6 system-ui;max-width:70ch;margin:8vh auto;padding:0 5vw'>"
            f"<h1 style='font-size:20px'>Algo falló</h1><p>{texto}</p>"
            + ("<p>Se ha apuntado un informe del fallo, sin datos tuyos. Lo ves, y lo mandas si "
               "quieres, en <a href='/guia#informes-fallos'>Guía → Informes de fallos</a>.</p>"
               if informe else "") + "<p><a href='/'>Volver al panorama</a></p></body>",
            status_code=500)
    respuesta.status_code = 500
    return respuesta


# ─────────────────────────── vistas ───────────────────────────


@app.get("/")
def inicio(request: Request, muestra: int | None = None):
    con = conexion()
    try:
        datos = api.resumen(con, muestra)
        # Cuántos DECLARA el registro, que no es cuántos hay indexados.
        declarados = api.proyectos_declarados()
        return _vista(
            request, "index.html",
            {"r": datos, "declarados": declarados,
             "titulo": "Hub", "seccion": "panorama"},
        )
    finally:
        con.close()


@app.get("/proyecto/{proyecto_id}")
def proyecto(request: Request, proyecto_id: str, archivados: int = 0):
    con = conexion()
    try:
        p = api.obtener_proyecto(con, proyecto_id)
        if not p:
            # Un enlace viejo llevaba al panorama sin decir por qué (C-0300).
            return _volver("/", f"No hay ningún proyecto «{proyecto_id[:80]}»: puede que se "
                                "haya quitado del registro o cambiado de nombre.")
        abiertos = [
            x for x in api.paneles_abiertos(con) if x["proyecto_id"] == proyecto_id
        ]
        slots_vistos = api.slots_de(con, proyecto_id, bool(archivados))
        return _vista(
            request,
            "proyecto.html",
            {
                "p": p,
                "slots": slots_vistos,
                # Lo que dice la confirmación de «Archivar»: que lo abierto se
                # queda como está (regla dura 3), con sus cifras.
                "slots_activos": sum(1 for s in slots_vistos if s["status"] == "activo"),
                "ventanas_abiertas": len({(x["session"], x["window_idx"]) for x in abiertos}),
                "paneles": abiertos,
                "archivados": bool(archivados),
                "estado": api.estado_de(con, proyecto_id),
                "capa": api.capa_base(con, proyecto_id),
                "repos": api.repos_de(con, proyecto_id),
                "servicios": api.servicios(con, proyecto_id),
                "consumo": api.consumo(con, proyecto_id),
                "titulo": p["nombre"],
                "seccion": "panorama",
                "proyecto_actual": proyecto_id,
                # Aflojar el guardrail sólo se ofrece desde la PC (C-0588, decisión 515).
                "desde_casa": _desde_casa(request),
                "niveles_guardrail": list(_HOLGURA),
            },
        )
    finally:
        con.close()


@app.post("/proyecto/{proyecto_id}/estado")
def proyecto_estado(proyecto_id: str, accion: str = Form("")):
    """Archivar o desarchivar un proyecto: el botón del dueño en su pantalla (C-0567).

    Sólo cambia su `status:` en `projects.yml` (`registry.poner_estado`) y
    reindexa. No quita la entrada —su guardrail y su confín siguen valiendo— y
    no toca sus slots ni sus ventanas (regla dura 3). Lo tiene sólo esta ruta:
    ni el secretario, ni el orquestador, ni el MCP.
    """
    destino = f"/proyecto/{quote(proyecto_id, safe='')}"
    estados = {"archivar": "archivado", "desarchivar": "activo"}
    if accion not in estados:
        return _volver(destino, "No se conoce esa acción: no se ha cambiado nada.")
    try:
        registry.poner_estado(proyecto_id, estados[accion])
    except registry.YamlInvalido as exc:
        return _volver(destino, f"No se ha cambiado nada. {exc}")
    con = conexion()
    try:
        registry.sincronizar(con, registry.cargar())
    except registry.YamlInvalido as exc:
        return _volver(destino, f"Cambiado en projects.yml, pero no se pudo reindexar: {exc}")
    finally:
        con.close()
    if accion == "archivar":
        return _volver(destino, "Archivado: ya no sale en el panorama ni en el raíl. "
                                "Sus slots y ventanas siguen como estaban.", fugaz=True)
    return _volver(destino, "Desarchivado: vuelve a salir en el panorama.", fugaz=True)


#: Cuánto deja hacer cada guardrail al hub sin el dueño delante: subir es aflojar.
#: Sale del `Literal` (de más suelto a más estricto) para que la pantalla, que
#: lo recibe como `niveles_guardrail`, y esta ruta no discrepen nunca.
_HOLGURA = {n: i for i, n in enumerate(reversed(get_args(Guardrail)))}


@app.post("/proyecto/{proyecto_id}/guardrail")
def proyecto_guardrail(request: Request, proyecto_id: str, nivel: str = Form(""),
                       de: str = Form(""), seguro: str = Form("")):
    """Cambiar el guardrail de un proyecto: el botón del dueño en su pantalla (C-0588, decisión 515).

    Sólo cambia su línea `guardrail:` en `projects.yml`
    (`registry.poner_guardrail`), y sólo si sigue siendo `de`, el nivel que él
    vio al pulsar. Aflojar se hace desde la PC del hub y nunca desde un aparato
    de fuera, aunque esté dado de alta: es el caso del teléfono perdido (160),
    con el mismo criterio que el gestor de archivos (489). Apretar, desde donde
    sea. Pasar a `auto` lleva dos confirmaciones, y la segunda llega como
    `seguro=auto`: sin ella no se cambia nada. Reindexa en el acto porque el
    orquestador lee el índice, no el YAML.
    """
    destino = f"/proyecto/{quote(proyecto_id, safe='')}"
    if nivel not in _HOLGURA or de not in _HOLGURA:
        return _volver(destino, "No se conoce ese guardrail: no se ha cambiado nada.")
    nombre = insignias.nombre_nivel
    if nivel == de:
        return _volver(destino, f"Ya es «{nombre(nivel)}»: no se ha cambiado nada.", fugaz=True)
    if _HOLGURA[nivel] > _HOLGURA[de] and not _desde_casa(request):
        return _volver(destino, f"No se ha cambiado nada: pasar de «{nombre(de)}» a «{nombre(nivel)}» deja "
                                "hacer más al hub, y eso sólo se hace desde la PC del hub. "
                                "Desde aquí sólo se puede apretar.")
    if nivel == "auto" and seguro != "auto":
        return _volver(destino, f"No se ha cambiado nada: pasar a «{nombre('auto')}» pide las dos "
                                "confirmaciones.")
    try:
        registry.poner_guardrail(proyecto_id, nivel, de)
    except registry.YamlInvalido as exc:
        return _volver(destino, f"No se ha cambiado nada. {exc}")
    # Una línea en el journal de hub-web: quién lo aflojó y desde dónde es lo
    # que se quiere saber el día que algo actuó donde no debía.
    print(f"guardrail: «{proyecto_id}» de {de} a {nivel}, desde {_aparato(request)}",
          file=sys.stderr, flush=True)
    con = conexion()
    try:
        registry.sincronizar(con, registry.cargar())
    except Exception as exc:  # noqa: BLE001 - lo escrito ya está escrito: se dice, no se calla
        return _volver(destino, f"Cambiado a «{nombre(nivel)}» en projects.yml, pero no se pudo "
                                f"reindexar: el orquestador sigue viendo «{nombre(de)}» hasta que "
                                f"se reindexe. {exc}")
    finally:
        con.close()
    return _volver(destino, f"Guardrail cambiado: de «{nombre(de)}» a «{nombre(nivel)}».",
                   fugaz=True)


# ───────────────────────── respaldo, servicios, conexiones ─────────────────────────


# ── La puerta, por dentro ────────────────────────────────────────────────────

def _enlace_de_alta(request: Request, codigo: str, puerto: int | None = None) -> str | None:
    """A dónde tiene que llevar el QR: al nombre por el que ese aparato va a
    entrar, que casi nunca es el nombre por el que se está mirando la pantalla.

    🔴 El caso normal es dar de alta el móvil **desde casa**, mirando el hub en
    `http://127.0.0.1:8787`. Armar el enlace con el nombre de la petición pintaba
    entonces un QR a `127.0.0.1`: perfectamente válido, ilegible en la práctica, y
    sin ningún error — el móvil escanea, no carga, y no hay nada que mirar. Se usa
    el primer nombre de la red privada, igual que hace el CLI del alta
    (decisión 185, `acceso.destino_de_alta`). Desde casa y sin ninguno, None:
    no se pinta QR (C-0504). Antes se caía al nombre de la petición y salía
    justo el QR a `127.0.0.1` que no abre ningún móvil. Desde un aparato que
    ya entró, el nombre por el que entró, que para dar de alta otro es el
    correcto.
    """
    base = _direccion_de_fuera(request, puerto)
    return f"{base}/acceso/alta/{codigo}" if base else None


def _direccion_de_fuera(request: Request, puerto: int | None = None) -> str | None:
    """El hub visto desde otra máquina, sin ruta: para el QR de un aparato y
    para el agente de Reuniones de otro Windows (decisión 545)."""
    anfitrion = request.headers.get("host") or ""
    de_casa = _es_de_casa(anfitrion, _ip(request))
    destino = acceso.destino_de_alta(anfitrion, de_casa, puerto)
    return f"{'https' if de_casa else _esquema(request)}://{destino}" if destino else None


@app.get("/acceso")
def vista_acceso(request: Request, codigo: str | None = None):
    """Quién puede entrar y por dónde.

    El `codigo` en la URL es el alta recién creada: se pasa por la URL y no por
    sesión para que recargar la página siga enseñando el mismo QR en vez de
    generar otro y dejar el primero colgando.
    """
    de_casa = _es_de_casa(request.headers.get("host"), _ip(request))
    datos = api.acceso(codigo, de_casa=de_casa)
    enlace = qr = None
    if datos["pendiente"]:
        enlace = _enlace_de_alta(request, codigo, (datos["red"] or {}).get("puerto"))
        qr = acceso.qr_svg(enlace) if enlace else None
    return _vista(request, "acceso.html", {
        **datos, "qr": qr, "enlace": enlace, "de_casa": de_casa,
        "titulo": "Acceso", "seccion": "acceso",
    })


@app.get("/api/acceso/terminal")
def api_estado_terminal(request: Request):
    """Por qué NO conectó la terminal. Lo necesita `/trabajo`, no `/acceso`.

    🔴 Existe por una mentira medida el 2026-09-16, con el hub ya en su móvil: el
    WebSocket se rechaza con 403 **antes del `accept()`** —que es exactamente lo
    que la decisión 163 pide— pero el navegador no puede leer el estado de un
    apretón de manos fallido: le llega un cierre 1006 y nada más. La pantalla
    decía «desconectado · reintento en 8 s», que se lee como «se cayó la red».

    Estando fuera, eso son horas buscando un fallo que no existe. La respuesta
    verdadera —«esto está cerrado a propósito y se abre aquí»— el hub la sabe y
    sólo le faltaba dónde decirla.
    """
    return {
        "de_casa": _es_de_casa(request.headers.get("host"), _ip(request)),
        "remota_abierta": acceso.terminal_remota(),
    }


@app.post("/acceso/alta")
def crear_alta(request: Request, nombre: str = Form(...)):
    # Sin a dónde apuntar no se crea un código que ningún QR podría llevar.
    if _enlace_de_alta(request, "x") is None:
        return _volver("/acceso", "Antes de generar el QR falta el nombre de esta máquina "
                                  "en la red privada: abajo, «Usar este nombre».")
    return RedirectResponse(f"/acceso?codigo={quote(acceso.alta_pendiente(nombre))}",
                            status_code=303)


def _solo_desde_casa(request: Request):
    """🔴 Añadir un nombre agranda la puerta, y reescribir el archivo cambia
    quién entra: eso se hace delante de la máquina, nunca desde un aparato de
    fuera, aunque esté dado de alta (C-0504). El `Origin` ya lo miró la puerta."""
    if _es_de_casa(request.headers.get("host"), _ip(request)):
        return None
    return PlainTextResponse("Esto sólo se hace desde la PC del hub, en la pantalla Acceso.\n",
                             status_code=403)


@app.post("/acceso/nombre")
def acceso_poner_nombre(request: Request, nombre: str = Form("")):
    """«Usar este nombre»: el de esta máquina en la red privada, a `hosts`."""
    if (fuera := _solo_desde_casa(request)) is not None:
        return fuera
    try:
        guardado = acceso.poner_nombre(nombre)
    except acceso.AccesoInvalido as exc:
        return _volver("/acceso", f"No se guardó: {exc}")
    return _volver("/acceso", f"Guardado: se entra desde fuera por «{guardado}». "
                              "Ya puedes generar el QR.", hecho=True)


@app.post("/acceso/arreglar")
def acceso_arreglar(request: Request, huella: str = Form("")):
    """Reescribe bien un `acceso.yml` mal escrito, si sigue siendo el que se enseñó."""
    if (fuera := _solo_desde_casa(request)) is not None:
        return fuera
    try:
        copia = acceso.arreglar(huella)
    except acceso.AccesoInvalido as exc:
        return _volver("/acceso", f"No se arregló: {exc}")
    return _volver("/acceso", f"Arreglado. El anterior quedó guardado como {copia.name}, "
                              "al lado.", hecho=True)


@app.post("/acceso/preparar")
def acceso_preparar(request: Request):
    """La ventana con Claude y el encargo de la red privada, sin Enter (C-0504)."""
    if (fuera := _solo_desde_casa(request)) is not None:
        return fuera
    try:
        hecho = acceso.preparar_red()
    except (ValueError, RuntimeError, tmux.TmuxNoDisponible) as exc:
        return _volver("/acceso", f"No se abrió la ventana: {exc}")
    destino = f"/trabajo?session={quote(hecho['session'])}"
    if hecho["ventana"] is not None:
        destino += f"&ventana={hecho['ventana']}"
    return _volver(destino)


@app.get("/acceso/alta/{codigo}")
def canjear_alta(request: Request, codigo: str):
    """El aparato escanea el QR y aterriza aquí. Una sola vez.

    🔴 Esta ruta está en `SIN_PUERTA` —tiene que estarlo, es por donde se entra
    la primera vez— así que es la única que un aparato sin dar de alta puede
    tocar. Lo que la protege es que el código es de un solo uso, caduca en
    `acceso.MINUTOS_DE_ALTA` y son 128 bits: probar códigos no lleva a ningún sitio.
    """
    testigo = acceso.canjear(codigo)
    if not testigo:
        return PlainTextResponse(
            "Este código ya no vale: o se usó, o caducó, o nunca existió.\n\n"
            "Genera otro desde la pantalla de Acceso del hub.\n",
            status_code=410,
        )
    respuesta = RedirectResponse("/", status_code=303)
    respuesta.set_cookie(
        acceso.COOKIE, testigo,
        max_age=acceso.DIAS_DE_COOKIE * 24 * 3600,
        httponly=True,   # que el JS de la página no pueda leerla
        samesite="lax",  # que no viaje en una petición nacida en otro sitio
        # 🔴 Segura sólo si se entró por https, nunca «siempre». Marcarla
        # siempre haría que el navegador la tirara al darse de alta desde casa
        # por `http://127.0.0.1:8787`, y el aparato quedaría dado de alta en el
        # archivo y fuera del hub — un fallo mudo justo donde no hay reintento.
        secure=_esquema(request) == "https",
        path="/",
    )
    return respuesta


def _solo_esta_maquina(request: Request) -> JSONResponse | None:
    """La puerta de lo que sólo pregunta otro programa de esta máquina (el
    Puente KVM, los programas aparte): el nombre de casa y la conexión de
    loopback (`_es_de_casa`), y **sin `Origin`**, porque no lo pide un
    navegador. Una página abierta en el navegador de casa sí pasaría
    `_es_de_casa`, pero no puede quitar su `Origin` (decisiones 472 y 494).
    Un GET de navegador sin `Origin` —un `<img>` de cualquier web— sí lleva
    `Sec-Fetch-Site`, que un programa no manda: también fuera, para que esa
    página no pueda ni saber si una foto existe. None si pasa; si no, el 403."""
    if (not _es_de_casa(request.headers.get("host"), _ip(request)) or request.headers.get("origin")
            or request.headers.get("sec-fetch-site")):
        return JSONResponse({"detail": "esto sólo se pregunta desde esta máquina"}, status_code=403)
    return None


@app.get("/api/acceso/aparato")
def api_acceso_aparato(request: Request):
    """La puerta de lectura del hub para el Puente KVM (C-0512, decisión 472).

    Su `/movil` —la pantalla del Mac en el teléfono, en su propio puerto— deja
    entrar sólo a un aparato dado de alta aquí. La cookie de alta le llega,
    porque una cookie no distingue puertos (medido), pero quién está dado de
    alta lo sabe el hub: el puente pregunta con el testigo y el nombre por el
    que llegó el teléfono, y aquí se contesta sí o no y el nombre del aparato.
    Ni el testigo ni su hash salen de aquí, y no hay segunda alta de aparatos.

    `terminal` es si la terminal remota está abierta (163), y sólo va con un
    aparato reconocido: el puente completo desde fuera tiene una terminal con
    Claude, y la rige el mismo interruptor que la del hub (decisión 522). Sin
    la clave, quien pregunta la da por cerrada.

    🔴 **Sólo desde esta máquina**, con el criterio de la terminal: el nombre
    de casa y la conexión de loopback, y sin `Origin` (no la pide un
    navegador). Desde fuera serviría para probar testigos."""
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    de_fuera = acceso.nombre_de_fuera(request.headers.get("x-hub-host")) is not None
    dispositivo = acceso.reconocer(request.headers.get("x-hub-dispositivo")) if de_fuera else None
    if dispositivo:
        acceso.marcar_uso(str(dispositivo.get("id")))
    if not dispositivo:
        return {"host": de_fuera, "aparato": None}
    return {"host": de_fuera, "terminal": acceso.terminal_remota(),
            "aparato": {"id": str(dispositivo.get("id")), "nombre": str(dispositivo.get("nombre") or "")}}


@app.post("/acceso/revocar")
def revocar_dispositivo(dispositivo_id: str = Form(...)):
    acceso.revocar(dispositivo_id)
    return RedirectResponse("/acceso", status_code=303)


#: Desde qué pantallas se abre o se cierra la terminal remota, y por tanto a
#: cuáles se vuelve. Cerrada: un destino del formulario sin comprobar mandaría
#: a cualquier sitio justo después de abrir una shell.
VUELVEN_DE_LA_TERMINAL = ("/acceso", "/puente")


@app.post("/acceso/terminal")
def interruptor_terminal(abrir: int = Form(...), volver: str = Form("/acceso")):
    abierta = acceso.abrir_terminal_remota(bool(abrir))
    if volver not in VUELVEN_DE_LA_TERMINAL or volver == "/acceso":
        return RedirectResponse("/acceso", status_code=303)
    return _volver(volver, "La terminal desde fuera está "
                           f"{'abierta hasta que se reinicie el hub' if abierta else 'cerrada'}.", fugaz=True)


@app.get("/tablero")
def tablero(request: Request):
    """La bandeja de ideas: soltarlas sin interrumpir, verlas esperar (decisión 342)."""
    con = conexion()
    try:
        return _vista(request, "tablero.html",
                      {"t": api.tablero(con), "titulo": "Tablero", "seccion": "tablero"})
    finally:
        con.close()


async def _adjuntar_subidos(con, idea_id: int, formulario) -> list[str]:
    """Los archivos del formulario, a la idea. Devuelve los que no entraron y por qué."""
    fallos = []
    hueco = ideas.MAX_ADJUNTOS - len(ideas.adjuntos(idea_id))
    for archivo in formulario.getlist("archivos"):
        if not getattr(archivo, "filename", None):
            continue  # el campo vacío llega como una parte sin nombre
        # Antes de leerlo a memoria: lo que no va a entrar no se lee.
        if hueco <= 0:
            fallos.append(f"{archivo.filename}: una idea lleva hasta {ideas.MAX_ADJUNTOS} adjuntos")
            continue
        if (archivo.size or 0) > intercambio.LIMITE:
            fallos.append(f"{archivo.filename}: {_pasa_del_limite()}")
            continue
        hueco -= 1
        nombre = archivo.filename
        if nombre.lower() in ("image.png", "blob"):
            nombre = intercambio.nombre_de_pegado(nombre)
        try:
            ideas.adjuntar(con, idea_id, nombre, await archivo.read(intercambio.LIMITE + 1))
        except ValueError as exc:
            fallos.append(f"{archivo.filename}: {exc}")
    return fallos


@app.post("/tablero/idea")
async def tablero_apuntar(request: Request):
    """Texto, detalle (escrito o dictado) y adjuntos, de una vez (C-0149)."""
    formulario = await request.form()
    con = conexion()
    try:
        idea_id = ideas.apuntar(con, formulario.get("texto", ""), formulario.get("detalle", ""),
                                formulario.get("proyecto") or None, origen="web")
        con.commit()
        fallos = await _adjuntar_subidos(con, idea_id, formulario)
    except ValueError as exc:
        return _volver("/tablero", str(exc))
    finally:
        con.close()
    if fallos:
        return _volver("/tablero", f"Apuntada, pero no entró: {'; '.join(fallos)}", hecho=True)
    return _volver("/tablero", "Apuntada", fugaz=True)


@app.post("/tablero/idea/{idea_id}/adjuntar")
async def tablero_adjuntar(request: Request, idea_id: int):
    formulario = await request.form()
    con = conexion()
    try:
        fallos = await _adjuntar_subidos(con, idea_id, formulario)
    finally:
        con.close()
    if fallos:
        return _volver("/tablero", "No entró: " + "; ".join(fallos))
    return _volver("/tablero", "Adjuntado", fugaz=True)


@app.post("/tablero/idea/{idea_id}/descartar")
async def tablero_descartar(request: Request, idea_id: int):
    """Descartar es del dueño, con su motivo; borrar no se expone (decisión 69)."""
    formulario = await request.form()
    con = conexion()
    try:
        ideas.descartar(con, idea_id, formulario.get("motivo", ""))
        con.commit()
    except ValueError as exc:
        return _volver("/tablero", str(exc))
    finally:
        con.close()
    return _volver("/tablero", "Descartada", fugaz=True)


@app.post("/tablero/idea/{idea_id}/trabajar")
async def tablero_trabajar(idea_id: int, request: Request):
    """«Trabajarla»: la encarga al orquestador en la sesión del Tablero. Pulsar
    es el sí del dueño, también para entrar en el proyecto (regla 7, 279).
    Con `crear_copia`, antes crea la copia de trabajo del proyecto: es el
    botón que lo dice, con su diálogo (D1 de C-0151)."""
    from . import ideas, orquestador

    formulario = await request.form()
    con = conexion()
    try:
        if formulario.get("crear_copia"):
            idea = ideas.ver(con, idea_id)
            if not idea:
                return _volver("/tablero", f"no hay ninguna idea {idea_id}")
            # `git worktree add` tarda: en un hilo, para no parar el hub entero.
            # (con su propia conexión: la de SQLite no cruza de hilo).
            def crear(proyecto: str) -> None:
                aparte = conexion()
                try:
                    orquestador.crear_copia(aparte, proyecto)
                finally:
                    aparte.close()

            await run_in_threadpool(crear, idea["proyecto"] or "hub")
        tarea = orquestador.encargar_idea(con, idea_id, confirmado_por_dueno=True, origen="tablero")
    except (ValueError, PermissionError) as exc:   # SinPermiso: un proyecto fuera de su alcance
        return _volver("/tablero", str(exc))
    except (OSError, subprocess.TimeoutExpired) as exc:   # sin git, o git colgado
        return _volver("/tablero", f"no se pudo crear la copia: {exc}")
    finally:
        con.close()
    return _volver("/tablero", f"Encargada al orquestador ({tarea}): se sigue en /orquestador", fugaz=True)


@app.get("/respaldo")
def respaldo(request: Request, proyecto: str = "", no_medido: str = ""):
    """Qué trabajo hay hoy sin respaldar. La razón de ser del hub."""
    con = conexion()
    try:
        return _vista(
            request,
            "respaldo.html",
            {
                "r": api.respaldo(con, proyecto or None),
                "proyecto": proyecto,
                # Por qué el último intento de medir no llegó a nada. Hace falta
                # aparte de `hay_git` porque el caso peor —git instalado pero que
                # falla, `dubious ownership` en `/mnt/c`— deja `hay_git` en True
                # y sin esto la pantalla no tendría nada que decir.
                "no_medido": no_medido,
                "titulo": "Respaldo",
                "seccion": "respaldo",
            },
        )
    finally:
        con.close()


@app.post("/respaldo/escanear")
def respaldo_escanear():
    con = conexion()
    try:
        try:
            repos_git.escanear(con, registry.cargar())
        except repos_git.RespaldoNoMedido as exc:
            # Lo que había se queda: borrarlo y enseñar cero sería afirmar que
            # no hay nada sin respaldar cuando lo que pasa es que no se ha
            # podido mirar. Y se devuelve el motivo, porque el caso peor —git
            # instalado pero que falla— deja `hay_git` en True y sin esto la
            # pantalla no tendría nada que decir.
            print(f"[respaldo] {exc}", flush=True)
            busqueda.reindexar(con)
            return _volver("/respaldo?no_medido=" + quote(str(exc)))
        busqueda.reindexar(con)
    finally:
        con.close()
    return _volver("/respaldo")


@app.get("/consumo")
def vista_consumo(request: Request, proyecto: str = ""):
    """Cuántos tokens ha costado cada proyecto.

    El filtro recorta la tabla pero **no** las cifras de cabecera ni el reparto,
    al revés que `/respaldo`. Aquí el dato es comparativo —qué proyecto pesa más
    de todo lo gastado— y recalcular el total sobre un solo proyecto daría
    siempre 100 %, que no dice nada.
    """
    con = conexion()
    try:
        datos = api.consumo(con)
        if proyecto:
            datos = {**datos,
                     "proyectos": [e for e in datos["proyectos"]
                                   if e["proyecto_id"] == proyecto]}
        return _vista(request, "consumo.html", {
            "titulo": "Consumo", "seccion": "consumo",
            "c": datos, "proyecto": proyecto,
        })
    finally:
        con.close()


@app.get("/servicios")
def servicios_vista(request: Request, docker: str = "", proyecto: str = ""):
    """De quién es cada contenedor, antes de parar ninguno."""
    con = conexion()
    try:
        return _vista(
            request,
            "servicios.html",
            {
                "s": api.servicios(con, proyecto or None),
                "proyecto": proyecto,
                "docker_mudo": docker == "no",
                "titulo": "Servicios",
                "seccion": "servicios",
            },
        )
    finally:
        con.close()


@app.post("/servicios/escanear")
def servicios_escanear():
    con = conexion()
    try:
        servicios.escanear(con, registry.cargar())
        busqueda.reindexar(con)
    except servicios.NoRespondio:
        # La tabla anterior queda intacta: mejor un dato viejo y fechado que
        # un cero que se lee como «no tienes contenedores».
        return _volver("/servicios?docker=no")
    finally:
        con.close()
    return _volver("/servicios")


@app.post("/api/servicio/accion")
async def api_servicio_accion(request: Request):
    """Arranca o para UN contenedor.

    Nunca en lote: el accidente que documentaba un proyecto real es exactamente
    `docker stop $(docker ps -q)` llevándose contenedores de otros proyectos.
    """
    cuerpo = await _objeto_json(request)
    try:
        servicios.accionar(cuerpo.get("contenedor", ""), cuerpo.get("accion", ""))
    except servicios.AccionInvalida as exc:
        return {"ok": False, "error": str(exc)}
    con = conexion()
    try:
        servicios.escanear(con, registry.cargar())
    finally:
        con.close()
    return {"ok": True}


@app.get("/conexiones")
def conexiones_vista(request: Request, error: str = ""):
    """Dónde despliega cada cosa y dónde vive su credencial — nunca la credencial."""
    con = conexion()
    try:
        return _vista(
            request,
            "conexiones.html",
            {
                "cs": api.conexiones(con),
                "llaves": api.llaves(),
                "proyectos": api.listar_proyectos(con),
                "error": error,
                "titulo": "Conexiones",
                "seccion": "conexiones",
            },
        )
    finally:
        con.close()


@app.post("/conexiones/llave")
def conexiones_llave(nombre: str = Form(""), que: str = Form("marcar")):
    """Marcar a mano que una llave ya está en Bitwarden, o quitar la marca.
    Es lo único que escribe el llavero, y no lleva valores (C-0143)."""
    from . import llavero

    try:
        if que == "desmarcar":
            llavero.desmarcar(nombre)
        else:
            llavero.marcar(nombre)
    except ValueError as exc:
        return _volver(f"/conexiones?error={quote(str(exc))}#llaves")
    return _volver("/conexiones#llaves")


@app.post("/conexiones/nueva")
async def conexiones_nueva(request: Request):
    """Da de alta una conexión escribiendo en `projects.yml`.

    El YAML sigue mandando (decisión 7): esto no crea una segunda fuente de
    verdad, escribe en la única que hay y luego reindexa. Lo que se gana es no
    tener que abrir un editor para algo de seis campos.
    """
    formulario = await request.form()
    datos = {k: formulario.get(k, "") for k in
             ("alias", "host", "usuario", "proposito", "referencia_secreto", "nota")}
    datos["proyectos"] = formulario.getlist("proyectos")
    try:
        registry.añadir_conexion(datos)
    except registry.YamlInvalido as exc:
        return _volver(f"/conexiones?error={quote(str(exc))}")
    except OSError as exc:
        # HUB_HOME de sólo lectura o disco lleno: el alta escribe en disco y
        # sólo se capturaba el YAML mal formado, así que esto salía como 500.
        return _volver(f"/conexiones?error={quote(f'no se pudo escribir: {exc}')}")
    con = conexion()
    try:
        conexiones_mod.sincronizar(con, registry.cargar_conexiones())
        busqueda.reindexar(con)
    finally:
        con.close()
    return _volver("/conexiones")


@app.get("/archivos")
def archivos_vista(request: Request, ruta: str = ""):
    """Qué hay y dónde. Con el gestor apagado, sin poder tocarlo.

    Nació de un caso de viaje: estando fuera le preguntan «¿tienes el repo tal?»
    y la respuesta vive en una máquina que no tiene delante. Por eso enseña
    nombres y rutas, y apagado el gestor **nada más** —ni contenido, ni
    escritura, ni ejecutar—, que es lo que deja el listado fuera del
    interruptor de terminal (decisión 163): se puede usar con la terminal
    remota apagada. Con «Editar archivos» encendido (C-0526, decisión 489) la
    misma pantalla abre, sube y edita, por `gestor`, y desde fuera eso sí pide
    la terminal remota.

    Los errores de confinamiento se pintan como aviso y no como 500: el que los
    ve está lejos, y un error genérico ahí no se puede depurar.
    """
    de_casa = _desde_casa(request)
    puede = gestor.puede(de_casa=de_casa)
    con = conexion()
    try:
        error = ""
        try:
            datos = api.explorar(con, ruta, gestor=puede)
        except (navegador.FueraDeRaiz, navegador.NoNavegable) as exc:
            error, datos = str(exc), api.explorar(con, "")
        return _vista(
            request,
            "archivos.html",
            {
                "d": datos,
                "error": error,
                # Encendido pero desde fuera y con la terminal remota cerrada:
                # se dice por qué no se ofrece, en vez de esconderlo sin más.
                "gestor_sin_terminal": gestor.encendido() and not puede,
                "limite": intercambio.tamano(gestor.LIMITE),
                # Las plantillas con huecos (decisión 251).
                "comandos": api.comandos_preparados(),
                "titulo": "Archivos",
                "seccion": "archivos",
            },
        )
    finally:
        con.close()


# ───────────────── el gestor de archivos (C-0526, decisión 489) ─────────────────
#
# 🔴 Todo por `gestor`, que comprueba en el borde (interruptor, terminal
# remota desde fuera, confín, `never`, llaves, `.git`, `HUB_HOME`). Apagado,
# estas rutas no existen: 404. Todas `def`: leen y escriben disco (C-0385).
# El `Origin` de los POST lo pone el middleware de siempre (162).


def _aparato(request: Request) -> str:
    """Quién escribió, para el registro del gestor: la PC o el aparato dado de alta."""
    if _desde_casa(request):
        return "esta PC"
    dispositivo = acceso.reconocer(request.cookies.get(acceso.COOKIE)) or {}
    return str(dispositivo.get("nombre") or "un aparato")


def _quiere_json(request: Request) -> bool:
    return "application/json" in request.headers.get("accept", "")


def _gestor_fallo(request: Request, exc: Exception, volver: str):
    """Apagado es 404 —la ruta no existe para quien no lo encendió—; lo demás se
    dice en llano, en JSON para el script o en la pantalla a la que se vuelve."""
    if isinstance(exc, gestor.Apagado):
        raise StarletteHTTPException(status_code=404)
    codigo = 409 if isinstance(exc, gestor.CambioDebajo) else 400
    if _quiere_json(request):
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=codigo)
    return _volver(volver, str(exc))


def _carpeta_de(ruta: str) -> str:
    return f"/archivos?ruta={quote(ruta)}" if ruta else "/archivos"


@app.get("/archivos/abrir")
def archivos_abrir(request: Request, ruta: str = ""):
    """Un archivo: el texto en un editor, la imagen en la página, lo demás para bajar.

    El texto va escapado dentro de la página (Jinja), nunca servido como lo
    que es: un HTML se edita como texto y no se ejecuta aquí."""
    con = conexion()
    try:
        try:
            a = gestor.abrir(con, ruta, de_casa=_desde_casa(request))
        except (gestor.Apagado, gestor.NoPermitido) as exc:
            return _gestor_fallo(request, exc, _carpeta_de(str(Path(ruta).parent) if ruta else ""))
    finally:
        con.close()
    return _vista(request, "archivo.html", {"a": a, "titulo": a["nombre"], "seccion": "archivos"})


@app.get("/archivos/ver")
def archivos_ver(request: Request, ruta: str = "", bajar: str = ""):
    """El archivo en sí: raster en línea (`nosniff`, `sandbox`), lo demás descarga."""
    con = conexion()
    try:
        try:
            destino, tipo, cabeceras = gestor.servir(con, ruta, de_casa=_desde_casa(request), bajar=bool(bajar))
        except (gestor.Apagado, gestor.NoPermitido) as exc:
            return _gestor_fallo(request, exc, "/archivos")
    finally:
        con.close()
    if tipo == "application/octet-stream":
        return FileResponse(destino, filename=destino.name, media_type=tipo, headers=cabeceras)
    return FileResponse(destino, media_type=tipo, headers=cabeceras)


@app.post("/archivos/subir")
def archivos_subir(request: Request, archivo: list[UploadFile] = File(...), carpeta: str = Form(""),
                   pegado: str = Form("")):
    """Lo soltado, pegado o elegido, a esa carpeta. Varios a la vez, cada uno
    por `gestor.subir`: el que no entra se dice con su motivo y no impide los
    demás, como en el intercambio."""
    de_casa, aparato = _desde_casa(request), _aparato(request)
    subidos: list[str] = []
    fallos: list[str] = []
    con = conexion()
    try:
        for uno in archivo:
            nombre = uno.filename or "archivo"
            try:
                subidos.append(gestor.subir(con, carpeta, nombre, uno.file.read(gestor.LIMITE + 1), de_casa=de_casa,
                                            aparato=aparato, pegado=bool(pegado)).name)
            except gestor.Apagado as exc:
                return _gestor_fallo(request, exc, _carpeta_de(carpeta))
            except gestor.NoPermitido as exc:
                fallos.append(f"«{nombre}»: {exc}")
    finally:
        con.close()
    if _quiere_json(request):
        return JSONResponse({"ok": not fallos, "subidos": subidos, "fallos": fallos},
                            status_code=200 if subidos or not fallos else 400)
    hecho = (f"Subido como «{subidos[0]}»." if len(subidos) == 1
             else f"Subidos {len(subidos)}." if subidos else "")
    if not fallos:
        return _volver(_carpeta_de(carpeta), hecho, fugaz=True)
    return _volver(_carpeta_de(carpeta), f"{hecho} No se subió " + "; ".join(fallos) + ".", hecho=bool(subidos))


@app.post("/archivos/carpeta")
def archivos_carpeta(request: Request, carpeta: str = Form(""), nombre: str = Form("")):
    con = conexion()
    try:
        try:
            hecha = gestor.crear_carpeta(con, carpeta, nombre, de_casa=_desde_casa(request),
                                         aparato=_aparato(request))
        except (gestor.Apagado, gestor.NoPermitido) as exc:
            return _gestor_fallo(request, exc, _carpeta_de(carpeta))
    finally:
        con.close()
    if _quiere_json(request):
        return {"ok": True, "ruta": str(hecha)}
    return _volver(_carpeta_de(carpeta), f"Carpeta «{hecha.name}» creada.", fugaz=True)


@app.post("/archivos/mover")
def archivos_mover(request: Request, origen: str = Form(""), carpeta: str = Form(""),
                   nombre: str = Form("")):
    """Mover a otra carpeta, o renombrar (la misma carpeta y otro nombre)."""
    con = conexion()
    try:
        try:
            hacia = gestor.mover(con, origen, carpeta, nombre, de_casa=_desde_casa(request),
                                 aparato=_aparato(request))
        except (gestor.Apagado, gestor.NoPermitido) as exc:
            return _gestor_fallo(request, exc, _carpeta_de(str(Path(origen).parent) if origen else ""))
    finally:
        con.close()
    if _quiere_json(request):
        return {"ok": True, "ruta": str(hacia)}
    return _volver(_carpeta_de(str(hacia.parent)), f"Ahora es «{hacia.name}».", fugaz=True)


@app.post("/archivos/guardar")
def archivos_guardar(request: Request, ruta: str = Form(""), texto: str = Form(""),
                     huella: str = Form("")):
    """Guarda lo editado si nadie lo cambió debajo (409 si sí: no se pisa)."""
    con = conexion()
    try:
        try:
            nueva = gestor.guardar_texto(con, ruta, texto, huella, de_casa=_desde_casa(request),
                                         aparato=_aparato(request))
        except (gestor.Apagado, gestor.NoPermitido, gestor.CambioDebajo) as exc:
            return _gestor_fallo(request, exc, f"/archivos/abrir?ruta={quote(ruta)}")
    finally:
        con.close()
    if _quiere_json(request):
        return {"ok": True, "huella": nueva}
    return _volver(f"/archivos/abrir?ruta={quote(ruta)}", "Guardado.", fugaz=True)


@app.get("/api/salud")
def api_salud():
    con = conexion()
    try:
        return {"ok": True, "revisiones": api.salud(con)}
    finally:
        con.close()


@app.get("/maquina")
def maquina_vista(request: Request):
    """Cómo está el equipo de casa cuando no hay nadie delante (`api.maquina`)."""
    con = conexion()
    try:
        return _vista(request, "maquina.html", {
            **api.maquina(con), "arreglos": api.arreglos_pc(), "titulo": "Máquina", "seccion": "maquina",
        })
    finally:
        con.close()


#: Un diagnóstico a la vez (revisión cruzada de C-0209): cada uno ocupa un
#: hilo hasta ~50 s y lanza PowerShell y pings, y F5 sobre la página del
#: resultado repite el POST. No bloqueante: el segundo no espera, se le dice.
_DIAGNOSTICANDO = threading.Lock()


@app.post("/maquina/diagnosticar")
def maquina_diagnosticar(request: Request):
    """«Diagnosticar ahora» (C-0209): lee Windows y la red por `api.diagnosticar_pc`
    y contesta con la pantalla y el resultado. No se guarda (386), así que no
    hay 303 que seguir: es la misma página con la tarjeta llena. `def` y no
    `async`: tarda segundos y va en el hilo de FastAPI, sin parar el bucle.

    Si ya hay uno en marcha, contesta la página diciéndolo y no lanza otro.
    """
    resultado, en_marcha = None, not _DIAGNOSTICANDO.acquire(blocking=False)
    if not en_marcha:
        try:
            resultado = api.diagnosticar_pc()
        finally:
            _DIAGNOSTICANDO.release()
    con = conexion()
    try:
        return _vista(request, "maquina.html", {
            **api.maquina(con), "diagnostico": resultado, "diagnostico_en_marcha": en_marcha,
            "arreglos": api.arreglos_pc(), "titulo": "Máquina", "seccion": "maquina",
        })
    finally:
        con.close()


#: Un arreglo a la vez, como el diagnóstico: cada uno lanza PowerShell, y F5
#: sobre la página del resultado repetiría el POST.
_ARREGLANDO = threading.Lock()


@app.post("/maquina/arreglo")
def maquina_arreglo(request: Request, arreglo: str = Form(...)):
    """Un botón de «Arreglos rápidos» (C-0575, 508): por el mismo camino que la
    acción del secretario (`admin_pc.arreglar`). Su toque es su sí. Los de
    administrador hacen salir el aviso de Windows en la PC y su resultado
    llega al chat del secretario, que es quien lo recoge."""
    from .secretario import admin_pc, memoria

    hecho = {"nombre": arreglo, "texto": "", "error": ""}
    if not _ARREGLANDO.acquire(blocking=False):
        hecho["error"] = "Ya hay un arreglo en marcha: espera a que acabe."
    else:
        try:
            from . import arreglo_pc
            hecho["nombre"] = arreglo_pc.arreglo(arreglo).nombre
            mem = memoria.conectar()
            try:
                hecho["texto"] = admin_pc.arreglar(mem, arreglo, {}, None)
            finally:
                mem.close()
        except Exception as exc:  # noqa: BLE001 — se dice en la tarjeta (regla dura 21)
            hecho["error"] = str(exc)[:500]
        finally:
            _ARREGLANDO.release()
    con = conexion()
    try:
        return _vista(request, "maquina.html", {
            **api.maquina(con), "arreglos": api.arreglos_pc(), "arreglo_hecho": hecho,
            "titulo": "Máquina", "seccion": "maquina",
        })
    finally:
        con.close()


@app.get("/intercambio")
def intercambio_vista(request: Request, aviso: str = "", por: str = "proyecto", q: str = ""):
    """La carpeta por la que pasan los archivos entre el móvil y las sesiones.

    Existe porque desde el teléfono no había forma de meter un archivo en una
    sesión ni de sacar lo que produjo, y las dos formas obvias estaban
    prohibidas: escribir dentro de un proyecto (la primera regla) y leer el
    contenido de cualquier archivo indexado (decisión 203). Esta carpeta es del
    hub, y en las dos direcciones hay un gesto humano en medio.
    """
    con = conexion()
    try:
        return _vista(
            request,
            "intercambio.html",
            {
                "i": api.intercambio(con, por, q),
                # Dónde dejar lo que se sube: un proyecto o uno de sus slots.
                "destinos": api.destinos_intercambio(con),
                "limite": intercambio.tamano(intercambio.LIMITE),
                "caducan": intercambio.CADUCAN_DIAS,
                "carpeta": str(intercambio.carpeta()),
                # A qué sesión se le puede pasar la ruta. Del último muestreo,
                # igual que en el canal: quién puede recibirla de verdad lo
                # comprueba `entrega` en el instante de escribir (regla 15).
                "paneles": [p for p in api.paneles_abiertos(con) if p.get("slot_id")],
                "aviso": aviso,
                "titulo": "Intercambio",
                "seccion": "intercambio",
            },
        )
    finally:
        con.close()


def _leer(archivo: UploadFile) -> bytes:
    """Los bytes de lo subido, si caben. Lo que no cabe se queda en el disco,
    donde lo dejó Starlette, y se dice cuánto pesa (C-0637)."""
    if (archivo.size or 0) > intercambio.LIMITE:
        raise ValueError(intercambio.no_cabe(archivo.size))
    return archivo.file.read(intercambio.LIMITE + 1)


@app.post("/intercambio/subir")
def intercambio_subir(archivo: list[UploadFile] = File(...), destino: str = Form("")):
    """Lo que llega del móvil aterriza en la carpeta del hub y en ningún otro sitio.

    En la subcarpeta del proyecto o slot elegido (decisión 288). Varios a la
    vez (C-0385), cada uno por `intercambio.guardar` y de uno en uno: el que no
    cabe se dice con su motivo y no impide subir los demás.

    🔴 `def` y no `async def`: leer y escribir varios archivos de hasta 64 MB
    es disco síncrono, y en una ruta `async` paraba el bucle de eventos, con
    la terminal dentro (revisión cruzada de C-0385). Así FastAPI la corre en
    su reserva de hilos, y `UploadFile.file` se lee ahí sin esperar a nadie.
    """
    con = conexion()
    try:
        dentro = intercambio.destino(con, destino)
    finally:
        con.close()
    subidos: list[str] = []
    fallos: list[str] = []
    for uno in archivo:
        nombre = uno.filename or "archivo"
        try:
            subidos.append(intercambio.guardar(nombre, _leer(uno), dentro).name)
        except ValueError as exc:
            fallos.append(f"«{nombre}»: {exc}")
    if len(subidos) == 1:
        hecho = f"Subido como «{subidos[0]}»."
    else:
        # Los nombres, hasta cinco: el aviso viaja en la dirección de vuelta.
        nombres = ", ".join(f"«{n}»" for n in subidos[:5])
        resto = f" y {len(subidos) - 5} más" if len(subidos) > 5 else ""
        hecho = f"Subidos {len(subidos)}: {nombres}{resto}."
    if not fallos:
        # Fugaz porque salió bien (`_volver`), y además es la señal con la que
        # `sin-recarga.js` sabe que puede vaciar el formulario (C-0167).
        return _volver("/intercambio", hecho, fugaz=True)
    no = "No se subió " + "; ".join(fallos) + "."
    if not subidos:
        return _volver("/intercambio", no)
    # Lo que entró, entró: `hecho` deja vaciar el formulario, y volver a
    # pulsar no lo sube dos veces.
    return _volver("/intercambio", f"{hecho} {no}", hecho=True)


@app.post("/api/terminal/adjuntar")
async def terminal_adjuntar(archivo: UploadFile = File(...), pegado: str = Form(""),
                            session: str = Form(""), ventana: str = Form(""),
                            slot: str = Form("")):
    """Una imagen soltada o pegada sobre la terminal: se guarda y se da su ruta.

    🔴 21-oct: en la terminal web no se podía arrastrar una imagen ni pegarla
    del portapapeles. El navegador no da la ruta de un archivo —es a
    propósito, por seguridad—, y Claude Code lee el portapapeles de la
    máquina, no el del navegador. Así que el archivo viaja: aterriza en la
    carpeta de intercambio del hub, que es la que existe para que crucen
    cosas (y nunca en el proyecto, primera regla), y la página escribe su ruta
    en la terminal como si la hubieras tecleado. Sin Enter: lo envías tú.
    """
    con = conexion()
    try:
        dentro = intercambio.destino(
            con, session=session, ventana=int(ventana) if ventana.isdigit() else None,
            slot_id=int(slot) if slot.isdigit() else None)
    finally:
        con.close()
    try:
        datos = await run_in_threadpool(_leer, archivo)
        nombre = archivo.filename or "archivo"
        if pegado:
            nombre = intercambio.nombre_de_pegado(nombre)
        # De paso: caduca a los diez días (decisión 288).
        destino = intercambio.guardar(nombre, datos, dentro, de_paso=True)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    return {"ok": True, "ruta": str(destino)}


@app.get("/intercambio/bajar/{nombre:path}")
def intercambio_bajar(nombre: str):
    """Descarga. Sólo de esta carpeta: lo que esté aquí lo puso alguien a mano."""
    try:
        destino = intercambio.resolver(nombre)
    except ValueError as exc:
        return _volver("/intercambio", str(exc))
    return FileResponse(destino, filename=destino.name,
                        media_type="application/octet-stream")


@app.get("/intercambio/ver/{nombre:path}")
def intercambio_ver(nombre: str):
    """Una imagen en línea, para verla en la página (adjuntos del tablero, C-0149).

    🔴 Sólo raster, con su tipo puesto aquí y no adivinado: un SVG o un HTML
    servido en línea en el mismo origen que la terminal sería un XSS con una
    shell detrás. `nosniff` para que el navegador no lo reinterprete y
    `sandbox` por si aun así lo intentara. Lo demás va por `/intercambio/bajar`.
    """
    try:
        destino = intercambio.resolver(nombre)
    except ValueError as exc:
        return PlainTextResponse(str(exc), status_code=404)
    # La misma lista que decide en el tablero qué se pinta como imagen.
    tipo = ideas.TIPOS_IMAGEN.get(destino.suffix.lower())
    if not tipo:
        return PlainTextResponse("sólo se ven en línea imágenes; bájalo", status_code=415)
    return FileResponse(destino, media_type=tipo, headers={
        "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "sandbox"})


# ── Maquetas: prototipos HTML, sólo para mirarlos (C-0249) ──
#
# 🔴 Sólo GET, y nunca por `/intercambio/ver`, que sigue sin servir HTML: la
# única puerta que sirve una página con scripts es ésta, porque es la única que
# la encierra en su `sandbox` (`maquetas.CABECERAS`; el porqué, en el módulo).
# Pasa por `_la_puerta` como cualquier otra pantalla: desde fuera, sólo un
# aparato dado de alta.


@app.get("/maquetas")
def maquetas_raiz():
    """Con la barra: sin ella, los enlaces relativos del índice saldrían de la
    carpeta. El camino es relativo a propósito: detrás de `tailscale serve` el
    hub ve `http`, y una redirección absoluta mandaría al teléfono a un
    `http://` que nadie sirve."""
    return RedirectResponse("/maquetas/", status_code=307)


@app.get("/maquetas/{ruta:path}")
def maqueta(ruta: str):
    """Una maqueta de la carpeta, con sus hojas y guiones incrustados.

    Cualquier fallo es un 404 en texto plano y sin más detalle que el motivo:
    lo que no está, lo que no es `.html`, lo que se sale de la carpeta y la
    carpeta que no existe (el producto, donde `maquetas/` no viaja).
    """
    try:
        if ruta and not ruta.endswith("/") and maquetas.es_carpeta(ruta):
            return RedirectResponse(f"/maquetas/{quote(ruta)}/", status_code=307)
        cuerpo = maquetas.pagina(ruta)
    except ValueError as exc:
        return PlainTextResponse(str(exc), status_code=404)
    except OSError:
        # `maquetas` ya traduce los suyos; si alguno se escapa, su texto lleva
        # rutas del disco y no sale.
        return PlainTextResponse("esa maqueta no se puede abrir", status_code=404)
    return HTMLResponse(cuerpo, headers=maquetas.CABECERAS)


@app.post("/intercambio/borrar")
async def intercambio_borrar(request: Request):
    """Borrar es un acto humano, y aquí no se poda nada solo (principio 9)."""
    formulario = await request.form()
    try:
        intercambio.borrar(str(formulario.get("nombre") or ""))
    except (ValueError, OSError) as exc:
        return _volver("/intercambio", f"No se borró: {exc}")
    return _volver("/intercambio")


@app.post("/intercambio/a-la-sesion")
async def intercambio_a_la_sesion(request: Request):
    """Pega la RUTA del archivo en el panel de una sesión, sin Enter.

    Es lo que convierte «lo subí» en «la sesión puede usarlo»: Claude Code lee
    un archivo por su ruta, y teclear esa ruta en un móvil es justo lo que no se
    puede hacer. Se escribe **sin Enter** para que puedas añadir a mano qué
    quieres que haga con él.

    Que ahí siga corriendo un agente se comprueba **en el instante de escribir**
    (regla dura 15), no al pintar la lista.
    """
    formulario = await request.form()
    pane_id = str(formulario.get("pane_id") or "").strip()
    try:
        destino = intercambio.resolver(str(formulario.get("nombre") or ""))
    except ValueError as exc:
        return _volver("/intercambio", str(exc))

    apto, motivo = entrega.panel_apto(pane_id)
    if not apto:
        return _volver("/intercambio", f"No se pudo escribir ahí: {motivo}")
    try:
        tmux.pegar_en_panel(pane_id, str(destino), enter=False)
    except Exception as exc:  # noqa: BLE001 — en voz alta (regla dura 21)
        return _volver("/intercambio", f"No se pudo escribir ahí: {exc}")
    return _volver("/intercambio", "Ruta escrita en la sesión, sin Enter.")


@app.get("/orquestador")
def orquestador_vista(request: Request, tarea: str = "", proyecto: str = "", aviso: str = ""):
    """La casa del orquestador: la tarea en curso, su bandeja, la cola y los permisos.

    Pensada para el teléfono: es desde donde se le van a dar las tareas estando
    fuera, y desde donde se contesta lo que pregunta (PLAN-ORQUESTADOR.md).
    """
    con = conexion()
    try:
        return _vista(request, "orquestador.html", {
            "o": api.orquestador(con, tarea, proyecto),
            "aviso": aviso,
            "titulo": "Orquestador",
            "seccion": "orquestador",
        })
    finally:
        con.close()


@app.get("/orquestador/permisos")
def orquestador_permisos_vista(request: Request, aviso: str = ""):
    """Aparte de las tareas: se conceden una vez y se revisan de tarde en tarde,
    y en la misma página se iban quedando debajo de la lista, cada vez más lejos."""
    con = conexion()
    try:
        return _vista(request, "orquestador_permisos.html", {
            "p": api.orquestador_permisos(con),
            "aviso": aviso,
            "titulo": "Orquestador · permisos",
            "seccion": "orquestador",
        })
    finally:
        con.close()


@app.post("/orquestador/tarea")
async def orquestador_nueva(request: Request):
    formulario = await request.form()
    try:
        tarea_id = orquestador.crear(str(formulario.get("pedido") or ""),
                                     str(formulario.get("origen") or "texto"))
    except ValueError as exc:
        return _volver("/orquestador", f"No se encoló: {exc}")
    # Si no hay otra en curso, arranca en el siguiente latido del snapshotter
    # (≤ 20 s). No se arranca desde aquí: hub-web no despierta agentes, y un
    # solo sitio que lo haga es lo que mantiene la cola en orden.
    return _volver(f"/orquestador?tarea={tarea_id}",
                   "Encolada. Arranca en unos segundos si no hay otra en curso.", fugaz=True)


def _ruta_interna(volver: str, defecto: str) -> str:
    """Una ruta de este hub a la que volver, o `defecto`. `//otro` y `/\\otro`
    empiezan por «/» y son otro sitio para el navegador (C-0177)."""
    from .secretario.asuntos import ruta_limpia

    volver = (volver or "").strip()
    # Un tabulador o un salto de línea en medio los quita el navegador:
    # `/\t/otro` acaba en `//otro` (revisión cruzada del 7-nov).
    if volver.startswith("/") and not volver.startswith("//") and "\\" not in volver and ruta_limpia(volver):
        return volver
    return defecto


@app.post("/orquestador/responder")
async def orquestador_responder(request: Request):
    """Contestar su pregunta. Desde los asuntos del secretario (C-0201) llega
    con `volver`, para seguir en Pendientes, y con `testigo`, el id de la
    pregunta que se leyó: si entretanto llegó otra, no se le aplica a ésa."""
    formulario = await request.form()
    tarea_id = str(formulario.get("tarea_id") or "")
    destino = _ruta_interna(str(formulario.get("volver") or ""), f"/orquestador?tarea={quote(tarea_id)}")
    testigo = str(formulario.get("testigo") or "").strip() or None
    try:
        orquestador.responder(tarea_id, str(formulario.get("texto") or ""),
                              str(formulario.get("origen") or "texto"), testigo=testigo)
    except ValueError as exc:
        return _volver(destino, f"No se mandó: {exc}")
    return _volver(destino, "Respuesta entregada: sigue trabajando.", fugaz=True)


@app.post("/orquestador/confirmar")
async def orquestador_confirmar(request: Request):
    """🔴 Sólo el dueño confirma que el orquestador toque un proyecto `ask` (279).

    No hay otro camino: `./orq` no tiene la orden, y el orquestador tiene `curl`
    denegado. El `Origin` lo comprueba el middleware como en todo POST.
    `volver`, para confirmarlo desde los asuntos del secretario y seguir allí
    (C-0201); la confirmación ya lleva su número, que es su testigo.
    """
    formulario = await request.form()
    tarea_id = str(formulario.get("tarea_id") or "")
    destino = _ruta_interna(str(formulario.get("volver") or ""), f"/orquestador?tarea={quote(tarea_id)}")
    try:
        conf_id = int(str(formulario.get("conf_id") or ""))
        aprobar = str(formulario.get("decision") or "") == "si"
        conf = orquestador.confirmar(tarea_id, conf_id, aprobar)
    except ValueError as exc:
        return _volver(destino, f"No se registró: {exc}")
    return _volver(destino,
                   (f"Confirmado: puede trabajar en «{conf['proyecto']}»." if aprobar
                    else f"Negado: no tocará «{conf['proyecto']}» en esta tarea."), fugaz=True)


@app.post("/orquestador/detener")
async def orquestador_detener(request: Request):
    formulario = await request.form()
    tarea_id = str(formulario.get("tarea_id") or "")
    try:
        r = orquestador.detener(tarea_id)
    except ValueError as exc:
        return _volver("/orquestador", f"No se detuvo: {exc}")
    if not r["ok"]:
        return _volver(f"/orquestador?tarea={quote(tarea_id)}", f"No se detuvo: {r['motivo']}.")
    extra = f" Interrumpidas: {', '.join(r['interrumpidas'])}." if r["interrumpidas"] else ""
    return _volver(f"/orquestador?tarea={quote(tarea_id)}", "Detenida." + extra, fugaz=True)


@app.post("/orquestador/cerrar-restos")
def orquestador_cerrar_restos(
    tarea_id: str = Form(""),
    pane_id: list[str] = Form([]),
    servidor: str = Form(""),
):
    """Recoge lo que dejó abierto una tarea cerrada: cierra sus ventanas y
    archiva sus slots (C-0351). Es el botón del dueño, con su confirmación
    (regla dura 3); el orquestador no lo hace nunca solo, y `orquestador.py`
    sólo se lee.

    Con la tarea viva no se toca nada: esas ventanas son su trabajo. Sólo se
    cierran las ventanas que se pintaron y que SIGUEN siendo de sus slots
    (por su panel y su servidor, 396, y por `_cerrar_ventanas`), y un slot se
    archiva sólo si se queda sin ventanas: archivado con una viva, la ventana
    dejaría de salir en Trabajo por ningún sitio.

    🔴 Y lo que usa la tarea EN CURSO no se toca, aunque llegue en el
    formulario (revisión cruzada): la siguiente reutiliza la sesión del
    proyecto, y la página pudo pintarse antes de que la tomara. Se vuelve a
    mirar aquí, al cerrar y al archivar, y se dice."""
    from . import orquestador as orq

    destino = f"/orquestador?tarea={quote(tarea_id)}"
    try:
        tarea = orq.cargar(tarea_id)
    except ValueError:
        tarea = None
    if not tarea:
        return _volver("/orquestador", "No se recogió nada: esa tarea no existe.")
    if tarea["estado"] not in orq.CERRADAS:
        return _volver(destino, "No se recogió nada: la tarea sigue viva y sus ventanas son su trabajo.")
    con = conexion()
    try:
        restos = api.restos_de_tarea(con, tarea)
        ocupados = {s["id"]: s["nombre"] for s in restos["slots"] if s["en_uso"]}
        suyas = {v["pane_id"] for s in restos["slots"] if not s["en_uso"] for v in s["ventanas"]}
        elegidas = [p for p in dict.fromkeys(pane_id) if p in suyas]
        cerradas, fallo = _cerrar_ventanas(elegidas, servidor)
        archivados, con_ventanas = 0, []
        for s in api.restos_de_tarea(con, tarea)["slots"]:
            if s["en_uso"] or s["id"] in ocupados:
                ocupados[s["id"]] = s["nombre"]
            elif s["ventanas"]:
                con_ventanas.append(s["nombre"])
            elif s["activo"]:
                slots.archivar(con, s["id"])
                archivados += 1
    finally:
        con.close()
    partes = [f"{cerradas} ventana{'s' if cerradas != 1 else ''} cerrada{'s' if cerradas != 1 else ''} y "
              f"{archivados} slot{'s' if archivados != 1 else ''} archivado{'s' if archivados != 1 else ''}."]
    if ocupados:
        partes.append("No se tocó " + ", ".join(f"«{n}»" for n in ocupados.values())
                      + ": lo usa la tarea en curso.")
    if con_ventanas:
        partes.append("Sin archivar, porque siguen con ventanas: " + ", ".join(f"«{n}»" for n in con_ventanas) + ".")
    if fallo:
        partes.append(fallo)
    return _volver(destino, " ".join(partes), fugaz=not (ocupados or con_ventanas or fallo))


@app.get("/reuniones")
def reuniones_vista(request: Request, aviso: str = ""):
    """Grabar una reunión en otro monitor mientras se trabaja, y lo procesado."""
    return _vista(request, "reuniones.html", {"r": api.reuniones(), "aviso": aviso,
                                              "titulo": "Reuniones", "seccion": "reuniones"})


@app.get("/reuniones/miniatura/{n}")
def reuniones_miniatura(n: int, agente: str = reuniones_mod.ESTE):
    from . import reuniones
    try:
        p = reuniones.miniatura(n, agente)
    except ValueError:
        p = None
    return FileResponse(p, media_type="image/jpeg") if p else PlainTextResponse("no hay", status_code=404)


@app.get("/reuniones/{id_}")
def reunion_vista(request: Request, id_: str):
    try:
        d = api.reunion(id_)
    except ValueError as exc:
        return _volver("/reuniones", str(exc))
    return _vista(request, "reunion.html", {"d": d, "titulo": (d.get("resumen") or {}).get("titulo") or id_,
                                            "seccion": "reuniones"})


@app.post("/reuniones/{id_}/compromisos")
def reunion_compromisos(id_: str, estado: str = Form(""), id: list[str] = Form([])):  # noqa: A002
    """Cierra de una vez los compromisos abiertos que salieron de esta reunión
    (C-0380), por la puerta de compromisos del secretario. Lo pulsa el dueño y
    lo confirma en la pantalla (regla dura 3); van los ids que él vio, y sólo
    se cierran los que sigan abiertos y sean de esta reunión."""
    from . import reuniones
    from .secretario import memoria
    from .secretario.fuentes.hub import FuenteHub, clave_reunion

    if not reuniones.ID.match(id_ or ""):
        return _volver("/reuniones", "Esa reunión no existe.")
    destino = f"/reuniones/{id_}"
    try:
        ids = [int(x) for x in id]
    except ValueError:
        return _volver(destino, "No se cerró nada: un compromiso no se reconoce.")
    # Sin memoria no hay compromisos, y abrirla la crearía.
    if not memoria.existe():
        return _volver(destino, "No se cerró nada: el secretario no tiene memoria todavía.")
    con = memoria.conectar()
    try:
        evento = memoria.id_evento(con, FuenteHub.id, clave_reunion(id_))
        n = memoria.cerrar_compromisos(con, ids, estado, evento=evento) if evento is not None else 0
        if n:
            _recontar_asuntos(con)
    except ValueError as exc:
        return _volver(destino, f"No se cerró nada: {exc}.")
    finally:
        con.close()
    return _volver(destino, f"Cerrado{'s' if n != 1 else ''} {n} compromiso{'s' if n != 1 else ''}.", fugaz=True)


@app.get("/reuniones/{id_}/foto/{segundo}")
def reunion_foto(id_: str, segundo: int):
    from . import reuniones
    try:
        return FileResponse(reuniones.foto(id_, segundo), media_type="image/jpeg")
    except ValueError:
        return PlainTextResponse("no existe", status_code=404)


@app.post("/reuniones/conectar")
def reuniones_conectar(request: Request):
    """Saca la llave del agente y la deja en su carpeta (decisión 280).

    🔴 La llave se pinta en ESTA respuesta y en ninguna otra: no va por la URL
    de `_volver` —quedaría en el historial y en los registros— ni se puede
    volver a leer después, porque el hub sólo guarda su hash. Llegar aquí ya
    exige ser de casa o un aparato dado de alta, y un `Origin` propio."""
    from . import reuniones
    nueva = reuniones.conectar_agente()
    return _vista(request, "reuniones.html", {"r": api.reuniones(), "aviso": "", "llave_nueva": nueva,
                                              "titulo": "Reuniones", "seccion": "reuniones"})


@app.post("/reuniones/carpeta")
async def reuniones_carpeta(request: Request):
    """Dónde va el agente en Windows: el único dato que hace falta pedir."""
    from . import reuniones
    f = await request.form()
    try:
        destino = reuniones.guardar_carpeta_windows(str(f.get("ruta") or ""))
    except ValueError as exc:
        return _volver("/reuniones", f"No se guardó: {exc}.")
    return _volver("/reuniones", f"Guardado: desde aquí se ve como {destino}.", fugaz=True)


@app.post("/reuniones/copiar-agente")
def reuniones_copiar_agente():
    from . import reuniones
    try:
        hecho = reuniones.copiar_agente()
    except (ValueError, OSError) as exc:
        return _volver("/reuniones", f"No se copió: {exc}")
    if reuniones.orden().get("grabar"):
        # Reiniciar el agente corta la grabación un momento, y uno anterior a
        # la 0.5.0 la empezaba otra vez encima de lo grabado (C-0583).
        return _volver("/reuniones", f"Agente copiado a {hecho['windows']}. Hay una grabación en marcha: párala "
                                     "antes de cerrar el agente y abrir instalar.cmd.")
    return _volver("/reuniones", f"Agente copiado a {hecho['windows']}. Ahora, en Windows, doble clic en "
                                 "instalar.cmd dentro de esa carpeta.")


def _modo_pedido(f) -> tuple[str, str | None]:
    """El modo que pide el formulario de un «Preparar con Claude» (C-0522,
    decisión 480), y lo que haya que decir si no se pudo recordar.

    Sin `permisos` (un formulario de antes, un enlace) es `manual`, el de
    quien no elige. Sólo se recuerda si el formulario ofrecía las dos
    (`permisos_recordar`): donde sólo está «Que me pida permiso» (/acceso),
    usarla no puede borrar la elección de la persona."""
    from . import permisos_ventana
    clave = str(f.get("permisos") or "")
    if clave not in permisos_ventana.MODOS:
        return agentes.MODO_PREPARAR, None
    nota = None
    if f.get("permisos_recordar") == "si":
        try:
            permisos_ventana.elegir(clave)
        except (permisos_ventana.Ilegible, OSError) as exc:
            nota = f"No se pudo recordar tu elección para la próxima vez: {exc}."
    return permisos_ventana.MODOS[clave], nota


def _preparar_en_modo(abrir, modo: str) -> tuple[dict, str | None]:
    """Abre con `abrir(modo)`, y si «Sin pedir permiso» no se ofrece ahí
    (`permisos_ventana.NoAqui`), en `manual`, diciéndolo: el lado seguro y
    sin cortar a quien no programa (480). Quien cae a `manual` es la ruta,
    nunca la puerta."""
    from . import permisos_ventana
    try:
        return abrir(modo), None
    except permisos_ventana.NoAqui as exc:
        return abrir(agentes.MODO_PREPARAR), f"Se abrió pidiéndote permiso para cada orden: {exc}."


def _a_la_ventana(hecho: dict, *notas: str | None):
    destino = f"/trabajo?session={quote(hecho['session'])}"
    if hecho["ventana"] is not None:
        destino += f"&ventana={hecho['ventana']}"
    aviso = " ".join(n for n in notas if n)
    # No fugaz: si la ventana no es como la pidió, que se lea (480).
    return _volver(destino, aviso, hecho=True) if aviso else _volver(destino)


@app.post("/componentes/preparar")
async def componentes_preparar(request: Request):
    """La ventana en la carpeta del componente con el encargo escrito y sin Enter (decisión 293),
    pidiendo permiso o sin pedirlo, como se elija en el formulario (480)."""
    from . import componentes
    f = await request.form()
    nombre = str(f.get("nombre") or "")
    volver = componentes.PANTALLA.get(componentes.ALIAS.get(nombre, nombre), "/")
    modo, nota = _modo_pedido(f)
    try:
        hecho, cayo = _preparar_en_modo(lambda m: componentes.preparar(nombre, modo=m), modo)
    except (ValueError, RuntimeError, tmux.TmuxNoDisponible) as exc:
        return _volver(volver, f"No se abrió la ventana: {exc}")
    return _a_la_ventana(hecho, cayo, nota)


@app.post("/permisos-ventana")
def permisos_ventana_elegir(permisos: str = Form(""), destino: str = Form("/guia#ventanas-claude")):
    """Ajustes → Guía: cómo se abren las ventanas de «Preparar con Claude»
    (C-0522, decisión 480). Lo mismo que recuerda cada formulario."""
    from . import permisos_ventana
    try:
        permisos_ventana.elegir(permisos)
    except ValueError:
        return _volver(destino, "No se entiende esa forma: no se ha cambiado nada.")
    except permisos_ventana.Ilegible as exc:
        return _volver(destino, f"No se ha cambiado nada: {exc}.")
    except OSError as exc:
        return _volver(destino, f"No se pudo guardar: {exc}")
    if permisos == permisos_ventana.SIN_PREGUNTAR:
        return _volver(destino, "Guardado: las ventanas de Claude saldrán «Sin pedir permiso» "
                                "donde se pueda.", fugaz=True)
    return _volver(destino, "Guardado: las ventanas de Claude te pedirán permiso para cada orden.",
                   fugaz=True)


@app.get("/api/componentes")
def api_componentes():
    return {"ok": True, **api.componentes()}


@app.get("/puente")
def puente_vista(request: Request):
    """El Puente KVM, si está encendido: cómo está y cómo se abre (decisión 438).

    Por su dirección de casa sólo se ofrece desde la PC donde corre, con el
    mismo criterio que la terminal: el nombre de casa **y** la conexión desde
    esta máquina, y sin `Host` no cuenta como de casa. Desde fuera se abre por
    su puerto del teléfono, el único publicado en la red privada, y sólo si la
    persona encendió en el puente usarlo completo (decisión 522): su puerta
    vuelve a preguntar al hub por el aparato y por la terminal remota."""
    local = _desde_casa(request)
    return _vista(request, "puente.html", {"p": api.puente(local, _nombre_de_fuera(request, local)),
                                           "titulo": "Puente KVM", "seccion": "puente"})


@app.post("/puente/avisos")
async def puente_avisos(request: Request):
    """Encender o apagar un aviso del Puente KVM al teléfono (decisión 471): un
    disparador del secretario, que es quien lo manda. Formulario normal."""
    from . import opcionales
    from .secretario import disparadores

    if not opcionales.encendida("puente-kvm"):
        return _volver("/puente", "El Puente KVM está apagado en esta instalación.")
    form = await request.form()
    clase = str(form.get("clase") or "")
    encendido = form.get("encendido") == "si"
    try:
        disparadores.poner_de_puente(clase, encendido, **{k: form.get(k) for k in ("pausa", "minutos", "horas", "antes")})
    except Exception as exc:  # noqa: BLE001 — lo que falte se dice, y no se guarda nada
        return _volver("/puente#avisos", f"No se guardó: {exc}.")
    nombre = disparadores.PUENTE.get(clase, {}).get("nombre", "El aviso")
    return _volver("/puente#avisos", f"«{nombre}»: {'encendido' if encendido else 'apagado'}.", fugaz=True)


@app.get("/estudio")
def estudio_vista(request: Request):
    """El estudio, si está encendido: si contesta, sus proyectos y cómo se
    abre (decisión 461). Abrirlo, con el mismo criterio que /puente: sólo
    desde la PC donde corre. «Preparar con Claude», también desde fuera con la
    terminal remota abierta (493)."""
    return _vista(request, "estudio.html", {"e": api.estudio(_desde_casa(request)),
                                            "titulo": "Estudio", "seccion": "estudio"})


@app.get("/arquitecturas")
def arquitecturas_vista(request: Request):
    """El laboratorio de arquitecturas, si está encendido: si contesta y cómo
    se abre (decisión 492). Desde la PC donde corre, por su dirección de casa;
    desde fuera, por su puerto publicado en la red privada y con el nombre por
    el que se entró aquí (493)."""
    local = _desde_casa(request)
    return _vista(request, "arquitecturas.html",
                  {"a": api.arquitecturas(local, _nombre_de_fuera(request, local)),
                   "titulo": "Laboratorio de arquitecturas", "seccion": "arquitecturas"})


@app.get("/gimnasio")
def gimnasio_vista(request: Request):
    """La app de gimnasio, si está encendida: si contesta y cómo se abre
    (decisión 499), como el laboratorio (`api._kit_con_servicio`, 500)."""
    local = _desde_casa(request)
    return _vista(request, "gimnasio.html",
                  {"a": api.gimnasio(local, _nombre_de_fuera(request, local)),
                   "titulo": "Gimnasio", "seccion": "gimnasio"})


def _desde_casa(request: Request) -> bool:
    """El nombre de casa **y** la conexión desde esta máquina, y sin `Host` no
    cuenta: detrás de `tailscale serve` la conexión es de loopback pero el
    nombre es el de fuera (el criterio de la terminal)."""
    anfitrion = request.headers.get("host")
    return bool(anfitrion) and _es_de_casa(anfitrion, _ip(request))


def _nombre_de_fuera(request: Request, local: bool) -> str | None:
    """El nombre de fuera de `acceso.yml` por el que se entró, para armar el
    enlace a un programa aparte publicado en la red privada (472, 493). Nunca
    entrando desde casa."""
    return None if local else acceso.nombre_de_fuera(request.headers.get("host"))


@app.post("/opcionales")
def opcionales_poner(clave: str = Form(""), encendida: str = Form(""),
                     destino: str = Form("/guia#opcionales")):
    """Enciende o apaga una herramienta opcional EN ESTA INSTALACIÓN (decisión 438).

    Lista cerrada (`opcionales.OPCIONALES`): una clave que no está no se
    guarda. Encender sólo hace que salga en los menús; no arranca nada."""
    if encendida not in ("si", "no"):
        return _volver(destino, "No se entiende si encenderla o apagarla: no se ha cambiado nada.")
    try:
        opcionales.poner(clave, encendida == "si")
    except ValueError:
        return _volver(destino, "No se conoce esa herramienta: no se ha cambiado nada.")
    except opcionales.Ilegible as exc:
        return _volver(destino, f"No se ha cambiado nada: {exc}.")
    except OSError as exc:
        return _volver(destino, f"No se pudo guardar: {exc}")
    nombre = opcionales.OPCIONALES[clave].nombre
    if encendida == "si":
        return _volver(destino, f"{nombre} encendido: ya sale en el menú.", fugaz=True)
    return _volver(destino, f"{nombre} apagado: ya no sale en ningún menú.", fugaz=True)


@app.post("/opcionales/experimental")
def opcionales_experimental(request: Request, clave: str = Form(""), encendida: str = Form(""),
                            destino: str = Form("/guia#experimentales")):
    """Enciende o apaga un permiso experimental (C-0526, decisión 489).

    🔴 Encender, sólo desde la PC: es conceder leer y cambiar archivos, y eso
    no se decide desde un teléfono que alguien encontró. Apagar, desde
    cualquier sitio: cerrar nunca es el riesgo."""
    if encendida not in ("si", "no"):
        return _volver(destino, "No se entiende si encenderlo o apagarlo: no se ha cambiado nada.")
    if encendida == "si" and not _desde_casa(request):
        return _volver(destino, "Esto sólo se enciende desde la PC donde corre el hub.")
    try:
        opcionales.poner_experimental(clave, encendida == "si")
    except ValueError:
        return _volver(destino, "No se conoce ese permiso: no se ha cambiado nada.")
    except opcionales.Ilegible as exc:
        return _volver(destino, f"No se ha cambiado nada: {exc}.")
    except OSError as exc:
        return _volver(destino, f"No se pudo guardar: {exc}")
    nombre = opcionales.EXPERIMENTALES[clave].nombre
    if encendida == "si":
        return _volver(destino, f"{nombre} encendido: ya se ofrece en Archivos.", fugaz=True)
    return _volver(destino, f"{nombre} apagado.", fugaz=True)


@app.post("/api/componentes/preparar")
async def api_componentes_preparar(request: Request):
    """Lo mismo que el botón, para el asistente: prepara, no lanza (decisión 293)."""
    from . import componentes
    cuerpo = await _objeto_json(request)
    try:
        return {"ok": True, **componentes.preparar(str(cuerpo.get("nombre") or ""))}
    except (ValueError, RuntimeError, tmux.TmuxNoDisponible) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/reuniones/agente")
def reuniones_bajar_agente(request: Request, nombre: str = Form(""), id: str = Form("")):
    """El agente para otro Windows, en un `.zip` con su llave (decisión 545).

    POST y no un enlace: crea una llave. Sale en la respuesta y en ningún otro
    sitio, así que nada puede guardarla (`no-store`)."""
    from . import reuniones
    de_casa = _es_de_casa(request.headers.get("host"), _ip(request))
    red = api.acceso(de_casa=de_casa, al_momento=True)["red"] or {}
    if not (url := _direccion_de_fuera(request, red.get("puerto"))):
        return _volver("/reuniones", "No se bajó: el hub no tiene un nombre en tu red privada. Ponlo en Acceso.")
    try:
        hecho = reuniones.bajar_agente(url, nombre=nombre, id_=id)
    except (ValueError, OSError) as exc:
        return _volver("/reuniones", f"No se bajó: {exc}")
    return Response(hecho["zip"], media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{hecho["archivo"]}"', "Cache-Control": "no-store"})


@app.post("/reuniones/agente/quitar")
def reuniones_quitar_agente(id: str = Form("")):
    from . import reuniones
    try:
        quitado = reuniones.quitar_agente(id)
    except (ValueError, OSError) as exc:
        return _volver("/reuniones", f"No se quitó: {exc}")
    return _volver("/reuniones", "Quitado: su llave ya no vale." if quitado else "Ese ya no estaba.", fugaz=True)


@app.post("/reuniones/accion")
async def reuniones_accion(request: Request):
    from . import reuniones
    f = await request.form()
    que = str(f.get("que") or "")
    try:
        if que == "grabar":
            monitor = str(f.get("monitor") or "")
            seguir = monitor == "ventana"          # «Donde esté la ventana de la app» (C-0456)
            o = reuniones.grabar("" if seguir else monitor, str(f.get("app") or ""),
                                 str(f.get("micro") or ""), str(f.get("titulo") or ""), seguir_app=seguir,
                                 de=str(f.get("agente") or reuniones.ESTE))
            return _volver("/reuniones", f"Grabando ({o['id']}). El agente empieza en un segundo.", fugaz=True)
        if que == "parar":
            o = reuniones.parar()
            return _volver("/reuniones", "Parada. Cuando el agente cierre los archivos se procesa sola.", fugaz=True)
        if que == "proceso":
            from . import reuniones_proceso as rp
            de_noche = str(f.get("cuando") or "") == "franja"
            desde, hasta = (str(f.get(k) or "") if de_noche else "" for k in ("desde", "hasta"))
            if de_noche and not (desde and hasta):
                raise ValueError("pon a qué hora empieza y a qué hora acaba")
            dicho = rp.guardar(str(f.get("whisper") or ""), str(f.get("resumen") or ""), str(f.get("ollama") or ""),
                               secretario=str(f.get("secretario") or "") == "1", desde=desde, hasta=hasta)
            # Lo que cambió para el secretario no se va solo: es lo que sale de aquí.
            largo = "secretario" in dicho
            return _volver("/reuniones", dicho, fugaz=not largo, hecho=largo)
        if que == "secretario":
            from . import reuniones_proceso as rp
            id_, si = str(f.get("id") or ""), str(f.get("si") or "") == "1"
            rp.permitir(id_, si)
            return _volver(f"/reuniones/{id_}", "Permitido: el secretario puede leer ésta." if si else
                           "Quitado: ya no puede leerla. Lo que hubiera leído se queda en su memoria.", fugaz=True)
        if que == "elegir":
            reuniones.elegir("graba", str(f.get("agente") or ""))
            return _volver("/reuniones", "Hecho: se graba desde ahí.", fugaz=True)
        if que == "abrir-en":
            reuniones.elegir("abre", str(f.get("agente") or ""))
            return _volver("/reuniones", "Hecho: las pantallas se abren ahí.", fugaz=True)
        if que == "sola":
            si = str(f.get("si") or "") == "1"
            reuniones.poner_sola(str(f.get("agente") or ""), si)
            return _volver("/reuniones", "Encendido: graba sola en sus llamadas." if si else
                           "Apagado: ahí se graba sólo con el botón.", fugaz=True)
        if que == "miniaturas":
            reuniones.pedir_miniaturas(str(f.get("agente") or reuniones.ESTE))
            return _volver("/reuniones", "Pedidas las miniaturas: llegan en un par de segundos.", fugaz=True)
        if que == "comprimir":
            id_ = str(f.get("id") or "")
            reuniones.lanzar_compresion([id_])
            return _volver(f"/reuniones/{id_}", "Comprimiendo el audio: tarda poco, la página se actualiza sola.",
                           fugaz=True)
        if que == "comprimir-todas":
            ids = reuniones.sin_comprimir()
            reuniones.lanzar_compresion(ids)
            return _volver("/reuniones", f"Comprimiendo {len(ids)} reunion{'es' if len(ids) != 1 else ''}.",
                           fugaz=True)
        if que == "procesar":
            reuniones.lanzar_procesado(str(f.get("id") or ""))
            return _volver(f"/reuniones/{f.get('id')}", "Procesando: transcribir y resumir.", fugaz=True)
        if que == "detener":
            id_ = str(f.get("id") or "")
            fuera = await run_in_threadpool(reuniones.detener_procesado, id_)
            return _volver(f"/reuniones/{id_}", "Detenido. Puedes reintentarlo." if fuera else
                           "Se le pidió que terminara y sigue en marcha: míralo otra vez en un minuto.", fugaz=fuera)
        if que == "voces":
            id_ = str(f.get("id") or "")
            rehace = reuniones.lanzar_voces(id_)
            return _volver(f"/reuniones/{id_}", "Separando las voces" + (
                " y rehaciendo el resumen." if rehace else ". El resumen se queda como está."), fugaz=True)
        if que == "nombres":
            id_ = str(f.get("id") or "")
            nombres = {k[len("voz:"):]: str(v) for k, v in f.items() if k.startswith("voz:")}
            reuniones.lanzar_nombres(id_, nombres, resumen=bool(f.get("resumen")))
            return _volver(f"/reuniones/{id_}", "Nombres guardados." + (
                " Rehaciendo el resumen con ellos." if f.get("resumen") else ""), fugaz=True)
    except ValueError as exc:
        return _volver("/reuniones", f"No se hizo: {exc}")
    return _volver("/reuniones", f"orden desconocida: {que}")


def _quien_es_el_agente(request: Request) -> tuple[str, JSONResponse | None]:
    """Los endpoints del agente exigen su llave, también desde casa: la puerta
    de dispositivos se fía del `Host`, y eso se forja (decisión 280). Devuelve
    qué agente es, o la respuesta con que se le rechaza."""
    from . import reuniones
    if (de := reuniones.quien_llama(request.headers.get(reuniones.CABECERA))):
        return de, None
    reuniones.llave_rechazada()
    return "", JSONResponse({"error": "llave",
                             "ayuda": "Falta la llave del agente o no vale. Genérala en /reuniones "
                                      "(«Conectar el agente»)."}, status_code=401)


class _Demasiado(Exception):
    pass


async def _cuerpo(request: Request, tope: int) -> bytes:
    """El cuerpo, sin guardar nunca más de `tope`. Lo que dice ocupar de más se
    rechaza sin leerlo, y a quien no lo dice (`chunked`) se le corta al pasarse."""
    dice = request.headers.get("content-length")
    if dice is not None and (not dice.isascii() or not dice.isdigit() or int(dice) > tope):
        raise _Demasiado
    trozos, van = [], 0
    async for trozo in request.stream():
        van += len(trozo)
        if van > tope:
            raise _Demasiado
        trozos.append(trozo)
    return b"".join(trozos)


def _demasiado(tope: int) -> JSONResponse:
    # Se cierra la conexión: queda cuerpo sin leer y la siguiente petición
    # empezaría en medio de él.
    return JSONResponse({"error": f"pasa del límite de {tope} bytes"}, status_code=413, headers={"connection": "close"})


#: Un latido es un inventario corto: con decenas de apps no llega a 20 KB.
#: Y uno por minuto, como mucho, lleva una captura (`reuniones.pedir_foto`, 548).
TOPE_LATIDO = 1024 * 1024


@app.post("/api/reuniones/latido")
async def reuniones_latido(request: Request):
    """Un agente de Windows: cuenta qué ve y recibe su orden vigente. No hay
    otra forma de hablar con él (no escucha puertos)."""
    from . import reuniones
    de, rechazo = _quien_es_el_agente(request)
    if rechazo is not None:
        return rechazo
    try:
        datos = reuniones.entender(await _cuerpo(request, TOPE_LATIDO))
    except _Demasiado:
        return _demasiado(TOPE_LATIDO)
    except ValueError:
        return JSONResponse({"error": "json"}, status_code=400)
    datos = datos if isinstance(datos, dict) else {}
    if datos.get("terminada"):
        # Mira qué se está procesando, y eso lee el disco de Windows.
        return JSONResponse(await run_in_threadpool(reuniones.latido, datos, de))
    return JSONResponse(reuniones.latido(datos, de))


# ── Lo que el Claude del puente lee de una reunión (C-0546, decisión 494) ──
#
# Sólo lo pregunta el servicio del Puente KVM, desde esta máquina y sin
# `Origin` (`_solo_esta_maquina`, la puerta de la 472). Qué reunión y qué
# partes, lo eligió la persona en el panel del puente (`compartida.json`);
# aquí sólo se comprueba y se sirve, todo por `api` (una sola costura).


def _respuesta_del_puente(hacer):
    try:
        return hacer()
    except LookupError as exc:
        return JSONResponse({"error": str(exc)}, status_code=404)
    except PermissionError as exc:
        return JSONResponse({"error": str(exc)}, status_code=403)


@app.get("/api/reuniones/puente")
def api_reuniones_del_puente(request: Request):
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    return _respuesta_del_puente(api.reuniones_del_puente)


@app.get("/api/reuniones/puente/{id_}")
def api_reunion_del_puente(request: Request, id_: str, desde: int = 0):
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    return _respuesta_del_puente(lambda: api.reunion_del_puente(id_, desde))


@app.get("/api/reuniones/puente/{id_}/foto/{segundo}")
def api_foto_del_puente(request: Request, id_: str, segundo: int):
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    return _respuesta_del_puente(
        lambda: FileResponse(api.foto_del_puente(id_, segundo), media_type="image/jpeg"))


# ── Los archivos del Claude del puente (decisión 543) ──
#
# Las llama sólo el servicio del Puente KVM, con la misma puerta que las
# reuniones. Deja en una carpeta y lee de la otra: el resto del intercambio no
# existe para él. Bajar y subir desde el teléfono, por /intercambio, como todo.


@app.get("/api/intercambio/puente")
def api_archivos_para_el_puente(request: Request):
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    return _respuesta_del_puente(api.archivos_para_el_puente)


@app.get("/api/intercambio/puente/{nombre}")
def api_archivo_para_el_puente(request: Request, nombre: str):
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    return _respuesta_del_puente(
        lambda: FileResponse(api.archivo_para_el_puente(nombre), media_type="application/octet-stream"))


@app.get("/api/intercambio/puente/{cual}/{nombre}")
def api_archivo_de_una_carpeta_del_puente(request: Request, cual: str, nombre: str):
    """Para la pantalla del puente (544). Con la carpeta en la ruta y no en un
    parámetro: un hub anterior lo ignoraría y daría la otra sin decir nada."""
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    return _respuesta_del_puente(
        lambda: FileResponse(api.archivo_para_el_puente(nombre, cual), media_type="application/octet-stream"))


@app.post("/api/intercambio/puente")
def api_archivo_del_puente(request: Request, archivo: UploadFile = File(...)):
    """Lo que Claude le deja a la persona. El aviso lo manda el secretario, que
    ve la carpeta (`disparadores.por_archivo_del_puente`): aquí sólo se dice si
    saldrá."""
    quedo = _guardar_del_puente(request, archivo, intercambio.PUENTE_DE_CLAUDE)
    return quedo if isinstance(quedo, JSONResponse) else {**quedo, "enlace": "/intercambio", "aviso": api.aviso_de_archivo()}


@app.post("/api/intercambio/puente/para-claude")
def api_archivo_para_claude(request: Request, archivo: UploadFile = File(...)):
    """Lo que ella sube para Claude desde la pantalla del puente (544): lo mismo
    que en /intercambio con el destino «Puente KVM · para Claude»."""
    return _guardar_del_puente(request, archivo, intercambio.PUENTE_PARA_CLAUDE)


def _guardar_del_puente(request: Request, archivo: UploadFile, carpeta: str):
    """`def` en quien la llama: leer y escribir hasta 64 MB es disco (C-0385)."""
    from . import opcionales
    if (rechazo := _solo_esta_maquina(request)) is not None:
        return rechazo
    if not opcionales.encendida("puente-kvm"):
        return JSONResponse({"error": "el Puente KVM está apagado en el hub"}, status_code=404)
    if (archivo.size or 0) > intercambio.LIMITE:
        return JSONResponse({"error": _pasa_del_limite()}, status_code=413)
    try:
        quedo = intercambio.guardar(archivo.filename or "archivo", _leer(archivo), carpeta)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return {"nombre": quedo.name, "bytes": quedo.stat().st_size}


@app.post("/api/reuniones/miniatura/{n}")
async def reuniones_subir_miniatura(request: Request, n: int):
    from . import reuniones
    de, rechazo = _quien_es_el_agente(request)
    if rechazo is not None:
        return rechazo
    try:
        reuniones.guardar_miniatura(n, await _cuerpo(request, reuniones.TOPE_MINIATURA), de)
    except _Demasiado:
        return _demasiado(reuniones.TOPE_MINIATURA)
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True})


# ── Subir una grabación desde otra máquina (decisión 545) ──
#
# Sólo el agente que la grabó. La llave se mira antes de leer nada del cuerpo.


async def _subir(request: Request, tope: int, hacer) -> JSONResponse:
    from . import reuniones_subida as subida
    de, rechazo = _quien_es_el_agente(request)
    if rechazo is not None:
        return rechazo
    try:
        cuerpo = await _cuerpo(request, tope)
        # En su hilo: escribir y comprobar gigas pararía el bucle, terminal incluida.
        return JSONResponse(await run_in_threadpool(hacer, subida, de, cuerpo))
    except _Demasiado:
        return _demasiado(tope)
    except subida.Rechazo as exc:
        return JSONResponse(exc.datos, status_code=exc.codigo)


@app.post("/api/reuniones/subida/{id_}/plan")
async def reuniones_subida_plan(request: Request, id_: str):
    def hacer(subida, de, cuerpo):
        try:
            datos = reuniones_mod.entender(cuerpo)
        except ValueError:
            datos = None
        return subida.plan(de, id_, datos.get("archivos") if isinstance(datos, dict) else None)
    from . import reuniones_subida
    return await _subir(request, reuniones_subida.TOPE_PLAN, hacer)


@app.post("/api/reuniones/subida/{id_}/parte")
async def reuniones_subida_parte(request: Request, id_: str, ruta: str = "", desde: int = 0):
    from . import reuniones_subida
    return await _subir(request, reuniones_subida.PARTE,
                        lambda subida, de, cuerpo: subida.parte(de, id_, ruta, desde, cuerpo))


@app.post("/api/reuniones/subida/{id_}/cerrar")
async def reuniones_subida_cerrar(request: Request, id_: str):
    return await _subir(request, 1024, lambda subida, de, _: subida.cerrar(de, id_))


@app.get("/navegante")
def navegante_vista(request: Request, aviso: str = ""):
    """El navegador que maneja Claude: contestar lo que pide y ver qué hizo."""
    return _vista(request, "navegante.html", {
        "n": api.navegante(), "aviso": aviso,
        "titulo": "Navegante", "seccion": "navegante"})


@app.post("/navegante/accion")
async def navegante_accion(request: Request):
    """Los botones de la pantalla: cada uno es un `nav` de una lista cerrada.

    Lo que tarda (correr un flujo) se lanza y se vuelve; la corrida aparece en
    la lista y la página se refresca sola mientras esté en curso."""
    from . import navegante
    f = dict(await request.form())
    que = str(f.pop("que", ""))
    try:
        ok, salida = navegante.hacer(que, f)
    except ValueError as exc:
        return _volver("/navegante", f"No se hizo: {exc}")
    if que in ("parar-grabacion", "componer") and ok:
        try:
            r = json.loads(salida.splitlines()[-1])
            avisos = " ".join("⚠ " + a for a in r.get("avisos", []))
            return _volver("/navegante#flujos",
                           f"Flujo guardado con {r['pasos']} pasos en {r['ruta']}. {avisos}".strip())
        except (ValueError, KeyError, IndexError):
            pass
    ultima = (salida.strip().splitlines() or [""])[-1][:300]
    return _volver("/navegante", ultima or ("Hecho." if ok else "Falló sin decir por qué."), fugaz=ok)


@app.get("/navegante/corrida")
def navegante_corrida_vista(request: Request, flujo: str = "", cuando: str = ""):
    try:
        c = api.navegante_corrida(flujo, cuando)
    except ValueError as exc:
        return _volver("/navegante", str(exc))
    return _vista(request, "navegante_corrida.html", {
        "c": c, "titulo": f"{flujo} · {cuando}", "seccion": "navegante"})


@app.get("/navegante/imagen")
def navegante_imagen(flujo: str = "", cuando: str = "", nombre: str = ""):
    """Las capturas de una corrida. Confinadas a su carpeta: los tres trozos se
    validan antes de ser ruta (ver `navegante.imagen`)."""
    from . import navegante
    try:
        return FileResponse(navegante.imagen(flujo, cuando, nombre), media_type="image/png")
    except ValueError:
        return PlainTextResponse("no existe", status_code=404)


@app.post("/navegante/responder")
async def navegante_responder(request: Request):
    """La respuesta del dueño a una petición pausada por el guardián.

    🔴 Es el único sitio desde el que se aprueba además de la terminal del
    dueño: la sesión de Claude que pidió no puede (deny en su proyecto), igual
    que el orquestador no se concede alcance (decisión 256)."""
    from . import navegante
    f = await request.form()
    aprobar = str(f.get("aprobar") or "") == "si"
    try:
        d = navegante.responder(str(f.get("id") or ""), aprobar)
    except ValueError as exc:
        return _volver("/navegante", f"No se contestó: {exc}")
    return _volver("/navegante", f"{'Permitida' if aprobar else 'Denegada'}: {d.get('accion')}.", fugaz=True)


@app.post("/orquestador/reanudar")
async def orquestador_reanudar(request: Request):
    formulario = await request.form()
    tarea_id = str(formulario.get("tarea_id") or "")
    try:
        r = orquestador.reanudar(tarea_id, str(formulario.get("nota") or ""))
    except ValueError as exc:
        return _volver(f"/orquestador?tarea={quote(tarea_id)}", f"No se reanudó: {exc}")
    if r["en_cola"]:
        return _volver(f"/orquestador?tarea={quote(tarea_id)}",
                       "Vuelve a la cola: sigue cuando acabe la que está en curso.", fugaz=True)
    return _volver("/orquestador", "Reanudada: el orquestador sigue en el próximo latido.", fugaz=True)


@app.post("/orquestador/permiso")
async def orquestador_permiso(request: Request):
    """🔴 El único sitio donde se conceden permisos al orquestador (decisión 256).

    Ninguna orden de `./orq` escribe aquí. Un guardrail `never` en projects.yml
    gana siempre, se ponga aquí lo que se ponga (regla dura 7).
    """
    formulario = await request.form()
    proyecto_id = str(formulario.get("proyecto_id") or "")
    nivel = str(formulario.get("nivel") or "")
    con = conexion()
    try:
        proyecto = api.obtener_proyecto(con, proyecto_id)
        if not proyecto:
            return _volver("/orquestador/permisos", f"No existe el proyecto «{proyecto_id}».")
        # La pantalla ni ofrece el selector, pero el servidor no puede fiarse
        # de eso: guardar y contestar «Guardado» sobre un `never` engaña,
        # aunque luego `nivel_de` no lo aplique (regla dura 7).
        if proyecto.get("guardrail") == "never" and nivel != "nada":
            return _volver(
                "/orquestador/permisos",
                f"«{proyecto_id}» tiene guardrail never en projects.yml: el "
                "orquestador no llega ahí. Cámbialo primero allí si quieres darle nivel.")
    finally:
        con.close()
    try:
        orquestador.fijar_nivel(proyecto_id, nivel)
    except ValueError as exc:
        return _volver("/orquestador/permisos", f"No se cambió: {exc}")
    return _volver("/orquestador/permisos", f"Guardado: {proyecto_id} en «{nivel}».", fugaz=True)


@app.post("/orquestador/audio")
def orquestador_audio(audio: UploadFile = File(...)):
    """Pasa a texto lo que se grabó. Devuelve el texto; no manda nada.

    `def` y no `async def`: transcribir tarda segundos y bloquearía el bucle
    de eventos entero —la terminal incluida—. FastAPI lo corre en su pool.
    """
    from . import transcribir

    try:
        texto = orquestador.transcribir_audio(audio.file.read(orquestador.LIMITE_AUDIO + 1), audio.filename or "audio.webm")
    except (ValueError, transcribir.SinTranscriptor, transcribir.NoSeEntendio) as exc:
        return JSONResponse({"ok": False, "error": str(exc)})
    return JSONResponse({"ok": True, "texto": texto})


@app.post("/api/voz")
def api_voz(audio: UploadFile = File(...), idioma: str = Form("es"), origen: str = Form("")):
    """Dictar en la terminal: devuelve el texto y no manda nada (decisión 295).

    `def` y no `async def`, como `/orquestador/audio`: transcribir tarda
    segundos y bloquearía el bucle de eventos, terminal incluida.

    Mide cada dictado y lo deja en UNA línea del journal (C-0246). El código
    HTTP sigue siendo 200 aunque falle: los tres clientes leen `ok` del JSON
    y la línea dice el `resultado`. Sin el texto, nunca (regla dura 22).
    """
    import time

    from . import transcribir

    medidas: dict = {"origen": transcribir.origen_valido(origen), "resultado": "fallo"}
    t0 = time.perf_counter()
    try:
        # El archivo y no sus bytes: hasta 200 MB, que van de disco a disco.
        texto = transcribir.dictado(audio.file, audio.filename or "audio.webm", idioma, medidas)
        medidas["resultado"] = "ok"
        medidas["caracteres"] = len(texto)
        respuesta = {"ok": True, "texto": texto}
    except (ValueError, transcribir.SinTranscriptor, transcribir.NoSeEntendio) as exc:
        respuesta = {"ok": False, "error": str(exc)}
        if isinstance(exc, transcribir.NoSeEntendio):
            medidas["resultado"] = "nada"
            # No haber oído palabras (una tos, una puerta) no es un fallo: el
            # modo voz pregunta y sigue escuchando en vez de pausarse (C-0286).
            respuesta["nada"] = True
        elif medidas.get("guardado"):
            # Que sepa que no lo perdió y dónde está (C-0621).
            respuesta["error"] += (f". Tu audio está guardado {transcribir.DICTADO_CADUCA_DIAS} días en "
                                   f"{config.HUB_HOME / 'voz' / medidas['guardado']}")
    medidas["ms_total"] = round((time.perf_counter() - t0) * 1000)
    print(transcribir.linea_de_medidas(medidas), flush=True)
    return JSONResponse({**respuesta, "medidas": {k: v for k, v in medidas.items() if k != "caracteres"}})


@app.get("/voz/banco")
def voz_banco(request: Request, aparato: str = ""):
    """El banco de dictado (C-0312): una frase cada vez, para leerla en voz
    alta y medir después qué Whisper entiende mejor a quien lo usa."""
    return _vista(request, "banco_dictado.html", {"b": api.banco_dictado(aparato or None),
                                                  "titulo": "Banco de dictado", "seccion": "banco"})


@app.post("/api/voz/banco")
def api_voz_banco(audio: UploadFile = File(...), frase: str = Form(...), aparato: str = Form(...),
                  texto: str = Form(""), micro: str = Form("")):
    """Guarda una toma del banco con su referencia. **No transcribe**: grabar
    no necesita Whisper ni GPU (C-0312). `def`: escribe en disco. El `Origin`
    lo mira el middleware, como en todo POST."""
    from . import banco_dictado, transcribir

    try:
        ajustes = json.loads(micro) if micro else {}
    except ValueError:
        ajustes = {}
    try:
        progreso = banco_dictado.guardar(aparato, frase, audio.file.read(transcribir.LIMITE_AUDIO + 1),
                                         audio.filename or "audio.webm", ajustes, esperado=texto or None)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)})
    return JSONResponse({"ok": True, "progreso": progreso})


def _volver_al_banco(aparato: str, aviso: str, fugaz: bool = False):
    from . import banco_dictado
    destino = f"/voz/banco?aparato={aparato}" if aparato in banco_dictado.APARATOS else "/voz/banco"
    return _volver(destino, aviso, fugaz=fugaz)


@app.post("/voz/banco/borrar")
def voz_banco_borrar(frase: str = Form(...), aparato: str = Form(...)):
    from . import banco_dictado

    try:
        quitada = banco_dictado.borrar(aparato, frase)
    except ValueError as exc:
        return _volver_al_banco(aparato, str(exc))
    return _volver_al_banco(aparato, "Borrada: vuelve a grabarla cuando quieras." if quitada
                            else "Esa frase no tenía nada grabado en este aparato.", fugaz=quitada)


@app.post("/voz/banco/anadir")
def voz_banco_anadir(aparato: str = Form("")):
    """Las frases que trajo el hub después de congelarse la lista (C-0594):
    detrás de las que hay, sin tocar lo grabado. El `Origin`, el middleware."""
    import yaml

    from . import banco_dictado

    try:
        faltan = banco_dictado.por_anadir()
        n = banco_dictado.sembrar({"frases": faltan}, anadir=True) if faltan else 0
    except (ValueError, OSError, yaml.YAMLError) as exc:
        return _volver_al_banco(aparato, f"No se añadieron: {exc}")
    return _volver_al_banco(aparato, f"Añadidas {n} frases: están al final de la lista." if n
                            else "Ya estaban todas.", fugaz=True)


@app.post("/voz/banco/vaciar")
def voz_banco_vaciar(aparato: str = Form(...)):
    """Quita lo grabado en UN aparato; la lista y las medidas se quedan."""
    from . import banco_dictado

    try:
        n = banco_dictado.vaciar(aparato)
    except ValueError as exc:
        return _volver_al_banco(aparato, str(exc))
    return _volver_al_banco(aparato, f"Vaciado: {n} grabaciones menos.", fugaz=True)


@app.post("/api/voz/calentar")
def api_voz_calentar():
    """Al empezar a grabar, que el Whisper cargado se vaya cargando (C-0292).

    No transcribe nada ni recibe audio: arranca el servidor si no está, y la
    frase que se está dictando ya no va por el camino frío. `def`, como
    `/api/voz`: lanzar el servidor toca disco. El `Origin` lo mira el
    middleware, como en todo POST."""
    from . import transcribir

    try:
        estado = transcribir.calentar()
    except Exception as exc:  # noqa: BLE001 — calentar es un adelanto: el dictado sigue igual sin él
        # En voz alta (regla 21): un `encargos.yml` roto o una carpeta sin
        # permisos se verían aquí y en ningún otro sitio hasta el dictado.
        print(f"[voz] no se pudo calentar el Whisper: {exc}", flush=True)
        return JSONResponse({"ok": False, "error": str(exc)})
    return JSONResponse({"ok": True, "estado": estado})


@app.get("/api/voz/estado")
def api_voz_estado(gpu: int = 0, solo: str = ""):
    """El menú del modelo del dictado al abrirse (C-0313). `def`: lanza un
    intérprete para ver qué hay descargado y, con `gpu=1`, `nvidia-smi`:
    bajo demanda, nunca en un sondeo. `solo=eleccion`, para el rótulo al
    cargar la página: sólo lee un archivo."""
    return JSONResponse(api.voz_estado(gpu=bool(gpu), solo_eleccion=solo == "eleccion",
                                       solo_descarga=solo == "descarga"))


@app.post("/api/voz/modelo")
def api_voz_modelo(modelo: str = Form(...)):
    """Elegir el modelo del dictado o apagarlo (C-0313). Contesta cuando el
    anterior ya murió y, si hay uno nuevo, cuando ya está cargado: puede
    tardar segundos. El `Origin` lo mira el middleware, como en todo POST."""
    from . import transcribir

    try:
        estado = transcribir.elegir(modelo)
    except (ValueError, RuntimeError, OSError) as exc:
        return JSONResponse({"ok": False, "error": str(exc)})
    return JSONResponse({"ok": True, **estado})


@app.get("/api/voz/vocabulario")
def api_voz_vocabulario():
    """Las palabras por revisar del dictado, al abrirse su menú (C-0594)."""
    return JSONResponse(api.voz_vocabulario())


@app.post("/api/voz/vocabulario")
def api_voz_vocabulario_decidir(palabra: str = Form(...), propuesta: str = Form(""), que: str = Form(...)):
    """Aceptar o descartar una, la que se estaba enseñando (decisión 518). Aquí decide
    el dueño; el juez, en `secretario.juez_vocabulario`. El `Origin` lo mira el
    middleware, como en todo POST."""
    import sqlite3

    from . import vocabulario

    try:
        fuera = vocabulario.decidir(palabra, propuesta, que)
    except (ValueError, OSError, sqlite3.Error) as exc:
        return JSONResponse({"ok": False, "error": str(exc), **api.voz_vocabulario()})
    aviso = (f"Para que quepa, Whisper deja de recibir: {', '.join(fuera)}." if fuera else "")
    return JSONResponse({"ok": True, "aviso": aviso, **api.voz_vocabulario()})


def _con_vocabulario(hacer):
    """Lo que hace un botón del vocabulario, y la lista ya al día: `hacer()` devuelve
    qué decirle. Lo que falla se dice en el menú, no con un 500."""
    import sqlite3

    try:
        dicho = hacer()
    except (ValueError, OSError, sqlite3.Error) as exc:
        return JSONResponse({"ok": False, "error": str(exc), **api.voz_vocabulario()})
    return JSONResponse({"ok": True, "dicho": dicho, **api.voz_vocabulario()})


@app.post("/api/voz/vocabulario/juez")
def api_voz_vocabulario_juez(encendido: int = Form(...)):
    """Encender o apagar al juez del vocabulario (decisión 520)."""
    from . import vocabulario

    def hacer() -> str:
        vocabulario.encender_juez(bool(encendido))
        return ("Encendido. Claude la mira en unos minutos y después una vez por semana."
                if encendido else "Apagado. Lo que ya decidió se queda.")
    return _con_vocabulario(hacer)


@app.post("/api/voz/vocabulario/deshacer")
def api_voz_vocabulario_deshacer(id: int = Form(...)):
    """Lo contrario de lo que decidió el juez en una palabra (decisión 520)."""
    from . import vocabulario

    def hacer() -> str:
        d = vocabulario.deshacer(id)
        return f"«{d['palabra']}» " + ("ya no está en el dictado." if d["que"] == "aceptada"
                                       else "vuelve a la lista: decides tú.")
    return _con_vocabulario(hacer)


@app.post("/api/voz/vocabulario/aprender")
def api_voz_vocabulario_aprender():
    """Contar lo que escribió en sus conversaciones de Claude Code, en esta máquina
    (C-0594). `def`: lee los archivos de dos meses y tarda unos segundos."""
    from . import vocabulario

    def hacer() -> str:
        r = vocabulario.aprender_de_conversaciones()
        return f"Leídos {r['mensajes']} mensajes tuyos: {r['nuevas']} palabras nuevas por revisar."
    return _con_vocabulario(hacer)


@app.post("/api/voz/descargar")
def api_voz_descargar(modelo: str = Form(...)):
    """Bajar un modelo del dictado que no está (C-0505). Vuelve en el acto: la
    descarga sigue en segundo plano y el menú pregunta cómo va. Una a la vez;
    no elige nada. El `Origin` lo mira el middleware, como en todo POST."""
    from . import transcribir

    try:
        return JSONResponse({"ok": True, "descarga": transcribir.descargar(modelo)})
    except (ValueError, OSError) as exc:
        return JSONResponse({"ok": False, "error": str(exc)})


@app.post("/archivos/terminal")
async def archivos_terminal(request: Request):
    """Abre una ventana de tmux en esa carpeta, con el comando escrito y sin Enter.

    🔴 **No ejecuta nada**, y de eso depende que el listado siga viviendo
    fuera del interruptor de la terminal (decisiones 203 y 163; el gestor de
    archivos, que escribe, sí pide la terminal desde fuera: 489): crear la
    ventana y dejar la orden escrita es el tercer caso de la regla dura 15, el
    mismo de «Restaurar». El Enter lo pone una persona.

    La carpeta se resuelve **contra las raíces indexadas** antes de tocar tmux:
    lo que llega es texto de un formulario, y abrir una ventana en una ruta que
    nadie declaró sería salirse del confinamiento por la puerta de atrás.
    """
    formulario = await request.form()
    ruta = str(formulario.get("ruta") or "").strip()
    id_comando = str(formulario.get("comando") or "").strip()
    volver = f"/archivos?ruta={quote(ruta)}"

    valores = {k.removeprefix("hueco_"): str(v) for k, v in formulario.items() if k.startswith("hueco_")}
    con = conexion()
    try:
        # La misma puerta que usa el secretario (C-0507): resolver, preparar y abrir.
        hecho = comandos.dejar_escrito(con, id_comando, valores, ruta)
    except comandos.CarpetaInvalida as exc:
        return _volver(volver, str(exc))
    except comandos.ComandoInvalido as exc:
        return _volver(volver, f"no se escribió nada: {exc}")
    except comandos.VentanaNoAbierta as exc:
        return _volver(volver, f"no se pudo abrir la ventana: {exc}")
    finally:
        con.close()
    return _volver(f"/trabajo?session={quote(hecho['session'])}")


# ───────────────────────── canal de consulta ─────────────────────────
#
# Quién puede recibir preguntas de qué proyecto, y qué ha pasado por el canal.
# 🔴 Aquí NO se manda nada: preguntar es de `hub preguntar` y del relé. Esta
# pantalla concede y audita, que son las dos cosas que sólo puede hacer él.


@app.get("/canal")
def canal_vista(
    request: Request,
    error: str = "",
    dir: str = "",
    quien: int | None = None,
    proy: str = "",
    pag: int = 1,
    psit: str = "",
    pproy: str = "",
):
    """La matriz de permisos y el registro de todo lo que entra y sale.

    Los filtros del registro van por la URL y no por JavaScript: así una vista
    filtrada se puede guardar, compartir y recargar, y la página sigue siendo
    HTML servido (decisión 23).
    """
    con = conexion()
    try:
        datos = api.canal(con, direccion=dir, quien=quien, proyecto=proy, pagina=pag,
                          situacion=psit, proyecto_preguntas=pproy)
        return _vista(request, "canal.html", {
            **datos,
            # Los filtros, con el nombre que llevan en la URL: la plantilla
            # arma con ellos los enlaces que los quitan de uno en uno.
            "preg_filtros": {"psit": psit, "pproy": pproy},
            "reg_filtros": {"dir": dir, "quien": quien, "proy": proy},
            "error": error, "titulo": "Canal", "seccion": "canal",
        })
    finally:
        con.close()


def _user_id(formulario) -> int:
    """El `user_id` de un formulario del canal o de encargos.

    Con `int()` a secas, un valor que no es un número llegaba a la pantalla
    como «invalid literal for int() with base 10» (C-0176). Sigue siendo
    `ValueError`, que es lo que esas rutas ya convierten en su aviso.
    """
    crudo = str(formulario.get("user_id") or "").strip()
    try:
        return int(crudo or 0)
    except ValueError:
        raise ValueError(f"el user_id tiene que ser un número, no «{crudo}»") from None


@app.post("/canal/usuario")
async def canal_usuario(request: Request):
    """Alias, estado y nota. Dar de alta es SIEMPRE un acto suyo, y pasa aquí."""
    formulario = await request.form()
    con = conexion()
    try:
        user_id = _user_id(formulario)
        canal.editar_usuario(
            con,
            user_id,
            alias=formulario.get("alias"),
            estado=formulario.get("estado"),
            nota=formulario.get("nota"),
        )
        # Sólo se toca si esta persona pasa a serlo o deja de serlo: una casilla
        # sin marcar en OTRA ficha no puede desmarcar al dueño de golpe.
        if formulario.get("es_dueno"):
            canal.marcar_dueno(con, user_id)
        elif (actual := canal.dueno(con)) and actual["user_id"] == user_id:
            canal.marcar_dueno(con, None)
        con.commit()
    except (canal.CanalInvalido, ValueError) as exc:
        return _volver(f"/canal?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver("/canal")


@app.post("/canal/pregunta/{pregunta_id}/entregar")
async def canal_entregar(pregunta_id: int, request: Request):
    """Empuja a mano una respuesta que nació sin panel al que volver.

    El hub no adivina el destino: lo elige él viendo qué hay abierto
    (principio 9). Lo único que el hub sí decide, y en el último instante, es si
    en ese panel se puede escribir — de eso se encarga `entrega` (regla dura
    15), así que aquí no se comprueba nada que pueda cambiar antes de escribir.
    """
    formulario = await request.form()
    pane_id = str(formulario.get("pane_id") or "").strip()
    con = conexion()
    try:
        pregunta = canal.ver_pregunta(con, pregunta_id)
        if not pregunta or not pregunta["respuesta"]:
            return _volver("/canal?error=" + quote("esa pregunta todavía no tiene respuesta"))
        panel = api.panel_por_id(con, pane_id) if pane_id else None
        if panel is None:
            return _volver("/canal?error=" + quote("ese panel ya no sale en el último muestreo"))
        canal.apuntar_destino(con, pregunta_id, pane_id, panel.get("slot_id"))
        con.commit()
        entregada = rele.entregar_respuesta(con, pregunta_id)
        con.commit()
        if entregada:
            return _volver("/canal")
        # El motivo lo escribió `entrega` en `detalle`; enseñarlo es lo que
        # convierte «no se pudo» en algo que se puede arreglar.
        motivo = (canal.ver_pregunta(con, pregunta_id) or {}).get("detalle") or "no se pudo escribir en ese panel"
        return _volver("/canal?error=" + quote(motivo))
    except (canal.CanalInvalido, ValueError) as exc:
        return _volver(f"/canal?error={quote(str(exc))}")
    finally:
        con.close()


@app.post("/canal/tutorial")
async def canal_tutorial(request: Request):
    """Encola el tutorial. **No lo manda**: eso es del relé, que es quien tiene
    el token. `hub-web` no puede escribirle a nadie ni queriendo."""
    formulario = await request.form()
    con = conexion()
    try:
        canal.pedir_tutorial(con, _user_id(formulario))
        con.commit()
    except (canal.CanalInvalido, ValueError) as exc:
        return _volver(f"/canal?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver("/canal")


@app.post("/canal/permiso")
async def canal_permiso(request: Request):
    """Concede o revoca UNA acción sobre UN proyecto. No hay atajos por diseño."""
    formulario = await request.form()
    con = conexion()
    try:
        user_id = _user_id(formulario)
        proyecto_id = str(formulario.get("proyecto_id") or "")
        accion = str(formulario.get("accion") or "")
        if formulario.get("quitar"):
            canal.revocar(con, user_id, proyecto_id, accion)
        else:
            canal.conceder(con, user_id, proyecto_id, accion)
        con.commit()
    except (canal.CanalInvalido, ValueError) as exc:
        return _volver(f"/canal?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver("/canal")


@app.post("/api/pregunta")
async def api_pregunta(request: Request):
    """Registra una pregunta. **No la manda**: eso es del relé, en su vuelta.

    Separado a propósito. Si esto hablara con Telegram, `hub-web` —que expone el
    puerto y con él una shell (regla dura 8)— necesitaría el token, y la única
    razón de que el relé sea un proceso aparte es que no lo tenga.
    """
    datos = await _objeto_json(request)
    con = conexion()
    try:
        destino = str(datos.get("a") or "").strip()
        user_id = None
        if destino and destino.lower() not in ("mi", "mí", "yo", "dueño", "dueno"):
            usuario = canal.por_alias(con, destino)
            if not usuario:
                return {"ok": False, "error": f"no conozco a «{destino}»: nadie con ese alias"}
            user_id = usuario["user_id"]

        # Varias preguntas en una sola llamada son un LOTE: viajan sueltas —cada
        # una necesita su mensaje para poder casar el reply— pero **vuelven
        # juntas**, en un solo turno. El lote nace completo aquí, y por eso
        # saber si está entero es contar filas y no adivinar si vendrán más.
        textos = datos.get("textos")
        if not isinstance(textos, list) or not textos:
            textos = [str(datos.get("texto") or "")]
        lote = str(datos.get("lote") or "").strip() or None
        if len(textos) > 1 and not lote:
            lote = canal.nombre_de_lote(str(datos.get("proyecto_id") or ""))

        creadas = [
            canal.crear_pregunta(
                con,
                str(datos.get("proyecto_id") or ""),
                str(t or ""),
                user_id=user_id,
                slot_id=datos.get("slot_id"),
                pane_id=datos.get("pane_id"),
                vence_en=datos.get("vence_en"),
                lote=lote,
            )
            for t in textos
        ]
        con.commit()
        return {"ok": True, "pregunta": canal.ver_pregunta(con, creadas[0]),
                "preguntas": [canal.ver_pregunta(con, i) for i in creadas],
                "lote": lote,
                "para": "el dueño del hub" if user_id is None else destino}
    except canal.SinPermiso as exc:
        return {"ok": False, "error": str(exc)}
    except canal.CanalInvalido as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.get("/api/pregunta/{pregunta_id}")
def api_ver_pregunta(pregunta_id: int):
    con = conexion()
    try:
        pregunta = api.pregunta(con, pregunta_id)
        if not pregunta:
            return {"ok": False, "error": f"no hay ninguna pregunta {pregunta_id}"}
        return {"ok": True, "pregunta": pregunta}
    finally:
        con.close()


@app.get("/api/preguntas")
def api_preguntas(proyecto: str = "", estado: str = "", slot: int | None = None):
    con = conexion()
    try:
        return {"ok": True, "preguntas": api.preguntas(con, proyecto, estado, slot)}
    finally:
        con.close()


@app.get("/contexto")
def contexto_vista(request: Request):
    """Todo el estado, escrito para pegarlo al principio de una sesión."""
    con = conexion()
    try:
        return _vista(
            request,
            "contexto.html",
            {
                "markdown": api.contexto_markdown(con),
                "titulo": "Contexto",
                "seccion": "contexto",
            },
        )
    finally:
        con.close()


@app.get("/api/contexto")
def api_contexto(formato: str = "json"):
    """La costura de lectura del asistente y del futuro MCP (decisión 25)."""
    con = conexion()
    try:
        if formato == "md":

            return PlainTextResponse(api.contexto_markdown(con))
        return api.contexto(con)
    finally:
        con.close()


@app.get("/api/buscar")
def api_buscar(q: str = "", limite: int = 20):
    """Alimenta la paleta de comandos. Devuelve destino, no sólo coincidencia."""
    con = conexion()
    try:
        return api.buscar(con, q, limite)
    finally:
        con.close()


@app.post("/api/base/sembrar")
async def api_base_sembrar(request: Request):
    """Lanza un agente que cree la capa base dentro del proyecto.

    El hub no la escribe él: escribir dentro de otro proyecto es justo lo que
    `CLAUDE.md` prohíbe. Propone el prompt y el agente, que sí corre ahí, decide.
    """
    cuerpo = await _objeto_json(request)
    proyecto_id = cuerpo.get("proyecto_id", "")
    con = conexion()
    try:
        prompt = cuerpo.get("prompt") or api.capa_base(con, proyecto_id).get("prompt_sembrar", "")
        destino = agentes.lanzar(con, proyecto_id, prompt, "capa-base")
        return {"ok": True, **destino}
    except agentes.GuardrailBloqueado as exc:
        return {"ok": False, "bloqueado": True, "error": str(exc)}
    except (ValueError, RuntimeError, tmux.DestinoInvalido) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.get("/inventario")
def inventario(
    request: Request,
    tipo: str = "",
    proyecto: str = "",
    archivadas: str = "",
    ver: str = "",
):
    """Qué tienes construido, quién lo usa y qué lleva meses sin tocarse."""
    con = conexion()
    try:
        kits = api.kits(con)
        # Los kits también obedecen al filtro de proyecto. Antes se pintaban
        # todos siempre: elegir un proyecto recortaba la lista de arriba y
        # dejaba la de abajo intacta, así que el filtro parecía a medio aplicar
        # —y de hecho lo estaba. Y el arreglo de entonces preguntaba mal: ver
        # `api.kits_de`.
        if proyecto:
            kits = api.kits_de(kits, proyecto)
        return _vista(
            request,
            "inventario.html",
            {
                "inv": api.inventario(
                    con, tipo or None, proyecto or None, archivadas=bool(archivadas)
                ),
                "kits": kits,
                # El catálogo es para quien USA kits; `kits` es para quien los
                # hace. Las dos preguntas viven en la misma pestaña.
                "catalogo": api.catalogo_kits() if ver == "kits" else [],
                "aplicables": [p for p in api.listar_proyectos(con)
                               if p.get("tipo") == "proyecto" and p.get("asiento")
                               and p.get("guardrail") != "never"] if ver == "kits" else [],
                "tipo": tipo,
                "ver": ver,
                "proyecto": proyecto,
                "archivadas": archivadas,
                "titulo": "Inventario",
                "seccion": "inventario",
            },
        )
    finally:
        con.close()


@app.post("/kits/instalar")
def kits_instalar(id: str = Form(...)):
    """«Instalar» del catálogo: clona el kit en la etiqueta de su versión."""
    from . import kits as _kits
    volver = "/inventario?ver=kits#catalogo"
    try:
        destino = _kits.instalar_del_catalogo(id)
    except _kits.KitInvalido as exc:
        return _volver(volver, f"No se instaló: {exc}")
    return _volver(volver, f"Instalado en {destino}.", fugaz=True)


@app.post("/kits/aplicar")
def kits_aplicar(kit: str = Form(...), proyecto: str = Form(...), permisos: str = Form(""),
                 permisos_recordar: str = Form("")):
    """«Aplicar a…»: la misma ventana que prepara el asistente (decisión 287),
    con el encargo escrito y sin Enter. Lo lanza la persona y ve los cambios,
    pidiendo permiso o sin pedirlo, como elija (480). Síncrona a propósito:
    tmux y sqlite van al hilo aparte, no al bucle de eventos."""
    volver = "/inventario?ver=kits#catalogo"
    modo, nota = _modo_pedido({"permisos": permisos, "permisos_recordar": permisos_recordar})
    con = conexion()
    try:
        hecho, cayo = _preparar_en_modo(lambda m: agentes.preparar_kits(con, proyecto, [kit], modo=m), modo)
    except (agentes.GuardrailBloqueado, ValueError, RuntimeError, tmux.TmuxNoDisponible) as exc:
        return _volver(volver, f"No se preparó: {exc}")
    finally:
        con.close()
    return _a_la_ventana(hecho, cayo, nota)


@app.post("/kits/instalar-en-maquina")
def kits_instalar_en_maquina(id: str = Form(...)):
    """Un kit de máquina trae su instalador, un script de otro repositorio: el
    hub no lo ejecuta. Abre una ventana en su carpeta con la orden escrita y sin
    Enter —el tercer caso de la regla dura 15—, para que la lance la persona
    después de mirarlo."""
    from . import kits as _kits
    volver = "/inventario?ver=kits#catalogo"
    datos = _kits.catalogo().get(id)
    if not datos:
        return _volver(volver, f"«{id}» no está en el catálogo.")
    estado = _kits.estado_en_catalogo(id, datos, [])
    if not estado.get("instalador"):
        return _volver(volver, f"«{id}» no trae instalador propio, o aún no está instalado.")
    try:
        slots.abrir_en(estado["ruta"], f"instalar-{id}", "hub",
                       f"bash {shlex.quote(estado['instalador'])}")
    except (ValueError, RuntimeError, tmux.TmuxNoDisponible) as exc:
        return _volver(volver, f"No se abrió la ventana: {exc}")
    return _volver("/trabajo?session=hub")


@app.post("/inventario/escanear")
def inventario_escanear(medir: str = Form("")):
    """Repuebla el catálogo. Medir el uso recorre los transcripts y tarda más."""
    con = conexion()
    try:
        catalogo.escanear(con, registry.cargar(), medir=bool(medir))
        busqueda.reindexar(con)
    finally:
        con.close()
    return _volver("/inventario")


@app.post("/api/agente/lanzar")
async def api_lanzar_agente(request: Request):
    """Abre una ventana de tmux con `claude` y un prompt inicial.

    El hub no ejecuta el agente: lo pone a correr donde siempre corre el trabajo.
    """
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        destino = agentes.lanzar(
            con,
            cuerpo.get("proyecto_id", ""),
            cuerpo.get("prompt", ""),
            cuerpo.get("nombre") or "agente",
        )
        return {"ok": True, **destino}
    except agentes.GuardrailBloqueado as exc:
        return {"ok": False, "bloqueado": True, "error": str(exc)}
    except (ValueError, RuntimeError, tmux.DestinoInvalido) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.post("/api/proyecto/nuevo")
async def api_proyecto_nuevo(request: Request):
    """Crea un proyecto en blanco y lanza al agente que lo rellena.

    El hub pone la carpeta vacía, los permisos acotados a ella y el alta en su
    registro; el contenido lo escribe el agente, dentro de esa carpeta y sólo
    dentro. Así se puede pedir desde el chat sin que el asistente —que es de
    sólo lectura— escriba nada.
    """
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        hecho = agentes.crear_proyecto(
            con,
            cuerpo.get("id", ""),
            cuerpo.get("nombre", ""),
            cuerpo.get("ruta", ""),
            cuerpo.get("dominio") or "personal",
            cuerpo.get("guardrail") or "ask",
            cuerpo.get("estado_ref") or "ESTADO.md",
            # Una por línea desde el formulario. Se parte aquí y no en el JS
            # porque el mismo endpoint lo usa el CLI del asistente, y dos sitios
            # partiendo la misma cadena acaban partiéndola distinto.
            rutas=[r for r in str(cuerpo.get("rutas") or "").splitlines() if r.strip()]
            if isinstance(cuerpo.get("rutas"), str) else (cuerpo.get("rutas") or []),
        )
        return {"ok": True, **hecho}
    except agentes.CarpetaOcupada as exc:
        return {"ok": False, "ocupada": True, "error": str(exc)}
    except agentes.GuardrailBloqueado as exc:
        return {"ok": False, "bloqueado": True, "error": str(exc)}
    except (ValueError, RuntimeError, OSError, registry.YamlInvalido,
            tmux.DestinoInvalido) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.post("/api/proyecto/anexar")
async def api_proyecto_anexar(request: Request):
    """Registra un proyecto que ya existe. Sólo el alta: no toca la carpeta."""
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        return {"ok": True, **agentes.anexar_proyecto(
            con, cuerpo.get("id", ""), cuerpo.get("nombre", ""), cuerpo.get("ruta", ""),
            cuerpo.get("dominio") or "personal", cuerpo.get("guardrail") or "ask",
            cuerpo.get("estado_ref") or "", rutas=cuerpo.get("rutas"), patrones=cuerpo.get("patrones"),
            contenedores=cuerpo.get("contenedores"), tipo=cuerpo.get("tipo") or "proyecto")}
    except (ValueError, OSError, registry.YamlInvalido) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.post("/api/kit/nuevo")
async def api_kit_nuevo(request: Request):
    """Crea el repo de un kit desde la semilla y lanza al agente que lo diseña.

    Mismo reparto que crear un proyecto: el hub pone la carpeta, la semilla y el
    alta; el diseño lo escribe el agente dentro de esa carpeta y sólo dentro.
    """
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        hecho = agentes.crear_kit(
            con,
            cuerpo.get("id", ""),
            cuerpo.get("nombre", ""),
            cuerpo.get("ruta", ""),
            cuerpo.get("guardrail") or "ask",
        )
        return {"ok": True, **hecho}
    except agentes.CarpetaOcupada as exc:
        return {"ok": False, "ocupada": True, "error": str(exc)}
    except agentes.GuardrailBloqueado as exc:
        return {"ok": False, "bloqueado": True, "error": str(exc)}
    except (ValueError, RuntimeError, OSError, registry.YamlInvalido,
            tmux.DestinoInvalido) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.get("/api/inventario")
def api_inventario(tipo: str = "", proyecto: str = ""):
    con = conexion()
    try:
        return api.inventario(con, tipo or None, proyecto or None)
    finally:
        con.close()


@app.get("/api/kits/catalogo")
def api_kits_catalogo():
    """Qué kits se pueden aplicar, con lo que aporta cada uno."""
    return {"ok": True, "kits": api.catalogo_kits()}


@app.post("/api/kits/preparar")
async def api_kits_preparar(request: Request):
    """La ventana en el proyecto con el encargo escrito y sin Enter (decisión 287)."""
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        hecho = agentes.preparar_kits(con, str(cuerpo.get("proyecto") or ""),
                                      [str(i) for i in (cuerpo.get("kits") or [])])
        return {"ok": True, **hecho}
    except agentes.GuardrailBloqueado as exc:
        return {"ok": False, "bloqueado": True, "error": str(exc)}
    except (ValueError, RuntimeError, tmux.TmuxNoDisponible) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.get("/api/kits")
def api_kits():
    con = conexion()
    try:
        return api.kits(con)
    finally:
        con.close()


# ───────────────────────────── lienzos ─────────────────────────────
#
# Lo que Claude publica para que se vea aquí. La carpeta es la fuente de verdad
# (regla dura 1): estos endpoints la leen y la escriben, y no hay índice que
# mantener sincronizado.


@app.get("/api/lienzos")
def api_lienzos(proyecto: str = "", q: str = "", archivados: int = 0):
    """Los del proyecto, o los que casen con `q` en todos los proyectos.

    Buscar sale del proyecto a propósito: el panel enseña lo que tienes delante
    y buscar sirve justamente para lo que no. Y **buscar sí encuentra los
    archivados**: archivar los quita de la lista, no de la memoria.
    """
    try:
        fichas = api.lienzos(proyecto, q, archivados=bool(archivados))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    return {"ok": True, "lienzos": fichas}


@app.get("/api/lienzo/{proyecto_id}/{lienzo_id}")
def api_lienzo(proyecto_id: str, lienzo_id: str):
    try:
        ficha = api.lienzo(proyecto_id, lienzo_id)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if ficha is None:
        return JSONResponse({"ok": False, "error": "no existe"}, status_code=404)
    return {"ok": True, "lienzo": ficha}


@app.post("/api/lienzo")
async def api_lienzo_publicar(request: Request):
    """Publica un lienzo. Es lo que ejecuta `hub lienzo nuevo`.

    🔴 `SinPermiso` se devuelve como **409**, no como 400: no es una petición
    mal formada, es un conflicto con algo que ya existe y que el usuario tocó.
    El mensaje trae las dos salidas, y quien lo lee es un agente — así que tiene
    que poder decidir sin preguntar dos veces.
    """
    datos = await _objeto_json(request)
    proyecto_id = (datos.get("proyecto_id") or "").strip()
    titulo = (datos.get("titulo") or "").strip()
    if not proyecto_id or not titulo:
        return JSONResponse(
            {"ok": False, "error": "hacen falta `proyecto_id` y `titulo`"},
            status_code=400,
        )
    try:
        lienzo = lienzos.escribir(
            proyecto_id=proyecto_id,
            titulo=titulo,
            cuerpo=datos.get("cuerpo") or "",
            plantilla=(datos.get("plantilla") or "decisiones"),
            slot=datos.get("slot") or None,
            forzar=bool(datos.get("forzar")),
            revisar=bool(datos.get("revisar")),
        )
    except lienzos.SinPermiso as exc:
        return JSONResponse({"ok": False, "error": str(exc), "conflicto": True},
                            status_code=409)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    return {"ok": True, "lienzo": api.ficha_lienzo(lienzo)}


@app.post("/api/lienzo/{proyecto_id}/{lienzo_id}/archivar")
async def api_lienzo_archivar(proyecto_id: str, lienzo_id: str, request: Request):
    """Fuera de la lista, no del disco. Reversible, y siempre un acto humano
    (principio 9: el hub no poda nada por su cuenta)."""
    datos = await _objeto_json(request)
    try:
        lienzo = lienzos.archivar(proyecto_id, lienzo_id, bool(datos.get("archivar", True)))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if lienzo is None:
        return JSONResponse({"ok": False, "error": "no existe"}, status_code=404)
    return {"ok": True, "lienzo": api.ficha_lienzo(lienzo)}


@app.post("/api/lienzo/{proyecto_id}/{lienzo_id}")
async def api_lienzo_guardar(proyecto_id: str, lienzo_id: str, request: Request):
    """Guarda lo que ha editado el usuario en la web.

    No toca `publicado_en`: esa marca es de la última vez que escribió Claude, y
    es contra ella contra la que se protege la edición.

    Con `base` (la `version` que leyó el panel), si el lienzo cambió desde
    entonces contesta **409** con el de ahora y no escribe nada (C-0383): el
    panel lo repinta en vez de pisar la corrección que llegó mientras tanto.
    """
    datos = await _objeto_json(request)
    try:
        lienzo = lienzos.leer(proyecto_id, lienzo_id)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if lienzo is None:
        return JSONResponse({"ok": False, "error": "no existe"}, status_code=404)
    base = datos.get("base")
    try:
        lienzos.guardar_edicion(lienzo, datos.get("cuerpo") or "",
                                base=str(base) if base is not None else None)
    except lienzos.Conflicto as exc:
        return JSONResponse({"ok": False, "error": str(exc), "conflicto": True,
                             "lienzo": api.ficha_lienzo(lienzo, con_cuerpo=True)},
                            status_code=409)
    return {"ok": True, "lienzo": api.ficha_lienzo(lienzo, con_cuerpo=True)}


@app.delete("/api/lienzo/{proyecto_id}/{lienzo_id}")
def api_lienzo_borrar(proyecto_id: str, lienzo_id: str):
    """Borrar es del usuario (regla dura 3): el hub no poda lienzos por su cuenta."""
    try:
        borrado = lienzos.borrar(proyecto_id, lienzo_id)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if not borrado:
        return JSONResponse({"ok": False, "error": "no existe"}, status_code=404)
    return {"ok": True}


@app.get("/actualizaciones")
def actualizaciones_vista(request: Request, aviso: str = "", resolver: int = 0):
    """Qué versión tienes, si hay otra y el botón para ponerla (decisión 296).

    Al entrar se mira otra vez si lo apuntado tiene más de cinco minutos:
    quien abre esta pantalla quiere saberlo ahora, no dentro de una hora."""
    from . import version as _version

    try:
        _version.buscar_remota(cada=_version.AL_ENTRAR)
    except Exception as exc:  # noqa: BLE001 — sin red se enseña lo último que se supo
        print(f"[actualizaciones] no se pudo mirar la versión publicada: {exc}", flush=True)
    return _vista(request, "actualizaciones.html", {
        **api.actualizaciones(), "aviso": aviso, "resolver": bool(resolver),
        "titulo": "Actualizaciones", "seccion": "actualizaciones",
    })


@app.get("/incidencia")
def incidencia_vista(request: Request, tipo: str = "fallo", titulo: str = "", de: str = ""):
    """Contar un fallo o una idea a quien mantiene el hub (C-0468, decisión 445).

    Sin POST, a propósito: el texto lo arma el navegador y lo manda la
    persona desde GitHub con su cuenta, o lo copia. `tipo`, `titulo` y `de`
    sólo rellenan la pantalla; un `tipo` o un `de` que no se conocen se
    ignoran."""
    from . import incidencias

    con = conexion()
    try:
        datos = api.incidencia(con, interfaz=_interfaz_de(request),
                               navegador=request.headers.get("user-agent"), de=de or None)
    finally:
        con.close()
    return _vista(request, "incidencia.html", {
        "inc": datos, "tipo": tipo if tipo in incidencias.TIPOS else "fallo",
        "titulo_pedido": incidencias.titulo(titulo),
        "titulo": "Contar un fallo o una idea", "seccion": "incidencia",
    })


@app.post("/actualizaciones/comprobar")
def actualizaciones_comprobar():
    from . import version as _version

    datos = _version.buscar_remota(forzar=True)
    if datos is None:
        return _volver("/actualizaciones", "No se buscan versiones: este clon no tiene remoto o "
                                           "HUB_BUSCAR_VERSIONES=0.")
    if datos.get("error"):
        return _volver("/actualizaciones", f"No se pudo mirar: {datos['error']}")
    return _volver("/actualizaciones", f"Comprobado: la última publicada es la {datos.get('ultima')}.",
                   fugaz=True)


@app.post("/actualizaciones/modelos")
def actualizaciones_modelos(seguir: str = Form(...)):
    """Usar el modelo más nuevo de cada familia, o los que trae el hub (519)."""
    from . import modelos

    if seguir not in ("si", "no"):
        return _volver("/actualizaciones", "No se cambió nada: no se entendió qué modelos querías.")
    try:
        modelos.seguir(seguir == "si")
    except OSError as exc:
        return _volver("/actualizaciones#modelos", f"No se cambió nada: no se pudo guardar ({exc.strerror or exc}).")
    return _volver("/actualizaciones#modelos",
                   "Desde ahora se usa el modelo más nuevo que conozca tu Claude Code." if seguir == "si"
                   else "Desde ahora se usan los modelos que trae el hub.", fugaz=True)


@app.post("/actualizaciones/aplicar")
def actualizaciones_aplicar(sin_bajar: str = Form("")):
    """El botón: `actualizar.sh` entero, fuera de este proceso (decisión 296)."""
    from . import actualizacion

    if actualizacion.cambios_locales():
        return _volver("/actualizaciones", "No se actualizó: hay cambios sin guardar en el código del "
                                           "hub. Mira arriba qué hacer con ellos.")
    try:
        actualizacion.lanzar(sin_bajar=bool(sin_bajar))
    except RuntimeError as exc:
        return _volver("/actualizaciones?resolver=1#resolver", f"No se lanzó: {exc}")
    return _volver("/actualizaciones")


@app.get("/api/actualizacion")
def api_actualizacion():
    """Lo que lee la pantalla mientras actualiza, también al volver del reinicio."""
    return {"ok": True, **api.actualizacion()}


@app.get("/guia")
def guia_vista(request: Request):
    """Por dónde empezar, y qué hay en cada pantalla."""
    con = conexion()
    try:
        return _vista(request, "guia.html", {
            "g": api.guia(con), "inf": api.informes_fallos(), "titulo": "Guía", "seccion": "guia",
            # Un permiso experimental sólo se enciende desde la PC (C-0526).
            "desde_casa": _desde_casa(request),
        })
    finally:
        con.close()


# ── Informes de fallos (C-0510, decisiones 476 y 495) ────────────────────────
#
# Todo desde la Guía y con un botón: activar el envío (pide el alta y lo
# enciende, C-0548), mandar uno (exactamente el que se ve), descartarlo y
# desactivar. El `Origin` lo mira el middleware, como en todo POST.

_VOLVER_INFORMES = "/guia#informes-fallos"


@app.post("/informes-fallos/activar")
def informes_fallos_activar():
    try:
        datos = informes.activar()
    except informes.EnvioFallido as exc:
        return _volver(_VOLVER_INFORMES, f"No se activó: {exc}.")
    except OSError as exc:
        return _volver(_VOLVER_INFORMES, f"No se pudo guardar el alta: {exc}")
    servidor = urlsplit(datos["url"]).hostname
    return _volver(_VOLVER_INFORMES, f"Activado: los fallos se mandan solos a {servidor}. Gracias.", fugaz=True)


@app.post("/informes-fallos/baja")
def informes_fallos_baja():
    revocada = informes.dar_de_baja()
    detalle = "" if revocada else " (el servidor no contestó; aquí ya está borrada)"
    return _volver(_VOLVER_INFORMES, f"Desactivado: ya no se manda nada{detalle}.", fugaz=True)


@app.post("/informes-fallos/enviar")
def informes_fallos_enviar(id: str = Form(""), visto: str = Form("")):
    try:
        informes.enviar(id, visto=visto or None)
    except (informes.EnvioFallido, ValueError) as exc:
        return _volver(_VOLVER_INFORMES, f"No se mandó: {exc}.")
    return _volver(_VOLVER_INFORMES, "Mandado. Gracias: así se arregla antes.", fugaz=True)


@app.post("/informes-fallos/descartar")
def informes_fallos_descartar(id: str = Form("")):
    try:
        informes.descartar(id)
    except ValueError as exc:
        return _volver(_VOLVER_INFORMES, f"No se descartó: {exc}.")
    return _volver(_VOLVER_INFORMES, "Descartado: no se manda.", fugaz=True)


@app.get("/api/guia")
def api_guia():
    con = conexion()
    try:
        return api.guia(con)
    finally:
        con.close()


@app.get("/trabajo")
def trabajo(
    request: Request,
    slot: int | None = None,
    session: str = "",
    ventana: int | None = None,
):
    """El espacio de trabajo: slots a la izquierda, terminal en medio, nota a la derecha."""
    con = conexion()
    try:
        sesiones = api.sesiones_tmux()
        # Entrar por `?session=` sin decir ventana es lo normal desde la bandeja
        # y desde el panorama. Se le pregunta a tmux cuál está activa: sin eso,
        # el servidor no sabe qué ventana se está mirando y no puede ni resolver
        # su slot ni ofrecer vincularla — y elegir la primera escribiría la nota
        # en el trabajo equivocado.
        if session and ventana is None:
            ventana = api.ventana_activa(session)
        ctx = api.contexto_trabajo(con, slot, session or None, ventana)
        # 🔴 «Si no hay sesión, enseña la primera» vale para entrar a /trabajo
        # sin pedir nada, y SÓLO para eso. Con un slot pedido a mano y sin
        # ventana abierta, ponía debajo la primera sesión de la lista: la barra
        # decía «test-formato» —el slot de personal-test— y la terminal que
        # cargaba era `114`, una ventana suelta de otra carpeta que no tiene
        # nada que ver con ese slot. Y como esa misma ventana sale en la bandeja
        # como no vinculada, acababa en dos sitios diciendo cosas contrarias.
        #
        # Un slot sin ventana tiene una respuesta honesta —«no hay ninguna
        # abierta, ábrela»— y prestarle la terminal de otro no lo es.
        # Se mira el slot RESUELTO y no el parámetro: un `?slot=` que ya no
        # existe —la página llevaba horas abierta y se borró— no tiene nombre
        # que enseñar en la barra, así que ahí no hay nada que contradecir y el
        # respaldo sigue siendo lo mejor que se puede hacer.
        #
        # Y con su ventana activa, como al entrar por `?session=` (C-0350): sin
        # ella la cabecera nombraba la sesión, la terminal abría su ventana y
        # el selector del teléfono, sin nada que marcar, enseñaba otra cosa.
        if not ctx["session"] and sesiones and not ctx["slot"]:
            primera = sesiones[0]["session"]
            ctx = api.contexto_trabajo(con, None, primera, api.ventana_activa(primera))
        # La barra lista VENTANAS sueltas, una por fila. Por sesión, una
        # medio organizada salía arriba bajo su slot y abajo como pendiente:
        # dos sitios diciendo cosas distintas de la misma cosa.
        sueltas, tapadas = api.bandeja_de_ventanas(con, sesiones, ctx["paneles"])
        return _vista(
            request,
            "trabajo.html",
            {
                **ctx,
                "sueltas": sueltas,
                "ocultas": tapadas,
                # Lo que lleva dos semanas sin uso, shells y Claude, para
                # ofrecer cerrarlo (C-0565). Ofrecer: cerrar es su botón.
                "quietas": api.ventanas_sin_uso(con, ctx["paneles"]),
                "slot_id": slot,
                "ancho_completo": True,
                "seccion": "trabajo",
                "cierre_sin_sesion": CIERRE_SIN_SESION,
                "cierre_sin_aparato": CIERRE_SIN_APARATO,
                "cierre_terminal_cerrada": CIERRE_TERMINAL_CERRADA,
                "titulo": (ctx["slot"] or {}).get("nombre") or ctx["session"] or "Trabajo",
            },
        )
    finally:
        con.close()


@app.get("/terminal")
def terminal_vista(session: str = ""):
    destino = f"/trabajo?session={session}" if session else "/trabajo"
    return RedirectResponse(destino, status_code=307)


@app.post("/api/slot/{slot_id}/nota")
async def api_guardar_nota(slot_id: int, request: Request):
    """Autoguardado de la nota desde la vista de trabajo."""
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        api.guardar_nota(con, slot_id, cuerpo.get("nota", ""))
        return {"ok": True}
    finally:
        con.close()


@app.get("/api/trabajo/pulso")
def api_pulso_trabajo(notas: str = ""):
    """El latido de la vista de trabajo: estado de los slots y notas frescas.

    `notas` es una lista de ids separados por coma —los del panel derecho—. Se
    filtra a dígitos aquí y no en el modelo: lo que llega de la URL no se pasa a
    una consulta sin mirarlo, aunque el parámetro sea de la propia página.
    """
    ids = [int(x) for x in notas.split(",") if x.strip().isdigit()]
    con = conexion()
    try:
        return api.pulso_trabajo(con, ids)
    finally:
        con.close()


@app.get("/ventanita")
def ventanita(request: Request):
    """«Agentes» a solas, para la ventana flotante (529). Lo pide todo por
    `/api/agentes`, como la hoja de Trabajo."""
    return _vista(request, "ventanita.html", {"titulo": "Agentes", "rail": {}})


@app.get("/api/agentes")
def api_agentes():
    """El panel «Agentes» de Trabajo (C-0604). Lo pide mientras se mira."""
    con = conexion()
    try:
        return api.agentes(con)
    finally:
        con.close()


@app.get("/api/agentes/apagar")
def api_agentes_plan(clave: str = ""):
    """Qué caería al apagar una cosa: lo que se enseña antes de confirmar."""
    try:
        return {"ok": True, **recursos.plan_de_apagado(clave)}
    except (recursos.NoSeApaga, recursos.NoSePuede, OSError) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/agentes/apagar")
async def api_agentes_apagar(request: Request):
    """Apaga lo que el dueño vio y confirmó, y nada más (526)."""
    cuerpo = await _objeto_json(request)
    try:
        # Fuera del bucle: espera hasta cuatro segundos a que se vaya.
        return {"ok": True, **await run_in_threadpool(
            recursos.apagar, str(cuerpo.get("clave") or ""), firma=str(cuerpo.get("firma") or ""),
            todo=cuerpo.get("todo") is True)}
    except (recursos.NoSeApaga, recursos.NoSePuede, OSError) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/agentes/quedarse")
async def api_agentes_quedarse(request: Request):
    """«Que se quede», o que ya no (526)."""
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        recursos.quedarse(con, str(cuerpo.get("clave") or ""), cuerpo.get("si") is not False)
        return {"ok": True}
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.post("/api/agentes/reparto")
async def api_agentes_reparto(request: Request):
    """Cuánta RAM y cuántos hilos les deja a sus sesiones de Claude (530)."""
    cuerpo = await _objeto_json(request)

    def entero(clave: str) -> int | None:
        valor = cuerpo.get(clave)
        if valor is not None and (not isinstance(valor, int) or isinstance(valor, bool)):
            raise reparto.NoSePuede("Eso no es una cantidad.")
        return valor

    def hacer():
        con = conexion()
        try:
            return reparto.poner(con, ram_mb=entero("ram_mb"), hilos=entero("hilos"), aunque=cuerpo.get("aunque") is True)
        finally:
            con.close()

    try:
        # systemd puede tardar unos segundos
        return {"ok": True, "nota": await run_in_threadpool(hacer)}
    except reparto.Apretado as exc:
        return {"ok": False, "confirma": True, "error": str(exc)}
    except reparto.NoSePuede as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/equipos")
def pantalla_equipos(request: Request):
    """El organigrama de las sesiones (531). Todo lo pide `equipos.js`."""
    return _vista(request, "equipos.html", {"titulo": "Equipos", "seccion": "equipos", "ancho_completo": True})


@app.get("/api/equipos")
def api_equipos():
    con = conexion()
    try:
        return api.organigrama(con)
    finally:
        con.close()


@app.post("/api/equipos")
async def api_equipos_guardar(request: Request):
    """El organigrama entero, como lo dejó el dueño (531)."""
    cuerpo = await _objeto_json(request)

    def reflejar(con):
        if nombre_sesion.proyectar(con):
            _mirar_tmux(con, "poner los nombres")

    def hacer():
        con = conexion()
        try:
            d = reparto.guardar(con, cuerpo)
            # Ya está guardado: si lo que sigue falla, lo repite el latido.
            for paso in (mensajeria.publicar, reparto.pesar, semana.publicar, cupo.publicar, reflejar):
                try:
                    paso(con)
                except Exception as exc:  # noqa: BLE001
                    print(f"[web] tras guardar el organigrama: {exc}", flush=True)
            return {"ok": True, "version": d["version"]}
        except equipos.NoVale as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            con.close()

    # `pesar` le habla a systemd, que puede tardar.
    return await run_in_threadpool(hacer)


@app.post("/api/equipos/cumplir")
async def api_equipos_cumplir(request: Request):
    """Si las sesiones hacen caso al organigrama: «no», «observa» o «aplica» (532).

    🔴 Encenderlo, sólo desde la PC, igual que `declara`: es algo que corre en
    todas sus sesiones, y al aplicar cambia qué mensajes aceptan."""
    modo = (await _objeto_json(request)).get("modo")
    if modo not in ("no", "observa", "aplica"):
        return {"ok": False, "error": "Eso no se entiende."}
    if modo != "no" and not _desde_casa(request):
        return {"ok": False, "error": "Esto sólo se enciende desde la PC donde corre el hub."}

    def hacer():
        con = conexion()
        try:
            if modo == "no":
                ajustes_claude.quitar("equipos")
            else:
                # Antes el archivo que el freno: sin él, aplicar lo niega todo.
                mensajeria.publicar(con, estrena=True)
                ajustes_claude.poner("equipos", aplica=modo == "aplica")
            return {"ok": True}
        except (ajustes_claude.NoSeEntiende, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            con.close()

    # Al encender se le pregunta la versión a `claude`, que puede no contestar.
    return await run_in_threadpool(hacer)


@app.post("/api/semana")
async def api_semana(request: Request):
    """El límite general de la semana de Claude, o si se les dice a sus sesiones (533).

    🔴 Empezar a decírselo, sólo desde la PC, como `cumplir`: es un hook en
    todas sus sesiones."""
    cuerpo = await _objeto_json(request)
    avisa = cuerpo.get("avisa")
    if avisa is True and not _desde_casa(request):
        return {"ok": False, "error": "Esto sólo se enciende desde la PC donde corre el hub."}

    def hacer():
        con = conexion()
        try:
            if isinstance(avisa, bool):
                # Antes el archivo que el hook, para que no empiece callado.
                semana.publicar(con)
                ajustes_claude.poner("semana") if avisa else ajustes_claude.quitar("semana")
            elif isinstance(cuerpo.get("parar"), bool):
                semana.parar(con, cuerpo["parar"])
                semana.publicar(con)
            elif not {"blando", "duro"} <= cuerpo.keys():
                return {"ok": False, "error": "Eso no se entiende."}
            else:
                semana.poner(con, semana.TODO, cuerpo["blando"], cuerpo["duro"])
                semana.publicar(con)
            return {"ok": True}
        except (semana.NoVale, ajustes_claude.NoSeEntiende, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            con.close()

    # Al encender se le pregunta la versión a `claude`, que puede no contestar.
    return await run_in_threadpool(hacer)


@app.post("/api/cupo")
async def api_cupo(request: Request):
    """Si se frena al subagente que no cabe en la memoria (539). 🔴 Encenderlo,
    sólo desde la PC, como `cumplir`."""
    avisa = (await _objeto_json(request)).get("avisa")
    if not isinstance(avisa, bool):
        return {"ok": False, "error": "Eso no se entiende."}
    if avisa and not _desde_casa(request):
        return {"ok": False, "error": "Esto sólo se enciende desde la PC donde corre el hub."}

    def hacer():
        con = conexion()
        try:
            cupo.publicar(con)      # antes que el hook, para que no empiece callado
            ajustes_claude.poner("cupo") if avisa else ajustes_claude.quitar("cupo")
            return {"ok": True}
        except (ajustes_claude.NoSeEntiende, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            con.close()

    # Al encender se le pregunta la versión a `claude`, que puede no contestar.
    return await run_in_threadpool(hacer)


@app.post("/api/juego")
async def api_juego(request: Request):
    """«Voy a jugar» y «Ya terminé» (538). Desde cualquier aparato suyo: no
    cierra nada, y se quita solo."""
    si = (await _objeto_json(request)).get("si")
    if not isinstance(si, bool):
        return {"ok": False, "error": "Eso no se entiende."}

    def hacer():
        con = conexion()
        try:
            juego.poner(con, si)
            cupo.publicar(con)
            try:
                if si and not reparto.puede_hilos():
                    return "Listo: aparto memoria para tu juego. El procesador no se le puede limitar aquí."
                if si:
                    reparto.asegurar_grupo()        # sin lanzador no existe, y los hilos no se limitarían (547)
                reparto.cumplir(con, ya=True)
                return ""
            except reparto.NoSePuede:
                return "Listo: aparto memoria para tu juego. El procesador no se le puede limitar aquí."
            except OSError:     # lo repite el latido
                return "Guardado. Lo del procesador se pone en cuanto conteste el sistema."
        finally:
            con.close()

    try:
        return {"ok": True, "nota": await run_in_threadpool(hacer)}
    except juego.NoSePuede as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/vigilancia")
async def api_vigilancia(request: Request):
    """Qué hace el hub si una sesión se pasa de su RAM (536). 🔴 Subirlo, sólo
    desde la PC; bajarlo o apagarlo, desde cualquier sitio."""
    modo = (await _objeto_json(request)).get("modo")

    def hacer():
        con = conexion()
        try:
            orden = reparto.VIGILAR
            sube = modo in orden and orden.index(modo) > orden.index(reparto.vigilancia(con))
            if sube and not _desde_casa(request):
                return {"ok": False, "error": "Esto sólo se enciende desde la PC donde corre el hub."}
            # Al subir, primero lo que puede fallar: nunca cerrar sin poder decirlo.
            # Al bajar, primero dejar de cerrar.
            if sube:
                ajustes_claude.poner("ram")
            reparto.poner_vigilancia(con, modo)
            if modo == "apagado":
                ajustes_claude.quitar("ram")
            return {"ok": True}
        except (equipos.NoVale, ajustes_claude.NoSeEntiende, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            con.close()

    # Al encender se le pregunta la versión a `claude`, que puede no contestar.
    return await run_in_threadpool(hacer)


@app.post("/api/agentes/declara")
async def api_agentes_declara(request: Request):
    """Pone o quita el hook y la regla del hub en Claude Code (528).

    🔴 Poner, sólo desde la PC: es añadir algo que corre en todas sus
    sesiones. Quitar, desde cualquier sitio, como lo experimental (489)."""
    si = (await _objeto_json(request)).get("si") is True
    if si and not _desde_casa(request):
        return {"ok": False, "error": "Esto sólo se pone desde la PC donde corre el hub."}
    try:
        limpio = ajustes_claude.poner() if si else ajustes_claude.quitar("encendido")
        return {"ok": True, "aviso": "Tu hub.md se queda en las reglas de Claude Code: lo habías cambiado." if limpio is False else ""}
    except (ajustes_claude.NoSeEntiende, OSError) as exc:
        return {"ok": False, "error": str(exc)}


@app.get("/api/sesion/{session}/ventanas")
def api_ventanas(session: str, slot: int | None = None):
    """🔴 Pasa por `api.py` y ya no por `tmux` a pelo.

    Llamar a `tmux.listar_ventanas` desde aquí era un camino de lectura paralelo
    —lo que `CLAUDE.md` llama defecto en su primera regla— y tenía consecuencia
    visible: tmux no sabe de slots, así que la franja de pestañas no podía decir
    que una ventana no es del slot que la cabecera anuncia.
    """
    con = conexion()
    try:
        return api.ventanas_de_sesion(con, session, slot)
    except tmux.DestinoInvalido:
        return []
    finally:
        con.close()


@app.post("/api/sesion/{session}/ventanas")
async def api_nueva_ventana(session: str, request: Request):
    cuerpo = await _objeto_json(request)
    # Antes que el error crudo de tmux: «can't find session» dentro de la línea
    # de comandos entera no es lo que hay que leer en un cuadro de diálogo, y
    # este caso —cerrar la última ventana mata la sesión— es el que pasa.
    try:
        # 🔴 Dentro del `try`: `existe_sesion` valida el nombre, y un destino
        # inválido tiene que salir como el error de siempre y no como un 500.
        if not tmux.existe_sesion(session):
            return {"ok": False,
                    "error": f"la sesión «{session}» ya no existe en tmux — se habrá "
                             "cerrado su última ventana. Vuelve a abrirla desde su slot."}
        # Con slot, la ventana nace atada a él, igual que con «+ Ventana» del
        # raíl: abierta desde un slot es de ese slot. Antes este «+» sólo
        # usaba su carpeta, y la ventana salía suelta en «Sin organizar» (23-oct).
        slot_id = cuerpo.get("slot")
        if isinstance(slot_id, int) and slot_id > 0:
            con = conexion()
            try:
                slot = api.obtener_slot(con, slot_id)
                if slot and slot["status"] == "activo":
                    # Abrir ya deja tomada la muestra (C-0426).
                    slots.abrir(con, slot_id, session=session)
                    return {"ok": True}
            finally:
                con.close()
        # Un nombre que llega aquí lo escribió quien usa el hub: cuenta como
        # suyo y manda sobre el título (C-0479, `tmux.etiqueta_de_ventana`).
        tmux.nueva_ventana(session, cuerpo.get("ruta") or None, cuerpo.get("nombre") or None,
                           a_mano=bool(cuerpo.get("nombre")))
    except (tmux.DestinoInvalido, tmux.TmuxNoDisponible, RuntimeError, ValueError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True}


def _cerrar_ventana(pane_id: str, servidor: str | None) -> tuple[bool, str]:
    """Cierra la ventana de `pane_id` (`_cerrar_ventanas` con una). Devuelve
    `(ok, qué decir)`; con `ok` y sin texto, cerrada."""
    cerradas, fallo = _cerrar_ventanas([pane_id], servidor)
    if fallo:
        return False, fallo
    return True, "" if cerradas else "Esa ventana ya estaba cerrada."


def _cerrar_ventanas(panes: list[str], servidor: str | None) -> tuple[int, str]:
    """Cierra la ventana de cada `pane_id` y vuelve a mirar tmux UNA vez antes
    de contestar (decisión 396). Devuelve `(cuántas se cerraron, qué falló)`;
    al primer fallo se para, y lo cerrado hasta ahí cerrado queda.

    Sin la muestra, la página a la que se vuelve seguía enseñando la ventana
    hasta el siguiente ciclo (20 s): se pulsaba otra vez y no se sabía si se
    había cerrado (C-0227). Una sola al final aunque sean varias (C-0352): el
    latido rápido no se repite por ventana (regla 14). La muestra va en su
    propio `try`: lo cerrado ya está cerrado, y un fallo al mirar no puede
    contarse como «no se cerró»."""
    if not panes:
        return 0, ""
    cerradas, fallo = 0, ""
    for pane_id in panes:
        try:
            cerradas += bool(tmux.cerrar_ventana_de(pane_id, servidor))
        except tmux.ServidorDistinto:
            fallo = ("tmux se reinició desde que abriste esta página: "
                     "recárgala y vuelve a intentarlo.")
            break
        except (tmux.DestinoInvalido, tmux.TmuxNoDisponible, RuntimeError) as exc:
            fallo = f"No se pudo cerrar: {exc}"
            break
    if fallo and not cerradas:
        return 0, fallo
    con = conexion()
    try:
        snapshotter.un_ciclo(con)
        # La última ventana se lleva el servidor de tmux con ella, y el
        # muestreo lo toma por una caída: cerrar a propósito no es un corte.
        # Sólo la de ESE servidor: una pendiente de antes es un corte de verdad.
        if cerradas and tmux.servidor() is None:
            perdida = api.recuperacion_pendiente(con)
            if perdida and str(perdida["server_pid"]) == str(servidor):
                api.marcar_recuperacion_revisada(con, perdida["id"])
    except Exception as exc:  # noqa: BLE001 — cerradas están; lo que falla se dice (regla 21)
        print(f"[web] tras cerrar {', '.join(panes)}, la muestra falló: {exc}", flush=True)
    finally:
        con.close()
    return cerradas, fallo


@app.post("/trabajo/cerrar-quietas")
def trabajo_cerrar_quietas(
    pane_id: list[str] = Form([]),
    servidor: str = Form(""),
    destino: str = Form("/trabajo"),
):
    """Cierra las ventanas sin uso que el dueño marcó en /trabajo (C-0352, C-0565).

    Las que pidió, ni una más, y sólo si SIGUEN sin uso ahora
    (`api.ventanas_sin_uso`, que vuelve a mirar tmux y los transcripts): entre
    pintar la página y pulsar pudo usar una, o un Claude pudo ponerse a
    trabajar. Ésas se dejan y se dice. Cerrar va por la puerta de siempre
    (`_cerrar_ventanas`, 396); los slots no se tocan."""
    pedidas = list(dict.fromkeys(p for p in pane_id if p))
    if not pedidas:
        return _volver(destino, "No marcaste ninguna ventana: no se cerró nada.")
    con = conexion()
    try:
        quietas = {v["pane_id"] for v in api.ventanas_sin_uso(con, api.paneles_abiertos(con))["ventanas"]}
    finally:
        con.close()
    elegidas = [p for p in pedidas if p in quietas]
    dejadas = len(pedidas) - len(elegidas)
    cerradas, fallo = _cerrar_ventanas(elegidas, servidor)
    partes = [f"{cerradas} ventana{'s' if cerradas != 1 else ''} cerrada{'s' if cerradas != 1 else ''}."]
    if dejadas:
        partes.append(f"{dejadas} ya no estaba{'n' if dejadas != 1 else ''} sin usar (o ya no "
                      f"existía{'n' if dejadas != 1 else ''}): no se toc{'aron' if dejadas != 1 else 'ó'}.")
    if fallo:
        partes.append(fallo)
    return _volver(destino, " ".join(partes), fugaz=not (dejadas or fallo))


@app.post("/api/sesion/{session}/ventana/{indice}")
async def api_editar_ventana(session: str, indice: int, request: Request):
    """Renombrar o cerrar. Cerrar mata lo que corra dentro: la UI lo confirma,
    y va por el panel y su servidor, no por el índice (396)."""
    cuerpo = await _objeto_json(request)
    if cuerpo.get("accion") == "cerrar":
        # Fuera del bucle: tmux y la muestra bloquean, y aquí también viven
        # los WebSocket de la terminal (revisor).
        ok, texto = await run_in_threadpool(
            _cerrar_ventana, str(cuerpo.get("pane_id") or ""), cuerpo.get("servidor"))
        return {"ok": True, "aviso": texto} if ok else {"ok": False, "error": texto}
    try:
        if cuerpo.get("nombre"):
            await run_in_threadpool(_renombrar, session, indice, str(cuerpo["nombre"]))
    except (tmux.DestinoInvalido, RuntimeError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": True}


@app.get("/api/sesion/{session}/ventana/{indice}/entrada")
def api_entrada_de_ventana(session: str, indice: int):
    """Qué acepta ahora esa ventana, antes de mandarle lo del cuadro de texto
    (551). Sólo banderas: contesta también con la terminal remota cerrada."""
    try:
        entrada = api.entrada_de_ventana(session, indice)
    except tmux.DestinoInvalido as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    if entrada is None:
        return {"ok": False, "error": "no se pudo mirar esa ventana"}
    return {"ok": True, **entrada}


def _renombrar(session: str, indice: int, nombre: str) -> None:
    """La ventana y, si es de un Claude, su sesión (534). Y vuelve a mirar tmux,
    para que el árbol no siga con el de antes hasta el siguiente latido."""
    con = conexion()
    try:
        nombre_sesion.renombrar(con, session, indice, nombre)
        _mirar_tmux(con, "renombrar")
    finally:
        con.close()


def _mirar_tmux(con: sqlite3.Connection, tras: str) -> None:
    try:
        snapshotter.un_ciclo(con)
    except Exception as exc:  # noqa: BLE001 — ya está hecho; lo que falla al mirar se dice (regla 21)
        print(f"[web] tras {tras}, la muestra falló: {exc}", flush=True)


# Código de cierre propio (4000-4999 es de la aplicación): el destino de la
# terminal no existe y no tiene sentido reintentar. Viaja a `trabajo.html` en su
# contexto en vez de escribirse dos veces: un 4404 cambiado en un solo lado no
# falla, se queda reintentando.
CIERRE_SIN_SESION = 4404
# Y los dos con que se corta una terminal de fuera que ya estaba abierta
# (C-0602): el aparato ya no puede entrar, o se cerró la terminal remota. Son
# los mismos números que usa el Puente KVM en la suya (C-0601).
CIERRE_SIN_APARATO = 4403
CIERRE_TERMINAL_CERRADA = 4410
#: Cada cuánto se vuelve a comprobar que una terminal de fuera, ya abierta,
#: sigue pudiendo estarlo. Se pregunta en vez de avisar porque un aparato
#: también se quita con `python -m hub.acceso quitar`, que es otro proceso. Es
#: leer un archivo de unos KB por cada terminal abierta desde fuera.
VIGILAR_TERMINAL_S = 2.0


def _control_de_terminal(adjunto, espejo: str, texto: str) -> dict | None:
    """Canal de control: el texto es JSON, los bytes son tecleo.

    Separarlos evita tener que adivinar si escribiste JSON a mano. Un mensaje
    mal formado se ignora; un fallo de tmux se dice en el registro (regla dura
    21, C-0107): callado, el síntoma era «la pestaña no cambia» y nada más.
    El cliente no pinta mensajes de control, así que no viaja por el socket.

    `{"accion": "panel", "pregunta": n}` es lo único que se contesta: qué panel
    enseña AHORA esta terminal (C-0639, 551). Va por su propio socket y no por
    una ruta para que nadie pueda preguntar por la de otro aparato, y porque sólo
    el servidor lo sabe: tocar la barra de tmux cambia de ventana sin que la
    página se entere. `null`, si no se pudo saber."""
    try:
        control = json.loads(texto)
        if "columnas" in control:
            adjunto.redimensionar(int(control["filas"]), int(control["columnas"]))
        elif control.get("accion") == "ventana":
            # Sobre el espejo: no arrastra a la terminal nativa.
            tmux.seleccionar_ventana(espejo, int(control["indice"]))
            # Una ventana creada después del espejo no heredó el ajuste
            # automático de tamaño, y ahí es donde se pierde texto sin avisar.
            # Es idempotente y cuesta una llamada.
            terminal.dimensionar_al_espectador(espejo)
        elif control.get("accion") == "panel":
            return {"pregunta": int(control["pregunta"]), "panel": tmux.panel_a_la_vista(espejo)}
    except (ValueError, KeyError, TypeError, AttributeError, OverflowError):
        pass
    except RuntimeError as exc:
        print(f"[terminal] {espejo}: no se pudo cambiar de ventana: {exc}", flush=True)
    return None


@app.websocket("/ws/terminal/{session}")
async def terminal_socket(ws: WebSocket, session: str, ventana: int | None = None):
    """Transporta bytes entre xterm.js y un `tmux attach`.

    Cerrar la pestaña sólo desata el cliente: los procesos siguen vivos.

    🔴 Las tres comprobaciones van ANTES de aceptar. Este socket es una shell: es
    la superficie más peligrosa del hub y la única donde un `accept()` de más
    entrega la máquina. Se rechaza sin aceptar —código 1008— para no llegar
    siquiera a abrir el espejo del PTY.

    🔴 **Desde fuera hacen falta las dos cosas: aparato dado de alta Y el
    interruptor abierto.** Desde casa no hace falta ninguna, igual que en el
    resto del hub y por el mismo motivo: quien puede abrir este socket en
    `localhost` ya puede ejecutar `bash` en esa máquina, así que pedirle una
    cookie no defiende de nada.

    🔴 **Y esto se probó al revés primero, con daño.** La primera versión exigía
    aparato SIEMPRE —razonando que con `tailscale serve` el tráfico remoto llega
    por loopback y «parece local» no prueba nada— y como no había ningún aparato
    dado de alta, **cerró todas las terminales de la máquina**: el hub servía las
    pantallas perfectas y ninguna ventana se veía. Endurecer el endpoint que se
    usa todos los días sin probar el camino de todos los días es la forma cara de
    tener razón. Lo que aquel razonamiento defiende sigue en pie y sigue escrito
    en la decisión 173: contra un `Host: localhost` forjado desde la red privada
    quien defiende es el `tailnet lock`, no esta comprobación.

    Y se vuelven a mirar mientras está abierta (`_perder_el_permiso`, C-0602).
    """
    if _cierre_de_terminal(ws) is not None:
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        espejo = terminal.crear_espejo(session, ventana)
    except (terminal.SesionInexistente, terminal.DestinoInvalido) as exc:
        await ws.send_bytes(f"\r\n[hub] no se pudo abrir {session}: {exc}\r\n".encode())
        await ws.close(code=CIERRE_SIN_SESION)
        return
    except RuntimeError as exc:
        # Éste sí se reintenta: es tmux fallando, no un destino que no existe.
        await ws.send_bytes(f"\r\n[hub] no se pudo abrir {session}: {exc}\r\n".encode())
        await ws.close()
        return

    adjunto = terminal.Adjunto(espejo)
    salida = asyncio.create_task(terminal.bombear(adjunto, ws.send_bytes))
    # Lo que se teclea va en su tarea para poder dejar de atenderlo en cuanto
    # se pierde el permiso, sin esperar a que el otro lado mande algo ni a que
    # conteste al cierre: a quien se está echando no se le puede pedir nada.
    entrada = asyncio.create_task(_teclear(ws, adjunto, espejo))
    # 🔴 La de casa no se vigila (decisión 178): no hay nada que pueda perder.
    vigia = None if _terminal_de_casa(ws) else asyncio.create_task(_perder_el_permiso(ws))
    cierre = None
    try:
        await asyncio.wait({entrada, vigia} - {None}, return_when=asyncio.FIRST_COMPLETED)
        if vigia is not None and vigia.done():
            cierre = vigia.result()
        else:
            entrada.result()
    except WebSocketDisconnect:
        pass
    finally:
        for tarea in (entrada, vigia):
            if tarea is not None:
                tarea.cancel()
        # El orden importa y no se ve: `terminal.soltar` lo documenta y lo fija.
        await terminal.soltar(adjunto, salida)
        terminal.destruir_espejo(espejo)
    if cierre is not None:
        # Después de soltar la shell, no antes: un cliente que no contesta al
        # cierre hace esperar aquí, y para entonces ya no tiene nada.
        with contextlib.suppress(RuntimeError, WebSocketDisconnect):
            await ws.close(code=cierre)  # se fue justo a la vez: nada que cerrar


def _terminal_de_casa(ws: WebSocket) -> bool:
    """🔴 Sin `Host` NO cuenta como de casa, al revés que en el resto del hub.
    `acceso.es_host_local(None)` devuelve `True` a propósito —lo mandan `curl`
    y el CLI del asistente, que no son navegadores— y para leer proyectos eso
    está bien. Aquí no: éste es el endpoint que da una shell, y un valor por
    defecto que abre es la clase de descuido que sólo se ve cuando ya pasó."""
    anfitrion = ws.headers.get("host")
    return bool(anfitrion) and _es_de_casa(anfitrion, _ip(ws))


def _cierre_de_terminal(ws: WebSocket) -> int | None:
    """Con qué código se cierra esta terminal, o None si puede estar abierta.

    La única puerta de la terminal: decide al abrirla y otra vez cada
    `VIGILAR_TERMINAL_S` mientras lo está (C-0602). Mirarla sólo al abrir
    dejaba viva la shell de un teléfono perdido después de quitarlo."""
    if not origen_permitido(ws.headers.get("origin"), ws.headers.get("host")):
        return CIERRE_SIN_APARATO
    if _terminal_de_casa(ws):
        return None
    if not acceso.reconocer(ws.cookies.get(acceso.COOKIE)):
        return CIERRE_SIN_APARATO
    # El interruptor de la decisión 163: apagado de fábrica y apagado otra vez
    # cada vez que `hub-web` reinicia.
    if not acceso.terminal_remota():
        return CIERRE_TERMINAL_CERRADA
    return None


async def _perder_el_permiso(ws: WebSocket) -> int:
    """Espera a que esta terminal deje de poder estar abierta y dice con qué
    código cerrarla. No poder comprobarlo cuenta como haberlo perdido: es una
    shell, y una vigilancia que muere callada la deja abierta para siempre."""
    while True:
        await asyncio.sleep(VIGILAR_TERMINAL_S)
        try:
            cierre = _cierre_de_terminal(ws)
        except Exception as exc:  # noqa: BLE001 — se cierra y se dice
            print(f"[terminal] no se pudo comprobar el permiso de una terminal de fuera: {exc}", flush=True)
            cierre = CIERRE_SIN_APARATO
        if cierre is not None:
            return cierre


async def _teclear(ws: WebSocket, adjunto, espejo: str) -> None:
    """Lo que llega del navegador, a la terminal, hasta que se desconecta."""
    while True:
        mensaje = await ws.receive()
        if mensaje["type"] == "websocket.disconnect":
            return
        if mensaje.get("bytes") is not None:
            adjunto.escribir(mensaje["bytes"])
        elif mensaje.get("text"):
            contesta = _control_de_terminal(adjunto, espejo, mensaje["text"])
            if contesta is not None:
                await ws.send_text(json.dumps(contesta))


# ───────────────────────── canal de encargos ─────────────────────────
#
# El otro canal, aparte del de consulta (decisión 221). Por aquí entra gente que
# no ha especificado software en su vida y cuenta su negocio hablando; de ahí
# sale un MVP. Esta pantalla es donde él lo gobierna: a quién deja escribir, qué
# encargos hay, qué se sabe de cada uno y qué se le ha dicho al bot.
#
# 🔴 Aquí NO se manda nada, igual que en `/canal` y por lo mismo (regla dura 22):
# el token lo lee `hub-encargos`, que es un servicio aparte, y `hub-web` expone
# el puerto —y con él una shell, regla dura 8—. Esta vista da de alta, crea,
# renombra y abre el agente; hablar con Telegram no es suya y no puede serlo.


@app.get("/encargos")
def encargos_vista(request: Request, error: str = "", enc: str = ""):
    """Los encargos, quién puede mandarlos y todo lo que ha pasado por el bot
    (`api.encargos`).

    El filtro del registro viaja por la URL y no por JavaScript (decisión 23):
    una vista filtrada se puede guardar, compartir y recargar, que es lo que
    hace falta cuando se mira esto desde el móvil y se quiere volver luego.
    """
    con = conexion()
    try:
        return _vista(request, "encargos.html", {
            **api.encargos(con, enc), "reg_filtro": enc,
            "error": error, "titulo": "Encargos", "seccion": "encargos",
        })
    finally:
        con.close()


@app.get("/encargos/{encargo_id}")
def encargo_vista(request: Request, encargo_id: str, error: str = ""):
    """La ficha de un encargo y la conversación de la que salió (`api.encargo`)."""
    con = conexion()
    try:
        datos = api.encargo(con, encargo_id)
        if datos is None:
            return _volver(
                "/encargos?error=" + quote(f"no hay ningún encargo «{encargo_id}»")
            )
        return _vista(request, "encargos.html", {
            **datos, "error": error,
            "titulo": datos["enc"]["titulo"] or datos["enc"]["id"], "seccion": "encargos",
        })
    finally:
        con.close()


@app.post("/encargos/persona")
async def encargos_persona(request: Request):
    """Alias, estado y nota. Dar de alta es SIEMPRE un acto suyo, y pasa aquí.

    Escribirle al bot no da de alta a nadie: el relé apunta quién escribió —para
    que aparezca y se pueda decidir— y el estado nace `pendiente`. Esto es lo
    único del sistema que lo mueve.
    """
    formulario = await request.form()
    con = conexion()
    try:
        user_id = _user_id(formulario)
        antes = encargos.ver_persona(con, user_id) or {}
        # Sólo lo que venga en el formulario: `editar_persona` escribe tal cual
        # lo que reciba, y un campo ausente como `None` dejaría la columna a
        # NULL en una tabla que las declara `NOT NULL`.
        encargos.editar_persona(con, user_id, **{
            c: str(formulario[c]) for c in ("alias", "estado", "nota")
            if c in formulario
        })
        # La casilla de confianza: una sin marcar no viaja, así que se lee su
        # ausencia como «no» SÓLO cuando el formulario es el de esta persona
        # (lleva su alias), igual que con el dueño.
        if "alias" in formulario:
            encargos.editar_persona(
                con, user_id, de_confianza="1" if formulario.get("de_confianza") else "0")
            # A quien entra por el chat web el alias le cambia también el nombre
            # con el que la página la saluda (246). Si el chat no responde, el
            # alias se guarda igual y se dice.
            if antes.get("canal") == "web" and str(formulario["alias"]).strip():
                from . import chatweb, rele_encargos

                try:
                    chat = chatweb.bot(rele_encargos.ajustes())
                    if chat:
                        chat.renombrar(user_id, str(formulario["alias"]).strip())
                        encargos.poner_nombre(con, user_id, str(formulario["alias"]).strip())
                except Exception as exc:  # noqa: BLE001 - se dice, no se esconde
                    encargos.registrar(con, "falla", f"el chat web no tomó el nombre nuevo: {exc}",
                                       user_id=user_id)
        # Mismo matiz que `/canal/usuario`: sólo se toca si ESTA persona pasa a
        # serlo o deja de serlo. Una casilla sin marcar en otra ficha no puede
        # desmarcar al dueño de golpe.
        if formulario.get("es_dueno"):
            encargos.marcar_dueno(con, user_id)
        elif (actual := encargos.dueno(con)) and actual["user_id"] == user_id:
            encargos.marcar_dueno(con, None)
        con.commit()

        # 🔴 Dar de alta ES empezar (decisión 229, `entrevistador.dar_de_alta`):
        # la primera pregunta le llega por el relé. Sólo en la transición a
        # «activo» —no al guardar un alias— y nunca al dueño, que aprueba y no
        # encarga. Si no se puede abrir, el alta se queda y el motivo se dice.
        estrena = (formulario.get("estado") == "activo"
                   and antes.get("estado") != "activo"
                   and not formulario.get("es_dueno"))
        if estrena:
            alta = entrevistador.dar_de_alta(con, user_id)
            con.commit()
            if alta.get("error"):
                return _volver("/encargos?error=" + quote(
                    f"de alta, pero no se pudo abrir su entrevista: {alta['error']}"))
    except ValueError as exc:
        return _volver(f"/encargos?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver("/encargos#personas")


@app.post("/encargos/crear")
async def encargos_crear(request: Request):
    """Abre un encargo a nombre de alguien que esté de alta.

    🔴 La comprobación es de aquí y no de `encargos.crear`, que es idempotente a
    propósito y no sabe de permisos porque lo llama el relé al ver un mensaje.
    Sin ella esta pantalla sería la puerta lateral que el alta invertida cierra:
    un encargo abierto a nombre de alguien bloqueado o que nunca se aprobó.
    """
    formulario = await request.form()
    con = conexion()
    try:
        user_id = _user_id(formulario)
        encargo_id = str(formulario.get("encargo_id") or "").strip()
        if not encargos.puede_hablar(con, user_id):
            quien = encargos.nombre_visible(encargos.ver_persona(con, user_id))
            return _volver("/encargos?error=" + quote(
                f"{quien} no está de alta, así que no se le puede abrir un "
                "encargo. Dale de alta en Personas y vuelve."))
        encargos.crear(con, encargo_id, user_id)
        con.commit()
    except ValueError as exc:
        return _volver(f"/encargos?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver(f"/encargos/{encargo_id}")


@app.post("/encargos/{encargo_id}/renombrar")
async def encargos_renombrar(request: Request, encargo_id: str):
    """Le pone su nombre de verdad, en cuanto se sabe cómo se llama el negocio.

    🔴 El «no» de `encargos.renombrar` sobre un encargo publicado se ENSEÑA. Es
    una barrera con motivo —el id es la URL que la persona tiene guardada—, y un
    formulario que no hace nada y tampoco lo explica se lee como una pantalla
    rota, que es justo lo que hace que se deje de usar.
    """
    formulario = await request.form()
    con = conexion()
    nuevo = encargo_id
    try:
        # 🔴 Renombrar mueve la carpeta, y un agente abierto dentro se queda
        # sin suelo (decisión 241): se cierran antes y, si el entrevistador
        # estaba trabajando, se reabre en la carpeta nueva. La ficha es el
        # estado, así que no pierde nada.
        fila = encargos.ver(con, encargo_id)
        habia_agente = bool(fila and fila["slot_id"] and entrevistador.cerrar_agentes(con, encargo_id))
        nuevo = encargos.renombrar(
            con, encargo_id, str(formulario.get("nombre") or "").strip())
        if habia_agente and fila["estado"] == "recogiendo":
            entrevistador.abrir_agente(con, nuevo)
        con.commit()
    except (ValueError, RuntimeError) as exc:
        return _volver(f"/encargos/{quote(nuevo)}?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver(f"/encargos/{nuevo}")


@app.post("/encargos/persona-web", response_class=HTMLResponse)
async def encargos_persona_web(request: Request):
    """Da de alta a alguien que NO tiene Telegram: entra por la página del chat
    (decisión 246). Es el mismo alta de siempre —activo, encargo y entrevistador
    abiertos— más un usuario y una contraseña que se enseñan UNA vez aquí y no
    se guardan (regla dura 5): al servidor del chat va el hash.
    """
    from . import chatweb, rele_encargos

    formulario = await request.form()
    nombre = str(formulario.get("nombre") or "").strip()
    usuario = encargos.a_id(str(formulario.get("usuario") or nombre))
    if not nombre or not usuario:
        return _volver("/encargos?error=" + quote("hace falta un nombre para dar de alta por el chat"))
    chat = chatweb.bot(rele_encargos.ajustes())
    if chat is None:
        return _volver("/encargos?error=" + quote("el chat web no está configurado en encargos.yml (chat_web)"))
    con = conexion()
    try:
        try:
            user_id, clave = chat.crear_persona(usuario, nombre)
        except Exception as exc:  # noqa: BLE001 - se enseña, no se esconde (regla 21)
            return _volver("/encargos?error=" + quote(f"el chat web no dio de alta a «{usuario}»: {exc}"))
        encargos.anotar_persona(con, user_id, usuario, nombre)
        encargos.editar_persona(con, user_id, alias=nombre, canal="web")
        alta = entrevistador.dar_de_alta(con, user_id)
        con.commit()
        aviso = (f"Queda de alta, pero el entrevistador no se abrió: {alta['error']}"
                 if alta.get("error") else "")
    finally:
        con.close()
    url = str(chatweb.configurado(rele_encargos.ajustes())["url"]).rstrip("/")
    return _vista(request, "encargos_acceso.html", {
        "nombre": nombre, "usuario": usuario, "clave": clave, "url": url, "aviso": aviso,
    })


@app.post("/encargos/{encargo_id}/implementar")
async def encargos_implementar(encargo_id: str):
    """«Implementar»: la maqueta publicada pasa a ser el sistema (decisión 244).

    Es la misma decisión que el botón del canal; aquí para cuando él está en
    el hub y no en el teléfono. Lo que falle se enseña en la ficha.
    """
    from . import implementador

    con = conexion()
    try:
        implementador.empezar(con, encargo_id)
        con.commit()
    except (ValueError, RuntimeError) as exc:
        return _volver(f"/encargos/{quote(encargo_id)}?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver(f"/encargos/{quote(encargo_id)}")


@app.post("/encargos/{encargo_id}/agente")
async def encargos_agente(encargo_id: str):
    """Abre el entrevistador de este encargo y vuelve a su ficha.

    Lo que falle se dice en voz alta y en la pantalla a la que se vuelve (regla
    dura 21): «no abrió nada» sin motivo es el fallo que estuvo semanas sin que
    nadie se enterase, y aquí sería peor — quien espera al otro lado es alguien
    de fuera que no tiene forma de saber que no le escucha nadie.
    """
    con = conexion()
    try:
        abierto = entrevistador.abrir_agente(con, encargo_id)
        con.commit()
    except (ValueError, RuntimeError) as exc:
        return _volver(f"/encargos/{quote(encargo_id)}?error={quote(str(exc))}")
    finally:
        con.close()
    return _volver(
        f"/encargos/{quote(encargo_id)}",
        aviso=(f"El entrevistador está abierto en «{abierto['session']}», "
               f"ventana {abierto['ventana']} — slot {abierto['slot_id']}."),
    )


# ─────────────────────────── acciones ───────────────────────────


@app.post("/refrescar")
def refrescar(destino: str = Form("/")):
    """Toma una muestra ahora mismo, sin esperar al ciclo del demonio, y vuelve
    a la pantalla desde la que se pidió (C-0230): `_volver` sólo acepta una
    ruta de este hub."""
    con = conexion()
    try:
        snapshotter.un_ciclo(con)
    finally:
        con.close()
    return _volver(destino or "/")


@app.post("/slot/nuevo")
def slot_nuevo(
    proyecto_id: str = Form(...),
    nombre: str = Form(...),
    ruta: str = Form(""),
    nota: str = Form(""),
    comando: str = Form(""),
    autostart_claude: str = Form(""),
    ir: str = Form(""),
):
    """`ir=trabajo` es el «Crear y abrir» de Trabajo: crea el slot, le abre su
    primera ventana y lleva a ella. Quien crea un slot ahí quiere empezar a
    trabajar, no volver a la ficha del proyecto (22-oct)."""
    con = conexion()
    destino, aviso = f"/proyecto/{proyecto_id}", None
    try:
        if not nombre.strip():
            return _volver(destino if ir != "trabajo" else "/trabajo",
                           "Un slot necesita nombre: es lo que verás en la lista.")
        slot_id = slots.crear(
            con,
            proyecto_id,
            nombre.strip(),
            ruta.strip() or None,
            nota,
            comando.strip() or None,
            bool(autostart_claude),
        )
        if ir == "trabajo":
            destino = f"/trabajo?slot={slot_id}"
            try:
                # Abrir ya deja tomada la muestra (C-0426): el panel se encuentra.
                pane_id = slots.abrir(con, slot_id)
                panel = api.panel_por_id(con, pane_id) if pane_id else None
                if panel:
                    destino = f"/trabajo?session={panel['session']}&ventana={panel['window_idx']}"
            except (tmux.TmuxNoDisponible, RuntimeError, ValueError) as exc:
                aviso = f"El slot está creado, pero no se pudo abrir su ventana: {exc}"
    finally:
        con.close()
    return _volver(destino, aviso)


@app.post("/slot/{slot_id}/editar")
def slot_editar(
    slot_id: int,
    proyecto_id: str = Form(...),
    nombre: str = Form(...),
    ruta: str = Form(""),
    nota: str = Form(""),
    comando: str = Form(""),
    autostart_claude: str = Form(""),
    restaurar: str = Form(""),
    mover_a: str = Form(""),
):
    con = conexion()
    try:
        slots.editar(
            con,
            slot_id,
            nombre=nombre.strip(),
            ruta=ruta.strip() or "",
            nota=nota,
            comando=comando.strip() or "",
            autostart_claude=bool(autostart_claude),
            restaurar=bool(restaurar),
            # Un slot puede moverse entre proyectos: una investigación que empezó
            # suelta y termina perteneciendo a algo (decisión 12).
            proyecto_id=mover_a.strip() or None,
        )
    except ValueError as exc:
        return _volver(f"/proyecto/{proyecto_id}", f"No se guardó: {exc}")
    finally:
        con.close()
    return _volver(f"/proyecto/{mover_a.strip() or proyecto_id}")


@app.post("/api/slot/{slot_id}/restaurar")
async def api_slot_restaurar(slot_id: int, request: Request):
    """Marca o desmarca que el slot vuelva tras un apagón, con un clic.

    Desde la cabecera de Trabajo, que es donde se está cuando importa. Antes
    sólo estaba en el formulario de edición de la ficha del proyecto, y un
    usuario apagó el equipo sin haber marcado ninguno: al día siguiente no
    había nada que restaurar y nada en pantalla lo había advertido (21-oct).
    """
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        if not api.obtener_slot(con, slot_id):
            return JSONResponse({"ok": False, "error": "ese slot no existe"}, status_code=404)
        slots.editar(con, slot_id, restaurar=bool(cuerpo.get("restaurar")))
        return {"ok": True, "restaurar": bool(cuerpo.get("restaurar"))}
    finally:
        con.close()


@app.post("/slot/{slot_id}/estado")
def slot_estado(
    slot_id: int,
    accion: str = Form(...),
    proyecto_id: str = Form(...),
    destino: str = Form(""),
):
    """Archivar, desarchivar o borrar un slot. Las tres son actos suyos (regla 3).

    `destino` existe porque estas acciones ya no se piden sólo desde la ficha
    del proyecto: en `/trabajo` un slot sin ventana se ve con su «Lanzar» al
    lado, y devolver a la ficha a quien estaba trabajando es mandarlo a otra
    pantalla a mitad de lo suyo. Es el mismo `destino` que ya usan las acciones
    de panel, con su misma forma.
    """
    con = conexion()
    try:
        if accion == "archivar":
            slots.archivar(con, slot_id)
        elif accion == "desarchivar":
            slots.desarchivar(con, slot_id)
        elif accion == "borrar":
            slots.borrar(con, slot_id)
    finally:
        con.close()
    return _volver(destino.strip() or f"/proyecto/{proyecto_id}")


@app.post("/slot/{slot_id}/abrir")
def slot_abrir(
    slot_id: int,
    proyecto_id: str = Form(...),
    session: str = Form(""),
    destino: str = Form(""),
):
    con = conexion()
    aviso = None
    try:
        # 🔴 `abrir` deja tomada una muestra, no dentro de hasta 20 s: el
        # estado del slot sale del último muestreo, y sin ella la página a la
        # que se vuelve lo pintaba todavía «cerrado», con su «Lanzar» a la
        # vista. Se volvía a pulsar y cada pulsación abría otra ventana
        # (21-oct). Muestreaba esta ruta; ahora lo hace la puerta (C-0426).
        slots.abrir(con, slot_id, session.strip() or None)
    except (tmux.TmuxNoDisponible, RuntimeError, ValueError) as exc:
        # Se dice, no se traga (regla dura 21). Hasta el 3-sep un `except:
        # pass` aquí convertía «no hay servidor de tmux» en un botón que no
        # hacía nada.
        aviso = f"No se pudo abrir la ventana: {exc}"
    finally:
        con.close()
    return _volver(destino.strip() or f"/proyecto/{proyecto_id}", aviso)


@app.get("/api/slot/{slot_id}/conversaciones")
def api_slot_conversaciones(slot_id: int):
    con = conexion()
    try:
        return {"conversaciones": api.conversaciones(con, slot_id)}
    finally:
        con.close()


@app.post("/slot/{slot_id}/retomar")
def slot_retomar(slot_id: int, sesion: str = Form(...)):
    """Abre otra ventana del slot con una conversación anterior (decisión 290).

    Es «Lanzar» con `claude --resume <id>` en vez de `claude`: el botón lo
    pulsa la persona, y la conversación se valida contra la lista del slot.
    """
    con = conexion()
    destino, aviso = f"/trabajo?slot={slot_id}", None
    try:
        ficha = conversaciones.retomable(con, slot_id, sesion.strip())
        # Abrir ya deja tomada la muestra (C-0426).
        pane_id = slots.abrir(con, slot_id,
                              comando=restauracion.comando_claude(ficha["id"], "reanudar"))
        panel = api.panel_por_id(con, pane_id) if pane_id else None
        if panel:
            destino = f"/trabajo?session={panel['session']}&ventana={panel['window_idx']}"
    except (tmux.TmuxNoDisponible, RuntimeError, ValueError) as exc:
        aviso = f"No se pudo retomar: {exc}"
    finally:
        con.close()
    return _volver(destino, aviso)


@app.post("/restaurar")
def restaurar_todo(destino: str = Form(""), muestra: int | None = Form(None)):
    """El botón de después del apagón. Abre ventanas; no relanza nada.

    `muestra` viaja desde la pantalla para que lo que se abre sea **lo que
    estaba en el plan que él miró**, y no lo que el defecto elija medio segundo
    después. Sin esto, mirar un plan y ejecutar otro sería posible.
    """
    con = conexion()
    try:
        resultado = slots.restaurar(con, muestra)
        # Una muestra ya: el plan resta lo que está abierto (C-0299), y sin
        # ella la portada seguía ofreciendo las mismas ventanas hasta el
        # siguiente latido; un segundo clic las duplicaba.
        try:
            snapshotter.un_ciclo(con)
        except Exception as exc:  # noqa: BLE001 — restaurar ya salió; la muestra llega con el latido
            print(f"[web] no se pudo muestrear tras restaurar: {exc}", flush=True)
    except (tmux.TmuxNoDisponible, RuntimeError) as exc:
        return _volver(destino.strip() or "/", f"No se pudo restaurar: {exc}")
    finally:
        con.close()

    cuantos = len(resultado["abiertos"])
    aviso = (f"{cuantos} ventana{'s' if cuantos != 1 else ''} abierta"
             f"{'s' if cuantos != 1 else ''} con el comando escrito, sin lanzar.")
    if resultado["fallos"]:
        aviso += " No salió todo: " + " · ".join(resultado["fallos"])
    return _volver(destino.strip() or "/", aviso)


@app.post("/panel/accion")
def panel_accion(
    pane_id: str = Form(...),
    accion: str = Form(...),
    slot_id: str = Form(""),
    nombre: str = Form(""),
    destino: str = Form("/"),
    servidor: str = Form(""),
):
    con = conexion()
    try:
        if accion == "vincular" and slot_id:
            slots.vincular(con, pane_id, int(slot_id))
        elif accion == "promover":
            slots.promover(con, pane_id, nombre.strip())
        elif accion == "desvincular":
            # Suelta la ventana del slot. La nota no se toca: vive en el slot.
            slots.desvincular(con, pane_id)
        elif accion == "descartar":
            slots.descartar(con, pane_id)
        elif accion == "cerrar_ventana":
            # Cerrar de verdad, no ocultar: mata lo que corra dentro, y si es la
            # única ventana de su sesión, tmux se lleva la sesión con ella. La
            # confirmación la pone la vista; aquí sólo se ejecuta.
            #
            # Por el `pane_id` y el servidor con el que se pintó la página, no
            # por sesión e índice: ésos se mueven solos mientras el HTML espera
            # abierto, y cerrar la ventana equivocada no tiene deshacer (396).
            ok, texto = _cerrar_ventana(pane_id, servidor)
            if not ok:
                return _volver(destino, texto)
            if texto:
                return _volver(destino, texto, fugaz=True)
        elif accion in ("ocultar", "ocultar_sesion"):
            # Ocultar NO cierra nada ni toca tmux: la ventana sigue corriendo y
            # sigue siendo suya, sólo deja de ocupar sitio en la bandeja. Es lo
            # que pidió para los servidores de node, que están siempre abiertos
            # y nunca son un trabajo.
            #
            # La sesión y el índice salen del `pane_id` y no del formulario: el
            # HTML puede llevar minutos abierto y esos dos se mueven solos.
            panel = api.panel_por_id(con, pane_id)
            if panel:
                slots.ocultar(
                    con, panel["session"],
                    None if accion == "ocultar_sesion" else panel["window_idx"],
                )
        elif accion == "renombrar_ventana" and nombre.strip():
            # Renombra la ventana de tmux y, si es de un Claude, su sesión (534);
            # nunca el slot, que en la bandeja todavía no hay. Ya existía por JSON —el doble clic
            # en las pestañas de /trabajo—, pero la edición en línea del
            # panorama es un formulario y necesita una entrada por POST.
            #
            # `pane_id` identifica el panel, y de él salen la sesión y el
            # índice: pedirlos por separado en el formulario sería fiarse de que
            # el HTML no se ha quedado viejo.
            panel = api.panel_por_id(con, pane_id)
            if panel:
                # Como cerrar: un tmux caído se dice, no es un 500 (C-0107).
                try:
                    nombre_sesion.renombrar(con, panel["session"], panel["window_idx"], nombre.strip())
                    _mirar_tmux(con, "renombrar")
                except (tmux.DestinoInvalido, RuntimeError) as exc:
                    return _volver(destino, f"No se pudo renombrar: {exc}")
    finally:
        con.close()
    return _volver(destino)


@app.post("/oculto/mostrar")
def oculto_mostrar(
    session: str = Form(...), ventana: str = Form(""), destino: str = Form("/trabajo")
):
    """Devuelve a la bandeja algo que se había ocultado.

    Por NOMBRE y no por `pane_id`: lo oculto puede estar apagado hoy —un
    servidor de node que no se ha levantado— y entonces no hay ningún panel del
    que partir. Sin esta ruta, ocultar sería de ida y sólo se podría deshacer
    volviendo a abrir la ventana.
    """
    con = conexion()
    try:
        indice = int(ventana) if ventana.strip().isdigit() else None
        slots.mostrar(con, session, indice)
    finally:
        con.close()
    return _volver(destino)


@app.post("/recuperacion/{snapshot_id}/revisada")
def recuperacion_revisada(snapshot_id: int):
    con = conexion()
    try:
        api.marcar_recuperacion_revisada(con, snapshot_id)
    finally:
        con.close()
    return _volver()


# ─────────────────────── capa de lectura (JSON) ───────────────────────
# Los mismos datos que consume la UI. El futuro MCP se monta sobre esto.


@app.get("/api/resumen")
def api_resumen():
    con = conexion()
    try:
        return api.resumen(con)
    finally:
        con.close()


@app.get("/api/proyectos")
def api_proyectos(dominio: str | None = None):
    con = conexion()
    try:
        return api.listar_proyectos(con, dominio)
    finally:
        con.close()


@app.get("/api/proyecto/{proyecto_id}")
def api_proyecto(proyecto_id: str):
    con = conexion()
    try:
        p = api.obtener_proyecto(con, proyecto_id)
        if p:
            p["slots"] = api.slots_de(con, proyecto_id, True)
        return p or {}
    finally:
        con.close()


@app.get("/api/paneles")
def api_paneles():
    con = conexion()
    try:
        return api.paneles_abiertos(con)
    finally:
        con.close()


@app.get("/api/respaldo")
def api_respaldo():
    con = conexion()
    try:
        return api.respaldo(con)
    finally:
        con.close()


@app.get("/api/servicios")
def api_servicios(proyecto: str = ""):
    con = conexion()
    try:
        return api.servicios(con, proyecto or None)
    finally:
        con.close()


@app.get("/api/conexiones")
def api_conexiones():
    con = conexion()
    try:
        return api.conexiones(con)
    finally:
        con.close()


@app.get("/api/conexiones/aqui")
def api_conexiones_aqui(ruta: str = ""):
    """Lo que este directorio tiene concedido: a dónde se conecta y dónde está su llave.

    Existe para que una sesión de Claude trabajando en un proyecto pueda
    preguntar «¿a qué servidor puedo entrar desde aquí?» sin que nadie le pegue
    la credencial en un archivo. Lo que devuelve es un PUNTERO (decisión 197).

    `ruta` en vez de deducirla del socket: el hub no puede saber el cwd de quien
    llama, y el cliente sí. Sus límites están en `api.conexiones_concedidas`.
    """
    con = conexion()
    try:
        return api.conexiones_concedidas(con, ruta)
    finally:
        con.close()


@app.get("/api/estado/{proyecto_id}")
def api_estado(proyecto_id: str):
    """El documento vigente del proyecto, resuelto y resumido.

    Es lo que el asistente leerá en vez de adivinar cuál de los quince
    documentos de un proyecto está al día.
    """
    con = conexion()
    try:
        return api.estado_de(con, proyecto_id)
    finally:
        con.close()


# ───────────────────────────── sesiones de Claude ─────────────────────────────


@app.get("/api/sesiones")
def api_sesiones(proyecto: str = "", desde: str = "", limite: int = 30):
    """Índice de sesiones de Claude Code: qué hubo, cuándo y de qué iba.

    El caso de uso rector: dejaste un proyecto trabajando de forma semiautónoma,
    se completó una sesión de 7 h 51 min, y al día siguiente quieres que el
    asistente te diga qué se hizo. Esto es por dónde empieza.
    """
    return {"sesiones": api.sesiones(proyecto, desde, limite)}


@app.get("/api/sesion/{session_id}")
def api_sesion(session_id: str, desde: str = "", hasta: str = "", crudo: int = 0):
    """El contenido de una sesión: esqueleto por defecto, zoom si se pide tramo.

    El esqueleto tira `thinking`, `tool_result` y el `input` de las herramientas,
    que es donde vive casi todo el volumen, y conserva **todo el texto**. Con
    `crudo=1` o con un tramo `desde`/`hasta` se baja al detalle.
    """
    contenido = api.sesion(session_id, desde, hasta, bool(crudo))
    if contenido is None:
        return {"ok": False, "error": f"sesión desconocida: {session_id}"}
    return {"ok": True, **contenido}


# ─────────────────────────────── el asistente ───────────────────────────────


def _asistente_retirado() -> JSONResponse | None:
    """En el hub donde el secretario es la voz, el asistente no se arranca ni se
    le escribe (C-0164): una pestaña vieja no lo puede resucitar."""
    if api.secretario_en_todo_el_hub():
        return JSONResponse({"ok": False, "error": "El asistente está retirado en este hub: habla con el "
                                                   "secretario (abajo a la derecha)."}, status_code=410)
    return None


@app.get("/api/asistente")
def api_asistente(desde: str = ""):
    """Lo que el chat necesita para pintarse.

    `desde` es el uuid del último mensaje ya pintado: así el sondeo pide sólo lo
    nuevo en vez de releer la conversación entera cada segundo y medio.
    """
    return asistente.conversacion(registry.cargar(), desde or None)


@app.get("/api/asistente/conversaciones")
def api_asistente_conversaciones():
    return {"conversaciones": asistente.conversaciones_anteriores(registry.cargar())}


@app.post("/api/asistente/retomar")
async def api_asistente_retomar(request: Request):
    """Vuelve a una conversación anterior. La UI confirma: corta la actual."""
    if (retirado := _asistente_retirado()) is not None:
        return retirado
    cuerpo = await _objeto_json(request)
    try:
        return asistente.retomar(registry.cargar(), str(cuerpo.get("sesion") or ""))
    except (asistente.AsistenteNoDisponible, tmux.TmuxNoDisponible, RuntimeError,
            ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/asistente/abrir")
def api_asistente_abrir():
    """Arranca la sesión del asistente si no está. Idempotente."""
    if (retirado := _asistente_retirado()) is not None:
        return retirado
    try:
        return {"ok": True, **asistente.asegurar_sesion(registry.cargar())}
    except asistente.AsistenteNoDisponible as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/asistente/enviar")
async def api_asistente_enviar(request: Request):
    if (retirado := _asistente_retirado()) is not None:
        return retirado
    cuerpo = await _objeto_json(request)
    try:
        return {"ok": True, **asistente.enviar(cuerpo.get("texto", ""),
                                               ruta=str(cuerpo.get("pagina") or ""),
                                               titulo=str(cuerpo.get("titulo") or ""))}
    except asistente.DestinoNoAutorizado as exc:
        return {"ok": False, "error": str(exc)}
    except (asistente.AsistenteNoDisponible, ValueError, tmux.DestinoInvalido) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/asistente/compactar")
async def api_asistente_compactar(request: Request):
    """Compactar en dos tiempos, que es como lo pidió el usuario.

    *«La idea es que haga lo mismo que hago en estos chats: que al darle compact,
    el propio chat genere un prompt que se adjuntará con el compact y luego se
    ejecute el compact con ese argumento.»*

    Paso 1 (`preparar`): se le manda un mensaje interno pidiéndole que escriba
    las instrucciones de compactado de su propia conversación.
    Paso 2 (`ejecutar`): se extrae su respuesta del transcript y se lanza
    `/compact <esa respuesta>`.

    Ni el mensaje ni la respuesta se pintan en el chat. La UI hace los dos pasos
    seguidos; van separados para que el segundo pueda esperar a que conteste.
    """
    if (retirado := _asistente_retirado()) is not None:
        return retirado
    cuerpo = await _objeto_json(request)
    proyectos = registry.cargar()
    try:
        if cuerpo.get("paso") != "ejecutar":
            asistente.enviar(asistente.PETICION_DE_COMPACTADO)
            return {"ok": True, "paso": "preparar"}

        conversacion = asistente.conversacion(proyectos)
        if conversacion["ocupado"]:
            return {"ok": False, "esperando": True}

        ruta = asistente.transcript_vivo(proyectos)
        crudo = transcripts.esqueleto(ruta)["mensajes"] if ruta else []
        instrucciones = asistente.extraer_instrucciones(crudo)
        if not instrucciones:
            return {"ok": False, "esperando": True}

        # Las instrucciones son para uso interno: no se devuelven al chat.
        asistente.enviar_comando("compact", instrucciones)
        return {"ok": True, "paso": "ejecutar"}
    except (asistente.AsistenteNoDisponible, asistente.DestinoNoAutorizado,
            ValueError, tmux.DestinoInvalido) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/asistente/responder")
async def api_asistente_responder(request: Request):
    """Contesta el cuadro de permisos de Claude Code desde el chat.

    Existe porque desde la web no hay forma de pulsar «Yes» y la conversación se
    queda colgada sin decir por qué. Sólo se ofrecen «sí, esta vez» y «no»: el
    «no volver a preguntar» amplía los permisos para siempre y eso se decide
    editando `.claude/settings.json`, no con un botón.
    """
    if (retirado := _asistente_retirado()) is not None:
        return retirado
    cuerpo = await _objeto_json(request)
    try:
        return asistente.responder_confirmacion(cuerpo.get("respuesta", ""))
    except (asistente.AsistenteNoDisponible, asistente.DestinoNoAutorizado,
            ValueError) as exc:
        return {"ok": False, "error": str(exc)}


@app.post("/api/asistente/limpiar")
def api_asistente_limpiar():
    """`/clear`. La UI pide confirmación: no es reversible y deja el transcript
    viejo huérfano."""
    if (retirado := _asistente_retirado()) is not None:
        return retirado
    try:
        return {"ok": True, **asistente.enviar_comando("clear")}
    except (asistente.AsistenteNoDisponible, asistente.DestinoNoAutorizado,
            ValueError) as exc:
        return {"ok": False, "error": str(exc)}


# ─────────────────── escritura acotada: lo único que el asistente escribe ───────────────────
#
# 🔴 No hay ningún endpoint de borrado aquí, y no es un olvido (regla dura 16):
# el asistente escribe notas y crea slots dentro del hub, y nada más. Sobre los
# proyectos del usuario es sólo lectura. Añadir un borrado no sería «uno más».


@app.post("/api/nota")
async def api_nota(request: Request):
    """Deja una nota. Sin `slot_id`, en el slot del panel donde el usuario está.

    Si ese panel no tiene slot, responde con la sugerencia de crearlo en vez de
    con un error: ofrecerlo es útil, fallar no.
    """
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        slot_id = cuerpo.get("slot_id")
        return asistente.escribir_nota(
            con, cuerpo.get("texto", ""), int(slot_id) if slot_id else None
        )
    except (ValueError, TypeError) as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.get("/api/programados")
def api_programados(slot: int | None = None):
    con = conexion()
    try:
        return api.programados(con, slot)
    finally:
        con.close()


@app.post("/api/programado")
async def api_programar(request: Request):
    """Programa un mensaje para el panel de un slot.

    La hora llega en UTC porque la manda el navegador, que es el único que sabe
    en qué zona está quien la escribió. `programados.normalizar` rechaza una
    hora sin zona en vez de suponerla (aquí, CST, suponer mal son seis horas).
    """
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        ident = programados.crear(
            con, int(cuerpo.get("slot_id") or 0),
            cuerpo.get("texto", ""), cuerpo.get("cuando", ""),
        )
        return {"ok": True, "id": ident}
    except (ValueError, TypeError) as exc:
        # `SlotDesconocido` hereda de `ValueError`: cae aquí a propósito, con su
        # frase, en vez de salir como un 500 sin motivo.
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


@app.post("/api/programado/{mensaje_id}/cancelar")
def api_cancelar_programado(mensaje_id: int):
    con = conexion()
    try:
        if programados.cancelar(con, mensaje_id):
            return {"ok": True}
        # No es un fallo del servidor: es que ya se entregó, ya caducó o ya
        # estaba cancelado. Decir cuál evita el «no hizo nada» de siempre.
        return {"ok": False,
                "error": "ese mensaje ya no estaba pendiente: se entregó, caducó "
                         "o ya estaba cancelado"}
    finally:
        con.close()


@app.post("/api/slot")
async def api_crear_slot(request: Request):
    cuerpo = await _objeto_json(request)
    con = conexion()
    try:
        return asistente.crear_slot(
            con,
            cuerpo.get("proyecto_id", ""),
            cuerpo.get("nombre", ""),
            cuerpo.get("ruta") or None,
        )
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    finally:
        con.close()


# ───────────────────────────── el secretario ─────────────────────────────
#
# 🔴 `hub-web` sólo deja y lee cosas en la base del secretario: lo que el dueño
# dice, lo que aprueba, lo que enciende. Quien contesta, lee las fuentes y
# ejecuta lo aprobado es `hub-secretario`, el único que abre sus llaves
# (decisión 298). Ninguna ruta de aquí llama a una fuente ni a una acción.

_PESTANAS_SECRETARIO = ("conversacion", "pendientes", "memoria", "avisos", "fuentes", "confianza", "disparadores",
                        "personaje", "voz", "datos")


def _volver_secretario(volver: str, defecto: str) -> str:
    """A dónde volver tras un formulario: sólo dentro de /secretario, nunca a una URL de fuera."""
    return volver if volver.startswith("/secretario") and "//" not in volver else defecto


@app.get("/secretario")
def secretario_vista(request: Request, p: str = "conversacion", aviso: str = "", q: str = "", hilo: str = "",
                     tema: str = "", sin_salir: str = ""):
    if p == "ajustes":
        p = "avisos"
    pestana = p if p in _PESTANAS_SECRETARIO else "conversacion"
    # `q` busca en todas sus notas (SEC-35), y `tema` y `sin_salir` las
    # filtran (C-0424); sólo en su pestaña.
    en_memoria = pestana == "memoria"
    s = api.secretario(pestana, notas_q=q if en_memoria else "", notas_tema=tema if en_memoria else "",
                       notas_sin_salir=en_memoria and sin_salir == "1")
    extra: dict = {}
    if pestana == "pendientes":
        # «Te espera» (C-0201): con `hub.db`, de donde salen las sesiones, el
        # canal y hasta dónde llega el orquestador en cada proyecto. Sólo lee
        # la memoria, como `api.secretario`: ninguna de las dos la crea (C-0099).
        con = conexion()
        try:
            extra["asuntos"] = api.secretario_asuntos(con)
        finally:
            con.close()
    return _vista(request, "secretario.html", {
        "s": s, "aviso": aviso,
        "titulo": s.get("nombre") or "Secretario", "seccion": "secretario",
        # Una conversación de la lista (C-0393): el chat carga hasta ella. Lo
        # que no sea un número se ignora, sin un 422 que tumbe la pantalla.
        "ir_hilo": int(hilo) if hilo.isascii() and hilo.isdigit() and len(hilo) <= 18 and int(hilo) > 0 else None,
        # La galería del personaje (C-0166): todos sus estados, gestos y skins.
        **({"catalogo": api.personaje_catalogo()} if pestana == "personaje" else {}),
        # Sus datos para los trámites (decisión 382): sólo en su pestaña.
        **({"datos": api.secretario_datos()} if pestana == "datos" else {}),
        **extra,
    })


@app.get("/secretario/monitor")
def secretario_monitor_vista(request: Request):
    """El modo monitor (C-0202, decisión 389): el secretario a pantalla entera,
    para una pantalla dedicada, con el personaje yendo a cada puesto."""
    con = conexion()
    try:
        m = api.secretario_monitor(con)
    finally:
        con.close()
    return _vista(request, "secretario_monitor.html", {
        "mon": m, "titulo": m.get("nombre") or "Secretario", "seccion": "secretario"})


@app.get("/talleres")
def talleres_vista(request: Request):
    """Los talleres (C-0220, decisión 391): cada sesión con agente es un
    taller, con sus subagentes en la estación de su oficio. Sólo lectura."""
    con = conexion()
    try:
        datos = api.talleres(con)
    finally:
        con.close()
    return _vista(request, "talleres.html", {"datos": datos, "titulo": "Talleres", "seccion": "talleres"})


@app.get("/secretario/manifest.webmanifest")
def secretario_manifiesto():
    """Para instalarlo en la pantalla de inicio del teléfono (definición 5.x).
    Con su nombre (C-0226): es lo que sale bajo el icono. El `id` no cambia,
    para que renombrarlo no instale una app nueva."""
    nombre = api.nombre_secretario()
    return JSONResponse({
        "id": "/secretario", "name": nombre, "short_name": nombre, "start_url": "/secretario",
        "scope": "/", "display": "standalone", "lang": "es",
        "background_color": "#0d1117", "theme_color": "#0d1117",
        "icons": [{"src": "/static/icono-192.png", "sizes": "192x192", "type": "image/png"},
                  {"src": "/static/icono-512.png", "sizes": "512x512", "type": "image/png"}],
    }, media_type="application/manifest+json")


@app.post("/api/secretario/mensaje")
async def api_secretario_mensaje(request: Request):
    from .secretario import conversacion, memoria

    datos = await _objeto_json(request)
    con = memoria.conectar()
    try:
        r = conversacion.recibir(con, str(datos.get("texto") or ""), str(datos.get("pantalla") or ""),
                                 voz=datos.get("voz") is True, enfoque=str(datos.get("enfoque") or ""),
                                 adjuntos=datos.get("adjuntos") or [], responde_a=datos.get("responde_a"),
                                 dictado=datos.get("dictado") is True, por_voz=datos.get("por_voz") is True)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    finally:
        con.close()
    return JSONResponse({"ok": True, **r})


@app.post("/api/secretario/detener")
async def api_secretario_detener(request: Request):
    """«Detener» del chat (C-0506): sólo deja la petición en la memoria, como
    `mensaje`; quien para es `hub-secretario`. Que paró lo dice el sondeo de
    siempre, no esta respuesta (regla 17). El `Origin` lo mira el middleware."""
    from .secretario import conversacion, memoria

    datos = await _objeto_json(request)
    con = memoria.conectar()
    try:
        r = conversacion.detener(con, datos.get("turno"))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    finally:
        con.close()
    return JSONResponse({"ok": True, **r})


@app.post("/api/secretario/adjuntar")
async def api_secretario_adjuntar(archivo: UploadFile = File(...), pegado: str = Form("")):
    """Lo que se adjunta en el chat: al intercambio, de paso, y su ruta (decisión 383).

    Sólo lo guarda: la ruta viaja después en `adjuntos` del mensaje, y quien
    se lo enseña al modelo es `hub-secretario` (298). El `Origin` lo mira el
    middleware, como en todo POST."""
    from .secretario import conversacion

    # Antes de leerlo a memoria: lo que no va a entrar no se lee.
    if (archivo.size or 0) > intercambio.LIMITE:
        return JSONResponse({"ok": False, "error": _pasa_del_limite()}, status_code=400)
    try:
        r = conversacion.guardar_adjunto(archivo.filename or "archivo", await archivo.read(intercambio.LIMITE + 1), pegado=bool(pegado))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    return JSONResponse({"ok": True, **r})


@app.get("/api/secretario/turnos")
def api_secretario_turnos(desde: int = 0):
    con = conexion()
    try:
        return JSONResponse(api.secretario_turnos(desde, con))
    finally:
        con.close()


@app.get("/api/secretario/anteriores")
def api_secretario_anteriores(antes_de: int = 0, n: int = api.ANTERIORES_POR_PAGINA):
    """Lo ya hablado, por páginas hacia atrás (C-0393). Sólo lee: no es el
    sondeo, y lo pide el chat una vez al abrirse y con «Ver lo anterior»."""
    return JSONResponse(api.secretario_anteriores(antes_de, n))


@app.post("/secretario/nuevo")
def secretario_nuevo(volver: str = Form("")):
    from .secretario import conversacion, memoria

    con = memoria.conectar()
    try:
        conversacion.nuevo_hilo(con)
    finally:
        con.close()
    # Desde el panel (C-0160) se vuelve a la pantalla en la que estaba; sólo
    # una ruta de este hub, nunca otra web.
    destino = volver if volver.startswith("/") and not volver.startswith("//") and "\\" not in volver else "/secretario"
    return _volver(destino, "Conversación nueva: la anterior se resume y se guarda.", fugaz=True)


#: Cuánto de lo que pedía la solicitud repite el «No lo hago…»: con dos de la
#: misma acción, el nombre solo no dice cuál (C-0395).
QUE_PEDIA = 120
#: Cuánto de lo que pedía repite el «Por rehacer…» (C-0587): aquí no basta con
#: saber cuál era, tiene que poder rehacerla sin pedírsela otra vez.
POR_REHACER = 1500


def _por_rehacer(s, piezas, conversacion) -> str:
    """El turno con que el secretario recibe una solicitud por rehacer
    (C-0587, decisión 516): cuál era, para qué y con qué parámetros, tapados
    (C-0431) como se quedó guardada. Empieza por «Por rehacer: », que está en
    `conversacion.PROPIOS_SIN_MODELO`: lo arma el hub, no lo trae nadie de fuera."""
    import json as _json
    import re as _re

    from .secretario import misdatos

    try:
        params = _json.loads(s["params"] or "{}")
    except ValueError:
        params = {}
    datos = "; ".join(f"{piezas.rotulo_parametro(k)}: {v if isinstance(v, str) else _json.dumps(v, ensure_ascii=False)}"
                      for k, v in (params.items() if isinstance(params, dict) else ()))
    que = (s["motivo"] or "").strip().rstrip(" .")
    texto = (f"Por rehacer: «{piezas.nombre_de_accion(s['accion'])}» (solicitud {s['id']}), que ya no se hará."
             + (f" Motivo: {que}." if que else "") + (f" Datos: {datos.rstrip(' .')}." if datos else ""))
    texto = conversacion.extracto(texto, POR_REHACER)
    # Los datos suyos se guardan tapados (C-0431), como «[tu correo]» o
    # `DATO_TAPADO`: que no copie el marcador en la nueva.
    tapado = _re.search(r"\[tu [^\]]+\]", texto) or misdatos.DATO_TAPADO in texto
    return texto + (" Lo que sale entre corchetes como «[tu …]» es un dato suyo tapado: vuelve a sacarlo de sus "
                    "datos, no copies el marcador." if tapado else "")


def _hereda_terceros(con, s, tid: int, memoria) -> None:
    """El cierre que se cita lleva lo que escribió el modelo de la solicitud
    (su motivo, sus parámetros): si aquel hilo leyó de terceros —o no tenía,
    porque nació en un disparador—, el hilo donde cae queda marcado igual
    (508, tras la revisión de C-0587). Cae en otro si el suyo se cerró."""
    if memoria.leyo_terceros(con, s["hilo"]):
        destino = con.execute("SELECT hilo FROM turno WHERE id = ?", (tid,)).fetchone()["hilo"]
        memoria.marcar_terceros(con, destino, de=f"solicitud {s['id']}")


def _decidir_solicitud(sid: int, decision: str, por_que: str = "", huella: str = "") -> str | None:
    """Aprobar, rechazar o complementar. Aprobar sólo la marca: la ejecuta
    `hub-secretario`. Devuelve el error, dicho para el dueño, o None. La única
    que deciden las dos rutas (la del formulario y la de la tarjeta o la
    notificación).

    `por_que`, al rechazar (C-0395): lo que el dueño dice que estaba mal.
    Entra tal cual como un mensaje suyo (`conversacion.recibir`, 351) que cita
    el «No lo hago…» (406), y queda pendiente para que el secretario lo
    conteste. 🔴 No se copia a la solicitud ni a la bitácora: vive una vez, en
    su turno, y la bitácora guarda el puntero. Vacío, rechazo a secas.

    `complementar` (C-0587, decisión 516): estaba casi bien y le falta algo.
    `por_que` es obligatorio (lo que le falta). La cierra como `complementada`,
    final como un rechazo —nunca se ejecuta—, y le devuelve al secretario lo
    que dijo, igual que el porqué de un rechazo pero citando un «Por
    rehacer…» que lleva lo que pedía. Él propone una nueva, con su huella y
    su sí (303): complementar no aprueba nada.

    `huella`: la que se le enseñó con la solicitud (C-0575, 508). Si la
    acción la declara (`Accion.huella`), aprobar exige que case con la de
    sus parámetros ahora: lo que aprueba es lo que vio, no otra orden."""
    from .secretario import conversacion, memoria, piezas

    if decision not in ("aprobar", "rechazar", "complementar"):
        return "Decisión no válida."
    por_que = (por_que or "").strip() if decision != "aprobar" else ""
    if decision == "complementar" and not por_que:
        return "Escribe qué le falta: es lo que le llega para rehacerla."
    estado = {"aprobar": "aprobada", "rechazar": "rechazada", "complementar": "complementada"}[decision]
    con = memoria.conectar()
    try:
        # Todo o nada (tras la revisión): la conexión va en autocommit, y un
        # fallo a mitad dejaba la solicitud rechazada, el «No lo hago…» sin su
        # motivo y la bitácora vacía. Dentro, `decir` y `recibir` no abren
        # otra (`_a_solas` mira `in_transaction`), y `BEGIN IMMEDIATE` deja a
        # quien reclama esperando, como antes (C-0315).
        with db.transaccion(con):
            if decision == "aprobar":
                error = _huella_que_falla(con, sid, huella)
                if error:
                    return error
            # Aprobada, se ejecuta con sus parámetros: en claro. Rechazada o
            # complementada, no se ejecutará nunca y no los necesita: se quedan
            # tapados (C-0431). Primero se decide: sólo si la fila cambió se
            # escribe en el chat, y una que ya estaba resuelta no deja el
            # motivo suelto.
            s = memoria.resolver_solicitud(con, sid, estado, solo_pendiente=True,
                                           params=None if decision == "aprobar" else piezas.solicitud_tapada(con, sid))
            if decision == "rechazar" and s is not None:
                resultado = "el dueño dijo que no"
                # Sin hilo (nació en un disparador) y sin motivo, como siempre:
                # nada en el chat. Con motivo, al hilo abierto o a uno nuevo (360).
                if s["hilo"] or por_que:
                    que = conversacion.extracto(s["motivo"] or "", QUE_PEDIA).rstrip(" .")
                    tid = conversacion.decir(con, s["hilo"],
                                             f"No lo hago: rechazaste «{piezas.nombre_de_accion(s['accion'])}»"
                                             + (f" ({que})." if que else "."))
                    if por_que:
                        _hereda_terceros(con, s, tid, memoria)
                        suyo = conversacion.recibir(con, por_que, responde_a=tid)
                        resultado += f", y dijo por qué (turno {suyo['turno']})"
                memoria.apuntar(con, s["accion"], nivel="rechazada", motivo=s["motivo"], resultado=resultado)
            elif decision == "complementar" and s is not None:
                # Siempre hay texto: al hilo de la solicitud, o al abierto si
                # nació en un disparador (360). Su aporte, tal cual y sin
                # enmarcar: lo escribió él (351), no es de terceros.
                tid = conversacion.decir(con, s["hilo"], _por_rehacer(s, piezas, conversacion))
                _hereda_terceros(con, s, tid, memoria)
                suyo = conversacion.recibir(con, por_que, responde_a=tid)
                # Corta la racha de aprobadas como un rechazo (303): «casi» no
                # es «sí» para sugerir `auto`.
                memoria.apuntar(con, s["accion"], nivel="complementada", motivo=s["motivo"],
                                resultado=f"el dueño pidió rehacerla con lo que dijo (turno {suyo['turno']})")
    finally:
        con.close()
    return None if s is not None else "Esa solicitud ya estaba resuelta."


def _huella_que_falla(con, sid: int, huella: str) -> str | None:
    """Por qué no se puede aprobar `sid` con esa huella, o None (C-0575)."""
    import json as _json

    from .secretario import piezas

    fila = con.execute("SELECT accion, params FROM solicitud WHERE id = ?", (sid,)).fetchone()
    if fila is None:
        return None              # la dice «ya estaba resuelta» quien sigue
    accion = piezas.acciones().get(fila["accion"])
    try:
        params = _json.loads(fila["params"] or "{}")
    except ValueError:
        params = {}
    esperada = accion.huella(params if isinstance(params, dict) else {}) if accion else None
    if esperada is not None and (huella or "") != esperada:
        return ("Esa orden no es la que tenías delante: vuelve a abrir Pendientes, léela y apruébala ahí."
                if huella else "Esto se aprueba en Pendientes, viendo la orden exacta.")
    return None


@app.post("/secretario/solicitud/{sid}")
def secretario_solicitud(sid: int, decision: str = Form(...), volver: str = Form(""), por_que: str = Form(""),
                         huella: str = Form("")):
    destino = _volver_secretario(volver, "/secretario?p=pendientes")
    error = _decidir_solicitud(sid, decision, por_que, huella)
    if error:
        return _volver(destino, error)
    if decision == "aprobar":
        return _volver(destino, "Aprobada: el secretario la hace en unos segundos.", fugaz=True)
    if decision == "complementar":
        return _volver(destino, "Le llega lo que falta: la rehace y te pide el sí otra vez.", fugaz=True)
    return _volver(destino, "Rechazada: tu porqué le llega en la conversación." if por_que.strip() else "Rechazada.",
                   fugaz=True)


@app.post("/api/secretario/solicitud/{sid}")
async def api_secretario_solicitud(sid: int, request: Request):
    """Lo mismo, desde los botones de la notificación (el service worker no
    sigue redirecciones de formulario: necesita una respuesta que leer)."""
    datos = await _objeto_json(request)
    # El porqué o lo que le falta, de la tarjeta del chat (C-0395, C-0587);
    # la notificación no lo manda.
    por_que = datos.get("por_que") if isinstance(datos.get("por_que"), str) else ""
    huella = datos.get("huella") if isinstance(datos.get("huella"), str) else ""
    error = _decidir_solicitud(sid, str(datos.get("decision") or ""), por_que, huella)
    return JSONResponse({"ok": not error, "error": error})


@app.post("/secretario/compromiso/{cid}/editar")
def secretario_compromiso_editar(cid: int, que: str = Form(""), vence: str = Form(""), recordar: str = Form(""),
                                 volver: str = Form("")):
    """Corregir a mano lo que el triaje entendió mal: el texto y las fechas.
    Es un gesto suyo: uno sugerido queda validado (C-0566)."""
    from .secretario import memoria
    from .secretario.tiempo import a_utc

    destino = _volver_secretario(volver, "/secretario?p=pendientes")
    con = memoria.conectar()
    try:
        memoria.editar_compromiso(con, cid, que=que, vence=a_utc(vence) if vence.strip() else None,
                                  recordar_en=a_utc(recordar) if recordar.strip() else None, validar=True)
    except ValueError as exc:
        return _volver(destino, str(exc))
    finally:
        con.close()
    return _volver(destino, "Guardado.", fugaz=True)


@app.post("/secretario/compromiso/{cid}/validar")
def secretario_compromiso_validar(cid: int, volver: str = Form("")):
    """«Quedármelo» en un pendiente sugerido (C-0566, decisión 503): pasa a
    ser suyo y deja de caducar a los 3 días. El `Origin` lo mira el
    middleware, como en todo POST."""
    from .secretario import memoria

    destino = _volver_secretario(volver, "/secretario?p=pendientes")
    con = memoria.conectar()
    try:
        memoria.validar_compromiso(con, cid)
    except ValueError as exc:
        return _volver(destino, str(exc))
    finally:
        con.close()
    return _volver(destino, "Es tuyo: ya no caduca a los 3 días.", fugaz=True)


@app.post("/secretario/compromiso/{cid}")
def secretario_compromiso(cid: int, estado: str = Form(...), volver: str = Form("")):
    from .secretario import memoria

    destino = _volver_secretario(volver, "/secretario?p=pendientes")
    con = memoria.conectar()
    try:
        memoria.cerrar_compromiso(con, cid, estado)
    except ValueError as exc:
        return _volver(destino, str(exc))
    finally:
        con.close()
    return _volver(destino, None)


#: «En 1 h» en el aviso de un recordatorio (C-0407).
APLAZAR_MIN = 60


@app.post("/api/secretario/compromiso/{cid}")
async def api_secretario_compromiso(cid: int, request: Request):
    """«Hecho» y «En 1 h» desde el aviso de un recordatorio (C-0407): las
    mismas puertas que los dos formularios de Pendientes, contestadas en JSON
    porque el service worker no sigue redirecciones. El `Origin` lo mira el
    middleware, como en todo POST."""
    from .secretario import memoria

    accion = str((await _objeto_json(request)).get("accion") or "")
    if accion not in ("hecho", "aplazar"):
        return JSONResponse({"ok": False, "error": "Acción no válida."})
    con = memoria.conectar()
    try:
        if accion == "hecho":
            memoria.cerrar_compromiso(con, cid, "hecho", solo_abierto=True)
        else:
            memoria.aplazar_aviso(con, cid, APLAZAR_MIN)
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)})
    finally:
        con.close()
    return JSONResponse({"ok": True, "error": None})


@app.post("/secretario/compromisos/cerrar")
def secretario_compromisos_cerrar(ids: list[str] = Form([]), estado: str = Form(""), volver: str = Form("")):
    """«Vencidos o de hoy» de Pendientes: los marcados, hechos o descartados
    de una vez (SEC-34, C-0373). Por la misma puerta que el botón de cada uno,
    `memoria.cerrar_compromiso`, una vez por compromiso; y sólo los que siguen
    en esa lista y abiertos: uno que se movió o se cerró en otra pestaña no se
    toca. Nada se cierra sin que él lo marque. `def` y no `async`, como sus
    hermanas: SQLite bloquea, y en el bucle de eventos pararía la terminal. El
    `Origin` lo comprueba el middleware, como en todo POST."""
    from .secretario import memoria

    destino = _volver_secretario(volver, "/secretario?p=pendientes")
    if estado not in ("hecho", "descartado"):
        return _volver(destino, "Eso no se puede hacer con varios a la vez: hecho o descartado.")
    try:
        marcados = {int(x) for x in ids}
    except ValueError:
        return _volver(destino, "Eso no es un compromiso.")
    if not marcados:
        return _volver(destino, "Marca primero los que quieras cerrar.")
    con = memoria.conectar()
    try:
        cerrar = [c["id"] for c in memoria.vencidos_o_de_hoy(con) if c["id"] in marcados]
        for cid in cerrar:
            memoria.cerrar_compromiso(con, cid, estado)
    finally:
        con.close()
    n, sobran = len(cerrar), len(marcados) - len(cerrar)
    if not n:
        return _volver(destino, "Ninguno de los marcados seguía vencido o de hoy: no se tocó nada.")
    aviso = (f"{n} {'cerrado' if n == 1 else 'cerrados'} como {'hecho' if n == 1 else 'hechos'}."
             if estado == "hecho" else f"{n} {'descartado' if n == 1 else 'descartados'}.")
    if sobran:
        aviso += (f" {sobran} ya no {'estaba' if sobran == 1 else 'estaban'} entre los vencidos o de hoy:"
                  " no se tocó.")
    return _volver(destino, aviso, fugaz=not sobran)


# ── «Te espera»: los asuntos (C-0201, decisiones 379-381) ──
#
# Cada respuesta vuelve por la puerta de su dueño (380): el permiso, por su
# solicitud; el orquestador, por `/orquestador/responder` y `/confirmar`. Aquí
# sólo lo que hace el dueño con un asunto: anotarlo, delegarlo o pedir que se
# lo preparen, callarlo, darlo por hecho, reabrirlo o contestar uno propio.


def _recontar_asuntos(con) -> None:
    """La cuenta del globo al día en cuanto él hace algo: si esperara a la
    vuelta de `hub-secretario` (30 s), el globo seguiría contando lo que acaba
    de ver o de resolver. Lo que falle no deshace lo hecho: se dice en el
    registro y la vuelta siguiente lo arregla (regla dura 21)."""
    from .secretario import asuntos

    try:
        asuntos.recalcular(con)
    except Exception as exc:  # noqa: BLE001
        print(f"[secretario] no se pudo recontar los asuntos: {exc}", flush=True)


@app.post("/secretario/asuntos/vista")
async def secretario_asuntos_vista(request: Request):
    """`{"claves": [...]}`: lo que el dueño tiene delante deja de ser nuevo (379)."""
    datos = await _objeto_json(request)
    # Lee las fuentes (los `ESTADO.md` pueden vivir en /mnt/c): en un hilo,
    # para no parar el bucle de eventos, terminal incluida (como `api_voz`).
    return await run_in_threadpool(_marcar_vistos, datos.get("claves"))


def _marcar_vistos(claves) -> JSONResponse:
    """Lo que el dueño tiene delante en «Te espera» deja de contar como nuevo
    (379). POST y no al pintar: una pantalla que escribe al cargar no es sólo
    mirar (lo vigila `hub.recorrido`), y la pide el JS cuando él está.

    Sólo se marcan las claves que existen ahora: los números de solicitudes y
    del canal son correlativos, y una clave vieja marcaría como vista una que
    aún no ha llegado."""
    from .secretario import asuntos, memoria

    if (not isinstance(claves, list) or len(claves) > 200
            or not all(isinstance(c, str) for c in claves)):
        return JSONResponse({"ok": False, "error": "claves es una lista de textos"}, status_code=400)
    if not memoria.existe():
        return JSONResponse({"ok": True, "vistas": 0})
    pedidas: dict[str, str] = {}
    for c in claves:
        try:
            pedidas[c] = asuntos.clase_de(c)
        except ValueError:
            continue
    if not pedidas:
        return JSONResponse({"ok": True, "vistas": 0})
    hub = conexion()
    con = None
    try:
        con = memoria.conectar()
        existen = {a.clave: a.estado for a in asuntos.reunir(
            con, hub=hub, clases=tuple(set(pedidas.values())), todos=True).asuntos}
        # Sólo las nuevas: `marcar` ya no toca lo demás, pero así la cuenta
        # se rehace sólo si algo cambió.
        vistas = [c for c in pedidas if existen.get(c) == "nueva"]
        for c in vistas:
            asuntos.marcar(con, c, "vista")
        if vistas:
            _recontar_asuntos(con)
    finally:
        hub.close()
        if con is not None:
            con.close()
    return JSONResponse({"ok": True, "vistas": len(vistas)})


@app.post("/secretario/asuntos/accion")
def secretario_asuntos_accion(clave: str = Form(""), como: str = Form(""), volver: str = Form(""),
                              texto: str = Form("")):
    """Lo que el dueño hace con un asunto desde su botón (381). El botón es su
    sí, también para entrar en el proyecto (regla dura 7, 279): no lleva un
    segundo diálogo. Sólo vale lo que «Te espera» le ofrece ahora a ese asunto
    (`api.secretario_asunto`): delegar algo legal, de un proyecto sin alcance
    o con `never` no se puede ni escribiendo el formulario a mano."""
    from .secretario import asuntos, memoria

    destino = _volver_secretario(volver, "/secretario?p=pendientes")
    if como not in api.COMO_ASUNTO:
        return _volver(destino, "Acción no válida.")
    hub = conexion()
    try:
        try:
            a = api.secretario_asunto(hub, clave)
        except (ValueError, RuntimeError) as exc:
            return _volver(destino, f"No se hizo: {exc}")
        if a is None:
            return _volver(destino, "Ese asunto ya no está: se resolvió donde vivía.")
        if como not in a["como"]:
            return _volver(destino, "Eso no se puede hacer con este asunto.")
        con = memoria.conectar()
        try:
            # Anotar y delegar, por la misma regla que el modelo (`asuntos.anotar`
            # y `asuntos.delegar`, 381): la marca se pone antes de crear nada,
            # así que dos clics no dan dos tareas ni dos compromisos.
            if como == "anotar":
                asuntos.anotar(con, clave, a["que"])
                aviso = "Anotado en tus compromisos."
            elif como in ("delegar", "preparar"):
                tarea, como = asuntos.delegar(con, clave, como=como, hub=hub, confirmado=True, por="boton")
                aviso = (f"{'Pedido que te lo preparen' if como == 'preparar' else 'Delegado'}: tarea {tarea} "
                         "del orquestador, se sigue en /orquestador.")
            elif como == "callar":
                asuntos.marcar(con, clave, "callada")
                aviso = "No te lo vuelvo a sugerir. Está en «Reabrir lo callado»."
            elif como == "hecho":
                asuntos.marcar(con, clave, "resuelta")
                aviso = "Hecho."
            elif como == "reabrir":
                asuntos.reabrir(con, clave)
                aviso = "Vuelve a estar en «Te espera»."
            else:
                f = asuntos.responder(con, a["id"], texto)
                aviso = "Contestado: le llega al proyecto."
                if f["respuesta"] != texto.strip()[:4000]:
                    # Que lo sepa ahora, no al leer la guía (382).
                    aviso += " Le llega con tus datos o llaves tapados; si los necesita, dáselos tú."
            _recontar_asuntos(con)
        except (ValueError, OSError, RuntimeError) as exc:   # OSError: la carpeta del orquestador
            return _volver(destino, f"No se hizo: {exc}")
        except sqlite3.Error as exc:   # la memoria ocupada: se dice, no un 500 (regla dura 21)
            return _volver(destino, f"No se hizo: la memoria del secretario no respondió ({exc}).")
        finally:
            con.close()
    finally:
        hub.close()
    return _volver(destino, aviso, fugaz=True)


@app.post("/secretario/nota/{nid}")
def secretario_nota(nid: int, texto: str = Form(""), borrar: str = Form(""), volver: str = Form("")):
    from .secretario import memoria

    # A la misma búsqueda de notas, si venía de una (SEC-35): sin ella, la
    # nota vieja que se acababa de corregir desaparecía de la vista.
    destino = _volver_secretario(volver, "/secretario?p=memoria")
    con = memoria.conectar()
    try:
        antes = con.total_changes
        if borrar:
            memoria.borrar_nota(con, nid)
        elif texto.strip():
            memoria.editar_nota(con, nid, texto)
        else:
            return _volver(destino, "No se guardó: una nota no se queda vacía; para quitarla, bórrala.")
        # `memoria` no dice si la nota estaba, y la conexión sí cuenta las filas
        # que tocó: sin esto salía «Nota guardada.» sobre una que ya no existía
        # (C-0175).
        if con.total_changes == antes:
            return _volver(destino, "Esa nota ya no existe.")
    finally:
        con.close()
    return _volver(destino, "Nota borrada." if borrar else "Nota guardada.", fugaz=True)


@app.post("/secretario/datos/{campo}")
def secretario_dato(campo: str, como: str = Form(...), valor: str = Form(""), volver: str = Form(""),
                    visto: str = Form("")):
    """Su sí sobre uno de sus datos (decisión 382): `confirmar` lo propuesto,
    `corregir` (o escribirlo a mano: queda confirmado porque lo escribe él) u
    `olvidar`, que lo borra del archivo. Es el único camino a «confirmado»:
    el secretario sólo propone. Después, el asunto `dato:<campo>` queda
    resuelto, si lo había.

    `confirmar` lleva `visto`, el valor que la pantalla enseñaba (C-0430): si
    ya no es el propuesto, no se confirma y se dice. Sin él no se confirma:
    no se sabe qué vio."""
    from .secretario import asuntos, memoria, misdatos

    destino = _volver_secretario(volver, "/secretario?p=datos")
    if campo not in misdatos.CAMPOS:
        return _volver(destino, "Ese dato no está en la lista de tus datos.")
    nombre = misdatos.nombre(campo)
    try:
        if como == "confirmar":
            if not visto.strip():
                return _volver(destino, f"{nombre}: no sé qué valor tenías delante. Recarga la página y "
                                        "vuelve a pulsar Confirmar.")
            misdatos.confirmar(campo, esperado=visto)
            hecho = f"{nombre}: confirmado. Te pedirá permiso antes de mandarlo a otro sitio."
        elif como == "corregir":
            misdatos.confirmar(campo, valor)
            hecho = f"{nombre}: guardado y confirmado."
        elif como == "olvidar":
            hecho = f"{nombre}: olvidado, ya no está en tu ficha." if misdatos.olvidar(campo) \
                else f"{nombre}: no estaba en tu ficha."
        else:
            return _volver(destino, f"No sé «{como}»: es confirmar, corregir u olvidar.")
    except ValueError as exc:  # también `FichaIlegible`: se dice, no se reescribe a ciegas
        return _volver(destino, f"{nombre}: {exc}")
    except OSError as exc:  # sin permiso o sin disco: se dice en la pantalla, no un 500 (regla 21)
        return _volver(destino, f"{nombre}: no se pudo guardar tu ficha ({exc}).")
    # Sin memoria no hay asunto que cerrar, y abrirla la crearía.
    if memoria.existe():
        con = memoria.conectar()
        try:
            clave = f"dato:{campo}"
            a = asuntos.buscar(con, clave)
            if a is not None and a.estado != "resuelta":
                asuntos.marcar(con, clave, "resuelta")
        finally:
            con.close()
    return _volver(destino, hecho, fugaz=True)


@app.post("/secretario/fuente/{fid}")
def secretario_fuente(fid: str, activa: str = Form(""), incluir: str = Form(""), excluir: str = Form("")):
    from .secretario import piezas

    if fid not in piezas.fuentes():
        return _volver("/secretario?p=fuentes", "Esa fuente no existe.")
    datos = piezas.ajustes_fuentes()
    actual = datos.setdefault(fid, {})
    actual["activa"] = bool(activa)
    actual["incluir"] = [x.strip() for x in incluir.split(",") if x.strip()]
    actual["excluir"] = [x.strip() for x in excluir.split(",") if x.strip()]
    piezas.guardar_ajustes_fuentes(datos)
    return _volver("/secretario?p=fuentes", "Guardado. Se aplica en la próxima lectura (como mucho, unos minutos).",
                   fugaz=True)


@app.post("/secretario/nivel")
def secretario_nivel(accion: str = Form(...), nivel: str = Form(...)):
    from .secretario import piezas

    try:
        piezas.poner_nivel(accion, nivel)
    except ValueError as exc:
        return _volver("/secretario?p=confianza", str(exc))
    # Se dice: sin recargar y sin aviso no se sabía si se había guardado (C-0229).
    nombre = piezas.acciones()[accion].nombre or accion
    return _volver("/secretario?p=confianza", f"Guardado: «{nombre}» queda en {nivel}.", fugaz=True)


@app.get("/secretario/sw.js")
def secretario_sw():
    """El service worker de los avisos (decisión 311). Bajo /secretario/ para
    que su alcance sea sólo esta app, y sin caché: es código que decide qué
    se enseña al tocar un aviso, y uno viejo enseñaría lo que ya no es."""
    return FileResponse(Path(__file__).parent / "static" / "secretario-sw.js", media_type="text/javascript",
                        headers={"Cache-Control": "no-cache"})


@app.post("/api/secretario/push/alta")
async def api_secretario_push_alta(request: Request):
    """El navegador se suscribió: se guarda su dirección y sus claves públicas.
    El origen sale de la cabecera ya comprobada (mismo origen), no del cuerpo.

    `motivo` dice qué alta es (`memoria.MOTIVOS_ALTA`). Sin él cuenta como la
    de abrir la app, que no vuelve a apuntar un aparato quitado: sólo lo hace
    quien dice que es el botón, y un cliente o un service worker de antes no
    lo dice (C-0232). Lo que no se puede cubrir: un service worker de antes
    que **renueva** manda una dirección nueva y no la vieja, así que no hay
    forma de reconocer el aparato y vuelve como «renovada». Se ve en la lista
    y se puede quitar otra vez (revisor)."""
    from .secretario import memoria

    datos = await _objeto_json(request)
    claves = datos.get("keys") or {}
    con = memoria.conectar()
    try:
        sid = memoria.dar_de_alta(con, str(datos.get("endpoint") or ""), str(claves.get("p256dh") or ""),
                                  str(claves.get("auth") or ""), str(datos.get("aparato") or ""),
                                  request.headers.get("origin") or "", motivo=str(datos.get("motivo") or "abrir"),
                                  anterior=str(datos.get("anterior") or ""))
    except ValueError as exc:
        return JSONResponse({"ok": False, "error": str(exc)}, status_code=400)
    finally:
        con.close()
    if sid is None:
        # El `error` es para un cliente de antes, que sólo sabe enseñar eso.
        return JSONResponse({"ok": False, "quitado": True,
                             "error": "quitaste este aparato de la lista; «Activar avisos aquí» lo vuelve a apuntar"})
    return JSONResponse({"ok": True, "id": sid})


@app.post("/api/secretario/push/baja")
async def api_secretario_push_baja(request: Request):
    from .secretario import memoria

    datos = await _objeto_json(request)
    con = memoria.conectar()
    try:
        memoria.desuscribir(con, str(datos.get("endpoint") or ""))
    finally:
        con.close()
    return JSONResponse({"ok": True})


@app.post("/api/secretario/ingles")
async def api_secretario_ingles(request: Request):
    """Pone o quita el modo inglés (C-0159). Vive en el servidor: vale en
    cualquier aparato y lo lee el servicio al marcar cada turno."""
    from .secretario import conversacion, memoria

    datos = await _objeto_json(request)
    con = memoria.conectar()
    try:
        conversacion.poner_ingles(con, datos.get("activo") is True)
        activo = conversacion.ingles(con)
    finally:
        con.close()
    return JSONResponse({"ok": True, "activo": activo})


@app.post("/api/secretario/push/prueba")
def api_secretario_push_prueba():
    """`hub-web` no tiene la clave para mandarlo (decisión 298): deja el
    encargo y lo manda `hub-secretario` en un segundo."""
    from .secretario import memoria

    con = memoria.conectar()
    try:
        memoria.poner(con, "aviso_prueba", memoria.ahora())
    finally:
        con.close()
    return JSONResponse({"ok": True})


@app.post("/salud/levantar")
def salud_levantar(nombre: str = Form("")):
    """«Arrancarlo» en la salud de Máquina (C-0509, decisión 479): el botón en
    vez del `systemctl` que se le pedía escribir. `salud.levantar` sólo
    arranca los de su lista y los ya habilitados; espera su señal en el pool de
    hilos (ruta síncrona). El `Origin` lo mira el middleware."""
    try:
        estado, texto = salud.levantar(nombre)
    except ValueError as exc:
        return _volver("/maquina#salud", f"No se arrancó: {exc}.")
    if estado == "encendido":
        return _volver("/maquina#salud", texto, fugaz=True)
    return _volver("/maquina#salud", texto, hecho=estado == "sin-senal")


@app.post("/secretario/encender")
def secretario_encender():
    """«Encenderlo» del aviso de apagado (C-0235, decisión 400). El nombre va
    escrito aquí, nunca en la petición, y `salud.encender` sólo enciende los de
    su lista. Tarda lo que tarda en dar su primer latido (hasta 30 s): la ruta
    es síncrona, así que lo espera en el pool de hilos, no en el bucle."""
    estado, texto = salud.encender("hub-secretario")
    if estado == "encendido":
        return _volver("/secretario", texto, fugaz=True)
    # Arrancó pero aún no late: se hizo, y hay algo que decir que no se va solo.
    return _volver("/secretario", texto, hecho=estado == "sin-senal")


@app.post("/secretario/aparato/{sid}/quitar")
def secretario_aparato_quitar(sid: int, huella: str = Form("")):
    from .secretario import memoria

    con = memoria.conectar()
    try:
        quitado = memoria.quitar_aparato(con, sid, huella)
    finally:
        con.close()
    if not quitado:
        return _volver("/secretario?p=avisos", "Ese aparato ya no estaba en la lista; no se quitó nada.", fugaz=True)
    return _volver("/secretario?p=avisos", "Ese aparato ya no recibe avisos, aunque vuelva a abrir la app, hasta que "
                   "pulses «Activar avisos aquí» en él.", fugaz=True)


@app.post("/secretario/disparadores")
def secretario_disparadores(texto: str = Form("")):
    from .secretario import disparadores

    try:
        lista = disparadores.guardar_crudo(texto)
    except Exception as exc:  # noqa: BLE001 — YAML mal escrito: se dice qué y no se guarda
        return _volver("/secretario?p=disparadores", f"No se guardó: {exc}")
    return _volver("/secretario?p=disparadores", f"Guardados {len(lista)} disparadores.", fugaz=True)


@app.post("/secretario/personaje")
def secretario_personaje(personaje: str = Form("")):
    """Elige quién es el secretario (C-0188). Vive en su memoria, como el modo
    inglés: vale en todos los aparatos. Sin `data-sin-recarga` a propósito:
    cambia también el de la cabecera, que es una escena viva del JS y una
    región repintada la dejaría sin animar. Se vuelve a la carta elegida
    (`#pj-<id>`): en el teléfono son seis filas, y recargar arriba del todo
    te sacaba de donde estabas (C-0229)."""
    from .secretario import memoria, personaje as _pj

    con = memoria.conectar()
    try:
        _pj.elegir(con, personaje)
    except ValueError as exc:
        return _volver("/secretario?p=personaje", f"No se cambió: {exc}.")
    finally:
        con.close()
    return _volver(f"/secretario?p=personaje#pj-{personaje}", f"Ahora es {api.personaje_vista(personaje)['nombre']}.",
                   fugaz=True)


@app.post("/secretario/en-todo-el-hub")
def secretario_poner_en_todo(si: str = Form("")):
    """Que te hable él en la pestaña de abajo de todas las pantallas, en el
    sitio del asistente (C-0239, decisión 403). Vive en su memoria, como el
    nombre: la web no reescribe `secretario.yml`. Ponerlo, sólo si late;
    quitarlo, siempre. En /secretario no hay pestaña abajo, así que el aviso
    dice dónde se nota."""
    from .secretario import conversacion, memoria

    activo = si == "1"
    con = memoria.conectar()
    try:
        if activo and not api.secretario_late(con):
            return _volver("/secretario?p=personaje#en-todo",
                           "No se puso: no está en marcha. Arriba dice por qué.")
        conversacion.poner_en_todo_el_hub(con, activo)
    finally:
        con.close()
    if activo:
        texto = "Hecho: en las demás pantallas te habla él, abajo a la derecha."
    else:
        texto = "Quitado: en las demás pantallas ya no te habla él abajo."
    return _volver("/secretario?p=personaje#en-todo", texto, fugaz=True)


@app.post("/secretario/nombre")
def secretario_nombre(nombre: str = Form("")):
    """Cómo se llama (C-0226), junto al personaje y por la misma razón: vive en
    su memoria y vale en todos los aparatos. Vacío vuelve a «Secretario»."""
    from .secretario import memoria, personaje as _pj

    con = memoria.conectar()
    try:
        puesto = _pj.nombrar(con, nombre)
    except ValueError as exc:
        return _volver("/secretario?p=personaje", f"No se cambió: {exc}.")
    finally:
        con.close()
    # El prompt sólo se manda al abrir una conversación: la que está en curso
    # sigue con el de antes (motor, `--resume`). Se dice, no se finge (arquitecto).
    return _volver("/secretario?p=personaje",
                   f"Ahora se llama {puesto}. Lo sabrá desde la próxima conversación.", fugaz=True)


@app.post("/secretario/disparadores/nuevo")
async def secretario_disparador_nuevo(request: Request):
    """El formulario (decisión 320): arma el disparador y lo añade al archivo."""
    from .secretario import disparadores

    form = await request.form()
    campos = {k: form.get(k, "") for k in ("nombre", "clase", "hora", "minutos", "fuente", "conversacion",
                                            "menciona", "para_mi", "que", "pide", "haz")}
    campos["dias"] = form.getlist("dias")
    try:
        d = disparadores.de_formulario(campos)
        disparadores.anadir(d)
    except Exception as exc:  # noqa: BLE001 — lo que falte se le dice, y no se guarda nada
        return _volver("/secretario?p=disparadores", f"No se guardó: {exc}.")
    return _volver("/secretario?p=disparadores", f"Guardado: {disparadores.describir(d)}", fugaz=True)


@app.post("/secretario/disparadores/{indice}/quitar")
def secretario_disparador_quitar(indice: int):
    from .secretario import disparadores

    try:
        disparadores.quitar(indice)
    except Exception as exc:  # noqa: BLE001
        return _volver("/secretario?p=disparadores", f"No se quitó: {exc}.")
    return _volver("/secretario?p=disparadores", "Quitado.", fugaz=True)
