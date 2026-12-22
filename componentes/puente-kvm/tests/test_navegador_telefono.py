"""La web del puente entera, desde un teléfono (C-0601 del hub), en un Chromium de verdad.

Con la pantalla táctil de Android emulada y los dedos por CDP
(`Input.dispatchTouchEvent`): son toques del navegador, con sus gestos, no eventos
inventados en la página. Lo que hace cada gesto se mira en lo que la página manda
por sus WebSocket y, donde se puede, en lo que le pasa al Mac simulado.

El teclado en pantalla no existe en Chromium: se imita lo que hace (texto en
composición por CDP, `Input.imeSetComposition`; el alto que tapa, cambiando
`visualViewport`). Con `PUENTE_CAPTURAS=<carpeta>` deja allí las pantallas.
"""

import ast
import contextlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from puente_kvm import config, muestras
from puente_kvm.simulador import Simulador

from .red_cortada import con_red
from .test_navegador import con_claude_falso, en_marcha, esperar_conversacion, navegador, pagina  # noqa: F401

pytest.importorskip("playwright.sync_api")

TELEFONOS = [(412, 915), (360, 740)]
# Lo que la página manda por cada WebSocket: [ruta, texto o bytes].
APUNTAR = """
(() => {
  const W = window.WebSocket;
  window.__enviado = []; window.__abiertos = [];
  window.WebSocket = function (url, p) {
    const cual = url.split('/').pop();
    window.__abiertos.push(cual);
    // Una terminal cerrada con motivo: se acepta y se cierra con su código, como el servidor de fuera.
    if (cual === 'terminal' && window.__cierre) {
      const falso = { readyState: 0, send() {}, close() {} };
      setTimeout(() => { falso.readyState = 1; falso.onopen({}); falso.readyState = 3; falso.onclose({ code: window.__cierre, reason: '' }); }, 20);
      return falso;
    }
    const w = new W(url, p), send = w.send.bind(w);
    w.send = (d) => {
      if (window.__mudo) return;
      window.__enviado.push([cual, typeof d === 'string' ? d : new TextDecoder().decode(d)]);
      return send(d);
    };
    return w;
  };
  window.WebSocket.prototype = W.prototype;
  for (const k of ['CONNECTING', 'OPEN', 'CLOSING', 'CLOSED']) window.WebSocket[k] = W[k];
  try { if (!localStorage.getItem('sin-tocar')) localStorage.setItem('puente-gestos-vistos', 'si'); } catch (e) {}
})();
"""


class Dedos:
    """Los dedos en la pantalla, por CDP."""

    def __init__(self, p):
        self.p, self.cdp = p, p.context.new_cdp_session(p)

    def _manda(self, tipo, *puntos):
        self.cdp.send("Input.dispatchTouchEvent", {
            "type": tipo, "touchPoints": [{"x": x, "y": y, "id": i} for i, (x, y) in enumerate(puntos)]})

    def poner(self, *puntos):
        self._manda("touchStart", *puntos)

    def mover(self, *puntos):
        self._manda("touchMove", *puntos)

    def levantar(self):
        self._manda("touchEnd")

    def cancelar(self):
        self._manda("touchCancel")

    def tocar(self, x, y):
        self.poner((x, y))
        self.p.wait_for_timeout(40)
        self.levantar()

    def deslizar(self, desde, hasta, pasos=12, antes=0):
        self.poner(desde)
        self.p.wait_for_timeout(antes)
        self.recorrer(desde, hasta, pasos)
        self.levantar()

    def recorrer(self, desde, hasta, pasos=12):
        for i in range(1, pasos + 1):
            self.mover(tuple(a + (b - a) * i / pasos for a, b in zip(desde, hasta)))
            self.p.wait_for_timeout(16)

    def dos(self, desde, hasta, pasos=12):
        self.poner(*desde)
        for i in range(1, pasos + 1):
            self.mover(*[tuple(a + (b - a) * i / pasos for a, b in zip(d, h)) for d, h in zip(desde, hasta)])
            self.p.wait_for_timeout(16)
        self.levantar()


@contextlib.contextmanager
def telefono(nav, base, ancho=412, alto=915, ruta="/", **mas):
    contexto = nav.new_context(viewport={"width": ancho, "height": alto}, device_scale_factor=2, is_mobile=True,
                               has_touch=True, permissions=["clipboard-read", "clipboard-write"], **mas)
    contexto.add_init_script(APUNTAR)
    p = contexto.new_page()
    p.errores = []
    p.on("pageerror", lambda e: p.errores.append(str(e)))
    p.goto(base + ruta)
    p.dedos = Dedos(p)
    try:
        yield p
        assert p.errores == []
    finally:
        contexto.close()


def captura(p, nombre):
    if os.environ.get("PUENTE_CAPTURAS"):
        p.screenshot(path=os.path.join(os.environ["PUENTE_CAPTURAS"], nombre + ".png"))


def mandado(marco, cual="mando"):
    """Lo mandado por ese WebSocket, sin los ecos (salen siempre, cada medio segundo)."""
    ordenes = [json.loads(d) for c, d in marco.evaluate("window.__enviado") if c == cual]
    return [o for o in ordenes if o.get("t") != "eco"]


def olvidar(marco):
    marco.evaluate("window.__enviado.length = 0")


def tecleado(p):
    """Lo que la terminal mandó de texto (los tamaños van en JSON)."""
    return "".join(d for c, d in p.evaluate("window.__enviado") if c == "terminal" and not d.startswith('{"filas"'))


def tamanos(p):
    return [json.loads(d) for c, d in p.evaluate("window.__enviado") if c == "terminal" and d.startswith('{"filas"')]


def usar_el_mac(p):
    """«Usar el Mac desde aquí» en el marco: devuelve el marco y dónde quedó la imagen, en la ventana."""
    p.frame_locator("#marco").locator("#mando-usar").wait_for()
    m = p.frame(name="marco")
    m.tap("#mando-usar")
    m.wait_for_selector("#tarjeta-pantalla.ampliada #pantalla.usando")
    p.wait_for_timeout(350)
    olvidar(m)
    return m, m.locator("#directo").bounding_box()


def en_el_mac(img, x, y):
    """Dónde se ve en la ventana el píxel (x, y) del Mac."""
    return img["x"] + x / 1920 * img["width"], img["y"] + y / 1080 * img["height"]


def cerca(orden, x, y, margen=8):
    return abs(orden["x"] - x) <= margen and abs(orden["y"] - y) <= margen


# ── las pestañas ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("ancho,alto", TELEFONOS)
def test_en_el_telefono_hay_una_pestana_para_el_mac_y_otra_para_claude(navegador, con_claude_falso, ancho, alto):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base, ancho, alto) as p:
            p.wait_for_timeout(700)
            assert p.locator("#marco").is_visible() and not p.locator("#dock").is_visible()
            # La terminal no se conecta hasta que se abre su pestaña.
            assert "terminal" not in p.evaluate("window.__abiertos")
            captura(p, f"telefono-mac-{ancho}")
            p.tap("#pestana-claude")
            esperar_conversacion(p)
            assert p.locator("#dock").is_visible() and not p.locator("#marco").is_visible()
            caja = p.locator("#dock").bounding_box()
            assert caja["width"] == ancho and abs(caja["y"] + caja["height"] - alto) <= 1
            p.wait_for_function("document.querySelector('#placa-terminal').textContent === 'conectada'")
            p.wait_for_timeout(400)
            assert tamanos(p) and tamanos(p)[-1]["columnas"] < 60
            captura(p, f"telefono-claude-{ancho}")
            # Escondida, no dice tamaño: tmux encogería también la terminal de la PC.
            p.tap("#pestana-mac")
            olvidar(p)
            p.set_viewport_size({"width": ancho, "height": alto - 60})
            p.wait_for_timeout(600)
            assert tamanos(p) == []
            p.set_viewport_size({"width": ancho, "height": alto})
            # Se recuerda la última.
            p.tap("#pestana-claude")
            p.reload()
            esperar_conversacion(p)
            assert p.locator("#dock").is_visible()
            # «Ajustes» se abre en el marco: lleva a su pestaña.
            p.tap("#pestana-mac")
            p.tap("[data-nav='/ajustes']")
            p.frame_locator("#marco").locator("#ajustes").wait_for()
            assert p.locator("#marco").is_visible()


def test_en_ancho_y_con_raton_no_cambia_nada(pagina, con_claude_falso):  # noqa: F811
    pagina.add_init_script(APUNTAR)
    with en_marcha(Simulador(lineas=[""])) as base:
        pagina.goto(base + "/")
        esperar_conversacion(pagina)
        assert pagina.locator("#marco").is_visible() and pagina.locator("#dock").is_visible()
        for escondido in (".pestanas", "#escribir", "#terminal-teclas", "#terminal-final", ".solo-estrecho"):
            assert not pagina.locator(escondido).first.is_visible(), escondido
        assert pagina.evaluate("document.documentElement.className") == ""
        assert pagina.evaluate("document.activeElement.className") == "xterm-helper-textarea"
        m = pagina.frame(name="marco")
        m.click("#mando-usar")
        assert not m.locator("#mando-teclas").is_visible() and not m.locator("#mando-abrir-teclado").is_visible()
        assert m.locator("#mando-ctrl").is_visible() and m.locator("[data-mando-atajo='cmd+tab']").is_visible()
        assert "ampliada" not in m.locator("#tarjeta-pantalla").get_attribute("class")
        captura(pagina, "ancho-1280")
    assert pagina.errores == []


def test_en_una_tablet_caben_las_dos_partes_y_estan_las_teclas(navegador, con_claude_falso):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base, 1280, 800) as p:
            esperar_conversacion(p)
            assert p.locator("#marco").is_visible() and p.locator("#dock").is_visible()
            assert not p.locator(".pestanas").is_visible() and p.locator("#escribir").is_visible()
            m = p.frame(name="marco")
            m.tap("#mando-usar")
            m.wait_for_selector("#mando-teclas:not([hidden])")
            assert "ampliada" not in m.locator("#tarjeta-pantalla").get_attribute("class")
            captura(p, "tablet-1280")


# ── la terminal con el dedo ─────────────────────────────────────────────────

def tmux(*orden):
    return subprocess.run(["tmux", "-L", os.environ["PUENTE_TMUX_SOCKET"], *orden], capture_output=True, text=True).stdout


def en_la_terminal(p):
    p.tap("#pestana-claude")
    p.wait_for_function("document.querySelector('#placa-terminal').textContent === 'conectada'")
    p.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('$')")
    p.wait_for_timeout(500)
    olvidar(p)  # lo que la terminal contesta sola al abrirse (qué terminal es, sus colores)


def test_lo_que_se_escribe_en_el_cuadro_llega_entero_y_de_una_vez(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base) as p:
            en_la_terminal(p)
            p.tap("#escribir-texto")
            # Como escribe Android: componiendo, corrigiendo y volviendo a componer.
            cdp = p.dedos.cdp
            for texto in ("e", "ec", "ech", "echo"):
                cdp.send("Input.imeSetComposition", {"text": texto, "selectionStart": len(texto), "selectionEnd": len(texto)})
            cdp.send("Input.insertText", {"text": "echo «mañana» listo"})
            assert tecleado(p) == ""  # nada sale hasta «Enviar»
            p.tap("#escribir-enviar")
            p.wait_for_function("document.querySelector('.xterm-rows').textContent.split('«mañana» listo').length > 2")
            assert tecleado(p).count("echo") == 1
            p.wait_for_function("document.querySelector('#escribir-texto').value === ''")  # al saber que llegó
            assert p.evaluate("document.activeElement.id") == "escribir-texto"  # el teclado sigue abierto
            # Un número suelto contesta a un menú: sin Enter detrás, que aceptaría lo siguiente a ciegas.
            olvidar(p)
            p.fill("#escribir-texto", "2")
            p.tap("#escribir-enviar")
            p.wait_for_timeout(400)
            assert tecleado(p) == "2"


def test_las_teclas_de_la_barra_mandan_lo_suyo_sin_cerrar_el_teclado(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base) as p:
            en_la_terminal(p)
            p.tap("#escribir-texto")
            olvidar(p)
            for nombre in ("Esc", "Tab", "Mayúsculas y Tab", "Flecha arriba", "Flecha abajo", "Flecha izquierda",
                           "Flecha derecha", "Control C, interrumpir", "Enter"):
                boton = p.locator("#terminal-teclas").get_by_role("button", name=nombre, exact=True)
                boton.scroll_into_view_if_needed()
                boton.tap()
                p.wait_for_timeout(60)
            assert re.fullmatch("\x1b\t\x1b\\[Z\x1b[O[]A\x1b[O[]B\x1b[O[]D\x1b[O[]C\x03\r", tecleado(p)), repr(tecleado(p))
            assert p.evaluate("document.activeElement.id") == "escribir-texto"
            p.evaluate("navigator.clipboard.writeText('desde el teléfono')")
            p.locator("#terminal-pegar").tap()
            p.wait_for_function("document.querySelector('#escribir-texto').value === 'desde el teléfono'")
            p.evaluate("navigator.clipboard.writeText('')")


def test_deslizar_el_dedo_recorre_lo_de_antes_y_lo_que_se_mande_despues_llega(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base) as p:
            en_la_terminal(p)
            tmux("send-keys", "-t", "puente-claude", "seq 1 400", "Enter")
            p.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('400')")
            caja = p.locator("#terminal").bounding_box()
            x, y = caja["x"] + 150, caja["y"] + 80
            p.dedos.deslizar((x, y), (x, y + 400), pasos=20)
            p.wait_for_selector("#terminal-final:not([hidden])")
            p.wait_for_timeout(300)
            assert tmux("display-message", "-p", "-t", "puente-claude", "#{pane_in_mode}").strip() == "1"
            subido = int(tmux("display-message", "-p", "-t", "puente-claude", "#{scroll_position}"))
            assert subido >= 20
            captura(p, "telefono-claude-historial")
            # Con el historial abierto, tmux se tragaría el mensaje: se sale antes de mandarlo.
            p.fill("#escribir-texto", "echo aqui-esta")
            p.tap("#escribir-enviar")
            p.wait_for_function("document.querySelector('.xterm-rows').textContent.split('aqui-esta').length > 2")
            assert tmux("display-message", "-p", "-t", "puente-claude", "#{pane_in_mode}").strip() == "0"
            assert not p.locator("#terminal-final").is_visible()


TECLADO = """(tapa) => {
  const alto = window.innerHeight - tapa;
  Object.defineProperty(visualViewport, 'height', { configurable: true, get: () => alto });
  visualViewport.dispatchEvent(new Event('resize'));
}"""


@pytest.mark.parametrize("ancho,alto", TELEFONOS)
def test_con_el_teclado_abierto_se_ve_donde_se_escribe_y_la_terminal_no_cambia_de_tamano(
        navegador, con_claude_falso, ancho, alto):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base, ancho, alto) as p:
            p.tap("#pestana-claude")
            esperar_conversacion(p)
            p.wait_for_function("document.querySelector('#placa-terminal').textContent === 'conectada'")
            tmux("send-keys", "-t", "puente-claude", "-l", "lo ultimo que dijo")
            p.wait_for_timeout(500)
            p.tap("#escribir-texto")
            olvidar(p)
            p.evaluate(TECLADO, 300)
            p.wait_for_timeout(600)
            visible = alto - 300
            for que in ("#escribir-texto", "#escribir-enviar", "#terminal-teclas"):
                c = p.locator(que).bounding_box()
                assert c["y"] >= 0 and c["y"] + c["height"] <= visible + 1, (que, c)
            fila = p.locator(".xterm-rows > div", has_text="lo ultimo que dijo").first.bounding_box()
            assert fila["y"] >= 0 and fila["y"] + fila["height"] <= p.locator("#escribir").bounding_box()["y"]
            assert p.locator("#terminal").bounding_box()["height"] > 120
            assert tamanos(p) == []
            captura(p, f"telefono-claude-teclado-{ancho}")
            p.evaluate(TECLADO, 0)
            p.wait_for_timeout(600)
            assert tamanos(p) == []


# ── cerrada con motivo ──────────────────────────────────────────────────────

# El estado del puente como si se entrara desde fuera. En la página y no con una ruta
# de Playwright: el sondeo pregunta cada segundo, y una petición a medias al cerrar
# deja la prueba colgada.
FUERA = """
(() => {
  const f = window.fetch;
  window.top.__fuera = window.top.__fuera || %s;
  window.fetch = async (url, o) => {
    if (url !== '/api/estado') return f(url, o);
    if (window.top.__fuera.no) return new Response(JSON.stringify({ detail: window.top.__fuera.no }), { status: 403 });
    const d = await (await f(url, o)).json();
    return new Response(JSON.stringify({ ...d, fuera: window.top.__fuera }), { status: 200 });
  };
})();
"""


INTENTOS = "window.__abiertos.filter((c) => c === 'terminal').length"


def test_cerrada_a_proposito_dice_donde_abrirla_y_no_insiste_hasta_volver(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base, ruta="/panel") as p:
            p.add_init_script(FUERA % json.dumps({"terminal": False, "hub": "https://maquina.ejemplo.ts.net"}))
            p.add_init_script("window.__cierre = 4410;")
            p.goto(base + "/")
            p.wait_for_function("PuenteUI.fuera()")
            p.tap("#pestana-claude")
            p.wait_for_selector("#terminal-cerrada:not([hidden])")
            assert "cerrada a propósito" in p.locator("#terminal-cerrada").inner_text()
            enlace = p.locator("#terminal-cerrada-hub")
            assert enlace.get_attribute("href") == "https://maquina.ejemplo.ts.net/puente"
            assert enlace.get_attribute("target") == "_blank"
            captura(p, "telefono-claude-cerrada")
            p.wait_for_timeout(2500)
            assert p.evaluate(INTENTOS) == 1
            p.tap("#terminal-reintentar")
            p.wait_for_timeout(500)
            assert p.evaluate(INTENTOS) == 2 and p.locator("#terminal-cerrada").is_visible()
            p.evaluate("document.dispatchEvent(new Event('visibilitychange'))")  # volver a la página
            p.wait_for_timeout(500)
            assert p.evaluate(INTENTOS) == 3
            # Y al abrirla en el hub, el estado lo dice y se engancha sola.
            p.evaluate("window.__cierre = 0; window.__fuera.terminal = true")
            p.wait_for_function("document.querySelector('#terminal-cerrada').hidden", timeout=15000)
            p.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('$')")
            assert p.evaluate(INTENTOS) == 4


def test_un_aparato_quitado_lo_dice_y_no_insiste(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base, ruta="/panel") as p:
            p.add_init_script("window.__cierre = 4403;" + FUERA % json.dumps({"no": "Este aparato no está dado de alta."}))
            p.goto(base + "/")
            p.wait_for_selector(".aviso-sin-paso")
            assert "ya no puede usar el puente" in p.locator(".aviso-sin-paso").inner_text()
            p.tap("#pestana-claude")
            p.wait_for_selector("#terminal-cerrada:not([hidden])")
            assert "ya no puede entrar" in p.locator("#terminal-cerrada").inner_text()
            assert not p.locator("#terminal-cerrada-hub").is_visible()
            captura(p, "telefono-aparato-quitado")
            p.wait_for_timeout(6500)
            assert p.evaluate(INTENTOS) == 1


# ── el Mac con el dedo ──────────────────────────────────────────────────────

@pytest.mark.parametrize("ancho,alto", TELEFONOS)
def test_tocar_es_clic_dos_toques_doble_y_mantener_clic_derecho(navegador, ancho, alto):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base, ancho, alto) as p:
            m, img = usar_el_mac(p)
            captura(p, f"telefono-usando-{ancho}")
            x, y = en_el_mac(img, 900, 500)
            p.dedos.tocar(x, y)
            p.wait_for_timeout(500)
            assert len(mandado(m)) == 1, mandado(m)
            o = mandado(m)[0]
            assert (o["t"], o["b"], o["veces"]) == ("clic", 1, 1) and cerca(o, 900, 500)
            assert abs(o["fx"] - 900 / 1920) < 0.01  # en las mismas unidades que `raton`
            olvidar(m)
            p.dedos.tocar(x, y)
            p.wait_for_timeout(90)
            p.dedos.tocar(x + 6, y - 4)  # el segundo nunca cae en el mismo sitio
            p.wait_for_timeout(500)
            assert [(o["t"], o["b"], o["veces"]) for o in mandado(m)] == [("clic", 1, 2)]
            assert cerca(mandado(m)[0], 900, 500)
            olvidar(m)
            p.dedos.poner((x, y))
            p.wait_for_timeout(600)
            assert m.locator(".aro-tactil").is_visible() and mandado(m) == []
            letrero = m.locator(".aro-tactil > span").bounding_box()
            assert letrero["x"] >= 0 and letrero["x"] + letrero["width"] <= ancho
            captura(p, f"telefono-mantener-{ancho}")
            p.dedos.levantar()
            p.wait_for_timeout(300)
            assert [(o["t"], o["b"], o["veces"]) for o in mandado(m)] == [("clic", 2, 1)]
            assert not m.locator(".aro-tactil").is_visible()
            # Dos toques en sitios distintos son dos clics, no uno doble.
            olvidar(m)
            p.dedos.tocar(x, y)
            p.wait_for_timeout(60)
            p.dedos.tocar(x - 120, y)
            p.wait_for_timeout(500)
            assert [(o["t"], o["veces"]) for o in mandado(m)] == [("clic", 1), ("clic", 1)]
            # El margen negro de alrededor no es el Mac.
            olvidar(m)
            p.dedos.tocar(x, img["y"] - 40)
            p.wait_for_timeout(500)
            assert mandado(m) == []


def test_arrastrar_con_la_imagen_entera_mueve_con_el_boton_pulsado(navegador):  # noqa: F811
    sim = Simulador(lineas=muestras.procedimiento(40))
    with en_marcha(sim) as base:
        with telefono(navegador, base) as p:
            m, img = usar_el_mac(p)
            a, b = en_el_mac(img, 500, 300), en_el_mac(img, 1400, 700)
            p.dedos.poner(a)
            p.dedos.recorrer(a, b)
            p.wait_for_timeout(2600)  # quieto, sin soltar: el eco dice que la página sigue ahí
            assert sim._botones == 1
            p.dedos.levantar()
            p.wait_for_timeout(300)
            ordenes = mandado(m)
            assert {o["t"] for o in ordenes} == {"raton"}
            assert ordenes[0]["b"] == 0 and ordenes[1]["b"] == 1 and cerca(ordenes[1], 500, 300, 12)
            assert ordenes[-1]["b"] == 0 and cerca(ordenes[-1], 1400, 700, 12)
            assert sim._botones == 0


def test_ampliada_un_dedo_la_recorre_y_mantener_y_arrastrar_selecciona(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base) as p:
            m, img = usar_el_mac(p)
            # Pellizcar: lo que hay entre los dedos se queda entre los dedos.
            cx, cy = en_el_mac(img, 700, 400)
            p.dedos.dos([(cx - 20, cy), (cx + 20, cy)], [(cx - 140, cy), (cx + 140, cy)], pasos=24)
            p.wait_for_timeout(300)
            grande = m.locator("#directo").bounding_box()
            assert grande["width"] > 3 * img["width"]
            assert mandado(m) == []  # ampliar no toca el Mac
            nx, ny = en_el_mac(grande, 700, 400)
            assert abs(nx - cx) < 25 and abs(ny - cy) < 25
            captura(p, "telefono-ampliada-412")
            zoom = m.evaluate("Number(localStorage.getItem('puente-zoom'))")
            assert 0.6 < zoom <= 3
            # Un dedo la recorre, sin pulsar nada en el Mac.
            antes = m.evaluate("[document.querySelector('#pantalla').scrollLeft, document.querySelector('#pantalla').scrollTop]")
            p.dedos.deslizar((300, 500), (150, 440))
            p.wait_for_timeout(200)
            despues = m.evaluate("[document.querySelector('#pantalla').scrollLeft, document.querySelector('#pantalla').scrollTop]")
            assert despues[0] - antes[0] > 110 and despues[1] - antes[1] > 30
            assert mandado(m) == []
            # Mantener y arrastrar: con el botón pulsado, donde se ve.
            img = m.locator("#directo").bounding_box()
            p.dedos.deslizar((120, 400), (280, 470), antes=600)
            p.wait_for_timeout(200)
            ordenes = mandado(m)
            assert [o["b"] for o in ordenes[:2]] == [0, 1] and ordenes[-1]["b"] == 0
            ex, ey = (280 - img["x"]) / img["width"] * 1920, (470 - img["y"]) / img["height"] * 1080
            assert cerca(ordenes[-1], ex, ey, 6)
            # Y el clic cae donde se ve, al píxel.
            olvidar(m)
            p.dedos.tocar(200, 420)
            p.wait_for_timeout(400)
            assert cerca(mandado(m)[0], (200 - img["x"]) / img["width"] * 1920, (420 - img["y"]) / img["height"] * 1080, 2)
            # Juntarlos del todo vuelve a ajustarla.
            p.dedos.dos([(60, 420), (360, 420)], [(195, 420), (225, 420)])
            p.wait_for_timeout(200)
            assert m.locator("#zoom-valor").inner_text().startswith("Ajustar")


def test_dos_dedos_desplazan_lo_que_hay_debajo(navegador):  # noqa: F811
    sim = Simulador(lineas=[f"l{i}" for i in range(400)])
    with en_marcha(sim) as base:
        with telefono(navegador, base) as p:
            m, img = usar_el_mac(p)
            x, y = en_el_mac(img, 1000, 700)
            p.dedos.dos([(x - 30, y), (x + 30, y)], [(x - 30, y - 200), (x + 30, y - 200)], pasos=20)
            p.wait_for_timeout(400)
            assert sim.editor.arriba >= 18  # los dedos suben: se ve lo de más abajo
            assert {o["t"] for o in mandado(m)} == {"raton", "rueda"}
            assert all(o["b"] == 0 for o in mandado(m) if o["t"] == "raton")
            arriba = sim.editor.arriba
            p.dedos.dos([(x - 30, y - 200), (x + 30, y - 200)], [(x - 30, y - 80), (x + 30, y - 80)], pasos=20)
            p.wait_for_timeout(400)
            assert sim.editor.arriba < arriba


def test_sin_usar_el_mac_los_dedos_solo_mueven_la_vista(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base) as p:
            p.frame_locator("#marco").locator("#directo").wait_for()
            m = p.frame(name="marco")
            p.wait_for_timeout(400)
            img = m.locator("#directo").bounding_box()
            cx, cy = img["x"] + 180, img["y"] + 90
            p.dedos.dos([(cx - 30, cy), (cx + 30, cy)], [(cx - 120, cy), (cx + 120, cy)], pasos=24)
            p.wait_for_timeout(400)
            assert "ampliada" in m.locator("#tarjeta-pantalla").get_attribute("class")
            antes = m.evaluate("document.querySelector('#pantalla').scrollLeft")
            assert m.locator("#directo").bounding_box()["width"] > 700
            p.dedos.deslizar((300, 450), (120, 450), pasos=16)
            p.wait_for_timeout(500)
            assert m.evaluate("document.querySelector('#pantalla').scrollLeft") > antes + 60
            p.dedos.tocar(200, 450)
            p.wait_for_timeout(400)
            assert "mando" not in m.evaluate("window.__abiertos")


def test_con_el_puntero_el_dedo_mueve_la_flecha_y_tocar_es_clic_donde_este(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base) as p:
            m, img = usar_el_mac(p)
            m.tap("#mando-puntero")
            p.wait_for_timeout(300)
            assert m.locator(".puntero-tactil").is_visible()
            salida = mandado(m)[-1]
            olvidar(m)
            # Despacio, afina: 30 px de dedo mueven la flecha mucho menos que 30 px de imagen.
            p.dedos.poner((200, 700))
            for i in range(1, 31):
                p.dedos.mover((200 + i, 700))
                p.wait_for_timeout(30)
            p.dedos.levantar()
            p.wait_for_timeout(200)
            fino = mandado(m)
            assert all(o["t"] == "raton" and o["b"] == 0 for o in fino)
            movido = (fino[-1]["x"] - salida["x"]) * img["width"] / 1920
            assert 5 < movido < 20, movido
            captura(p, "telefono-puntero-412")
            # Tocar en cualquier sitio hace clic donde está la flecha, no bajo el dedo.
            olvidar(m)
            p.dedos.tocar(60, 300)
            p.wait_for_timeout(400)
            assert [(o["t"], o["x"], o["y"]) for o in mandado(m)] == [("clic", fino[-1]["x"], fino[-1]["y"])]
            # Mantener y arrastrar, con el botón pulsado desde ahí.
            olvidar(m)
            p.dedos.deslizar((200, 700), (300, 700), antes=600)
            p.wait_for_timeout(200)
            ordenes = mandado(m)
            assert [o["b"] for o in ordenes[:2]] == [0, 1] and ordenes[-1]["b"] == 0
            assert ordenes[1]["x"] == fino[-1]["x"] and ordenes[-1]["x"] > fino[-1]["x"] + 20


def test_salir_de_la_pantalla_grande_deja_de_usar_el_mac(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base) as p:
            m, _ = usar_el_mac(p)
            # Un toque entre dos botones no lo suelta.
            c = m.locator("#mando-teclas").bounding_box()
            p.dedos.tocar(c["x"] + 2, c["y"] - 3)
            p.wait_for_timeout(200)
            assert m.locator("#pantalla.usando").count() == 1
            m.tap("#ampliar")
            p.wait_for_timeout(300)
            assert m.locator("#pantalla.usando").count() == 0
            assert not m.locator("#mando-teclas").is_visible()


# ── el teclado del teléfono hacia el Mac ────────────────────────────────────

def componer(p, *textos):
    for t in textos:
        p.dedos.cdp.send("Input.imeSetComposition", {"text": t, "selectionStart": len(t), "selectionEnd": len(t)})


def test_lo_escrito_con_el_teclado_del_telefono_llega_al_mac_con_sus_correcciones(navegador):  # noqa: F811
    config.guardar_ajustes({**config.AJUSTES_POR_OMISION,
                            "perfil": {**config.PERFIL_POR_OMISION, "distribucion": "mac-es", "retardo_tecla_ms": 2}})
    sim = Simulador(lineas=[""], fuente="mac-es")
    with en_marcha(sim) as base:
        with telefono(navegador, base) as p:
            m, _ = usar_el_mac(p)
            m.tap("#mando-abrir-teclado")
            assert m.evaluate("document.activeElement.id") == "mando-campo"
            cdp = p.dedos.cdp
            # Una palabra que se compone letra a letra y el corrector cambia al poner el espacio.
            componer(p, "m", "ma", "mañ", "mañn")
            p.wait_for_timeout(250)
            componer(p, "mañna")
            cdp.send("Input.insertText", {"text": "mañana "})
            # Otra deslizando el dedo (entra de golpe) y un acento.
            cdp.send("Input.insertText", {"text": "pingüino"})
            cdp.send("Input.insertText", {"text": " ¿está?"})
            p.wait_for_timeout(600)
            assert "".join(sim.editor.lineas) == "mañana pingüino ¿está?"
            captura(p, "telefono-teclado-412")
            # Un emoji no tiene tecla: ni se manda ni deja de usarse el Mac.
            cdp.send("Input.insertText", {"text": "\U0001F600!"})
            p.wait_for_timeout(300)
            assert "".join(sim.editor.lineas) == "mañana pingüino ¿está?!"
            assert m.locator("#pantalla.usando").count() == 1
            # Nada de lo tecleado se queda en la página.
            m.tap("#mando-abrir-teclado")
            assert m.evaluate("document.activeElement.id") != "mando-campo"
            assert m.evaluate("document.querySelector('#mando-campo').value") == ""
            assert "mañana" not in p.content() and "mañana" not in m.content()
            assert "mañana" not in m.evaluate("JSON.stringify(Object.entries(localStorage))")


def test_borrar_y_enter_del_telefono_van_como_teclas_y_en_su_orden(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base) as p:
            m, _ = usar_el_mac(p)
            m.tap("#mando-abrir-teclado")
            cdp = p.dedos.cdp
            # Borrar con el campo «vacío»: tiene que llegar igual, y las veces que se pulse.
            for _ in range(12):
                m.evaluate("document.execCommand('delete')")
                p.wait_for_timeout(30)
            p.wait_for_timeout(200)
            assert [o.get("atajo") for o in mandado(m)] == ["backspace"] * 12
            olvidar(m)
            cdp.send("Input.insertText", {"text": "uno"})
            m.evaluate("document.execCommand('insertLineBreak')")
            cdp.send("Input.insertText", {"text": "dos"})
            p.wait_for_timeout(150)
            m.evaluate("document.execCommand('delete')")
            m.tap("[data-tecla='cmd+a']")
            p.wait_for_timeout(200)
            assert [o.get("texto") or o.get("atajo") for o in mandado(m)] == ["uno", "enter", "dos", "backspace", "cmd+a"]
            assert m.evaluate("document.activeElement.id") == "mando-campo"  # las teclas no cierran el teclado


def test_las_teclas_que_no_tiene_el_telefono_van_con_un_boton(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base) as p:
            m, _ = usar_el_mac(p)
            for b in m.locator("#mando-teclas [data-tecla]").all():
                b.tap()
            p.wait_for_timeout(200)
            assert [o["atajo"] for o in mandado(m) if o["t"] == "combinacion"] == [
                "cmd+c", "cmd+v", "cmd+x", "cmd+a", "cmd+z", "esc", "tab", "enter", "backspace",
                "left", "up", "down", "right", "cmd+tab", "cmd+space"]
            assert m.locator("#pantalla.usando").count() == 1


def test_con_el_teclado_abierto_el_mac_y_las_teclas_quedan_a_la_vista(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base, 360, 740) as p:
            m, _ = usar_el_mac(p)
            m.tap("#mando-abrir-teclado")
            p.evaluate(TECLADO, 300)
            p.wait_for_timeout(400)
            for que in ("#mando-usar", "#mando-teclas", "#pantalla"):
                c = m.locator(que).bounding_box()
                assert c["y"] >= 0 and c["y"] + c["height"] <= 441, (que, c)
            assert m.locator("#pantalla").bounding_box()["height"] > 240
            captura(p, "telefono-teclado-mac-360")


def test_un_teclado_de_verdad_en_una_tablet_escribe_como_en_casa(navegador):  # noqa: F811
    sim = Simulador(lineas=[""])
    with en_marcha(sim) as base:
        with telefono(navegador, base, 1280, 800, ruta="/panel") as p:
            p.tap("#mando-usar")
            p.tap("#mando-abrir-teclado")
            p.keyboard.type("hola")
            p.wait_for_timeout(300)
            assert "".join(sim.editor.lineas) == "hola"
            assert {o["t"] for o in mandado(p)} <= {"tecla", "raton", "soltar"}


def test_una_tecla_mantenida_no_se_suelta_mientras_la_pagina_siga_ahi(pagina):  # noqa: F811
    sim = Simulador(lineas=[""])
    pagina.add_init_script(APUNTAR)
    with en_marcha(sim) as base:
        pagina.goto(base + "/panel")
        pagina.click("#mando-usar")
        pagina.wait_for_selector("#pantalla.usando")
        informes = []
        original = sim.informe_teclado

        async def apuntar(mods, teclas):
            informes.append(list(teclas))
            await original(mods, teclas)
        sim.informe_teclado = apuntar
        pagina.keyboard.down("a")
        pagina.wait_for_timeout(2700)
        assert informes == [[4]]
        # Y si la página se calla (sin cobertura), el puente la suelta a los 2 s.
        pagina.evaluate("window.__mudo = true")
        pagina.wait_for_timeout(2600)
        assert informes == [[4], []]
        pagina.keyboard.up("a")
    assert pagina.errores == []


def test_los_gestos_se_explican_la_primera_vez_y_no_mas(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base:
        with telefono(navegador, base, 360, 740, ruta="/panel") as p:
            p.evaluate("localStorage.setItem('sin-tocar', '1'); localStorage.removeItem('puente-gestos-vistos')")
            p.reload()
            p.tap("#mando-usar")
            p.wait_for_selector(".dialogo-gestos")
            c = p.locator(".dialogo-gestos").bounding_box()
            assert c["y"] >= 0 and c["y"] + c["height"] <= 740
            captura(p, "telefono-gestos-360")
            p.get_by_role("button", name="Entendido").tap()
            assert p.locator("#pantalla.usando").count() == 1  # cerrarlo no suelta el Mac
            p.tap("#ampliar")
            p.tap("#mando-usar")
            p.wait_for_timeout(300)
            assert p.locator(".dialogo-gestos").count() == 0
            p.tap("#mando-gestos")
            assert p.locator(".dialogo-gestos").count() == 1


# ── que todo lo demás se lea y se use ───────────────────────────────────────

@pytest.mark.parametrize("ancho,alto", TELEFONOS)
def test_las_paginas_caben_y_lo_que_se_toca_mide_cuarenta(navegador, ancho, alto):  # noqa: F811
    from .ayuda import leida_y_verificada, puente_simulado
    # Con algo que enseñar: una lectura y un cambio propuesto.
    with puente_simulado(lineas=60) as (c, sim):
        lectura = leida_y_verificada(c, sim)
        nuevo = list(sim.editor.guardado)
        nuevo[5] = nuevo[5] + "  -- una línea larga que no cabe en un teléfono, para ver que no lo ensancha"
        cambio = c.post("/api/cambios", json={"lectura": lectura, "texto": "\n".join(nuevo), "descripcion": "prueba"}).json()["id"]
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base, ancho, alto, ruta="/panel") as p:
            for ruta in ("/panel", "/claude", "/ajustes", f"/lecturas/{lectura}", f"/cambios/{cambio}"):
                p.goto(base + ruta)
                p.wait_for_timeout(500)
                assert p.evaluate("document.documentElement.scrollWidth") <= ancho, ruta
                pequenos = p.evaluate("""() => Array.from(document.querySelectorAll('button, .boton, select, .nav a, input:not([type=checkbox])'))
                    .filter((b) => b.offsetParent && b.getBoundingClientRect().height < 39.5).map((b) => b.outerHTML.slice(0, 90))""")
                assert pequenos == [], ruta
                cortados = p.evaluate("""() => Array.from(document.querySelectorAll('button, .boton, select, input'))
                    .filter((b) => b.offsetParent && !b.closest('table, .teclas') && b.getBoundingClientRect().right > innerWidth)
                    .map((b) => b.outerHTML.slice(0, 90))""")
                assert cortados == [], ruta
                if os.environ.get("PUENTE_CAPTURAS"):
                    entera = p.evaluate("document.documentElement.scrollHeight")
                    p.set_viewport_size({"width": ancho, "height": min(entera, 4000)})
                    p.wait_for_timeout(200)
                    captura(p, f"pagina-{ruta.split('/')[1]}-{ancho}")
                    p.set_viewport_size({"width": ancho, "height": alto})


def test_la_region_del_editor_se_marca_con_el_dedo_solo_tras_pedirlo(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base:
        with telefono(navegador, base, ruta="/ajustes") as p:
            antes = p.locator("#region-campo").input_value()
            p.locator("#pantalla-ajustes").evaluate("e => e.scrollIntoView({block: 'center'})")
            c = p.locator("#captura-ajustes").bounding_box()
            assert c["width"] < 412
            p.dedos.deslizar((c["x"] + 100, c["y"] + 150), (c["x"] + 160, c["y"] + 40))  # baja por la página
            p.wait_for_timeout(500)
            assert p.locator("#region-campo").input_value() == antes
            p.locator("[data-marcar-region]").tap()
            p.locator("#pantalla-ajustes").evaluate("e => e.scrollIntoView({block: 'center'})")
            p.wait_for_timeout(300)
            c = p.locator("#captura-ajustes").bounding_box()
            p.dedos.deslizar(en_el_mac(c, 300, 98), en_el_mac(c, 1900, 1050))
            p.wait_for_timeout(300)
            region = [int(v) for v in p.locator("#region-campo").input_value().split(",")]
            assert all(abs(a - b) < 14 for a, b in zip(region, (300, 98, 1600, 952))), region


# ── encenderlo ──────────────────────────────────────────────────────────────

def test_el_puente_completo_se_enciende_en_ajustes_y_el_motivo_se_ensena_tal_cual(pagina):  # noqa: F811
    pedidos = []
    motivo = "Para esto hace falta la terminal remota del hub, y está cerrada."

    def movil(ruta):
        cuerpo = ruta.request.post_data_json
        pedidos.append(cuerpo)
        if len(pedidos) == 1:
            ruta.fulfill(status=403, json={"detail": motivo})
        else:
            ruta.fulfill(json={"encendido": True, "completo": cuerpo["completo"], "puerto": 8797, "escucha": len(pedidos) == 2})
    with en_marcha(Simulador(lineas=["x"])) as base:
        pagina.route("**/api/movil", movil)
        pagina.goto(base + "/ajustes")
        boton = pagina.locator("#completo-boton")
        assert boton.inner_text() == "Encender" and pagina.locator("#completo-placa").inner_text() == "apagado"
        assert not pagina.locator("#completo-motivo").is_visible()
        boton.click()
        pagina.wait_for_selector("#completo-motivo:not([hidden])")
        assert pagina.locator("#completo-motivo").inner_text() == motivo and boton.inner_text() == "Encender"
        boton.click()
        pagina.wait_for_function("document.querySelector('#completo-placa').textContent === 'encendido'")
        assert not pagina.locator("#completo-motivo").is_visible() and not pagina.locator("#movil-sin-puerto").is_visible()
        boton.click()
        pagina.wait_for_function("document.querySelector('#completo-placa').textContent === 'apagado'")
        assert pagina.locator("#movil-sin-puerto").is_visible()  # el puerto no escucha: se dice
        assert pedidos == [{"completo": True}, {"completo": True}, {"completo": False}]
    # El 403 lo cuenta también la consola del navegador; nada más.
    assert [e for e in pagina.errores if "403" not in e] == []


def test_la_pagina_del_telefono_ofrece_el_puente_completo_o_dice_por_que_no(tmp_path):
    from puente_kvm import movil
    plantilla = movil.plantillas.get_template("movil.html")

    def pinta(**ctx):
        return plantilla.render({"cerrada": None, "apagado": False, "titulo": "Puente KVM", "aparato": "Teléfono", **ctx})
    for apagado in (False, True):
        con = pinta(completo=True, apagado=apagado)
        assert con.count('id="movil-abrir-completo" href="/"') == 1 and "movil-completo-encender" not in con
        sin = pinta(completo=False, apagado=apagado)
        assert sin.count('id="movil-completo-encender"') == 1 and "movil-abrir-completo" not in sin
    assert "movil-completo" not in pinta(cerrada="No está dado de alta.")


# ── lo que se toca llega ya, o no llega ─────────────────────────────────────

class Apuntado(Simulador):
    """Un Mac simulado que apunta lo que le llega, en orden."""

    def __init__(self, *a, **k):
        super().__init__(*a, **k)
        self.llegado = []

    async def raton(self, x, y, botones=0):
        self.llegado.append(("raton", x, y, botones))
        await super().raton(x, y, botones)

    async def informe_teclado(self, mods, teclas):
        if teclas:
            self.llegado.append(("tecla", mods, list(teclas)))
        await super().informe_teclado(mods, teclas)

    def clics(self):
        """Dónde bajó un botón."""
        antes, dados = 0, []
        for o in self.llegado:
            if o[0] == "raton":
                if o[3] and not antes:
                    dados.append(o[1:3])
                antes = o[3]
        return dados


def avisos(*marcos):
    return " · ".join(t.inner_text() for f in marcos for t in f.locator(".fugaz").all() if t.is_visible())


def test_sin_cobertura_nada_se_guarda_y_la_imagen_lo_dice(navegador):  # noqa: F811
    sim = Apuntado(lineas=muestras.procedimiento(40))
    with con_red(sim) as (base, red), telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        p.wait_for_timeout(700)
        sim.llegado.clear()
        x, y = en_el_mac(img, 700, 400)
        red.cortar()
        p.dedos.tocar(x, y)  # justo al cortarse: la página aún no puede saberlo
        m.wait_for_selector("#mando-sin-red:not([hidden])", timeout=3500)
        assert m.locator("#mando-sin-red").inner_text() == "Sin conexión: lo que toques no llega al Mac"
        c, caja = m.locator("#mando-sin-red").bounding_box(), m.locator("#pantalla").bounding_box()
        assert caja["y"] <= c["y"] and c["y"] + c["height"] < caja["y"] + caja["height"] and c["x"] >= 0
        captura(p, "telefono-sin-conexion-mac")
        olvidar(m)
        for _ in range(3):
            p.dedos.tocar(x, y)
            p.wait_for_timeout(400)
        b = m.locator("[data-tecla='backspace']").bounding_box()
        p.dedos.poner((b["x"] + 10, b["y"] + 10))
        p.wait_for_timeout(1000)
        assert mandado(m) == [] and sim.llegado == []
        # Al volver sigue donde estaba, sin repetir nada, ni siquiera la tecla que siga bajo el dedo.
        red.volver()
        m.wait_for_selector("#mando-sin-red", state="hidden", timeout=5000)
        p.wait_for_timeout(700)
        assert sim.llegado == [], sim.llegado
        p.dedos.levantar()
        assert m.locator("#pantalla.usando").count() == 1
        p.dedos.tocar(x, y)
        p.wait_for_timeout(500)
        assert len(sim.clics()) == 1
        # Y un arrastre que pilló el corte no vuelve a pulsar al volver la red.
        sim.llegado.clear()
        a = en_el_mac(img, 1200, 700)
        p.dedos.poner((x, y))
        p.dedos.recorrer((x, y), a)
        red.cortar()
        m.wait_for_selector("#mando-sin-red:not([hidden])", timeout=3500)
        red.volver()
        m.wait_for_selector("#mando-sin-red", state="hidden", timeout=5000)
        p.dedos.recorrer(a, (x, y))
        p.dedos.levantar()
        p.wait_for_timeout(300)
        assert len(sim.clics()) == 1 and sim._botones == 0
        # Ni un arrastre o un «Borrar» mantenido que empezaron ya sin conexión.
        for con_borrar in (False, True):
            red.cortar()
            m.wait_for_selector("#mando-sin-red:not([hidden])", timeout=3500)
            sim.llegado.clear()
            p.dedos.poner((b["x"] + 10, b["y"] + 10) if con_borrar else (x, y))
            p.wait_for_timeout(700)
            if not con_borrar:
                p.dedos.recorrer((x, y), a)
            red.volver()
            m.wait_for_selector("#mando-sin-red", state="hidden", timeout=5000)
            p.wait_for_timeout(400)
            if not con_borrar:
                p.dedos.recorrer(a, (x, y))
            p.dedos.levantar()
            p.wait_for_timeout(300)
            assert sim.clics() == [] and [o for o in sim.llegado if o[0] == "tecla"] == [], sim.llegado


def test_un_corte_corto_tira_lo_atrasado_y_no_deja_salir_el_enter_de_un_texto_que_no_llego(navegador):  # noqa: F811
    sim = Apuntado(lineas=[""])
    with con_red(sim) as (base, red), telefono(navegador, base) as p:
        m, _ = usar_el_mac(p)
        m.tap("#mando-abrir-teclado")
        p.wait_for_timeout(700)
        sim.llegado.clear()
        red.cortar()
        p.dedos.cdp.send("Input.insertText", {"text": "hola"})
        p.wait_for_timeout(1200)
        m.tap("[data-tecla='enter']")  # aún no se sabe que no hay red, y éste no llegaría atrasado
        p.wait_for_timeout(500)
        red.volver()
        p.wait_for_timeout(1500)
        assert sim.llegado == [], sim.llegado
        assert "Faltan letras en lo que escribiste" in avisos(m)
        assert m.locator("#pantalla.usando").count() == 1
        p.dedos.cdp.send("Input.insertText", {"text": "adios"})
        m.tap("[data-tecla='enter']")
        p.wait_for_timeout(700)
        assert sim.editor.lineas[:2] == ["adios", ""]


def test_usar_el_mac_no_se_da_por_hecho_hasta_conectar_y_se_rinde_a_los_ocho_segundos(navegador):  # noqa: F811
    sim = Apuntado(lineas=muestras.procedimiento(40))
    with con_red(sim) as (base, red), telefono(navegador, base) as p:
        p.frame_locator("#marco").locator("#mando-usar").wait_for()
        m = p.frame(name="marco")
        p.wait_for_timeout(600)
        red.cortar()
        m.tap("#mando-usar")
        assert m.locator("#mando-usar").inner_text() == "Conectando…"
        assert m.locator("#pantalla.usando").count() == 0
        img = m.locator("#directo").bounding_box()
        for _ in range(3):
            p.dedos.tocar(*en_el_mac(img, 700, 400))
            p.wait_for_timeout(400)
        # Pulsarlo mientras conecta es dejarlo.
        m.tap("#mando-usar")
        assert m.locator("#mando-usar").inner_text() == "Usar el Mac desde aquí"
        m.tap("#mando-usar")
        p.wait_for_timeout(7000)
        assert m.locator("#mando-usar").inner_text() == "Conectando…"
        m.wait_for_function("document.querySelector('#mando-usar').textContent === 'Usar el Mac desde aquí'", timeout=3000)
        assert "No se pudo conectar" in avisos(m)
        red.volver()
        p.wait_for_timeout(1500)
        assert sim.clics() == [] and m.locator("#pantalla.usando").count() == 0
        m.tap("#mando-usar")
        m.wait_for_selector("#pantalla.usando")


def test_un_toque_sale_enseguida_o_no_sale(navegador):  # noqa: F811
    sim = Apuntado(lineas=muestras.procedimiento(40))
    with en_marcha(sim) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        # El segundo toque cae en el margen: no hay doble clic, y el primero sale ya.
        x, y = img["x"] + 100, img["y"] + img["height"]
        p.dedos.tocar(x, y - 6)
        p.wait_for_timeout(60)
        p.dedos.tocar(x, y + 8)
        p.wait_for_timeout(150)
        assert [(o["t"], o["veces"]) for o in mandado(m)] == [("clic", 1)]
        # El segundo se queda puesto: el primero no lo espera.
        olvidar(m)
        x, y = en_el_mac(img, 700, 400)
        p.dedos.tocar(x, y)
        p.wait_for_timeout(60)
        p.dedos.poner((x, y))
        p.wait_for_timeout(420)
        assert [(o["t"], o["veces"]) for o in mandado(m)] == [("clic", 1)]
        p.dedos.levantar()
        p.wait_for_timeout(400)
        # El teléfono se queda con el segundo (una notificación que se baja): ninguno, tampoco después.
        olvidar(m)
        p.dedos.tocar(x, y)
        p.wait_for_timeout(60)
        p.dedos.poner((x, y))
        p.wait_for_timeout(40)
        p.dedos.cancelar()
        p.wait_for_timeout(900)
        assert mandado(m) == []
        p.dedos.tocar(*en_el_mac(img, 1500, 900))
        p.wait_for_timeout(400)
        assert len(mandado(m)) == 1 and cerca(mandado(m)[0], 1500, 900)
        # Con la página colgada un segundo, un toque de entonces tampoco sale.
        olvidar(m)
        p.dedos.tocar(x, y)
        m.evaluate("() => { const t = performance.now(); while (performance.now() - t < 700); }")
        p.wait_for_timeout(500)
        assert mandado(m) == []


def test_si_la_pagina_se_mueve_con_el_dedo_puesto_no_se_pulsa_en_otro_sitio(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        x, y = en_el_mac(img, 700, 400)
        p.dedos.poner((x, y))
        p.wait_for_timeout(50)
        p.evaluate(TECLADO, 300)  # sube el teclado y la imagen se corre
        p.wait_for_timeout(120)
        assert abs(m.locator("#directo").bounding_box()["y"] - img["y"]) > 40
        p.dedos.levantar()
        p.wait_for_timeout(400)
        assert len(mandado(m)) == 1 and cerca(mandado(m)[0], 700, 400), mandado(m)
        p.evaluate(TECLADO, 0)
        p.wait_for_timeout(400)
        # Un arrastre, y el teléfono gira: se suelta donde iba, y ese dedo ya no hace nada más.
        olvidar(m)
        img = m.locator("#directo").bounding_box()
        a, b = en_el_mac(img, 700, 400), en_el_mac(img, 900, 500)
        p.dedos.poner(a)
        p.dedos.recorrer(a, b)
        p.set_viewport_size({"width": 915, "height": 412})
        p.wait_for_timeout(500)
        p.dedos.recorrer(b, (b[0] + 80, b[1]))
        p.dedos.levantar()
        p.wait_for_timeout(300)
        ordenes = mandado(m)
        assert ordenes[-1]["b"] == 0 and cerca(ordenes[-1], 900, 500), ordenes[-3:]
        assert [o["b"] for o in ordenes].count(0) == 2  # la llegada y la suelta: nada después


def test_lo_que_se_teclea_justo_despues_de_tocar_llega_despues(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=[""])) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        m.tap("#mando-abrir-teclado")
        p.wait_for_timeout(200)
        x, y = en_el_mac(img, 700, 400)

        def orden():
            return [o.get("texto") or o.get("atajo") or o["t"] for o in mandado(m)]
        olvidar(m)
        p.dedos.tocar(x, y)
        p.dedos.cdp.send("Input.insertText", {"text": "hola"})
        p.wait_for_timeout(500)
        assert orden() == ["clic", "hola"]
        borrar = m.locator("[data-tecla='backspace']").bounding_box()
        olvidar(m)
        p.dedos.tocar(x, y)
        p.dedos.tocar(borrar["x"] + 10, borrar["y"] + 10)
        p.wait_for_timeout(500)
        assert orden() == ["clic", "backspace"]
        p.evaluate("navigator.clipboard.writeText('pegado')")
        pegar = m.locator("#mando-pegar-tel")
        pegar.scroll_into_view_if_needed()
        c = pegar.bounding_box()
        olvidar(m)
        p.dedos.tocar(x, y)
        p.dedos.tocar(c["x"] + 10, c["y"] + 10)
        p.wait_for_timeout(600)
        assert orden() == ["clic", "pegado"]
        # Y una palabra a medio componer: lo que siga va al sitio nuevo sin borrar nada en él.
        olvidar(m)
        componer(p, "buenas")
        p.wait_for_timeout(150)
        p.dedos.tocar(x, y)
        componer(p, "buenas tardes")
        p.wait_for_timeout(500)
        assert orden() == ["buenas", "clic", " tardes"]


def test_un_teclado_de_verdad_tambien_va_detras_del_toque(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=[""])) as base, telefono(navegador, base, 1280, 800, ruta="/panel") as p:
        p.tap("#mando-usar")
        p.wait_for_selector("#pantalla.usando")
        olvidar(p)
        p.dedos.tocar(*en_el_mac(p.locator("#directo").bounding_box(), 700, 400))
        p.keyboard.press("a")
        p.wait_for_timeout(400)
        assert [o["t"] for o in mandado(p)] == ["clic", "tecla", "tecla"]


def test_un_pellizco_con_un_dedo_por_delante_no_arrastra_nada(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        x, y = en_el_mac(img, 700, 400)
        p.dedos.poner((x, y))
        for paso in (6, 13):
            p.wait_for_timeout(16)
            p.dedos.mover((x - paso, y))
        p.wait_for_timeout(16)
        p.dedos.poner((x - 13, y), (x + 60, y))
        for i in range(12):
            p.dedos.mover((x - 13 - i * 6, y), (x + 60 + i * 6, y))
            p.wait_for_timeout(16)
        p.dedos.levantar()
        p.wait_for_timeout(300)
        assert mandado(m) == []


def test_perder_el_foco_a_mitad_de_un_arrastre_lo_termina(navegador):  # noqa: F811
    sim = Apuntado(lineas=muestras.procedimiento(40))
    with en_marcha(sim) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        sim.llegado.clear()
        a, b, c = (en_el_mac(img, *q) for q in ((300, 300), (700, 400), (1500, 900)))
        p.dedos.poner(a)
        p.dedos.recorrer(a, b)
        p.wait_for_timeout(200)
        assert sim._botones == 1
        m.evaluate("window.dispatchEvent(new Event('blur'))")
        p.wait_for_timeout(200)
        assert sim._botones == 0
        p.dedos.recorrer(b, c)
        p.dedos.levantar()
        p.wait_for_timeout(300)
        assert len(sim.clics()) == 1 and sim.puntero[0] < 750


def test_borrar_mantenido_no_sigue_solo_si_se_deja_de_usar_el_mac(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        m, _ = usar_el_mac(p)
        b = m.locator("[data-tecla='backspace']").bounding_box()
        p.dedos.poner((b["x"] + 10, b["y"] + 10))
        p.wait_for_timeout(800)
        assert len(mandado(m)) >= 2
        m.evaluate("PuenteMando.parar()")
        p.wait_for_timeout(200)
        p.dedos.levantar()
        m.tap("#mando-usar")
        m.wait_for_selector("#pantalla.usando")
        olvidar(m)
        p.wait_for_timeout(600)
        assert mandado(m) == []


def test_tumbado_con_el_teclado_el_mac_se_repinta_y_no_se_toca_a_ciegas(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base, telefono(navegador, base, 740, 360) as p:
        m, _ = usar_el_mac(p)
        m.tap("#mando-abrir-teclado")
        p.evaluate(TECLADO, 190)
        p.wait_for_timeout(600)
        img, caja = m.locator("#directo").bounding_box(), m.locator("#pantalla").bounding_box()
        assert img["height"] > 0.9 * caja["height"], (img, caja)
        captura(p, "telefono-tumbado-teclado")
        olvidar(m)
        p.dedos.tocar(*en_el_mac(img, 960, 540))
        p.wait_for_timeout(400)
        if img["width"] < 240:
            assert mandado(m) == [] and "muy pequeño" in avisos(m)
        p.evaluate(TECLADO, 0)
        p.wait_for_timeout(500)
        p.dedos.tocar(*en_el_mac(m.locator("#directo").bounding_box(), 960, 540))
        p.wait_for_timeout(400)
        assert [o["t"] for o in mandado(m)] == ["clic"]


def test_ampliada_empezar_despacio_es_recorrerla(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=muestras.procedimiento(40))) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        cx, cy = en_el_mac(img, 700, 400)
        p.dedos.dos([(cx - 20, cy), (cx + 20, cy)], [(cx - 140, cy), (cx + 140, cy)], pasos=24)
        p.wait_for_timeout(300)
        antes = m.evaluate("document.querySelector('#pantalla').scrollLeft")
        p.dedos.poner((300, 450))
        for i in range(1, 60):
            p.dedos.mover((300 - i * (0.3 if i < 30 else 4), 450))
            p.wait_for_timeout(16)
        p.dedos.levantar()
        p.wait_for_timeout(300)
        assert mandado(m) == [] and m.evaluate("document.querySelector('#pantalla').scrollLeft") > antes + 100


def test_dictar_con_pausas_no_repite_lo_ya_escrito(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=[""])) as base, telefono(navegador, base) as p:
        m, _ = usar_el_mac(p)
        m.tap("#mando-abrir-teclado")
        p.wait_for_timeout(200)
        olvidar(m)
        componer(p, "nos", "nos vemos")
        p.wait_for_timeout(5600)  # más de lo que tarda en olvidarse lo tecleado
        componer(p, "nos vemos luego")
        p.wait_for_timeout(300)
        assert "".join(o.get("texto", "<borrar>") for o in mandado(m)) == "nos vemos luego"
        p.dedos.cdp.send("Input.insertText", {"text": "nos vemos luego "})
        p.wait_for_timeout(300)
        assert "vemos" not in m.evaluate("document.querySelector('#mando-campo').value")  # suelta la palabra: se olvida
        campo = m.locator("#mando-campo")
        for atributo, valor in (("autocomplete", "off"), ("autocorrect", "off"), ("spellcheck", "false"),
                                ("autocapitalize", "none"), ("writingsuggestions", "false")):
            assert campo.get_attribute(atributo) == valor


def test_en_el_telefono_los_botones_y_avisos_se_entienden(navegador):  # noqa: F811
    with en_marcha(Simulador(lineas=[""])) as base, telefono(navegador, base) as p:
        m = p.frame(name="marco")
        m.wait_for_function("document.querySelector('#jiggler').textContent.startsWith('Que el Mac no se duerma')")
        fondo = "getComputedStyle(document.querySelector('#mando-usar')).backgroundColor"
        principal = m.evaluate(fondo)
        m, _ = usar_el_mac(p)
        assert m.evaluate(fondo) != principal
        p.evaluate("navigator.clipboard.writeText('mañana')")
        m.locator("#mando-pegar-tel").tap()
        m.wait_for_selector(".fugaz")
        assert "U.S." not in avisos(m) and "acentos" in avisos(m)
        m.tap("#mando-gestos")
        assert "Pegar texto" in m.locator(".dialogo-gestos").inner_text()


# ── escribirle a Claude sin que se pierda ni conteste por ti ────────────────

@pytest.fixture
def claude_de_mentira(monkeypatch, tmp_path):
    crudo = tmp_path / "crudo"
    monkeypatch.setenv("PUENTE_TERMINAL_ORDEN", f"exec env CRUDO={crudo} {sys.executable} "
                       f"{Path(__file__).parent / 'claude_de_mentira.py'}")
    return crudo


def recibido(crudo):
    """Lo que le llegó a Claude, sin lo que la terminal contesta sola al abrirse."""
    todo = b"".join(ast.literal_eval(l) for l in crudo.read_text().splitlines()) if crudo.exists() else b""
    return re.sub(r"\x1b\[[?>]?[\d;]*[cR]|\x1b\]\d+;[^\x07\x1b]*(\x07|\x1b\\)|\x1b\[[IO]", "", todo.decode())


def con_claude(p):
    p.tap("#pestana-claude")
    p.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('de mentira')", timeout=15000)
    p.wait_for_timeout(500)


def escribirle(p, texto):
    p.fill("#escribir-texto", texto)
    p.tap("#escribir-enviar")


CUADRO = "document.querySelector('#escribir-texto').value"


@pytest.mark.parametrize("nombre", ["con nombre, como las del puente", "sin nombre"])
def test_enviar_no_acepta_el_permiso_que_claude_tenga_abierto(navegador, claude_de_mentira, nombre):  # noqa: F811
    crudo = claude_de_mentira
    if nombre == "sin nombre":
        Path(f"{crudo}.sin-nombre").touch()
    Path(f"{crudo}.menu").touch()
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        escribirle(p, "espera, no borres nada todavía")
        p.wait_for_timeout(700)
        assert recibido(crudo) == ""
        assert avisos(p) == "Claude te está preguntando algo: contéstale antes con ↑ ↓ y Enter, o con el número"
        assert p.evaluate(CUADRO) == "espera, no borres nada todavía"
        captura(p, "telefono-claude-pregunta")
        # Contestado con el botón, el mensaje sale.
        p.locator("#terminal-teclas [data-secuencia='esc']").tap()
        p.wait_for_function("!document.querySelector('.xterm-rows').textContent.includes('proceed')")
        p.tap("#escribir-enviar")
        p.wait_for_function(CUADRO + " === ''")
        assert recibido(crudo) == "\x1b\x1b[200~espera, no borres nada todavía\x1b[201~\r"
        assert "EJECUTADO" not in p.locator(".xterm-rows").inner_text()


def test_si_la_pregunta_sale_al_pegar_no_hay_enter_y_despues_no_se_pega_dos_veces(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    Path(f"{crudo}.menu-al-pegar").touch()
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        escribirle(p, "sigue con lo otro")
        p.wait_for_function("document.querySelector('.fugaz') && document.querySelector('.fugaz').textContent.includes('preguntando')")
        assert recibido(crudo) == "\x1b[200~sigue con lo otro\x1b[201~" and p.evaluate(CUADRO) == "sigue con lo otro"
        escribirle(p, "3")  # se le contesta con el número
        p.wait_for_function("!document.querySelector('.xterm-rows').textContent.includes('proceed')")
        # El texto ya estaba en su cuadro: sólo le falta el Enter.
        escribirle(p, "sigue con lo otro")
        p.wait_for_function(CUADRO + " === ''")
        assert recibido(crudo) == "\x1b[200~sigue con lo otro\x1b[201~3\r"


def test_varias_lineas_van_de_una_vez_o_esperan_a_que_claude_este_listo(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        escribirle(p, "uno\ndos\n\ntres ñ")
        p.wait_for_function(CUADRO + " === ''")
        assert recibido(crudo) == "\x1b[200~uno\rdos\r\rtres ñ\x1b[201~\r"


def test_varias_lineas_con_claude_arrancando_no_salen_partidas(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    Path(f"{crudo}.arrancando").touch()
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        escribirle(p, "uno\ndos")
        p.wait_for_timeout(600)
        assert recibido(crudo) == "" and "aún no está listo" in avisos(p) and p.evaluate(CUADRO) == "uno\ndos"


def test_un_mensaje_largo_que_claude_resume_tambien_se_da_por_enviado(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    Path(f"{crudo}.largo").touch()
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        escribirle(p, "\n".join(f"línea {i}" for i in range(40)))
        p.wait_for_function(CUADRO + " === ''")
        assert recibido(crudo).endswith("línea 39\x1b[201~\r") and avisos(p) == ""


def test_un_mensaje_enviado_sin_red_no_se_pierde(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    with con_red(Simulador(lineas=["x"])) as (base, red), telefono(navegador, base) as p:
        con_claude(p)
        red.cortar()
        p.wait_for_timeout(300)
        escribirle(p, "un mensaje largo que me costó")
        p.wait_for_timeout(1000)
        p.locator("#escribir-texto").focus()
        p.dedos.cdp.send("Input.insertText", {"text": " y lo nuevo"})
        p.wait_for_function("document.querySelector('.fugaz') && document.querySelector('.fugaz').textContent.startsWith('No sé si llegó')",
                            timeout=5000)
        assert p.evaluate(CUADRO) == "un mensaje largo que me costó y lo nuevo"
        # Se ve que no hay conexión, y «Enviar» ya ni lo intenta.
        p.wait_for_selector("#terminal-sin-conexion:not([hidden])", timeout=6000)
        assert "Sin conexión" in p.locator("#terminal-sin-conexion").inner_text()
        captura(p, "telefono-claude-sin-conexion")
        p.tap("#escribir-enviar")
        p.wait_for_timeout(200)
        assert "tu mensaje sigue aquí" in avisos(p)
        # Al volver: el pegado que iba por el camino llega, y el Enter no salió nunca a ciegas.
        red.volver()
        p.wait_for_selector("#terminal-sin-conexion", state="hidden", timeout=10000)
        p.wait_for_timeout(600)
        assert recibido(crudo) == "\x1b[200~un mensaje largo que me costó\x1b[201~"
        escribirle(p, "un mensaje largo que me costó")
        p.wait_for_function(CUADRO + " === ''")
        assert recibido(crudo) == "\x1b[200~un mensaje largo que me costó\x1b[201~\r"


def test_si_la_conexion_se_cae_del_todo_el_mensaje_sigue_y_se_dice_que_reconecta(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    with con_red(Simulador(lineas=["x"])) as (base, red), telefono(navegador, base) as p:
        con_claude(p)
        red.cortar()
        p.wait_for_timeout(300)
        escribirle(p, "esto no puede perderse")
        p.wait_for_timeout(400)
        red.matar()
        p.wait_for_function("document.querySelector('.fugaz') && document.querySelector('.fugaz').textContent.startsWith('No sé si llegó')")
        p.wait_for_selector("#terminal-sin-conexion:not([hidden])", timeout=6000)
        red.volver()
        p.wait_for_function("document.querySelector('#placa-terminal').textContent === 'conectada'", timeout=20000)
        p.wait_for_selector("#terminal-sin-conexion", state="hidden", timeout=5000)
        # Con el cuadro de escribir puesto también se dice el tamaño: nace a 120 columnas.
        p.wait_for_timeout(300)
        assert int(tmux("display-message", "-p", "-t", "puente-claude", "#{pane_width}")) < 60
        assert recibido(crudo) == "" and p.evaluate(CUADRO) == "esto no puede perderse"
        p.wait_for_timeout(500)
        p.tap("#escribir-enviar")
        p.wait_for_function(CUADRO + " === ''")
        assert recibido(crudo) == "\x1b[200~esto no puede perderse\x1b[201~\r"


def test_lo_que_se_escribe_mientras_se_envia_se_queda(navegador, claude_de_mentira):  # noqa: F811
    crudo = claude_de_mentira
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        p.fill("#escribir-texto", "primero")
        p.locator("#escribir-texto").focus()
        p.evaluate("document.querySelector('#escribir-enviar').click()")
        p.dedos.cdp.send("Input.insertText", {"text": " y esto otro"})
        p.wait_for_function(CUADRO + " === 'y esto otro'")
        assert recibido(crudo) == "\x1b[200~primero\x1b[201~\r"


def test_si_la_pregunta_de_por_que_no_abre_no_contesta_se_sigue_intentando(navegador, claude_de_mentira):  # noqa: F811
    with en_marcha(Simulador(lineas=["x"])) as base, telefono(navegador, base) as p:
        con_claude(p)
        # Sin cobertura: la conexión no llega a abrirse, y la pregunta de por qué no contesta nunca.
        p.evaluate("""() => {
          const W = window.WebSocket, f = window.fetch;
          window.WebSocket = function (url, q) {
            if (!window.__muerta || !url.endsWith('/terminal')) return new W(url, q);
            window.__abiertos.push('terminal');
            const falso = { readyState: 0, send() {}, close() {} };
            setTimeout(() => { falso.readyState = 3; falso.onclose({ code: 1006, reason: '' }); }, 20);
            return falso;
          };
          window.fetch = (url, o) => (!window.__muerta ? f(url, o) : new Promise((si, no) => {
            if (o && o.signal) o.signal.addEventListener('abort', () => no(new Error('abortada')));
          }));
          window.__muerta = true;
          PuenteTerminal.conexion().close();
        }""")
        p.wait_for_function("document.querySelector('#placa-terminal').textContent !== 'conectada'")
        antes = p.evaluate(INTENTOS)
        p.wait_for_timeout(7000)
        assert p.evaluate(INTENTOS) >= antes + 1  # a los 5 s se deja de esperar la respuesta
        # Al volver de otra app no se espera al siguiente intento.
        p.evaluate("window.__muerta = false; document.dispatchEvent(new Event('visibilitychange'))")
        p.wait_for_function("document.querySelector('#placa-terminal').textContent === 'conectada'", timeout=1500)


def test_en_ancho_con_comando_abajo_un_corte_no_deja_su_letra_suelta(pagina):  # noqa: F811
    sim = Apuntado(lineas=["lo que hay"])
    with con_red(sim) as (base, red):
        pagina.goto(base + "/panel")
        pagina.click("#mando-usar")
        pagina.wait_for_selector("#pantalla.usando")
        pagina.wait_for_timeout(700)
        pagina.uncheck("#mando-ctrl")
        pagina.keyboard.down("Meta")
        red.cortar()
        pagina.wait_for_selector("#mando-sin-red:not([hidden])", timeout=3500)
        red.volver()
        pagina.wait_for_selector("#mando-sin-red", state="hidden", timeout=5000)
        sim.llegado.clear()
        pagina.keyboard.press("c")  # para ella es ⌘C; al Mac llegaría una «c»
        pagina.wait_for_timeout(300)
        assert [o for o in sim.llegado if o[0] == "tecla"] == [] and "Suelta la tecla" in avisos(pagina)
        pagina.keyboard.up("Meta")
        pagina.keyboard.press("c")
        pagina.wait_for_timeout(300)
        assert [o for o in sim.llegado if o[0] == "tecla"] == [("tecla", 0, [6])]
    assert pagina.errores == []


def test_el_enter_de_un_texto_largo_espera_a_que_acabe_de_teclearse(navegador):  # noqa: F811
    config.guardar_ajustes({**config.AJUSTES_POR_OMISION,
                            "perfil": {**config.PERFIL_POR_OMISION, "retardo_tecla_ms": 40}})
    sim = Apuntado(lineas=[""])
    with en_marcha(sim) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        # Un texto que tarda más de 4 s en teclearse, y detrás uno corto: su plazo no acorta el del largo.
        m.evaluate("PuenteMando.enviar({ t: 'pegar', texto: 'x'.repeat(80) }); PuenteMando.enviar({ t: 'pegar', texto: 'y' });")
        m.tap("[data-tecla='enter']")
        a = en_el_mac(img, 700, 400)
        p.dedos.deslizar(a, (a[0] + 60, a[1] + 20))  # un arrastre mientras espera: no se guarda, y se dice
        p.wait_for_timeout(300)
        assert "aún se está escribiendo" in avisos(m)
        p.wait_for_timeout(2700)
        assert [o.get("atajo") for o in mandado(m)] == [None, None]
        m.wait_for_function("window.__enviado.some(([c, d]) => d.includes('enter'))", timeout=8000)
        p.wait_for_timeout(500)
        assert sim.editor.lineas[:2] == ["x" * 80 + "y", ""]
        assert sim.clics() == [] and sim._botones == 0


def test_un_paron_escribiendo_avisa_cada_vez_y_lo_de_despues_llega_entero(navegador):  # noqa: F811
    """🔴 Quedaban huecos en medio de lo escrito: se perdía lo atrasado y también lo que
    esperaba en la página, y el segundo parón, a menos de 5 s, no lo decía."""
    sim = Apuntado(lineas=[""])
    with con_red(sim) as (base, red), telefono(navegador, base) as p:
        m, _ = usar_el_mac(p)
        m.tap("#mando-abrir-teclado")
        p.wait_for_timeout(700)
        olvidar(m)
        m.evaluate("""window.__dicho = []; new MutationObserver((ms) => ms.forEach((x) => x.addedNodes.forEach((n) =>
            n.classList && n.classList.contains('fugaz') && window.__dicho.push(n.textContent)))).observe(document.body, {childList: true})""")

        def escribir(texto):
            for c in texto:
                p.dedos.cdp.send("Input.insertText", {"text": c})
                p.wait_for_timeout(25)
        escrito = ""
        for parte, durante, luego in (("uno", "XY", "abcdefghijklmnopqrstuvwxyz0123456789"),
                                      ("dos", "ZW", "9876543210zyxwvutsrqponmlkjihgfedcba")):
            escribir(parte)
            p.wait_for_timeout(300)
            red.cortar()
            escribir(durante)
            p.wait_for_timeout(1700)
            red.volver()
            escribir(luego)  # sin parar: siempre hay algo esperando en la página cuando llega el aviso
            p.wait_for_timeout(900)
            escrito += parte + durante + luego
        assert "".join(o.get("texto", "?") for o in mandado(m)) == escrito, "la página no se deja nada"
        en_mac = "".join(sim.editor.lineas)
        assert en_mac == escrito.replace("XY", "").replace("ZW", "")
        assert m.evaluate("window.__dicho") == ["Faltan letras en lo que escribiste: revísalo en el Mac"] * 2


def test_un_toque_que_llega_tarde_no_deja_huecos_en_lo_que_se_escribe_despues(navegador):  # noqa: F811
    sim = Apuntado(lineas=[""])
    with con_red(sim) as (base, red), telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        m.tap("#mando-abrir-teclado")
        p.wait_for_timeout(700)
        img = m.locator("#directo").bounding_box()
        red.cortar()
        p.dedos.tocar(*en_el_mac(img, 700, 400))
        p.wait_for_timeout(1750)
        olvidar(m)
        red.volver()
        texto = "abcdefghijklmnopqrstuvwxyz0123456789"
        for c in texto:
            p.dedos.cdp.send("Input.insertText", {"text": c})
            p.wait_for_timeout(25)
        p.wait_for_timeout(700)
        assert sim.clics() == [] and "lo último que tocaste no llegó al Mac" in avisos(m)
        assert "".join(sim.editor.lineas) == "".join(o.get("texto", "?") for o in mandado(m)) == texto


def test_un_toque_durante_un_pegado_largo_no_cae_despues_y_el_enter_que_espera_no_se_pierde(navegador):  # noqa: F811
    sim = Apuntado(lineas=[""])
    with en_marcha(sim) as base, telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        # El toque sale ya y lo tira el puente; el Enter de detrás del texto espera en la página.
        m.evaluate("""PuenteMando.enviar({ t: 'pegar', texto: 'x'.repeat(120) });
                      PuenteMando.enviar({ t: 'clic', fx: .4, fy: .4, b: 1, veces: 1 });
                      PuenteMando.enviar({ t: 'combinacion', atajo: 'enter' });""")
        p.wait_for_timeout(500)
        assert avisos(m) == "Espera: aún se está escribiendo"
        # Y con el Enter esperando, el toque no se guarda detrás de él.
        p.dedos.tocar(*en_el_mac(img, 700, 400))
        m.wait_for_function("window.__enviado.some(([c, d]) => d.includes('enter'))", timeout=8000)
        p.wait_for_timeout(500)
        assert sim.clics() == [] and sim.editor.lineas[:2] == ["x" * 120, ""]
        p.dedos.tocar(*en_el_mac(img, 700, 400))
        p.wait_for_timeout(500)
        assert len(sim.clics()) == 1


def test_con_la_red_viva_pero_muy_lenta_no_se_dice_que_no_hay_conexion(navegador):  # noqa: F811
    sim = Apuntado(lineas=muestras.procedimiento(40))
    with con_red(sim) as (base, red), telefono(navegador, base) as p:
        m, img = usar_el_mac(p)
        p.wait_for_timeout(700)
        cartel = m.locator("#mando-sin-red")
        red.retraso = 1.5
        m.wait_for_selector("#mando-sin-red:not([hidden])", timeout=5000)
        # Hasta que llega la primera respuesta tardía no se distinguen; luego, siempre eso.
        m.wait_for_function("document.querySelector('#mando-sin-red').textContent.includes('muy lenta')", timeout=3000)
        for _ in range(6):
            assert cartel.inner_text() == "La conexión va muy lenta: lo que toques no llega al Mac"
            p.wait_for_timeout(500)
        captura(p, "telefono-conexion-lenta-mac")
        olvidar(m)
        p.dedos.tocar(*en_el_mac(img, 700, 400))
        p.wait_for_timeout(400)
        assert mandado(m) == []
        red.cortar()  # y si deja de contestar del todo, eso
        m.wait_for_function("document.querySelector('#mando-sin-red').textContent.startsWith('Sin conexión')", timeout=5000)
        red.retraso = 0
        red.volver()
        m.wait_for_selector("#mando-sin-red", state="hidden", timeout=6000)


def test_con_la_pausa_entre_teclas_al_maximo_el_enter_tambien_espera(navegador):  # noqa: F811
    """El plazo se echaba con 100 ms por letra, y con 200 ms de pausa cada una tarda 400."""
    sim = Apuntado(lineas=[""])
    with en_marcha(sim) as base, telefono(navegador, base) as p:
        m, _ = usar_el_mac(p)
        # Cambiada con la página ya abierta (desde otro aparato): cuenta la que hay ahora.
        r = p.request.post(base + "/api/ajustes", data={"perfil": {"retardo_tecla_ms": 200}}, headers={"Origin": base})
        assert r.ok, r.text()
        with p.expect_response("**/api/estado"):
            pass
        with p.expect_response("**/api/estado"):
            pass
        m.evaluate("PuenteMando.enviar({ t: 'pegar', texto: 'x'.repeat(20) });")
        m.tap("[data-tecla='enter']")
        m.wait_for_function("window.__enviado.some(([c, d]) => d.includes('enter'))", timeout=15000)
        p.wait_for_timeout(600)
        assert sim.editor.lineas[:2] == ["x" * 20, ""] and avisos(m) == ""
