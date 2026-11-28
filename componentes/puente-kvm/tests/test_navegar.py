"""El control «sólo navegar» y lo que se pide desde el teléfono (decisión 473 del hub).

Lo que se protege: que con este alcance no llegue al Mac ni un Enter, ni una
letra, ni un clic fuera del icono de Teams, aunque Claude lo pida por las
mismas rutas que usa siempre; que lo pedido desde el teléfono sólo empiece si
nadie usa el Mac y que al acabar el control vuelva a la persona; que la
lectura de la mañana no mueva una pantalla en uso; y que la agenda que apunta
Claude llegue al hub sin nada más.
"""

from __future__ import annotations

import asyncio
import time

import pytest
from fastapi.testclient import TestClient

from puente_kvm import hid, movil, navegar, pedidos
from puente_kvm.simulador import FRANJA_AVISOS, ICONO_TEAMS

from .ayuda import PERSONA, puente_simulado
from .test_movil import NOMBRE, TESTIGO, Hub


def esperar(condicion, tope: float = 10.0) -> None:
    fin = time.time() + tope
    while not condicion():
        assert time.time() < fin, "no llegó"
        time.sleep(0.05)


def _zonas(c):
    r = c.post("/api/vigilancia", headers=PERSONA, json={
        "insignia": list(ICONO_TEAMS), "franja": list(FRANJA_AVISOS), "activa": True})
    assert r.status_code == 200, r.text


def test_la_lista_de_teclas_no_tiene_enter_ni_letras_ni_espacio():
    nombres = {str(p) for p in navegar.PERMITIDAS}
    for prohibida in ("enter", "space", "tab", "a", "cmd+v", "cmd+enter", "cmd+s", "backspace", "delete"):
        with pytest.raises(navegar.FueraDeAlcance):
            navegar.comprobar_tecla(hid.combinacion(prohibida))
    assert "cmd+4" in nombres and "down" in nombres and "escape" in nombres


def test_navegando_el_motor_rechaza_texto_enter_y_clics_fuera_del_icono():
    with puente_simulado(lineas=20) as (c, sim):
        _zonas(c)
        p = c.app.state.puente
        p.control.dar_navegar(navegar.zonas_de(p.ajustes))
        antes = sim.pulsaciones
        for ruta, cuerpo in (("/api/teclear", {"texto": "hola"}), ("/api/atajo", {"atajo": "enter"}),
                             ("/api/atajo", {"atajo": "cmd+v"}),
                             ("/api/clic", {"x": 800, "y": 500}),
                             ("/api/clic", {"x": ICONO_TEAMS[0] + 5, "y": ICONO_TEAMS[1] + 5, "doble": True}),
                             ("/api/clic", {"x": ICONO_TEAMS[0] + 5, "y": ICONO_TEAMS[1] + 5, "boton": "derecho"})):
            r = c.post(ruta, json=cuerpo)
            assert r.status_code == 403 and "teléfono" in r.text, (ruta, cuerpo, r.text)
        assert sim.pulsaciones == antes and sim.editor.lineas == sim.editor.guardado
        # Lo de navegar, sí.
        assert c.post("/api/atajo", json={"atajo": "pagedown"}).status_code == 200
        assert c.post("/api/clic", json={"x": ICONO_TEAMS[0] + 10, "y": ICONO_TEAMS[1] + 10}).status_code == 200
        assert sim.teams_frente
        assert c.post("/api/atajo", json={"atajo": "cmd+4"}).status_code == 200
        assert sim.vista_teams == "calendario"
        # Con el control normal, el alcance vuelve a ser el de siempre.
        p.control.retomar()
        p.control.dar()
        assert p.control.alcance == "todo"


def test_sin_el_icono_marcado_no_hay_ningun_clic():
    with puente_simulado(lineas=20) as (c, sim):
        p = c.app.state.puente
        p.control.dar_navegar(navegar.zonas_de(p.ajustes))
        assert c.post("/api/clic", json={"x": ICONO_TEAMS[0] + 5, "y": ICONO_TEAMS[1] + 5}).status_code == 403


class Lanzar:
    """Un Claude de mentira: hace lo que se le diga con el puente y contesta."""

    def __init__(self, hacer=None, respuesta="Tienes un mensaje de Ana."):
        self.hacer, self.respuesta, self.vistos = hacer, respuesta, []

    async def __call__(self, puente, pedido):
        self.vistos.append((pedido.texto, puente.control.modo, puente.control.alcance))
        if self.hacer:
            await self.hacer(puente)
        return self.respuesta


@pytest.fixture
def telefono():
    with puente_simulado(lineas=20) as (c, sim):
        hub = Hub()
        # Con `with`: lo que se lanza desde una petición sigue vivo después, como en el servicio.
        with TestClient(movil.crear_app_movil(c.app, movil.Puerta(hub)), base_url=f"https://{NOMBRE}") as t:
            t.cookies.set(movil.COOKIE, TESTIGO)
            assert c.post("/api/movil", json={"encendido": True}, headers=PERSONA).status_code == 200
            yield c, t, sim


def _origen():
    return {"Origin": f"https://{NOMBRE}"}


def test_desde_el_telefono_claude_navega_y_al_acabar_el_mac_vuelve_a_la_persona(telefono):
    c, t, sim = telefono
    p = c.app.state.puente
    falso = Lanzar()
    p.pedidos.lanzar = falso
    r = t.post("/movil/pedir", json={"texto": "  entra a Teams y mira si tengo algo "}, headers=_origen())
    assert r.status_code == 200, r.text
    esperar(lambda: p.pedidos.en_marcha is None)
    assert falso.vistos == [("entra a Teams y mira si tengo algo", "claude", "navegar")]
    assert p.control.modo == "libre"
    ultimo = t.get("/movil/estado").json()["pedidos"]["ultimos"][0]
    assert ultimo["estado"] == "hecho" and ultimo["respuesta"] == "Tienes un mensaje de Ana."


def test_no_empieza_si_alguien_usa_el_mac_ni_sin_origin_ni_con_el_telefono_apagado(telefono):
    c, t, sim = telefono
    p = c.app.state.puente
    p.pedidos.lanzar = Lanzar()
    assert t.post("/movil/pedir", json={"texto": "mira"}).status_code == 403, "sin Origin, no"
    assert t.post("/movil/pedir", json={"texto": "mira"}, headers={"Origin": "https://otra.web"}).status_code == 403
    p.control.dar()
    r = t.post("/movil/pedir", json={"texto": "mira"}, headers=_origen())
    assert r.status_code == 409 and "se está usando" in r.json()["detail"]
    p.control.retomar()
    assert t.post("/movil/pedir", json={"texto": "x" * 501}, headers=_origen()).status_code == 409
    assert c.post("/api/movil", json={"encendido": False}, headers=PERSONA).status_code == 200
    assert t.post("/movil/pedir", json={"texto": "mira"}, headers=_origen()).status_code == 403


def test_parar_desde_el_telefono_corta_y_devuelve_el_mac(telefono):
    c, t, sim = telefono
    p = c.app.state.puente

    async def lento(puente):
        await asyncio.sleep(5)

    p.pedidos.lanzar = Lanzar(hacer=lento)
    assert t.post("/movil/pedir", json={"texto": "mira"}, headers=_origen()).status_code == 200
    esperar(lambda: p.control.modo == "claude")
    assert t.post("/movil/parar", headers=_origen()).status_code == 200
    assert p.control.modo == "libre"


def test_si_la_persona_pulsa_parar_se_queda_parado(telefono):
    c, t, sim = telefono
    p = c.app.state.puente

    async def y_parar(puente):
        puente.control.parar()

    p.pedidos.lanzar = Lanzar(hacer=y_parar)
    t.post("/movil/pedir", json={"texto": "mira"}, headers=_origen())
    esperar(lambda: p.pedidos.en_marcha is None)
    assert p.control.modo == "parado"


def test_la_de_la_manana_solo_con_la_pantalla_quieta_y_una_vez_al_dia():
    with puente_simulado(lineas=20) as (c, sim):
        _zonas(c)
        p = c.app.state.puente
        p.pedidos.lanzar = Lanzar()
        assert c.post("/api/vigilancia", headers=PERSONA, json={"agenda_manana": "08:30"}).status_code == 200
        assert c.post("/api/vigilancia", headers=PERSONA, json={"agenda_manana": "8.30"}).status_code == 400
        lunes = time.mktime((2026, 11, 30, 8, 45, 0, 0, 0, -1))
        p.vigilante.quieta_desde = time.time() - 10
        assert not asyncio.run(p.pedidos.quizas_manana(p, lunes)), "la pantalla se mueve: hay alguien"
        p.vigilante.quieta_desde = time.time() - 600
        assert not asyncio.run(p.pedidos.quizas_manana(p, lunes - 3600)), "antes de su hora, no"
        assert not asyncio.run(p.pedidos.quizas_manana(p, lunes + 3 * 3600)), "pasada la ventana, no"
        sabado = time.mktime((2026, 11, 28, 8, 45, 0, 0, 0, -1))
        assert not asyncio.run(p.pedidos.quizas_manana(p, sabado))

        async def dos():
            uno = await p.pedidos.quizas_manana(p, lunes)
            await asyncio.sleep(0.05)
            return uno, await p.pedidos.quizas_manana(p, lunes + 60)

        assert asyncio.run(dos()) == (True, False)


def test_la_agenda_que_apunta_claude_llega_en_las_novedades_y_nada_mas():
    with puente_simulado(lineas=20) as (c, sim):
        r = c.post("/api/agenda", json={"eventos": [
            {"titulo": "Daily del equipo", "inicio": "09:30", "fin": "09:45", "notas": "no debería salir"},
            {"titulo": "Revisión", "inicio": "25:00"}]})
        assert r.status_code == 400, "una hora que no es, se rechaza todo"
        r = c.post("/api/agenda", json={"eventos": [
            {"titulo": "Daily del equipo", "inicio": "09:30", "fin": "09:45", "notas": "no debería salir"},
            {"titulo": "Revisión con cliente", "inicio": "16:00"}]})
        assert r.status_code == 200, r.text
        assert c.post("/api/agenda", json={"eventos": []}, headers=PERSONA).status_code == 403, \
            "lo apunta Claude, no otra web"
        agenda = c.get("/api/novedades").json()["agenda"]
        assert agenda["fecha"] == time.strftime("%Y-%m-%d")
        assert agenda["eventos"] == [{"titulo": "Daily del equipo", "inicio": "09:30", "fin": "09:45"},
                                     {"titulo": "Revisión con cliente", "inicio": "16:00", "fin": None}]


def test_la_zona_del_icono_tiene_tamano_de_icono_y_una_mas_grande_no_da_clics():
    """El clic de «sólo navegar» cae en cualquier punto del icono marcado: una
    zona grande taparía «Enviar» o «Unirse» (revisor de C-0512)."""
    with puente_simulado(lineas=20) as (c, sim):
        r = c.post("/api/vigilancia", headers=PERSONA, json={"insignia": [100, 100, 800, 600]})
        assert r.status_code == 400 and "icono" in r.json()["detail"]
        assert c.post("/api/vigilancia", headers=PERSONA,
                      json={"insignia": [100, 900, navegar.ICONO_MAX, navegar.ICONO_MAX]}).status_code == 200
        # Y si un ajuste viejo o escrito a mano la trae grande, no se hace clic en ella.
        assert navegar.zonas_de({"vigilancia": {"insignia": [0, 0, 1920, 1080]}}) == []
        assert navegar.zonas_de({"vigilancia": {"insignia": list(ICONO_TEAMS)}}) == [ICONO_TEAMS]


def test_el_pedido_no_reescribe_los_ajustes_de_la_conversacion_de_la_persona(monkeypatch):
    from puente_kvm import config, terminal
    monkeypatch.setattr(terminal, "_ajustes_de_usuario", lambda: {})
    _, normal = terminal.ajustes_de_sesion(saltar=False)
    antes = normal.read_text()
    _, propio = terminal.ajustes_de_sesion(saltar=True, ruta=config.hogar() / "claude-telefono.json")
    assert propio != normal and normal.read_text() == antes
