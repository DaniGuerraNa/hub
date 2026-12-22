"""Ver el Mac del Puente KVM desde el teléfono, del lado del hub (C-0512, decisión 472).

El puente no sabe de aparatos: su `/movil` le pregunta al hub, por una puerta
de lectura que sólo contesta en esta máquina. Lo que se protege: que conteste
sí sólo a un testigo de un aparato dado de alta y por un nombre de fuera de
acceso.yml; que desde fuera no sirva para probar testigos; que no deje salir
el testigo ni su hash; y que «Ver el Mac» sólo se ofrezca entrando por un
nombre de fuera y con el interruptor del puente encendido.
"""

from __future__ import annotations

import pytest
import yaml
from fastapi.testclient import TestClient

from hub import acceso, opcionales, puente, web
from test_acceso import FUERA, _dar_de_alta

CASA = TestClient(web.app)


@pytest.fixture
def alta():
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}), encoding="utf-8")
    fuera = TestClient(web.app, base_url=f"https://{FUERA}")
    testigo = _dar_de_alta(fuera, "Móvil de prueba")
    fuera.cookies.set(acceso.COOKIE, testigo)
    return fuera, testigo


def _preguntar(testigo, host, cliente=CASA, **cabeceras):
    return cliente.get("/api/acceso/aparato", headers={"X-Hub-Dispositivo": testigo, "X-Hub-Host": host,
                                                       **cabeceras})


def test_contesta_el_aparato_dado_de_alta_por_un_nombre_de_fuera(alta):
    _, testigo = alta
    r = _preguntar(testigo, f"{FUERA}:8797")
    assert r.status_code == 200
    assert r.json() == {"host": True, "terminal": False,
                        "aparato": {"id": r.json()["aparato"]["id"], "nombre": "Móvil de prueba"}}
    assert testigo not in r.text and acceso._hash(testigo) not in r.text


def test_no_a_un_testigo_que_no_es_ni_por_un_nombre_que_no_es_de_fuera(alta):
    _, testigo = alta
    assert _preguntar("otro", f"{FUERA}:8797").json() == {"host": True, "aparato": None}
    assert _preguntar(testigo, "127.0.0.1:8797").json() == {"host": False, "aparato": None}
    assert _preguntar(testigo, "localhost:8797").json() == {"host": False, "aparato": None}
    assert _preguntar(testigo, "otra.maquina.ts.net:8797").json() == {"host": False, "aparato": None}
    assert _preguntar(testigo, "").json() == {"host": False, "aparato": None}


def test_dice_si_la_terminal_remota_esta_abierta_y_solo_a_un_aparato_reconocido(alta):
    """La terminal del puente desde fuera la rige la del hub (522). A quien no
    se reconoce no se le dice ni eso: sin la clave, el puente la da por cerrada."""
    _, testigo = alta
    acceso.abrir_terminal_remota(True)
    try:
        assert _preguntar(testigo, f"{FUERA}:8797").json()["terminal"] is True
        assert "terminal" not in _preguntar("otro", f"{FUERA}:8797").json()
        assert "terminal" not in _preguntar(testigo, "127.0.0.1:8797").json()
    finally:
        acceso.abrir_terminal_remota(False)
    assert _preguntar(testigo, f"{FUERA}:8797").json()["terminal"] is False


def test_quitar_el_aparato_se_nota_en_la_pregunta_siguiente(alta):
    _, testigo = alta
    d = acceso.reconocer(testigo)
    assert acceso.revocar(str(d["id"]))
    assert _preguntar(testigo, f"{FUERA}:8797").json()["aparato"] is None


def test_desde_fuera_o_desde_un_navegador_no_contesta(alta):
    fuera, testigo = alta
    r = _preguntar(testigo, f"{FUERA}:8797", cliente=fuera)
    assert r.status_code == 403 and "aparato" not in r.text
    r = _preguntar(testigo, f"{FUERA}:8797", origin="http://127.0.0.1:8787")
    assert r.status_code == 403


@pytest.fixture
def encendido():
    opcionales.poner("puente-kvm", True)


@pytest.fixture(autouse=True)
def _terminal_cerrada():
    """El interruptor es estado global del proceso (163)."""
    acceso.abrir_terminal_remota(False)
    yield
    acceso.abrir_terminal_remota(False)


def _con_movil(monkeypatch, encendido_movil, **mas):
    monkeypatch.setattr(puente, "estado", lambda *a, **k: {
        "vivo": True, "aparato": "jetkvm", "conectado": True, "control": "libre", "motivo": None,
        "movil": {"encendido": encendido_movil, "puerto": 8797, **mas}})


ABRIR_ENTERO = f'href="https://{FUERA}:8797/"'
VER_EL_MAC = f'href="https://{FUERA}:8797/movil"'


def test_desde_fuera_se_abre_entero_solo_si_ella_lo_encendio(alta, encendido, monkeypatch):
    fuera, _ = alta
    _con_movil(monkeypatch, True, completo=True, escucha=True)
    html = fuera.get("/puente").text
    assert ABRIR_ENTERO in html and VER_EL_MAC in html
    assert html.count('class="boton cta"') == 1, "una sola acción principal"
    assert puente.direccion() not in html and "8794" not in html
    _con_movil(monkeypatch, True, completo=False, escucha=True)
    html = fuera.get("/puente").text
    assert ABRIR_ENTERO not in html and VER_EL_MAC in html
    assert html.count('class="boton cta"') == 1
    assert "«Usar el puente completo desde fuera»" in html


def test_un_puente_de_antes_ensena_el_mac_y_dice_que_hay_que_actualizarlo(alta, encendido, monkeypatch):
    fuera, _ = alta
    _con_movil(monkeypatch, True)
    html = fuera.get("/puente").text
    assert VER_EL_MAC in html and ABRIR_ENTERO not in html
    assert "hay que actualizarlo" in html and 'id="terminal-fuera"' not in html


def test_si_su_puerto_no_escucha_se_dice_y_no_se_dan_enlaces_a_nada(alta, encendido, monkeypatch):
    fuera, _ = alta
    _con_movil(monkeypatch, True, completo=True, escucha=False)
    html = fuera.get("/puente").text
    assert ABRIR_ENTERO not in html and VER_EL_MAC not in html
    assert "su puerto para otros aparatos no" in html and 'action="/acceso/terminal"' not in html
    assert "no escucha" in CASA.get("/puente").text


def test_la_terminal_se_abre_desde_la_pantalla_del_puente_y_se_vuelve_a_ella(alta, encendido, monkeypatch):
    fuera, _ = alta
    _con_movil(monkeypatch, True, completo=True, escucha=True)
    assert 'name="volver" value="/puente"' in fuera.get("/puente").text
    r = fuera.post("/acceso/terminal", data={"abrir": "1", "volver": "/puente"},
                   headers={"origin": f"https://{FUERA}"}, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/puente?aviso=")
    assert acceso.terminal_remota()
    html = fuera.get("/puente").text
    assert 'action="/acceso/terminal"' not in html and "está abierta" in html


@pytest.mark.parametrize("volver", [None, "/acceso", "https://otra.web/", "//otra.web", "/trabajo", "/puente/../x"])
def test_abrir_la_terminal_solo_vuelve_a_una_pantalla_de_la_lista(volver):
    datos = {"abrir": "1"} | ({"volver": volver} if volver else {})
    r = CASA.post("/acceso/terminal", data=datos, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/acceso"


def test_abrir_la_terminal_desde_otro_sitio_web_se_rechaza(alta):
    fuera, _ = alta
    r = fuera.post("/acceso/terminal", data={"abrir": "1", "volver": "/puente"},
                   headers={"origin": "https://otra.web"}, follow_redirects=False)
    assert r.status_code == 403 and not acceso.terminal_remota()


def test_desde_el_telefono_dado_de_alta_se_ofrece_ver_el_mac(alta, encendido, monkeypatch):
    fuera, _ = alta
    _con_movil(monkeypatch, True)
    html = fuera.get("/puente").text
    assert f'href="https://{FUERA}:8797/movil"' in html and "Ver el Mac</a>" in html
    # Apagado, el enlace sigue: la página del teléfono lo dice y lo enciende
    # (enmienda de la 472, 28-nov).
    _con_movil(monkeypatch, False)
    html = fuera.get("/puente").text
    assert f'href="https://{FUERA}:8797/movil"' in html and "está apagado" in html


def test_desde_la_pc_no_hay_enlace_sino_como_prepararlo(encendido, monkeypatch):
    _con_movil(monkeypatch, True)
    html = CASA.get("/puente").text
    assert "/movil\"" not in html
    assert 'name="nombre" value="puente-kvm-movil"' in html


def test_desde_la_pc_se_ve_que_se_puede_usar_entero_desde_otro_aparato(encendido, monkeypatch):
    _con_movil(monkeypatch, True, completo=False, escucha=True)
    html = CASA.get("/puente").text
    assert "Usarlo desde el teléfono u otro aparato" in html and "El puente completo" in html
    assert 'id="terminal-fuera"' not in html, "en casa la terminal no se abre: ya lo está"


@pytest.mark.parametrize("trae,pasa", [
    ({"completo": True, "escucha": False}, {"completo": True, "escucha": False}),
    ({"completo": False, "escucha": True}, {"completo": False, "escucha": True}),
    ({"completo": 1, "escucha": "si"}, {}),
    ({"completo": None}, {}),
    ({}, {}),
    ({"clave": "SECRETO", "hub": "x"}, {}),
])
def test_del_telefono_del_puente_solo_pasan_cuatro_claves_y_validadas(trae, pasa):
    """Lo que falta no se inventa: «no lo sabe hacer» no es «está apagado»."""
    movil = {"encendido": True, "puerto": 8797}
    assert puente._filtrar({"movil": {**movil, **trae}})["movil"] == {**movil, **pasa}


def test_del_estado_del_puente_el_movil_pasa_sin_quien_lo_miro():
    datos = {"dispositivo": {"tipo": "jetkvm", "conectado": True}, "control": {"modo": "libre"},
             "movil": {"encendido": True, "puerto": 8797, "vistos": [{"nombre": "SECRETO", "t": 1}]}}
    assert puente._filtrar(datos)["movil"] == {"encendido": True, "puerto": 8797}
    datos["movil"] = {"encendido": True, "puerto": "8797"}
    assert "movil" not in puente._filtrar(datos)


def test_el_encargo_del_telefono_publica_solo_su_puerto_y_nunca_la_web():
    from hub import componentes
    e = componentes.ENCARGOS["puente-kvm-movil"]
    assert "puente-kvm movil" in e and "tailscale serve --bg --https=<puerto> http://127.0.0.1:<puerto>" in e
    assert "Nunca publiques el puerto de la web del puente" in e and "funnel" in e
    assert componentes.PANTALLA["puente-kvm-movil"] == "/puente"
    # Publicar no es encender: el puente completo lo decide ella (522).
    assert "No enciendas nada por mí" in e and "«Usar el puente completo desde fuera»" in e
    assert "8794" not in e and "8797" not in e, "el puerto lo dice el puente"
