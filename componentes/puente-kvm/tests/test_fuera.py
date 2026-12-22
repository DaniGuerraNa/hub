"""La web completa desde fuera, tras su puerta (`fuera.py`, C-0601 del hub).

Dos arneses: la puerta sobre la web de prueba, para lo que es de una petición, y
un puente servido de verdad (uvicorn con sus dos puertos y el hub de mentira por
HTTP), para los WebSocket, el directo y los cortes.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import socket
import threading
import time

import httpx
import pytest
import uvicorn
from fastapi.testclient import TestClient
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from puente_kvm import app as app_mod
from puente_kvm import config, fuera, movil, muestras
from puente_kvm.dispositivo import AparatoNoDisponible
from puente_kvm.jetkvm import JetKVM
from puente_kvm.simulador import Simulador

from .ayuda import PERSONA, puente_simulado
from .conftest import puerto_libre
from .hub_falso import HubFalso, en_marcha

NOMBRE = "maquina.ejemplo.ts.net"
TESTIGO, OTRO = "t" * 43, "o" * 43
AQUI = f"https://{NOMBRE}:8797"
ORIGEN = {"Origin": AQUI}
H, O = 0x0B, 0x12


# ── la puerta, petición a petición ──────────────────────────────────────────
class Hub:
    def __init__(self):
        self.terminal, self.caido, self.preguntas = False, False, 0
        self.aparatos = {TESTIGO: {"id": "a1", "nombre": "Mi teléfono"}}

    async def __call__(self, testigo, host):
        self.preguntas += 1
        if self.caido:
            raise movil.Cerrada("No puedo preguntarle al hub", 503)
        ok = host.rsplit(":", 1)[0] == NOMBRE
        return {"host": ok, "aparato": self.aparatos.get(testigo) if ok else None, "terminal": self.terminal}


@pytest.fixture
def puerta():
    """(la web en casa, la misma desde el teléfono dado de alta, el hub), con `completo` encendido."""
    with puente_simulado(lineas=20) as (c, _):
        hub = Hub()
        t = TestClient(fuera.crear_app_fuera(c.app, movil.Puerta(hub)), base_url=AQUI)
        t.cookies.set(movil.COOKIE, TESTIGO)
        c.app.state.puente.movil.poner(completo=True)
        yield c, t, hub


def test_todas_las_rutas_de_la_web_estan_clasificadas_y_en_un_solo_sitio():
    """🔴 Una ruta nueva sin clasificar no sale, pero sobre todo no se decide sola."""
    clases = [fuera.DE_FUERA, fuera.SEGUN_EL_CUERPO, fuera.CON_TERMINAL, fuera.SOLO_DE_CASA]
    rutas = set()
    for r in app_mod.crear_app().routes:
        metodos = getattr(r, "methods", None) or ({"WS"} if "WebSocket" in type(r).__name__ else {"GET"})
        rutas |= {f"{m} {r.path}" for m in metodos}
    assert rutas - frozenset().union(*clases) == set(), "clasifícalas en fuera.py (si dudas, SOLO_DE_CASA)"
    assert frozenset().union(*clases) - rutas == set(), "ya no existen: quítalas de fuera.py"
    assert sum(map(len, clases)) == len(frozenset().union(*clases)), "alguna está en dos clases"
    assert fuera.LARGAS <= fuera.DE_FUERA | fuera.CON_TERMINAL
    assert {r for r in rutas if r.startswith("WS ")} <= fuera.LARGAS, "un WebSocket que no se cortaría"


def test_la_web_usa_desde_fuera_todo_lo_que_pide_su_javascript():
    """Lo que piden los guiones y las plantillas de la web tiene que salir: una de
    ellas en «sólo de casa» sería un botón que no hace nada en el teléfono."""
    from pathlib import Path

    aqui = Path(app_mod.__file__).parent
    pedidas = set()
    for f in [*(aqui / "static").glob("*.js"), *(aqui / "plantillas").glob("*.html")]:
        if f.name.startswith(("xterm", "addon", "movil")):
            continue
        # Las que se escriben enteras; las que llevan un id las arma la página a trozos.
        pedidas |= set(re.findall(r"['\"](/(?:api|ws)/[a-z_/.]+[a-z])(?=['\"?])", f.read_text()))
    assert len(pedidas) > 15, pedidas
    salen = {r.split(" ")[1] for r in fuera.DE_FUERA | fuera.CON_TERMINAL | fuera.SEGUN_EL_CUERPO}
    assert pedidas - salen == set()


@pytest.mark.parametrize("ruta", sorted(fuera.SOLO_DE_CASA))
def test_lo_de_claude_y_del_hub_no_contesta_desde_fuera(puerta, ruta):
    c, t, hub = puerta
    hub.terminal = True  # ni con todo abierto
    metodo, camino = ruta.split(" ")
    camino = re.sub(r"\{\w+\}", "1", camino)
    for cabeceras in (ORIGEN, {}):
        r = t.request(metodo, camino, headers=cabeceras, json={} if metodo == "POST" else None)
        assert r.status_code == 403 and "desde fuera no se puede" in r.json()["detail"], r.text
    assert c.request(metodo, camino, json={} if metodo == "POST" else None).status_code != 403 \
        or "/claude/reuniones" in camino, "en casa sigue como estaba"


@pytest.mark.parametrize("ruta", ["/docs", "/redoc", "/openapi.json"])
def test_la_documentacion_de_fastapi_no_esta_en_ningun_puerto(puerta, ruta):
    c, t, _ = puerta
    assert c.get(ruta).status_code == 404 and t.get(ruta).status_code == 404


@pytest.mark.parametrize("ruta", ["/", "/panel", "/claude", "/ajustes", "/static/app.js", "/colores.css",
                                  "/api/estado", "/api/pantalla.jpg", "/api/conversaciones", "/api/vigilancia"])
def test_con_el_aparato_y_el_interruptor_la_web_se_ve_desde_fuera(puerta, ruta):
    _, t, _ = puerta
    assert t.get(ruta).status_code == 200


def test_apagado_de_fabrica_la_pagina_lo_dice_y_lleva_a_movil_y_las_api_contestan_json(puerta):
    c, t, _ = puerta
    assert movil.Estado().completo is False
    c.app.state.puente.movil.poner(completo=False)
    r = t.get("/", headers={"Accept": "text/html"})
    assert r.status_code == 403 and "está apagado" in r.text and 'href="/movil"' in r.text
    assert "frame-ancestors 'self'" in r.headers["content-security-policy"]
    r = t.get("/api/estado", headers={"Accept": "text/html"})
    assert r.status_code == 403 and "está apagado" in r.json()["detail"]
    assert t.post("/api/control", json={"accion": "dar"}, headers=ORIGEN).status_code == 403
    assert c.get("/api/estado").json()["control"]["modo"] == "libre"
    assert t.get("/movil").status_code == 200, "/movil es otro interruptor"


def test_sin_alta_por_otro_nombre_o_sin_hub_no_se_entra_ni_se_sabe_si_esta_encendido(puerta):
    c, t, hub = puerta
    t.cookies.set(movil.COOKIE, OTRO)
    r = t.get("/", headers={"Accept": "text/html"})
    assert r.status_code == 403 and "no está dado de alta" in r.text and 'href="/movil"' not in r.text
    for nombre in ("127.0.0.1:8794", "localhost:8797", "otra.ejemplo.ts.net:8797"):
        r = t.get("/api/estado", headers={"Host": nombre, "Cookie": f"{movil.COOKIE}={TESTIGO}"})
        assert r.status_code == 403 and "Por este nombre no se entra" in r.json()["detail"], nombre
    t.cookies.set(movil.COOKIE, TESTIGO)
    hub.caido = True
    assert t.get("/api/estado").status_code == 503


def test_el_nombre_de_fuera_no_vale_por_el_puerto_de_casa(puerta):
    """🔴 Aunque esté todo encendido: por ahí nadie pregunta por el aparato."""
    c, _, _ = puerta
    assert NOMBRE not in str(config.HOSTS)
    r = c.get("/api/estado", headers={"Host": f"{NOMBRE}:8797", "Cookie": f"{movil.COOKIE}={TESTIGO}"})
    assert r.status_code == 403


@pytest.mark.parametrize("origen", [None, f"http://{NOMBRE}:8797", f"https://{NOMBRE}", "https://otra.web", "null",
                                    "http://127.0.0.1:8794"])
def test_desde_fuera_todo_lo_que_no_es_leer_pide_el_origen_exacto_con_https(puerta, origen):
    """En casa, sin `Origin` es Claude (el MCP) y se le deja pedir una lectura."""
    c, t, _ = puerta
    cabeceras = {"Origin": origen} if origen else {}
    for ruta in ("/api/control", "/api/lecturas", "/api/jiggler", "/api/despertar"):
        r = t.post(ruta, json={"accion": "dar"}, headers=cabeceras)
        assert r.status_code == 403 and "Origen" in r.json()["detail"], ruta
    if origen:
        assert t.get("/api/estado", headers=cabeceras).status_code == 403
    assert t.post("/api/control", json={"accion": "retomar"}, headers=ORIGEN).status_code == 200


@pytest.mark.parametrize("ruta", sorted(r for r in fuera.CON_TERMINAL if r.startswith("POST")))
def test_lo_que_equivale_a_una_shell_pide_la_terminal_remota_del_hub(puerta, ruta, monkeypatch):
    c, t, hub = puerta
    llegadas = []
    monkeypatch.setattr(app_mod.terminal, "reiniciar", lambda *a: llegadas.append(ruta) or (_ for _ in ()).throw(
        ValueError("hasta aquí")))
    camino = ruta.split(" ")[1].replace("{id_}", "1")
    r = t.post(camino, json={}, headers=ORIGEN)
    assert r.status_code == 403 and "terminal remota" in r.json()["detail"] and not llegadas
    hub.terminal = True  # se nota en la petición siguiente, no cuando caduque lo recordado
    r = t.post(camino, json={}, headers=ORIGEN)
    assert r.status_code in (400, 409) and "terminal remota" not in r.text, r.text
    hub.terminal = False
    assert t.post(camino, json={}, headers=ORIGEN).status_code == 403


def test_un_hub_que_no_dice_nada_de_la_terminal_la_tiene_cerrada():
    import asyncio

    async def viejo(testigo, host):
        return {"host": True, "aparato": {"id": "a1", "nombre": "x"}}
    assert asyncio.run(movil.Puerta(viejo).aparato(TESTIGO, NOMBRE))["terminal"] is False


def test_los_ajustes_de_claude_y_del_aparato_piden_la_terminal_y_los_demas_no(puerta):
    c, t, hub = puerta
    antes = config.leer_ajustes()
    for cuerpo in ({"claude": {"saltar_permisos": True}}, {"dispositivo": {"clave_env": "OTRA"}},
                   {"perfil": {"retardo_tecla_ms": 9}, "claude": {}}):
        r = t.post("/api/ajustes", json=cuerpo, headers=ORIGEN)
        assert r.status_code == 403 and "terminal remota" in r.json()["detail"], cuerpo
    assert config.leer_ajustes() == antes
    assert t.post("/api/ajustes", json={"perfil": {"retardo_tecla_ms": 9}}, headers=ORIGEN).status_code == 200
    hub.terminal = True
    assert t.post("/api/ajustes", json={"claude": {"saltar_permisos": True}}, headers=ORIGEN).status_code == 200
    # En casa, como siempre: sin preguntar por ninguna terminal remota.
    hub.terminal = False
    assert c.post("/api/ajustes", json={"claude": {"saltar_permisos": False}}, headers=PERSONA).status_code == 200


def test_la_pagina_sabe_si_esta_fuera_y_donde_esta_el_hub(puerta, monkeypatch):
    c, t, hub = puerta
    assert c.get("/api/estado").json()["fuera"] is None
    assert t.get("/api/estado").json()["fuera"] == {"terminal": False, "hub": f"https://{NOMBRE}"}
    vistas = []
    original = app_mod.plantillas.TemplateResponse
    monkeypatch.setattr(app_mod.plantillas, "TemplateResponse",
                        lambda req, n, ctx, **k: vistas.append(ctx["fuera"]) or original(req, n, ctx, **k))
    c.get("/panel")
    t.get("/panel")
    assert vistas == [None, {"terminal": False, "hub": f"https://{NOMBRE}"}]


def test_desde_fuera_no_salen_las_carpetas_del_equipo_ni_la_direccion_del_jetkvm():
    url = "http://192.0.2.7:1"
    config.guardar_ajustes({**config.AJUSTES_POR_OMISION, "dispositivo": {"tipo": "jetkvm", "url": url,
                                                                        "clave_env": "JETKVM_CLAVE"}})
    aparato = JetKVM(url, "")

    async def no_conecta():
        raise OSError(f"Cannot connect to host 192.0.2.7:1 ({url})")
    aparato.conectar = no_conecta
    aparato.motivo = f"no conectado: 192.0.2.7 ({url})"
    with TestClient(app_mod.crear_app(aparato, hosts={"testserver"})) as c:
        t = TestClient(fuera.crear_app_fuera(c.app, movil.Puerta(Hub())), base_url=AQUI)
        t.cookies.set(movil.COOKIE, TESTIGO)
        c.app.state.puente.movil.poner(completo=True)
        en_casa, e = c.get("/api/estado"), t.get("/api/estado")
        assert "192.0.2.7" in en_casa.text and str(config.CODIGO) in en_casa.text
        assert "192.0.2.7" not in e.text and str(config.CODIGO) not in e.text
        assert "no responde" in e.json()["error_conexion"], "el motivo sí se dice"
        assert e.json()["claude_code"]["ruta"] is None
        assert "192.0.2.7" in c.get("/api/bitacora").text and "192.0.2.7" not in t.get("/api/bitacora").text
        assert "192.0.2.7" not in t.get("/panel").text
        assert "192.0.2.7" not in t.post("/api/reconectar", headers=ORIGEN).text


# ── los interruptores ───────────────────────────────────────────────────────
def test_cada_interruptor_conserva_el_otro_y_los_dos_sobreviven_al_reinicio(puerta):
    c, t, _ = puerta
    p = c.app.state.puente
    p.movil.poner(encendido=False, completo=False)
    r = c.post("/api/movil", json={"completo": True}, headers=PERSONA).json()
    assert (r["encendido"], r["completo"]) == (False, True)
    r = c.post("/api/movil", json={"encendido": True}, headers=PERSONA).json()
    assert (r["encendido"], r["completo"]) == (True, True)
    guardado = movil.Estado.cargar()
    assert (guardado.encendido, guardado.completo) == (True, True)
    assert c.post("/api/movil", json={"completo": True}).status_code == 403, "sin Origin no es la persona"
    for malo in ({}, {"completo": "si"}, {"encendido": True, "completo": 1}, []):
        assert c.post("/api/movil", json=malo, headers=PERSONA).status_code == 400, malo
    detalles = [e["detalle"] for e in c.get("/api/bitacora").json()]
    assert "usar el puente completo desde fuera: encendido" in detalles


@pytest.mark.parametrize("contenido", ['{"encendido": true}', '{"encendido": true, "completo": "true"}',
                                       '{"encendido": true, "completo": 1}'])
def test_un_movil_json_de_antes_o_raro_tiene_la_web_completa_apagada(contenido):
    movil.Estado.archivo().parent.mkdir(parents=True, exist_ok=True)
    movil.Estado.archivo().write_text(contenido)
    e = movil.Estado.cargar()
    assert (e.encendido, e.completo) == (True, False)


def test_encender_la_web_completa_desde_el_telefono_pide_la_terminal_y_apagarla_no(puerta):
    c, t, hub = puerta
    p = c.app.state.puente
    p.movil.poner(encendido=True, completo=False)
    r = t.post("/movil/interruptor", json={"completo": True}, headers=ORIGEN)
    assert r.status_code == 403 and "terminal remota" in r.json()["detail"] and not p.movil.completo
    assert t.post("/movil/interruptor", json={"completo": True}).status_code == 403
    hub.terminal = True
    r = t.post("/movil/interruptor", json={"completo": True}, headers=ORIGEN)
    assert r.status_code == 200 and r.json() == {"encendido": True, "completo": True}
    hub.terminal = False
    r = t.post("/movil/interruptor", json={"completo": False}, headers=ORIGEN)
    assert r.status_code == 200 and r.json() == {"encendido": True, "completo": False}


def test_queda_dicho_en_la_bitacora_una_vez_que_un_aparato_usa_el_puente(puerta):
    c, t, _ = puerta
    for _ in range(3):
        t.get("/api/estado")
    detalles = [e["detalle"] for e in c.get("/api/bitacora").json()]
    assert detalles.count("«Mi teléfono» usa el puente completo desde fuera") == 1
    assert c.get("/api/estado").json()["movil"]["vistos"][0]["nombre"] == "Mi teléfono"


def test_si_el_puerto_de_fuera_no_se_pudo_abrir_el_estado_lo_dice(monkeypatch):
    monkeypatch.setattr(movil, "escucha", False)
    monkeypatch.setattr(uvicorn.Server, "run", lambda servidor, sockets=None: [s.close() for s in sockets])
    with socket.socket() as ocupado:
        ocupado.bind(("127.0.0.1", 0))
        ocupado.listen()
        monkeypatch.setattr(movil, "PUERTO", ocupado.getsockname()[1])
        app_mod.servir()
        assert movil.Estado().publico()["escucha"] is False
    monkeypatch.setattr(movil, "PUERTO", puerto_libre())
    app_mod.servir()
    assert movil.Estado().publico()["escucha"] is True


# ── servido de verdad: los WebSocket, el directo y los cortes ───────────────
class Publicado:
    def __init__(self, hub, sim, principal, puerto):
        self.hub, self.sim, self.principal, self.puerto = hub, sim, principal, puerto
        self.host = f"{NOMBRE}:{puerto}"
        self.origen = f"https://{self.host}"

    @property
    def puente(self):
        return self.principal.state.puente

    def http(self, testigo=TESTIGO):
        return httpx.Client(base_url=f"http://127.0.0.1:{self.puerto}", trust_env=False,
                            headers={"Host": self.host, "Origin": self.origen, "Cookie": f"{movil.COOKIE}={testigo}"})

    def ws(self, ruta, testigo=TESTIGO, origen=None):
        """Un navegador del teléfono: el nombre de fuera, su cookie y su origen."""
        return connect(f"ws://{self.host}{ruta}", sock=socket.create_connection(("127.0.0.1", self.puerto)),
                       origin=origen or self.origen, additional_headers={"Cookie": f"{movil.COOKIE}={testigo}"},
                       proxy=None, close_timeout=1)

    def ws_de_casa(self, ruta):
        return connect(f"ws://127.0.0.1:{config.PUERTO}{ruta}", origin=f"http://127.0.0.1:{config.PUERTO}", proxy=None)


@pytest.fixture
def publicado(monkeypatch, tmp_path):
    hub = HubFalso(tmp_path / "reuniones")
    hub.aparatos = {TESTIGO: {"id": "a1", "nombre": "Mi teléfono"}, OTRO: {"id": "a2", "nombre": "La tablet"}}
    puerto_hub, puerto_fuera = puerto_libre(), puerto_libre()
    monkeypatch.setattr(movil, "PUERTO_HUB", puerto_hub)
    monkeypatch.setattr(movil, "PUERTO", puerto_fuera)
    monkeypatch.setattr(fuera, "REVISAR_S", 0.15)
    config.guardar_ajustes({**config.AJUSTES_POR_OMISION,
                            "perfil": {**config.PERFIL_POR_OMISION, "retardo_tecla_ms": 5}})
    sim = Simulador(lineas=muestras.procedimiento(20))
    principal = app_mod.crear_app(sim, hosts={f"127.0.0.1:{config.PUERTO}"})
    junta = movil.por_puerto(principal, fuera.crear_app_fuera(principal), puerto_fuera)
    servidor = uvicorn.Server(uvicorn.Config(junta, log_level="error", timeout_graceful_shutdown=2))
    hilo = threading.Thread(target=servidor.run, daemon=True,
                            kwargs={"sockets": [app_mod._escucha(config.PUERTO), app_mod._escucha(puerto_fuera)]})
    with en_marcha(hub, puerto_hub):
        hilo.start()
        esperar(lambda: servidor.started, 20)
        principal.state.puente.movil.poner(completo=True)
        try:
            yield Publicado(hub, sim, principal, puerto_fuera)
        finally:
            servidor.should_exit = True
            hilo.join(10)


def esperar(cumple, tope=5.0):
    fin = time.monotonic() + tope
    while not cumple():
        assert time.monotonic() < fin, "no pasó a tiempo"
        time.sleep(0.02)


def cierre(ws, tope=5.0) -> tuple[int, str]:
    """Lee hasta que lo cierran: con qué código y por qué."""
    fin = time.monotonic() + tope
    while time.monotonic() < fin:
        try:
            ws.recv(timeout=max(0.01, fin - time.monotonic()))
        except TimeoutError:
            break
        except ConnectionClosed as e:
            return e.rcvd.code, e.rcvd.reason
    raise AssertionError("no lo cerraron")


def tecla(codigo, abajo):
    return json.dumps({"t": "tecla", "codigo": codigo, "abajo": abajo})


def test_desde_fuera_se_teclea_en_el_mac(publicado):
    publicado.sim.editor.lineas, publicado.sim.editor.cursor = [""], (0, 0)
    with publicado.ws("/ws/mando") as ws:
        for c in (H, O):
            ws.send(tecla(c, True))
            ws.send(tecla(c, False))
        esperar(lambda: publicado.sim.editor.lineas == ["ho"])


@pytest.mark.parametrize("ruta", ["/ws/mando", "/ws/pantalla", "/ws/terminal"])
def test_a_otra_web_o_sin_aparato_no_se_le_abre_ningun_websocket(publicado, ruta):
    publicado.hub.terminal = True
    for origen in ("https://otra.web", f"http://{publicado.host}", "http://127.0.0.1:8794"):
        with pytest.raises(InvalidStatus):
            publicado.ws(ruta, origen=origen)
    with publicado.ws(ruta, testigo="x" * 43) as ws:  # la página de aquí: se le dice por qué
        codigo, motivo = cierre(ws)
        assert codigo == 4403 and "no está dado de alta" in motivo
    publicado.puente.movil.poner(completo=False)
    with publicado.ws(ruta) as ws:
        assert cierre(ws)[0] == 4403
    assert publicado.puente.mandos == 0


def test_la_terminal_pide_la_terminal_remota_y_cerrarla_corta_solo_la_terminal(publicado):
    with publicado.ws("/ws/terminal") as ws:
        codigo, motivo = cierre(ws)
        assert codigo == 4410 and "terminal remota" in motivo
    publicado.hub.terminal = True
    with publicado.ws("/ws/terminal") as term, publicado.ws("/ws/mando") as mando:
        term.send(b"echo si-$((40+2))\r")
        visto = b""
        while b"si-42" not in visto:
            visto += term.recv(timeout=10)
        publicado.hub.terminal = False
        assert cierre(term)[0] == 4410
        time.sleep(fuera.REVISAR_S * 3)
        publicado.sim.editor.lineas, publicado.sim.editor.cursor = [""], (0, 0)
        mando.send(tecla(H, True))
        esperar(lambda: publicado.sim.editor.lineas == ["h"])


class VideoSinFin:
    """Lo que `/ws/pantalla` espera de una suscripción, con una trama cada poco."""

    motivo = ""
    cerrada = False

    async def siguiente(self):
        import asyncio
        from types import SimpleNamespace

        await asyncio.sleep(0.02)
        return SimpleNamespace(clave=True, marca=1, datos=b"\0\0\0\1x", sps=b"s", codec="avc1.42e01f")

    def pedir_clave(self):
        pass

    def cerrar(self):
        self.cerrada = True


@contextlib.contextmanager
def todo_abierto(publicado):
    """Los tres WebSocket y el directo de un mismo aparato, con una tecla y un botón abajo."""
    publicado.hub.terminal = True
    video = VideoSinFin()
    publicado.sim.video_codificado = lambda: video
    with publicado.http() as cliente, cliente.stream("GET", "/api/pantalla.mjpg", timeout=10) as directo, \
            publicado.ws("/ws/pantalla") as pantalla, publicado.ws("/ws/terminal") as term, \
            publicado.ws("/ws/mando") as mando:
        trozos = directo.iter_raw()
        assert b"--fotograma" in next(trozos)
        assert "avc1" in pantalla.recv(timeout=5)
        term.recv(timeout=10)
        mando.send(tecla(H, True))
        mando.send(json.dumps({"t": "raton", "x": 500, "y": 400, "b": 1}))
        esperar(lambda: publicado.sim._pulsadas and publicado.sim._botones)
        yield trozos, pantalla, term, mando
        assert video.cerrada


def _todo_cortado(publicado, abierto, codigo):
    trozos, pantalla, term, mando = abierto
    for ws in (pantalla, term, mando):
        assert cierre(ws)[0] == codigo
    for _ in trozos:  # el directo acaba: sin el corte, esto no terminaría nunca
        pass
    esperar(lambda: publicado.puente.mandos == 0)
    assert not publicado.sim._pulsadas and publicado.sim._botones == 0


def test_quitar_el_aparato_en_el_hub_corta_todo_lo_suyo_y_suelta_las_teclas(publicado):
    with todo_abierto(publicado) as abierto, publicado.ws("/ws/pantalla", testigo=OTRO) as de_otro:
        del publicado.hub.aparatos[TESTIGO]
        _todo_cortado(publicado, abierto, 4403)
        for _ in range(5):
            de_otro.recv(timeout=2)  # el de otro aparato sigue


def test_apagar_el_interruptor_corta_todo_lo_de_fuera_y_lo_de_casa_sigue(publicado):
    with todo_abierto(publicado) as abierto, publicado.ws_de_casa("/ws/terminal") as de_casa:
        de_casa.recv(timeout=10)
        publicado.puente.movil.poner(completo=False)
        _todo_cortado(publicado, abierto, 4403)
        de_casa.send(b"echo sigo-$((1+1))\r")
        visto = b""
        while b"sigo-2" not in visto:
            visto += de_casa.recv(timeout=10)


def test_si_el_hub_no_contesta_lo_abierto_aguanta_su_margen_y_nada_nuevo_entra(publicado, monkeypatch):
    monkeypatch.setattr(fuera, "MARGEN_S", 1.0)
    with todo_abierto(publicado) as abierto:
        publicado.hub.caido = True
        corte = time.monotonic()
        time.sleep(fuera.REVISAR_S * 3)
        with publicado.http() as cliente:
            assert cliente.get("/api/estado").status_code == 503
        with publicado.ws("/ws/mando") as nuevo:
            assert cierre(nuevo)[0] == 1013
        assert publicado.puente.mandos == 1, "el que estaba abierto sigue"
        _todo_cortado(publicado, abierto, 1013)
        assert time.monotonic() - corte >= 0.8


def test_si_el_hub_vuelve_dentro_del_margen_no_se_corta_nada(publicado, monkeypatch):
    monkeypatch.setattr(fuera, "MARGEN_S", 1.0)
    with publicado.ws("/ws/mando"):
        for _ in range(3):
            publicado.hub.caido = True
            time.sleep(0.5)
            publicado.hub.caido = False
            time.sleep(fuera.REVISAR_S * 3)
        assert publicado.puente.mandos == 1


def test_con_nada_abierto_no_se_le_pregunta_nada_al_hub(publicado):
    with publicado.ws("/ws/mando"):
        time.sleep(fuera.REVISAR_S * 3)
    esperar(lambda: publicado.puente.mandos == 0)
    time.sleep(fuera.REVISAR_S * 3)
    antes = len(publicado.hub.peticiones)
    time.sleep(fuera.REVISAR_S * 4)
    assert len(publicado.hub.peticiones) == antes


def test_quitar_el_aparato_que_dio_el_control_se_lo_quita_a_claude(publicado):
    """Aunque ya no tenga nada abierto: dio el control y guardó el teléfono."""
    with publicado.http() as cliente:
        assert cliente.post("/api/control", json={"accion": "dar"}).status_code == 200
    time.sleep(fuera.REVISAR_S * 3)
    assert publicado.puente.control.modo == "claude"
    del publicado.hub.aparatos[TESTIGO]
    esperar(lambda: publicado.puente.control.modo == "libre")
    assert "ya no está dado de alta" in publicado.puente.control.motivo


def test_quitar_un_aparato_no_toca_el_control_que_dio_otro_o_la_persona_en_casa(publicado):
    with publicado.http() as cliente:
        cliente.post("/api/control", json={"accion": "dar"})
        r = httpx.post(f"http://127.0.0.1:{config.PUERTO}/api/control", json={"accion": "dar"}, trust_env=False,
                       headers={"Origin": f"http://127.0.0.1:{config.PUERTO}"})
        assert r.status_code == 200
        with publicado.ws("/ws/pantalla"):
            del publicado.hub.aparatos[TESTIGO]
            time.sleep(fuera.REVISAR_S * 4)
    assert publicado.puente.control.modo == "claude"


def test_cortar_a_mitad_de_un_pegado_largo_lo_para_y_no_deja_una_tecla_abajo(publicado):
    publicado.sim.editor.lineas, publicado.sim.editor.cursor = [""], (0, 0)
    with publicado.ws("/ws/mando") as ws:
        ws.send(json.dumps({"t": "pegar", "texto": "a" * 5000}))
        esperar(lambda: len(publicado.sim.editor.lineas[0]) > 5)
        del publicado.hub.aparatos[TESTIGO]
        assert cierre(ws)[0] == 4403
    hechas = len(publicado.sim.editor.lineas[0])
    time.sleep(0.3)
    assert len(publicado.sim.editor.lineas[0]) == hechas < 1000 and not publicado.sim._pulsadas


def test_la_ultima_pantalla_que_usa_el_mac_echa_a_la_otra_aunque_este_pegando(publicado):
    publicado.sim.editor.lineas, publicado.sim.editor.cursor = [""], (0, 0)
    with publicado.ws_de_casa("/ws/mando") as casa:
        casa.send(json.dumps({"t": "pegar", "texto": "a" * 5000}))
        esperar(lambda: len(publicado.sim.editor.lineas[0]) > 5)
        with publicado.ws("/ws/mando") as tel:
            tel.send(tecla(H, True))
            tel.send(tecla(H, False))
            assert "otra pantalla" in json.loads(casa.recv(timeout=5))["no"]
            esperar(lambda: "h" in publicado.sim.editor.lineas[0])
            time.sleep(0.2)
            texto = publicado.sim.editor.lineas[0]
            assert re.fullmatch("a+h", texto) and len(texto) < 1000, "nada de la otra tras lo de ésta"


def test_sin_cobertura_desde_fuera_se_suelta_aunque_no_llegara_ningun_latido(publicado, monkeypatch):
    monkeypatch.setattr(app_mod, "LATIDO_S", 0.4)
    with publicado.ws("/ws/mando") as ws:
        ws.send(tecla(H, True))
        esperar(lambda: publicado.sim._pulsadas)
        esperar(lambda: not publicado.sim._pulsadas, 2)
        assert publicado.puente.mandos == 1, "soltar no es cerrar"


# ── lo que encontró la revisión ─────────────────────────────────────────────
@pytest.mark.parametrize("ruta", ["/ws/mando", "/ws/pantalla"])
def test_un_aparato_recien_quitado_no_abre_nada_con_lo_que_se_recordaba_de_el(publicado, monkeypatch, ruta):
    monkeypatch.setattr(fuera, "REVISAR_S", 30.0)
    with publicado.http() as cliente:
        assert cliente.get("/api/estado").status_code == 200  # recordado 10 s
        del publicado.hub.aparatos[TESTIGO]
        with publicado.ws(ruta) as ws:
            assert cierre(ws)[0] == 4403
        publicado.hub.aparatos[TESTIGO] = {"id": "a1", "nombre": "Mi teléfono"}
        assert cliente.get("/api/estado").status_code == 200
        del publicado.hub.aparatos[TESTIGO]
        assert cliente.post("/api/control", json={"accion": "dar"}).status_code == 403
        assert publicado.puente.control.modo == "libre"


def test_el_directo_tampoco_se_abre_con_lo_recordado(publicado):
    with publicado.http() as cliente:
        assert cliente.get("/api/estado").status_code == 200
        del publicado.hub.aparatos[TESTIGO]
        assert cliente.get("/api/pantalla.mjpg").status_code == 403


def test_apagar_la_web_completa_le_quita_a_claude_el_control_que_se_dio_desde_fuera(publicado):
    with publicado.http() as cliente:
        assert cliente.post("/api/control", json={"accion": "dar"}).status_code == 200
    publicado.puente.movil.poner(completo=False)
    esperar(lambda: publicado.puente.control.modo == "libre")
    assert "se apagó" in publicado.puente.control.motivo


def test_con_el_hub_callado_claude_conserva_el_control_aunque_se_corte_lo_abierto(publicado, monkeypatch):
    """A propósito: que el hub se caiga no le corta un encargo a quien está de viaje."""
    monkeypatch.setattr(fuera, "MARGEN_S", 0.3)
    with publicado.http() as cliente, publicado.ws("/ws/mando") as ws:
        assert cliente.post("/api/control", json={"accion": "dar"}).status_code == 200
        publicado.hub.caido = True
        assert cierre(ws)[0] == 1013
        time.sleep(fuera.REVISAR_S * 3)
    assert publicado.puente.control.modo == "claude"


def test_a_quien_no_lee_se_le_corta_y_se_le_deja_de_vigilar(publicado, monkeypatch):
    """Un teléfono sin cobertura no lee: ni el cierre le llega, ni hay que seguir
    preguntando por él ni guardándole el sitio."""
    monkeypatch.setattr(fuera, "CIERRE_S", 0.5)

    class Gordo(VideoSinFin):
        async def siguiente(self):
            t = await super().siguiente()
            t.datos = b"x" * 400_000
            return t

    acabadas = []
    original = fuera.Fuera._larga

    async def larga(self, *a):
        try:
            return await original(self, *a)
        finally:
            acabadas.append(time.monotonic())

    monkeypatch.setattr(fuera.Fuera, "_larga", larga)
    publicado.sim.video_codificado = Gordo
    with socket.create_connection(("127.0.0.1", publicado.puerto)) as s:
        s.sendall((f"GET /ws/pantalla HTTP/1.1\r\nHost: {publicado.host}\r\nOrigin: {publicado.origen}\r\n"
                   f"Cookie: {movil.COOKIE}={TESTIGO}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                   "Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: MDEyMzQ1Njc4OWFiY2RlZg==\r\n\r\n").encode())
        time.sleep(1.5)  # la cola se llena
        del publicado.hub.aparatos[TESTIGO]
        esperar(lambda: acabadas, 6)
        antes = len(publicado.hub.peticiones)
        time.sleep(fuera.REVISAR_S * 5)
        assert len(publicado.hub.peticiones) == antes


def test_ningun_error_ni_dato_de_fuera_lleva_la_direccion_ni_las_carpetas(puerta, monkeypatch):
    c, t, _ = puerta
    p = c.app.state.puente
    p.ajustes = {**p.ajustes, "dispositivo": {**p.ajustes["dispositivo"], "url": "http://192.0.2.7"}}
    p.vigilante.error = "OSError: http://192.0.2.7 no contesta"
    c.post("/api/conversaciones", json={"nombre": "x"}, headers=PERSONA)
    assert c.get("/api/conversaciones").json()["lista"][0]["espacio"], "en casa, como siempre"
    assert "carpeta" in c.get("/api/vigilancia").json()["ocr"]

    async def falla(*a, **k):
        raise AparatoNoDisponible("el JetKVM no responde en http://192.0.2.7: revisa")
    for nombre in ("miniatura", "despertar", "leer_jiggler", "poner_jiggler", "foto", "apagar_sonido"):
        monkeypatch.setattr(p.dispositivo, nombre, falla, raising=False)
    monkeypatch.setattr(p.grabadora, "empezar", falla)
    p.movil.poner(encendido=True)
    t.headers["Sec-Fetch-Site"] = "same-origin"
    textos = {}
    for metodo, ruta, cuerpo, codigo in (
            ("GET", "/api/pantalla.jpg", None, 503), ("POST", "/api/despertar", {}, 503),
            ("POST", "/api/jiggler", {"encendido": True}, 503), ("POST", "/api/reunion/empezar", {}, 503),
            ("POST", "/api/vigilancia", {"insignia": [1, 1, 20, 20], "limpia": True}, 503),
            ("GET", "/movil/pantalla.jpg", None, 503), ("GET", "/api/conversaciones", None, 200),
            ("GET", "/api/vigilancia", None, 200), ("GET", "/api/diagnostico", None, 200),
            ("GET", "/ajustes", None, 200), ("GET", "/panel", None, 200), ("GET", "/claude", None, 200)):
        r = t.request(metodo, ruta, json=cuerpo, headers=ORIGEN if metodo == "POST" else {})
        assert r.status_code == codigo, (ruta, r.text[:300])
        textos[ruta] = r.text
    for ruta, texto in textos.items():
        for prohibido in ("192.0.2.7", str(config.hogar()), str(config.CODIGO), str(config.espacio()),
                          str(config.entorno()), "/home/", "/tmp/"):
            assert prohibido not in texto, (ruta, prohibido)
    assert "~/" not in textos["/api/diagnostico"]
    assert "no responde en" in textos["/api/despertar"], "el motivo sí se dice"
    assert "Comprobación" in textos["/api/diagnostico"] and "(una carpeta)" in textos["/api/diagnostico"]
    assert "192.0.2.7" in c.post("/api/despertar", json={}, headers=PERSONA).text, "en casa, entero"


def test_la_direccion_del_aparato_solo_se_pinta_con_la_terminal_y_una_vacia_no_la_borra(puerta):
    c, t, hub = puerta
    ajustes = config.leer_ajustes()
    ajustes["dispositivo"]["url"] = "http://192.0.2.7"
    config.guardar_ajustes(ajustes)
    c.app.state.puente.ajustes = config.leer_ajustes()
    assert "192.0.2.7" in c.get("/ajustes").text and "192.0.2.7" not in t.get("/ajustes").text
    hub.terminal = True
    # La página se abrió antes que la terminal: manda la dirección que nunca tuvo.
    r = t.post("/api/ajustes", json={"dispositivo": {"tipo": "simulador", "url": ""}}, headers=ORIGEN)
    assert r.status_code == 200 and config.leer_ajustes()["dispositivo"]["url"] == "http://192.0.2.7"
    assert "192.0.2.7" in t.get("/ajustes").text


def test_si_el_puerto_de_fuera_estaba_ocupado_se_abre_en_cuanto_queda_libre(monkeypatch):
    """Con `servir` de verdad: la web de casa no espera, y al pararlo se cierran los dos."""
    monkeypatch.setattr(app_mod, "REINTENTAR_S", 0.1)
    monkeypatch.setattr(movil, "escucha", False)
    monkeypatch.setattr(movil, "PUERTO", puerto_libre())
    monkeypatch.setattr(config, "HOSTS", {f"127.0.0.1:{config.PUERTO}"})
    servidores = []
    original = app_mod.Servidor.__init__
    monkeypatch.setattr(app_mod.Servidor, "__init__", lambda s, *a: (servidores.append(s), original(s, *a))[1])
    casa = f"http://127.0.0.1:{config.PUERTO}/api/estado"
    otro = app_mod._escucha(movil.PUERTO)
    hilo = threading.Thread(target=app_mod.servir, daemon=True)
    hilo.start()
    try:
        esperar(lambda: servidores and servidores[0].started, 20)
        time.sleep(0.4)
        assert httpx.get(casa, trust_env=False).json()["movil"]["escucha"] is False
        otro.close()
        esperar(lambda: httpx.get(casa, trust_env=False).json()["movil"]["escucha"])
        r = httpx.get(f"http://127.0.0.1:{movil.PUERTO}/api/estado", trust_env=False)
        assert r.status_code == 403 and "dado de alta" in r.json()["detail"], "con su puerta puesta"
    finally:
        otro.close()
        servidores[0].should_exit = True
        hilo.join(10)
    assert not hilo.is_alive()
    for puerto in (config.PUERTO, movil.PUERTO):
        with pytest.raises(OSError):
            socket.create_connection(("127.0.0.1", puerto), timeout=1)


def test_con_el_aparato_lento_el_corte_no_deja_nada_pulsado(publicado, monkeypatch):
    """🔴 Al cortado se le cancela pronto: si aún esperaba al aparato para soltar las
    teclas, el botón del ratón se quedaba abajo y el Mac, arrastrando."""
    monkeypatch.setattr(fuera, "GRACIA_S", 0.05)
    original = publicado.sim.informe_teclado

    async def lento(mods, teclas):
        if not teclas:
            await asyncio.sleep(0.3)
        await original(mods, teclas)

    monkeypatch.setattr(publicado.sim, "informe_teclado", lento)
    with publicado.ws("/ws/mando") as ws:
        ws.send(tecla(H, True))
        ws.send(json.dumps({"t": "raton", "x": 500, "y": 400, "b": 1}))
        esperar(lambda: publicado.sim._botones == 1 and publicado.sim._pulsadas)
        del publicado.hub.aparatos[TESTIGO]
        assert cierre(ws)[0] == 4403
    esperar(lambda: publicado.sim._botones == 0 and not publicado.sim._pulsadas)


# ── sin cobertura: lo que se queda parado llega de golpe ────────────────────
class Tunel:
    """La red del teléfono: se congela sin cerrar nada, y al volver suelta lo parado."""

    def __init__(self, puerto):
        self.destino, self.pasa = puerto, threading.Event()
        self.pasa.set()
        self.escucha = socket.create_server(("127.0.0.1", 0))
        self.puerto = self.escucha.getsockname()[1]
        self.enchufes = [self.escucha]
        threading.Thread(target=self._atender, daemon=True).start()

    def _atender(self):
        with contextlib.suppress(OSError):
            while True:
                aqui = self.escucha.accept()[0]
                alla = socket.create_connection(("127.0.0.1", self.destino))
                self.enchufes += [aqui, alla]
                for de, a in ((aqui, alla), (alla, aqui)):
                    threading.Thread(target=self._pasar, args=(de, a), daemon=True).start()

    def _pasar(self, de, a):
        with contextlib.suppress(OSError):
            while datos := de.recv(65536):
                self.pasa.wait()
                a.sendall(datos)
        with contextlib.suppress(OSError):
            a.shutdown(socket.SHUT_RDWR)

    def cerrar(self):
        self.pasa.set()
        for s in self.enchufes:
            with contextlib.suppress(OSError):
                s.shutdown(socket.SHUT_RDWR)
            s.close()


class Pagina:
    """La del teléfono: cada orden, con su `ms`."""

    def __init__(self, ws):
        self.ws, self.abierto, self.dicho = ws, time.monotonic(), []

    def manda(self, t, **orden):
        self.ws.send(json.dumps({"t": t, "ms": round((time.monotonic() - self.abierto) * 1000), **orden}))

    def pulsa(self, codigo):
        self.manda("tecla", codigo=codigo, abajo=True)
        self.manda("tecla", codigo=codigo, abajo=False)

    def eco(self, n, tope=3.0):
        """Espera su eco; lo demás que diga el puente queda en `dicho`."""
        self.manda("eco", n=n)
        fin = time.monotonic() + tope
        while (d := json.loads(self.ws.recv(timeout=max(0.01, fin - time.monotonic())))) != {"eco": n}:
            self.dicho.append(d)


@pytest.fixture
def sin_cobertura(publicado, monkeypatch):
    """La página ya usando el Mac por el túnel, y lo que le llega al Mac."""
    monkeypatch.setattr(app_mod, "ATRASO_S", 0.5)
    tunel = Tunel(publicado.puerto)
    llegado = []
    raton, teclado, girar = publicado.sim.raton, publicado.sim.informe_teclado, publicado.sim.girar

    async def con_raton(x, y, botones=0):
        llegado.append(("raton", botones))
        await raton(x, y, botones)

    async def con_teclado(mods, teclas):
        llegado.append(("teclado", mods, list(teclas)))
        await teclado(mods, teclas)

    async def con_girar(pasos):
        llegado.append(("rueda", pasos))
        await girar(pasos)

    for nombre, por in (("raton", con_raton), ("informe_teclado", con_teclado), ("girar", con_girar)):
        monkeypatch.setattr(publicado.sim, nombre, por)
    publicado.puerto = tunel.puerto
    try:
        with publicado.ws("/ws/mando") as ws:
            pagina = Pagina(ws)
            pagina.eco(0)
            yield tunel, pagina, llegado, publicado
    finally:
        tunel.cerrar()


def actuado(llegado):
    return [o for o in llegado if o[0] == "rueda" or (o[0] == "raton" and o[1]) or (o[0] == "teclado" and (o[1] or o[2]))]


CMD, C, BORRAR = 0xE3, 0x06, 0x2A


def test_lo_que_se_hizo_sin_cobertura_no_llega_de_golpe_al_volver(sin_cobertura):
    """🔴 Varios toques y «Borrar» mantenido durante 9 s llegaban juntos: 3 clics y
    23 borrados sobre una pantalla que ya era otra."""
    tunel, pagina, llegado, _ = sin_cobertura
    tunel.pasa.clear()
    for _ in range(3):
        pagina.manda("clic", x=700, y=400)
        pagina.pulsa(BORRAR)
        pagina.manda("combinacion", atajo="backspace")
        pagina.manda("raton", x=600, y=300, b=1)
        pagina.manda("raton", x=610, y=300, b=0)
        pagina.manda("rueda", pasos=3)
        pagina.manda("pegar", texto="hola")
    time.sleep(1)
    tunel.pasa.set()
    pagina.eco(1)
    pagina.manda("clic", x=10, y=20)  # lo de ahora sí
    esperar(lambda: ("raton", 1) in llegado)
    assert actuado(llegado) == [("raton", 1)]
    pagina.eco(2)
    # Los gestos y las teclas se dicen una vez; cada texto, siempre: la página lleva la
    # cuenta de los que aún espera, y a quien escribió le faltan letras (N1, C-0601 del hub).
    assert sorted(d["tipo"] for d in pagina.dicho) == ["clic"] + ["pegar"] * 3 + ["tecla"]
    assert all(d["atrasado"] is True for d in pagina.dicho)


def test_soltar_con_retraso_vale_siempre(sin_cobertura):
    tunel, pagina, llegado, publicado = sin_cobertura
    pagina.manda("tecla", codigo=H, abajo=True)
    pagina.manda("raton", x=600, y=300, b=1)
    esperar(lambda: publicado.sim._botones == 1 and publicado.sim._pulsadas)
    tunel.pasa.clear()
    pagina.manda("tecla", codigo=H, abajo=False)
    pagina.manda("raton", x=700, y=300, b=0)
    time.sleep(1)
    tunel.pasa.set()
    esperar(lambda: publicado.sim._botones == 0 and not publicado.sim._pulsadas, 0.8)
    assert publicado.sim.puntero == (700, 300), "lo soltó la orden atrasada, no el plazo"


def test_tirada_la_bajada_de_cmd_la_c_no_llega_suelta(sin_cobertura):
    tunel, pagina, llegado, _ = sin_cobertura
    tunel.pasa.clear()
    pagina.manda("tecla", codigo=CMD, abajo=True)
    time.sleep(1)
    tunel.pasa.set()
    pagina.eco(1)
    pagina.pulsa(C)
    pagina.manda("tecla", codigo=CMD, abajo=False)
    pagina.pulsa(H)
    esperar(lambda: ("teclado", 0, [H]) in llegado)
    assert actuado(llegado) == [("teclado", 0, [H])]


def test_un_arrastre_que_empezo_sin_cobertura_no_se_retoma_a_medias(sin_cobertura):
    tunel, pagina, llegado, publicado = sin_cobertura
    tunel.pasa.clear()
    pagina.manda("raton", x=100, y=100, b=1)
    time.sleep(1)
    tunel.pasa.set()
    pagina.eco(1)
    pagina.manda("raton", x=400, y=100, b=1)
    esperar(lambda: publicado.sim.puntero == (400, 100))
    assert not actuado(llegado)


def test_una_pagina_de_antes_sin_ms_no_pierde_nada(sin_cobertura):
    tunel, pagina, llegado, _ = sin_cobertura
    tunel.pasa.clear()
    pagina.ws.send(json.dumps({"t": "clic", "x": 5, "y": 5}))
    time.sleep(1)
    tunel.pasa.set()
    esperar(lambda: ("raton", 1) in llegado)


def test_el_eco_contesta_a_mitad_de_un_pegado_y_lo_de_detras_no_cuenta_como_atraso(sin_cobertura):
    """Esperar a que acabe el pegado no es la red: el Intro que va detrás vale."""
    _, pagina, llegado, publicado = sin_cobertura
    publicado.puente.ajustes["perfil"]["retardo_tecla_ms"] = 20
    publicado.sim.editor.lineas, publicado.sim.editor.cursor = [""], (0, 0)
    pagina.manda("pegar", texto="a" * 40)  # 1,6 s
    pagina.manda("combinacion", atajo="enter")
    time.sleep(0.2)
    antes = time.monotonic()
    pagina.eco(1)
    assert time.monotonic() - antes < 0.5 and pagina.dicho == []
    esperar(lambda: publicado.sim.editor.lineas == ["a" * 40, ""])


def test_el_eco_cuenta_como_senal_de_vida(sin_cobertura, monkeypatch):
    _, pagina, _, publicado = sin_cobertura
    monkeypatch.setattr(app_mod, "LATIDO_S", 0.5)
    pagina.manda("raton", x=100, y=100, b=1)
    esperar(lambda: publicado.sim._botones == 1)
    for n in range(8):
        pagina.eco(n + 1)
        time.sleep(0.15)
        assert publicado.sim._botones == 1
    esperar(lambda: publicado.sim._botones == 0, 1.5)


def test_un_pegado_se_para_si_se_corta_y_su_intro_no_llega(sin_cobertura):
    """Medio texto y un Intro detrás ejecutarían otra cosa."""
    _, pagina, llegado, publicado = sin_cobertura
    publicado.puente.ajustes["perfil"]["retardo_tecla_ms"] = 20
    publicado.sim.editor.lineas, publicado.sim.editor.cursor = [""], (0, 0)
    pagina.manda("pegar", texto="a" * 100)
    pagina.manda("combinacion", atajo="enter")
    esperar(lambda: len(actuado(llegado)) > 3)
    pagina.ws.close()
    esperar(lambda: publicado.puente.mandos == 0, 1.5)
    hasta_aqui = len(actuado(llegado))
    time.sleep(0.4)
    assert len(actuado(llegado)) == hasta_aqui < 100
    assert len(publicado.sim.editor.lineas) == 1 and not publicado.sim._pulsadas
