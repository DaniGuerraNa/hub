"""La barra lateral de /trabajo: qué se enseña y con qué jerarquía.

Sale de un fallo de lectura real. La barra pintaba proyectos, slots y el rótulo
«Sesiones tmux» con estilos equivalentes, y el subtítulo del slot mostraba sólo
el último segmento de su ruta. Con el slot «respaldo pendiente» en
`~/dev/tienda`, eso daba:

    TIENDA                ← proyecto
      respaldo pendiente  ← slot
      tienda              ← ruta del slot, idéntica al nombre del proyecto

y se leía como si existieran dos proyectos Tienda. No los había: uno solo.
Aquí se fija lo que hace que eso no vuelva.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from hub import api, slots, snapshotter, tmux
from hub.models import Proyecto
from hub.registry import Atribuidor

# El home real: `ruta_corta` abrevia el del usuario que corre el hub, y cablear
# uno concreto haría pasar el test sólo en la máquina donde se escribió.
HOME = str(Path.home())


# ── la ruta tiene que leerse como una ruta ────────────────────────────────────

@pytest.mark.parametrize(
    "entrada,esperado",
    [
        (f"{HOME}/dev/tienda", "~/dev/tienda"),
        (HOME, "~"),
        ("/mnt/c/Users/ana/Escritorio/trabajo/plataforma", "…/trabajo/plataforma"),
        ("/tmp/demo", "/tmp/demo"),               # ya es corta: se deja entera
        (f"{HOME}/dev/tienda/", "~/dev/tienda"),  # sin barra final
        (None, ""),
        ("", ""),
    ],
)
def test_ruta_corta(entrada, esperado):
    assert api.ruta_corta(entrada) == esperado


def test_ruta_corta_conserva_el_padre():
    """Un solo segmento no distingue: el padre es lo que desambigua."""
    a = api.ruta_corta("/mnt/c/proyectos/tienda-main/web")
    b = api.ruta_corta("/mnt/c/otro/sitio/web")
    assert a != b


def test_el_slot_trae_su_ruta_corta(con):
    con.execute("INSERT INTO proyecto (id, nombre) VALUES ('tienda','Tienda')")
    slots.crear(con, "tienda", "respaldo pendiente", ruta=f"{HOME}/dev/tienda")
    (s,) = api.slots_de(con, "tienda")
    # El fallo original: el subtítulo era «tienda», igual que el proyecto.
    assert s["ruta_corta"] == "~/dev/tienda"
    assert s["ruta_corta"] != "tienda"


# ── la bandeja: una fila por VENTANA suelta ───────────────────────────────────
#
# Antes la unidad era la SESIÓN y el criterio por ventana, y eso producía el
# defecto que él vio: *«veo una ventana que me aparece sin vincular en organizar
# pero que sí me aparece en trabajo»*. Una sesión medio organizada salía arriba
# bajo su slot y abajo como pendiente, y al pulsar abajo se abría la ventana
# ACTIVA —normalmente una de las ya vinculadas—, así que la ventana suelta que
# justificaba la entrada no se veía por ningún lado.

@pytest.fixture
def escena(con, monkeypatch):
    """Una sesión con dos ventanas y otra con una, como la máquina real."""
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('demo','Demo','/tmp/demo')")
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    monkeypatch.setattr(tmux, "rama_git", lambda cwd: None)
    monkeypatch.setattr(
        tmux, "listar_paneles",
        lambda *a, **k: [
            {"session": "work", "window_idx": 0, "pane_idx": 0, "pane_id": "%1",
             "cwd": "/tmp/demo", "titulo": "Back", "comando": "claude", "activo": True},
            {"session": "work", "window_idx": 1, "pane_idx": 0, "pane_id": "%2",
             "cwd": "/tmp/demo", "titulo": "Front", "comando": "claude", "activo": False},
            {"session": "suelta", "window_idx": 0, "pane_idx": 0, "pane_id": "%3",
             "cwd": "/tmp/demo", "titulo": "Otra", "comando": "bash", "activo": False},
        ],
    )
    snapshotter.capturar(
        con, Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")])
    )
    return con


SESIONES = [{"session": "work", "paneles": 2}, {"session": "suelta", "paneles": 1}]


def _bandeja(con):
    return api.bandeja_de_ventanas(con, SESIONES, api.paneles_abiertos(con))


def test_sin_slots_salen_todas_las_ventanas(escena):
    sueltas, ocultas = _bandeja(escena)
    assert [(v["session"], v["ventana"]) for v in sueltas] == [
        ("work", 0), ("work", 1), ("suelta", 0)
    ]
    assert ocultas == []


def test_la_ventana_vinculada_sale_de_la_bandeja_y_la_otra_se_queda(escena):
    """🔴 El defecto que originó el cambio.

    Antes esto dejaba la SESIÓN `work` en la bandeja, así que salía a la vez
    aquí y arriba bajo su slot. Ahora sale lo que de verdad no tiene slot: la
    ventana 1, y sólo ella.
    """
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)

    sueltas, _ = _bandeja(escena)
    assert [(v["session"], v["ventana"]) for v in sueltas] == [("work", 1), ("suelta", 0)]


def test_cada_fila_lleva_a_su_propia_ventana(escena):
    """Sin el índice, pulsar abría la ventana activa: otra distinta."""
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)

    sueltas, _ = _bandeja(escena)
    work = next(v for v in sueltas if v["session"] == "work")
    assert work["ventana"] == 1 and work["pane_id"] == "%2"
    assert work["etiqueta"] == "Front"      # la ventana, no el nombre de la sesión


def test_con_todas_las_ventanas_en_slots_la_sesion_desaparece(escena):
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)
    slots.vincular(escena, "%2", slot_id)

    sueltas, _ = _bandeja(escena)
    assert [v["session"] for v in sueltas] == ["suelta"]


def test_una_sesion_que_el_snapshotter_no_ha_visto_sigue_visible(escena):
    """Sin paneles conocidos no se puede afirmar que esté organizada."""
    sesiones = [*SESIONES, {"session": "recien-creada", "paneles": 1}]
    sueltas, _ = api.bandeja_de_ventanas(escena, sesiones, api.paneles_abiertos(escena))
    nueva = next(v for v in sueltas if v["session"] == "recien-creada")
    assert nueva["desconocida"] is True and nueva["ventana"] is None


def test_una_ventana_partida_con_un_panel_vinculado_no_sale(escena, monkeypatch):
    """El mismo defecto por la otra puerta.

    Con el criterio «alguno de sus paneles sin slot», una ventana partida en dos
    con uno vinculado volvería a salir aquí *y* arriba bajo su slot.
    """
    monkeypatch.setattr(
        tmux, "listar_paneles",
        lambda *a, **k: [
            {"session": "work", "window_idx": 0, "pane_idx": 0, "pane_id": "%1",
             "cwd": "/tmp/demo", "titulo": "Back", "comando": "claude", "activo": True},
            {"session": "work", "window_idx": 0, "pane_idx": 1, "pane_id": "%9",
             "cwd": "/tmp/demo", "titulo": "Logs", "comando": "bash", "activo": False},
        ],
    )
    snapshotter.capturar(
        escena, Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")])
    )
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)

    sueltas, _ = api.bandeja_de_ventanas(
        escena, [{"session": "work", "paneles": 2}], api.paneles_abiertos(escena)
    )
    assert sueltas == []


# ── ocultar: que no estorbe sin que desaparezca ───────────────────────────────
#
# Pedido suyo: *«hay cosas que son servers de node o cosas así que no las
# necesito tener tan a la vista»*. No cierra nada ni toca tmux.

def test_ocultar_una_ventana_la_saca_de_la_bandeja(escena):
    slots.ocultar(escena, "work", 1)
    sueltas, ocultas = _bandeja(escena)
    assert ("work", 1) not in [(v["session"], v["ventana"]) for v in sueltas]
    assert ("work", 1) in [(v["session"], v["ventana"]) for v in ocultas]
    # La 0 de la misma sesión no se toca.
    assert ("work", 0) in [(v["session"], v["ventana"]) for v in sueltas]


def test_ocultar_la_sesion_entera_tapa_todas_sus_ventanas(escena):
    slots.ocultar(escena, "work")
    sueltas, ocultas = _bandeja(escena)
    assert [v["session"] for v in sueltas] == ["suelta"]
    assert len(ocultas) == 2


def test_lo_oculto_se_puede_volver_a_mostrar(escena):
    slots.ocultar(escena, "work", 1)
    slots.mostrar(escena, "work", 1)
    sueltas, ocultas = _bandeja(escena)
    assert ("work", 1) in [(v["session"], v["ventana"]) for v in sueltas]
    assert ocultas == []


def test_ocultar_no_se_cuenta_dos_veces(escena):
    """`INSERT OR IGNORE` sobre NULL no dedupe sin el índice de `IFNULL`."""
    slots.ocultar(escena, "work")
    slots.ocultar(escena, "work")
    assert len(api.ocultos(escena)) == 1


def test_lo_oculto_sigue_listado_aunque_la_ventana_ya_no_exista(escena):
    """Un servidor de node apagado hoy: sin esto no habría cómo destaparlo."""
    slots.ocultar(escena, "un-servidor-apagado")
    assert [v["session"] for v in api.ocultos(escena)] == ["un-servidor-apagado"]


def test_ocultar_tambien_vale_para_la_portada(escena):
    """El fallo que este cambio NO debe repetir: esconderlo en una pantalla y
    dejarlo a la vista en la otra."""
    antes = [p["pane_id"] for p in api.bandeja(escena)]
    assert "%3" in antes
    slots.ocultar(escena, "suelta", 0)
    assert "%3" not in [p["pane_id"] for p in api.bandeja(escena)]


# ── la jerarquía que ve el navegador ──────────────────────────────────────────

def test_en_uso_marca_los_proyectos_con_algo_que_mirar(escena):
    slots.crear(escena, "demo", "Trabajo")
    ctx = api.contexto_trabajo(escena, session="work", ventana=0)
    demo = next(p for p in ctx["proyectos"] if p["id"] == "demo")
    assert demo["en_uso"] is True


def test_un_proyecto_sin_slots_ni_ventanas_no_entra_en_la_barra(escena):
    escena.execute("INSERT INTO proyecto (id, nombre) VALUES ('quieto','Quieto')")
    ctx = api.contexto_trabajo(escena, session="work", ventana=0)
    quieto = next(p for p in ctx["proyectos"] if p["id"] == "quieto")
    assert quieto["en_uso"] is False


# ── el punto de estado ────────────────────────────────────────────────────────
#
# Sale de una pregunta suya: *"si tengo un segundo slot en ejecución y ese
# termina o se pausa para hacerme preguntas, quiero enterarme"*. El dato ya
# estaba en la base —`panel.titulo` se guarda con el glifo crudo de Claude
# Code— y no se usaba para nada.

@pytest.mark.parametrize(
    "panel,esperado",
    [
        # El spinner braille: está pensando.
        ({"titulo": "⠂ Continuar con los pendientes", "comando": "claude"}, "trabajando"),
        ({"titulo": "⠐ Otra cosa", "comando": "claude"}, "trabajando"),
        # ✳ es Claude quieto. NO se puede saber si acabó o si te espera.
        ({"titulo": "✳ Confirmar comprensión", "comando": "claude"}, "detenido"),
        # Una shell no reporta nada: tmux le pone el hostname.
        ({"titulo": "DESKTOP", "comando": "bash"}, "otro"),
        # 🔴 Los dos que me habrían salido mal mirando `pane_current_command`:
        # otro programa no es un asistente detenido...
        ({"titulo": "informe.md", "comando": "vim"}, "otro"),
        # ...y un panel recién abierto todavía no tiene título propio.
        ({"titulo": "", "comando": "claude"}, "otro"),
    ],
)
def test_estado_de_panel(panel, esperado):
    assert api.estado_de_panel(panel) == esperado


def test_un_slot_sin_panel_esta_cerrado():
    """None y «otro» no son lo mismo: uno no tiene ventana, el otro sí."""
    assert api.estado_de_panel(None) == "cerrado"


def test_el_glifo_tiene_una_sola_definicion():
    """El asistente y la barra leen «está pensando» del mismo sitio.

    Estaba duplicado en `asistente._es_spinner`. Dos copias del rango braille
    son dos definiciones que pueden separarse sin que nada avise.
    """
    from hub import asistente
    assert not hasattr(asistente, "_es_spinner")
    assert tmux.es_spinner("⠂ x") and not tmux.es_spinner("✳ x")


@pytest.fixture
def escena_con_estados(con, monkeypatch):
    """Dos slots del mismo proyecto: uno pensando y otro quieto."""
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('demo','Demo','/tmp/demo')")
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    monkeypatch.setattr(tmux, "rama_git", lambda cwd: None)
    monkeypatch.setattr(
        tmux, "listar_paneles",
        lambda *a, **k: [
            {"session": "work", "window_idx": 0, "pane_idx": 0, "pane_id": "%1",
             "cwd": "/tmp/demo", "titulo": "⠂ Migrando", "comando": "claude", "activo": True},
            {"session": "work", "window_idx": 1, "pane_idx": 0, "pane_id": "%2",
             "cwd": "/tmp/demo", "titulo": "✳ Listo", "comando": "claude", "activo": False},
        ],
    )
    return con


def _slots_de_demo(con):
    ctx = api.contexto_trabajo(con, session="work", ventana=0)
    demo = next(p for p in ctx["proyectos"] if p["id"] == "demo")
    return {s["nombre"]: s["estado"] for s in demo["slots"]}


def test_cada_slot_trae_el_estado_de_su_panel(escena_con_estados):
    a = slots.crear(escena_con_estados, "demo", "Migración")
    b = slots.crear(escena_con_estados, "demo", "Revisión")
    c = slots.crear(escena_con_estados, "demo", "Sin abrir")
    snapshotter.capturar(
        escena_con_estados,
        Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")]),
    )
    slots.vincular(escena_con_estados, "%1", a)
    slots.vincular(escena_con_estados, "%2", b)
    assert c  # existe, pero no tiene panel

    estados = _slots_de_demo(escena_con_estados)
    assert estados == {
        "Migración": "trabajando",
        "Revisión": "detenido",
        "Sin abrir": "cerrado",
    }


def test_los_cuatro_estados_tienen_estilo():
    """Un estado sin CSS se pinta con el punto de acento y miente.

    Es el fallo probable al añadir uno nuevo: se toca `estado_de_panel` y se
    olvida la hoja de estilo, que está en otro archivo.
    """
    html = (Path(__file__).parents[1] / "src/hub/templates/trabajo.html").read_text("utf-8")
    for estado in ("trabajando", "detenido", "otro", "cerrado"):
        assert f".punto.{estado}" in html, f"«{estado}» no tiene estilo"
    # Lo único que se mueve es «trabajando»: si el detenido también pulsara, la
    # barra entera parecería una alarma.
    assert "prefers-reduced-motion" in html


# ── el latido: que el punto no se quede congelado ─────────────────────────────
#
# El punto existe para enterarse de que un segundo slot paró. Pintado sólo al
# cargar la página, se enteraba únicamente quien recargara — o sea, lo contrario
# de para lo que se hizo.

def _escena_pulsante(con):
    """La escena de estados, ya capturada y con los dos slots vinculados."""
    a = slots.crear(con, "demo", "Migración")
    b = slots.crear(con, "demo", "Revisión")
    slots.crear(con, "demo", "Sin abrir")
    snapshotter.capturar(
        con, Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")])
    )
    slots.vincular(con, "%1", a)
    slots.vincular(con, "%2", b)
    return a, b


def test_el_pulso_da_el_estado_de_todos_los_slots_activos(escena_con_estados):
    """Todos, no sólo los del proyecto abierto: el raíl los enseña todos."""
    a, b = _escena_pulsante(escena_con_estados)
    slots_ = api.pulso_trabajo(escena_con_estados)["slots"]
    assert slots_[a] == "trabajando"
    assert slots_[b] == "detenido"
    assert len(slots_) == 3  # el tercero, sin panel, también viene: «cerrado»


def test_el_pulso_dice_lo_mismo_que_el_primer_pintado(escena_con_estados):
    """Dos caminos para el mismo dato es dos formas de que uno mienta.

    El servidor pinta el punto con `contexto_trabajo` y el navegador lo repinta
    con `pulso_trabajo`. Si divergen, la página cambia de opinión sola a los
    cinco segundos sin que haya pasado nada.
    """
    _escena_pulsante(escena_con_estados)
    del_pulso = api.pulso_trabajo(escena_con_estados)["slots"]
    ctx = api.contexto_trabajo(escena_con_estados, session="work", ventana=0)
    demo = next(p for p in ctx["proyectos"] if p["id"] == "demo")
    assert {s["id"]: s["estado"] for s in demo["slots"]} == del_pulso


def test_el_pulso_solo_trae_las_notas_que_se_le_piden(escena_con_estados):
    """Las notas son texto largo y el latido va cada cinco segundos.

    Se piden las del panel derecho —una o dos— y no las de los veinte slots.
    """
    a, b = _escena_pulsante(escena_con_estados)
    api.guardar_nota(escena_con_estados, a, "lo que quedó pendiente")
    api.guardar_nota(escena_con_estados, b, "no debería viajar")
    assert api.pulso_trabajo(escena_con_estados, [a])["notas"] == {
        a: "lo que quedó pendiente"
    }


def test_el_pulso_no_se_cae_con_un_slot_que_ya_no_existe(escena_con_estados):
    """La página lleva horas abierta: el slot que pide pudo borrarse."""
    _escena_pulsante(escena_con_estados)
    assert api.pulso_trabajo(escena_con_estados, [9999])["notas"] == {}


def test_el_punto_lleva_el_id_de_su_slot(escena_con_estados):
    """Sin esto el latido no sabe qué punto es de quién.

    Es el fallo silencioso de este cambio: el HTML se sirve igual de bien, el
    latido corre, y ningún punto se actualiza nunca.
    """
    html = (Path(__file__).parents[1] / "src/hub/templates/trabajo.html").read_text("utf-8")
    assert "data-slot-punto" in html
    # El JS lo lee por `dataset`, que camelliza el guión. Un `data-slotPunto`
    # en el HTML no existiría para él.
    assert "dataset.slotPunto" in html


# ── atar una ventana a un trabajo de otro proyecto ────────────────────────────
#
# La ruta no siempre dice de qué va el trabajo: se puede estar en una carpeta
# cualquiera hablando del hub. Hasta aquí la barra sólo ofrecía slots del
# proyecto que salía del `cwd`, así que ese caso no tenía salida ninguna — el
# panel explicaba por qué no se podía hacer nada y la ventana se quedaba fuera.

@pytest.fixture
def escena_ajena(con, monkeypatch):
    """Dos proyectos, y una ventana en una carpeta que no es de ninguno."""
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('demo','Demo','/tmp/demo')")
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('hub','Hub','/tmp/hub')")
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    monkeypatch.setattr(tmux, "rama_git", lambda cwd: None)
    monkeypatch.setattr(
        tmux, "listar_paneles",
        lambda *a, **k: [
            {"session": "suelta", "window_idx": 0, "pane_idx": 0, "pane_id": "%9",
             "cwd": "/tmp/en-ningun-sitio", "titulo": "✳ Hablando del hub",
             "comando": "claude", "activo": True},
        ],
    )
    snapshotter.capturar(
        con,
        Atribuidor([
            Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo"),
            Proyecto(id="hub", nombre="Hub", asiento="/tmp/hub"),
        ]),
    )
    return con


def _ventana(con):
    return api.contexto_trabajo(con, session="suelta", ventana=0)["vinculable"]


def test_slots_activos_traen_el_nombre_de_su_proyecto(escena_ajena):
    """Sin el nombre, el desplegable enseña dos «Main» y no se sabe cuál es cuál."""
    slots.crear(escena_ajena, "hub", "Hub - Dev")
    (s,) = api.slots_activos(escena_ajena)
    assert s["proyecto_nombre"] == "Hub"


def test_una_ventana_sin_proyecto_puede_atarse_a_un_slot_existente(escena_ajena):
    """El caso que no tenía salida: sin proyecto no se ofrecía NADA."""
    slot_id = slots.crear(escena_ajena, "hub", "Hub - Dev")
    v = _ventana(escena_ajena)

    assert v["proyecto_id"] is None      # la ruta sigue sin ser de nadie
    assert not v["slots"]                # y por eso no hay hermanos
    assert [s["id"] for s in v["slots_ajenos"]] == [slot_id]


def test_vincular_a_otro_proyecto_cambia_el_trabajo_pero_no_la_ruta(escena_ajena):
    """🔴 Los dos proyectos hacen falta y significan cosas distintas.

    `proyecto_id` es un hecho de la ruta y decide si se puede CREAR un slot.
    `proyecto_efectivo` es de qué trabajo es la ventana, y es lo que miran la
    nota y los lienzos. Colapsarlos hacía que una ventana vinculada a un slot
    de otro proyecto enseñara los lienzos del proyecto de su carpeta.
    """
    slot_id = slots.crear(escena_ajena, "hub", "Hub - Dev")
    slots.vincular(escena_ajena, "%9", slot_id)

    v = _ventana(escena_ajena)
    assert v["proyecto_efectivo"] == "hub"
    assert v["proyecto_id"] is None
    assert v["slot"]["id"] == slot_id


def test_mover_no_ofrece_el_slot_en_el_que_ya_estas(escena_ajena):
    a = slots.crear(escena_ajena, "hub", "Hub - Dev")
    slots.crear(escena_ajena, "demo", "Otro")
    slots.vincular(escena_ajena, "%9", a)

    v = _ventana(escena_ajena)
    assert a not in [s["id"] for s in v["slots_ajenos"]]
    assert [s["nombre"] for s in v["slots_ajenos"]] == ["Otro"]


def test_el_desplegable_de_otro_proyecto_sale_en_el_html(escena_ajena):
    """Que el dato exista no basta: la plantilla tenía que ofrecerlo."""
    slots.crear(escena_ajena, "hub", "Hub - Dev")
    html = (Path(__file__).parents[1] / "src/hub/templates/trabajo.html").read_text("utf-8")
    # El bloque «Sin proyecto» ya no es sólo una explicación de por qué no.
    assert "Atarla a un slot que ya existe" in html
    assert "opciones_de_slot([], v.slots_ajenos)" in html
    # Y el panel de lienzos mira el proyecto del trabajo, no el de la carpeta.
    assert 'data-proyecto="{{ v.proyecto_efectivo or \'\' }}"' in html


# ── la franja de pestañas: de quién es cada ventana ───────────────────────────
#
# 🔴 Segunda mitad del mismo defecto, y la que quedaba abierta. Arreglar la
# bandeja (decisión 179) quitó el duplicado de la LISTA, pero la franja de
# pestañas seguía pintando las tres ventanas de una sesión idénticas bajo el
# rótulo de un slot que sólo es dueño de dos. Él lo siguió reportando: «veo una
# en sin organizar que también está en trabajo», y tenía razón.
#
# La causa no era la lógica: era que la franja se pedía a `tmux.listar_ventanas`
# desde la ruta, saltándose `api.py`. tmux no sabe de slots, así que la franja
# no podía saberlo por mucho que la bandeja estuviera bien. Es literalmente el
# defecto que `CLAUDE.md` describe al exigir una sola costura de lectura.

def _con_ventanas(monkeypatch, indices):
    monkeypatch.setattr(
        tmux, "listar_ventanas",
        lambda s, dados=None: [{"indice": i, "etiqueta": f"w{i}", "activa": i == 0,
                    "paneles": 1, "nombre": f"w{i}", "comando": "claude",
                    "renombrada": False, "ancho": None, "cwd": "/tmp/demo"}
                   for i in indices])


def test_la_pestana_de_otra_ventana_del_slot_no_lleva_marca(escena, monkeypatch):
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)
    slots.vincular(escena, "%2", slot_id)
    _con_ventanas(monkeypatch, [0, 1])

    v = api.ventanas_de_sesion(escena, "work", slot_id)
    assert [x["pertenece"] for x in v] == ["este", "este"]


def test_una_ventana_sin_slot_se_marca_aunque_su_sesion_tenga_uno(escena, monkeypatch):
    """El caso real: `Personal` con dos ventanas del slot «Hub - Dev» y una
    suelta. La suelta sale en la bandeja Y como pestaña bajo ese rótulo."""
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)
    _con_ventanas(monkeypatch, [0, 1])

    v = api.ventanas_de_sesion(escena, "work", slot_id)
    assert [x["pertenece"] for x in v] == ["este", "ninguno"]
    # Y es exactamente la misma que la bandeja lista abajo: las dos mitades de
    # la pantalla tienen que decir lo mismo de la misma ventana.
    sueltas, _ = _bandeja(escena)
    assert ("work", 1) in [(s["session"], s["ventana"]) for s in sueltas]


def test_una_ventana_de_OTRO_slot_dice_de_cual(escena, monkeypatch):
    """Una sesión puede tener ventanas de dos slots. «No es de éste» deja a
    medias: la pregunta siguiente es de cuál sí."""
    mio = slots.crear(escena, "demo", "Trabajo")
    ajeno = slots.crear(escena, "demo", "Otra cosa")
    slots.vincular(escena, "%1", mio)
    slots.vincular(escena, "%2", ajeno)
    _con_ventanas(monkeypatch, [0, 1])

    v = api.ventanas_de_sesion(escena, "work", mio)
    assert [x["pertenece"] for x in v] == ["este", "otro"]
    assert v[1]["slot"]["nombre"] == "Otra cosa"


def test_una_ventana_que_el_snapshotter_no_ha_visto_NO_es_huerfana(escena, monkeypatch):
    """🔴 El muestreo va hasta un ciclo por detrás de tmux. Una ventana recién
    creada no está en la última muestra, y marcarla «sin slot» durante 20 s
    —justo mientras uno la acaba de crear y la está mirando— sería cambiar una
    mentira por otra."""
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)
    _con_ventanas(monkeypatch, [0, 1, 9])   # la 9 no existe en la muestra

    v = api.ventanas_de_sesion(escena, "work", slot_id)
    assert v[2]["pertenece"] == "nueva"
    assert v[2]["slot"] is None


def test_sin_slot_en_la_cabecera_no_hay_nada_que_contradecir(escena, monkeypatch):
    """Se entra por `?session=` desde la bandeja: la cabecera no anuncia ningún
    slot, así que una ventana vinculada no tiene que justificarse."""
    slot_id = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", slot_id)
    _con_ventanas(monkeypatch, [0, 1])

    v = api.ventanas_de_sesion(escena, "work", None)
    assert v[0]["pertenece"] == "este"
    assert v[1]["pertenece"] == "ninguno"


def test_una_ventana_partida_con_un_panel_vinculado_es_del_slot(escena, monkeypatch):
    """Mismo criterio que la bandeja: basta con que UN panel tenga slot. Si aquí
    se usara otro, la franja y la bandeja volverían a contradecirse — que es
    exactamente el defecto, servido por otra puerta."""
    slot_id = slots.crear(escena, "demo", "Trabajo")
    escena.execute(
        "UPDATE panel SET pane_idx=1 WHERE pane_id='%2'"
    )
    escena.execute("UPDATE panel SET window_idx=0 WHERE pane_id='%2'")
    slots.vincular(escena, "%2", slot_id)
    _con_ventanas(monkeypatch, [0])

    v = api.ventanas_de_sesion(escena, "work", slot_id)
    assert v[0]["pertenece"] == "este"


# ── el latido suelta las ventanas que ya no están (C-0234, decisión 398) ─────

def test_el_pulso_trae_los_paneles_y_el_servidor_de_la_misma_muestra(escena_con_estados):
    """Para que la página quite las filas de las ventanas que murieron por
    dentro (un `exit`): del muestreo, nunca de tmux en vivo."""
    _escena_pulsante(escena_con_estados)
    pulso = api.pulso_trabajo(escena_con_estados)
    assert sorted(pulso["paneles"]) == ["%1", "%2"]
    assert pulso["ventanas"] == ["work:0", "work:1"]
    assert pulso["servidor"] == 100


def test_sin_muestra_viva_el_pulso_no_dice_que_no_haya_paneles(con):
    """`None` y no `[]`: una lista vacía haría que la página lo quitara todo."""
    pulso = api.pulso_trabajo(con)
    assert pulso["paneles"] is None and pulso["ventanas"] is None and pulso["servidor"] is None


def test_cada_fila_lleva_todos_los_paneles_de_su_ventana(con, monkeypatch):
    """Una ventana partida que pierde su primer panel sigue viva con el otro:
    con un solo `pane_id` por fila, el latido la quitaría estando viva."""
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('demo','Demo','/tmp/demo')")
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    monkeypatch.setattr(tmux, "rama_git", lambda cwd: None)
    monkeypatch.setattr(tmux, "listar_paneles", lambda *a, **k: [
        {"session": "work", "window_idx": 0, "pane_idx": 0, "pane_id": "%1",
         "cwd": "/tmp/demo", "titulo": "a", "comando": "bash", "activo": True},
        {"session": "work", "window_idx": 0, "pane_idx": 1, "pane_id": "%4",
         "cwd": "/tmp/demo", "titulo": "b", "comando": "bash", "activo": False},
        {"session": "suelta", "window_idx": 0, "pane_idx": 0, "pane_id": "%3",
         "cwd": "/tmp/demo", "titulo": "c", "comando": "bash", "activo": False},
        {"session": "suelta", "window_idx": 0, "pane_idx": 1, "pane_id": "%5",
         "cwd": "/tmp/demo", "titulo": "d", "comando": "bash", "activo": False},
    ])
    atr = Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")])
    snapshotter.capturar(con, atr)
    slot = slots.crear(con, "demo", "Partida")
    slots.vincular(con, "%1", slot)
    snapshotter.capturar(con, atr)

    ctx = api.contexto_trabajo(con, session="work", ventana=0)
    demo = next(p for p in ctx["proyectos"] if p["id"] == "demo")
    [ventana] = next(s for s in demo["slots"] if s["id"] == slot)["ventanas"]
    assert ventana["panes"] == ["%1", "%4"]

    visibles, _ = api.bandeja_de_ventanas(con, [{"session": "suelta", "paneles": 2}], api.paneles_abiertos(con))
    assert visibles[0]["panes"] == ["%3", "%5"]



def test_las_filas_pintadas_llevan_sus_paneles_y_su_sitio(escena, monkeypatch):
    """Revisor de C-0234: los tests de JS usan un DOM de mentira; esto mira el
    HTML de verdad, en la bandeja (las ventanas sin slot)."""
    from fastapi.testclient import TestClient
    from hub import db, web
    ruta = escena.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(Path(ruta)))
    html = TestClient(web.app).get("/trabajo?session=suelta").text
    assert 'data-panes="%3" data-sitio="suelta:0"' in html


def test_la_pagina_abre_la_ventana_pulsada_del_slot_aunque_viva_en_otra_sesion(con, monkeypatch):
    """C-0242: un slot con su ventana en `mesa` y otras en `work`. El
    enlace de una de `work` abría la terminal en la primera del slot; ahora la
    terminal (`SESION`/`VENTANA`) y la fila marcada son las pulsadas."""
    from fastapi.testclient import TestClient
    from hub import db, web
    con.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('demo','Demo','/tmp/demo')")
    monkeypatch.setattr(tmux, "servidor", lambda: 100)
    monkeypatch.setattr(tmux, "rama_git", lambda cwd: None)
    monkeypatch.setattr(tmux, "listar_paneles", lambda *a, **k: [
        {"session": "mesa", "window_idx": 0, "pane_idx": 0, "pane_id": "%55",
         "cwd": "/tmp/demo", "titulo": "✳ Servicio", "comando": "claude", "activo": True},
        {"session": "work", "window_idx": 5, "pane_idx": 0, "pane_id": "%24",
         "cwd": "/tmp/demo", "titulo": "✳ Endpoint", "comando": "bash", "activo": True},
        {"session": "work", "window_idx": 11, "pane_idx": 0, "pane_id": "%29",
         "cwd": "/tmp/demo", "titulo": "✳ HU-90486", "comando": "bash", "activo": False},
    ])
    atr = Atribuidor([Proyecto(id="demo", nombre="Demo", asiento="/tmp/demo")])
    snapshotter.capturar(con, atr)
    slot = slots.crear(con, "demo", "Trabajo")
    for pane in ("%55", "%24", "%29"):
        slots.vincular(con, pane, slot)
    snapshotter.capturar(con, atr)
    ruta = con.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(Path(ruta)))

    html = TestClient(web.app).get("/trabajo?session=work&ventana=11").text
    assert 'const SESION = "work";' in html and "const VENTANA = 11;" in html
    assert re.search(r'class="ventana-item activa"\s+href="/trabajo\?session=work&(?:amp;)?ventana=11"', html)
    html = TestClient(web.app).get(f"/trabajo?slot={slot}").text
    assert 'const SESION = "mesa";' in html and "const VENTANA = 0;" in html


# ── «Sin organizar»: el nombre entero y las acciones bajo ⋯ (C-0349) ─────────

def _trabajo_html(con, monkeypatch, url: str) -> str:
    from fastapi.testclient import TestClient
    from hub import db, web
    ruta = con.execute("PRAGMA database_list").fetchone()[2]
    monkeypatch.setattr(web, "conexion", lambda: db.conectar(Path(ruta)))
    monkeypatch.setattr(web.api, "ventana_activa", lambda s: 0)
    return TestClient(web.app).get(url).text


def _fila_suelta(html: str, sitio: str) -> str:
    """El marcado de una fila de «Sin organizar», hasta la siguiente o el final del raíl."""
    inicio = html.index(f'data-sitio="{sitio}"')
    fin = min(i for i in (html.find('<div class="fila-suelta"', inicio), html.find("</nav>", inicio)) if i != -1)
    return html[inicio:fin]


def test_ocultar_y_cerrar_una_ventana_suelta_van_bajo_sus_tres_puntos(escena, monkeypatch):
    """UI-09: «Ocultar» y «Cerrar» iban en fila con `opacity:0`: invisibles,
    pero se comían 96 px de una fila de 219 y el nombre salía partido en cinco
    líneas; con el dedo, sin `hover`, se pulsaba un «Cerrar» que no se veía.
    Ahora van en un menú ⋯, como en el resto del hub, y «Cerrar» sigue por su
    puerta, con su confirmación (decisión 396)."""
    html = _trabajo_html(escena, monkeypatch, "/trabajo?session=work")
    fila = _fila_suelta(html, "suelta:0")
    assert '<details class="menu der"' in fila
    menu = fila[fila.index('<details class="menu der"'):]
    assert 'name="accion" value="ocultar"' in menu
    assert 'name="accion" value="cerrar_ventana"' in menu
    cerrar = menu[menu.index('value="cerrar_ventana"') - 900:menu.index('value="cerrar_ventana"')]
    assert "data-confirmar=" in cerrar and 'name="servidor" value="100"' in menu
    # Fuera del menú, en la fila, sólo el enlace: nada invisible que ocupe sitio.
    assert 'class="ocultar-una' not in html
    assert ".ocultar-una { opacity:0" not in html


# ── el selector del teléfono dice lo que se ve (C-0350) ──────────────────────

def _selector(html: str) -> str:
    return html[html.index('<select id="ir-a"'):html.index("</select>", html.index('<select id="ir-a"'))]


def _marcadas(html: str) -> list[str]:
    """El texto de las opciones marcadas del `select` del teléfono."""
    return [re.sub(r"\s+", " ", t).strip()
            for t in re.findall(r"<option[^>]*\bselected\b[^>]*>(.*?)</option>", _selector(html), re.S)]


def test_entrar_a_trabajo_sin_pedir_nada_marca_en_el_selector_la_ventana_que_se_ve(escena, monkeypatch):
    """UI-11: sin nada pedido se enseña la primera sesión, pero sin saber qué
    ventana: no se marcaba ninguna opción y el teléfono enseñaba la primera de
    la lista («principal · sin ventana») con la terminal de otra sesión debajo."""
    html = _trabajo_html(escena, monkeypatch, "/trabajo")
    assert 'const SESION = "suelta";' in html
    assert _marcadas(html) == ["Otra · suelta"]


def test_una_ventana_que_no_esta_en_la_lista_sale_marcada_como_viendo(escena, monkeypatch):
    """Oculta (o aún sin muestrear) no sale en «Sin organizar»: el selector lo
    dice con una primera opción en vez de marcar otra cosa."""
    slots.ocultar(escena, "suelta", 0)
    html = _trabajo_html(escena, monkeypatch, "/trabajo?session=suelta&ventana=0")
    assert _marcadas(html) == ["Viendo: suelta:0 · sin slot"]


def _opciones(html: str, grupo: str | None = None) -> list[tuple[str, str]]:
    """(valor, texto) de las opciones del selector, o sólo las de un grupo."""
    sel = _selector(html)
    if grupo is not None:
        sel = sel.split(f'<optgroup label="{grupo}">', 1)[1].split("</optgroup>", 1)[0]
    return [(v, re.sub(r"\s+", " ", t).strip())
            for v, t in re.findall(r'<option value="([^"]*)"[^>]*>(.*?)</option>', sel, re.S)]


def test_el_selector_lista_las_ventanas_de_cada_slot(escena, monkeypatch):
    """C-0479: en el teléfono el selector es el árbol. Elegía slots y dejaba la
    ventana a la franja de pestañas; ahora cada ventana es una opción, con la
    misma etiqueta que el árbol y nada que no sea una ventana del slot."""
    trabajo = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", trabajo)
    slots.vincular(escena, "%2", trabajo)
    html = _trabajo_html(escena, monkeypatch, f"/trabajo?slot={trabajo}")
    assert _opciones(html, "Demo") == [
        ("/trabajo?session=work&ventana=0", "Trabajo › Back"),
        ("/trabajo?session=work&ventana=1", "Trabajo › Front"),
    ]


def test_en_el_selector_los_slots_sin_ventana_van_al_final(escena, monkeypatch):
    """Juntos, en su grupo y detrás de «Sin organizar»: eran once «· sin
    ventana» repartidos entre los proyectos de una lista plana de sesenta."""
    cerrado = slots.crear(escena, "demo", "aa cerrado")
    abierto = slots.crear(escena, "demo", "zz abierto")
    slots.vincular(escena, "%2", abierto)
    html = _trabajo_html(escena, monkeypatch, f"/trabajo?slot={abierto}")
    sel = _selector(html)
    assert _opciones(html, "Demo") == [("/trabajo?session=work&ventana=1", "zz abierto › Front")]
    assert _opciones(html, "Sin ventana abierta") == [(f"/trabajo?slot={cerrado}", "aa cerrado · Demo")]
    assert sel.index('label="Sin organizar"') < sel.index('label="Sin ventana abierta"')
    assert _marcadas(html) == ["zz abierto › Front"]


def test_el_selector_tiene_una_sola_opcion_de_slot_nuevo(escena, monkeypatch):
    """Era una por proyecto —catorce—, más un «· sin slots» por cada proyecto
    con ventanas y sin slots. Crear se elige proyecto en el diálogo."""
    escena.execute("INSERT INTO proyecto (id, nombre, asiento) VALUES ('otro','Otro','/tmp/otro')")
    trabajo = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", trabajo)
    sel = _selector(_trabajo_html(escena, monkeypatch, f"/trabajo?slot={trabajo}"))
    assert sel.count("data-nuevo-slot") == 1
    assert '<option value="" data-nuevo-slot="">+ Slot nuevo…</option>' in sel
    assert "sin slots" not in sel and "/proyecto/" not in sel


def test_el_selector_marca_la_ventana_que_se_ve(escena, monkeypatch):
    """Por sesión y ventana, no por slot: con dos ventanas del mismo slot,
    marcar el slot no decía cuál de las dos está debajo (C-0350)."""
    trabajo = slots.crear(escena, "demo", "Trabajo")
    slots.vincular(escena, "%1", trabajo)
    slots.vincular(escena, "%2", trabajo)
    assert _marcadas(_trabajo_html(escena, monkeypatch, "/trabajo?session=work&ventana=1")) \
        == ["Trabajo › Front"]
    assert _marcadas(_trabajo_html(escena, monkeypatch, f"/trabajo?slot={trabajo}")) \
        == ["Trabajo › Back"]


def test_un_slot_sin_ventana_que_se_esta_mirando_sale_marcado(escena, monkeypatch):
    cerrado = slots.crear(escena, "demo", "aa cerrado")
    assert _marcadas(_trabajo_html(escena, monkeypatch, f"/trabajo?slot={cerrado}")) \
        == ["aa cerrado · Demo"]


# ── lo que lleva 14 días sin uso (C-0352, C-0565) ─────────────────────────────
# Lo de los Claude, con su conversación, está en `test_ventanas_sin_uso.py`.

# Lo que corre AHORA en cada panel de `escena`, como lo diría tmux.
_EN_VIVO = {("work", 0): [("%1", "claude")], ("work", 1): [("%2", "claude")], ("suelta", 0): [("%3", "bash")]}
#: Un «ahora» de las pruebas: tmux arrancó en el segundo 1000, y esto es 15 días después.
_AHORA = 1000 + 15 * 86400


def _actividad(monkeypatch, comandos=None, reposo=True, **por_sitio):
    """tmux arrancó en el segundo 1000; cada ventana, su última actividad y,
    salvo que se diga otra cosa en `comandos`, lo que corre en `_EN_VIVO`.
    Los pids son de mentira: si la shell está en reposo lo dice `reposo`."""
    from hub import procesos
    monkeypatch.setattr(procesos, "shell_en_reposo", lambda pid, shells: reposo)
    vivos = {**_EN_VIVO, **(comandos or {})}
    ventanas = {}
    for s, t in por_sitio.items():
        clave = (s.split("_")[0], int(s.split("_")[1]))
        ventanas[clave] = {"actividad": t, "paneles": [
            {"pane_id": pane, "pid": 10 + i, "comando": cmd} for i, (pane, cmd) in enumerate(vivos[clave])]}
    monkeypatch.setattr(tmux, "actividad_de_ventanas", lambda: (1000, ventanas))


def _sin_uso(con):
    return api.ventanas_sin_uso(con, api.paneles_abiertos(con), ahora=_AHORA)


def test_se_ofrece_cerrar_las_shells_sin_actividad_en_catorce_dias(escena, monkeypatch):
    """HER-30: tras la restauración vuelven como `bash` las ventanas de todo
    lo que había. Sólo las shells sin salida en 14 días: un agente sin
    conversación conocida no, y una shell que se usó tampoco."""
    _actividad(monkeypatch, work_0=1000, work_1=1003, suelta_0=1004)
    quietas = _sin_uso(escena)
    assert [(v["session"], v["ventana"], v["pane_id"], v["tipo"]) for v in quietas["ventanas"]] == [
        ("suelta", 0, "%3", "shell")]
    assert quietas["dias"] == 14 and quietas["ventanas"][0]["desde"]

    _actividad(monkeypatch, work_0=1000, work_1=1003, suelta_0=_AHORA - 13 * 86400)
    assert _sin_uso(escena)["ventanas"] == []


def test_lo_que_corre_ahora_manda_sobre_lo_que_dijo_la_muestra(escena, monkeypatch):
    """Revisión cruzada: la muestra decía `bash`, pero tmux dice ahora que
    corre otra cosa; la actividad vieja no basta."""
    _actividad(monkeypatch, {("suelta", 0): [("%3", "sleep")]}, suelta_0=1004)
    assert _sin_uso(escena)["ventanas"] == []


def test_una_shell_que_no_esta_en_reposo_no_se_ofrece(escena, monkeypatch):
    """tmux dice `bash`, pero ejecuta un guion o tiene algo debajo."""
    _actividad(monkeypatch, reposo=False, suelta_0=1004)
    assert _sin_uso(escena)["ventanas"] == []


def test_una_shell_oculta_a_mano_no_se_ofrece(escena, monkeypatch):
    _actividad(monkeypatch, suelta_0=1000)
    slots.ocultar(escena, "suelta", 0)
    assert _sin_uso(escena)["ventanas"] == []


def test_sin_servidor_de_tmux_no_se_ofrece_nada(escena, monkeypatch):
    monkeypatch.setattr(tmux, "actividad_de_ventanas", lambda: (None, {}))
    assert _sin_uso(escena) == {"dias": 14, "ventanas": []}


def test_trabajo_ofrece_lo_que_lleva_dos_semanas_sin_uso_con_casillas_y_confirmacion(escena, monkeypatch):
    """Ofrecer, no hacer (regla dura 3): ninguna va marcada, el botón pide
    confirmación, dice que cerrar un Claude termina su proceso, y lleva el
    servidor de la muestra (396)."""
    import time
    _actividad(monkeypatch, work_0=1000, suelta_0=1000)
    html = _trabajo_html(escena, monkeypatch, "/trabajo?session=work")
    grupo = html[html.index('<details class="quietas">'):]
    grupo = grupo[:grupo.index("</details>")]
    assert "1 ventana sin usar en 14 días" in grupo
    assert '<form method="post" action="/trabajo/cerrar-quietas"' in grupo and "data-confirmar=" in grupo
    assert "Cerrar un Claude termina el proceso: la conversación queda y se puede reanudar" in grupo
    assert '<input type="checkbox" name="pane_id" value="%3">' in grupo
    assert "checked" not in grupo
    assert 'name="servidor" value="100"' in grupo

    _actividad(monkeypatch, work_0=1000, suelta_0=int(time.time()))
    assert '<details class="quietas">' not in _trabajo_html(escena, monkeypatch, "/trabajo?session=work")
