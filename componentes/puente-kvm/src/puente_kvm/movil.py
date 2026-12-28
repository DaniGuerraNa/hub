"""Ver el Mac desde el teléfono: la puerta `/movil`, en el puerto de fuera (decisión 472 del hub).

El puerto de la web del puente (8794) no se publica nunca. El que la persona
publica en su red privada (`tailscale serve`, con «Preparar con Claude» del hub)
es **otro** (`PUENTE_PUERTO_MOVIL`, 8797), y por él hay dos cosas:

- `/movil`, que es esto: **otra aplicación**, sólo la imagen del Mac, lo que vio
  la vigilancia de Teams y el chat de sólo mirar (`navegar.py`). Sin terminal,
  sin control, sin ajustes.
- la web completa, tras su propia puerta (`fuera.py`, C-0601 del hub) y con su
  propio interruptor (`Estado.completo`), apagado de fábrica. Una ruta nueva de
  la web no queda publicada por descuido: la que no esté clasificada allí no sale.

Qué aplicación atiende lo decide el socket (`por_puerto`), nunca el `Host`.

Tres puertas, en este orden, en cada petición a `/movil`:

1. **El nombre** por el que se entra tiene que ser uno de la red privada que
   el hub admite (su `acceso.yml`), exacto: los de casa no valen aquí.
2. **El aparato**: el mismo alta por QR del hub. Su cookie (`hub_dispositivo`)
   llega también a este puerto, porque una cookie no distingue puertos
   (medido con Chromium por http y por https, C-0512); el puente no sabe de
   aparatos, así que se lo pregunta al hub por su puerta de lectura
   (`GET /api/acceso/aparato`, sólo desde esta máquina), que dice además si la
   terminal remota del hub está abierta (decisión 163). Una respuesta buena
   se recuerda `RECORDAR_S`: revocar un aparato en el hub corta el teléfono
   en esos segundos, no en la petición siguiente.

3. **El interruptor** «Ver el Mac desde el teléfono»: apagado de fábrica, y
   **es de ella**: se guarda (`PUENTE_HOME/movil.json`), sobrevive a los
   reinicios y a las actualizaciones, y se enciende y se apaga en Ajustes del
   puente o desde el propio teléfono (enmienda de la 472, 28-nov: el uso
   desde el teléfono es justo para cuando está fuera, y un reinicio no puede
   dejarla sin él). Apagado, del teléfono sólo contesta lo mínimo —la página
   que lo dice y su botón de encender, tras comprobar el nombre y el
   aparato—; la imagen, el estado y Claude siguen cerrados.

Si el hub no contesta, no se entra: sin poder comprobar el aparato, la puerta
se queda cerrada.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from fastapi.templating import Jinja2Templates

from . import colores

AQUI = Path(__file__).parent
plantillas = Jinja2Templates(directory=AQUI / "plantillas")
plantillas.env.globals["colores"] = colores.para_la_pagina

PUERTO = int(os.environ.get("PUENTE_PUERTO_MOVIL", "8797"))
#: Dónde pregunta por los aparatos: el hub de esta máquina.
PUERTO_HUB = int(os.environ.get("PUENTE_HUB_PUERTO") or os.environ.get("HUB_PORT") or "8787")
COOKIE = "hub_dispositivo"
RECORDAR_S = 10.0
ESPERA_HUB_S = 2.0
#: El ancho de la imagen que se manda, como mucho: la del Mac.
ANCHO_MIN, ANCHO_MAX = 320, 1920
#: Cada cuánto se apunta en la bitácora que un aparato está mirando.
APUNTAR_CADA_S = 30 * 60
#: Si el puerto del teléfono se pudo abrir: lo pone `app.servir`. Sin él, por
#: fuera no se entra aunque los interruptores estén encendidos, y hay que decirlo.
escucha = False
#: Lo que se contesta a lo que pide la terminal remota del hub estando cerrada.
TERMINAL_CERRADA = ("Para esto hace falta la terminal remota del hub, y está cerrada (se cierra sola cuando el hub "
                    "se reinicia): ábrela en el hub, pantalla Acceso, y vuelve a intentarlo.")


class Cerrada(Exception):
    """No se entra, y por qué, dicho para quien está en el teléfono."""

    def __init__(self, motivo: str, codigo: int = 403):
        super().__init__(motivo)
        self.motivo, self.codigo = motivo, codigo


@dataclass
class Estado:
    """Los dos interruptores, guardados en `PUENTE_HOME/movil.json`, y quién ha
    entrado (esto sólo en memoria)."""

    #: «Ver el Mac desde el teléfono»: `/movil`.
    encendido: bool = False
    #: «Usar el puente completo desde fuera»: la web entera (`fuera.py`).
    completo: bool = False
    desde: float = 0.0
    #: Por aparato del hub (su id), su nombre y cuándo entró por última vez.
    vistos: dict = field(default_factory=dict)
    #: Lo mismo por (aparato, qué hacía): para no repetirlo en la bitácora.
    apuntados: dict = field(default_factory=dict)

    @staticmethod
    def archivo() -> Path:
        from . import config
        return config.hogar() / "movil.json"

    @classmethod
    def cargar(cls) -> "Estado":
        """Lo guardado. Sólo un `true` de verdad enciende: un archivo que falta,
        roto o con otra cosa es apagado, y nunca lanza (se llama al arrancar)."""
        try:
            datos = json.loads(cls.archivo().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        if not isinstance(datos, dict):
            return cls()
        return cls(encendido=datos.get("encendido") is True, completo=datos.get("completo") is True)

    def poner(self, encendido: bool | None = None, completo: bool | None = None) -> None:
        """Cambia el que se dé y conserva el otro. Primero al disco (`.tmp` y
        `replace`, atómico) y sólo después en memoria: si no se puede guardar, lanza y nada cambia, para que memoria y
        disco no digan cosas distintas tras un reinicio."""
        encendido = self.encendido if encendido is None else encendido
        completo = self.completo if completo is None else completo
        ruta = self.archivo()
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps({"encendido": encendido, "completo": completo}), encoding="utf-8")
        tmp.replace(ruta)
        self.encendido, self.completo, self.desde = encendido, completo, time.time()

    def entra(self, aparato: dict, que: str, bitacora) -> None:
        """Un aparato entró a hacer `que`: queda en la bitácora, una vez cada
        `APUNTAR_CADA_S` y no en cada imagen."""
        nombre, ahora = aparato.get("nombre") or "un aparato", time.time()
        if ahora - self.apuntados.get((aparato["id"], que), 0.0) > APUNTAR_CADA_S:
            bitacora.apuntar("movil", f"«{nombre}» {que}", quien="persona")
        self.apuntados[(aparato["id"], que)] = ahora
        self.vistos[aparato["id"]] = {"nombre": nombre, "t": ahora}

    def publico(self) -> dict:
        return {"encendido": self.encendido, "completo": self.completo, "puerto": PUERTO, "escucha": escucha,
                "vistos": [{"nombre": v["nombre"], "t": round(v["t"], 1)}
                           for v in sorted(self.vistos.values(), key=lambda v: -v["t"])[:5]]}


class SinHub(Exception):
    """El hub de esta máquina no contesta: no está en marcha, o en otro puerto."""


async def al_hub(ruta: str, params: dict | None = None, cabeceras: dict | None = None,
                 espera: float = ESPERA_HUB_S, metodo: str = "GET", archivos: dict | None = None) -> httpx.Response:
    """El único cliente del puente hacia el hub: sus puertas para programas de
    esta máquina, que contestan sin `Origin` (no las pide un navegador). Lo
    usan la puerta del teléfono (el aparato), las reuniones para Claude
    (decisión 494 del hub) y los archivos del Intercambio (543 y 544), lo único que
    le manda algo: un `POST` con `archivos`. Sin proxies del entorno ni redirecciones: va a
    127.0.0.1 y a nada más. Lanza `SinHub` si no contesta."""
    try:
        async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=espera) as c:
            return await c.request(metodo, f"http://127.0.0.1:{PUERTO_HUB}{ruta}", params=params,
                                   headers=cabeceras or {}, files=archivos)
    except httpx.HTTPError as e:
        raise SinHub(f"el hub no contesta en el puerto {PUERTO_HUB}: {type(e).__name__}") from None


async def del_hub_por_trozos(ruta: str, espera: float, cabeceras: dict | None = None) -> httpx.Response:
    """Lo mismo que `al_hub`, sin leer el cuerpo: hasta 64 MB para un teléfono
    lento (544) serían minutos en la memoria del proceso que lleva el vídeo.
    `espera` es por lectura. Quien lo pide lo cierra con `soltar_del_hub`."""
    c = httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=espera)
    try:
        r = await c.send(c.build_request("GET", f"http://127.0.0.1:{PUERTO_HUB}{ruta}", headers=cabeceras or {}), stream=True)
    except httpx.HTTPError as e:
        await c.aclose()
        raise SinHub(f"el hub no contesta en el puerto {PUERTO_HUB}: {type(e).__name__}") from None
    r.extensions["puente.cliente"] = c
    return r


async def soltar_del_hub(r: httpx.Response) -> None:
    await r.aclose()
    if c := r.extensions.get("puente.cliente"):
        await c.aclose()


async def preguntar_al_hub(testigo: str, host: str) -> dict:
    """La puerta de lectura del hub: si `host` es un nombre suyo de fuera y el
    testigo, el de un aparato dado de alta. Lanza `Cerrada` si no contesta."""
    try:
        r = await al_hub("/api/acceso/aparato", cabeceras={"X-Hub-Dispositivo": testigo, "X-Hub-Host": host})
    except SinHub:
        raise Cerrada("No puedo preguntarle al hub si este aparato está dado de alta: ¿está en marcha?",
                      503) from None
    if r.status_code != 200:
        raise Cerrada(f"El hub no contestó como esperaba (HTTP {r.status_code}).", 503)
    try:
        datos = r.json()
    except ValueError:
        datos = None
    if not isinstance(datos, dict):
        raise Cerrada("El hub contestó algo que no se entiende.", 503)
    return datos


class Puerta:
    def __init__(self, preguntar=None):
        self.preguntar = preguntar or preguntar_al_hub
        self._buenas: dict[tuple[str, str], tuple[float, dict]] = {}

    async def aparato(self, testigo: str | None, host: str | None, fresco: bool = False) -> dict:
        """El aparato que entra, con `terminal` (si la terminal remota del hub
        está abierta; un hub que no lo dice, cerrada), o `Cerrada`: con 503 si el
        hub no contestó y con 403 si dijo que no.

        `fresco` no se fía de lo recordado: lo piden las conexiones que siguen
        abiertas y lo que equivale a una shell (`fuera.py`)."""
        if not host:
            raise Cerrada("Sin nombre no se entra.")
        if not testigo:
            raise Cerrada("Este aparato no está dado de alta en el hub. En la PC, pantalla Acceso del hub, "
                          "«Generar el QR», y escanéalo con este teléfono.")
        clave = (hashlib.sha256(testigo.encode()).hexdigest(), host.lower())
        ahora = time.monotonic()
        recordado = self._buenas.get(clave)
        if recordado and not fresco and ahora - recordado[0] < RECORDAR_S:
            return recordado[1]
        try:
            aparato = self._el_que_dice(await self.preguntar(testigo, host))
        except Cerrada:
            # También si el hub calla: nada nuevo entra con lo que dijo antes.
            self._buenas.pop(clave, None)
            raise
        self._buenas[clave] = (ahora, aparato)
        return aparato

    @staticmethod
    def _el_que_dice(r: dict) -> dict:
        if not r.get("host"):
            raise Cerrada("Por este nombre no se entra: el teléfono tiene que llegar por la red privada, "
                          "con el nombre que el hub tiene en Acceso.")
        aparato = r.get("aparato")
        if not isinstance(aparato, dict) or not aparato.get("id"):
            raise Cerrada("Este aparato no está dado de alta en el hub (o se quitó). En la PC, pantalla Acceso "
                          "del hub, «Generar el QR», y escanéalo con este teléfono.")
        return {**aparato, "terminal": r.get("terminal") is True}


def interruptores(datos) -> dict[str, bool]:
    """Lo que trae un POST a los interruptores: `encendido`, `completo` o los dos,
    y sólo verdadero o falso de verdad. Lanza `ValueError` con el motivo."""
    pedido = {k: datos[k] for k in ("encendido", "completo") if k in datos} if isinstance(datos, dict) else {}
    if not pedido or not all(isinstance(v, bool) for v in pedido.values()):
        raise ValueError("«encendido» y «completo» van como verdadero o falso, y hace falta al menos uno")
    return pedido


def textos_de(pedido: dict[str, bool]) -> list[str]:
    """Una línea de bitácora por interruptor tocado."""
    nombres = {"encendido": "ver el Mac desde el teléfono", "completo": "usar el puente completo desde fuera"}
    return [f"{nombres[k]}: {'encendido' if v else 'apagado'}" for k, v in pedido.items()]


def _codificar(img, ancho: int) -> bytes:
    from PIL import Image

    if img.width > ancho:
        img = img.resize((ancho, round(img.height * ancho / img.width)), Image.BILINEAR)
    buf = io.BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=70)
    return buf.getvalue()


def crear_app_movil(principal: FastAPI, puerta: Puerta | None = None) -> FastAPI:
    """La aplicación del puerto del teléfono. Comparte el `Puente` de la principal
    (el único que habla con el aparato), pero no sus rutas."""
    puerta = puerta or Puerta()
    app = FastAPI(title="Puente KVM · teléfono", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def solo_lo_suyo(req: Request, siguiente):
        if not req.url.path.startswith("/movil"):
            return JSONResponse({"detail": "aquí sólo está /movil"}, status_code=404)
        r = await siguiente(req)
        r.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
        r.headers["X-Frame-Options"] = "DENY"
        r.headers["Referrer-Policy"] = "no-referrer"
        r.headers.setdefault("Cache-Control", "no-store")
        return r

    def puente(req: Request):
        return principal.state.puente

    async def aparato_de(req: Request, fresco: bool = False) -> dict:
        """El nombre y el aparato, sin mirar el interruptor: es lo que basta
        para ver que está apagado y encenderlo."""
        origen, host = req.headers.get("origin"), req.headers.get("host")
        if origen and origen not in (f"https://{host}", f"http://{host}"):
            raise Cerrada("Origen no admitido.")
        return await puerta.aparato(req.cookies.get(COOKIE), host, fresco=fresco)

    async def entrar(req: Request) -> dict:
        p = puente(req)
        aparato = await aparato_de(req)
        if not p.movil.encendido:
            raise Cerrada("«Ver el Mac desde el teléfono» está apagado: enciéndelo en la página del teléfono "
                          "o en Ajustes de la web del puente.")
        p.movil.entra(aparato, "está viendo el Mac desde el teléfono", p.bitacora)
        return aparato

    @app.exception_handler(Cerrada)
    async def cerrada(req: Request, e: Cerrada):
        if req.url.path == "/movil":
            return plantillas.TemplateResponse(req, "movil.html", {"cerrada": e.motivo, "titulo": "Puente KVM"},
                                               status_code=e.codigo)
        return JSONResponse({"detail": e.motivo}, status_code=e.codigo)

    @app.get("/movil", response_class=HTMLResponse)
    async def pagina(req: Request):
        p = puente(req)
        aparato = await aparato_de(req)
        if p.movil.encendido:
            aparato = await entrar(req)
        # Apagado, lo mínimo: que lo está y su botón. Ni imagen, ni estado, ni
        # Claude. `completo` y `terminal`, para ofrecer la web completa (C-0601).
        return plantillas.TemplateResponse(req, "movil.html", {"cerrada": None, "apagado": not p.movil.encendido,
                                                               "titulo": "Puente KVM",
                                                               "aparato": aparato.get("nombre"),
                                                               "completo": p.movil.completo,
                                                               "terminal": aparato["terminal"]})

    @app.get("/movil/estado")
    async def estado(req: Request):
        await entrar(req)
        p = puente(req)
        try:
            disp = p.dispositivo.estado()
        except Exception:
            disp = {}
        from . import vigilancia
        return {"vigilancia": p.vigilante.publico(p.ajustes), "recientes": p.vigilante.desde(max(0, p.vigilante.n - 5)),
                "vista": vigilancia.vista_de(disp), "ancho": disp.get("ancho"), "alto": disp.get("alto"),
                "control": p.control.modo, "t": time.time(), "pedidos": p.pedidos.publico(),
                "agenda": p.agenda}

    @app.get("/movil/pantalla.jpg")
    async def pantalla(req: Request, ancho: int = 1280):
        await entrar(req)
        p = puente(req)
        ancho = max(ANCHO_MIN, min(int(ancho), ANCHO_MAX))
        try:
            img = await p.dispositivo.miniatura(ancho)
        except Exception as e:
            from .comprobar import para_fuera
            raise HTTPException(503, para_fuera(f"no llega la imagen del Mac: {e}",
                                                p.ajustes["dispositivo"].get("url") or "")) from e
        return Response(await asyncio.to_thread(_codificar, img, ancho), media_type="image/jpeg")

    # ── pedirle a Claude que mire (decisión 473 del hub) ────────────────────
    def del_telefono(req: Request) -> None:
        # Un POST sólo desde la propia página del teléfono: con su Origin, exacto.
        host = req.headers.get("host")
        if req.headers.get("origin") not in (f"https://{host}", f"http://{host}"):
            raise Cerrada("Origen no admitido.")

    @app.post("/movil/interruptor")
    async def interruptor(req: Request):
        """Los dos interruptores desde el propio teléfono (enmienda de la 472):
        Origin exacto y aparato dado de alta. Encender `completo` pide además la
        terminal remota abierta: lo que abre trae la terminal y el teclado del
        Mac, y estando fuera nadie lo pulsa delante de la PC. Apagar, nunca."""
        del_telefono(req)
        aparato = await aparato_de(req, fresco=True)
        try:
            datos = await req.json()
        except ValueError:
            datos = None
        try:
            pedido = interruptores(datos)
        except ValueError as e:
            return JSONResponse({"detail": str(e)}, status_code=400)
        if pedido.get("completo") and not aparato["terminal"]:
            raise Cerrada(TERMINAL_CERRADA)
        p = puente(req)
        p.movil.poner(**pedido)
        for texto in textos_de(pedido):
            p.bitacora.apuntar("movil", f"{texto} desde «{aparato.get('nombre') or 'un aparato'}»", quien="persona")
        return {"encendido": p.movil.encendido, "completo": p.movil.completo}

    @app.post("/movil/pedir")
    async def pedir(req: Request):
        del_telefono(req)
        await entrar(req)
        p = puente(req)
        try:
            datos = await req.json()
        except ValueError:
            datos = {}
        from .pedidos import NoAhora
        try:
            pedido = await p.pedidos.pedir(p, str((datos or {}).get("texto") or ""))
        except NoAhora as e:
            return JSONResponse({"detail": str(e)}, status_code=409)
        return pedido.publico()

    @app.post("/movil/parar")
    async def parar(req: Request):
        del_telefono(req)
        await entrar(req)
        p = puente(req)
        return {"parado": p.pedidos.parar(p)}

    @app.get("/movil/movil.js")
    async def guion(req: Request):
        return FileResponse(AQUI / "static" / "movil.js", media_type="text/javascript")

    @app.get("/movil/app.css")
    async def estilos(req: Request):
        return FileResponse(AQUI / "static" / "app.css", media_type="text/css")

    @app.get("/movil/colores.js")
    async def colores_js(req: Request):
        return FileResponse(AQUI / "static" / "colores.js", media_type="text/javascript")

    @app.get("/movil/colores.css")
    async def colores_css(req: Request):
        # Los del hub, leídos por el servidor (decisión 498 del hub): el
        # teléfono nunca llega a la carpeta del hub.
        return Response(colores.hoja(), media_type="text/css; charset=utf-8", headers={"Cache-Control": "no-cache"})

    return app


def por_puerto(principal, movil, puerto_movil: int = PUERTO):
    """Una sola aplicación ASGI para el servidor: lo que llega por el puerto del
    teléfono lo atiende `movil` (en el servicio, la puerta de `fuera.py`, que
    lleva dentro `/movil`); lo demás, la principal (también el arranque y
    la parada, que son de la principal). Se decide por el socket por el que
    entró la conexión, nunca por el `Host`, que lo pone quien llama."""

    async def aplicacion(scope, receive, send):
        if scope["type"] in ("http", "websocket") and (scope.get("server") or ("", 0))[1] == puerto_movil:
            return await movil(scope, receive, send)
        return await principal(scope, receive, send)

    return aplicacion


def explicar() -> str:
    """`puente-kvm movil`: el puerto del teléfono, si contesta, y la orden exacta
    para publicarlo en la red privada. Lo lee la sesión de «Preparar con Claude»
    del hub; el de la web del puente se nombra para que no se publique."""
    import socket

    from . import config

    try:
        with socket.create_connection(("127.0.0.1", PUERTO), timeout=1):
            contesta = "contesta"
    except OSError:
        contesta = "no contesta (¿está arrancado el puente?)"
    return (f"Puerto del teléfono del puente: {PUERTO} — {contesta}.\n"
            "Lleva /movil (mirar, y pedirle a Claude que mire) y, si se enciende aparte, la web completa del\n"
            "puente. Sólo entra un aparato dado de alta en el Acceso del hub.\n"
            "Para usarlo desde fuera, publícalo en tu red privada, y sólo ese:\n\n"
            f"    tailscale serve --bg --https={PUERTO} http://127.0.0.1:{PUERTO}\n\n"
            "(desde WSL, con el de Windows: tailscale.exe serve …)\n"
            f"🔴 El otro, el de la web en esta PC ({config.PUERTO}), no se publica nunca: ahí no se pregunta por el "
            "aparato.\n"
            "Después, en la web del puente, Ajustes → «Ver el Mac desde el teléfono» → Encender. Para manejarlo\n"
            "todo, también «Usar el puente completo desde fuera»: viene apagado, y la terminal de Claude pide\n"
            "además la terminal remota del hub (pantalla Acceso). Los dos se quedan así tras un reinicio.\n")
