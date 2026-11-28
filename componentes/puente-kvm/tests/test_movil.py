"""Ver el Mac desde el teléfono: la puerta `/movil` (decisión 472 del hub).

Lo que se protege: que por el puerto del teléfono sólo se llegue a `/movil`
(nada de la terminal, del control ni de los ajustes, aunque se pidan a mano);
que haga falta su interruptor, que se guarda y se enciende también desde el
teléfono dado de alta (y apagado no enseña nada más); que el nombre y
el aparato los confirme el hub, y que sin el hub no se entre.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi.testclient import TestClient

from puente_kvm import movil
from puente_kvm.app import Puente, crear_app

from .ayuda import PERSONA, puente_simulado

NOMBRE = "maquina.ejemplo.ts.net:8797"
TESTIGO = "t" * 43


class Hub:
    """Lo que contestaría la puerta de lectura del hub, y lo que se le preguntó."""

    def __init__(self, nombres=("maquina.ejemplo.ts.net",), aparatos=None, caido=False):
        self.nombres, self.caido = nombres, caido
        self.aparatos = {TESTIGO: {"id": "a1", "nombre": "Mi teléfono"}} if aparatos is None else aparatos
        self.preguntas = []

    async def __call__(self, testigo, host):
        self.preguntas.append((testigo, host))
        if self.caido:
            raise movil.Cerrada("No puedo preguntarle al hub si este aparato está dado de alta: ¿está en marcha?", 503)
        ok = host.rsplit(":", 1)[0] in self.nombres
        return {"host": ok, "aparato": self.aparatos.get(testigo) if ok else None}


@pytest.fixture
def telefono():
    """El puente simulado y, aparte, su aplicación del teléfono con un hub de mentira."""
    with puente_simulado(lineas=20) as (c, sim):
        hub = Hub()
        t = TestClient(movil.crear_app_movil(c.app, movil.Puerta(hub)), base_url=f"https://{NOMBRE}")
        t.cookies.set(movil.COOKIE, TESTIGO)
        yield c, t, hub, sim


def _encender(c, encendido=True):
    r = c.post("/api/movil", json={"encendido": encendido}, headers=PERSONA)
    assert r.status_code == 200, r.text
    return r.json()


def test_apagado_de_fabrica_no_se_ve_nada_pero_se_puede_encender_desde_el_telefono(telefono):
    c, t, hub, _ = telefono
    r = t.get("/movil")
    # Apagado, la página sólo dice eso y ofrece encenderlo: ni la imagen ni el chat.
    assert r.status_code == 200 and "está apagado" in r.text and 'id="movil-encender"' in r.text
    assert 'id="movil-imagen"' not in r.text and 'id="movil-pedir"' not in r.text
    assert t.get("/movil/pantalla.jpg").status_code == 403
    assert t.get("/movil/estado").status_code == 403
    assert c.get("/api/estado").json()["movil"]["encendido"] is False
    # Encenderlo desde el teléfono pide el Origin de su página y el aparato dado de alta.
    assert t.post("/movil/interruptor", json={"encendido": True}).status_code == 403
    r = t.post("/movil/interruptor", json={"encendido": True}, headers={"Origin": f"https://{NOMBRE}"})
    assert r.status_code == 200 and r.json()["encendido"] is True
    assert t.get("/movil/pantalla.jpg").status_code == 200
    assert hub.preguntas, "el aparato se le preguntó al hub"


def test_sin_alta_ni_se_ve_que_esta_apagado_ni_se_enciende(telefono):
    c, t, hub, _ = telefono
    t.cookies.clear()
    r = t.get("/movil")
    assert r.status_code == 403 and "no está dado de alta" in r.text and "movil-encender" not in r.text
    assert t.post("/movil/interruptor", json={"encendido": True},
                  headers={"Origin": f"https://{NOMBRE}"}).status_code == 403
    assert c.get("/api/estado").json()["movil"]["encendido"] is False


def test_apagarlo_desde_el_telefono_cierra_la_pantalla_y_el_chat(telefono):
    c, t, hub, _ = telefono
    _encender(c)
    r = t.post("/movil/interruptor", json={"encendido": False}, headers={"Origin": f"https://{NOMBRE}"})
    assert r.status_code == 200 and r.json()["encendido"] is False
    assert t.get("/movil/pantalla.jpg").status_code == 403
    assert t.post("/movil/pedir", json={"texto": "mira"}, headers={"Origin": f"https://{NOMBRE}"}).status_code == 403
    assert t.post("/movil/interruptor", json={"encendido": "si"},
                  headers={"Origin": f"https://{NOMBRE}"}).status_code == 400


def test_encendido_y_con_el_aparato_dado_de_alta_se_ve_la_pantalla(telefono):
    c, t, hub, _ = telefono
    _encender(c)
    r = t.get("/movil")
    assert r.status_code == 200 and "Mac del trabajo" in r.text and "Mi teléfono" in r.text
    img = t.get("/movil/pantalla.jpg?ancho=780")
    assert img.status_code == 200 and img.headers["content-type"] == "image/jpeg" and img.content[:2] == b"\xff\xd8"
    assert img.headers["cache-control"] == "no-store" and img.headers["x-frame-options"] == "DENY"
    e = t.get("/movil/estado").json()
    assert e["vista"] == "ok" and set(e) == {"vigilancia", "recientes", "vista", "ancho", "alto", "control", "t",
                                           "pedidos", "agenda"}
    assert hub.preguntas[0] == (TESTIGO, NOMBRE)
    # Queda dicho en la bitácora del puente, una vez, con el nombre del aparato.
    lineas = [b["detalle"] for b in c.get("/api/bitacora").json() if b["tipo"] == "movil"]
    assert lineas.count("«Mi teléfono» está viendo el Mac desde el teléfono") == 1
    assert c.get("/api/estado").json()["movil"]["vistos"][0]["nombre"] == "Mi teléfono"


def test_sin_alta_por_otro_nombre_o_sin_hub_no_se_entra(telefono):
    c, t, hub, _ = telefono
    _encender(c)
    t.cookies.clear()
    assert "no está dado de alta" in t.get("/movil").text
    t.cookies.set(movil.COOKIE, "otro-testigo")
    assert t.get("/movil/pantalla.jpg").status_code == 403
    t.cookies.set(movil.COOKIE, TESTIGO)
    otro = TestClient(t.app, base_url="https://127.0.0.1:8797")
    otro.cookies.set(movil.COOKIE, TESTIGO)
    assert "Por este nombre no se entra" in otro.get("/movil").text
    hub.caido = True
    t2 = TestClient(movil.crear_app_movil(c.app, movil.Puerta(hub)), base_url=f"https://{NOMBRE}")
    t2.cookies.set(movil.COOKIE, TESTIGO)
    r = t2.get("/movil")
    assert r.status_code == 503 and "hub" in r.text


def test_por_el_puerto_del_telefono_no_se_llega_a_nada_mas(telefono):
    c, t, _, _ = telefono
    _encender(c)
    for ruta in ("/", "/panel", "/ajustes", "/api/estado", "/api/pantalla.jpg", "/api/bitacora",
                 "/static/app.js", "/api/vigilancia", "/api/novedades"):
        assert t.get(ruta).status_code == 404, ruta
    for ruta in ("/api/control", "/api/teclear", "/api/clic", "/api/movil", "/api/ajustes"):
        assert t.post(ruta, json={"accion": "dar"}).status_code == 404, ruta
    with pytest.raises(Exception):
        with t.websocket_connect("/ws/terminal"):
            pass
    with pytest.raises(Exception):
        with t.websocket_connect("/ws/mando"):
            pass
    assert c.get("/api/estado").json()["control"]["modo"] == "libre"


def test_el_interruptor_lo_pulsa_la_persona_y_sobrevive_al_reinicio(telefono):
    c, t, _, sim = telefono
    assert c.post("/api/movil", json={"encendido": True}).status_code == 403, "sin Origin, no es la persona"
    assert c.post("/api/movil", json={"encendido": "si"}, headers=PERSONA).status_code == 400
    _encender(c)
    assert t.get("/movil").status_code == 200
    _encender(c, False)
    assert t.get("/movil/pantalla.jpg").status_code == 403
    _encender(c)
    # Se guarda: un puente nuevo (un reinicio, una actualización) lo encuentra encendido.
    assert Puente(sim).movil.encendido is True
    _encender(c, False)
    assert Puente(sim).movil.encendido is False


@pytest.mark.parametrize("contenido", ['{"encendido": true, "desde": 1' + "0" * 400 + "}",
                                       '{"encendido": "true"}', '[true]', 'true', '', '\xff\xfe'])
def test_un_movil_json_roto_carga_apagado_y_no_tumba_el_puente(contenido):
    movil.Estado.archivo().parent.mkdir(parents=True, exist_ok=True)
    movil.Estado.archivo().write_bytes(contenido.encode("latin-1"))
    e = movil.Estado.cargar()  # no lanza: se llama al arrancar el puente
    # Sólo un `true` de verdad enciende; un «desde» imposible no impide leerlo.
    assert e.encendido is contenido.startswith('{"encendido": true')


def test_si_no_se_puede_guardar_no_cambia_en_memoria(monkeypatch):
    e = movil.Estado(encendido=True)
    movil.Estado.archivo().parent.mkdir(parents=True, exist_ok=True)
    movil.Estado.archivo().mkdir()  # un directorio donde iría el archivo: no se puede reemplazar
    with pytest.raises(OSError):
        e.poner(False)
    assert e.encendido is True, "apagado en memoria y encendido en disco volvería encendido tras reiniciar"


def test_quitar_el_aparato_en_el_hub_corta_el_telefono(telefono, monkeypatch):
    c, t, hub, _ = telefono
    monkeypatch.setattr(movil, "RECORDAR_S", 0.0)
    _encender(c)
    assert t.get("/movil/pantalla.jpg").status_code == 200
    hub.aparatos.clear()
    assert t.get("/movil/pantalla.jpg").status_code == 403


def test_lo_que_llega_por_cada_puerto_lo_atiende_su_aplicacion():
    llamadas = []

    def app(nombre):
        async def a(scope, receive, send):
            llamadas.append((nombre, scope["type"]))
        return a
    junta = movil.por_puerto(app("principal"), app("movil"), 8797)
    for tipo, puerto in (("http", 8797), ("websocket", 8797), ("http", 8794), ("websocket", 8794),
                         ("lifespan", None)):
        scope = {"type": tipo, **({"server": ("127.0.0.1", puerto)} if puerto else {})}
        asyncio.run(junta(scope, None, None))
    assert llamadas == [("movil", "http"), ("movil", "websocket"), ("principal", "http"),
                        ("principal", "websocket"), ("principal", "lifespan")]


def test_la_puerta_no_le_pregunta_al_hub_en_cada_imagen():
    hub = Hub()
    puerta = movil.Puerta(hub)
    for _ in range(5):
        assert asyncio.run(puerta.aparato(TESTIGO, NOMBRE))["id"] == "a1"
    assert len(hub.preguntas) == 1


def test_un_puente_sin_su_aplicacion_movil_sigue_igual():
    with TestClient(crear_app(hosts={"testserver"})) as c:
        assert c.get("/movil").status_code == 404, "en el puerto de la web, /movil no existe"
