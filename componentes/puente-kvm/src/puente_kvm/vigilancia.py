"""Vigilar Teams sin tocar el Mac: si algo nuevo aparece en dos zonas de la pantalla.

Lo pidió la persona que usa el puente: que el teléfono le avise de lo nuevo en
Teams mientras está lejos del Mac, sin que Claude tenga que entrar a mirarlo
(decisión 471 del hub). Así que aquí **no hay modelo, ni clics, ni capturas
guardadas**: cada segundo se mira el último fotograma que ya llega del aparato
y se comparan dos zonas que la persona marca en Ajustes:

- **la insignia**: el icono de Teams en el Dock, donde sale el globo rojo con
  el número de lo no leído;
- **la franja**: donde macOS pinta los avisos de una app (arriba a la derecha).

De cada zona se guarda su **huella** (la zona a la mitad), y sólo en memoria;
al disco va únicamente la del icono de Teams «sin nada nuevo». Ni el
fotograma ni la franja se escriben en ningún sitio.

Cuándo algo es nuevo (y no ruido del vídeo, ni el aviso que se va):

- un cambio cuenta cuando se queda `ESTABLE` vueltas seguidas (el vídeo H.264
  llega con ruido y un aviso entra deslizándose);
- es **novedad** si lo que queda no es el fondo de esa zona (lo que había
  quieto desde hace `FONDO_S`) ni lo que la persona marcó como «sin nada
  nuevo» (`limpia`). Que el aviso se vaya, o que ella lea lo pendiente y el
  globo desaparezca, vuelve a uno de los dos: no avisa;
- mientras alguien usa el Mac (Claude con el control, «Usar el Mac desde
  aquí», una tarea), la pantalla cambia por eso: no cuenta y el fondo se
  aprende de nuevo.

No da números («3 mensajes»): el globo no se lee. Lo que sale de aquí es «algo
nuevo en esta zona», con su hora; quién escribe sólo si la persona eligió esa
lista y el lector local lo encontró en el aviso (`ocr.py`, fase 3).

Lo que el hub pregunta (`GET /api/novedades`) es esto y nada más: ni la
huella, ni lo que se leyó, ni el texto del aviso.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from PIL import Image, ImageChops

from .motor import UMBRAL_PIXEL

ZONAS = ("insignia", "franja")
#: Cada cuánto se mira el último fotograma.
CADA_S = 1.0
#: La huella de una zona: la zona a la mitad (cada casilla, la media de 2×2
#: píxeles del Mac). Sólo vive en memoria, salvo la de la insignia «sin nada
#: nuevo», que es el icono de Teams (24×24 casillas) y va en los ajustes.
FACTOR = 2
#: La de la pantalla entera, para saber si está quieta: mucho más gruesa.
FACTOR_PANTALLA = 8
#: Una casilla «cambia» si algún canal se mueve más que el umbral del motor; y
#: una huella cambia si en algún bloque de 8×8 casillas cambia más de esto.
#: Medido con el Mac simulado y su imagen recomprimida en JPEG (calidad 45-75,
#: más ruido que el H.264 del aparato): el ruido no pasa del 2 % en ningún
#: bloque; un globo que aparece, un aviso que aparece o uno que sustituye a
#: otro mueven del 42 % al 100 %. Que el globo pase de 1 a 2 mueve un 3 %, como
#: el ruido: eso no se ve, y cada mensaje lo dice su aviso, en la franja.
BLOQUE = 8
UMBRAL = 0.25
#: Vueltas seguidas con el mismo cambio para contarlo.
ESTABLE = 2
#: Lo que lleva quieta una zona para volverse su fondo: un aviso de macOS dura
#: ~5 s; uno que se queda (estilo «alerta») pasa a ser el fondo y no repite.
FONDO_S = 30.0
#: Las novedades que se recuerdan (sólo en memoria: un reinicio las olvida, y
#: el hub lo sabe por `arranque`).
TOPE = 50
#: Cuánto tarda en contar «no puedo ver tu Mac» un corte de vídeo suelto: un
#: fotograma que falta no es un Mac que no se ve.
CORTE_S = 5.0

#: Por qué no se ve el Mac, en una lista cerrada (va al hub tal cual).
VISTAS = ("ok", "sin_aparato", "reposo", "sin_usb", "sin_senal", "sin_imagen")


@dataclass(frozen=True)
class Huella:
    ancho: int
    alto: int
    datos: bytes  # RGB, ancho × alto

    def guardable(self) -> dict:
        return {"ancho": self.ancho, "alto": self.alto, "datos": base64.b64encode(self.datos).decode()}

    @classmethod
    def de(cls, valor) -> Huella | None:
        """De lo guardado en ajustes; None si no se entiende (una huella rota no vale como «limpia»)."""
        try:
            h = cls(int(valor["ancho"]), int(valor["alto"]), base64.b64decode(valor["datos"]))
        except (KeyError, TypeError, ValueError):
            return None
        return h if h.ancho > 0 and len(h.datos) == h.ancho * h.alto * 3 else None

    def imagen(self) -> Image.Image:
        return Image.frombytes("RGB", (self.ancho, self.alto), self.datos)


def valida(zona) -> tuple[int, int, int, int] | None:
    """Una zona como la marca la persona: [x, y, ancho, alto] en píxeles del Mac, o None."""
    try:
        x, y, w, h = (int(v) for v in zona)
    except (TypeError, ValueError):
        return None
    return (x, y, w, h) if x >= 0 and y >= 0 and w >= 8 and h >= 8 else None


def huella(img: Image.Image, zona: tuple[int, int, int, int], factor: int = FACTOR) -> Huella:
    """La huella de `zona` (en píxeles del Mac) sobre la pantalla entera `img`."""
    x, y, w, h = zona
    trozo = img.crop((x, y, x + w, y + h)).convert("RGB")
    tam = (max(1, trozo.width // factor), max(1, trozo.height // factor))
    return Huella(tam[0], tam[1], trozo.resize(tam, Image.BOX).tobytes())


def distancia(a: Huella | None, b: Huella | None) -> float:
    """En el bloque que más cambia, la fracción de sus casillas que cambian
    (1 si no se pueden comparar). Por bloques y no en total: un aviso que
    sustituye a otro cambia el nombre y poco más, un 2 % de la franja entera
    y un 40 % de su bloque."""
    if a is None or b is None or (a.ancho, a.alto) != (b.ancho, b.alto):
        return 1.0
    d = ImageChops.difference(a.imagen(), b.imagen())
    r, g, v = d.split()
    marca = ImageChops.lighter(ImageChops.lighter(r, g), v).point(lambda x: 255 if x > UMBRAL_PIXEL else 0)
    bloques = (max(1, a.ancho // BLOQUE), max(1, a.alto // BLOQUE))
    return marca.resize(bloques, Image.BOX).getextrema()[1] / 255


@dataclass
class Zona:
    """Lo que se sabe de una zona entre vuelta y vuelta. Sólo en memoria."""

    fondo: Huella | None = None
    ultimo: Huella | None = None
    ultimo_desde: float = 0.0
    candidato: Huella | None = None
    veces: int = 0

    def olvidar(self) -> None:
        self.fondo = self.ultimo = self.candidato = None
        self.veces = 0

    def aprender(self, h: Huella, ahora: float) -> None:
        """Alguien usa el Mac: lo que hay es el fondo, y nada de esto es nuevo."""
        self.fondo = self.ultimo = h
        self.ultimo_desde = ahora
        self.candidato, self.veces = None, 0

    def mirar(self, h: Huella, ahora: float, limpia: Huella | None) -> bool:
        """True si `h` deja la zona en algo nuevo (ver el docstring del módulo)."""
        if self.ultimo is None:
            self.aprender(h, ahora)
            return False
        if distancia(h, self.ultimo) <= UMBRAL:
            self.candidato, self.veces = None, 0
            if ahora - self.ultimo_desde >= FONDO_S:
                self.fondo = self.ultimo
            return False
        if self.candidato is not None and distancia(h, self.candidato) <= UMBRAL:
            self.veces += 1
        else:
            self.candidato, self.veces = h, 1
        if self.veces < ESTABLE:
            return False
        nuevo, self.candidato, self.veces = self.candidato, None, 0
        self.ultimo, self.ultimo_desde = nuevo, ahora
        return distancia(nuevo, self.fondo) > UMBRAL and (limpia is None or distancia(nuevo, limpia) > UMBRAL)


def vista_de(disp: dict) -> str:
    """Por qué no se ve el Mac según el aparato, o «ok» si debería verse."""
    if not disp.get("conectado"):
        return "sin_aparato"
    mac, senal = disp.get("mac"), disp.get("senal")
    if mac == "reposo":
        return "reposo"
    if mac == "sin_usb":
        return "sin_usb"
    if senal not in (None, "ok"):
        return "sin_senal"
    return "ok"


@dataclass
class Vigilante:
    """La vigilancia de un puente: sus zonas, lo que ha visto y sus novedades."""

    zonas: dict[str, Zona] = field(default_factory=lambda: {n: Zona() for n in ZONAS})
    novedades: deque = field(default_factory=lambda: deque(maxlen=TOPE))
    n: int = 0
    #: Cuándo arrancó: si cambia, el hub sabe que la cuenta empezó de cero.
    arranque: float = field(default_factory=time.time)
    vista: str = "ok"
    vista_desde: float = field(default_factory=time.time)
    #: Desde cuándo no cambia la pantalla entera (para no actuar con ella delante).
    quieta_desde: float = field(default_factory=time.time)
    _pantalla: Huella | None = None
    _sin_imagen_desde: float | None = None
    #: Quién lee el nombre en un aviso (fase 3): recibe la franja tal cual se
    #: ve (en memoria) y devuelve el nombre de la lista que aparece, o None.
    leer_quien: Callable[[Image.Image], Awaitable[str | None]] | None = None
    ultima_vuelta: float = 0.0
    error: str = ""

    def poner_vista(self, vista: str, ahora: float) -> None:
        if vista != self.vista:
            self.vista, self.vista_desde = vista, ahora

    def apuntar(self, zona: str, ahora: float, quien: str | None = None) -> dict:
        self.n += 1
        nov = {"n": self.n, "t": round(ahora, 1), "zona": zona}
        if quien:
            nov["quien"] = quien
        self.novedades.append(nov)
        return nov

    def desde(self, n: int) -> list[dict]:
        return [dict(x) for x in self.novedades if x["n"] > n]

    def olvidar(self) -> None:
        """Las zonas cambiaron o se apagó: lo aprendido ya no vale."""
        for z in self.zonas.values():
            z.olvidar()

    def publico(self, ajustes: dict) -> dict:
        """Lo que se enseña de la vigilancia: sin huellas ni nada leído del Mac."""
        v = ajustes.get("vigilancia") or {}
        return {"activa": v.get("activa") is True,
                "zonas": {z: valida(v.get(z)) is not None for z in ZONAS},
                "limpia": {z: Huella.de((v.get("limpia") or {}).get(z)) is not None for z in ZONAS},
                "vista": self.vista, "vista_desde": round(self.vista_desde, 1),
                "ultima": self.n, "arranque": round(self.arranque, 1),
                "solo_personas": v.get("solo_personas") is True,
                "personas": len([p for p in v.get("personas") or [] if isinstance(p, str) and p.strip()])}


async def vuelta(vig: Vigilante, dispositivo, ajustes: dict, ocupado: bool, ahora: float | None = None) -> list[dict]:
    """Una mirada: devuelve las novedades que deja. No lanza por lo que diga el aparato."""
    ahora = time.time() if ahora is None else ahora
    v = ajustes.get("vigilancia") or {}
    vig.ultima_vuelta = ahora
    if v.get("activa") is not True:
        return []
    try:
        disp = dispositivo.estado()
    except Exception:
        disp = {"conectado": False}
    vista = vista_de(disp)
    if vista == "ok" and ocupado:
        # Alguien lo mueve: lo que cambie es por eso. Ni se mira (sin parar el
        # bucle que atiende su ratón), y al soltarlo se aprende de nuevo.
        vig.olvidar()
        vig.quieta_desde = ahora
        vig.poner_vista(vista, ahora)
        return []
    img = None
    if vista == "ok":
        try:
            img = await dispositivo.foto()
            vig._sin_imagen_desde = None
        except Exception:
            # Un fotograma que no llega no es aún un Mac que no se ve.
            vig._sin_imagen_desde = vig._sin_imagen_desde or ahora
            if ahora - vig._sin_imagen_desde >= CORTE_S:
                vista = "sin_imagen"
            else:
                return []
    vig.poner_vista(vista, ahora)
    if img is None:
        vig.olvidar()
        return []
    entera = huella(img, (0, 0, img.width, img.height), FACTOR_PANTALLA)
    if distancia(entera, vig._pantalla) > UMBRAL:
        vig.quieta_desde = ahora
    vig._pantalla = entera
    limpias = v.get("limpia") or {}
    nuevas = []
    for nombre in ZONAS:
        zona = valida(v.get(nombre))
        if zona is None:
            continue
        h = huella(img, zona)
        if not vig.zonas[nombre].mirar(h, ahora, Huella.de(limpias.get(nombre))):
            continue
        if v.get("solo_personas") is True and nombre == "insignia":
            continue  # el globo no dice de quién: con «sólo de estas personas», calla
        nuevas.append(nombre)
    salen = []
    for nombre in nuevas:
        quien = None
        if nombre == "franja" and vig.leer_quien is not None:
            with contextlib.suppress(Exception):
                quien = await vig.leer_quien(img.crop(_caja(valida(v.get("franja")))))
        if v.get("solo_personas") is True and not quien:
            continue
        salen.append(vig.apuntar(nombre, ahora, quien))
    return salen


def _caja(zona: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    x, y, w, h = zona
    return (x, y, x + w, y + h)


async def vigilar_siempre(vig: Vigilante, datos: Callable[[], tuple[object, dict, bool]],
                          cada: float | None = None) -> None:
    """El bucle: una vuelta por segundo, y nada que lo pare salvo cancelarlo.

    Como el muestreo del hub (su regla dura 2): existe para el rato en que nadie
    mira, así que una vuelta mala se apunta y se sigue.
    """
    while True:
        try:
            dispositivo, ajustes, ocupado = datos()
            await vuelta(vig, dispositivo, ajustes, ocupado)
            vig.error = ""
        except asyncio.CancelledError:
            raise
        except Exception as e:  # noqa: BLE001 — se dice y se sigue
            vig.error = f"{type(e).__name__}: {e}"[:200]
        await asyncio.sleep(cada or CADA_S)


def calibrar(img: Image.Image, ajustes: dict) -> dict:
    """«Así se ve sin nada nuevo», sobre la pantalla entera `img`: la huella del
    icono de Teams, que es lo único que se guarda. La de la franja sería lo que
    hay debajo de los avisos (una ventana del trabajo), y no hace falta: un
    aviso que se va vuelve al fondo, que se aprende solo."""
    zona = valida((ajustes.get("vigilancia") or {}).get("insignia"))
    return {"insignia": huella(img, zona).guardable()} if zona is not None else {}
