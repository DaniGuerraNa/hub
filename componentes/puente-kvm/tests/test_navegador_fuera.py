"""El puente completo desde un teléfono, por su puerta de verdad (C-0601 del hub).

Sin dobles entre la página y el puente: el navegador entra por https con el
nombre de la red privada, como con `tailscale serve` (aquí, un TLS propio que
sólo reenvía bytes al puerto de fuera), con la cookie de su alta, y al otro lado
está `fuera.py` preguntándole a un hub de mentira.
"""

import asyncio
import contextlib
import datetime
import ssl
import threading

import pytest

from puente_kvm import config, movil

from .conftest import puerto_libre
from .test_fuera import NOMBRE, TESTIGO, publicado  # noqa: F401 — el puente publicado, con su hub
from .test_navegador_telefono import APUNTAR, INTENTOS, Dedos, captura, en_el_mac, mandado, olvidar, usar_el_mac

playwright = pytest.importorskip("playwright.sync_api")


def certificado(carpeta):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    clave = ec.generate_private_key(ec.SECP256R1())
    nombre = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, NOMBRE)])
    ahora = datetime.datetime.now(datetime.timezone.utc)
    c = (x509.CertificateBuilder().subject_name(nombre).issuer_name(nombre).public_key(clave.public_key())
         .serial_number(1).not_valid_before(ahora - datetime.timedelta(days=1))
         .not_valid_after(ahora + datetime.timedelta(days=1))
         .add_extension(x509.SubjectAlternativeName([x509.DNSName(NOMBRE)]), False).sign(clave, hashes.SHA256()))
    pem = carpeta / "de-prueba.pem"
    pem.write_bytes(c.public_bytes(serialization.Encoding.PEM) + clave.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))
    return pem


@contextlib.contextmanager
def con_tls(pem, destino):
    """Lo que hace `tailscale serve`: quita el TLS y reenvía, sin tocar nada."""
    puerto, bucle, listo = puerto_libre(), asyncio.new_event_loop(), threading.Event()
    contexto = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    contexto.load_cert_chain(pem)

    async def pasar(de, a):
        with contextlib.suppress(OSError, ssl.SSLError):
            while datos := await de.read(65536):
                a.write(datos)
                await a.drain()
        with contextlib.suppress(Exception):
            a.close()

    async def atender(lee, escribe):
        try:
            lee2, escribe2 = await asyncio.open_connection("127.0.0.1", destino)
        except OSError:
            escribe.close()
            return
        await asyncio.gather(pasar(lee, escribe2), pasar(lee2, escribe))

    async def servir():
        servidor = await asyncio.start_server(atender, "127.0.0.1", puerto, ssl=contexto)
        listo.set()
        await parar.wait()
        servidor.close()

    parar = asyncio.Event()

    def correr():
        asyncio.set_event_loop(bucle)
        bucle.run_until_complete(servir())
        for t in asyncio.all_tasks(bucle):
            t.cancel()
        bucle.run_until_complete(asyncio.sleep(0.05))
        bucle.close()

    hilo = threading.Thread(target=correr, daemon=True)
    hilo.start()
    assert listo.wait(5)
    try:
        yield f"https://{NOMBRE}:{puerto}"
    finally:
        bucle.call_soon_threadsafe(parar.set)
        hilo.join(5)


@pytest.fixture(scope="module")
def chromium():
    with playwright.sync_playwright() as pw:
        try:
            nav = pw.chromium.launch(args=[f"--host-resolver-rules=MAP {NOMBRE} 127.0.0.1"])
        except Exception as e:
            pytest.skip(f"sin Chromium para Playwright: {e}")
        yield nav
        nav.close()


@pytest.fixture
def desde_fuera(chromium, publicado, tmp_path):  # noqa: F811
    """El teléfono, con su alta, y el puente al que llega: (página, publicado, dirección)."""
    with con_tls(certificado(tmp_path), publicado.puerto) as url:
        contexto = chromium.new_context(viewport={"width": 412, "height": 915}, device_scale_factor=2, is_mobile=True,
                                        has_touch=True, ignore_https_errors=True)
        contexto.add_cookies([{"name": movil.COOKIE, "value": TESTIGO, "domain": NOMBRE, "path": "/", "secure": True}])
        contexto.add_init_script(APUNTAR)
        p = contexto.new_page()
        p.errores = []
        p.on("pageerror", lambda e: p.errores.append(str(e)))
        p.dedos = Dedos(p)
        try:
            yield p, publicado, url
            assert p.errores == []
        finally:
            contexto.close()


def conectada(p):
    p.wait_for_function("document.querySelector('.xterm-rows').textContent.includes('$')", timeout=15000)


def test_desde_el_telefono_se_usa_el_mac_y_un_arrastre_quieto_aguanta(desde_fuera):
    p, pub, url = desde_fuera
    pub.sim.editor.lineas = ["", ""]
    p.goto(url + "/")
    m, img = usar_el_mac(p)
    # El clic entero llega y pone el cursor; lo tecleado, también al corregirse.
    p.dedos.tocar(*en_el_mac(img, 900, 115))
    p.wait_for_timeout(700)
    assert abs(pub.sim.puntero[0] - 900) < 12 and pub.sim._botones == 0
    m.tap("#mando-abrir-teclado")
    cdp = p.dedos.cdp
    for t in ("h", "ho", "hoa"):
        cdp.send("Input.imeSetComposition", {"text": t, "selectionStart": len(t), "selectionEnd": len(t)})
        p.wait_for_timeout(150)
    cdp.send("Input.insertText", {"text": "hola "})
    m.tap("[data-tecla='backspace']")
    m.tap("[data-tecla='enter']")
    p.wait_for_timeout(500)
    assert pub.sim.editor.lineas[:2] == ["hola", ""]
    m.tap("#mando-abrir-teclado")
    # Un arrastre parado: el puente suelta a los 2 s de no oír nada, y el latido lo evita.
    a, b = en_el_mac(img, 500, 300), en_el_mac(img, 1200, 700)
    p.dedos.poner(a)
    p.dedos.recorrer(a, b)
    p.wait_for_timeout(3600)
    assert pub.sim._botones == 1
    p.dedos.mover((b[0] + 20, b[1]))
    p.wait_for_timeout(200)
    assert pub.sim._botones == 1
    p.dedos.levantar()
    p.wait_for_timeout(300)
    assert pub.sim._botones == 0
    # Y si el teléfono deja de latir (sin cobertura), se suelta solo.
    p.dedos.poner(a)
    p.dedos.recorrer(a, b)
    p.wait_for_timeout(200)
    assert pub.sim._botones == 1
    m.evaluate("window.__mudo = true")  # nada más sale de la página, y la conexión sigue abierta
    p.wait_for_timeout(2700)
    assert pub.sim._botones == 0
    p.dedos.levantar()


def test_la_terminal_cerrada_lleva_al_hub_y_al_abrirla_alli_sigue_sola(desde_fuera):
    p, pub, url = desde_fuera
    pub.hub.terminal = False
    p.goto(url + "/")
    p.tap("#pestana-claude")
    p.wait_for_selector("#terminal-cerrada:not([hidden])")
    assert "cerrada a propósito" in p.locator("#terminal-cerrada").inner_text()
    assert p.locator("#terminal-cerrada-hub").get_attribute("href") == f"https://{NOMBRE}/puente"
    captura(p, "fuera-terminal-cerrada")
    p.wait_for_timeout(2500)
    assert p.evaluate(INTENTOS) == 1
    pub.hub.terminal = True
    conectada(p)
    assert not p.locator("#terminal-cerrada").is_visible()
    p.fill("#escribir-texto", "echo desde-fuera")
    p.tap("#escribir-enviar")
    p.wait_for_function("document.querySelector('.xterm-rows').textContent.split('desde-fuera').length > 2")
    # Se cierra en el hub con la terminal abierta: se corta y se dice.
    pub.hub.terminal = False
    p.wait_for_selector("#terminal-cerrada:not([hidden])", timeout=15000)


def test_quitar_el_aparato_corta_todo_y_lo_dice(desde_fuera):
    p, pub, url = desde_fuera
    pub.hub.terminal = True
    p.goto(url + "/")
    m, _ = usar_el_mac(p)
    p.tap("#pestana-claude")
    conectada(p)
    pub.hub.aparatos.clear()
    p.wait_for_selector("#terminal-cerrada:not([hidden])", timeout=15000)
    assert "ya no puede entrar" in p.locator("#terminal-cerrada").inner_text()
    p.wait_for_selector(".aviso-sin-paso:not([hidden])", timeout=15000)
    assert m.locator("#pantalla.usando").count() == 0
    captura(p, "fuera-aparato-quitado")


def test_si_el_hub_no_contesta_se_reintenta_con_pausas_y_vuelve(desde_fuera):
    p, pub, url = desde_fuera
    pub.hub.terminal = True
    p.goto(url + "/")
    p.wait_for_timeout(500)
    pub.hub.caido = True
    p.tap("#pestana-claude")
    p.wait_for_timeout(6000)
    # A los 500 ms, 1 s, 2 s, 4 s: nunca una detrás de otra.
    assert 2 <= p.evaluate(INTENTOS) <= 5
    assert not p.locator("#terminal-cerrada").is_visible()
    pub.hub.caido = False
    conectada(p)


def test_guardar_ajustes_con_la_terminal_cerrada_no_manda_lo_que_la_pide(desde_fuera):
    p, pub, url = desde_fuera
    pub.hub.terminal = False
    ajustes = config.leer_ajustes()
    direccion = "http://192.168.7.7"
    pub.puente.ajustes["dispositivo"]["url"] = ajustes["dispositivo"]["url"] = direccion
    config.guardar_ajustes(ajustes)
    p.goto(url + "/ajustes")
    # La dirección no sale de casa, y se dice: vacía parecería borrada.
    assert p.locator("#url").input_value() == "" and p.locator("#url").get_attribute("placeholder") == "Oculta desde fuera"
    for campo in ("#url", "#clave_env", "#tipo", "#modelo", "#saltar_permisos"):
        assert p.locator(campo).is_disabled(), campo
    assert p.locator("#retardo").is_enabled()
    avisos = p.locator("[data-sin-terminal]")
    assert all(avisos.nth(i).is_visible() for i in range(avisos.count())) and avisos.count() == 3
    assert avisos.first.locator("a").get_attribute("href") == f"https://{NOMBRE}/puente"
    captura(p, "fuera-ajustes-cerrados")
    p.fill("#retardo", "33")
    with p.expect_response("**/api/ajustes") as r:
        p.tap("#ajustes button[type=submit]")
    assert r.value.status == 200
    assert config.leer_ajustes()["perfil"]["retardo_tecla_ms"] == 33
    # Al abrirla en el hub, se pueden cambiar sin recargar la página.
    p.wait_for_load_state()
    pub.hub.terminal = True
    p.wait_for_function("!document.querySelector('#modelo').disabled", timeout=15000)
    assert not avisos.first.is_visible()
    # Y guardar sin haberla visto no la borra.
    if not p.locator("#url").input_value():
        with p.expect_response("**/api/ajustes") as r:
            p.tap("#ajustes button[type=submit]")
        assert r.value.status == 200
    assert config.leer_ajustes()["dispositivo"]["url"] == direccion


def test_al_llegar_la_imagen_los_botones_del_telefono_no_se_mueven(desde_fuera):
    p, pub, url = desde_fuera
    pub.puente.movil.poner(encendido=True, completo=False)
    p.route("**/movil/pantalla.jpg*", lambda r: (p.wait_for_timeout(400), r.continue_()))
    p.goto(url + "/movil", wait_until="domcontentloaded")
    donde = "document.querySelector('#movil-completo-encender').getBoundingClientRect().top"
    antes = p.evaluate(donde)
    assert p.locator("#movil-imagen").is_hidden()
    p.wait_for_selector("#movil-imagen:not([hidden])")
    p.wait_for_timeout(100)
    assert abs(p.evaluate(donde) - antes) <= 2


def test_del_telefono_que_solo_mira_se_pasa_al_puente_completo(desde_fuera):
    p, pub, url = desde_fuera
    pub.puente.movil.poner(encendido=True, completo=False)
    pub.hub.terminal = False
    p.goto(url + "/movil")
    captura(p, "fuera-movil")
    p.tap("#movil-completo-encender")
    p.wait_for_selector("#movil-completo-motivo:not([hidden])")
    assert p.locator("#movil-completo-motivo").inner_text() == movil.TERMINAL_CERRADA
    pub.hub.terminal = True
    p.wait_for_timeout(300)
    for _ in range(20):  # el hub se recuerda unos segundos
        p.tap("#movil-completo-encender")
        p.wait_for_timeout(700)
        if p.locator("#movil-abrir-completo").count():
            break
    p.tap("#movil-abrir-completo")
    p.wait_for_selector("#pestana-mac")
    assert pub.puente.movil.completo is True
    olvidar(p)
    assert mandado(p) == []
