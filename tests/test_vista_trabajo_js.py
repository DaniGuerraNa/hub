"""Ejecuta de verdad el JavaScript de la vista de trabajo.

Existe por un fallo real: `let ws` estaba declarado después de la función que lo
lee durante el arranque, así que la zona muerta temporal abortaba el script
entero y el terminal se quedaba en negro. Comprobar el HTTP 200 no lo detectó —
la página se servía perfecta y el navegador moría al ejecutarla.
"""

from __future__ import annotations

import json

import pytest

from arnes_js import MICROFONO_VIVO, ejecutar, script_de, script_estatico
from hub import web

CONTEXTO = {
    "session": "work",
    "ventana": 1,
    "slot": {"id": 7, "nombre": "back", "ruta": "/tmp/demo", "nota": "pendiente", "abierto": True},
    "slot_id": 7,
    "proyectos": [
        {"id": "demo", "nombre": "Demo", "paneles_abiertos": 2,
         "slots": [{"id": 7, "nombre": "back", "ruta": "/tmp/demo"}]}
    ],
    "sesiones": [{"session": "work", "paneles": 3, "etiquetas": []}],
    "paneles": [],
    "ancho_completo": True,
    "seccion": "trabajo",
    # Sin esto el script sale con `ev.code === )` y node no lo parsea: el hueco
    # se ve aquí como error de sintaxis, que es justo para lo que está.
    "cierre_sin_sesion": web.CIERRE_SIN_SESION,
    "cierre_sin_aparato": web.CIERRE_SIN_APARATO,
    "cierre_terminal_cerrada": web.CIERRE_TERMINAL_CERRADA,
    "titulo": "back",
}


# Lo que contesta el hub al latido. El slot del arnés es el 7, y viene con un
# estado y una nota DISTINTOS de los que la página pintó: si el script no hace
# nada con la respuesta, el efecto no aparece por ninguna parte.
PULSO = {"/api/trabajo/pulso": {"slots": {"7": "trabajando"},
                                "notas": {"7": "lo escribió otro"}}}


@pytest.fixture(scope="module")
def ejecucion(tmp_path_factory):
    return ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path_factory.mktemp("js"), PULSO
    )


def test_el_script_arranca_sin_reventar(ejecucion):
    assert ejecucion["errores"] == []


def test_abre_el_websocket_a_la_sesion_y_ventana_correctas(ejecucion):
    """Si el arranque falla, esta lista queda vacía y el terminal se ve en negro."""
    assert ejecucion["sockets"] == ["ws://localhost/ws/terminal/work?ventana=1"]


def test_pide_las_ventanas_de_la_sesion_al_arrancar(ejecucion):
    assert any(u.startswith("/api/sesion/work/ventanas") for u in ejecucion["peticiones"])


def test_registra_el_atajo_de_teclado_para_saltar_de_ventana(ejecucion):
    assert "window:keydown" in ejecucion["oyentes"]


def test_vigila_el_hueco_del_terminal_en_vez_de_confiar_en_acordarse(ejecucion):
    """El tamaño útil depende del preset, del rail, de la nota, del arrastre y de
    cuántas líneas ocupe la cabecera. Acordarse de reajustar en cada una es la
    clase de olvido que deja filas invisibles debajo del borde."""
    assert "marco" in ejecucion["observados"]


def test_el_ajuste_del_tamano_se_aplaza_a_un_frame_posterior():
    """xterm recalcula el alto de celda de forma asíncrona al cambiar la fuente.

    Medir en la misma vuelta usaba las métricas viejas: al pasar a «cómodo»
    pedía más filas de las que caben y las últimas quedaban fuera de la vista.
    """
    guion = script_de("trabajo.html", CONTEXTO)
    # `encajar()` es quien llama a `fit()`, y tiene que invocarse desde dentro
    # del frame aplazado — no en la misma vuelta que el cambio de fuente.
    dentro = guion.index("encajar();")
    raf = guion.index("requestAnimationFrame")
    assert raf < dentro, "el ajuste va dentro del frame aplazado, no antes"


def test_el_panel_derecho_sigue_a_la_pestana():
    """🔴 Sin esto, cambiar de pestaña dejaba la nota del slot con el que se
    entró: escribías en el trabajo equivocado y nada en la pantalla lo decía.
    Cambiar de ventana no recarga la página, así que el JS tiene que moverlo."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "mostrarPanelDe" in guion
    # Se llama tanto al cambiar de pestaña como al resolver la ventana inicial.
    assert guion.count("mostrarPanelDe(") >= 3


def test_la_url_sigue_a_la_pestana():
    """Para que recargar, o volver de un formulario, caiga en la ventana que se
    está mirando y no en la que se abrió al principio."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "history.replaceState" in guion
    assert "searchParams.set('ventana'" in guion


def test_cada_nota_guarda_en_su_propio_slot():
    """Hay una nota por ventana en el DOM a la vez. Un solo `data-slot` global
    haría que todas guardaran en el mismo sitio."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "querySelectorAll('.nota-texto')" in guion
    assert "nota.dataset.slot" in guion


def test_las_pestanas_no_se_reescriben_al_cambiar_de_ventana():
    """🔴 Reescribir el HTML entero en cada pintado ROMPÍA el doble clic.

    El primer clic repintaba, el segundo caía sobre un nodo recién creado y el
    navegador emitía el `dblclick` en la barra, no en la pestaña. El manejador
    busca `[data-ir]` desde el target, así que salía sin hacer nada: renombrar
    no fallaba, no llegaba a empezar. El sondeo de cada 5 s podía provocarlo
    igual, sin tocar nada.
    """
    guion = script_de("trabajo.html", CONTEXTO)
    assert "firmaPintada" in guion, "hace falta comparar antes de reescribir"
    # La clase activa se actualiza sobre los nodos vivos, no reescribiéndolos.
    assert "classList.toggle('activa'" in guion


def test_el_doble_clic_tiene_red_de_seguridad_por_posicion():
    """Si el repintado se cuela igualmente entre los dos clics, el puntero sí
    sabe sobre qué pestaña estaba."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "elementFromPoint" in guion


def test_la_vista_enseña_el_desfase_de_columnas():
    """No se puede arreglar lo que no se ve. Tres intentos de diagnóstico se
    fueron en esto: tmux creía tener más columnas que el navegador y las letras
    del final de cada línea desaparecían sin ningún síntoma."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "medirDesfase" in guion
    # Se avisa en color de alerta sólo cuando de verdad hay desfase.
    assert "'frio' : 'tenue'" in guion or "desfase ? 'frio'" in guion


def test_el_ancho_del_terminal_se_mide_no_se_estima():
    """🔴 Cuatro intentos se fueron en esto.

    `fit()` pide más columnas de las que caben: calcula con
    `getComputedStyle(padre).width`, que con `box-sizing:border-box` incluye el
    padding, y resta el de `.xterm`, no el del marco. La última columna queda
    fuera del área visible y `overflow:hidden` se la come — se pierden letras al
    final de la línea y sólo reaparecen al redimensionar.

    Compensarlo con padding no bastó dos veces seguidas: la holgura quedaba por
    debajo del ancho de una celda y un redondeo volvía a comerse un carácter.
    Así que se mide el desbordamiento real y se quitan columnas hasta que quepa.
    """
    guion = script_de("trabajo.html", CONTEXTO)
    assert "function encajar()" in guion
    assert "vp.clientWidth - holgura" in guion, (
        "encajar al píxel exacto dejaba 1px de margen y `offsetWidth` es entero: "
        "se exige media celda libre")
    assert "guardia" in guion, "un layout raro no puede colgar la página"


# ── el latido, ejecutado ──────────────────────────────────────────────────────
#
# La vista se pintaba entera en el servidor y se quedaba quieta. El punto de
# estado congelado es peor que no tenerlo: existe para enterarse de que un
# segundo slot paró, y sólo se enteraba quien recargara.

def test_pide_el_pulso_al_arrancar(ejecucion):
    """Y con las notas que tiene en pantalla, no con todas las del hub."""
    pulsos = [p for p in ejecucion["peticiones"] if p.startswith("/api/trabajo/pulso")]
    assert pulsos == ["/api/trabajo/pulso?notas=7"]


def test_deja_de_latir_con_la_pestana_de_fondo(ejecucion):
    """Una petición cada cinco segundos durante horas, para nadie."""
    assert "document:visibilitychange" in ejecucion["oyentes"]


def test_el_latido_arranca_despues_de_lo_que_usa():
    """🔴 Es el fallo que dejó el terminal en negro y creó este archivo.

    `latir()` toca `notas` y `puntos`, declarados con `const`. Programarlo antes
    aborta el script entero por la zona muerta temporal, y la página se sirve
    perfecta mientras el navegador muere en silencio.
    """
    guion = script_de("trabajo.html", CONTEXTO)
    assert guion.index("const notas =") < guion.index("setInterval(latir")
    assert guion.index("const puntos =") < guion.index("setInterval(latir")


def test_las_ventanas_del_mismo_slot_comparten_la_nota_al_instante():
    """Hay un `textarea` por ventana y todos son el mismo texto.

    Sin copiarlo, escribir en una y cambiar de pestaña enseñaba el texto viejo
    en la otra hasta recargar — que es el fallo del que sale todo esto. Y se
    hace al teclear, no en la vuelta siguiente: la pestaña se cambia en menos.
    """
    guion = script_de("trabajo.html", CONTEXTO)
    assert "hermanas" in guion
    assert "otra.value = nota.value" in guion


def test_el_latido_no_pisa_lo_que_se_esta_escribiendo():
    """Lo que hay en pantalla manda sobre lo que devuelve el servidor.

    Son dos guardas y hacen falta las dos: la nota con cambios sin confirmar, y
    el `textarea` que tiene el cursor dentro —reemplazar su `value` manda el
    cursor al final aunque el texto sea idéntico.
    """
    guion = script_de("trabajo.html", CONTEXTO)
    assert "sucias.has(String(slot))" in guion
    assert "document.activeElement" in guion
    # Y si siguió escribiendo mientras la petición volaba, sigue sucia.
    assert "nota.value === enviado" in guion


def test_el_punto_se_repinta_con_los_textos_del_servidor():
    """Una sola definición de las frases: el primer pintado lo hace Jinja y el
    latido lo rehace el navegador. Dos copias divergen a la primera corrección."""
    from pathlib import Path

    guion = script_de("trabajo.html", CONTEXTO)
    assert "const TITULOS_ESTADO = {" in guion
    assert "Trabajando ahora" in guion  # `tojson` escapa los acentos, no esto
    # Y la frase está escrita UNA vez en la plantilla: la del `{% set %}`.
    plantilla = (Path(__file__).parents[1] / "src/hub/templates/trabajo.html").read_text("utf-8")
    assert plantilla.count("Trabajando ahora") == 1


def test_el_punto_cambia_de_verdad_cuando_el_pulso_dice_otra_cosa(ejecucion):
    """No basta con que pida el pulso: tiene que repintar.

    El fallo silencioso de este cambio es que el HTML se sirva igual de bien, el
    latido corra, y ningún punto se entere nunca — un `dataset` mal escrito
    basta. Aquí se ejecuta y se mira lo que escribió en el DOM.
    """
    assert "trabajando" in ejecucion["clases"]


def test_la_nota_que_cambio_fuera_aparece_sin_recargar(ejecucion):
    """El asistente escribe notas por su cuenta, y la misma nota puede estar
    abierta en dos ventanas. Sin esto se veía la vieja hasta dar F5."""
    assert "lo escribió otro" in ejecucion["valores"]


# ── copiar al seleccionar ─────────────────────────────────────────────────────
#
# 🔴 Esto no existía. Copiar funcionaba en una ventana y en otra no, porque lo
# que copiaba era el navegador por su cuenta y su comportamiento por defecto
# depende de dónde acabe el foco. Una terminal donde copiar funciona A VECES es
# peor que una donde no funciona nunca: se pierde texto creyendo que se tiene.


def _con_seleccion(tmp_path_factory, texto, accion="nodo('marco').disparar('mouseup');",
                   extra=""):
    from arnes_js import ejecutar
    # `globalThis` y no `const`: el guion se inserta dentro de un `try`, y una
    # declaración de bloque no la ve el `Terminal` del arnés, definido fuera.
    guion = f"globalThis.SELECCION = {texto!r};\n{extra}\n" + script_de("trabajo.html", CONTEXTO)
    return ejecutar(guion, tmp_path_factory.mktemp("cp"), PULSO, accion)


def test_soltar_el_raton_copia_lo_seleccionado(tmp_path_factory):
    r = _con_seleccion(tmp_path_factory, "lo que arrastré")
    assert r["portapapeles"] == ["lo que arrastré"]


def test_sin_seleccion_no_se_toca_el_portapapeles(tmp_path_factory):
    """Un clic suelto no puede borrar lo que tuvieras copiado de antes."""
    r = _con_seleccion(tmp_path_factory, "")
    assert r["portapapeles"] == []


def test_si_el_portapapeles_se_niega_hay_plan_B(tmp_path_factory):
    """`navigator.clipboard` puede denegarse. Quedarse ahí sería copiar en
    silencio a ninguna parte, que es el fallo que esto viene a arreglar."""
    r = _con_seleccion(tmp_path_factory, "texto", extra="global.CLIPBOARD_FALLA = true;")
    assert r["portapapeles"] == ["(execCommand)"]


def test_se_copia_al_SOLTAR_y_no_en_cada_pixel_del_arrastre():
    """`onSelectionChange` se dispara en cada píxel: escribir en el portapapeles
    en todos no es gratis, y `writeText` exige un gesto del usuario — soltar el
    botón lo es, arrastrar puede no serlo."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "'mouseup', copiarSeleccion" in guion
    # Se busca la LLAMADA, no la palabra: el porqué está escrito en el comentario
    # de al lado y encontrarlo ahí no significa que se esté usando.
    assert "term.onSelectionChange(" not in guion


# ── copiar desde DENTRO del panel: OSC 52 ─────────────────────────────────────
#
# 🔴 Lo de arriba sólo cubre la selección que hace el NAVEGADOR, y en un panel
# donde corre Claude Code no hay ninguna: la aplicación pide los eventos de
# ratón —medido, `mouse_any_flag` a SÍ en las tres ventanas—, así que selecciona
# ella y copia con OSC 52. Es también lo que usa tmux con `set-clipboard on`.
#
# xterm.js no trae esa secuencia: la parsea y la descarta. El síntoma fue
# exactamente ese — la terminal decía «N caracteres copiados», porque el mensaje
# lo pinta la aplicación, y al portapapeles no llegaba nada.
#
# Comprobado en un PTY real antes de escribir el manejador: la secuencia
# atraviesa tmux entera y llega al terminal de fuera sin tocarse.


def _osc52(tmp_path_factory, carga):
    from arnes_js import ejecutar
    guion = "globalThis.SELECCION = '';\n" + script_de("trabajo.html", CONTEXTO)
    return ejecutar(
        guion, tmp_path_factory.mktemp("osc"), PULSO,
        f"TERM.parser._osc[52]({carga!r});",
    )


def test_lo_que_copia_la_aplicacion_del_panel_llega_al_portapapeles(tmp_path_factory):
    """`aG9sYSBtdW5kbw==` es «hola mundo» en base64, que es como viaja."""
    r = _osc52(tmp_path_factory, "c;aG9sYSBtdW5kbw==")
    assert r["portapapeles"] == ["hola mundo"]


def test_los_acentos_sobreviven_al_viaje(tmp_path_factory):
    """El base64 lleva UTF-8 dentro, así que `atob` a secas parte los acentos:
    da un byte por carácter y «ó» son dos. Sin `TextDecoder` se copiaría mojibake
    — y copiar mal es peor que no copiar, porque no se nota hasta después."""
    import base64
    carga = base64.b64encode("función · ñandú «cita»".encode()).decode()
    r = _osc52(tmp_path_factory, f"c;{carga}")
    assert r["portapapeles"] == ["función · ñandú «cita»"]


def test_NUNCA_se_contesta_a_quien_PREGUNTA_que_hay_copiado(tmp_path_factory):
    """🔴 `OSC 52 ... ?` pide leer el portapapeles, y la respuesta saldría por el
    PTY. Contestar dejaría que cualquier cosa que corra en un panel se lleve lo
    que el usuario tenga copiado —contraseñas incluidas— sin que se vea nada."""
    r = _osc52(tmp_path_factory, "c;?")
    assert r["portapapeles"] == []
    # Y no se escribe de vuelta por el socket, que es por donde saldría.
    assert r["errores"] == []


def test_un_base64_roto_no_tumba_la_terminal(tmp_path_factory):
    """Llega por el mismo canal que el texto de la pantalla: si un byte suelto
    puede reventar el manejador, cualquier salida rara deja la terminal muerta."""
    r = _osc52(tmp_path_factory, "c;no-es-base64-@@@")
    assert r["portapapeles"] == []
    assert r["errores"] == []


def test_el_manejador_se_registra_para_la_secuencia_52(tmp_path_factory):
    from arnes_js import ejecutar
    guion = "globalThis.SELECCION = '';\n" + script_de("trabajo.html", CONTEXTO)
    r = ejecutar(guion, tmp_path_factory.mktemp("osc"), PULSO)
    assert 52 in r["osc"]


# ── cerrar la última ventana de una sesión ────────────────────────────────────

def test_la_equis_sale_tambien_con_una_sola_ventana():
    """🔴 Se escondía con `ventanas.length > 1`, o sea justo en las sesiones de
    una ventana — la forma de casi todo lo que se acumula en la bandeja. Desde
    el hub no había ningún camino para cerrarlas."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "ventanas.length > 1 ?" not in guion
    assert 'data-cerrar="${v.indice}"' in guion


def test_al_cerrar_la_ultima_se_avisa_de_que_muere_la_sesion():
    """tmux mata la sesión al morir su última ventana: decir sólo «la ventana»
    prometería menos de lo que va a pasar."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "const ultima = ventanas.length === 1;" in guion
    assert "Cerrar la sesión" in guion


def test_tras_cerrar_la_ultima_no_se_queda_mirando_una_sesion_muerta():
    """Recargar pestañas de algo que ya no existe deja el terminal colgado."""
    guion = script_de("trabajo.html", CONTEXTO)
    assert "if (ultima) { location.href = '/trabajo'; return; }" in guion


# ── cerrar desde la × de una pestaña (C-0227, decisión 396) ──────────────────

DOS_VENTANAS = [
    {"indice": 1, "etiqueta": "uno", "activa": True, "paneles": 1, "pertenece": "este",
     "slot": None, "pane_id": "%11", "servidor": 4242},
    {"indice": 2, "etiqueta": "dos", "activa": False, "paneles": 1, "pertenece": "este",
     "slot": None, "pane_id": "%12", "servidor": 4242},
]

# Tres filas en el raíl, por su panel; cada una anota si se quitó. La 0 es la
# que se cierra, y la 2 tiene sesión e índice iguales pero es otra (tmux
# renumeró): por índice se habría ido la que no era.
RAIL = """
const filas = document.querySelectorAll('[data-panes]');
['%12', '%11', '%30'].forEach((p, i) => {
  filas[i].dataset = { panes: p };
  filas[i].remove = () => registro.valores.push('quitada:' + i);
});
"""

CERRAR_LA_2 = """
HubUI.confirmar = () => Promise.resolve(true);
setTimeout(() => nodo('ventanas').disparar('click',
  { target: { dataset: { cerrar: '2' } }, stopPropagation(){} }), 5);
"""


def _cerrar_pestana(tmp_path, respuesta):
    return ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path,
        {"/ventanas": DOS_VENTANAS, "POST /api/sesion/work/ventana/2": respuesta},
        accion=CERRAR_LA_2, previo=RAIL,
    )


def test_la_equis_cierra_por_el_panel_y_el_servidor_de_su_pestana(tmp_path):
    """El diálogo pudo quedarse abierto lo que fuera: por índice se cerraba la
    ventana que ocupara ese número para entonces."""
    r = _cerrar_pestana(tmp_path, {"ok": True, "aviso": ""})
    assert r["errores"] == []
    cuerpo = next(e["cuerpo"] for e in r["enviados"] if e["url"].endswith("/ventana/2"))
    assert cuerpo == {"accion": "cerrar", "pane_id": "%12", "servidor": 4242}


def test_al_cerrar_desde_la_pestana_su_fila_del_rail_se_va_ya(tmp_path):
    """C-0227: el raíl se pintó con el muestreo de antes y seguía enseñándola."""
    r = _cerrar_pestana(tmp_path, {"ok": True, "aviso": ""})
    assert "quitada:0" in r["valores"]
    assert "quitada:1" not in r["valores"] and "quitada:2" not in r["valores"]
    assert r["avisos"] == []


def test_si_la_pestana_ya_no_esta_en_la_lista_no_se_manda_nada(tmp_path):
    """Sin su panel, el hub sólo podía contestar «No se pudo cerrar: » sin más."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, {"/ventanas": DOS_VENTANAS},
        accion=CERRAR_LA_2.replace("cerrar: '2'", "cerrar: '9'"), previo=RAIL,
    )
    assert not [e for e in r["enviados"] if "/ventana/" in e["url"]]
    assert [a["titulo"] for a in r["avisos"]] == ["No se pudo cerrar la ventana"]


def test_si_el_hub_no_pudo_cerrarla_lo_dice_y_no_toca_el_rail(tmp_path):
    """La × ignoraba la respuesta: no cerrar y no decirlo es «¿cerró o no?»."""
    r = _cerrar_pestana(tmp_path, {"ok": False, "error": "tmux se reinició desde que abriste esta página"})
    assert [a["titulo"] for a in r["avisos"]] == ["No se pudo cerrar la ventana"]
    assert "se reinició" in r["avisos"][0]["mensaje"]
    assert not any(v.startswith("quitada") for v in r["valores"] if isinstance(v, str))


# ── Las pestañas dicen de quién es cada ventana ──────────────────────────────
#
# 🔴 Esto es lo que él llevaba semanas reportando: «veo una en sin organizar que
# también está en trabajo». La sesión `Personal` tiene tres ventanas, dos del
# slot «Hub - Dev» y una suelta; las tres se pintaban IDÉNTICAS bajo ese rótulo,
# y la suelta salía además abajo en la bandeja. La misma ventana en dos sitios
# diciendo cosas contrarias.
#
# Los arreglos anteriores no la tocaron porque la franja se pintaba llamando a
# `tmux.listar_ventanas` desde la ruta, saltándose `api.py` — y tmux no sabe de
# slots. Se prueba ejecutando el script (regla dura 11), no leyendo el fuente:
# la primera versión de este arreglo declaraba una función `marcaDe` que YA
# existía cien líneas más abajo, y la colisión tumbaba el script entero. La
# página se servía con 200, la franja salía vacía y el terminal en negro.

VENTANAS_MEZCLADAS = [
    {"indice": 0, "etiqueta": "Del slot", "activa": True, "paneles": 1,
     "pertenece": "este", "slot": {"id": 7, "nombre": "back"}},
    {"indice": 1, "etiqueta": "Suelta", "activa": False, "paneles": 1,
     "pertenece": "ninguno", "slot": None},
    {"indice": 2, "etiqueta": "De otro", "activa": False, "paneles": 1,
     "pertenece": "otro", "slot": {"id": 9, "nombre": "Facturas - Main"}},
    {"indice": 3, "etiqueta": "Recién creada", "activa": False, "paneles": 1,
     "pertenece": "nueva", "slot": None},
]


def _franja(tmp_path_factory, ventanas=None):
    from arnes_js import ejecutar
    respuestas = {**PULSO, "/ventanas": ventanas if ventanas is not None
                  else VENTANAS_MEZCLADAS}
    return ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path_factory.mktemp("franja"),
        respuestas, "registro.valores.push(nodo('ventanas').innerHTML);")


def test_una_ventana_sin_slot_lo_dice_en_su_pestana(tmp_path_factory):
    """El caso exacto que él reporta. Sin esto, la única forma de enterarse era
    pulsar la pestaña y leer el panel derecho."""
    html = "".join(_franja(tmp_path_factory)["valores"])
    assert "sin slot" in html, "la pestaña suelta no se distingue de las del slot"
    assert "huerfana" in html


def test_las_ventanas_de_otro_slot_de_la_misma_sesion_no_salen(tmp_path_factory):
    """🔴 Decisión 263: cuatro slots en una sesión y cada uno enseñaba las
    ventanas de los otros tres — *«tengo ventanas repetidas»*. Cada una ya
    sale en su slot; aquí sobran."""
    html = "".join(_franja(tmp_path_factory)["valores"])
    assert "De otro" not in html
    assert "Del slot" in html and "Suelta" in html and "Recién creada" in html


def test_si_se_esta_mirando_una_de_otro_slot_su_pestana_sigue_y_dice_de_cual(tmp_path_factory):
    """Esconder la que ocupa el terminal sería mentir sobre qué se ve."""
    from arnes_js import ejecutar
    r = ejecutar(
        script_de("trabajo.html", {**CONTEXTO, "ventana": 2}),
        tmp_path_factory.mktemp("franja"),
        {**PULSO, "/ventanas": VENTANAS_MEZCLADAS},
        "registro.valores.push(nodo('ventanas').innerHTML);")
    html = "".join(r["valores"])
    assert "De otro" in html and "Facturas - Main" in html and "ajena" in html


def test_la_lista_de_ventanas_se_pide_con_el_slot(tmp_path_factory):
    """Sin `?slot=` el hub no sabe cuál es «éste» y da todas por suyas: por eso
    las de los otros slots salían idénticas, sin marca, como repetidas."""
    r = _franja(tmp_path_factory)
    pedidas = [u for u in r["peticiones"] if u.endswith("/ventanas?slot=7")]
    assert pedidas, r["peticiones"]


def test_una_ventana_recien_creada_NO_se_marca_como_huerfana(tmp_path_factory):
    """🔴 El snapshotter puede ir hasta un ciclo por detrás de tmux. Marcar «sin
    slot» una ventana que aún no se ha muestreado sería cambiar una mentira por
    otra, y encima durante los 20 s en que uno acaba de crearla y está mirando."""
    html = "".join(_franja(tmp_path_factory)["valores"])
    (trozo,) = [p for p in html.split('class="pestana') if "Recién creada" in p]
    assert "sin slot" not in trozo


def test_las_ventanas_del_slot_no_llevan_marca(tmp_path_factory):
    """Marcarlas todas sería ruido: la marca sólo significa algo si es la
    excepción."""
    html = "".join(_franja(tmp_path_factory, [VENTANAS_MEZCLADAS[0]])["valores"])
    assert "marca" not in html
    assert "huerfana" not in html and "ajena" not in html


def test_la_franja_le_pregunta_al_hub_y_no_a_tmux(tmp_path_factory):
    """La causa raíz: se pedía la lista a `tmux.listar_ventanas` desde la ruta,
    sin pasar por `api.py`. Con el slot en la URL, el hub puede contestar de
    quién es cada ventana; sin él, seguiría sin poder."""
    r = _franja(tmp_path_factory)
    pedidas = [u for u in r["peticiones"] if "/ventanas" in u]
    assert pedidas, "la franja no pidió las ventanas"
    assert any("slot=" in u for u in pedidas), \
        "no se le dice al hub qué slot anuncia la cabecera"


# ── El botón de ventana nueva ───────────────────────────────────────────────

CLIC_NUEVA = "nodo('ventanas').disparar('click', { target: { id: 'nueva-ventana' } })"


def test_si_el_hub_no_puede_abrir_la_ventana_se_dice_en_pantalla(tmp_path):
    """🔴 El botón ignoraba la respuesta: cuando el hub contestaba que no podía
    —la sesión ya no existe— no pasaba nada y nada lo explicaba. Un botón mudo
    se lee como «está roto», y así se reportó."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path,
        {"POST /api/sesion/work/ventanas":
            {"ok": False, "error": "la sesión «work» ya no existe en tmux"}},
        accion=CLIC_NUEVA,
    )

    assert r["errores"] == []
    assert [a["titulo"] for a in r["avisos"]] == ["No se pudo abrir la ventana"]
    assert "ya no existe en tmux" in r["avisos"][0]["mensaje"]


def test_cuando_sale_bien_no_se_avisa_de_nada(tmp_path):
    """El aviso tiene que costar algo: uno que salta siempre se aprende a cerrar
    sin leerlo, y entonces el día que dice algo tampoco se lee."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path,
        {"POST /api/sesion/work/ventanas": {"ok": True}},
        accion=CLIC_NUEVA,
    )

    assert r["errores"] == [] and r["avisos"] == []


def test_la_ventana_nueva_se_pide_en_la_ruta_del_slot(tmp_path):
    """Y no donde caiga: el slot dice dónde se trabaja, y esa ruta va en el
    cuerpo. Comprobar sólo la URL no distinguiría pedirla bien de pedirla vacía,
    que es exactamente el caso que acaba abriendo una shell en el hub."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path,
        {"POST /api/sesion/work/ventanas": {"ok": True}}, accion=CLIC_NUEVA,
    )

    creaciones = [e for e in r["enviados"] if e["url"].endswith("/ventanas")]
    # Y con el slot de la página: la ventana nace atada a él (23-oct).
    assert [e["cuerpo"] for e in creaciones] == [{"ruta": "/tmp/demo", "slot": 7}]


# ───────────── por qué no conectó la terminal (decisión 207) ─────────────


def _al_cerrarse_el_socket(respuesta, tmp_path, codigo=1006):
    """Dispara el `onclose` del WebSocket y devuelve lo que quedó en pantalla.

    🔴 El arnés contesta lo que contestaría el hub, no lo que le convenga al
    script: `/api/acceso/terminal` con los mismos dos campos que devuelve de
    verdad. Es la lección de la decisión 202 — un arnés complaciente da verde
    sobre el fallo.
    """
    return ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path,
        {**PULSO, "/api/acceso/terminal": respuesta},
        # Sin `await`: la acción se inyecta en un contexto síncrono. El arnés
        # vuelca el registro a los ~40 ms, así que leer a los 10 deja de sobra
        # para que se resuelva el `fetch`, que es una microtarea.
        # 1006 por omisión: es lo que da el navegador ante un apretón de
        # manos rechazado, y el script lee `ev.code`.
        accion="""
          __sockets[0].onclose({code: %d});
          setTimeout(() => {
            const e = nodo('estado');
            registro.valores.push(['estado', e.innerHTML || e.textContent]);
          }, 10);
        """ % codigo,
    )


def _anotados(salida, clave):
    """Lo que el guion anotó bajo esa clave.

    `registro.valores` lo comparten varios scripts y no todas sus entradas son
    pares: las hay que son cadenas sueltas, y un `v[0]` a ciegas revienta con
    `IndexError` sobre una cadena vacía.
    """
    return [v[1] for v in salida["valores"]
            if isinstance(v, list) and len(v) == 2 and v[0] == clave]


def _texto_del_estado(salida):
    return _anotados(salida, "estado")[-1]


def test_desde_fuera_y_con_el_interruptor_apagado_lo_dice_y_dice_dónde(tmp_path):
    """🔴 La mentira que se midió en su móvil el 16-sep.

    El WebSocket se rechaza con 403 **antes del `accept()`**, que es lo que pide
    la decisión 163 — pero del apretón de manos fallido al navegador sólo le
    llega un cierre 1006, así que la pantalla decía «desconectado» ante algo
    cerrado a propósito. Estando de viaje eso son horas buscando un fallo que no
    existe.
    """
    texto = _texto_del_estado(
        _al_cerrarse_el_socket({"de_casa": False, "remota_abierta": False}, tmp_path))
    assert "cerrada" in texto
    assert "/acceso" in texto


def test_una_sesion_que_ya_no_existe_lo_dice_y_no_reintenta(tmp_path):
    """Con el 4404 el script se para y dice qué hacer, en vez de anunciar un
    reintento que acabaría en el mismo error cada diez segundos."""
    texto = _texto_del_estado(_al_cerrarse_el_socket(
        {"de_casa": True, "remota_abierta": False}, tmp_path,
        codigo=web.CIERRE_SIN_SESION))
    assert "ya no existe" in texto
    assert "reintento" not in texto


def test_si_quitan_el_aparato_con_la_terminal_abierta_lo_dice_y_no_reintenta(tmp_path):
    """C-0602. El hub la corta con su código, y reintentar daría el mismo no."""
    salida = _al_cerrarse_el_socket({"de_casa": False, "remota_abierta": True}, tmp_path,
                                    codigo=web.CIERRE_SIN_APARATO)
    assert "ya no está dado de alta" in _texto_del_estado(salida)
    assert 1000 not in salida["temporizadores"]


def test_si_cierran_la_terminal_remota_con_ella_abierta_lo_dice_y_se_engancha_sola(tmp_path):
    """C-0602. Lo dice el código, sin preguntar; y al volver a abrirla en
    Acceso tiene que volver sola, así que sigue reintentando."""
    salida = _al_cerrarse_el_socket({"de_casa": False, "remota_abierta": True}, tmp_path,
                                    codigo=web.CIERRE_TERMINAL_CERRADA)
    texto = _texto_del_estado(salida)
    assert "cerrada" in texto and "/acceso" in texto
    assert 1000 in salida["temporizadores"]


def test_en_casa_un_corte_sigue_siendo_un_corte(tmp_path):
    """No se puede arreglar la mentira mintiendo al revés."""
    texto = _texto_del_estado(
        _al_cerrarse_el_socket({"de_casa": True, "remota_abierta": False}, tmp_path))
    assert "desconectado" in texto
    assert "cerrada" not in texto


def test_con_el_interruptor_abierto_un_corte_es_un_corte(tmp_path):
    texto = _texto_del_estado(
        _al_cerrarse_el_socket({"de_casa": False, "remota_abierta": True}, tmp_path))
    assert "desconectado" in texto


def test_se_sigue_reintentando_aunque_esté_cerrada(tmp_path):
    """Si él abre el interruptor, la terminal tiene que engancharse sola.

    Por eso la pregunta va DESPUÉS de programar el reintento y no en su lugar.
    """
    salida = _al_cerrarse_el_socket({"de_casa": False, "remota_abierta": False}, tmp_path)
    # El primer reintento va a 1 s (500 · 2¹) y el arnés vuelca a los ~40 ms, así
    # que lo que se comprueba es que quedó PROGRAMADO, no que ya ocurrió.
    assert 1000 in salida["temporizadores"], salida["temporizadores"]


# ───────────── el selector de móvil (decisión 208) ─────────────


def test_el_selector_de_movil_navega_al_slot_elegido(tmp_path):
    """En el móvil el raíl se cambia por un `select`; si no navega, no sirve."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion="""
          const s = nodo('ir-a');
          s.value = '/trabajo?slot=9';
          s.disparar('change');
          registro.valores.push(['href', location.href]);
        """,
    )
    assert _anotados(r, "href") == ["/trabajo?slot=9"]


def test_un_valor_vacío_no_lleva_a_ninguna_parte(tmp_path):
    """Un `optgroup` sin opciones o un navegador raro no deben mandarte a `/`."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion="""
          const s = nodo('ir-a');
          s.value = '';
          s.disparar('change');
          registro.valores.push(['href', location.href]);
        """,
    )
    assert _anotados(r, "href") == [""]


# Tres opciones como las que pinta el servidor: dos ventanas de la sesión que
# se ve (la 1 marcada al cargar) y una de otra sesión.
OPCIONES_DEL_SELECTOR = """
  const s = nodo('ir-a');
  const opcion = (sesion, ventana, marcada) => ({
    dataset: { sesion, ventana }, selected: marcada, defaultSelected: marcada,
    value: `/trabajo?session=${sesion}&ventana=${ventana}` });
  s.options = [opcion('work', '1', true), opcion('work', '2', false), opcion('otra', '2', false)];
  const marcadas = () => JSON.stringify(s.options.map(o => [o.selected, o.defaultSelected]));
"""


def test_elegir_en_el_selector_una_ventana_de_la_misma_sesion_no_recarga(tmp_path):
    """C-0479: como en el árbol, cambiar de ventana dentro de la sesión que ya
    se ve no recarga —recargar cortaría el terminal—. Y la opción elegida
    queda como la marcada, también para `slot-nuevo.js`, que vuelve a la
    `defaultSelected` al cancelar."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion=OPCIONES_DEL_SELECTOR + """
          s.selectedOptions = [s.options[1]];
          s.value = s.options[1].value;
          s.disparar('change');
          registro.valores.push(['href', location.href]);
          registro.valores.push(['enfoque', document.body.dataset.enfoque]);
          registro.valores.push(['marcadas', marcadas()]);
        """,
    )
    assert r["errores"] == []
    assert _anotados(r, "href") == [""]
    assert _anotados(r, "enfoque") == ["work:2"]
    assert json.loads(_anotados(r, "marcadas")[0]) == [[False, False], [True, True], [False, False]]


def test_una_ventana_de_otra_sesion_se_abre_navegando(tmp_path):
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion=OPCIONES_DEL_SELECTOR + """
          s.selectedOptions = [s.options[2]];
          s.value = s.options[2].value;
          s.disparar('change');
          registro.valores.push(['href', location.href]);
        """,
    )
    assert _anotados(r, "href") == ["/trabajo?session=otra&ventana=2"]


def test_cambiar_de_pestana_marca_su_ventana_en_el_selector(tmp_path):
    """Sin esto el selector seguía diciendo la ventana de antes: en el
    teléfono, la franja y el selector se contradecían (C-0350)."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, {**PULSO, "/ventanas": DOS_VENTANAS},
        accion=OPCIONES_DEL_SELECTOR + """
          nodo('ventanas').disparar('click', { target: { dataset: {},
            closest: (sel) => sel === '[data-ir]' ? { dataset: { ir: '2' } } : null } });
          setTimeout(() => registro.valores.push(['marcadas', marcadas()]), 5);
        """,
    )
    assert r["errores"] == []
    assert json.loads(_anotados(r, "marcadas")[0]) == [[False, False], [True, True], [False, False]]


# ───────────── el terminal a solas (decisión 210) ─────────────


def _pulsar_pantalla(tmp_path, veces=1):
    return ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion=f"""
          for (let i = 0; i < {veces}; i++) nodo('pantalla-completa').disparar('click');
          registro.valores.push(['a-solas',
            String(document.body.classList.contains('terminal-sola'))]);
          registro.valores.push(['pulsado',
            nodo('pantalla-completa').atributos
              ? String(nodo('pantalla-completa').atributos['aria-pressed']) : '?']);
        """,
    )


def test_el_boton_le_da_la_pantalla_al_terminal(tmp_path):
    r = _pulsar_pantalla(tmp_path)
    assert _anotados(r, "a-solas") == ["true"]
    assert r["errores"] == []


def test_pulsarlo_otra_vez_devuelve_el_rail(tmp_path):
    assert _anotados(_pulsar_pantalla(tmp_path, veces=2), "a-solas") == ["false"]


def test_la_pantalla_completa_se_le_pide_al_terminal_y_no_al_documento(tmp_path):
    """🔴 Al documento es «la página entera»; al marco es «terminal completa».

    Son cosas distintas y él pidió la segunda: con el documento, el terminal
    seguía siendo una región con su barra, sus pestañas y la nota alrededor.

    Se pide, no se exige — si el navegador la niega (iOS no la da para un
    elemento cualquiera), la capa de CSS ya ha hecho su parte y no se avisa de
    nada, porque no hay nada que el usuario pueda hacer.
    """
    r = _pulsar_pantalla(tmp_path)
    assert r["pantalla"] == ["entrar:lienzo-terminal"], (
        "la pantalla completa no se le pidió al envoltorio del terminal. Al "
        "propio elemento a pantalla completa el navegador le fija el tamaño con "
        "`!important` y no se le puede cambiar: medido en su móvil, seguía en 806"
    )


def test_reajusta_el_terminal_al_cambiar_de_tamaño(tmp_path):
    """Cambiar el alto sin decírselo a xterm y a tmux deja dos tamaños distintos.

    Es el fallo de las decisiones 90 y 93, y su síntoma son letras que no están.
    `reajustar()` avisa al servidor con las filas y columnas nuevas.
    """
    base = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO)
    r = _pulsar_pantalla(tmp_path)
    assert r["errores"] == []
    assert len(r["encajes"]) > len(base["encajes"]), (
        "pulsar el botón no provocó ningún `fit()`: xterm y tmux se quedarían "
        "creyendo tamaños distintos"
    )


# ───────────── el teclado del móvil (decisión 211) ─────────────


def _con_teclado(tmp_path, alto):
    """Abre el teclado a ese alto visible y devuelve lo que hizo la página."""
    return ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion=f"""
          visualViewport.abrirTeclado({alto});
          registro.valores.push(['teclado',
            String(document.body.classList.contains('teclado-abierto'))]);
        """,
    )


def test_al_salir_el_teclado_el_terminal_se_queda_con_lo_visible(tmp_path):
    """🔴 El teclado no encoge la página: la tapa.

    Sin esto, `100dvh` sigue valiendo la pantalla entera y el cursor queda
    debajo del teclado — que es exactamente lo que se veía en su móvil.
    """
    r = _con_teclado(tmp_path, 340)
    assert _anotados(r, "teclado") == ["true"]
    assert ["html:--alto-util", "340px"] in r["variables"]


def test_al_guardar_el_teclado_vuelve_todo(tmp_path):
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion="""
          visualViewport.abrirTeclado(340);
          visualViewport.abrirTeclado(844);
          registro.valores.push(['teclado',
            String(document.body.classList.contains('teclado-abierto'))]);
        """,
    )
    assert _anotados(r, "teclado") == ["false"]


def test_la_barra_de_direcciones_no_cuenta_como_teclado(tmp_path):
    """También encoge el viewport visual, y mucho menos.

    Sin el umbral, desplazarse por la página escondería el raíl a cada momento.
    """
    assert _anotados(_con_teclado(tmp_path, 800), "teclado") == ["false"]


def test_reajusta_xterm_al_abrirse_el_teclado(tmp_path):
    """Cambiar el alto sin reajustar deja el prompt fuera de la pantalla igual."""
    base = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO)
    r = _con_teclado(tmp_path, 340)
    assert len(r["encajes"]) > len(base["encajes"])
    assert r["errores"] == []


def test_en_pantalla_completa_el_teclado_encoge_el_propio_marco(tmp_path):
    """🔴 El caso que falló: en modo normal funcionaba y en pantalla completa no.

    El navegador saca el elemento a pantalla completa del flujo y lo pinta con
    `position:fixed; inset:0`, pegado a los cuatro bordes de la PANTALLA. Las
    reglas de `body.teclado-abierto` no le llegan y el teclado le pasa por
    encima, así que hay que fijarle el alto a mano — y soltarle el `bottom`, o
    con `inset:0` el `height` no decide nada.
    """
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion="""
          document.fullscreenElement = nodo('lienzo-terminal');
          visualViewport.abrirTeclado(340);
        """,
    )
    assert ["marco:height", "340px"] in r["variables"]
    assert ["marco:bottom", "auto"] in r["variables"]
    # 🔴 Y el `top`: Chrome no sólo encoge el viewport visual, lo DESPLAZA.
    # Medido en su teléfono: 257 px. Sin compensarlo, el marco se queda anclado
    # arriba del todo y media terminal cae fuera de pantalla.
    assert any(v[0] == "marco:top" for v in r["variables"]), (
        "no se compensó el desplazamiento del viewport visual"
    )


def test_fuera_de_pantalla_completa_el_marco_se_queda_sin_alto_a_mano(tmp_path):
    """Si no, al salir se quedaría clavado al alto que tenía con el teclado."""
    r = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
        accion="""
          document.fullscreenElement = nodo('lienzo-terminal');
          visualViewport.abrirTeclado(340);
          document.fullscreenElement = null;
          visualViewport.abrirTeclado(844);
        """,
    )
    assert ["marco:height", None] in r["variables"]
    assert ["marco:bottom", None] in r["variables"]
    assert ["marco:top", None] in r["variables"]


# ── la ventana que ya no está ────────────────────────────────────────────────
#
# 🔴 El fallo, de punta a punta: él tenía dos ventanas en `personal-test`, se
# puso en la 1, y la 1 se cerró. `irA()` escribe el índice en la URL, así que
# recargar volvía a pedir la ventana 1 — que ya no existe— y `mostrarPanelDe(1)`
# no casaba con ningún bloque. Sin bloque marcado, el panel derecho no sabe de
# qué slot es esta ventana, y el de programados se quedaba sin poder programar:
# «no se ve qué ventana estás mirando», para siempre y aunque recargara.
#
# Medido en Chrome a 390 px contra el hub de verdad, con y sin el arreglo.

VENTANA_MUERTA = {**CONTEXTO, "ventana": 1}
SOLO_LA_CERO = {"/api/sesion/work/ventanas": [
    {"indice": 0, "nombre": "Codex", "activa": True, "paneles": 1,
     "etiqueta": "Codex", "pertenece": "este", "ancho": 157,
     "slot": {"id": 7, "nombre": "Codex", "proyecto_nombre": "personal-test"}},
]}


def _alternadas(salida, clase):
    return [v for v in salida["alternadas"]
            if isinstance(v, list) and len(v) == 2 and v[0].endswith(":" + clase)]


def test_si_la_ventana_pedida_ya_no_existe_se_cae_a_la_activa(tmp_path):
    """Pedir una ventana muerta no puede dejar la pantalla sin saber dónde está.

    El bloque que se marca tiene que ser el de la ventana 0 —la única que queda—
    y no ninguno: «ninguno» es lo que dejaba el panel derecho mudo.
    """
    salida = ejecutar(
        script_de("trabajo.html", VENTANA_MUERTA), tmp_path, {**PULSO, **SOLO_LA_CERO}
    )
    assert not salida["errores"], salida["errores"]
    encendidas = [v[0] for v in _alternadas(salida, "viendo") if v[1]]
    assert encendidas == ["a:viendo"], salida["alternadas"]


def test_una_ventana_viva_se_respeta(tmp_path):
    """La otra mitad: si la pedida existe, no se toca. Sin esto, el arreglo
    mandaría siempre a la ventana activa de tmux y cambiar de pestaña en el hub
    dejaría de funcionar."""
    dos = {"/api/sesion/work/ventanas": [
        {**SOLO_LA_CERO["/api/sesion/work/ventanas"][0]},
        {"indice": 1, "nombre": "otra", "activa": False, "paneles": 1,
         "etiqueta": "otra", "pertenece": "otro", "ancho": 157, "slot": None},
    ]}
    salida = ejecutar(script_de("trabajo.html", VENTANA_MUERTA), tmp_path, {**PULSO, **dos})
    assert not salida["errores"], salida["errores"]
    encendidas = [v[0] for v in _alternadas(salida, "viendo") if v[1]]
    assert encendidas == ["b:viendo"], salida["alternadas"]


def test_sin_ventanas_se_dice_por_que_no_hay_pestanas(tmp_path):
    """Regla dura 21: las dos salidas mudas de `cargarVentanas` se saltaban la
    línea que marca la ventana, y el síntoma salía tres capas más allá."""
    salida = ejecutar(
        script_de("trabajo.html", CONTEXTO), tmp_path,
        {**PULSO, "/api/sesion/work/ventanas": []},
        "registro.valores.push(['tira', document.getElementById('ventanas').innerHTML]);",
    )
    assert not salida["errores"], salida["errores"]
    (tira,) = [v[1] for v in salida["valores"]
               if isinstance(v, list) and len(v) == 2 and v[0] == "tira"]
    # 🔴 El motivo EXACTO, no un «Sin pestañas» cualquiera. Sin la guarda, el
    # código revienta un par de líneas más abajo y el `catch` acaba pintando
    # «Sin pestañas: no se pudieron pedir…» — o sea que un test que sólo mirara
    # el rótulo pasaría con el arreglo deshecho. Pasó al sabotearlo.
    assert "no tiene ventanas en el último muestreo" in tira, tira[:200]


# ── teclas del móvil e imágenes sobre la terminal (21-oct) ────────────────────


# Con `grabar.js` delante, como en la página: va en el `<head>` de `base.html`
# y el dictado de la terminal graba con `HubGrabar` (C-0311).
GRABAR = script_estatico("grabar.js")


def _con_socket_abierto(tmp_path_factory, accion, respuestas=None, previo=""):
    return ejecutar(GRABAR + "\n" + script_de("trabajo.html", CONTEXTO), tmp_path_factory.mktemp("js"),
                    {**PULSO, **(respuestas or {})},
                    accion="__sockets[0].readyState = 1;\n" + accion, previo=previo)


def test_la_barra_del_movil_manda_las_secuencias_de_un_teclado(tmp_path_factory):
    r = _con_socket_abierto(tmp_path_factory, """
      for (const t of ['esc', 'ctrl-c', 'shift-tab', 'arriba'])
        nodo('teclas').querySelectorAll('[data-tecla]')
          .find(b => b.dataset.tecla === t).disparar('click');
    """)
    assert r["errores"] == []
    assert r["tecleado"][-4:] == ["\x1b", "\x03", "\x1b[Z", "\x1b[A"]


def test_una_imagen_soltada_sube_y_su_ruta_se_pega_sin_enter(tmp_path_factory):
    r = _con_socket_abierto(tmp_path_factory, """
      const f = new File([new Uint8Array([137, 80])], 'captura.png', { type: 'image/png' });
      for (const fn of DOC_OYENTES.drop) fn({ preventDefault(){}, stopPropagation(){},
        dataTransfer: { files: [f], types: ['Files'] } });
    """, {"POST /api/terminal/adjuntar": {"ok": True, "ruta": "/casa/intercambio/captura.png"}})
    assert r["errores"] == []
    assert "/api/terminal/adjuntar" in r["peticiones"]
    assert r["pegados"] == ["/casa/intercambio/captura.png "]


def test_pegar_una_imagen_la_adjunta_y_un_texto_lo_deja_a_xterm(tmp_path_factory):
    r = _con_socket_abierto(tmp_path_factory, """
      let detenido = 0;
      const ev = (files) => ({ clipboardData: { files },
        preventDefault(){ detenido++; }, stopPropagation(){} });
      nodo('lienzo-terminal').disparar('paste', ev([]));
      nodo('lienzo-terminal').disparar('paste',
        ev([new File([new Uint8Array([1])], 'image.png', { type: 'image/png' })]));
      globalThis.DETENIDO = detenido;
    """, {"POST /api/terminal/adjuntar": {"ok": True, "ruta": "/casa con espacio/pegado.png"}})
    assert r["errores"] == []
    assert r["peticiones"].count("/api/terminal/adjuntar") == 1
    assert r["pegados"] == ['"/casa con espacio/pegado.png" ']


def test_una_imagen_arrastrada_desde_otra_web_pega_su_url(tmp_path_factory):
    """Sin archivo: trae `text/uri-list`. Se pega la URL, sin subir nada."""
    r = _con_socket_abierto(tmp_path_factory, """
      let detenido = 0;
      const dt = { files: [], types: ['text/uri-list', 'text/html'],
                   getData: (t) => t === 'text/uri-list' ? '# c\\r\\nhttps://x.example/a.png' : '' };
      for (const fn of DOC_OYENTES.dragover) fn({ dataTransfer: dt, preventDefault(){ detenido++; } });
      for (const fn of DOC_OYENTES.drop) fn({ dataTransfer: dt, preventDefault(){}, stopPropagation(){} });
      globalThis.DETENIDO = detenido;
    """)
    assert r["errores"] == []
    assert r["pegados"] == ["https://x.example/a.png "]
    assert "/api/terminal/adjuntar" not in r["peticiones"]


def test_un_clic_en_la_cabecera_marca_que_el_slot_vuelva_tras_un_apagon(tmp_path_factory):
    """Decisión 289: marcarlo se hace donde se trabaja, no en un formulario aparte."""
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path_factory.mktemp("js"),
                 {**PULSO, "POST /api/slot/7/restaurar": {"ok": True, "restaurar": True}},
                 accion="nodo('vuelve').disparar('click');")
    assert r["errores"] == []
    assert {"url": "/api/slot/7/restaurar", "metodo": "POST",
            "cuerpo": {"restaurar": True}} in r["enviados"]
    assert ["vuelve:on", True] in r["alternadas"]


def test_el_panel_derecho_se_pliega_desde_el_propio_panel_y_se_despliega_desde_el_borde(
        tmp_path_factory):
    """22-oct: el «Nota» de la cabecera ya lo plegaba, pero no se intuía."""
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path_factory.mktemp("js"), PULSO,
                 accion="nodo('plegar-lado').disparar('click');"
                        "nodo('desplegar-lado').disparar('click');")
    assert r["errores"] == []
    plegados = [v for k, v in r["alternadas"] if k.endswith(":sin-nota")]
    assert plegados[-2:] == [True, False]


def test_el_boton_de_plegar_no_cuenta_como_pestana():
    """Las hojas se eligen con `[data-hoja]`: si el «»» contara, al pulsarlo
    escondería todas y el panel se quedaría en blanco."""
    from pathlib import Path
    estaticos = Path(__file__).resolve().parents[1] / "src" / "hub" / "static"
    for archivo in ("lienzos.js", "consultas.js", "programados.js"):
        texto = (estaticos / archivo).read_text()
        assert "'.pest-lado button[data-hoja]'" in texto, archivo


def test_ctrl_v_es_pegar_y_no_la_tecla_de_control(tmp_path_factory):
    """🔴 22-oct: xterm convertía Ctrl+V en `^V` y el navegador nunca pegaba,
    ni texto ni la captura de Win+Shift+S. Medido con un teclado real; aquí se
    comprueba qué teclas se dejan al navegador (`false`) y cuáles no."""
    r = _con_socket_abierto(tmp_path_factory, """
      const k = (o) => FILTRO_TECLAS({ type: 'keydown', ctrlKey: false, metaKey: false,
                                        shiftKey: false, altKey: false, ...o });
      globalThis.RES = [k({ ctrlKey: true, key: 'v' }), k({ ctrlKey: true, shiftKey: true, key: 'V' }),
                        k({ shiftKey: true, key: 'Insert' }), k({ ctrlKey: true, key: 'c' }),
                        k({ key: 'v' }), FILTRO_TECLAS({ type: 'keyup', ctrlKey: true, key: 'v' })];
      registro.pegados.push(JSON.stringify(RES));
    """)
    assert r["errores"] == []
    assert r["pegados"][-1] == "[false,false,false,true,true,true]"


# El clic derecho de un ratón, como lo ve el manejador en captura: un evento
# que anota si se frenó, para saber si xterm habría llegado a verlo (C-0593).
_RATON = """
  const ev = (o) => ({ button: 0, buttons: 0, shiftKey: false,
    frenado: false, prevenido: false,
    preventDefault(){ this.prevenido = true; },
    stopImmediatePropagation(){ this.frenado = true; }, ...o });
  const lienzo = nodo('lienzo-terminal');
  const ventana = (tipo, e) => (VENTANA_OYENTES[tipo] || []).forEach(f => f(e));
"""


def test_el_clic_derecho_no_llega_a_xterm_ni_pega_y_deja_salir_el_menu(tmp_path_factory):
    """🔴 Con Claude a pantalla completa el clic derecho le llegaba como evento de
    ratón y pegaba su selección interna; después, el hub pegaba el portapapeles.
    Quien lo usa quería lo de cualquier página: el menú del navegador (21-dic).
    Orden de Windows: mousedown, mouseup y después contextmenu."""
    r = _con_socket_abierto(tmp_path_factory, _RATON + """
      const abajo = ev({ button: 2, buttons: 2 }), mueve = ev({ buttons: 2 }),
            arriba = ev({ button: 2 }), menu = ev({ button: 2 });
      lienzo.disparar('mousedown', abajo);
      lienzo.disparar('mousemove', mueve);
      ventana('mouseup', arriba);
      lienzo.disparar('contextmenu', menu);
      registro.frenos = [abajo, mueve, arriba].map(e => e.frenado && e.prevenido);
      registro.menu = [menu.frenado, menu.prevenido];
      registro.caja = [TERM.textarea.enfocada > 0, TERM.textarea.elegida > 0];
    """)
    assert r["errores"] == []
    assert r["pegados"] == [] and r["tecleado"] == []
    assert r["frenos"] == [True, True, True]
    assert r["menu"] == [False, False]
    assert r["caja"] == [True, True]      # sin la caja enfocada, el menú no ofrece «Pegar»


# Lo que copia Claude Code por dentro llega por OSC 52, en base64.
_COPIA = "TERM.parser._osc[52]('c;' + Buffer.from('lo que copió Claude').toString('base64'));"


@pytest.mark.parametrize("antes, espera", [
    (_COPIA, "lo que copió Claude"),
    (_COPIA + "globalThis.SELECCION = 'lo elegido en xterm';", "lo elegido en xterm"),
    (_COPIA + "lienzo.disparar('mousedown', ev({ button: 0, buttons: 1 }));", ""),
    (_COPIA + "ventana('blur', {});", ""),
])
def test_copiar_del_menu_lleva_lo_ultimo_que_se_eligio_y_nunca_algo_viejo(tmp_path_factory, antes, espera):
    r = _con_socket_abierto(tmp_path_factory, _RATON + antes + """
      lienzo.disparar('mousedown', ev({ button: 2, buttons: 2 }));
      ventana('mouseup', ev({ button: 2 }));
      lienzo.disparar('contextmenu', ev({ button: 2 }));
      registro.caja = TERM.textarea.value;
    """)
    assert r["errores"] == []
    assert r["caja"] == espera


def test_al_teclear_tras_el_menu_la_caja_ya_esta_vacia(tmp_path_factory):
    """Una tilde se compone a partir de lo que hay en la caja: con el texto de
    «Copiar» dentro, xterm la leería mal."""
    r = _con_socket_abierto(tmp_path_factory, _RATON + _COPIA + """
      lienzo.disparar('mousedown', ev({ button: 2, buttons: 2 }));
      lienzo.disparar('keydown', { key: 'Dead' });
      registro.caja = TERM.textarea.value;
    """)
    assert r["errores"] == []
    assert r["caja"] == ""


def test_lo_que_se_escribe_por_composicion_no_se_toca(tmp_path_factory):
    """🔴 El teclado del teléfono y las tildes compuestas escriben a través de la
    caja: vaciarla en cada tecla se comía lo tecleado, aunque nadie hubiera usado
    el clic derecho."""
    r = _con_socket_abierto(tmp_path_factory, _RATON + """
      registro.caja = [];
      const tecla = (o) => { TERM.textarea.value = 'hol'; lienzo.disparar('keydown', { key: 'Unidentified', ...o });
                             registro.caja.push(TERM.textarea.value); };
      tecla({ keyCode: 229 });                                   // sin clic derecho antes
      lienzo.disparar('mousedown', ev({ button: 2, buttons: 2 }));
      tecla({ keyCode: 229, isComposing: true });                // a mitad de una composición
      tecla({ key: 'a' }); tecla({ key: 'b' });                  // la primera la vacía; la segunda, no
    """)
    assert r["errores"] == []
    assert r["caja"] == ["hol", "hol", "", "hol"]


def test_shift_clic_derecho_no_se_toca(tmp_path_factory):
    """Shift+clic derecho es la selección forzada de xterm y el menú del navegador."""
    r = _con_socket_abierto(tmp_path_factory, _RATON + """
      const abajo = ev({ button: 2, buttons: 2, shiftKey: true }),
            arriba = ev({ button: 2, shiftKey: true }), menu = ev({ button: 2, shiftKey: true });
      lienzo.disparar('mousedown', abajo);
      ventana('mouseup', arriba);
      lienzo.disparar('contextmenu', menu);
      registro.frenos = [abajo, arriba, menu].map(e => e.frenado || e.prevenido);
    """)
    assert r["errores"] == []
    assert r["pegados"] == []
    assert r["frenos"] == [False, False, False]


def test_el_mouseup_del_boton_derecho_se_frena_y_el_del_izquierdo_no(tmp_path_factory):
    """Si el `mouseup` del botón 2 llegara a xterm, mandaría `ESC[<2;…m` a Claude.
    El del izquierdo sigue siendo de xterm: con él se selecciona y se copia."""
    r = _con_socket_abierto(tmp_path_factory, _RATON + """
      lienzo.disparar('mousedown', ev({ button: 2, buttons: 2 }));
      const derecho = ev({ button: 2 }), izquierdo = ev({ button: 0 }),
            otroDerecho = ev({ button: 2 });
      ventana('mouseup', derecho);
      ventana('mouseup', izquierdo);
      ventana('mouseup', otroDerecho);
      registro.frenos = [derecho.frenado, izquierdo.frenado, otroDerecho.frenado];
    """)
    assert r["errores"] == []
    assert r["frenos"] == [True, False, False]


def test_un_toque_largo_deja_el_menu_nativo_como_estaba(tmp_path_factory):
    """En el teléfono `contextmenu` llega sin clic derecho (`button` 0)."""
    r = _con_socket_abierto(tmp_path_factory, _RATON + """
      const menu = ev({ button: 0 });
      lienzo.disparar('contextmenu', menu);
      registro.frenos = [menu.prevenido, TERM.textarea.enfocada];
    """)
    assert r["errores"] == []
    assert r["pegados"] == []
    assert r["frenos"] == [False, 0]


def test_una_captura_que_llega_como_mapa_de_bits_tambien_se_adjunta(tmp_path_factory):
    """Win+Shift+S no deja un archivo: deja una imagen en `items`, con `files` vacío."""
    r = _con_socket_abierto(tmp_path_factory, """
      const f = new File([new Uint8Array([1])], 'image.png', { type: 'image/png' });
      nodo('lienzo-terminal').disparar('paste', { preventDefault(){}, stopPropagation(){},
        clipboardData: { files: [], items: [{ kind: 'string', getAsFile: () => null },
                                            { kind: 'file', getAsFile: () => f }] } });
    """, {"POST /api/terminal/adjuntar": {"ok": True, "ruta": "/casa/pegado.png"}})
    assert r["errores"] == []
    assert r["pegados"] == ["/casa/pegado.png "]


def test_una_ventana_del_arbol_de_la_misma_sesion_cambia_sin_recargar(tmp_path):
    """Decisión 291: las ventanas cuelgan de su slot en el raíl. Pulsar una de
    la sesión que ya se ve tiene que cambiar el terminal como la pestaña —por el
    socket—, no navegar: recargar cortaría el terminal."""
    previo = """
      const [propia, ajena] = document.querySelectorAll('.ventana-item');
      propia.dataset = { sesion: 'work', ventana: '2' };
      ajena.dataset = { sesion: 'otra', ventana: '0' };
      globalThis.PROPIA = propia; globalThis.AJENA = ajena;
    """
    accion = """
      __sockets[0].readyState = 1;
      const ev = () => ({ prevenido: false, preventDefault(){ this.prevenido = true; } });
      const e1 = ev(); PROPIA.disparar('click', e1);
      const e2 = ev(); AJENA.disparar('click', e2);
      registro.propia = e1.prevenido; registro.ajena = e2.prevenido;
    """
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO, previo=previo, accion=accion)
    assert r["errores"] == []
    assert r["propia"] is True and r["ajena"] is False
    assert '{"accion":"ventana","indice":2}' in r["tecleado"]


@pytest.mark.parametrize("cortada_antes", [False, True], ids=["cambia y se corta", "se corta y cambia"])
def test_al_reconectar_vuelve_a_la_ventana_que_se_estaba_viendo(tmp_path, cortada_antes):
    """Volvía a la de la carga: la pestaña decía una y se escribía en otra."""
    cambiar = "PROPIA.disparar('click', { preventDefault(){} });"
    cortar = "__sockets[0].readyState = 3; __sockets[0].onclose({ code: 1006 });"
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, {**PULSO, "/ventanas": DOS_VENTANAS}, previo="""
      const [propia] = document.querySelectorAll('.ventana-item');
      propia.dataset = { sesion: 'work', ventana: '2' };
      globalThis.PROPIA = propia;
    """, accion=f"""
      const luego = setTimeout; globalThis.setTimeout = (f) => luego(f, 0);
      __sockets[0].readyState = 1;
      {cortar + cambiar if cortada_antes else cambiar + cortar}
    """)
    assert r["errores"] == []
    assert r["sockets"] == ["ws://localhost/ws/terminal/work?ventana=1", "ws://localhost/ws/terminal/work?ventana=2"]


def test_dictar_graba_transcribe_y_pega_sin_enter(tmp_path_factory):
    """Decisión 295: la voz va al cuadro de Claude Code como un pegado, y el
    Enter lo pone la persona después de leerlo."""
    r = _con_socket_abierto(tmp_path_factory, """
      navigator.mediaDevices = { getUserMedia: async () => ({ getTracks: () => [{ stop(){} }] }) };
      globalThis.MediaRecorder = class {
        constructor(){ this.oy = {}; this.mimeType = 'audio/webm'; }
        addEventListener(ev, fn){ (this.oy[ev] ||= []).push(fn); }
        start(){}
        stop(){ (this.oy.dataavailable || []).forEach(f => f({ data: new Blob(['x']) }));
                (this.oy.stop || []).forEach(f => f()); }
      };
      const boton = document.querySelectorAll('[data-dictar]')[0];
      boton.disparar('click');
      setTimeout(() => boton.disparar('click'), 1);
    """, {"POST /api/voz": {"ok": True, "texto": "explícame el fallo del login"}})
    assert r["errores"] == []
    assert r["peticiones"].count("/api/voz") == 1
    assert r["pegados"] == ["explícame el fallo del login"]
    assert "\r" not in "".join(r["tecleado"])


# ── el dictado de la terminal, por `HubGrabar` (C-0311) ──────────────────────

# Un `HubGrabar` de mentira puesto antes de cargar `grabar.js`, que con uno ya
# presente no hace nada: anota con qué se le llama. El navegador no tiene
# micrófono, así que si la terminal abriera el suyo no grabaría nada.
HUBGRABAR_ESPIA = """
  registro.api = [];
  globalThis.HubGrabar = {
    RESTRICCIONES: { llano: 'LLANO', conversacion: 'CONVERSACION' },
    puede: () => true,
    calentar: () => { registro.api.push(['calentar']); },
    grabar: async (o) => {
      registro.api.push(['grabar', o.restricciones]);
      let fin;
      const terminado = new Promise((ok) => { fin = ok; });
      return { terminado, parar() { fin('AUDIO'); return terminado; },
               descartar() { fin(null); return terminado; } };
    },
    subir: async (audio, o) => { registro.api.push(['subir', audio, o]);
                                 return { ok: true, texto: 'por el grabador común' }; },
    // El botón grabando o en reposo (C-0480): se anota si se marcó con la toma
    // o con `null`, que es lo que distingue «grabando» de «parado».
    marcar: (boton, toma) => { registro.api.push(['marcar', toma ? 'toma' : null]); },
  };
"""

PULSAR_DICTAR_DOS_VECES = """
  const boton = document.querySelectorAll('[data-dictar]')[0];
  boton.disparar('click');
  setTimeout(() => boton.disparar('click'), 1);
  setTimeout(() => { registro.estado = nodo('estado').textContent; }, 15);
"""

# Un micrófono que anota con qué restricciones se abrió y una grabadora que
# entrega un trozo al parar, como la del navegador.
MICRO_TERMINAL = """
  registro.restricciones = [];
  navigator.mediaDevices = { getUserMedia: async (r) => { registro.restricciones.push(r);
                                                          return { getTracks: () => [{ stop(){} }] }; } };
  globalThis.MediaRecorder = class {
    constructor(){ this.oy = {}; this.mimeType = 'audio/webm'; }
    addEventListener(ev, fn){ (this.oy[ev] ||= []).push(fn); }
    start(){}
    stop(){ (this.oy.dataavailable || []).forEach(f => f({ data: new Blob(['x']) }));
            (this.oy.stop || []).forEach(f => f()); }
  };
"""


def test_dictar_en_la_terminal_graba_y_sube_por_el_grabador_comun_con_lo_suyo(tmp_path_factory):
    """Un solo grabador (C-0311): la terminal conserva sus restricciones
    (`llano`, no las de la conversación) y dice que el dictado es suyo para
    medirlo aparte (C-0246). Lo que hace con el texto sigue siendo suyo."""
    r = _con_socket_abierto(tmp_path_factory, PULSAR_DICTAR_DOS_VECES, previo=HUBGRABAR_ESPIA)
    assert r["errores"] == []
    # Los dos micrófonos (barra y teclas) se marcan grabando y luego en reposo;
    # el arnés da tres botones por selector.
    marcas = [a for a in r["api"] if a[0] == "marcar"]
    assert marcas == [["marcar", "toma"]] * 3 + [["marcar", None]] * 3
    assert [a for a in r["api"] if a[0] != "marcar"] == [
        ["calentar"], ["grabar", "LLANO"], ["subir", "AUDIO", {"campos": {"origen": "terminal"}}]]
    assert r["pegados"] == ["por el grabador común"]
    assert r["estado"] == "dictado escrito: revísalo y pulsa Enter"


def test_un_doble_clic_en_dictar_abre_un_solo_microfono_y_parar_lo_cierra(tmp_path_factory):
    """C-0427: el segundo clic llegaba mientras el micrófono se abría y abría
    otro; «Parar» cerraba uno y el otro seguía grabando, sin botón que lo
    parara. Con el micrófono que cuenta sus pistas vivas."""
    r = _con_socket_abierto(tmp_path_factory, """
      const boton = document.querySelectorAll('[data-dictar]')[0];
      boton.disparar('click');
      setTimeout(() => boton.disparar('click'), 1);
      setTimeout(() => boton.disparar('click'), 8);
    """, {"POST /api/voz": {"ok": True, "texto": "una vez"}}, previo=MICROFONO_VIVO)
    assert r["errores"] == []
    assert r["microfonos"] == 1
    assert r["pistas_vivas"] == 0
    assert r["pegados"] == ["una vez"]


@pytest.mark.parametrize("nombre,dice", [
    ("NotAllowedError", "sin permiso para el micrófono"),
    ("NotReadableError", "el micrófono está ocupado por otra aplicación"),
])
def test_dictar_dice_por_que_no_hay_microfono(tmp_path_factory, nombre, dice):
    """Aquí todo era «sin permiso»: un micrófono ocupado por una reunión no
    se arregla dando permiso (C-0290, que la terminal hereda de `HubGrabar`)."""
    r = _con_socket_abierto(tmp_path_factory, PULSAR_DICTAR_DOS_VECES, previo=f"""
      navigator.mediaDevices = {{ getUserMedia: () => Promise.reject({{ name: '{nombre}' }}) }};
      globalThis.MediaRecorder = class {{}};
    """)
    assert r["errores"] == []
    assert r["estado"].startswith(dice)
    assert r["pegados"] == []


def test_dictar_con_la_red_caida_reintenta_una_vez_y_dice_que_el_hub_no_contesta(tmp_path_factory):
    """Un corte de un segundo costaba lo dictado (C-0287): ahora se reintenta
    una vez, sola. Y el micrófono se sigue abriendo como siempre, sin el
    filtro de eco de la conversación."""
    red = """
      registro.intentos = 0;
      // Los de node tardan en cargar la primera vez, y con el reintento el
      // arnés volcaba antes de acabar.
      global.Blob = class { constructor(p, o){ this.size = 1; this.type = (o && o.type) || ''; } };
      global.FormData = class { append(k, v){ this[k] = v; } };
      const _fetch = global.fetch;
      global.fetch = (url, o) => {
        if (String(url) === '/api/voz') { registro.intentos += 1;
                                          return Promise.reject(new TypeError('Failed to fetch')); }
        return _fetch(url, o); };
      // El reintento espera 1,5 s: en el arnés, 2 ms.
      const _st = global.setTimeout;
      global.setTimeout = (f, ms, ...resto) => _st(f, ms === 1500 ? 2 : ms, ...resto);
    """
    r = _con_socket_abierto(tmp_path_factory, PULSAR_DICTAR_DOS_VECES, previo=MICRO_TERMINAL + red)
    assert r["errores"] == []
    assert r["restricciones"] == [{"audio": True}]
    assert r["intentos"] == 2
    assert r["estado"] == "no se transcribió: el hub no contesta"
    assert r["pegados"] == []



# ── el latido suelta las ventanas que murieron por dentro (C-0234) ───────────

# Tres filas: una ventana muerta, una partida que perdió su primer panel pero
# sigue viva con el segundo, y una entera viva.
FILAS_LATIDO = """
const filas = document.querySelectorAll('[data-panes]');
[['%1', 'work:0'], ['%2 %4', 'work:1'], ['%3', 'work:2']].forEach(([p, sitio], i) => {
  filas[i].dataset = { panes: p, sitio };
  filas[i].remove = () => registro.valores.push('quitada:' + i);
});
"""


def _latido(tmp_path, paneles, servidor, servidor_pagina=4242, ventanas=("work:1", "work:2")):
    contexto = {**CONTEXTO, "servidor": servidor_pagina}
    return ejecutar(
        script_de("trabajo.html", contexto), tmp_path,
        {"/api/trabajo/pulso": {"slots": {}, "notas": {}, "paneles": paneles,
                                "ventanas": None if paneles is None else list(ventanas),
                                "servidor": servidor}},
        previo=FILAS_LATIDO,
    )


def _quitadas(r):
    return sorted(v for v in r["valores"] if isinstance(v, str) and v.startswith("quitada"))


def test_el_latido_quita_la_ventana_que_ya_no_esta_en_el_muestreo(tmp_path):
    r = _latido(tmp_path, ["%4", "%3"], 4242)
    assert r["errores"] == []
    assert _quitadas(r) == ["quitada:0"]


def test_una_ventana_partida_que_perdio_su_primer_panel_sigue(tmp_path):
    """Con el primer panel como identidad desaparecería estando viva."""
    r = _latido(tmp_path, ["%4", "%3"], 4242)
    assert "quitada:1" not in _quitadas(r)


def test_con_otro_servidor_de_tmux_no_se_toca_nada(tmp_path):
    """Tras un reinicio los `%N` son otros: se vaciaría el raíl de ventanas
    que volvieron con otro id."""
    assert _quitadas(_latido(tmp_path, ["%9"], 5151)) == []


def test_con_la_epoca_de_la_pagina_el_latido_suelta_las_muertas(tmp_path):
    """C-0581: la época es «pid:inicio». Con `Number` daba NaN y no se soltaba
    nunca ninguna."""
    r = _latido(tmp_path, ["%4", "%3"], "317:200", servidor_pagina="317:200")
    assert r["errores"] == []
    assert _quitadas(r) == ["quitada:0"]


def test_con_el_mismo_pid_de_otro_arranque_no_se_toca_nada(tmp_path):
    assert _quitadas(_latido(tmp_path, ["%9"], "317:200", servidor_pagina="317:100")) == []


def test_sin_datos_del_muestreo_no_se_toca_nada(tmp_path):
    assert _quitadas(_latido(tmp_path, None, None)) == []



def test_una_ventana_partida_despues_de_pintar_la_pagina_sigue_aunque_muera_su_panel(tmp_path):
    """Revisor de C-0234: la fila sólo conocía `%1`; la ventana se partió (`%7`)
    y luego `%1` hizo `exit`. Sigue viva en su sitio: la fila no se va."""
    r = _latido(tmp_path, ["%7", "%4", "%3"], 4242, ventanas=("work:0", "work:1", "work:2"))
    assert _quitadas(r) == []



# ── El tema de la terminal sale de los tokens (C-0403) ──────────────────────
#
# Fondo, cursor y selección eran literales de la paleta violeta (#0f101a,
# #98a4f7, #2a3050): el cursor seguía violeta con el acento cian, y en la
# interfaz nueva la terminal no seguía al juego de colores. El texto y la
# paleta ANSI se quedan fijos: son la excepción declarada en CLAUDE.md.

def _tema(tmp_path_factory, tokens: dict | None):
    from arnes_js import ejecutar
    previo = f"globalThis.TOKENS = {json.dumps(tokens)};" if tokens else ""
    return ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path_factory.mktemp("tema"), PULSO,
                    "registro.tema = TERM.options.theme;", previo)["tema"]


def test_fondo_cursor_y_seleccion_de_la_terminal_salen_de_los_tokens(tmp_path_factory):
    tema = _tema(tmp_path_factory, {"--lienzo": " #141318", "--acento": " #f2b880", "--elevado": " #302e37"})

    assert (tema["background"], tema["cursor"], tema["selectionBackground"]) == ("#141318", "#f2b880", "#302e37")
    assert tema["foreground"] == "#d8dade" and tema["brightWhite"] == "#ffffff", "texto y ANSI, fijos"


def test_sin_tokens_la_terminal_toma_los_de_siempre_y_no_los_de_la_paleta_violeta(tmp_path_factory):
    tema = _tema(tmp_path_factory, None)

    assert (tema["background"], tema["cursor"], tema["selectionBackground"]) == ("#0d1117", "#3fb9d4", "#243040")


# ── La barra plegada de la interfaz nueva (C-0450) ──────────────────────────
#
# El marco pone el estado efectivo en `<html data-barra>` y avisa con
# `hub:barra`; /trabajo esconde su lista de proyectos con `sin-rail`, la misma
# clase que el preset «Foco». Se lee del atributo y no de lo guardado: con la
# interfaz de siempre no hay atributo ni botón para volver a abrirla.

BARRA_PLEGADA = "document.documentElement.dataset.barra = 'plegada';"
AVISAR_BARRA = "const avisarBarra = () => (DOC_OYENTES['hub:barra'] || []).forEach(f => f({ detail: {} }));"
SIN_RAIL = "registro.valores.push(['sin-rail', String(nodo('taller').classList.contains('sin-rail'))]);"


def test_con_la_barra_plegada_al_cargar_la_lista_no_se_ve_aunque_el_preset_la_ensene(tmp_path):
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO, previo=BARRA_PLEGADA, accion=SIN_RAIL)
    assert r["errores"] == []
    assert _anotados(r, "sin-rail") == ["true"]      # preset «Cómodo», el de fábrica: con lista


def test_sin_la_marca_la_lista_sale_como_hoy(tmp_path):
    """Con la interfaz de siempre, aunque este aparato plegara con la nueva."""
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO,
                 previo="localStorage.setItem('hub.sinBarra', 'true');", accion=SIN_RAIL)
    assert r["errores"] == []
    assert _anotados(r, "sin-rail") == ["false"]


def test_hub_barra_esconde_y_devuelve_la_lista_y_reajusta_la_terminal(tmp_path):
    base = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO)
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO, accion=AVISAR_BARRA + BARRA_PLEGADA
                 + "avisarBarra();" + SIN_RAIL
                 + "delete document.documentElement.dataset.barra; avisarBarra();" + SIN_RAIL)
    assert r["errores"] == []
    assert _anotados(r, "sin-rail") == ["true", "false"]
    assert len(r["encajes"]) > len(base["encajes"]), "la lista cambió y xterm y tmux no se enteraron"


def test_elegir_un_preset_con_la_barra_plegada_no_vuelve_a_abrir_la_lista(tmp_path):
    accion = BARRA_PLEGADA + """
      const [comodo, , foco] = document.querySelectorAll('[data-preset]');
      foco.dataset.preset = 'foco'; foco.onclick();
    """ + SIN_RAIL + "comodo.onclick();" + SIN_RAIL
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO, accion=accion)
    assert r["errores"] == []
    assert _anotados(r, "sin-rail") == ["true", "true"]


def test_abrir_la_barra_con_el_preset_foco_deja_la_lista_escondida(tmp_path):
    """«Foco» quita la lista por su cuenta: abrir la barra no se la devuelve."""
    accion = AVISAR_BARRA + BARRA_PLEGADA + """
      const foco = document.querySelectorAll('[data-preset]')[2];
      foco.dataset.preset = 'foco'; foco.onclick();
      delete document.documentElement.dataset.barra; avisarBarra();
    """ + SIN_RAIL
    r = ejecutar(script_de("trabajo.html", CONTEXTO), tmp_path, PULSO, accion=accion)
    assert r["errores"] == []
    assert _anotados(r, "sin-rail") == ["true"]


def _antes_de_pintar_del_taller(contexto: dict) -> list[str]:
    import re

    from jinja2 import Environment, FileSystemLoader

    from arnes_js import PLANTILLAS
    from hub import insignias
    entorno = Environment(loader=FileSystemLoader(str(PLANTILLAS)))
    insignias.registrar(entorno)
    html = entorno.get_template("trabajo.html").render(**contexto)
    taller = html[html.index('<div class="taller" id="taller"'):html.index('<nav class="rail">')]
    return re.findall(r"<script data-antes-de-pintar>(.*?)</script>", taller, re.S)


def test_con_la_barra_plegada_la_lista_sale_ya_escondida_antes_de_pintar(tmp_path):
    """Puesta sólo por el script de la vista, al final de la página, la lista
    se veía dos fotogramas y se iba (medido a 1200 px). Va delante de ella."""
    (guion,) = _antes_de_pintar_del_taller(CONTEXTO)
    for barra, esperado in (("'plegada'", ["sin-rail"]), ("undefined", [])):
        r = ejecutar(guion, tmp_path, previo=f"document.documentElement.dataset.barra = {barra};")
        assert r["errores"] == [] and r["clases"] == esperado, (barra, r["clases"])


def test_sin_sesion_la_lista_no_se_esconde_porque_nadie_la_devolveria():
    """Sin sesión el script de la vista no corre, y con él tampoco quien oye
    `hub:barra`: escondida antes de pintar, abrir la barra no la devolvería."""
    assert _antes_de_pintar_del_taller({**CONTEXTO, "session": None}) == []


# ── Sin sesión (C-0480) ──────────────────────────────────────────────────────
# Un slot sin ventana: el script sale pronto («este slot no tiene ventana
# abierta»), y lo que se enganchaba después no existía. El selector del
# teléfono es ahora el nombre de la barra: tiene que navegar igual.
SIN_SESION = {**CONTEXTO, "session": None, "ventana": None}


def test_sin_sesion_el_selector_del_telefono_navega_al_elegir_otro_sitio(tmp_path):
    r = ejecutar(script_de("trabajo.html", SIN_SESION), tmp_path, {}, accion="""
      const s = nodo('ir-a');
      s.value = '/trabajo?session=otra&ventana=2';
      s.selectedOptions = [{ dataset: { sesion: 'otra', ventana: '2' } }];
      s.disparar('change');
      registro.destino = location.href;
    """)
    assert r["errores"] == []
    assert r["sockets"] == []                      # de verdad salió sin sesión
    assert r["destino"] == "/trabajo?session=otra&ventana=2"


def test_sin_sesion_el_aviso_flotante_se_quita_tocandolo(tmp_path):
    r = ejecutar(script_de("trabajo.html", SIN_SESION), tmp_path, {}, accion="""
      registro.antes = nodo('estado').textContent;
      nodo('estado').disparar('click', { target: { closest: () => null } });
      registro.despues = nodo('estado').textContent;
    """)
    assert r["errores"] == []
    assert r["antes"] == "este slot no tiene ventana abierta"
    assert r["despues"] == ""
