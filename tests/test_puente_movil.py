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
    assert r.json() == {"host": True, "aparato": {"id": r.json()["aparato"]["id"], "nombre": "Móvil de prueba"}}
    assert testigo not in r.text and acceso._hash(testigo) not in r.text


def test_no_a_un_testigo_que_no_es_ni_por_un_nombre_que_no_es_de_fuera(alta):
    _, testigo = alta
    assert _preguntar("otro", f"{FUERA}:8797").json() == {"host": True, "aparato": None}
    assert _preguntar(testigo, "127.0.0.1:8797").json() == {"host": False, "aparato": None}
    assert _preguntar(testigo, "localhost:8797").json() == {"host": False, "aparato": None}
    assert _preguntar(testigo, "otra.maquina.ts.net:8797").json() == {"host": False, "aparato": None}
    assert _preguntar(testigo, "").json() == {"host": False, "aparato": None}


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


def _con_movil(monkeypatch, encendido_movil):
    monkeypatch.setattr(puente, "estado", lambda *a, **k: {
        "vivo": True, "aparato": "jetkvm", "conectado": True, "control": "libre", "motivo": None,
        "movil": {"encendido": encendido_movil, "puerto": 8797}})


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
