"""La persona usa el Mac desde la pantalla del puente (/ws/mando).

Sin la web del JetKVM, que sólo admite una sesión y desconectaba el puente.
Se prueba contra el Mac simulado: lo que se pulsa llega como texto, nada
llega mientras Claude tiene el control, y lo tecleado no queda en ningún sitio.
"""

import asyncio
import json
import time

import pytest
from starlette.websockets import WebSocketDisconnect

from puente_kvm import app as modulo
from puente_kvm import config, hid

from .ayuda import PERSONA, puente_simulado

A, H, L, O = 0x04, 0x0B, 0x0F, 0x12
SHIFT_IZQ = 0xE1


@pytest.fixture
def entorno():
    with puente_simulado(lineas=3) as (c, sim):
        yield c, sim


def pulsar(ws, *codigos):
    for c in codigos:
        ws.send_text(json.dumps({"t": "tecla", "codigo": c, "abajo": True}))
        ws.send_text(json.dumps({"t": "tecla", "codigo": c, "abajo": False}))


def test_lo_que_teclea_la_persona_llega_al_mac_y_con_mayusculas(entorno):
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        pulsar(ws, H, O)
        ws.send_text(json.dumps({"t": "tecla", "codigo": SHIFT_IZQ, "abajo": True}))
        pulsar(ws, L)
        ws.send_text(json.dumps({"t": "tecla", "codigo": SHIFT_IZQ, "abajo": False}))
        pulsar(ws, A)
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.editor.lineas == ["hoLa"]


def test_otra_web_no_puede_usar_el_mac():
    with puente_simulado(lineas=3) as (c, _):
        with pytest.raises(WebSocketDisconnect):
            with c.websocket_connect("/ws/mando", headers={"Origin": "http://otra.web"}) as ws:
                ws.receive_text()


def test_usar_el_mac_con_el_control_de_claude_se_lo_quita_y_lo_tecleado_llega(entorno):
    """🔴 C-0484: quien pulsa «Usar el Mac desde aquí» quiere usarlo ya; antes
    tenía que buscar «Retomar» y todo lo que hacía se perdía con un aviso."""
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    c.post("/api/control", json={"accion": "dar"}, headers=PERSONA)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        assert "Le quitaste el control a Claude" in ws.receive_json()["aviso"]
        pulsar(ws, H, O)
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.editor.lineas == ["ho"]
    estado = c.get("/api/estado").json()["control"]
    assert estado["modo"] == "libre" and "usar el Mac desde aquí" in estado["motivo"]
    assert any(e["detalle"] == "la persona retoma el Mac al usarlo desde aquí" and e["quien"] == "persona"
               for e in c.app.state.puente.bitacora.ultimas())


def test_lo_que_claude_tenia_en_marcha_se_corta_en_su_siguiente_tecla(entorno):
    c, _ = entorno
    p = c.app.state.puente
    c.post("/api/control", json={"accion": "dar"}, headers=PERSONA)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.receive_json()
    from puente_kvm.control import SinControl
    with pytest.raises(SinControl):
        p.control.comprobar()


def test_con_una_tarea_acabando_lo_de_la_persona_espera_sin_cerrarse(entorno):
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    p = c.app.state.puente
    p.motor.tarea = "lectura de prueba"
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        pulsar(ws, H)
        assert "termina «lectura de prueba»" in ws.receive_json()["espera"]
        pulsar(ws, H)  # se avisa una vez, no en cada movimiento
        p.motor.tarea = None
        pulsar(ws, O)
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.editor.lineas == ["o"]


def test_si_claude_recibe_el_control_con_esto_abierto_no_llega_nada(entorno):
    c, sim = entorno
    antes = list(sim.editor.lineas)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        c.post("/api/control", json={"accion": "dar"}, headers=PERSONA)
        pulsar(ws, H)
        respuesta = ws.receive_json()
    assert "Le diste el control a Claude" in respuesta["no"]
    assert sim.editor.lineas == antes


def test_si_se_corta_con_una_tecla_abajo_se_suelta(entorno):
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "tecla", "codigo": H, "abajo": True}))
        ws.send_text(json.dumps({"t": "raton", "x": 500, "y": 400, "b": 1}))
    assert sim._pulsadas == set() and sim._botones == 0


def test_lo_tecleado_no_queda_en_la_bitacora_solo_cuanto_rato(entorno):
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        pulsar(ws, H, O, L, A)
        ws.send_text(json.dumps({"t": "pegar", "texto": "contrasena-secreta"}))
        assert ws.receive_json()["hecho"] == "pegar"
    bitacora = json.dumps(c.get("/api/bitacora").json(), ensure_ascii=False)
    assert "usó el Mac desde la pantalla" in bitacora
    assert "hola" not in bitacora and "secreta" not in bitacora


def test_pegar_teclea_con_la_distribucion_de_ajustes(entorno):
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "pegar", "texto": "SELECT [id] FROM t;"}))
        # Dice con qué teclado tecleó: el aviso de la pantalla no se fía de su selector.
        assert ws.receive_json() == {"hecho": "pegar", "teclado": "U.S."}
    assert sim.editor.lineas == ["SELECT [id] FROM t;"]


def test_solo_las_combinaciones_de_la_lista(entorno):
    c, sim = entorno
    antes = sim.informes
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "combinacion", "atajo": "cmd+q"}))  # cerrar la app: no
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.informes == antes


def test_el_raton_se_queda_dentro_de_la_pantalla(entorno):
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "raton", "x": 99999, "y": -5, "b": 0}))
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.puntero == (1919, 0)


def test_el_raton_por_proporcion_usa_el_tamano_real_del_mac(entorno):
    # La página manda en qué punto de la imagen está (0 a 1): no depende del
    # tamaño que apuntó al abrirse (C-0532).
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "raton", "fx": 0.5, "fy": 0.75, "x": 1, "y": 1, "b": 0}))
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.puntero == (960, 810)


def test_una_proporcion_fuera_de_la_imagen_se_queda_en_el_borde_y_una_rota_no_mueve(entorno):
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "raton", "fx": 1.7, "fy": -0.2, "b": 0}))
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.puntero == (1919, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "raton", "fx": "NaN", "fy": 0.5, "b": 0}))
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.puntero == (1919, 0)


def test_invertir_la_rueda_vale_para_claude_y_para_la_persona(entorno):
    c, sim = entorno
    sim.editor.lineas = [f"l{i}" for i in range(200)]
    perfil = {**config.PERFIL_POR_OMISION, "invertir_rueda": True}
    assert c.post("/api/ajustes", json={"perfil": perfil}, headers=PERSONA).status_code == 200
    sim.editor.arriba = 30
    c.post("/api/control", json={"accion": "dar"}, headers=PERSONA)
    assert c.post("/api/rueda", json={"pasos": 2, "x": 700, "y": 500}).status_code == 200
    assert sim.editor.arriba < 30  # «baja» con la rueda invertida: el simulador la ve subir
    c.post("/api/control", json={"accion": "retomar"}, headers=PERSONA)
    sim.editor.arriba = 30
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_text(json.dumps({"t": "rueda", "pasos": 2}))
        ws.send_text(json.dumps({"t": "soltar"}))
    assert sim.editor.arriba < 30


def test_dos_que_miran_a_la_vez_comparten_la_imagen_recien_hecha(entorno, monkeypatch):
    # Cada imagen del directo cuesta; dos pestañas no la hacen dos veces.
    monkeypatch.setattr(modulo, "INTERVALO_MANDO", 60)  # «a la vez», aunque la máquina vaya lenta
    c, sim = entorno
    llamadas = []
    original = sim.miniatura

    async def contar(ancho):
        llamadas.append(ancho)
        return await original(ancho)

    sim.miniatura = contar
    a = c.get("/api/pantalla.jpg?ancho=1280")
    b = c.get("/api/pantalla.jpg?ancho=1280")
    assert a.status_code == b.status_code == 200
    assert a.content == b.content and len(llamadas) == 1


# ── desde un teléfono: el plazo, un solo mando y el clic entero (C-0601 del hub) ──
def hasta(cumple, tope=3.0):
    fin = time.monotonic() + tope
    while not cumple():
        assert time.monotonic() < fin, "no pasó a tiempo"
        time.sleep(0.01)


@pytest.fixture
def plazo_corto(monkeypatch):
    monkeypatch.setattr(modulo, "LATIDO_S", 0.3)


def test_si_la_pagina_deja_de_latir_con_algo_pulsado_se_suelta_todo_sin_cerrar(entorno, plazo_corto):
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "tecla", "codigo": H, "abajo": True})
        ws.send_json({"t": "raton", "x": 500, "y": 400, "b": 1})
        for _ in range(6):  # latiendo, aguanta más que el plazo
            ws.send_json({"t": "latido"})
            time.sleep(0.1)
        assert sim._pulsadas and sim._botones == 1
        hasta(lambda: not sim._pulsadas and sim._botones == 0)
        pulsar(ws, O)  # sigue sirviendo
        hasta(lambda: any("o" in l for l in sim.editor.lineas))


def test_una_pagina_de_antes_que_no_late_puede_mantener_una_tecla_y_arrastrar(entorno, plazo_corto):
    """En casa puede seguir abierta la de antes de actualizar: no sabe de latidos."""
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "tecla", "codigo": H, "abajo": True})
        ws.send_json({"t": "raton", "x": 500, "y": 400, "b": 1})
        hasta(lambda: sim._pulsadas and sim._botones == 1)
        time.sleep(0.9)
        assert sim._pulsadas and sim._botones == 1


def test_un_arrastre_que_solto_el_plazo_no_se_retoma_a_mitad(entorno, plazo_corto):
    """Al volver la cobertura la página sigue diciendo «botón abajo»: apretarlo ahí
    sería un arrastre que nadie empezó en ese sitio."""
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "latido"})
        ws.send_json({"t": "raton", "x": 500, "y": 400, "b": 1})
        hasta(lambda: sim._botones == 1)
        hasta(lambda: sim._botones == 0)
        ws.send_json({"t": "raton", "x": 800, "y": 400, "b": 1})
        hasta(lambda: sim.puntero == (800, 400))
        assert sim._botones == 0
        ws.send_json({"t": "raton", "x": 800, "y": 401, "b": 0})
        ws.send_json({"t": "raton", "x": 800, "y": 402, "b": 1})
        hasta(lambda: sim._botones == 1)  # soltado y vuelto a apretar, sí


def test_el_segundo_que_usa_el_mac_echa_al_primero_que_antes_suelta_lo_suyo(entorno):
    c, sim = entorno
    informes = []
    original = sim.informe_teclado

    async def apuntar(mods, teclas):
        if not teclas:
            await asyncio.sleep(0.2)  # soltar tarda: el segundo tiene que esperarlo
        informes.append(list(teclas))
        await original(mods, teclas)

    sim.informe_teclado = apuntar
    with c.websocket_connect("/ws/mando", headers=PERSONA) as uno:
        uno.send_json({"t": "tecla", "codigo": H, "abajo": True})
        hasta(lambda: sim._pulsadas)
        with c.websocket_connect("/ws/mando", headers=PERSONA) as dos:
            dos.send_json({"t": "tecla", "codigo": O, "abajo": True})
            assert "otra pantalla" in uno.receive_json()["no"]
            with pytest.raises(WebSocketDisconnect):
                uno.receive_json()
            hasta(lambda: [O] in informes)
            assert informes == [[H], [], [O]]
            hasta(lambda: c.app.state.puente.mandos == 1)


def test_tres_que_lo_abren_seguidos_se_queda_el_ultimo(entorno):
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA), c.websocket_connect("/ws/mando", headers=PERSONA), \
            c.websocket_connect("/ws/mando", headers=PERSONA) as ultimo:
        pulsar(ultimo, H)
        hasta(lambda: sim.editor.lineas == ["h"])
        hasta(lambda: c.app.state.puente.mandos == 1)
    hasta(lambda: c.app.state.puente.mandos == 0)
    assert c.app.state.puente.mando is None


@pytest.mark.parametrize("orden, bajadas", [({"veces": 2}, [1, 1]), ({}, [1]), ({"b": 2}, [2]), ({"veces": 99}, [1] * 3),
                                            ({"veces": 0}, [1]), ({"b": 0}, []), ({"b": 8}, []), ({"veces": "x"}, [])])
def test_un_toque_del_telefono_es_un_clic_entero_en_el_servidor(entorno, orden, bajadas):
    c, sim = entorno
    vistos = []
    original = sim.raton

    async def apuntar(x, y, botones=0):
        vistos.append((x, y, botones))
        await original(x, y, botones)

    sim.raton = apuntar
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "clic", "x": 700, "y": 300, **orden})
        ws.send_json({"t": "clic", "fx": 0.5, "fy": 0.5, "b": 4})  # y por proporción, como el ratón
        hasta(lambda: vistos and vistos[-1] == (960, 540, 0) and any(b == 4 for *_, b in vistos))
    assert [b for x, _, b in vistos if b and x == 700] == bajadas
    assert sim._botones == 0


@pytest.mark.parametrize("atajo", sorted(modulo.COMBINACIONES_MANDO) + ["esc", "command+c"])
def test_cada_tecla_que_un_telefono_no_tiene_se_pulsa_y_se_suelta(entorno, atajo):
    c, sim = entorno
    informes = []

    async def apuntar(mods, teclas):
        informes.append((mods, list(teclas)))

    sim.informe_teclado = apuntar
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "combinacion", "atajo": atajo})
        hasta(lambda: len(informes) == 2)
    p = hid.combinacion(atajo)
    assert informes == [(p.modificadores, [p.tecla]), (0, [])]


@pytest.mark.parametrize("atajo", ["cmd+q", "cmd+w", "alt+x", "f5", "cmd+enter", "ctrl+enter", "", None, 7, ["tab"]])
def test_lo_que_cierra_o_ejecuta_no_esta_entre_esas_teclas(entorno, atajo):
    c, sim = entorno
    antes = sim.informes
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "combinacion", "atajo": atajo})
        ws.send_json({"t": "raton", "x": 7, "y": 7, "b": 0})
        hasta(lambda: sim.puntero == (7, 7))
    assert sim.informes == antes


def test_los_nombres_de_las_combinaciones_son_los_que_se_comparan():
    """Se comparan ya traducidos: uno escrito de otra forma en la lista no valdría nunca."""
    assert {str(hid.combinacion(a)) for a in modulo.COMBINACIONES_MANDO} == modulo.COMBINACIONES_MANDO


# ── lo que el servidor soltó y la página cree aún pulsado (revisión de C-0601) ──
CMD, LETRA_A, LETRA_C = 0xE3, 0x04, 0x06


def _tecla(ws, codigo, abajo):
    ws.send_json({"t": "tecla", "codigo": codigo, "abajo": abajo})


def _al_dia(ws, sim, x):
    """Espera a que el puente haya atendido todo lo mandado hasta aquí."""
    ws.send_json({"t": "raton", "x": x, "y": 7, "b": 0})
    hasta(lambda: sim.puntero == (x, 7))


def test_un_atajo_que_llega_sin_su_modificador_no_escribe_la_letra(entorno, plazo_corto):
    """🔴 ⌘A, la red se atasca, el plazo suelta ⌘ y la C de ⌘C llega de golpe con lo
    demás: escrita como «c», sustituía todo lo seleccionado."""
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = ["importante"], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        _tecla(ws, CMD, True)
        ws.send_json({"t": "latido"})
        pulsar(ws, LETRA_A)
        time.sleep(0.6)
        ws.send_json({"t": "latido"})
        pulsar(ws, LETRA_C, H)
        _tecla(ws, CMD, False)
        _al_dia(ws, sim, 7)
        assert sim.editor.lineas == ["importante"]
        assert "vuelve a pulsarla" in ws.receive_json()["espera"]
        pulsar(ws, O)  # soltada ya por la página, lo siguiente es lo que parece
        hasta(lambda: sim.editor.lineas == ["o"])


def test_volver_a_pulsar_el_modificador_basta_para_seguir(entorno, plazo_corto):
    c, sim = entorno
    vistos = []

    async def apuntar(mods, teclas):
        vistos.append((mods, list(teclas)))

    sim.informe_teclado = apuntar
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "latido"})
        _tecla(ws, CMD, True)
        hasta(lambda: vistos[-1:] == [(0, [])])
        _tecla(ws, LETRA_C, True)
        _al_dia(ws, sim, 7)
        assert (0, [LETRA_C]) not in vistos
        _tecla(ws, CMD, True)
        _tecla(ws, LETRA_C, True)
        hasta(lambda: vistos[-1] == (hid.GUI, [LETRA_C]) or vistos[-2:-1] == [(hid.GUI, [LETRA_C])])


def test_con_dos_modificadores_hay_que_soltar_los_dos(entorno, plazo_corto):
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "latido"})
        _tecla(ws, CMD, True)
        _tecla(ws, SHIFT_IZQ, True)
        time.sleep(0.6)
        _tecla(ws, CMD, False)
        pulsar(ws, H)
        _al_dia(ws, sim, 7)
        assert sim.editor.lineas == [""]
        _tecla(ws, SHIFT_IZQ, False)
        pulsar(ws, O)
        hasta(lambda: sim.editor.lineas == ["o"])


def test_un_modificador_pulsado_mientras_claude_acababa_tampoco_deja_la_letra_suelta(entorno):
    """El mismo daño por otro camino: ⌘ bajó cuando nada llegaba al Mac."""
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = ["importante"], (0, 0)
    p = c.app.state.puente
    p.motor.tarea = "lectura de prueba"
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        _tecla(ws, CMD, True)
        ws.send_json({"t": "raton", "x": 500, "y": 400, "b": 1})
        assert "espera" in ws.receive_json()
        hasta(lambda: p.mandos == 1)
        time.sleep(0.1)
        p.motor.tarea = None
        pulsar(ws, LETRA_C)
        ws.send_json({"t": "raton", "x": 600, "y": 400, "b": 1})
        hasta(lambda: sim.puntero == (600, 400))
        assert sim._botones == 0, "ni un arrastre que empezó cuando nada llegaba"
        assert sim.editor.lineas == ["importante"]


def test_dar_el_control_a_claude_suelta_tambien_el_raton(entorno):
    """Con el botón abajo, el primer movimiento de Claude sería un arrastre."""
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        _tecla(ws, H, True)
        ws.send_json({"t": "raton", "x": 500, "y": 400, "b": 1})
        hasta(lambda: sim._botones == 1)
        assert c.post("/api/control", json={"accion": "dar"}, headers=PERSONA).status_code == 200
        assert sim._botones == 0 and not sim._pulsadas and sim.puntero == (500, 400)


def test_al_soltar_cmd_no_queda_abajo_la_letra_del_atajo(entorno):
    """El navegador de un Mac no avisa de que se soltó la C de ⌘C: abajo y ya sin
    ⌘, el Mac la repetiría como «c»."""
    c, sim = entorno
    vistos = []

    async def apuntar(mods, teclas):
        vistos.append((mods, list(teclas)))

    sim.informe_teclado = apuntar
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        _tecla(ws, CMD, True)
        _tecla(ws, LETRA_C, True)
        _tecla(ws, CMD, False)
        _al_dia(ws, sim, 7)
        assert vistos[-2:] == [(hid.GUI, [LETRA_C]), (0, [])]


# ── lo que se tira se dice con su nombre, y un toque no espera a un pegado ──────

def _a_su_hora(ws, ms, **orden):
    """Una orden que salió a los `ms` de abrirse la página; con el primer eco a los 10 s,
    lo que lleve menos llega con ese atraso."""
    ws.send_json({**orden, "ms": ms})


def _dicho_hasta(ws, n, **mas):
    """Lo que el puente dijo antes de contestar a este eco: así, si calla, no se espera sin fin."""
    ws.send_json({"t": "eco", "n": n, **mas})
    dicho = []
    while (d := ws.receive_json()) != {"eco": n}:
        dicho.append(d)
    return dicho


def test_lo_atrasado_dice_que_era_y_cada_texto_se_dice(entorno):
    """Tras un parón, quien escribía tiene que saber que le faltan letras, aunque lo
    primero que se tirara fuese un toque."""
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        assert _dicho_hasta(ws, 1, ms=10_000) == []
        _a_su_hora(ws, 8_000, t="clic", x=700, y=400)
        _a_su_hora(ws, 8_000, t="rueda", pasos=2)
        _a_su_hora(ws, 8_100, t="pegar", texto="a")
        _a_su_hora(ws, 8_200, t="pegar", texto="b")
        _a_su_hora(ws, 8_300, t="combinacion", atajo="backspace")
        _a_su_hora(ws, 10_000, t="pegar", texto="c")
        hasta(lambda: sim.editor.lineas == ["c"])
        time.sleep(0.2)
        dicho = _dicho_hasta(ws, 2, ms=10_000)
    assert dicho[:4] == [{"atrasado": True, "tipo": t} for t in ("clic", "pegar", "pegar", "combinacion")]
    assert [d["hecho"] for d in dicho[4:]] == ["pegar"]


def test_un_toque_durante_un_pegado_largo_se_tira_y_lo_tecleado_detras_espera(entorno):
    """🔴 El clic caía cuando acababa el pegado, 10 s después, sobre lo que hubiera."""
    c, sim = entorno
    sim.editor.lineas, sim.editor.cursor = [""], (0, 0)
    bajados, girado = [], []
    raton, girar = sim.raton, sim.girar

    async def con_raton(x, y, botones=0):
        bajados.append(botones)
        await raton(x, y, botones)

    async def con_girar(pasos):
        girado.append(pasos)
        await girar(pasos)

    sim.raton, sim.girar = con_raton, con_girar
    c.app.state.puente.ajustes["perfil"]["retardo_tecla_ms"] = 12  # como viene: 100 letras, 2,4 s
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "pegar", "texto": "x" * 100})
        hasta(lambda: len(sim.editor.lineas[0]) > 3)
        ws.send_json({"t": "clic", "x": 700, "y": 400})
        ws.send_json({"t": "rueda", "pasos": 3})
        ws.send_json({"t": "raton", "x": 600, "y": 300, "b": 1})
        ws.send_json({"t": "combinacion", "atajo": "enter"})
        assert _dicho_hasta(ws, 1) == [{"espera": "Espera: aún se está escribiendo", "tecleando": True}]
        assert len(sim.editor.lineas[0]) < 90, "se dice en el acto, no al acabar"
        assert ws.receive_json()["hecho"] == "pegar"
        # El arrastre que se tiró no se retoma donde vaya el puntero al acabar.
        ws.send_json({"t": "raton", "x": 800, "y": 300, "b": 1})
        ws.send_json({"t": "raton", "x": 810, "y": 300, "b": 0})
        hasta(lambda: sim.puntero == (810, 300))
        assert not any(bajados) and girado == [], (bajados, girado)
        assert sim.editor.lineas[:2] == ["x" * 100, ""]
        ws.send_json({"t": "clic", "x": 700, "y": 400})
        hasta(lambda: any(bajados))


def test_tocar_nada_mas_escribir_una_palabra_sigue_siendo_un_clic(entorno):
    """Escribir y tocar «Enviar»: a lo escrito le quedan milésimas, y no se pierde el toque."""
    c, sim = entorno
    with c.websocket_connect("/ws/mando", headers=PERSONA) as ws:
        ws.send_json({"t": "pegar", "texto": "hola"})
        ws.send_json({"t": "clic", "x": 700, "y": 400})
        hasta(lambda: sim.puntero == (700, 400))
        assert ws.receive_json()["hecho"] == "pegar"
