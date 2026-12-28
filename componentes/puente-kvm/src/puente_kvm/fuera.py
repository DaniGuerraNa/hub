"""La web completa del puente desde fuera, tras su propia puerta (C-0601 del hub).

Por el puerto que la persona publica en su red privada (`movil.PUERTO`) se
llega a `/movil` y, con el interruptor «Usar el puente completo desde fuera»,
a la misma web de siempre. No es otra web: es la principal, detrás de esta
puerta, que mira cada petición y cada WebSocket en este orden:

1. **El nombre y el aparato** (`movil.Puerta`, la de `/movil`): el nombre de
   fuera que admite el hub y el alta por QR. Sin segunda lista ni segundo cliente.
2. **El interruptor** `completo` de `movil.Estado`, apagado de fábrica.
3. **La clase de la ruta**, de una lista cerrada (`DE_FUERA`, `CON_TERMINAL`,
   `SOLO_DE_CASA`): la que no está en ninguna no sale, y una prueba exige que
   estén todas. Lo que piden el MCP, los hooks y el hub es sólo de casa: ahí la
   web los distingue por no traer `Origin`, y desde fuera eso no puede valer.
4. **El `Origin`**, exacto y con https, en todo lo que no sea leer.
5. **La terminal remota del hub** (decisión 163), para lo que da una shell o
   equivale a ella.

Lo que pasa lleva en su `scope` la marca `MARCA`: es lo que admite `app.py` en
lugar de los nombres de casa. 🔴 `config.HOSTS` no lleva nunca un nombre de
fuera y el `Host` no se reescribe: con cualquiera de las dos cosas, el puerto de
casa aceptaría ese nombre sin preguntar por el aparato.

Una conexión larga (los WebSocket y el directo por imágenes) sólo pasa la puerta
al abrirse, así que se vuelve a preguntar por ella cada `REVISAR_S` y se corta si
ya no podría entrar.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from starlette.requests import HTTPConnection, Request
from starlette.responses import JSONResponse
from starlette.routing import Match

from . import movil
from .movil import Cerrada

#: Dónde va en el `scope` lo que comprobó la puerta: `{host, aparato, terminal}`.
#: Sólo la pone ella: de la red no llega ninguna clave del `scope`.
MARCA = "puente.fuera"

REVISAR_S = 5.0
#: Lo que aguanta abierto lo que ya lo estaba si el hub no contesta (se reinicia
#: al actualizarse). Nada nuevo entra mientras tanto. 🔴 A propósito, el control
#: que Claude ya tiene no se toca por esto, ni pasado el margen: que el hub se
#: caiga no puede cortarle un encargo a medias a quien está de viaje. Le siguen
#: valiendo sus 10 minutos sin actividad (`control.INACTIVIDAD_S`).
MARGEN_S = 60.0
#: Lo que se espera a que lo cortado acabe por las buenas antes de cancelarlo.
GRACIA_S = 0.5
#: Y lo que se espera al último envío: a quien no lee no se le puede cerrar.
CIERRE_S = 3.0

# Con qué se cierra un WebSocket. Los dos primeros, los del hub en su terminal
# (C-0602); el tercero, el del protocolo para «vuelve a intentarlo luego».
CIERRE_SIN_ACCESO, CIERRE_SIN_TERMINAL, CIERRE_SIN_HUB = 4403, 4410, 1013

# ── las rutas: «MÉTODO ruta», tal como están escritas en `app.py` ───────────
#: Lo que usa la web de la persona, desde cualquier aparato suyo.
DE_FUERA = frozenset({
    "GET /static", "GET /colores.css",
    "GET /", "GET /panel", "GET /claude", "GET /ajustes", "GET /lecturas/{id_}", "GET /cambios/{id_}",
    "GET /api/estado", "GET /api/bitacora", "GET /api/claude/actividad", "GET /api/diagnostico",
    "GET /api/pantalla.jpg", "GET /api/pantalla.mjpg", "WS /ws/pantalla", "WS /ws/mando",
    "POST /api/control", "POST /api/reconectar", "POST /api/despertar", "POST /api/jiggler",
    "POST /api/lecturas", "GET /api/lecturas/{id_}/texto", "GET /api/lecturas/{id_}/paginas/{n}.png",
    "POST /api/lecturas/{id_}/paginas/{n}", "POST /api/lecturas/{id_}/resolver", "POST /api/lecturas/{id_}/huella",
    "GET /api/cambios/{id_}/tramos/{i}.png", "POST /api/cambios/{id_}/aprobar", "POST /api/cambios/{id_}/rechazar",
    "POST /api/cambios/{id_}/escribir", "POST /api/cambios/{id_}/huella", "POST /api/simulador/guardar",
    # Cambiar el nombre de una conversación, o quitarla de la lista, sólo toca la lista.
    "GET /api/conversaciones", "POST /api/conversaciones/{id_}/renombrar", "POST /api/conversaciones/{id_}/quitar",
    "GET /api/vigilancia", "POST /api/vigilancia", "POST /api/ocr", "POST /api/movil",
    "POST /api/reunion/empezar", "POST /api/reunion/parar",
    "GET /api/reuniones", "POST /api/reuniones/{id_}/compartir", "POST /api/reuniones/pedido/{id_}/cerrar",
    # Sus archivos con Claude (544 del hub): sin la terminal, como ya puede en el Intercambio del hub.
    "GET /api/archivos", "GET /api/archivos/{cual}/{nombre}", "POST /api/archivos",
    "POST /api/mediciones/preparar", "POST /api/mediciones/borrar",
})
#: Pide la terminal según lo que lleve el cuerpo: lo mira la propia ruta, con la
#: marca (`claude` elige cómo corre su sesión; `dispositivo`, a qué se conecta).
SEGUN_EL_CUERPO = frozenset({"POST /api/ajustes"})
#: Una shell, o lo que decide cuál se abre y con qué código.
CON_TERMINAL = frozenset({
    "WS /ws/terminal", "POST /api/terminal/reiniciar",
    "POST /api/conversaciones", "POST /api/conversaciones/{id_}/abrir", "POST /api/reiniciar",
})
#: Las herramientas de Claude (MCP), sus hooks y el hub, que corren en esta máquina.
SOLO_DE_CASA = frozenset({
    "GET /api/pantalla.png", "POST /api/teclear", "POST /api/atajo", "POST /api/ir_a_linea", "POST /api/clic",
    "POST /api/rueda", "POST /api/recorrer", "GET /api/recorridos/{ident}/{n}.png",
    "GET /api/teclado", "POST /api/teclado/sondear", "POST /api/teclado/medir", "POST /api/teclado/probar",
    "POST /api/teclado/comprobar",
    "GET /api/lecturas/{id_}", "POST /api/cambios", "GET /api/cambios/{id_}",
    "POST /api/claude/actividad", "GET /api/claude/repertorio", "POST /api/agenda", "GET /api/novedades",
    "GET /api/mediciones", "POST /api/mediciones/herramienta",
    "GET /api/claude/reuniones", "GET /api/claude/reuniones/{id_}",
    "GET /api/claude/reuniones/{id_}/foto/{segundo}.jpg",
    "POST /api/reuniones/pedido", "GET /api/reuniones/pedido/{id_}",
    "GET /api/claude/archivos", "POST /api/claude/archivos", "POST /api/claude/archivos/recoger",
})
#: Las que siguen abiertas mucho después de pasar la puerta.
LARGAS = frozenset({"WS /ws/terminal", "WS /ws/mando", "WS /ws/pantalla", "GET /api/pantalla.mjpg"})


class SinCompleto(Cerrada):
    """La web completa está apagada; `/movil` puede que no."""


class SinTerminal(Cerrada):
    """La terminal remota del hub está cerrada."""

    def __init__(self):
        super().__init__(movil.TERMINAL_CERRADA)


def ruta_de(principal, scope) -> str | None:
    """La ruta de la web que atendería esta petición, como en las listas. La
    encuentra el mismo `matches` que usará la aplicación: comparar aquí el texto
    de la dirección sería una segunda idea de qué ruta es."""
    metodo = "WS" if scope["type"] == "websocket" else scope["method"]
    for ruta in principal.routes:
        if ruta.matches(scope)[0] is Match.FULL:
            return f"{'GET' if metodo == 'HEAD' else metodo} {ruta.path}"
    return None


def para_la_pagina(scope) -> dict | None:
    """Lo que la web sabe de estar fuera: si la terminal remota está abierta y
    dónde está el hub, que es quien la abre. En casa, None."""
    marca = scope.get(MARCA)
    if not marca:
        return None
    return {"terminal": marca["terminal"], "hub": f"https://{urlsplit('//' + marca['host']).hostname}"}


@dataclass(eq=False)
class Conexion:
    """Una conexión larga abierta desde fuera, y su corte."""

    testigo: str
    host: str
    ruta: str
    #: Cuándo dijo el hub por última vez que este aparato entra (`time.monotonic()`).
    buena: float = field(default_factory=time.monotonic)
    corte: asyncio.Event = field(default_factory=asyncio.Event)
    codigo: int = 0
    motivo: str = ""

    def cortar(self, codigo: int, motivo: str) -> None:
        if not self.corte.is_set():
            self.codigo, self.motivo = codigo, motivo
            self.corte.set()


def _cierre(codigo: int, motivo: str) -> dict:
    # El protocolo da 123 bytes para el motivo; uno más largo rompe el cierre.
    return {"type": "websocket.close", "code": codigo, "reason": motivo.encode()[:120].decode(errors="ignore")}


class Fuera:
    """La aplicación ASGI del puerto de fuera."""

    def __init__(self, principal, telefono, puerta: movil.Puerta):
        self.principal, self.telefono, self.puerta = principal, telefono, puerta
        self._abiertas: set[Conexion] = set()
        #: Por aparato, con qué entró: para volver a preguntar por el que le dio
        #: el control a Claude aunque ya no tenga nada abierto.
        self._llaves: dict[str, tuple[str, str]] = {}
        self._vigia: asyncio.Task | None = None

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (scope["path"] == "/movil" or scope["path"].startswith("/movil/")):
            return await self.telefono(scope, receive, send)
        con = HTTPConnection(scope)
        try:
            marca, ruta = await self._pasar(con)
        except Cerrada as e:
            return await self._negar(con, e, receive, send)
        scope = {**scope, MARCA: marca}
        if ruta in LARGAS:
            conexion = Conexion(con.cookies[movil.COOKIE], marca["host"], ruta)
            self._abiertas.add(conexion)
            self._vigilar()
            try:
                await self._larga(conexion, scope, receive, send)
            finally:
                self._abiertas.discard(conexion)
        else:
            await self.principal(scope, receive, send)
            self._vigilar()  # por si era «Dar el control a Claude»

    @property
    def _puente(self):
        return self.principal.state.puente

    # ── entrar ──────────────────────────────────────────────────────────────
    async def _pasar(self, con: HTTPConnection) -> tuple[dict, str]:
        testigo, host = con.cookies.get(movil.COOKIE), con.headers.get("host")
        ruta = ruta_de(self.principal, con.scope)
        lee = con.scope["type"] == "http" and con.scope["method"] in ("GET", "HEAD")
        # Lo recordado sólo vale para leer. Con ello, un aparato recién quitado
        # aún abriría el mando unos segundos, y la terminal seguiría abriéndose
        # recién cerrada (y cerrada, recién abierta).
        aparato = await self.puerta.aparato(testigo, host, fresco=not lee or ruta in LARGAS)
        p = self._puente
        if not p.movil.completo:
            raise SinCompleto("«Usar el puente completo desde fuera» está apagado. Se enciende en Ajustes del "
                              "puente, en la PC donde corre, o desde aquí con la terminal remota del hub abierta.")
        if ruta in SOLO_DE_CASA:
            raise Cerrada("Esto lo piden Claude y el hub desde la PC donde corre el puente: desde fuera no se puede.")
        if ruta not in DE_FUERA | SEGUN_EL_CUERPO | CON_TERMINAL:
            raise Cerrada("Aquí no hay nada.", 404)
        origen = con.headers.get("origin")
        if origen != f"https://{host}" and (origen or not lee):
            raise Cerrada("Origen no admitido.")
        if ruta in CON_TERMINAL and not aparato["terminal"]:
            raise SinTerminal()
        self._llaves[aparato["id"]] = (testigo, host)
        p.movil.entra(aparato, "usa el puente completo desde fuera", p.bitacora)
        return {"host": host, "aparato": aparato, "terminal": aparato["terminal"]}, ruta

    async def _negar(self, con: HTTPConnection, e: Cerrada, receive, send) -> None:
        scope = con.scope
        if scope["type"] == "websocket":
            await receive()  # `websocket.connect`
            if con.headers.get("origin") == f"https://{con.headers.get('host')}":
                # Rechazado antes de aceptar, el navegador sólo ve un corte sin
                # motivo y reintenta a ciegas. A una página de este mismo nombre
                # se le dice por qué; se acepta para eso y no llega a la web.
                await send({"type": "websocket.accept"})
            await send(_cierre(CIERRE_SIN_TERMINAL if isinstance(e, SinTerminal)
                               else CIERRE_SIN_HUB if e.codigo == 503 else CIERRE_SIN_ACCESO, e.motivo))
            return
        if scope["method"] == "GET" and "text/html" in con.headers.get("accept", "") \
                and not scope["path"].startswith("/api/"):
            r = movil.plantillas.TemplateResponse(
                Request(scope), "movil.html", {"cerrada": e.motivo, "titulo": "Puente KVM",
                                               "ir_a_movil": isinstance(e, SinCompleto)}, status_code=e.codigo)
            # Puede tocarle al marco de la izquierda, dentro de la propia web.
            r.headers["Content-Security-Policy"] = "frame-ancestors 'self'"
        else:
            r = JSONResponse({"detail": e.motivo}, status_code=e.codigo)
        r.headers["Cache-Control"] = "no-store"
        await r(scope, receive, send)

    # ── lo que sigue abierto ────────────────────────────────────────────────
    async def _larga(self, c: Conexion, scope, receive, send) -> None:
        """Atiende una conexión larga y, si se corta, la acaba: la web ve que se
        fue (suelta las teclas, cierra su lado de la terminal), nada de lo que
        mande después sale, y sólo entonces se cierra. En ese orden, un teléfono
        sin cobertura que no contesta al cierre no retiene nada."""
        es_ws = scope["type"] == "websocket"
        corte = asyncio.ensure_future(c.corte.wait())
        empezada = acabada = False
        se_fue = {"type": "websocket.disconnect", "code": 1000} if es_ws else {"type": "http.disconnect"}

        async def recibir():
            if c.corte.is_set():
                return se_fue
            if not es_ws:
                return await receive()
            leer = asyncio.ensure_future(receive())
            try:
                await asyncio.wait({leer, corte}, return_when=asyncio.FIRST_COMPLETED)
            finally:
                if not leer.done():
                    leer.cancel()
            return leer.result() if leer.done() and not c.corte.is_set() else se_fue

        async def mandar(mensaje):
            nonlocal empezada, acabada
            if c.corte.is_set():
                return
            tipo = mensaje["type"]
            empezada = empezada or tipo in ("websocket.accept", "http.response.start")
            acabada = tipo == "websocket.close" or (tipo == "http.response.body" and not mensaje.get("more_body"))
            await send(mensaje)

        tarea = asyncio.create_task(self.principal(scope, recibir, mandar))
        try:
            await asyncio.wait({tarea, corte}, return_when=asyncio.FIRST_COMPLETED)
            if c.corte.is_set():
                await asyncio.wait({tarea}, timeout=GRACIA_S)
        finally:
            corte.cancel()
            if not tarea.done():  # a mitad de un pegado, o mandando a quien ya no oye
                tarea.cancel()
                await asyncio.wait({tarea})
        if not c.corte.is_set():
            return tarea.result()  # lo que lanzara la web, a donde iba siempre
        if not tarea.cancelled():
            tarea.exception()  # recogida: tras cortarla, que se queje no dice nada
        if acabada:
            return
        if es_ws:
            ultimo = send(_cierre(c.codigo, c.motivo))
        elif empezada:
            ultimo = send({"type": "http.response.body", "body": b"", "more_body": False})
        else:
            ultimo = JSONResponse({"detail": c.motivo}, status_code=403)(scope, receive, send)
        # Quizá se fue a la vez, o no lee y su cola está llena: al volver de aquí,
        # uvicorn suelta la conexión igual.
        with contextlib.suppress(Exception):
            await asyncio.wait_for(ultimo, CIERRE_S)

    def _cortar(self, c: Conexion, codigo: int, motivo: str) -> None:
        """La corta y deja de vigilarla: lo que tarde en irse ya no es cosa del hub."""
        c.cortar(codigo, motivo)
        self._abiertas.discard(c)

    def _devolver_control(self, motivo: str) -> None:
        self._puente.devolver_control(f"{motivo}: el Mac vuelve a ti")

    def _dio_el_control(self) -> tuple[str, str] | None:
        """Con qué entró el aparato que le dio a Claude el control que tiene ahora."""
        p = self._puente
        p.control.estado()  # que caduque, si toca
        if p.control.modo != "claude" or p.dado_desde is None or p.dado_desde[1] != p.control.concesion:
            return None
        return self._llaves.get(p.dado_desde[0])

    def _vigilar(self) -> None:
        """Pone a vigilar si hay qué y nadie lo hace ya. Sin nada abierto desde
        fuera no hay ninguna tarea ni se le pregunta nada al hub."""
        if (self._abiertas or self._dio_el_control()) and (self._vigia is None or self._vigia.done()):
            self._vigia = asyncio.create_task(self._bucle())

    async def _bucle(self) -> None:
        while self._abiertas or self._dio_el_control():
            await asyncio.sleep(REVISAR_S)
            try:
                await self._revisar()
            except Exception as e:  # una vuelta mala no puede dejar de vigilar
                print(f"[fuera] no pude revisar lo abierto: {type(e).__name__}: {e}", flush=True)

    async def _revisar(self) -> None:
        if not self._puente.movil.completo:
            for c in list(self._abiertas):
                self._cortar(c, CIERRE_SIN_ACCESO, "«Usar el puente completo desde fuera» se apagó.")
            if self._dio_el_control():  # quien lo dio ya no puede pararlo desde donde está
                self._devolver_control("se apagó «Usar el puente completo desde fuera», desde donde se le dio el "
                                       "control a Claude")
        llaves = {(c.testigo, c.host) for c in self._abiertas} | {self._dio_el_control()}
        await asyncio.gather(*(self._revisar_aparato(*llave) for llave in llaves if llave))

    async def _revisar_aparato(self, testigo: str, host: str) -> None:
        def suyas() -> list[Conexion]:
            return [c for c in self._abiertas if (c.testigo, c.host) == (testigo, host)]
        try:
            aparato = await self.puerta.aparato(testigo, host, fresco=True)
        except Cerrada as e:
            if e.codigo == 503:
                for c in suyas():
                    if time.monotonic() - c.buena > MARGEN_S:
                        self._cortar(c, CIERRE_SIN_HUB, "El hub no contesta y no puedo comprobar este aparato.")
                return
            for c in suyas():
                self._cortar(c, CIERRE_SIN_ACCESO, e.motivo)
            if self._dio_el_control() == (testigo, host):
                self._devolver_control("el aparato que le dio el control a Claude ya no está dado de alta en el hub")
            return
        for c in suyas():
            c.buena = time.monotonic()
            if c.ruta in CON_TERMINAL and not aparato["terminal"]:
                self._cortar(c, CIERRE_SIN_TERMINAL, movil.TERMINAL_CERRADA)


def crear_app_fuera(principal, puerta: movil.Puerta | None = None) -> Fuera:
    """Lo que atiende el puerto publicado: `/movil` y, tras su puerta, la web. Las
    dos con la misma `Puerta`: lo que el hub dijo de un aparato vale para ambas."""
    puerta = puerta or movil.Puerta()
    return Fuera(principal, movil.crear_app_movil(principal, puerta), puerta)
