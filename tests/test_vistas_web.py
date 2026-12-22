"""Las vistas nuevas, servidas de verdad por FastAPI.

No sustituye al arnés de JavaScript —un HTTP 200 no detecta un script que
revienta al arrancar (regla dura 11)— pero sí atrapa lo que el arnés no ve:
plantillas rotas, contextos incompletos y endpoints que fallan al montarse.
"""

from __future__ import annotations

import re

import pytest
from fastapi.testclient import TestClient

from hub import busqueda, db, interfaz, servicios, snapshotter, tmux, web


@pytest.fixture
def cliente(tmp_path, monkeypatch):
    """Una app apuntando a una base de pruebas, sin tocar la real."""
    ruta = tmp_path / "hub.db"

    def conexion_de_pruebas():
        con = db.conectar(ruta)
        db.inicializar(con)
        return con

    monkeypatch.setattr(web, "conexion", conexion_de_pruebas)
    con = conexion_de_pruebas()
    con.execute(
        """INSERT INTO proyecto (id, nombre, asiento, estado_ref)
           VALUES ('demo','Demo','/tmp/demo','ESTADO.md')"""
    )
    con.execute(
        """INSERT INTO repo (proyecto_id, ruta, rama, sin_push, regimen, sucios,
                             worktrees, repo_comun, head, medido_en)
           VALUES ('demo','/tmp/demo','dev',250,'sin-upstream',0,1,'/tmp/demo/.git','abc','2026-08-28')"""
    )
    con.execute(
        """INSERT INTO servicio (contenedor, proyecto_id, imagen, estado, detalle, medido_en)
           VALUES ('demo-postgres','demo','pg','running','Up 2h','2026-08-28')"""
    )
    con.execute(
        """INSERT INTO servicio (contenedor, proyecto_id, imagen, estado, detalle, medido_en)
           VALUES ('huerfano','','x','exited','Exited','2026-08-28')"""
    )
    con.execute(
        """INSERT INTO conexion (alias, host, proposito, referencia_secreto, puntero_ok)
           VALUES ('vps','h','pruebas','~/.ssh/config#vps',1)"""
    )
    busqueda.reindexar(con)
    con.close()
    return TestClient(web.app)


@pytest.mark.parametrize(
    "ruta", ["/", "/respaldo", "/servicios", "/conexiones", "/inventario",
             "/contexto", "/consumo"]
)
def test_todas_las_vistas_responden(cliente, ruta):
    assert cliente.get(ruta).status_code == 200


def test_el_respaldo_muestra_los_commits_en_riesgo(cliente):
    cuerpo = cliente.get("/respaldo").text
    assert "250" in cuerpo and "sin push" in cuerpo


def test_el_panorama_avisa_de_lo_que_no_esta_respaldado(cliente):
    """Es el hallazgo que originó el hub: va arriba del todo, no escondido."""
    assert "250 commits sin respaldo" in cliente.get("/").text


def test_los_servicios_marcan_lo_que_no_tiene_dueno(cliente):
    cuerpo = cliente.get("/servicios").text
    assert "huerfano" in cuerpo and "sin dueño" in cuerpo


def test_las_conexiones_avisan_de_que_nunca_se_guarda_el_secreto(cliente):
    assert "nunca guarda el secreto" in cliente.get("/conexiones").text


def test_la_vista_de_proyecto_trae_estado_capa_repos_y_servicios(cliente):
    cuerpo = cliente.get("/proyecto/demo").text
    assert "sin capa base" in cuerpo
    assert "demo-postgres" in cuerpo
    assert "250" in cuerpo


def test_un_estado_largo_se_lee_entero_desplegandolo_en_la_ficha(cliente, tmp_path):
    """Se cortaba a media palabra y sin forma de leer el resto (C-0353): el
    resumen acaba en «…» y el texto entero va dentro de un `<details>`."""
    asiento = tmp_path / "largo"
    asiento.mkdir()
    largo = " ".join(f"palabra{i}" for i in range(120))
    (asiento / "ESTADO.md").write_text(f"## Estado\n\n{largo}\n\n## Bloqueado por\n\nnada\n", encoding="utf-8")
    con = web.conexion()
    con.execute("INSERT INTO proyecto (id, nombre, asiento, estado_ref) VALUES ('largo','Largo',?,'ESTADO.md')",
                (str(asiento),))
    con.commit()
    con.close()

    cuerpo = cliente.get("/proyecto/largo").text

    desplegable = re.search(r"<details[^>]*>\s*<summary>Leer entero</summary>(.*?)</details>", cuerpo, re.S)
    assert desplegable and largo in desplegable.group(1)
    assert "palabra119" not in cuerpo.replace(desplegable.group(0), "")   # fuera, sólo el resumen
    assert cuerpo.count("<summary>Leer entero</summary>") == 1            # «nada» no se despliega


def test_cada_entrada_del_indice_de_proyecto_tiene_su_seccion(cliente):
    """El índice y las secciones se escriben en sitios distintos de la plantilla.

    Un `{% if %}` mal cerrado deja una entrada del menú apuntando a una sección
    que no se renderizó: el enlace no hace nada y la página se queda en blanco
    sin ningún error. Aquí se comprueba que cuadran, y de paso que no sobra
    ningún `</section>`.
    """
    cuerpo = cliente.get("/proyecto/demo").text
    del_indice = set(re.findall(r'data-sec="([a-z]+)"', cuerpo))
    presentes = set(re.findall(r'<section class="seccion" id="sec-([a-z]+)"', cuerpo))
    assert del_indice == presentes
    assert cuerpo.count("</section>") == len(presentes)


def test_la_vista_de_consumo_sin_medicion_lo_dice_en_vez_de_reventar(cliente):
    """Es lo que se ve antes del primer ciclo lento, y también si `~/.claude` no
    existe. Una pantalla en blanco no distingue «todavía no» de «está roto»."""
    r = cliente.get("/consumo")
    assert r.status_code == 200
    assert "Todavía no hay ninguna medición" in r.text


def _sembrar_consumo(cliente, con_ruta, **extra):
    con = db.conectar(con_ruta)
    filas = extra.get("filas") or [
        ("demo", "/tmp/demo", "2026-08-20", "claude-opus-5", 10, 2, 300, 9000, 500),
        (None, "/tmp/suelto", "2026-08-21", "claude-opus-5", 3, 1, 100, 2000, 200),
    ]
    for f in filas:
        con.execute(
            """INSERT INTO consumo (proyecto_id, ruta, dia, modelo, peticiones,
                                    entrada, escritura, lectura, salida, razonado,
                                    razonadas, desde, hasta, medido_en)
               VALUES (?,?,?,?,?,?,?,?,?,0,0,?,?,'2026-09-10T00:00:00')""",
            (*f, f"{f[2]}T09:00:00.000Z", f"{f[2]}T21:00:00.000Z"))
    con.close()


def test_la_vista_de_consumo_pinta_la_grafica_y_las_categorias(cliente, tmp_path):
    """🔴 La gráfica es SVG servido por el servidor, sin una línea de JavaScript:
    se comprueba que los rectángulos están en el HTML. Una gráfica que sólo
    existe si arranca un script es una pantalla que se puede quedar en blanco
    sin decirlo, y eso ya pasó una vez en este hub."""
    _sembrar_consumo(cliente, tmp_path / "hub.db")
    r = cliente.get("/consumo")
    assert r.status_code == 200
    assert r.text.count("<rect") >= 2, "la gráfica no pintó ninguna columna"
    assert "var(--serie-1)" in r.text, "la rampa de tono no se está usando"
    for etiqueta in ("Dominio", "Tipo", "Estado", "Modelo"):
        assert etiqueta in r.text


def test_la_vista_de_consumo_dice_su_ventana_ANTES_que_las_cifras(cliente, tmp_path):
    """🔴 Claude Code poda a los 30 días. El aviso va encima porque debajo ya se
    han leído las cifras, y un número grande sin su ventana se lee como total."""
    _sembrar_consumo(cliente, tmp_path / "hub.db")
    texto = cliente.get("/consumo").text
    assert texto.index("no el histórico") < texto.index("peticiones a la API")


def test_la_vista_de_consumo_no_habla_de_dinero(cliente, tmp_path):
    """Regla dura 13: la tabla de precios cambia sola y no se puede verificar."""
    _sembrar_consumo(cliente, tmp_path / "hub.db")
    texto = cliente.get("/consumo").text
    for moneda in ("€", "USD", "$", "coste estimado"):
        assert moneda not in texto


def test_la_ficha_de_un_proyecto_trae_su_consumo_con_su_parte_del_total(
    cliente, tmp_path
):
    """Es lo que se pidió: verlo en los proyectos, no sólo en su pantalla."""
    _sembrar_consumo(cliente, tmp_path / "hub.db")
    r = cliente.get("/proyecto/demo")
    assert r.status_code == 200
    assert "de todo lo gastado" in r.text
    assert "<rect" in r.text
    # La ventana también aquí: quien entra por la ficha no pasó por /consumo.
    assert "poda su registro" in r.text


def test_un_proyecto_sin_consumo_no_ofrece_esa_seccion(cliente):
    """Igual que repos y servicios: una sección vacía es ruido con forma de dato."""
    assert "de todo lo gastado" not in cliente.get("/proyecto/demo").text


def test_el_indice_y_las_secciones_cuadran_TAMBIEN_con_consumo(cliente, tmp_path):
    """🔴 El test de arriba corre sobre un proyecto sin consumo, así que la
    entrada nueva del índice no llegaba a renderizarse y no se comprobaba nada de
    ella. El caso que hay que cubrir es justo el que la enseña: el índice y la
    sección se escriben a 100 líneas de distancia en la misma plantilla, y un
    `{% if %}` con condición distinta en cada sitio deja un enlace que no lleva a
    ninguna parte y no da ningún error."""
    _sembrar_consumo(cliente, tmp_path / "hub.db")
    cuerpo = cliente.get("/proyecto/demo").text
    del_indice = set(re.findall(r'data-sec="([a-z]+)"', cuerpo))
    presentes = set(re.findall(r'<section class="seccion" id="sec-([a-z]+)"', cuerpo))
    assert "consumo" in del_indice
    assert del_indice == presentes
    assert cuerpo.count("</section>") == len(presentes)


def test_un_proyecto_sin_repos_ni_servicios_no_ofrece_esas_secciones(cliente):
    """Un menú con entradas muertas es peor que un menú corto."""
    con = web.conexion()
    con.execute("INSERT INTO proyecto (id, nombre) VALUES ('pelado','Pelado')")
    con.commit()
    cuerpo = cliente.get("/proyecto/pelado").text
    assert set(re.findall(r'data-sec="([a-z]+)"', cuerpo)) == {"estado", "paneles", "slots"}


def test_la_busqueda_devuelve_destinos(cliente):
    datos = cliente.get("/api/buscar?q=demo").json()
    assert any(r["url"] == "/proyecto/demo" for r in datos)


def test_la_busqueda_acota_el_limite_que_llega_por_la_url(cliente):
    """Un `limite` de la URL es entrada de usuario: no puede pedir 10 000 filas."""
    assert cliente.get("/api/buscar?q=demo&limite=99999").status_code == 200
    assert cliente.get("/api/buscar?q=demo&limite=-5").status_code == 200


def test_la_api_de_lectura_expone_lo_mismo_que_la_ui(cliente):
    """Decisión 25: el futuro MCP se monta sobre esto, no sobre las plantillas."""
    assert cliente.get("/api/respaldo").json()["commits_sin_respaldo"] == 250
    assert cliente.get("/api/servicios").json()["total"] == 2
    assert cliente.get("/api/conexiones").json()[0]["alias"] == "vps"
    assert "campos" in cliente.get("/api/estado/demo").json()


def test_una_accion_de_docker_no_permitida_se_rechaza_con_mensaje(cliente):
    respuesta = cliente.post(
        "/api/servicio/accion", json={"contenedor": "demo-postgres", "accion": "rm"}
    ).json()
    assert respuesta["ok"] is False and "no permitida" in respuesta["error"]


def test_parar_un_contenedor_llega_a_docker_con_su_nombre_exacto(cliente, monkeypatch):
    """Nunca en lote y nunca por patrón: un `docker stop $(docker ps -q)` es el
    accidente que esta pantalla existe para prevenir."""
    llamadas = []
    monkeypatch.setattr(servicios, "accionar", lambda c, a: llamadas.append((c, a)))
    monkeypatch.setattr(servicios, "escanear", lambda con, p: 0)

    respuesta = cliente.post(
        "/api/servicio/accion", json={"contenedor": "demo-postgres", "accion": "stop"}
    ).json()
    assert respuesta["ok"] is True
    assert llamadas == [("demo-postgres", "stop")]


def test_el_contexto_se_sirve_tambien_en_crudo_para_pegarlo(cliente):
    """La costura del asistente y del MCP: el mismo dato, sin plantilla."""
    respuesta = cliente.get("/api/contexto?formato=md")
    assert respuesta.status_code == 200
    assert "# Estado del sistema" in respuesta.text
    assert cliente.get("/api/contexto").json()["respaldo"]["commits_sin_respaldo"] == 250


def test_la_paleta_esta_disponible_en_todas_las_pantallas(cliente):
    """Vive en `base.html` porque su valor está en responder desde cualquier sitio."""
    for ruta in ("/", "/respaldo", "/servicios", "/inventario"):
        assert "/static/paleta.js" in cliente.get(ruta).text


# ── el latido de la vista de trabajo ──────────────────────────────────────────

def test_el_pulso_responde_sin_notas_que_pedir(cliente):
    """La página lo llama en cada vuelta, también cuando no hay ninguna nota."""
    r = cliente.get("/api/trabajo/pulso")
    assert r.status_code == 200
    # Sin muestreo, lo de soltar ventanas muertas va a None, no a []: una lista
    # vacía haría que la página las soltara todas (C-0234).
    assert r.json() == {"slots": {}, "notas": {}, "paneles": None, "ventanas": None, "servidor": None}


def test_el_pulso_ignora_lo_que_no_sea_un_id(cliente):
    """`notas` viene de la URL. Aunque lo escriba la propia página, no se pasa
    a una consulta sin mirarlo."""
    r = cliente.get("/api/trabajo/pulso?notas=1,,x,'; DROP TABLE slot;--,2")
    assert r.status_code == 200
    assert r.json()["notas"] == {}  # ninguno de esos slots existe
    assert cliente.get("/api/trabajo/pulso").status_code == 200


def test_lanzar_un_slot_sin_tmux_lo_dice_en_pantalla(cliente, monkeypatch):
    """Regla dura 21: lo que falla en tmux se dice, no se traga."""
    from hub import slots, tmux

    def revienta(*a, **k):
        raise tmux.TmuxNoDisponible("error connecting to /tmp/tmux-1000/default")

    monkeypatch.setattr(slots, "abrir", revienta)
    r = cliente.post("/slot/1/abrir", data={"proyecto_id": "demo", "destino": "/trabajo?slot=1"},
                     follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"].startswith("/trabajo?slot=1&aviso=")
    pagina = cliente.get(r.headers["location"])
    assert "No se pudo abrir la ventana" in pagina.text
    assert "error connecting" in pagina.text


# ── un slot sin ventana no toma prestada la terminal de otro ──────────────────
#
# Lo vio él, y es el mismo defecto que el de la bandeja por otra puerta: *«test2
# está en sin organizar pero también está en personal-test en test-formato»*.
#
# La vista tenía un respaldo —«si no hay sesión, enseña la primera que haya»—
# pensado para entrar a /trabajo sin pedir nada. Con un slot pedido a mano y sin
# ventana abierta también se disparaba: la barra decía «test-formato» y debajo
# corría la terminal de `114`, una ventana suelta de otra carpeta. Y como esa
# misma ventana sale en la bandeja como no vinculada, acababa en dos sitios a la
# vez diciendo cosas contrarias.

@pytest.fixture
def cliente_con_tmux(cliente, monkeypatch):
    """Hay tmux y hay sesiones, pero ninguna es de este slot."""
    from hub import terminal

    monkeypatch.setattr(
        terminal, "sesiones_disponibles",
        lambda: [{"session": "114", "paneles": 1}, {"session": "otra", "paneles": 1}],
    )
    monkeypatch.setattr(web.api, "ventana_activa", lambda s: 0)
    # Un slot de verdad y sin ninguna ventana: es el caso entero.
    con = web.conexion()
    con.execute(
        """INSERT INTO slot (id, proyecto_id, nombre, ruta, status, creado_en)
           VALUES (1,'demo','test-formato','/tmp/demo','activo','2026-09-08')"""
    )
    con.commit()
    con.close()
    return cliente


def _sesion_que_carga(html: str) -> str:
    return re.search(r"const SESION = (\"[^\"]*\"|null);", html).group(1)


def test_un_slot_sin_ventana_no_carga_la_sesion_de_otro(cliente_con_tmux):
    """🔴 El defecto: la barra decía un slot y la terminal era de otra cosa."""
    html = cliente_con_tmux.get("/trabajo?slot=1").text
    assert _sesion_que_carga(html) == '""'
    assert '"114"' not in _sesion_que_carga(html)


def test_un_slot_sin_ventana_lo_dice_y_ofrece_abrirla(cliente_con_tmux):
    """No basta con no mentir: el hueco necesita salida, o es una pantalla muerta."""
    html = cliente_con_tmux.get("/trabajo?slot=1").text
    assert '<div class="slot-vacio">' in html
    assert "no tiene ninguna ventana abierta" in html
    assert 'action="/slot/1/abrir"' in html


def test_entrar_sin_pedir_nada_sigue_enseñando_la_primera_sesion(cliente_con_tmux):
    """El respaldo sigue valiendo donde se escribió: sin slot no hay qué mentir."""
    html = cliente_con_tmux.get("/trabajo").text
    assert _sesion_que_carga(html) == '"114"'
    assert '<div class="slot-vacio">' not in html


def test_una_sesion_pedida_a_mano_se_respeta(cliente_con_tmux):
    html = cliente_con_tmux.get("/trabajo?session=otra").text
    assert _sesion_que_carga(html) == '"otra"'


def test_un_slot_que_ya_no_existe_no_deja_la_pantalla_muerta(cliente_con_tmux):
    """La página pudo quedarse abierta y el slot borrarse desde otra pestaña.

    Sin nombre en la barra no hay nada que contradecir, así que ahí el respaldo
    de enseñar la primera sesión sigue siendo lo correcto — y lo contrario sería
    una pantalla en blanco sin explicación.
    """
    html = cliente_con_tmux.get("/trabajo?slot=9999").text
    assert _sesion_que_carga(html) == '"114"'
    assert '<div class="slot-vacio">' not in html


# ── cerrar una ventana desde el raíl ──────────────────────────────────────────
#
# Petición suya: *«los sin organizar y en general cualquier ventana no permiten
# cerrarlas cuando sólo tienen una terminal, debería poder descartar lo que no
# necesito»*. Y era literal: la × de las pestañas se escondía con
# `ventanas.length > 1`, o sea justo en las sesiones de una sola ventana, que es
# la forma de casi todo lo que se acumula en la bandeja. Desde el hub no había
# ningún camino para cerrarlas.

@pytest.fixture
def con_panel(cliente, monkeypatch):
    """Un panel real en la base, para que la acción tenga de dónde sacar la ventana."""
    con = web.conexion()
    con.execute("INSERT INTO snapshot (id, tomado_en, server_pid) VALUES (1,'2026-09-08',100)")
    con.execute(
        """INSERT INTO panel (snapshot_id, pane_id, session, window_idx, pane_idx,
                              cwd, titulo, comando, etiqueta)
           VALUES (1,'%7','ctd-api',0,0,'/tmp/demo','node','node','node · dev')"""
    )
    con.commit()
    con.close()
    cerradas = []
    monkeypatch.setattr(tmux, "cerrar_ventana_de", lambda p, s: cerradas.append((p, s)) or True)
    muestras = []
    monkeypatch.setattr(snapshotter, "un_ciclo", lambda con: muestras.append(1))
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    return cliente, cerradas, muestras


def _cerrar(cliente, **extra):
    datos = {"pane_id": "%7", "accion": "cerrar_ventana", "destino": "/trabajo", "servidor": "100"}
    return cliente.post("/panel/accion", data={**datos, **extra}, follow_redirects=False)


def test_cerrar_va_por_el_panel_y_el_servidor_con_el_que_se_pinto(con_panel):
    """Decisión 396: ni sesión ni índice, que se mueven solos mientras el HTML
    espera abierto y cerrar la ventana equivocada no tiene deshacer."""
    cliente, cerradas, _ = con_panel
    r = _cerrar(cliente)
    assert r.status_code in (302, 303)
    assert cerradas == [("%7", "100")]
    assert "aviso=" not in r.headers["location"]


def test_tras_cerrar_se_mira_tmux_antes_de_volver(con_panel):
    """C-0227: sin la muestra, la página a la que se vuelve seguía enseñando la
    ventana hasta 20 s; se pulsaba otra vez y no se sabía si había cerrado."""
    cliente, _, muestras = con_panel
    _cerrar(cliente)
    assert muestras == [1]


def test_una_ventana_que_ya_estaba_cerrada_se_dice_sin_ser_un_error(con_panel, monkeypatch):
    """El segundo clic sobre una fila vieja: tmux no encuentra el panel."""
    cliente, _, muestras = con_panel
    monkeypatch.setattr(tmux, "cerrar_ventana_de", lambda p, s: False)
    destino = _cerrar(cliente).headers["location"]
    assert "ya%20estaba%20cerrada" in destino and "fugaz=1" in destino
    assert muestras == [1]


def test_si_tmux_se_reinicio_no_se_cierra_y_pide_recargar(con_panel, monkeypatch):
    """Los `%N` se reutilizan al reiniciar tmux: el de la página puede ser
    hoy otra ventana."""
    cliente, _, muestras = con_panel

    def otro_servidor(p, s):
        raise tmux.ServidorDistinto("otro")

    monkeypatch.setattr(tmux, "cerrar_ventana_de", otro_servidor)
    destino = _cerrar(cliente).headers["location"]
    assert "rec%C3%A1rgala" in destino and "fugaz=1" not in destino
    assert muestras == []


def test_si_tmux_falla_se_dice_y_no_se_traga(con_panel, monkeypatch):
    """Regla dura 21. Un `except: pass` aquí es un botón que no hace nada."""
    cliente, _, _ = con_panel

    def revienta(p, s):
        raise RuntimeError("no hay servidor de tmux")

    monkeypatch.setattr(tmux, "cerrar_ventana_de", revienta)
    r = _cerrar(cliente)
    assert "aviso=" in r.headers["location"]
    assert "no%20se%20pudo" in r.headers["location"].lower()


def test_si_la_muestra_falla_despues_la_ventana_cuenta_como_cerrada(con_panel, monkeypatch):
    """Ya está cerrada: un fallo al volver a mirar no puede decir «no se cerró»."""
    cliente, cerradas, _ = con_panel

    def revienta(con):
        raise RuntimeError("registro roto")

    monkeypatch.setattr(snapshotter, "un_ciclo", revienta)
    r = _cerrar(cliente)
    assert cerradas == [("%7", "100")] and "aviso=" not in r.headers["location"]


def test_si_tmux_falla_al_renombrar_se_dice_en_vez_de_dar_500(con_panel, monkeypatch):
    """C-0107: cerrar ya lo atrapaba y renombrar no, así que un tmux caído
    daba un 500 desnudo al renombrar desde el panorama."""
    cliente, _, _ = con_panel

    def revienta(s, i, nombre):
        raise RuntimeError("no hay servidor de tmux")

    monkeypatch.setattr(tmux, "renombrar_ventana", revienta)
    r = cliente.post(
        "/panel/accion",
        data={"pane_id": "%7", "accion": "renombrar_ventana", "nombre": "api", "destino": "/trabajo"},
        follow_redirects=False,
    )
    assert r.status_code in (302, 303)
    assert "no%20se%20pudo%20renombrar" in r.headers["location"].lower()


def test_si_tmux_no_puede_cambiar_de_ventana_en_la_terminal_se_dice(monkeypatch, capsys):
    """C-0107: el canal de control de la terminal se tragaba el fallo de tmux
    junto con el JSON mal formado (regla dura 21). Lo segundo se ignora; lo
    primero, al registro."""
    def revienta(espejo, indice):
        raise RuntimeError("no such window: 9")

    monkeypatch.setattr(tmux, "seleccionar_ventana", revienta)
    web._control_de_terminal(None, "hub-work-abc", '{"accion": "ventana", "indice": 9}')
    assert "hub-work-abc" in capsys.readouterr().out
    web._control_de_terminal(None, "hub-work-abc", "esto no es json")
    assert capsys.readouterr().out == ""


# ── /inventario, filtrado por proyecto: sus kits ──────────────────────────────

def test_inventario_de_un_consumidor_lista_sus_kits(cliente):
    """Servido de verdad: que la función acierte no basta si la vista no la usa.

    Era justo el hueco — `api.kits_de` no existía y la vista filtraba por su
    cuenta comparando ids de kit con ids de proyecto.
    """
    con = web.conexion()
    con.execute("INSERT INTO proyecto (id, nombre, tipo) VALUES ('orq','Kit de orquestación','kit')")
    con.execute(
        """INSERT INTO dependencia (kit_id, consumidor_id, origen, destino, estado)
           VALUES ('orq','demo','metodo/m.md','docs/m.md','igual')"""
    )
    con.commit()
    con.close()

    html = cliente.get("/inventario?proyecto=demo&ver=kits").text
    # 🔴 Se mira la TARJETA, no el nombre suelto. La primera versión de este test
    # comprobaba `"Kit de orquestación" in html` y pasaba con el filtro roto: ese
    # nombre también sale en el desplegable de proyectos, que lista todos. Un
    # test verde que no distingue el arreglo del defecto es peor que no tenerlo.
    assert '<div class="kit-cab">' in html, "no se pintó ninguna tarjeta de kit"
    assert "<strong>Demo</strong>" in html, "la tarjeta no trae a este consumidor"


def test_un_proyecto_sin_kits_no_dice_que_no_tengas_ninguno(cliente):
    """«Todavía no tienes ningún kit» mientras hay siete sería mentir sobre el
    hub entero: lo que pasa es que ESTE proyecto no declara ninguno."""
    con = web.conexion()
    con.execute("INSERT INTO proyecto (id, nombre, tipo) VALUES ('orq','Kit','kit')")
    con.commit()
    con.close()

    html = cliente.get("/inventario?proyecto=demo&ver=kits").text
    assert "no declara ningún kit" in html
    assert "Todavía no tienes ningún kit" not in html
    assert '<div class="kit-cab">' not in html


def test_pedir_una_ventana_en_una_sesion_muerta_da_un_motivo_legible(cliente):
    """El error crudo de tmux trae la línea de comandos entera, que no es lo que
    hay que leer en un cuadro de diálogo. Y este caso es el que pasa: cerrar la
    última ventana de un slot mata la sesión."""
    r = cliente.post("/api/sesion/no-existe-esta-sesion/ventanas", json={})
    datos = r.json()
    assert datos["ok"] is False
    assert "ya no existe en tmux" in datos["error"]
    assert "new-window" not in datos["error"]


# ── Mensajes programados ────────────────────────────────────────────────────


def test_programar_un_mensaje_de_punta_a_punta(cliente):
    cliente.post("/api/slot", json={"proyecto_id": "demo", "nombre": "back",
                                    "ruta": "/tmp/demo"})
    r = cliente.post("/api/programado", json={
        "slot_id": 1, "texto": "empieza por los tests",
        "cuando": "2026-09-12T09:00:00-06:00"})
    assert r.json()["ok"] is True, r.json()

    lista = cliente.get("/api/programados").json()
    assert [m["texto"] for m in lista] == ["empieza por los tests"]
    assert lista[0]["cuando"] == "2026-09-12T15:00:00+00:00"
    assert lista[0]["slot_nombre"] == "back"


def test_una_hora_sin_zona_se_rechaza_con_su_motivo(cliente):
    """🔴 El servidor no supone la zona. Suponerla mal no da error en ninguna
    parte: da un mensaje entregado seis horas tarde."""
    cliente.post("/api/slot", json={"proyecto_id": "demo", "nombre": "back",
                                    "ruta": "/tmp/demo"})
    r = cliente.post("/api/programado", json={
        "slot_id": 1, "texto": "hola", "cuando": "2026-09-12T09:00:00"})

    datos = r.json()
    assert datos["ok"] is False and "zona horaria" in datos["error"]


def test_programar_sobre_un_slot_que_no_existe_lo_dice_sin_reventar(cliente):
    r = cliente.post("/api/programado", json={
        "slot_id": 999, "texto": "hola", "cuando": "2026-09-12T09:00:00Z"})
    datos = r.json()
    assert datos["ok"] is False and "999" in datos["error"]


def test_cancelar_dos_veces_lo_dice_en_vez_de_callar(cliente):
    cliente.post("/api/slot", json={"proyecto_id": "demo", "nombre": "back",
                                    "ruta": "/tmp/demo"})
    ident = cliente.post("/api/programado", json={
        "slot_id": 1, "texto": "hola", "cuando": "2026-09-12T09:00:00Z"}).json()["id"]

    assert cliente.post(f"/api/programado/{ident}/cancelar").json()["ok"] is True
    segunda = cliente.post(f"/api/programado/{ident}/cancelar").json()
    assert segunda["ok"] is False and "ya no estaba pendiente" in segunda["error"]


def test_tras_lanzar_un_slot_la_pagina_ya_lo_ve_abierto(cliente, tmp_path):
    """🔴 21-oct: el estado del slot sale del último muestreo, que puede tener
    20 s. Se volvía a una página que lo pintaba «cerrado» con su «Lanzar», se
    pulsaba otra vez y cada pulsación abría otra ventana. Con tmux de verdad
    (el servidor aparte de los tests)."""
    from hub import api, tmux

    con = web.conexion()
    con.execute("INSERT INTO slot (proyecto_id, nombre, ruta, creado_en) "
                "VALUES ('demo','lanzado',?,'2026-10-21')", (str(tmp_path),))
    slot_id = con.execute("SELECT id FROM slot WHERE nombre='lanzado'").fetchone()[0]
    con.close()
    try:
        r = cliente.post(f"/slot/{slot_id}/abrir",
                         data={"proyecto_id": "demo", "session": "lanzar-prueba",
                               "destino": f"/trabajo?slot={slot_id}"},
                         follow_redirects=False)
        assert r.status_code == 303 and "aviso=" not in r.headers["location"]

        con = web.conexion()
        snap = api.snapshot_actual(con)
        atados = con.execute("SELECT COUNT(*) FROM panel WHERE snapshot_id=? AND slot_id=?",
                             (snap["id"], slot_id)).fetchone()[0]
        con.close()
        assert atados == 1
        html = cliente.get(r.headers["location"]).text
        # Ni «Lanzar» otra vez; sí su ventana colgada de él, con «+ Ventana»
        # para abrir otra a propósito (decisión 291).
        assert '<div class="lanzar-slot">' not in html
        assert '<div class="ventanas-slot">' in html and "+ Ventana" in html
    finally:
        for s in ("lanzar-prueba", "demo"):
            if tmux.existe_sesion(s):
                tmux._correr(["kill-session", "-t", f"={s}"])


def test_el_boton_lanzar_se_apaga_al_pulsarlo(cliente, tmp_path):
    """Un «Lanzar» es una ventana por pulsación: el segundo clic no llega."""
    con = web.conexion()
    con.execute("INSERT INTO slot (proyecto_id, nombre, ruta, creado_en) "
                "VALUES ('demo','boton',?,'2026-10-21')", (str(tmp_path),))
    con.close()
    for pagina in ("/proyecto/demo", "/trabajo?slot=1"):
        html = cliente.get(pagina).text
        assert 'action="/slot/1/abrir" class="enlinea" data-una-vez="Abriendo…"' in html, pagina


def test_una_imagen_pegada_en_la_terminal_aterriza_en_intercambio(cliente):
    """Y nunca en el proyecto: el hub no escribe en carpetas ajenas."""
    from hub import intercambio

    r = cliente.post("/api/terminal/adjuntar", data={"pegado": "1"},
                     files={"archivo": ("image.png", b"\x89PNG", "image/png")})
    ruta = r.json()["ruta"]
    assert r.json()["ok"] and ruta.startswith(str(intercambio.carpeta()))
    assert ruta.rsplit("/", 1)[-1].startswith("pegado-") and ruta.endswith(".png")

    soltada = cliente.post("/api/terminal/adjuntar",
                           files={"archivo": ("../../.ssh/captura de hoy.png", b"x", "image/png")})
    assert soltada.json()["ruta"] == str(intercambio.carpeta() / "captura-de-hoy.png")

    vacia = cliente.post("/api/terminal/adjuntar", files={"archivo": ("a.png", b"", "image/png")})
    assert vacia.status_code == 400 and not vacia.json()["ok"]


def test_marcar_que_un_slot_vuelve_se_ve_en_el_rail_y_en_la_cabecera(cliente, tmp_path):
    con = web.conexion()
    con.execute("INSERT INTO slot (id, proyecto_id, nombre, ruta, creado_en) "
                "VALUES (5,'demo','back',?,'2026-10-22')", (str(tmp_path),))
    con.close()
    antes = cliente.get("/trabajo?slot=5").text
    # C-0480: en la cabecera es una marca junto al nombre, que se esconde si
    # no lo es, y en el «⋯» el interruptor «Reabrir al encender».
    assert re.search(r'data-marca-vuelve[^>]*\shidden>', antes)
    assert re.search(r'id="vuelve"[^>]*role="switch"[^>]*aria-checked="false"', antes)
    assert 'class="marca-vuelve"' not in antes

    r = cliente.post("/api/slot/5/restaurar", json={"restaurar": True})
    assert r.json() == {"ok": True, "restaurar": True}

    despues = cliente.get("/trabajo?slot=5").text
    assert re.search(r'data-marca-vuelve[^>]*>', despues)
    assert not re.search(r'data-marca-vuelve[^>]*\shidden>', despues)
    assert re.search(r'id="vuelve"[^>]*aria-checked="true"', despues)
    assert 'class="marca-vuelve"' in despues
    assert cliente.post("/api/slot/999/restaurar", json={"restaurar": True}).status_code == 404


def test_reabrir_los_slots_persistentes_no_se_ofrece_si_ya_tienen_ventana(cliente, tmp_path):
    """C-0299: tras un reinicio tmux devuelve las ventanas solo, y el botón,
    ofrecido igual, las duplicaba con un clic."""
    con = web.conexion()
    con.execute("INSERT INTO slot (id, proyecto_id, nombre, ruta, restaurar, creado_en) "
                "VALUES (5,'demo','back',?,1,'2026-10-22')", (str(tmp_path),))
    con.close()
    assert "Reabrir tus slots persistentes" in cliente.get("/").text

    con = web.conexion()
    con.execute("INSERT INTO snapshot (id, tomado_en, server_pid) VALUES (1,'2026-11-12T10:00:00+00:00',7)")
    con.execute("INSERT INTO panel (snapshot_id, pane_id, session, window_idx, pane_idx, cwd, comando, slot_id) "
                "VALUES (1,'%1','work',0,0,?,'bash',5)", (str(tmp_path),))
    con.close()
    assert "Reabrir tus slots persistentes" not in cliente.get("/").text


def test_la_terminal_sabe_que_cierre_significa_no_reintentes(cliente):
    """El 4404 lo pone `web.py` y lo lee el script: cambiado en un solo lado no
    falla nada, se queda reintentando. Se comprueba en el HTML servido porque
    el arnés de node se salta donde node no está instalado."""
    html = cliente.get("/trabajo?session=work").text
    for codigo in (web.CIERRE_SIN_SESION, web.CIERRE_SIN_APARATO, web.CIERRE_TERMINAL_CERRADA):
        assert f"ev.code === {codigo}" in html


def test_la_documentacion_de_fastapi_no_se_sirve_porque_la_carga_de_un_cdn(cliente):
    """C-0178: `/api/docs` y `/redoc` traen Swagger y Redoc de jsdelivr, y aquí
    nada se carga de un CDN. El esquema queda, que es lo que leen los scripts."""
    for ruta in ("/api/docs", "/docs", "/redoc"):
        assert cliente.get(ruta).status_code == 404, ruta
    assert "/api/contexto" in cliente.get("/openapi.json").json()["paths"]


def test_las_cifras_de_las_plantillas_salen_de_consumo_y_no_de_una_copia():
    """`web.py` llevaba su propia `millones`, idéntica y sin uso (C-0108): la
    plantilla usa la de `consumo`, y la copia era la que se iba a arreglar el
    día que alguien buscara el formateador en la web."""
    from hub import consumo
    assert web.plantillas.env.globals["millones"] is consumo.millones
    assert not hasattr(web, "millones"), "copia de consumo.millones en web.py"


def test_la_web_no_se_arranca_a_mitad_del_modulo():
    """`if __name__ == "__main__"` estaba antes de las rutas del secretario
    (C-0108): `python -m hub.web` habría servido sin ellas. La web se arranca
    con `uvicorn hub.web:app` (el servicio y `arrancar.sh`), que importa el
    módulo entero antes de servir."""
    from pathlib import Path
    texto = Path(web.__file__).read_text(encoding="utf-8")
    assert '__name__ == "__main__"' not in texto


def test_no_queda_la_api_de_recuperacion_sin_consumidor():
    """`/api/recuperacion` no la pedía ninguna página ni test (C-0108): la
    recuperación se ve en el panorama, que la lee de `api` al pintar."""
    assert "/api/recuperacion" not in {getattr(r, "path", "") for r in web.app.routes}


def test_sin_docker_servicios_no_ofrece_accionar_ni_dice_corriendo(cliente, monkeypatch):
    """C-0293: la lectura guardada se enseña como lo que se vio, con su fecha,
    y ningún botón de arrancar, parar o reiniciar queda activo."""
    monkeypatch.setattr(servicios, "disponible", lambda: False)
    html = cliente.get("/servicios").text
    assert "Docker no está instalado en este entorno" in html
    assert "última lectura buena" in html
    botones = re.findall(r"<button[^>]*accion-svc[^>]*>", html)
    assert botones and all("disabled" in b for b in botones)
    assert "de 2 corriendo" not in html
    assert 'class="cuenta">1<' not in html, "el raíl seguía contando el contenedor"


# ── C-0300: una dirección que no lleva a nada lo dice en una página del hub ──


def test_una_direccion_que_no_existe_da_una_pagina_del_hub_y_no_json_en_ingles(cliente):
    r = cliente.get("/no-existe", headers={"accept": "text/html,application/xhtml+xml"})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("text/html")
    assert "Aquí no hay nada" in r.text and "/no-existe" in r.text
    assert 'href="/talleres"' in r.text, "sin el raíl no hay por dónde seguir"
    assert "Not Found" not in r.text


def test_a_la_api_y_a_los_estaticos_se_les_sigue_contestando_como_siempre(cliente):
    assert cliente.get("/api/no-existe", headers={"accept": "text/html"}).json() == {"detail": "Not Found"}
    r = cliente.get("/static/no-existe.js")
    assert r.status_code == 404 and "Aquí no hay nada" not in r.text


def test_un_proyecto_que_no_existe_vuelve_al_panorama_diciendolo(cliente):
    r = cliente.get("/proyecto/no-existe", follow_redirects=False)
    assert r.status_code == 303
    assert "aviso=" in r.headers["location"]
    destino = cliente.get(r.headers["location"]).text
    assert "No hay ningún proyecto «no-existe»" in destino


# ── estructura accesible (C-0347) ─────────────────────────────────────────────

def _primer_control(html: str) -> str:
    """La primera etiqueta enfocable del cuerpo: la que alcanza el primer Tab."""
    cuerpo = html.split("<body", 1)[1]
    return re.search(r"<(?:a|button|input|select|textarea|summary)\b[^>]*>", cuerpo).group(0)


def _estructura(html: str) -> None:
    assert html.count("<main") == 1 and '<main id="contenido"' in html
    assert re.search(r"<h1[\s>]", html), "sin h1"
    primero = _primer_control(html)
    assert 'class="saltar"' in primero and 'href="#contenido"' in primero, primero


@pytest.mark.parametrize("ruta", ["/", "/respaldo", "/servicios", "/conexiones", "/inventario"])
def test_cada_pantalla_tiene_un_main_un_h1_y_el_salto_como_primer_tab(cliente, ruta):
    """Medido en Panorama: ningún `main`, ningún `h1` y diez tabuladores por el
    raíl antes de llegar a «Buscar» (C-0347)."""
    _estructura(cliente.get(ruta).text)


def test_trabajo_tiene_un_solo_main_y_su_h1(cliente_con_tmux):
    """Su `<main class="centro">` era el único del hub; con el de la base
    serían dos, y una página tiene uno."""
    _estructura(cliente_con_tmux.get("/trabajo").text)


def test_el_rail_se_nombra_y_marca_la_pantalla_en_la_que_estas(cliente):
    html = cliente.get("/respaldo").text
    rail = html.split('<nav class="rail-global"')[1].split("</nav>")[0]
    assert 'aria-label="Secciones del hub"' in rail.split(">", 1)[0]
    marcadas = re.findall(r"<a [^>]*aria-current=\"page\"[^>]*>", rail)
    assert len(marcadas) == 1 and 'href="/respaldo"' in marcadas[0], marcadas


def test_la_paleta_tiene_nombre(cliente):
    html = cliente.get("/respaldo").text
    assert re.search(r'<dialog class="dlg paleta" id="paleta" aria-label="[^"]+"', html)
    assert re.search(r'<input type="text" id="paleta-q"[^>]*aria-label="[^"]+"', html)


# ── El porqué de cada pantalla, plegado (C-0399, UI-49) ─────────────────────

@pytest.mark.parametrize("ruta, porque", [
    ("/canal", "Esto no es un canal para mandar instrucciones"),
    ("/conexiones", "El hub nunca guarda el secreto"),
    ("/servicios", "docker stop $(docker ps -q)"),
    ("/consumo", "convertir tokens a dinero"),
])
def test_el_porque_de_la_pantalla_va_plegado_bajo_una_linea_y_no_como_primera_tarjeta(cliente, ruta, porque):
    """Servía la primera vez y luego empujaba el contenido: en Canal y
    Conexiones ocupaba la primera pantalla del teléfono. Queda una línea, y
    el texto largo detrás de «¿Por qué así?»."""
    html = cliente.get(ruta).text
    plegados = re.findall(r'<details class="porque">(.*?)</details>', html, re.S)
    assert len(plegados) == 1, ruta
    resumen, _, largo = plegados[0].partition("</summary>")
    assert "¿Por qué así?" in resumen and porque not in resumen
    assert porque in largo.replace("&#39;", "'").replace("&amp;", "&")
    assert html.count(porque) == 1, "el porqué no se repite fuera del plegable"


# ── Una acción principal por región (C-0402, UI-39) ─────────────────────────

def _con_cta(nodo) -> bool:
    """Si el trozo de plantilla pinta un `.cta` por sí mismo."""
    from jinja2 import nodes
    for n in nodo.find_all((nodes.TemplateData, nodes.Const)):
        texto = n.data if isinstance(n, nodes.TemplateData) else n.value
        if isinstance(texto, str) and re.search(r'class="[^"]*\bcta\b|^\s*cta\b|\scta\s*$', texto):
            return True
    return False


#: Lo que sí puede repetirse por fila: el «Guardar» de renombrar en su sitio,
#: que está oculto hasta que se edita UNA fila.
CTA_POR_FILA_ADMITIDA = {"nombre_editable"}


def test_lo_que_se_repite_por_fila_no_es_la_accion_principal():
    """`.cta` es «lo siguiente que hay que hacer». Repetida en cada fila —46
    en Pendientes con datos de verdad, «Aprobar» en cada solicitud— deja de
    decirlo; lo de cada fila es `.aceptar`. Mira el árbol de cada plantilla:
    un `.cta` dentro de un `for`, o una macro con `.cta` llamada desde uno."""
    from jinja2 import Environment, nodes
    entorno = Environment()
    # Por ruta y no por nombre: `base.html` y `nueva/base.html` chocaban en la
    # clave y la de siempre no se miraba (tras la revisión de C-0402).
    raiz = web._AQUI / "templates"
    arboles = {str(a.relative_to(raiz)): entorno.parse(a.read_text(encoding="utf-8"))
               for a in sorted(raiz.rglob("*.html"))}
    # La nueva viaja (C-0454); si a una copia le faltaran sus plantillas, se exige la de siempre.
    esperadas = {"base.html", "nueva/base.html"} if interfaz.disponible() else {"base.html"}
    assert esperadas <= set(arboles)
    con_cta = {m.name for arbol in arboles.values() for m in arbol.find_all(nodes.Macro)
               if _con_cta(m)} - CTA_POR_FILA_ADMITIDA
    culpables = []
    for nombre, arbol in arboles.items():
        for bucle in arbol.find_all(nodes.For):
            if any(_con_cta(n) for n in bucle.body):
                culpables.append(f"{nombre}:{bucle.lineno} .cta dentro del bucle")
            for llamada in bucle.find_all(nodes.Call):
                quien = llamada.node
                nombre_llamado = getattr(quien, "attr", None) or getattr(quien, "name", None)
                if nombre_llamado in con_cta:
                    culpables.append(f"{nombre}:{llamada.lineno} {nombre_llamado}() con .cta en un bucle")
    assert not culpables, culpables


def test_encolar_es_la_accion_principal_del_orquestador(cliente):
    html = cliente.get("/orquestador").text
    assert re.search(r'<button class="[^"]*\bcta\b[^"]*">Encolar</button>', html), "Encolar salía gris"
