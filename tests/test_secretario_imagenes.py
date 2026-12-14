"""Que el secretario pueda enseñar fotos en su chat (C-0571, decisión 504).

Dos caminos, los dos al intercambio y de paso: una imagen que ya tiene (de un
proyecto o de un lugar de la PC, `archivos.traer_imagen`) y una de la web que
vio quien investiga (`imagenes_web.traer`, sólo desde `investigar`). Lo de la
web se prueba sin red: la resolución de nombres y la petición son dobles, y
lo que se comprueba es a qué IP se dejaría ir y qué se rechaza antes de pedir.
"""

from __future__ import annotations

import json
import socket
import struct
import zlib

import pytest

from hub import intercambio, registry
from hub.models import Proyecto
from hub.secretario import archivos, conversacion, herramientas, imagenes_web, investigar, memoria


def _png() -> bytes:
    """Un PNG de 1×1 de verdad."""
    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))
    return (b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + trozo(b"IDAT", zlib.compress(b"\x00\xff\x00\x00")) + trozo(b"IEND", b""))


JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 64
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" onload="alert(1)"/>'


# ── lo que es una imagen, por dentro ──────────────────────────────────────────

@pytest.mark.parametrize("datos,ext", [(_png(), ".png"), (JPEG, ".jpg"), (b"GIF89a" + b"\x00" * 10, ".gif"),
                                       (b"RIFF\x10\x00\x00\x00WEBPVP8 ", ".webp")])
def test_reconoce_cada_raster_por_sus_primeros_bytes(datos, ext):
    assert intercambio.raster(datos) == ext


@pytest.mark.parametrize("datos", [SVG, b"<!doctype html><script>", b"%PDF-1.4", b"RIFF\x10\x00\x00\x00WAVEfmt ", b""])
def test_lo_que_no_es_raster_no_pasa_aunque_se_llame_png(datos):
    assert intercambio.raster(datos) is None


# ── 0571a: una imagen que ya tiene ────────────────────────────────────────────

@pytest.fixture
def pc(tmp_path, monkeypatch):
    perfil = tmp_path / "Users" / "ana"
    for d in ("Documents", "Downloads", "OneDrive/Imágenes", "AppData/Roaming", ".ssh"):
        (perfil / d).mkdir(parents=True)
    (perfil / "OneDrive" / "Imágenes" / "cable del estéreo.png").write_bytes(_png())
    (perfil / "OneDrive" / "Imágenes" / "dibujo.png").write_bytes(SVG)
    (perfil / "AppData" / "Roaming" / "captura.png").write_bytes(_png())
    monkeypatch.setenv("HUB_PERFIL_WINDOWS", str(perfil))
    monkeypatch.setattr(registry, "cargar", lambda *a, **k: [])
    return perfil


def test_trae_una_foto_de_sus_imagenes_al_intercambio_de_paso_y_se_puede_ensenar(pc):
    ruta = archivos.traer_imagen("imagenes", "cable del estéreo.png")
    assert ruta.startswith(f"{conversacion.CARPETA_ADJUNTOS}/{archivos.MOSTRADAS}/") and ruta.endswith(".png")
    assert (intercambio.carpeta() / ruta).read_bytes() == _png()
    assert intercambio.caduca_en(ruta) is not None, "es de paso: caduca a los diez días (288)"
    assert intercambio.relativa(ruta) == ruta, "un nombre que /intercambio/ver sirve tal cual"
    tarjeta = herramientas.tarjeta_de_imagenes("El cable", [ruta], ["el arnés ISO"])
    assert tarjeta["imagenes"] == [ruta]


def test_la_extension_sale_de_lo_que_es_no_de_como_se_llama(pc):
    (pc / "OneDrive" / "Imágenes" / "foto.png").write_bytes(JPEG)
    assert archivos.traer_imagen("imagenes", "foto.png").endswith("/foto.jpg")


def test_un_svg_con_nombre_de_png_no_se_trae(pc):
    with pytest.raises(archivos.FueraDeAlcance, match="no es una imagen"):
        archivos.traer_imagen("imagenes", "dibujo.png")
    assert not (intercambio.carpeta() / conversacion.CARPETA_ADJUNTOS / archivos.MOSTRADAS).exists()


def test_una_foto_que_pasa_del_tope_no_se_trae(pc, monkeypatch):
    monkeypatch.setattr(archivos, "TOPE_IMAGEN", 50)
    with pytest.raises(archivos.FueraDeAlcance, match="pesa"):
        archivos.traer_imagen("imagenes", "cable del estéreo.png")


@pytest.mark.parametrize("ruta", ["AppData/Roaming/captura.png", "../../fuera.png"])
def test_no_trae_nada_de_lo_vetado_de_la_pc(pc, tmp_path, ruta):
    (tmp_path / "Users" / "fuera.png").write_bytes(_png())
    (memoria.carpeta() / "secretario.yml").write_text(f"pc:\n  lugares:\n    perfil: {pc}\n")
    with pytest.raises(archivos.FueraDeAlcance):
        archivos.traer_imagen("perfil", ruta)


def test_no_trae_la_foto_de_un_proyecto_never_ni_por_su_nombre_ni_desde_la_pc(pc, monkeypatch):
    trabajo = pc / "OneDrive" / "Imágenes" / "trabajo"
    trabajo.mkdir()
    (trabajo / "pizarra.png").write_bytes(_png())
    monkeypatch.setattr(registry, "cargar", lambda *a, **k: [
        Proyecto(id="trabajo", nombre="Trabajo", asiento=str(trabajo), guardrail="never")])
    for lugar, ruta in (("trabajo", "pizarra.png"), ("imagenes", "trabajo/pizarra.png"),
                        ("", str(trabajo / "pizarra.png"))):
        with pytest.raises(archivos.FueraDeAlcance, match="never"):
            archivos.traer_imagen(lugar, ruta)


def test_como_herramienta_devuelve_la_ruta_y_un_error_se_le_dice_al_modelo(pc):
    con = memoria.conectar()
    traer = herramientas.catalogo()["traer_imagen"]
    assert traer.solo_con_el_dueno
    r = traer.funcion(con, {"lugar": "imagenes", "ruta": "cable del estéreo.png"})
    assert r["ruta"].endswith(".png") and "tarjeta" in r["nota"]
    assert "no es una imagen" in traer.funcion(con, {"lugar": "imagenes", "ruta": "dibujo.png"})["error"]


def test_ver_imagen_mira_lo_traido_de_la_pc_pero_no_lo_bajado_de_la_web(pc):
    con = memoria.conectar()
    ruta = archivos.traer_imagen("imagenes", "cable del estéreo.png")
    ver = herramientas.catalogo()["ver_imagen"].funcion
    assert isinstance(ver(con, {"ruta": ruta}), herramientas.Imagen)
    web = intercambio.guardar("imagen-1.png", _png(), dentro=f"{investigar.CARPETA_IMAGENES}/0123456789ab", de_paso=True)
    r = ver(con, {"ruta": web.relative_to(intercambio.carpeta()).as_posix()})
    assert "bajó la investigación" in r["error"]


# ── 0571b: una imagen de la web ───────────────────────────────────────────────

class _Web:
    """La red de mentira: qué resuelve cada nombre y qué contesta cada URL."""

    def __init__(self, monkeypatch):
        self.dns: dict[str, list[str]] = {}
        self.respuestas: dict[str, tuple[int, dict, bytes]] = {}
        self.pedidas: list[tuple[str, str, str]] = []
        self.cabeceras_enviadas: list[dict] = []

        def getaddrinfo(host, *a, **k):
            if host not in self.dns:
                raise socket.gaierror("no existe")
            return [(socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 443))
                    for ip in self.dns[host]]

        def pedir(host, ip, camino, fin):
            self.pedidas.append((host, ip, camino))
            estado, cabeceras, cuerpo = self.respuestas[f"https://{host}{camino}"]
            trozos = [cuerpo[i:i + 65536] for i in range(0, len(cuerpo), 65536)] + [b""]
            return estado, {k.lower(): v for k, v in cabeceras.items()}, lambda n: trozos.pop(0), lambda: None

        monkeypatch.setattr(imagenes_web.socket, "getaddrinfo", getaddrinfo)
        monkeypatch.setattr(imagenes_web, "_pedir", pedir)


@pytest.fixture
def web(monkeypatch):
    return _Web(monkeypatch)


def test_trae_una_imagen_publica_y_dice_que_es(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    web.respuestas["https://cdn.ejemplo.com/arnes.png?c=2"] = (200, {"Content-Type": "image/png"}, _png())
    assert imagenes_web.traer("https://cdn.ejemplo.com/arnes.png?c=2") == (_png(), ".png")
    # Se conecta a la IP que se comprobó, no a otra resolución.
    assert web.pedidas == [("cdn.ejemplo.com", "93.184.216.34", "/arnes.png?c=2")]


@pytest.mark.parametrize("url", ["https://localhost/x.png", "https://127.0.0.1/x.png", "https://10.1.2.3/x.png",
                                 "https://192.168.1.10/x.png", "https://100.101.102.103/x.png", "https://[::1]/x.png",
                                 "https://[fe80::1]/x.png", "https://[::ffff:10.0.0.1]/x.png",
                                 "https://169.254.169.254/latest", "https://pc.ejemplo.ts.net/x.png",
                                 "https://127.0.0.1.nip.io/x.png", "https://router.lan/x.png"])
def test_nunca_va_a_esta_maquina_ni_a_la_red_privada(web, url):
    with pytest.raises(imagenes_web.NoSeTrae):
        imagenes_web.traer(url)
    assert web.pedidas == [], "se rechaza antes de pedir nada"


@pytest.mark.parametrize("ip", ["10.0.0.5", "172.20.1.1", "192.168.0.7", "100.64.0.1", "127.0.0.2", "fd00::1",
                                "::ffff:192.168.1.1"])
def test_un_nombre_publico_que_resuelve_a_una_ip_privada_no_se_pide(web, ip):
    web.dns["parece-publico.com"] = ["93.184.216.34", ip]
    with pytest.raises(imagenes_web.NoSeTrae, match="red privada"):
        imagenes_web.traer("https://parece-publico.com/x.png")
    assert web.pedidas == []


def test_una_redireccion_a_la_red_privada_se_corta_en_el_salto(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    web.dns["interno.ejemplo.com"] = ["10.0.0.9"]
    web.respuestas["https://cdn.ejemplo.com/a.png"] = (302, {"Location": "https://interno.ejemplo.com/b.png"}, b"")
    with pytest.raises(imagenes_web.NoSeTrae, match="red privada"):
        imagenes_web.traer("https://cdn.ejemplo.com/a.png")
    assert [p[0] for p in web.pedidas] == ["cdn.ejemplo.com"], "al interno no llegó a pedirse"


def test_una_redireccion_a_http_o_a_localhost_tampoco(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    web.respuestas["https://cdn.ejemplo.com/a.png"] = (301, {"Location": "http://cdn.ejemplo.com/a.png"}, b"")
    web.respuestas["https://cdn.ejemplo.com/b.png"] = (307, {"Location": "https://localhost/b.png"}, b"")
    for url in ("https://cdn.ejemplo.com/a.png", "https://cdn.ejemplo.com/b.png"):
        with pytest.raises(imagenes_web.NoSeTrae):
            imagenes_web.traer(url)


def test_sigue_como_mucho_tres_redirecciones(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    for i in range(5):
        web.respuestas[f"https://cdn.ejemplo.com/{i}"] = (302, {"Location": f"/{i + 1}"}, b"")
    with pytest.raises(imagenes_web.NoSeTrae, match="redirecciones"):
        imagenes_web.traer("https://cdn.ejemplo.com/0")
    assert len(web.pedidas) == imagenes_web.MAX_SALTOS + 1


@pytest.mark.parametrize("url", ["http://cdn.ejemplo.com/a.png", "https://cdn.ejemplo.com:8443/a.png",
                                 "https://yo:clave@cdn.ejemplo.com/a.png", "file:///etc/passwd", "ftp://x/a.png"])
def test_solo_https_al_puerto_443_y_sin_credenciales(web, url):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    with pytest.raises(imagenes_web.NoSeTrae):
        imagenes_web.traer(url)
    assert web.pedidas == []


def test_un_svg_servido_como_png_se_rechaza(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    web.respuestas["https://cdn.ejemplo.com/a.png"] = (200, {"Content-Type": "image/png"}, SVG)
    with pytest.raises(imagenes_web.NoSeTrae, match="no es una imagen"):
        imagenes_web.traer("https://cdn.ejemplo.com/a.png")


def test_una_bomba_de_tamano_se_corta_por_lo_anunciado_y_por_lo_que_llega(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    grande = _png() + b"\x00" * 300_000
    web.respuestas["https://cdn.ejemplo.com/anuncia.png"] = (200, {"Content-Length": "999999999"}, _png())
    web.respuestas["https://cdn.ejemplo.com/calla.png"] = (200, {}, grande)
    with pytest.raises(imagenes_web.NoSeTrae, match="pesa"):
        imagenes_web.traer("https://cdn.ejemplo.com/anuncia.png", tope_bytes=200_000)
    with pytest.raises(imagenes_web.NoSeTrae, match="pesa"):
        imagenes_web.traer("https://cdn.ejemplo.com/calla.png", tope_bytes=200_000)


def test_una_respuesta_comprimida_no_se_descomprime(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    web.respuestas["https://cdn.ejemplo.com/a.png"] = (200, {"Content-Encoding": "gzip"}, _png())
    with pytest.raises(imagenes_web.NoSeTrae, match="comprimida"):
        imagenes_web.traer("https://cdn.ejemplo.com/a.png")


def test_pide_sin_cookies_ni_referer_y_con_un_agente_que_no_dice_nada_suyo(monkeypatch):
    enviadas = {}

    class Conexion:
        def __init__(self, host, ip, timeout):
            enviadas["destino"] = (host, ip)

        def request(self, metodo, camino, headers):
            enviadas["cabeceras"] = headers

        def getresponse(self):
            class R:
                status = 200

                def getheaders(self):
                    return []

                def read(self, n):
                    return b""
            return R()

        def close(self):
            pass

        def cortar(self):
            pass

    import time as _t
    monkeypatch.setattr(imagenes_web, "_Conexion", Conexion)
    imagenes_web._pedir("cdn.ejemplo.com", "93.184.216.34", "/a.png", _t.monotonic() + 5)[3]()
    cab = {k.lower(): v for k, v in enviadas["cabeceras"].items()}
    assert "cookie" not in cab and "referer" not in cab and "authorization" not in cab
    assert cab["user-agent"] == imagenes_web.AGENTE and "hub" not in cab["user-agent"].lower()
    assert cab["accept-encoding"] == "identity"


# ── 0571b dentro de investigar ────────────────────────────────────────────────

CON_IMAGENES = {
    "resumen": "El arnés es ISO.",
    "afirmaciones": [
        {"texto": "El arnés del Aveo es el GM18B.", "url": "https://tienda.ejemplo.com/gm18b", "fecha": "2025-05"},
        {"texto": "Se vende un adaptador ISO.", "url": "https://otra.ejemplo.com/iso", "fecha": "sin fecha"},
        {"texto": "Lo dijo un foro.", "url": "", "fecha": ""},
    ],
    "no_encontrado": [],
    "imagenes": [
        {"url": "https://cdn.ejemplo.com/gm18b.png", "fuente": 1, "que_se_ve": "El conector GM18B de frente"},
        {"url": "https://cdn.ejemplo.com/foro.png", "fuente": 3, "que_se_ve": "Una foto del foro"},
        {"url": "https://cdn.ejemplo.com/rota.png", "fuente": 2, "que_se_ve": "No llega"},
    ],
}


def test_investigar_baja_solo_las_imagenes_de_una_fuente_valida_y_las_ensena_con_su_numero(web, con_falso):
    con, falso = con_falso
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    web.respuestas["https://cdn.ejemplo.com/gm18b.png"] = (200, {}, _png())
    web.respuestas["https://cdn.ejemplo.com/rota.png"] = (200, {}, SVG)
    falso.contesta(structured_output=CON_IMAGENES)
    hilo = conversacion.recibir(con, "¿cuál es el cable del estéreo?")["hilo"]
    investigar.encargar(con, "¿Qué arnés usa el estéreo del Chevrolet Aveo 2014?", hilo=hilo)
    investigar.atender(con)
    t = conversacion.turnos(con, hilo)[-1]
    [imagenes] = [x for x in t["tarjetas"] if x["tipo"] == "imagenes"]
    [ruta] = imagenes["imagenes"]
    assert ruta.startswith(investigar.CARPETA_IMAGENES + "/") and intercambio.caduca_en(ruta) is not None
    assert imagenes["notas"] == ["El conector GM18B de frente [1]"]
    # La del foro (sin URL) ni se pidió; la que no era raster se cuenta.
    assert [p[2] for p in web.pedidas] == ["/gm18b.png", "/rota.png"]
    assert "No pude traer 1 imagen" in t["texto"]
    final = json.loads(con.execute("SELECT params FROM bitacora WHERE accion = 'investigar' ORDER BY id DESC"
                                   " LIMIT 1").fetchone()[0])
    assert final["imagenes"] == 1 and final["imagenes_fallidas"] == 1


def test_la_url_de_una_imagen_solo_sale_de_lo_que_devolvio_quien_investiga():
    """La conversación no tiene con qué pedir una: ni `investigar` ni
    `tarjeta` aceptan una dirección de fuera (504)."""
    props = herramientas.catalogo()["investigar"].esquema["properties"]
    assert set(props) == {"pregunta", "modelo", "sigue_a"}
    assert herramientas.tarjeta_de_imagenes("x", ["https://cdn.ejemplo.com/a.png"]) is None
    import inspect
    from hub.secretario import herramientas as h, mcp
    for modulo in (h, mcp):
        assert "imagenes_web" not in inspect.getsource(modulo)


@pytest.fixture
def con_falso(tmp_path, monkeypatch):
    import sys
    from hub import tmux
    from hub.secretario import motor
    from test_secretario_investigar import FALSO
    bin_ = tmp_path / "bin"
    bin_.mkdir()
    (bin_ / "claude").write_text(FALSO.format(py=sys.executable))
    (bin_ / "claude").chmod(0o755)
    registro, respuesta = tmp_path / "registro.jsonl", tmp_path / "respuesta.json"
    monkeypatch.setenv("REGISTRO", str(registro))
    monkeypatch.setenv("RESPUESTA", str(respuesta))
    respuesta.write_text("{}")
    monkeypatch.setattr(tmux, "path_de_usuario", lambda: f"{bin_}:/usr/bin:/bin")

    class Falso:
        def contesta(self, **d):
            respuesta.write_text(json.dumps(d))

        def lineas(self):
            return [json.loads(l)["args"] for l in registro.read_text().splitlines()] if registro.exists() else []

    c = memoria.conectar()
    yield c, Falso()
    c.close()
    motor.soltar()


# ── la segunda vuelta de la revisión ──────────────────────────────────────────

def test_un_servidor_que_gotea_no_cuelga_la_descarga_mas_alla_de_su_plazo(monkeypatch):
    """El plazo del socket se reinicia con cada byte: sin el vigía, esto no
    volvía nunca y con ello se quedaba sordo el hilo de las investigaciones
    (regla dura 2). Aquí el servidor empieza un registro TLS de 16 KB y lo
    manda a byte cada 0,2 s."""
    import threading
    import time as _t
    servidor = socket.socket()
    servidor.bind(("127.0.0.1", 0))
    servidor.listen(1)
    fin_servidor = threading.Event()

    def gotear():
        c, _ = servidor.accept()
        try:
            c.sendall(b"\x16\x03\x03\x40\x00")
            while not fin_servidor.is_set():
                c.sendall(b"\x00")
                _t.sleep(0.2)
        except OSError:
            pass
        finally:
            c.close()
    hilo = threading.Thread(target=gotear, daemon=True)
    hilo.start()
    monkeypatch.setattr(imagenes_web, "_PUERTO", servidor.getsockname()[1])
    monkeypatch.setattr(imagenes_web, "_resolver", lambda host: "127.0.0.1")
    t0 = _t.monotonic()
    try:
        with pytest.raises(imagenes_web.NoSeTrae, match="tardó"):
            imagenes_web.traer("https://cdn.ejemplo.com/a.png", tope_s=1)
        assert _t.monotonic() - t0 < 3
    finally:
        fin_servidor.set()
        servidor.close()


def test_una_imagen_de_demasiados_pixeles_no_se_trae(web):
    web.dns["cdn.ejemplo.com"] = ["93.184.216.34"]
    enorme = bytearray(_png())
    enorme[16:24] = struct.pack(">II", 30000, 30000)
    web.respuestas["https://cdn.ejemplo.com/enorme.png"] = (200, {}, bytes(enorme))
    with pytest.raises(imagenes_web.NoSeTrae, match="píxeles"):
        imagenes_web.traer("https://cdn.ejemplo.com/enorme.png")


@pytest.mark.parametrize("datos,ext,medidas", [
    (_png(), ".png", (1, 1)), (b"GIF89a\x40\x01\xf0\x00" + b"\x00" * 8, ".gif", (320, 240)),
    (b"\xff\xd8\xff\xe0\x00\x04\x00\x00\xff\xc0\x00\x11\x08\x01\xe0\x02\x80" + b"\x00" * 12, ".jpg", (640, 480)),
    (b"RIFF\x00\x00\x00\x00WEBPVP8X" + b"\x00" * 8 + (799).to_bytes(3, "little") + (599).to_bytes(3, "little"),
     ".webp", (800, 600))])
def test_lee_el_tamano_de_cada_raster_de_su_cabecera(datos, ext, medidas):
    assert imagenes_web.dimensiones(datos, ext) == medidas


def test_la_site_local_de_ipv6_tampoco(web):
    with pytest.raises(imagenes_web.NoSeTrae):
        imagenes_web.traer("https://[fec0::1]/x.png")
