"""El secretario abre una sesión de Claude con un encargo en un slot que ya
existe (C-0585, decisión 513).

Medido en su memoria: tres veces le pidió «ábreme una sesión de Claude para
X» y el secretario lo resolvió con `crear_slot` o `abrir_slot`, que él
rechazó. Aquí se prueba la puerta (`agentes.abrir_en_slot`) y la acción: que
se niega donde no debe, que la ventana queda atada al slot con un tmux de
verdad, que el encargo nunca va escrito en la línea, que sigue el modo que
eligió él y que una ventana que muere al arrancar se dice. Lo que hace
`claude` con el texto —que la skill se invoca con sus argumentos limpios— se
midió en un panel real y está en «Cómo se probó» de la ficha.
"""
from __future__ import annotations

import shlex

import pytest

from hub import agentes, config, db, orquestador, permisos_ventana, slots, tmux
from hub.secretario import herramientas, memoria, piezas, servicio
from hub.secretario.acciones import pc

ENCARGO = "/trace la segunda petición, con \"comillas\", $(whoami) y `uname`"


@pytest.fixture
def hub(con, tmp_path, monkeypatch):
    """Un proyecto `ask` con su slot «Trabajo», en una carpeta que existe."""
    carpeta = tmp_path / "trabajo"
    carpeta.mkdir()
    con.execute("INSERT INTO proyecto (id, nombre, asiento, guardrail) VALUES ('trabajo','Trabajo',?,'ask')",
                (str(carpeta),))
    con.execute("INSERT INTO slot (id, proyecto_id, nombre, ruta, creado_en) VALUES (1,'trabajo','Trabajo',?,'x')",
                (str(carpeta),))
    real = db.conectar
    monkeypatch.setattr(pc.db, "conectar", lambda *a, **k: real(tmp_path / "hub.db"))
    monkeypatch.setattr(orquestador, "viva", lambda: None)
    return con


@pytest.fixture
def abiertas(monkeypatch):
    """`slots.abrir` fingido: apunta la línea con el encargo ya puesto en su
    sitio (se lee al abrir, como lo leería la shell)."""
    lista: list[dict] = []

    def abrir(con, slot_id, session=None, conservar_al_morir=False, comando=None):
        lista.append({"slot": slot_id, "linea": comando, "completa": agentes.linea_completa(comando),
                      "conservar": conservar_al_morir})
        return "%9"
    monkeypatch.setattr(slots, "abrir", abrir)
    monkeypatch.setattr("hub.entrevistador.comprobar_arranque", lambda pane_id: None)
    return lista


def _encargo_de(linea: str) -> str:
    return shlex.split(linea)[-1]


# ── dónde se niega ───────────────────────────────────────────────────────────

def test_se_niega_en_un_proyecto_never_sin_abrir_nada(hub, abiertas):
    hub.execute("UPDATE proyecto SET guardrail = 'never'")
    with pytest.raises(agentes.GuardrailBloqueado, match="never"):
        agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)
    assert abiertas == []


def test_se_niega_en_el_slot_de_la_tarea_viva_del_orquestador(hub, abiertas, monkeypatch):
    """Otra sesión dentro le mezclaría el trabajo que espera (254-256)."""
    monkeypatch.setattr(orquestador, "viva", lambda: {"id": "t-1", "abiertas": [{"slot_id": 1}]})
    with pytest.raises(agentes.SlotOcupado, match="t-1"):
        agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)
    assert abiertas == []


def test_un_slot_que_no_existe_o_un_encargo_vacio_no_abren(hub, abiertas):
    with pytest.raises(ValueError, match="ningún slot"):
        agentes.abrir_en_slot(hub, 99, ENCARGO, marca=pc.MARCA_SESION)
    with pytest.raises(ValueError, match="encargo"):
        agentes.abrir_en_slot(hub, 1, "   ", marca=pc.MARCA_SESION)
    assert abiertas == []


def test_sin_marca_no_abre_porque_una_skill_se_comeria_la_frase_del_modo(hub, abiertas):
    """Medido en un panel real: con `/skill` en la primera línea, todo lo que
    viene detrás llega a la skill como argumentos, frase del modo incluida."""
    with pytest.raises(ValueError, match="marca"):
        agentes.abrir_en_slot(hub, 1, ENCARGO, marca="")
    assert abiertas == []


# ── qué abre ─────────────────────────────────────────────────────────────────

def test_el_encargo_nunca_va_escrito_en_la_linea(hub, abiertas):
    """Regla dura 10: es texto libre que redacta el modelo. Va en un archivo
    que la línea lee entre comillas dobles, donde no se vuelve a expandir."""
    agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)

    linea = abiertas[0]["linea"]
    assert "trace" not in linea and "whoami" not in linea and "uname" not in linea
    assert _encargo_de(linea).startswith("$(cat ") and linea.endswith(')"')
    texto = _encargo_de(abiertas[0]["completa"])
    # La forma medida: la marca, el encargo, y la frase del modo aparte.
    assert texto.startswith(f"{pc.MARCA_SESION}\n{ENCARGO}\n\n")
    assert texto.endswith("Pide permiso antes de cada orden.")


def test_lo_abre_dentro_del_slot_conservando_la_ventana_para_ver_si_muere(hub, abiertas):
    hecho = agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)
    assert hecho == {"pane_id": "%9", "modo": "manual", "nota": None}
    assert abiertas[0]["slot"] == 1 and abiertas[0]["conservar"] is True


def test_dos_aperturas_seguidas_no_se_pisan_el_encargo(hub, abiertas):
    agentes.abrir_en_slot(hub, 1, "/uno", marca=pc.MARCA_SESION)
    agentes.abrir_en_slot(hub, 1, "/dos", marca=pc.MARCA_SESION)
    primero, segundo = (_encargo_de(a["linea"]) for a in abiertas)
    assert primero != segundo


def test_los_encargos_de_hace_mas_de_una_hora_se_barren(hub, abiertas):
    import os
    import time
    viejo = config.HUB_HOME / "ventanas" / "slot-1-20200101000000-abcdef.txt"
    viejo.parent.mkdir(parents=True, exist_ok=True)
    viejo.write_text("algo suyo", encoding="utf-8")
    hace = time.time() - agentes.VIDA_ENCARGO_S - 60
    os.utime(viejo, (hace, hace))
    agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)
    assert not viejo.exists()
    assert len(list(viejo.parent.glob("slot-*.txt"))) == 1, "el de ahora se queda"


# ── el modo: el del ajuste de «Preparar con Claude» (480), elegido por él ────

def test_sin_elegir_nada_abre_pidiendo_permiso_con_las_prohibiciones_fijas(hub, abiertas):
    agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)
    linea = abiertas[0]["linea"]
    assert "--permission-mode manual" in linea
    assert all(r in linea for r in ("Bash(sudo:*)", "Bash(git push:*)", "Read(~/.ssh/**)"))


def test_sigue_el_modo_del_ajuste_cuando_eligio_sin_pedir_permiso(hub, abiertas):
    permisos_ventana.elegir(permisos_ventana.SIN_PREGUNTAR)
    hecho = agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)

    assert hecho["modo"] == "bypassPermissions" and hecho["nota"] is None
    linea = abiertas[0]["linea"]
    assert "--permission-mode bypassPermissions" in linea and "Bash(sudo:*)" in linea
    assert "sin pedir permiso" in _encargo_de(abiertas[0]["completa"])


def test_cae_a_manual_donde_sin_pedir_permiso_no_se_permite_y_lo_dice(hub, abiertas):
    """Un registro que no se lee no deja saber si el proyecto lo admite."""
    permisos_ventana.elegir(permisos_ventana.SIN_PREGUNTAR)
    config.projects_yml().write_text("proyectos: [\n", encoding="utf-8")
    hecho = agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)

    assert hecho["modo"] == "manual" and "pidiendo permiso" in hecho["nota"]
    assert "--permission-mode manual" in abiertas[0]["linea"]
    assert _encargo_de(abiertas[0]["completa"]).endswith("Pide permiso antes de cada orden.")


# ── con un tmux de verdad ────────────────────────────────────────────────────

@pytest.fixture
def tmux_de_verdad(request, monkeypatch):
    """La ventana corre un programa que vive (o el que diga el test) en el
    tmux de esta pasada, y la sesión se apaga al acabar (C-0564)."""
    monkeypatch.setattr(agentes, "comando", lambda prompt, modo="", ajustes=None, prompt_de=None, **k: "sleep 30")
    request.addfinalizer(lambda: tmux.existe_sesion("trabajo") and tmux.matar_sesion("trabajo"))
    return monkeypatch


def test_ata_la_ventana_al_slot(hub, tmux_de_verdad):
    hecho = agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)

    fila = hub.execute("SELECT slot_id FROM binding WHERE pane_id = ?", (hecho["pane_id"],)).fetchone()
    assert fila and fila["slot_id"] == 1
    assert any(p["pane_id"] == hecho["pane_id"] for p in tmux.listar_paneles())


@pytest.mark.espera_de_arranque_real
def test_una_ventana_que_muere_al_arrancar_se_dice_con_su_motivo(hub, tmux_de_verdad):
    """Decisión 231: un `claude` que rechaza su modo muere al instante, y el
    hub no puede darla por abierta."""
    tmux_de_verdad.setattr(agentes, "comando", lambda *a, **k:
                           "sh -c 'sleep 0.3; echo \"error: option bypassPermissions is invalid\"; exit 1'")
    with pytest.raises(RuntimeError, match="option bypassPermissions is invalid"):
        agentes.abrir_en_slot(hub, 1, ENCARGO, marca=pc.MARCA_SESION)
    assert not [p for p in tmux.listar_paneles() if p.get("session") == "trabajo"
                and p.get("window_name") == "Trabajo"], "no queda ventana muerta colgando"


# ── la acción del secretario ─────────────────────────────────────────────────

@pytest.fixture
def mem():
    h = db.conectar()
    db.inicializar(h)
    h.close()
    c = memoria.conectar()
    yield c
    c.close()


@pytest.fixture(autouse=True)
def _sin_telefono(monkeypatch):
    monkeypatch.setattr(herramientas.avisos, "mandar", lambda *a, **k: None)


def _pedir(mem, params, hilo=1):
    return herramientas.usar_accion(mem, piezas.acciones()["abrir_sesion_en_slot"], params, "", hilo)


def test_es_irreversible_pregunta_y_caduca_a_los_15_minutos():
    a = piezas.acciones()["abrir_sesion_en_slot"]
    assert (a.riesgo, a.nivel_inicial, a.caduca_s) == ("irreversible", "ask", 900)
    assert a.quiere_aprobacion and a.solo_con_el_dueno and a.saca_datos


def test_su_descripcion_la_separa_de_las_tres_que_se_usaron_mal():
    """Los tres rechazos medidos: dos `crear_slot` y un `abrir_slot`."""
    acciones = piezas.acciones()
    propia = acciones["abrir_sesion_en_slot"].descripcion
    assert all(otra in propia for otra in ("crear_slot", "abrir_slot", "escribir_en_sesion"))
    for otra in ("abrir_slot", "escribir_en_sesion"):
        assert "abrir_sesion_en_slot" in acciones[otra].descripcion


def test_sin_aprobacion_no_abre_aunque_la_llamen_directo(hub, abiertas):
    with pytest.raises(RuntimeError, match="sí del dueño"):
        pc.AbrirSesionEnSlot().ejecutar(None, {"slot": 1, "encargo": ENCARGO})
    assert abiertas == []


def test_pedirla_deja_la_solicitud_y_no_abre(hub, mem, abiertas):
    r = _pedir(mem, {"slot": 1, "encargo": ENCARGO})
    assert not r["hecho"] and r["solicitud"]
    assert abiertas == []


def test_con_su_si_la_abre_con_la_marca_en_la_primera_linea(hub, mem, abiertas):
    r = _pedir(mem, {"slot": 1, "encargo": ENCARGO})
    memoria.resolver_solicitud(mem, r["solicitud"], "aprobada")
    assert servicio.ejecutar_aprobadas(mem) == 1

    s = mem.execute("SELECT estado, resultado FROM solicitud").fetchone()
    assert s["estado"] == "hecha" and "/trabajo?slot=1" in s["resultado"]
    texto = _encargo_de(abiertas[0]["completa"])
    assert texto.splitlines()[:2] == [pc.MARCA_SESION, ENCARGO]


def test_un_si_que_llega_tarde_no_la_abre(hub, mem, abiertas):
    r = _pedir(mem, {"slot": 1, "encargo": ENCARGO})
    mem.execute("UPDATE solicitud SET creada = '2020-01-01T00:00:00+00:00'")
    memoria.resolver_solicitud(mem, r["solicitud"], "aprobada")
    servicio.ejecutar_aprobadas(mem)
    s = mem.execute("SELECT estado, resultado FROM solicitud").fetchone()
    assert s["estado"] == "caducada" and "pídemelo otra vez" in s["resultado"]
    assert abiertas == []


def test_el_detalle_dice_el_slot_y_como_trabajara(hub, mem):
    a = piezas.acciones()["abrir_sesion_en_slot"]
    assert dict(a.detalle(mem, {"slot": 1}))["slot"] == "«Trabajo», de trabajo"
    assert "pidiéndote permiso" in dict(a.detalle(mem, {"slot": 1}))["cómo trabajará"]
    permisos_ventana.elegir(permisos_ventana.SIN_PREGUNTAR)
    assert "sin pedir permiso" in dict(a.detalle(mem, {"slot": 1}))["cómo trabajará"]


def test_el_detalle_dice_manual_donde_sin_pedir_permiso_no_se_ofrece(hub, mem):
    """Lo que ve al aprobar es como se abrirá de verdad, caída incluida."""
    permisos_ventana.elegir(permisos_ventana.SIN_PREGUNTAR)
    config.projects_yml().write_text("proyectos: [\n", encoding="utf-8")
    a = piezas.acciones()["abrir_sesion_en_slot"]
    assert "pidiéndote permiso" in dict(a.detalle(mem, {"slot": 1}))["cómo trabajará"]


def test_su_si_vale_para_el_modo_que_vio_y_no_para_otro(hub, mem):
    """Si el ajuste cambia entre que abre Pendientes y aprueba, la sesión se
    abriría en un modo que no vio: la web no la aprueba (como la 508)."""
    from hub import web

    params = {"slot": 1, "encargo": ENCARGO}
    sid = _pedir(mem, params)["solicitud"]
    a = piezas.acciones()["abrir_sesion_en_slot"]
    vista = a.huella(params)
    assert "Pendientes" in web._decidir_solicitud(sid, "aprobar")
    permisos_ventana.elegir(permisos_ventana.SIN_PREGUNTAR)
    assert "no es la que tenías delante" in web._decidir_solicitud(sid, "aprobar", huella=vista)
    assert mem.execute("SELECT estado FROM solicitud").fetchone()[0] == "pendiente"
    assert web._decidir_solicitud(sid, "aprobar", huella=a.huella(params)) is None
    assert mem.execute("SELECT estado FROM solicitud").fetchone()[0] == "aprobada"
