"""Traer una imagen pública de la web para enseñarla en el chat (decisión 504).

Sólo la llama `investigar.atender`, con URLs que salieron de la salida
estructurada del investigador, **nunca del modelo de la conversación**: ése
tiene la memoria del dueño, y una dirección suya sería la forma directa de
mandarle algo a un sitio que lo apunte (la misma razón que la 385). El
navegador del dueño tampoco pide nada de fuera: enseña la copia del
intercambio por `/intercambio/ver`.

🔴 **Nunca a esta máquina ni a la red privada.** El nombre se compara con
`motor.NO_LEER` y, sobre todo, se mira la IP ya resuelta en **cada** salto
(loopback, privadas, link-local, CGNAT 100.64/10 de Tailscale, sus
equivalentes IPv6 y la IPv4 metida en una IPv6), y la conexión va a esa IP
y no a otra resolución: un nombre que primero dice una IP pública y luego
una privada (rebinding) no cambia a dónde se conecta. Sólo https, sólo el
puerto 443, como mucho `MAX_SALTOS` redirecciones, sin cookies, sin Referer
y con un User-Agent genérico que no dice nada de él.

**Raster de verdad y con tope.** Se pide sin compresión, lo que pase de
`tope_bytes` se corta y se rechaza (una bomba de tamaño no llena el disco), y
lo que llega se mira por sus primeros bytes (`intercambio.raster`): un SVG o
un HTML con nombre de `.png` no pasan. Tampoco una de más de `MAX_PIXELES`
(5 MB de PNG pueden ser 30 000 × 30 000 y tumbar la pestaña del teléfono),
ni una cuyo tamaño no se sabe leer.

🔴 **Y con plazo de verdad** (`tope_s`). El de un socket se reinicia con cada
byte que llega: un servidor que gotea un byte cada pocos segundos dejaría la
descarga colgada para siempre, y con ella el hilo de `hub-secretario` que
hace las investigaciones y los resúmenes (regla dura 2). Un vigía
(`threading.Timer`) corta el socket al vencer el plazo, en el saludo TLS,
en las cabeceras o en el cuerpo. La resolución de nombres no entra: la da
el sistema, con su propio tope.
"""

from __future__ import annotations

import fnmatch
import http.client
import ipaddress
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urljoin, urlsplit

from .. import intercambio
from . import motor

#: Cuántas redirecciones sigue como mucho.
MAX_SALTOS = 3
TOPE_BYTES = 5_000_000
TOPE_S = 10
#: Lo más grande que se trae, en píxeles: una foto de 24 megapíxeles cabe.
MAX_PIXELES = 25_000_000
#: El puerto: siempre el de https (variable sólo para probar el vigía).
_PUERTO = 443
#: Genérico a propósito: ni el nombre del hub ni nada de quien lo usa.
AGENTE = "Mozilla/5.0 (X11; Linux x86_64)"
#: La red compartida de los operadores (RFC 6598), que es la de Tailscale:
#: `is_global` ya la deja fuera, y se nombra para que nadie lo dé por cubierto.
_CGNAT = ipaddress.ip_network("100.64.0.0/10")
#: La site-local de IPv6, obsoleta: `is_global` la da por buena en Python
#: 3.12 (revisión). Hoy no se enruta; se nombra para no depender de eso.
_SITE_LOCAL = ipaddress.ip_network("fec0::/10")


class NoSeTrae(ValueError):
    """La imagen no se baja: dirección no permitida, no es raster, pesa demasiado o no contestó."""


def _ip_permitida(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """Si a `ip` se puede ir: sólo lo global de internet."""
    if isinstance(ip, ipaddress.IPv6Address):
        # La IPv4 que va dentro (::ffff:10.0.0.1, 6to4, Teredo) es la que manda.
        dentro = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if dentro is not None:
            return _ip_permitida(dentro)
    if isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip in _SITE_LOCAL:
        return False
    return ip.is_global and not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                                 or ip.is_reserved or ip.is_unspecified)


def _host_permitido(host: str) -> bool:
    """El nombre, contra la lista de lo que `WebFetch` tampoco lee (385)."""
    h = host.lower().rstrip(".")
    return bool(h) and not any(fnmatch.fnmatch(h, p.strip("[]").lower()) for p in motor.NO_LEER)


def _resolver(host: str) -> str:
    """La IP a la que se conecta: la primera de lo que resuelve `host`, y
    sólo si TODAS son públicas (si una es privada, el nombre apunta adentro)."""
    try:
        literal = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        literal = None
    if literal is not None:
        ips = [literal]
    else:
        try:
            infos = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
        except (OSError, UnicodeError) as exc:
            raise NoSeTrae(f"no encuentro «{host}»: {exc}") from None
        ips = []
        for info in infos:
            try:
                ips.append(ipaddress.ip_address(info[4][0].split("%")[0]))
            except ValueError:
                continue
    if not ips:
        raise NoSeTrae(f"«{host}» no resuelve a ninguna dirección")
    if not all(_ip_permitida(ip) for ip in ips):
        raise NoSeTrae(f"«{host}» apunta a esta máquina o a una red privada: no voy")
    return str(ips[0])


class _Conexion(http.client.HTTPSConnection):
    """HTTPS a una IP ya comprobada, con el certificado y el SNI del nombre.
    Guarda el socket crudo para que el vigía lo pueda cortar."""

    def __init__(self, host: str, ip: str, timeout: float):
        super().__init__(host, _PUERTO, timeout=timeout, context=ssl.create_default_context())
        self._ip = ip
        self.crudo: socket.socket | None = None
        self.cortada = False

    def connect(self):
        self.crudo = socket.create_connection((self._ip, _PUERTO), self.timeout)
        if self.cortada:
            raise OSError("plazo vencido")
        self.sock = self._context.wrap_socket(self.crudo, server_hostname=self.host)

    def cortar(self) -> None:
        """Lo que hace el vigía: el `recv` que espera vuelve en el acto."""
        self.cortada = True
        try:
            if self.crudo is not None:
                self.crudo.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass


def _pedir(host: str, ip: str, camino: str, fin: float):
    """Pide `camino` a `host` en `ip`, con plazo hasta `fin` (`time.monotonic`)
    para todo: conexión, saludo, cabeceras y cuerpo. Devuelve (estado,
    cabeceras, leer(n), cerrar); `cerrar` para también al vigía."""
    queda = max(0.1, fin - time.monotonic())
    c = _Conexion(host, ip, queda)
    vigia = threading.Timer(queda, c.cortar)
    vigia.daemon = True
    vigia.start()

    def cerrar():
        vigia.cancel()
        c.close()
    try:
        c.request("GET", camino, headers={"User-Agent": AGENTE,
                                          "Accept": "image/avif,image/webp,image/png,image/*;q=0.8",
                                          "Accept-Encoding": "identity"})
        r = c.getresponse()
    except BaseException:
        cerrar()
        raise
    return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read, cerrar


def _comprobar_url(url: str) -> tuple[str, str]:
    """(host, camino) de una URL que se puede pedir; si no, `NoSeTrae`."""
    partes = urlsplit(str(url or "").strip())
    if partes.scheme.lower() != "https":
        raise NoSeTrae("sólo https")
    if partes.username or partes.password:
        raise NoSeTrae("una dirección con usuario o contraseña no se pide")
    try:
        puerto = partes.port
    except ValueError:
        raise NoSeTrae("puerto no válido") from None
    if puerto not in (None, 443):
        raise NoSeTrae("sólo el puerto de https (443)")
    host = (partes.hostname or "").lower()
    if not _host_permitido(host):
        raise NoSeTrae(f"«{host}» es esta máquina o la red privada: no voy")
    camino = partes.path or "/"
    if partes.query:
        camino += "?" + partes.query
    return host, camino


def traer(url: str, *, tope_bytes: int = TOPE_BYTES, tope_s: float = TOPE_S) -> tuple[bytes, str]:
    """Los bytes de la imagen de `url` y su extensión (`.png`, `.jpg`, `.gif`,
    `.webp`), comprobada por dentro. Lanza `NoSeTrae` con el porqué."""
    fin = time.monotonic() + tope_s
    for _ in range(MAX_SALTOS + 1):
        host, camino = _comprobar_url(url)
        ip = _resolver(host)
        if time.monotonic() >= fin:
            raise NoSeTrae("tardó demasiado")
        try:
            estado, cabeceras, leer, cerrar = _pedir(host, ip, camino, fin)
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            if time.monotonic() >= fin:
                raise NoSeTrae("tardó demasiado") from None
            raise NoSeTrae(f"no contestó: {type(exc).__name__}") from None
        try:
            if estado in (301, 302, 303, 307, 308):
                destino = cabeceras.get("location")
                if not destino:
                    raise NoSeTrae(f"redirigió ({estado}) sin decir adónde")
                url = urljoin(url, destino)
                continue
            if estado != 200:
                raise NoSeTrae(f"contestó {estado}")
            if cabeceras.get("content-encoding", "identity").lower() not in ("", "identity"):
                raise NoSeTrae("llegó comprimida aunque se pidió sin comprimir")
            try:
                anunciado = int(cabeceras.get("content-length") or 0)
            except ValueError:
                anunciado = 0
            if anunciado > tope_bytes:
                raise NoSeTrae(f"pesa {anunciado / 1e6:.1f} MB: traigo hasta {tope_bytes / 1e6:.0f} MB")
            trozos, total = [], 0
            while True:
                if time.monotonic() > fin:
                    raise NoSeTrae("tardó demasiado")
                trozo = leer(65536)
                if not trozo:
                    break
                total += len(trozo)
                if total > tope_bytes:
                    raise NoSeTrae(f"pesa más de {tope_bytes / 1e6:.0f} MB")
                trozos.append(trozo)
        except (OSError, http.client.HTTPException, ssl.SSLError) as exc:
            if time.monotonic() >= fin:
                raise NoSeTrae("tardó demasiado") from None
            raise NoSeTrae(f"se cortó: {type(exc).__name__}") from None
        finally:
            cerrar()
        if time.monotonic() >= fin:
            # El vigía cortó a mitad: lo que llegó está incompleto.
            raise NoSeTrae("tardó demasiado")
        datos = b"".join(trozos)
        ext = intercambio.raster(datos)
        if ext is None:
            raise NoSeTrae("lo que llegó no es una imagen png, jpg, gif ni webp")
        medidas = dimensiones(datos, ext)
        if medidas is None:
            raise NoSeTrae("no sé leer de qué tamaño es: no la traigo")
        if medidas[0] * medidas[1] > MAX_PIXELES:
            raise NoSeTrae(f"mide {medidas[0]}×{medidas[1]} píxeles: demasiado grande para enseñarla")
        return datos, ext
    raise NoSeTrae(f"más de {MAX_SALTOS} redirecciones")


def dimensiones(datos: bytes, ext: str) -> tuple[int, int] | None:
    """(ancho, alto) de una imagen raster, leídos de su cabecera, o None si
    no se sabe. Sin librerías: sólo lo necesario para poner `MAX_PIXELES`."""
    try:
        if ext == ".png":
            return struct.unpack(">II", datos[16:24])
        if ext == ".gif":
            return struct.unpack("<HH", datos[6:10])
        if ext == ".webp":
            trozo = datos[12:16]
            if trozo == b"VP8X":
                return (1 + int.from_bytes(datos[24:27], "little"), 1 + int.from_bytes(datos[27:30], "little"))
            if trozo == b"VP8 ":
                a, b = struct.unpack("<HH", datos[26:30])
                return a & 0x3FFF, b & 0x3FFF
            if trozo == b"VP8L":
                b0, b1, b2, b3 = datos[21:25]
                return 1 + (((b1 & 0x3F) << 8) | b0), 1 + (((b3 & 0x0F) << 10) | (b2 << 2) | ((b1 & 0xC0) >> 6))
            return None
        if ext == ".jpg":
            i = 2
            while i + 9 < len(datos):
                if datos[i] != 0xFF:
                    return None
                marca = datos[i + 1]
                if marca == 0xFF:              # relleno
                    i += 1
                    continue
                if marca in (0x01, *range(0xD0, 0xD8)):
                    i += 2
                    continue
                if 0xC0 <= marca <= 0xCF and marca not in (0xC4, 0xC8, 0xCC):
                    alto, ancho = struct.unpack(">HH", datos[i + 5:i + 9])
                    return ancho, alto
                i += 2 + struct.unpack(">H", datos[i + 2:i + 4])[0]
            return None
    except (struct.error, ValueError, IndexError):
        return None
    return None
