"""Escribir en la terminal de Trabajo con el dedo, en un Chromium de verdad.

El teclado de un teléfono no manda teclas: va cambiando el texto de una caja
mientras compone la palabra. Eso sólo existe en un navegador, y aquí se emula
con las órdenes de composición de Chromium (`Input.imeSetComposition`), sobre
un hub y un tmux propios. 🔴 No es un Android: lo que haga cada teclado de
verdad hay que verlo en un teléfono.

Necesita Playwright (grupo `navegador`), como `test_pantallas_navegador.py`.
"""

from __future__ import annotations

import os
import subprocess
import time
from contextlib import contextmanager

import pytest

from hub import mirar, tmux
from test_pantallas_navegador import _con_tmux, hub_sembrado  # noqa: F401  (fixture)

pytestmark = [pytest.mark.navegador, _con_tmux]

CAJA = "document.querySelector('.xterm-helper-textarea')"


def _tmux(*args: str, entrada: str | None = None) -> str:
    """El servidor propio que dejó `_sembrar`, nunca el de quien ejecuta."""
    assert os.environ["HUB_TMUX_SOCKET"].startswith("hub-pantallas-")
    return subprocess.run([*tmux.orden_base(), *args], capture_output=True, text=True, input=entrada,
                          check=True, timeout=10).stdout.strip()


@pytest.fixture
def trabajo(hub_sembrado):  # noqa: F811
    """Abre `/trabajo` en una ventana con una bash limpia y apunta lo que sale por el socket."""
    from playwright.sync_api import sync_playwright
    base, _ = hub_sembrado
    _tmux("new-session", "-d", "-s", "prueba", "-x", "100", "-y", "30", "env PS1='$ ' bash --norc --noprofile")
    with sync_playwright() as pw:
        navegador = pw.chromium.launch(executable_path=str(mirar.cual_linux()), headless=True,
                                       args=["--no-sandbox", "--disable-gpu"])

        @contextmanager
        def abrir(ancho: int = 390, previo: str = ""):
            movil = ancho < 900
            contexto = navegador.new_context(viewport={"width": ancho, "height": 844}, is_mobile=movil,
                                             has_touch=movil, locale="es-ES")
            if previo:
                contexto.add_init_script(previo)
            pagina = contexto.new_page()
            pagina.salida, pagina.errores = [], []
            pagina.on("pageerror", lambda e: pagina.errores.append(str(e)))
            pagina.on("websocket", lambda ws: ws.on("framesent", lambda d: pagina.salida.append(
                d.decode("utf-8", "replace") if isinstance(d, bytes) else d)))
            pagina.goto(base + "/trabajo?session=prueba&ventana=0", wait_until="load")
            pagina.wait_for_function(
                "(document.querySelector('#marco .xterm-rows')?.textContent || '').includes('$')", timeout=15_000)
            pagina.wait_for_timeout(500)
            pagina.cdp = contexto.new_cdp_session(pagina)
            pagina.salida.clear()
            yield pagina
            assert not pagina.errores, pagina.errores
            contexto.close()

        try:
            yield abrir
        finally:
            navegador.close()


def _bytes(pagina) -> list[str]:
    """Lo tecleado: los mensajes de tamaño y de ventana van en JSON por el mismo socket."""
    return [x for x in pagina.salida if not x.startswith("{")]


def _tecla(pagina, cual: str) -> None:
    pagina.evaluate(f"document.querySelector('#teclas [data-tecla={cual}]').click()")


def _componer(pagina, *pasos: str) -> None:
    """Una palabra a medias, como la va escribiendo el teclado de un teléfono."""
    for t in pasos:
        pagina.cdp.send("Input.imeSetComposition", {"text": t, "selectionStart": len(t), "selectionEnd": len(t)})


# ── lo que no puede cambiar ──────────────────────────────────────────────────

@pytest.mark.parametrize("ancho", [390, 1200])
def test_sin_encender_nada_la_terminal_manda_lo_mismo_y_se_queda_con_el_foco(trabajo, ancho):
    """Escrito antes de tocar nada (C-0639, C-0640): los bytes, el foco y la
    caja de xterm con el teclado, el pegado y la barra, en el teléfono y en
    una PC con ratón. Las teclas de la barra existen en las dos anchuras; en la
    PC no se ven."""
    with trabajo(ancho) as pagina:
        assert pagina.evaluate(f"document.activeElement === {CAJA}")
        pagina.keyboard.type("echo hola")
        pagina.keyboard.press("Enter")
        pagina.keyboard.press("ArrowUp")
        pagina.keyboard.press("Control+c")
        pagina.evaluate(f"""() => {{
          const d = new DataTransfer(); d.setData('text/plain', 'a\\nb ñ');
          {CAJA}.dispatchEvent(new ClipboardEvent('paste', {{ clipboardData: d, bubbles: true, cancelable: true }})); }}""")
        for cual in ("esc", "ctrl-c", "tab", "shift-tab", "arriba", "abajo", "izquierda", "derecha", "enter"):
            _tecla(pagina, cual)
        pagina.wait_for_timeout(200)
        assert _bytes(pagina) == [
            *"echo hola", "\r", "\x1bOA", "\x03", "\x1b[200~a\rb ñ\x1b[201~",
            "\x1b", "\x03", "\t", "\x1b[Z", "\x1b[A", "\x1b[B", "\x1b[D", "\x1b[C", "\r"]
        assert pagina.evaluate(f"document.activeElement === {CAJA}")
        assert pagina.evaluate(f"{CAJA}.inputMode") == ""
        assert pagina.locator("#teclas").is_visible() is (ancho == 390)


# ── la barra, a media palabra (C-0640) ───────────────────────────────────────

@pytest.mark.parametrize("cual,secuencia", [("enter", "\r"), ("tab", "\t"), ("arriba", "\x1b[A"), ("esc", "\x1b")])
def test_la_palabra_a_medias_sale_antes_que_la_tecla_de_la_barra(trabajo, cual, secuencia):
    """Salía `\\r` y después la palabra, que caía en la línea siguiente."""
    with trabajo() as pagina:
        _componer(pagina, "ho", "hol", "hola")
        assert _bytes(pagina) == []       # aún la está escribiendo
        _tecla(pagina, cual)
        pagina.wait_for_timeout(200)
        assert _bytes(pagina) == ["hola", secuencia]
        # Vacía: una corrección posterior no arrastra la línea de antes.
        assert pagina.evaluate(f"{CAJA}.value") == ""
        assert pagina.evaluate(f"document.activeElement === {CAJA}")   # el teclado sigue abierto


def test_tras_la_tecla_se_sigue_escribiendo_sin_repetir_ni_comerse_nada(trabajo):
    with trabajo() as pagina:
        _componer(pagina, "echo")
        _tecla(pagina, "enter")
        _tecla(pagina, "enter")           # dos toques seguidos, en su orden
        pagina.wait_for_timeout(200)
        _componer(pagina, "a", "ad", "adiós")
        pagina.cdp.send("Input.insertText", {"text": "adiós"})   # el teclado la da por buena
        pagina.wait_for_timeout(100)
        _tecla(pagina, "enter")
        pagina.wait_for_timeout(200)
        assert _bytes(pagina) == ["echo", "\r", "\r", "adiós", "\r"]


# ── el cuadro de texto (C-0639, decisión 551) ────────────────────────────────

ENCENDIDO = "localStorage.setItem('hub.cuadroTexto', 'true')"
VISIBLE = """() => Object.fromEntries(['cuadro-term', 'teclado-directo', 'cuadro-interruptor'].map(id => {
  const e = document.getElementById(id); return [id, getComputedStyle(e).display !== 'none' && !e.hidden]; }))"""


def _enviar(pagina, texto: str) -> dict:
    """Escribe en el cuadro, pulsa Enviar y espera a que se vacíe o diga por qué no."""
    pagina.locator("#cuadro-texto").fill(texto)
    pagina.locator("#cuadro-enviar").click()
    pagina.wait_for_function("""() => !document.getElementById('cuadro-texto').value
                                      || !document.getElementById('aviso-cuadro').hidden""", timeout=12_000)
    return pagina.evaluate("""() => ({ queda: document.getElementById('cuadro-texto').value,
      aviso: document.getElementById('aviso-cuadro').hidden ? '' : document.querySelector('[data-aviso-cuadro]').textContent })""")


def _correr(orden: str, espera: str = "") -> None:
    """Teclea una orden en la ventana de prueba, por tmux."""
    _tmux("send-keys", "-t", "prueba:0", "-l", orden)
    _tmux("send-keys", "-t", "prueba:0", "Enter")
    time.sleep(0.6)
    if espera:
        assert espera in _tmux("capture-pane", "-p", "-t", "prueba:0")


def test_en_una_pc_con_raton_no_hay_cuadro_ni_encendido(trabajo):
    """La preferencia puesta y todo: con ratón no existe, y la caja de xterm sigue como estaba."""
    with trabajo(1200, ENCENDIDO) as pagina:
        assert not any(pagina.evaluate(VISIBLE).values())
        assert pagina.evaluate(f"document.activeElement === {CAJA} && {CAJA}.inputMode") == ""
        pagina.keyboard.type("ls")
        pagina.wait_for_timeout(100)
        assert _bytes(pagina) == ["l", "s"]


def test_se_enciende_en_el_menu_se_recuerda_y_se_apaga(trabajo):
    with trabajo() as pagina:
        assert pagina.evaluate(VISIBLE) == {"cuadro-term": False, "teclado-directo": False, "cuadro-interruptor": True}
        filas = "document.querySelectorAll('#marco .xterm-rows > div').length"
        antes = pagina.evaluate(filas)
        pagina.locator(".menu-sesion > summary").click()
        pagina.locator("#cuadro-interruptor").click()
        pagina.wait_for_timeout(500)
        assert pagina.evaluate(VISIBLE) == {"cuadro-term": True, "teclado-directo": True, "cuadro-interruptor": True}
        assert pagina.evaluate("localStorage.getItem('hub.cuadroTexto')") == "true"
        assert pagina.evaluate(f"{CAJA}.inputMode") == "none"      # tocar la terminal no saca el teclado
        assert pagina.evaluate("document.documentElement.scrollWidth") <= 390
        assert antes - 6 <= pagina.evaluate(filas) < antes
        pagina.locator(".menu-sesion > summary").click()
        pagina.locator("#cuadro-interruptor").click()
        pagina.wait_for_timeout(500)
        assert not pagina.evaluate(VISIBLE)["cuadro-term"]
        assert pagina.evaluate(f"{CAJA}.inputMode") == "" and pagina.evaluate(filas) == antes


def test_enviar_llega_entero_a_una_shell_y_no_se_lleva_el_foco(trabajo):
    """Con la corrección del teclado de por medio: sale lo que se ve en el cuadro."""
    with trabajo(previo=ENCENDIDO) as pagina:
        pagina.locator("#cuadro-texto").click()
        _componer(pagina, "ec", "echo")
        pagina.cdp.send("Input.insertText", {"text": "echo "})
        _componer(pagina, "ño", "ñandú")           # aún a medias cuando se pulsa Enviar
        assert _bytes(pagina) == []
        pagina.locator("#cuadro-enviar").click()
        pagina.wait_for_timeout(1200)
        assert _bytes(pagina) == ["\x1b[200~echo ñandú\x1b[201~", "\r"]
        assert "\nñandú" in _tmux("capture-pane", "-p", "-t", "prueba:0")
        assert pagina.evaluate("document.activeElement.id") == "cuadro-texto"
        _tecla(pagina, "arriba")                    # las teclas, siempre a la terminal
        pagina.wait_for_timeout(200)
        assert _bytes(pagina)[-1] == "\x1b[A"
        assert pagina.evaluate("document.activeElement.id") == "cuadro-texto"


@pytest.mark.parametrize("orden,texto,dice", [
    ("read -s clave", "mi-secreto", "contraseña"),
    ("printf '\\033[?1049h'; python3 -c 'import time, tty; tty.setraw(0); time.sleep(60)'", "dd", "toda la pantalla"),
    ("cat", "ñ" * 2100, "se cortaría"),
    ("seq 500 | less -X", "status", "No conozco el programa"),     # «s» y un nombre: guardaría un archivo
    ("", "uno\ndos", "cada renglón"),
])
def test_lo_que_no_es_para_un_mensaje_no_sale(trabajo, orden, texto, dice):
    if orden:
        _tmux("kill-session", "-t", "prueba")
        _tmux("new-session", "-d", "-s", "prueba", "-x", "100", "-y", "30", "env PS1='$ ' bash --norc --noprofile")
    with trabajo(previo=ENCENDIDO) as pagina:
        if orden:
            _correr(orden)
        r = _enviar(pagina, texto)
        assert dice in r["aviso"] and r["queda"] == texto
        assert _bytes(pagina) == []


def test_una_contrasena_se_escribe_con_el_teclado_directo(trabajo):
    with trabajo(previo=ENCENDIDO) as pagina:
        _correr("read -s clave; echo son ${#clave}")
        assert "contraseña" in _enviar(pagina, "x")["aviso"]
        pagina.locator("#aviso-cuadro [data-teclado-directo]").click()
        assert not pagina.evaluate(VISIBLE)["cuadro-term"] and pagina.evaluate(VISIBLE)["teclado-directo"]
        assert pagina.evaluate(f"document.activeElement === {CAJA} && {CAJA}.inputMode") == ""
        pagina.keyboard.type("abc")
        _tecla(pagina, "enter")
        pagina.wait_for_timeout(500)
        assert "son 3" in _tmux("capture-pane", "-p", "-t", "prueba:0")
        pagina.locator("#teclado-directo").click()
        assert pagina.evaluate(VISIBLE)["cuadro-term"]
        assert pagina.evaluate("document.activeElement.id") == "cuadro-texto"
        assert "abc" not in pagina.evaluate("JSON.stringify(localStorage)")


def test_con_el_historial_abierto_el_mensaje_llega_igual(trabajo):
    with trabajo(previo=ENCENDIDO) as pagina:
        _correr("for i in $(seq 200); do echo $i; done", "200")
        _tmux("copy-mode", "-e", "-t", "prueba:0")
        _tmux("send-keys", "-X", "-N", "60", "-t", "prueba:0", "scroll-up")
        assert _enviar(pagina, "echo tras el historial") == {"queda": "", "aviso": ""}
        pagina.wait_for_timeout(300)
        assert "\ntras el historial" in _tmux("capture-pane", "-p", "-t", "prueba:0")


def test_cada_ventana_se_queda_con_su_borrador(trabajo):
    _tmux("new-window", "-d", "-t", "prueba", "env PS1='$ ' bash --norc --noprofile")
    with trabajo(previo=ENCENDIDO) as pagina:
        cuadro = pagina.locator("#cuadro-texto")
        cuadro.fill("echo para la cero")
        pagina.locator("#ventanas [data-ir='1']").first.click()
        assert cuadro.input_value() == ""
        assert _enviar(pagina, "echo para la uno") == {"queda": "", "aviso": ""}
        pagina.locator("#ventanas [data-ir='0']").first.click()
        assert cuadro.input_value() == "echo para la cero"
        assert "para la uno" in _tmux("capture-pane", "-p", "-t", "prueba:1")
        assert "para la" not in _tmux("capture-pane", "-p", "-t", "prueba:0")


_ESPIA = ENCENDIDO + """; window.__ws = []; const W = WebSocket;
  window.WebSocket = class extends W { constructor(...a) { super(...a); window.__ws.push(this); } };"""


def test_tras_un_corte_el_mensaje_va_a_la_ventana_que_se_ve(trabajo):
    """🔴 Medido: al reconectar volvía a la primera, y dos renglones para un
    agente se ejecutaron en la bash de esa otra ventana."""
    _tmux("new-window", "-d", "-t", "prueba", "env PS1='$ ' bash --norc --noprofile")
    with trabajo(previo=_ESPIA) as pagina:
        pagina.locator("#ventanas [data-ir='1']").first.click()
        pagina.wait_for_timeout(400)
        cuantas = "window.__ws.filter(w => w.url.includes('/ws/terminal')).length"
        assert pagina.evaluate(cuantas) == 1
        pagina.evaluate("window.__ws.find(w => w.url.includes('/ws/terminal')).close()")
        pagina.wait_for_function(cuantas + " === 2 && document.getElementById('estado').textContent === ''", timeout=10_000)
        pagina.wait_for_timeout(500)
        assert _enviar(pagina, "echo tras el corte") == {"queda": "", "aviso": ""}
        pagina.wait_for_timeout(300)
        assert "\ntras el corte" in _tmux("capture-pane", "-p", "-t", "prueba:1")
        assert "tras el corte" not in _tmux("capture-pane", "-p", "-t", "prueba:0")


@pytest.mark.parametrize("ancho", [390, 1200])
def test_la_pestana_que_se_toca_mientras_conecta_es_la_que_se_ensena(trabajo, ancho):
    """Con la conexión a medias, el cambio de pestaña no le llegaba a nadie: la página
    decía una ventana y lo tecleado iba a otra."""
    _tmux("new-window", "-d", "-t", "prueba", "env PS1='$ ' bash --norc --noprofile")
    with trabajo(ancho, _ESPIA) as pagina:
        term = "window.__ws.filter(w => w.url.includes('/ws/terminal'))"
        pagina.evaluate("""() => { const W = window.WebSocket;
          window.WebSocket = class extends W { constructor(...a) { super(...a);
            if (this.url.includes('/ws/terminal')) queueMicrotask(() => {
              window.__estaba = this.readyState;
              document.querySelector("#ventanas [data-ir='1']").click(); }); } }; }""")
        pagina.evaluate(term + ".at(-1).close()")
        pagina.wait_for_function(term + ".length === 2 && document.getElementById('estado').textContent === ''", timeout=10_000)
        pagina.wait_for_timeout(700)
        assert pagina.evaluate("window.__estaba") == 0
        espejos = [l.split()[1] for l in _tmux("list-windows", "-a", "-F", "#{session_name} #{window_index} #{window_active}")
                   .splitlines() if l.startswith("hub-prueba") and l.endswith(" 1")]
        assert espejos == ["1"]


def test_si_la_barra_de_tmux_lleva_a_otra_ventana_el_mensaje_no_se_escribe_alli(trabajo):
    """Tocar «1:bash» en la barra cambia lo que se ve, y la pestaña sigue diciendo la 0."""
    _tmux("new-window", "-d", "-t", "prueba", "env PS1='$ ' bash --norc --noprofile")
    for lado in ("status-left", "status-right"):
        _tmux("set-option", "-g", lado, "")
    with trabajo(previo=ENCENDIDO) as pagina:
        barra = pagina.locator("#marco .xterm-rows > div").last
        letra = pagina.evaluate("""() => {
          const c = document.createElement('canvas').getContext('2d');
          const e = getComputedStyle(document.querySelector('#marco .xterm-rows'));
          c.font = `${e.fontSize} ${e.fontFamily}`; return c.measureText('0').width; }""")
        sitio = barra.bounding_box()
        pagina.touchscreen.tap(sitio["x"] + (barra.text_content().index("1:bash") + 1) * letra + 2,
                               sitio["y"] + sitio["height"] / 2)
        pagina.wait_for_timeout(700)
        espejo = [l for l in _tmux("list-windows", "-a", "-F", "#{session_name} #{window_index} #{window_active}").splitlines()
                  if l.startswith("hub-prueba") and l.endswith(" 1")]
        assert espejo and espejo[0].split()[1] == "1"          # de verdad enseña la otra
        pagina.salida.clear()
        r = _enviar(pagina, "echo barra")
        assert "otra ventana" in r["aviso"] and r["queda"] == "echo barra"
        assert _bytes(pagina) == []
        # Lo que dice el aviso funciona: tocar la pestaña, y sale.
        pagina.locator("#ventanas [data-ir='0']").first.click()
        pagina.wait_for_timeout(400)
        assert _enviar(pagina, "echo barra") == {"queda": "", "aviso": ""}
        pagina.wait_for_timeout(300)
        assert "\nbarra" in _tmux("capture-pane", "-p", "-t", "prueba:0")
        assert "barra" not in _tmux("capture-pane", "-p", "-t", "prueba:1")


def test_lo_dictado_va_al_cuadro_y_con_teclado_directo_a_la_terminal(trabajo):
    dictar = """async () => {
      HubGrabar.puede = () => true; HubGrabar.calentar = () => {};
      HubGrabar.grabar = async () => ({ terminado: Promise.resolve(new Blob(['x'])), parar() {} });
      HubGrabar.subir = async () => ({ ok: true, texto: 'lo dictado' });
      document.querySelector('#teclas [data-dictar]').click();
      await new Promise(r => setTimeout(r, 300)); }"""
    with trabajo(previo=ENCENDIDO) as pagina:
        pagina.locator("#cuadro-texto").fill("antes")
        pagina.evaluate(dictar)
        assert pagina.locator("#cuadro-texto").input_value() == "antes lo dictado"
        assert "pulsa Enviar" in pagina.locator("#estado").text_content()
        assert _bytes(pagina) == []
        pagina.locator("#teclado-directo").click()
        pagina.evaluate(dictar)
        assert _bytes(pagina) == ["\x1b[200~lo dictado\x1b[201~"]


def test_a_pantalla_completa_el_cuadro_y_las_teclas_quedan_sobre_el_teclado(trabajo):
    """El pie se coloca a mano, y crece con lo escrito: ni tapa la terminal ni se
    mete debajo del teclado (430 px a la vista, corridos 200)."""
    with trabajo(previo=ENCENDIDO) as pagina:
        pagina.locator(".menu-sesion > summary").click()
        pagina.locator("#pantalla-completa").click()
        pagina.wait_for_function("!!document.fullscreenElement")
        pagina.evaluate("""() => {
          Object.defineProperty(visualViewport, 'height', { configurable: true, get: () => 430 });
          Object.defineProperty(visualViewport, 'offsetTop', { configurable: true, get: () => 200 });
          visualViewport.dispatchEvent(new Event('resize')); }""")
        for texto in ("", "uno\ndos\ntres\ncuatro\ncinco\nseis"):
            pagina.locator("#cuadro-texto").fill(texto)
            pagina.wait_for_timeout(400)
            c = pagina.evaluate("""() => Object.fromEntries(['marco', 'cuadro-term', 'teclas'].map(id => {
              const r = document.getElementById(id).getBoundingClientRect(); return [id, [r.top, r.bottom]]; }))""")
            assert c["marco"][0] == pytest.approx(200, abs=1), c
            assert c["marco"][1] == pytest.approx(c["cuadro-term"][0], abs=1), c
            assert c["cuadro-term"][1] == pytest.approx(c["teclas"][0], abs=1), c
            assert c["teclas"][1] == pytest.approx(630, abs=1), c


# Un agente de mentira con el cuadro de Claude Code: pinta lo pegado, lo manda con
# un Enter suelto y, tras la palabra «permiso», enseña un menú con el pie partido.
_AGENTE = r"""
import os, sys, tty
tty.setraw(0)
caja, historia, menu, pegando = '', [], False, False
def pintar():
    raya = '─' * 40
    lineas = historia[-12:]
    if menu: lineas += [raya, '¿Lo hago?', '❯ 1. Sí', '  2. No', '', 'Enter to select · ↑/↓ to navigate · Esc', 'to cancel']
    else: lineas += [raya, *('❯ ' + caja).split('\n'), raya]
    sys.stdout.write('\x1b[H\x1b[2J' + '\r\n'.join(lineas))
    if not menu: sys.stdout.write('\x1b[A\r' + '\x1b[%dC' % len(('❯ ' + caja).split('\n')[-1]))
    sys.stdout.flush()
pintar()
while True:
    d = os.read(0, 65536).decode('utf-8', 'replace')
    while d:
        if d.startswith('\x1b[200~'): pegando, d = True, d[6:]; continue
        if d.startswith('\x1b[201~'): pegando, d = False, d[6:]; continue
        c, d = d[0], d[1:]
        if menu:
            if not pegando and c in '12\r': historia.append('elegido ' + repr(c)); menu = False
        elif c == '\r' and not pegando:
            historia.append('recibido ' + repr(caja)); menu = 'permiso' in caja; caja = ''
        else: caja += '\n' if c == '\r' else c
    pintar()
"""


def test_a_un_agente_le_llega_el_mensaje_entero_y_con_un_menu_solo_un_numero(trabajo, tmp_path):
    guion = tmp_path / "agente.py"
    guion.write_text(_AGENTE, encoding="utf-8")
    with trabajo(previo=ENCENDIDO) as pagina:
        # Pide el pegado con marcas, como el de verdad: sin eso tmux se las quita.
        _correr(f"printf '\\033[?2004h'; exec -a claude python3 {guion}", "❯")
        pantalla = lambda: _tmux("capture-pane", "-p", "-J", "-t", "prueba:0")
        assert _enviar(pagina, "uno\n\ntres, y pide permiso") == {"queda": "", "aviso": ""}
        pagina.wait_for_timeout(300)
        assert "recibido 'uno\\n\\ntres, y pide permiso'" in pantalla()
        r = _enviar(pagina, "espera, no lo hagas")
        assert "preguntando algo" in r["aviso"] and r["queda"] == "espera, no lo hagas"
        assert "elegido" not in pantalla()
        assert _enviar(pagina, "2") == {"queda": "", "aviso": ""}
        pagina.wait_for_timeout(300)
        assert "elegido '2'" in pantalla()
