"""Los pendientes caducan y lo que saca el triaje entra sugerido (C-0566, decisión 503).

Con fecha, una semana después del último de plazo, aviso y la última vez que
se tocó; sin fecha, al mes sin tocarse; sugerido, a los 3 días de creado si no
se valida. Nunca con un aviso por salir. Un estado propio, «caducado», que no
se borra y que «Reabrir» devuelve con el reloj a cero.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from hub import db, reloj, web
from hub.secretario import asuntos, de_proyectos, herramientas, memoria, recordatorios, servicio
from hub.secretario.fuentes import hub as fuente_hub

pytestmark = pytest.mark.usefixtures("canal_telegram")

CREADO = "2026-11-01T10:00:00+00:00"


@pytest.fixture
def con():
    c = memoria.conectar()
    yield c
    c.close()


def _nuevo(con, que="Mandar el reporte", *, creado=CREADO, tocado=None, **kw) -> int:
    """Un compromiso con la fecha de creación (y de último toque) que se le diga."""
    i = memoria.comprometer(con, que, **kw)
    con.execute("UPDATE compromiso SET creado = ?, tocado = ? WHERE id = ?", (creado, tocado, i))
    return i


def _fila(con, i) -> sqlite3.Row:
    return con.execute("SELECT * FROM compromiso WHERE id = ?", (i,)).fetchone()


# ── la caducidad ─────────────────────────────────────────────────────────────

def test_con_fecha_caduca_a_los_siete_dias_del_ultimo_de_plazo_aviso_y_tocado(con):
    vence = "2026-11-10T18:00:00+00:00"
    i = _nuevo(con, vence=vence, tocado=CREADO)
    assert memoria.caducar(con, "2026-11-17T17:59:59+00:00") == [], "aún no han pasado 7 días del plazo"
    assert memoria.caducar(con, "2026-11-17T18:00:01+00:00") == [i]
    f = _fila(con, i)
    assert f["estado"] == "caducado" and f["cerrado"] == "2026-11-17T18:00:01+00:00"
    # No se borra: sigue en la base, y se lee por su estado.
    assert [c["id"] for c in memoria.compromisos(con, "caducado")] == [i]


def test_tocarlo_despues_del_plazo_alarga_la_caducidad(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", tocado="2026-11-20T10:00:00+00:00")
    assert memoria.caducar(con, "2026-11-25T10:00:00+00:00") == [], "se tocó hace 5 días"
    assert memoria.caducar(con, "2026-11-27T10:00:01+00:00") == [i]


def test_sin_fecha_caduca_a_los_treinta_dias_sin_tocarse(con):
    viejo = _nuevo(con, "Sin fecha de antes", tocado=None)          # los de antes cuentan desde `creado`
    tocado = _nuevo(con, "Sin fecha tocado", tocado="2026-11-20T10:00:00+00:00")
    assert memoria.caducar(con, "2026-12-01T09:59:59+00:00") == []
    assert memoria.caducar(con, "2026-12-01T10:00:01+00:00") == [viejo]
    assert memoria.caducar(con, "2026-12-20T10:00:01+00:00") == [tocado]


def test_uno_con_el_aviso_por_salir_no_caduca_nunca(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", recordar_en="2026-11-02T17:30:00+00:00")
    assert memoria.caducar(con, "2027-06-01T00:00:00+00:00") == [], "el aviso no ha salido: se reintenta"
    memoria.marcar_recordado(con, i)
    con.execute("UPDATE compromiso SET tocado = ? WHERE id = ?", (CREADO, i))
    assert memoria.caducar(con, "2027-06-01T00:00:00+00:00") == [i]


def test_lo_cerrado_no_caduca(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00")
    memoria.cerrar_compromiso(con, i, "hecho")
    assert memoria.caducar(con, "2027-06-01T00:00:00+00:00") == []
    assert _fila(con, i)["estado"] == "hecho"


def test_caducado_no_se_puede_poner_a_mano(con):
    i = _nuevo(con)
    with pytest.raises(ValueError):
        memoria.cerrar_compromiso(con, i, "caducado")


def test_reabrir_un_caducado_pone_el_reloj_a_cero(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", tocado=CREADO)
    assert memoria.caducar(con, "2026-12-01T00:00:00+00:00") == [i]
    memoria.cerrar_compromiso(con, i, "abierto")
    f = _fila(con, i)
    assert f["estado"] == "abierto" and f["cerrado"] is None
    assert reloj.instante(f["tocado"]) > reloj.instante("2026-12-01T00:00:00+00:00")
    # Reabierto hoy, no vuelve a caducar en la vuelta siguiente.
    assert memoria.caducar(con) == []


def test_hecho_desde_un_aviso_viejo_vale_sobre_un_caducado_y_no_sobre_un_descartado(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", tocado=CREADO)
    memoria.caducar(con, "2026-12-01T00:00:00+00:00")
    memoria.cerrar_compromiso(con, i, "hecho", solo_abierto=True)
    assert _fila(con, i)["estado"] == "hecho"
    j = _nuevo(con, "Otro")
    memoria.cerrar_compromiso(con, j, "descartado")
    with pytest.raises(ValueError, match="ya está cerrado"):
        memoria.cerrar_compromiso(con, j, "hecho", solo_abierto=True)


def test_aplazar_el_aviso_de_un_caducado_lo_reabre_validado(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", tocado=CREADO, sugerido=True)
    memoria.caducar(con, "2026-12-01T00:00:00+00:00")
    nuevo = memoria.aplazar_aviso(con, i, 60)
    f = _fila(con, i)
    assert f["estado"] == "abierto" and f["cerrado"] is None and f["sugerido"] == 0
    assert f["recordar_en"] == nuevo and f["recordado"] is None


def test_moverlo_editarlo_o_reprogramarlo_lo_toca(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", tocado=CREADO)
    memoria.editar_compromiso(con, i, que="Mandar el reporte ya", vence=_fila(con, i)["vence"], recordar_en=None)
    assert _fila(con, i)["tocado"] > CREADO
    con.execute("UPDATE compromiso SET tocado = ? WHERE id = ?", (CREADO, i))
    memoria.reprogramar(con, i, vence="2099-01-01T18:00:00+00:00")
    assert _fila(con, i)["tocado"] > CREADO


def test_el_paso_del_ciclo_caduca_una_vez_por_hora_y_lo_apunta_con_los_ids(con):
    i = _nuevo(con, vence="2026-11-02T18:00:00+00:00", tocado=CREADO)
    assert servicio.caducar_pendientes(con, "2026-12-01T00:00:00+00:00") == [i]
    [b] = [b for b in memoria.bitacora(con) if b["accion"] == "caducar"]
    assert '"ids": [' + str(i) + "]" in b["params"] and b["ok"] == 1
    j = _nuevo(con, "Otro viejo", vence="2026-11-02T18:00:00+00:00", tocado=CREADO)
    assert servicio.caducar_pendientes(con, "2026-12-01T00:30:00+00:00") == [], "aún no pasó la hora"
    assert servicio.caducar_pendientes(con, "2026-12-01T01:00:01+00:00") == [j]
    # Sin nada que caducar, la bitácora no se llena.
    servicio.caducar_pendientes(con, "2026-12-01T03:00:00+00:00")
    assert len([b for b in memoria.bitacora(con) if b["accion"] == "caducar"]) == 2


def test_un_fallo_al_caducar_no_deja_sordo_al_ciclo(con, monkeypatch):
    def revienta(*a, **k):
        raise sqlite3.OperationalError("disco lleno")

    monkeypatch.setattr(memoria, "caducar", revienta)
    servicio._paso(con, "caducar", servicio.caducar_pendientes)
    assert [b["ok"] for b in memoria.bitacora(con) if b["accion"] == "caducar"] == [0]
    # La marca ya estaba: en la vuelta siguiente no se reintenta ni se vuelve a apuntar.
    servicio._paso(con, "caducar", servicio.caducar_pendientes)
    assert len([b for b in memoria.bitacora(con) if b["accion"] == "caducar"]) == 1


def test_el_proyecto_que_repite_la_clave_de_uno_caducado_lo_reabre(con, monkeypatch):
    from hub import config, timbre
    from hub.secretario import avisos

    def al_telefono(*a, **k):
        raise AssertionError("esto no va al teléfono")

    monkeypatch.setattr(avisos, "mandar", al_telefono)
    monkeypatch.setattr(timbre, "tocar", al_telefono)
    h = db.conectar()
    db.inicializar(h)
    h.close()
    config.projects_yml().write_text("proyectos:\n  - id: tienda\n    nombre: La tienda\n", encoding="utf-8")
    de_proyectos.dejar("tienda", "pendiente", "Envía el pedido 123", clave="pedido-123")
    de_proyectos.recoger(con)
    [c] = memoria.compromisos(con)
    con.execute("UPDATE compromiso SET creado = ?, tocado = ? WHERE id = ?", (CREADO, CREADO, c["id"]))
    assert memoria.caducar(con, "2027-01-01T00:00:00+00:00") == [c["id"]]
    de_proyectos.dejar("tienda", "pendiente", "Envía el pedido 123", clave="pedido-123")
    de_proyectos.recoger(con)
    assert [(x["id"], x["estado"]) for x in memoria.compromisos(con, None)] == [(c["id"], "abierto")]


# ── los sugeridos ────────────────────────────────────────────────────────────

def test_un_sugerido_caduca_a_los_tres_dias_de_creado(con):
    i = _nuevo(con, "Lo del chat", sugerido=True, tocado="2026-11-03T10:00:00+00:00")
    assert memoria.caducar(con, "2026-11-04T09:59:59+00:00") == []
    # De `creado`, no de `tocado`: verlo otra vez en un chat no lo alarga.
    assert memoria.caducar(con, "2026-11-04T10:00:01+00:00") == [i]
    f = _fila(con, i)
    assert f["estado"] == "caducado" and f["sugerido"] == 1, "se queda sugerido: «sin confirmar»"


def test_un_sugerido_con_su_aviso_dentro_del_plazo_avisa_y_no_caduca_hasta_que_sale(con, monkeypatch):
    i = _nuevo(con, "Cenar con Ana", sugerido=True, vence="2026-11-03T04:00:00+00:00",
               recordar_en="2026-11-03T03:30:00+00:00")
    # Sin canal no sale, y mientras tanto no caduca aunque pasen los 3 días.
    assert memoria.caducar(con, "2026-11-05T00:00:00+00:00") == []
    salidos = []
    monkeypatch.setattr(recordatorios.avisos, "mandar", lambda texto, **kw: salidos.append(texto) or "push")
    assert recordatorios.revisar(con, "2026-11-05T00:00:00+00:00") == 1
    assert salidos == ["Cenar con Ana (sugerido) — vence " + recordatorios.a_local("2026-11-03T04:00:00+00:00")]
    assert memoria.caducar(con, "2026-11-05T00:00:01+00:00") == [i]


def test_un_sugerido_con_el_aviso_mas_alla_del_plazo_caduca_igual(con):
    i = _nuevo(con, "Lo de la semana que viene", sugerido=True, vence="2026-11-20T18:00:00+00:00",
               recordar_en="2026-11-20T17:30:00+00:00")
    assert memoria.caducar(con, "2026-11-04T10:00:01+00:00") == [i]


def test_quedarmelo_lo_valida_y_ya_no_caduca_a_los_tres_dias(con):
    i = _nuevo(con, "Lo del chat", sugerido=True)
    memoria.validar_compromiso(con, i)
    f = _fila(con, i)
    assert f["sugerido"] == 0 and f["tocado"] > CREADO
    assert memoria.caducar(con, "2026-11-10T00:00:00+00:00") == []


def test_reabrir_un_sugerido_caducado_lo_valida(con):
    i = _nuevo(con, "Lo del chat", sugerido=True)
    memoria.caducar(con, "2026-11-10T00:00:00+00:00")
    memoria.cerrar_compromiso(con, i, "abierto")
    assert _fila(con, i)["sugerido"] == 0


def test_editarlo_a_mano_lo_valida_y_el_triaje_al_editarlo_no(con):
    i = _nuevo(con, "Lo del chat", sugerido=True)
    memoria.editar_compromiso(con, i, que="Lo del chat", vence="2099-01-01T10:00:00+00:00", recordar_en=None)
    assert _fila(con, i)["sugerido"] == 1
    memoria.editar_compromiso(con, i, que="Lo del chat", vence=None, recordar_en=None, validar=True)
    assert _fila(con, i)["sugerido"] == 0


def test_al_juntar_con_uno_igual_el_triaje_nunca_rebaja_y_la_puerta_normal_valida(con):
    # El triaje sobre uno validado: sigue validado.
    suyo = memoria.comprometer(con, "Mandar el reporte")
    assert memoria.comprometer(con, "mandar el reporte", sugerido=True) == suyo
    assert _fila(con, suyo)["sugerido"] == 0
    # El triaje sobre uno sugerido: sigue sugerido, y su reloj (`creado`) no se reinicia.
    s = _nuevo(con, "Llamar a Luis", sugerido=True)
    assert memoria.comprometer(con, "Llamar a Luis", sugerido=True, vence="2099-01-01T10:00:00+00:00") == s
    f = _fila(con, s)
    assert f["sugerido"] == 1 and f["creado"] == CREADO
    # Una puerta normal (él, el modelo a su petición) sobre uno sugerido: lo valida.
    assert memoria.comprometer(con, "Llamar a Luis") == s
    assert _fila(con, s)["sugerido"] == 0


def test_te_espera_no_saca_los_sugeridos(con):
    memoria.comprometer(con, "Lo del chat", vence="2020-01-01T15:00:00+00:00", sugerido=True)
    memoria.comprometer(con, "Mandar el reporte", vence="2020-01-01T15:00:00+00:00")
    assert [a.texto for a in asuntos.reunir(con, clases=("vence",)).asuntos] == ["Venció: Mandar el reporte"]


def test_la_lectura_compromisos_marca_los_sugeridos_y_filtra_por_ellos(con):
    s = memoria.comprometer(con, "Lo del chat", sugerido=True)
    memoria.comprometer(con, "Mandar el reporte")
    r = herramientas._compromisos(con, {})
    por_id = {c["id"]: c for c in r["compromisos"]}
    assert por_id[s].get("sugerido") is True and len([c for c in por_id.values() if c.get("sugerido")]) == 1
    assert [c["id"] for c in memoria.compromisos(con, sugerido=True)] == [s]
    assert "Mandar el reporte" in [c["que"] for c in memoria.compromisos(con, sugerido=False)]
    assert memoria.marca_sugerido(memoria.compromisos(con, sugerido=True)[0], para_modelo=True).startswith(" [sugerido")


# ── el esquema ───────────────────────────────────────────────────────────────

def test_una_base_vieja_sin_las_columnas_se_migra_en_el_sitio(tmp_path):
    ruta = tmp_path / "vieja.db"
    v = sqlite3.connect(ruta)
    v.execute("CREATE TABLE compromiso (id INTEGER PRIMARY KEY, quien TEXT NOT NULL DEFAULT 'yo',"
              " para_quien TEXT NOT NULL DEFAULT '', que TEXT NOT NULL, vence TEXT, recordar_en TEXT,"
              " recordado TEXT, estado TEXT NOT NULL DEFAULT 'abierto', evento INTEGER, origen TEXT NOT NULL"
              " DEFAULT '', calendario TEXT, creado TEXT NOT NULL, cerrado TEXT)")
    v.execute("INSERT INTO compromiso (que, creado) VALUES ('De antes', ?)", (CREADO,))
    v.commit()
    v.close()
    c = memoria.conectar(ruta)
    try:
        f = c.execute("SELECT * FROM compromiso").fetchone()
        assert f["tocado"] is None and f["sugerido"] == 0, "lo de antes queda validado y cuenta desde `creado`"
        assert memoria.caducar(c, "2026-12-01T10:00:01+00:00") == [f["id"]]
    finally:
        c.close()


# ── las reuniones ────────────────────────────────────────────────────────────

def test_las_tareas_de_hoy_y_manana_de_una_reunion_llegan_con_su_fecha():
    det = {"resumen": {"titulo": "Planning", "tareas": [
        {"quien": "Yo", "que": "Mandar el acta", "cuando": "Hoy"},
        {"quien": "Ana", "que": "Revisar", "cuando": "mañana a las 10"},
        {"quien": "Luis", "que": "Desplegar", "cuando": "el viernes"},
        {"quien": "Yo", "que": "Llamar", "cuando": "hoy en la mañana"}]}}
    texto = fuente_hub._texto_reunion(det, fuente_hub._dia_de_id("20261210-093000"))
    assert "Yo: Mandar el acta (Hoy, 2026-12-10)" in texto
    assert "Ana: Revisar (mañana a las 10, 2026-12-11)" in texto
    assert "Luis: Desplegar (el viernes)" in texto
    assert "Yo: Llamar (hoy en la mañana, 2026-12-10)" in texto
    assert fuente_hub._dia_de_id("raro") is None and fuente_hub._dia_de_id("20261210-093000") == date(2026, 12, 10)


# ── la pantalla ──────────────────────────────────────────────────────────────

@pytest.fixture
def cliente(tmp_path, monkeypatch):
    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c

    monkeypatch.setattr(web, "conexion", conexion)
    return TestClient(web.app)


def test_pendientes_marca_el_sugerido_con_quedarmelo_y_pliega_los_caducados_con_reabrir(cliente, con):
    s = memoria.comprometer(con, "Lo del chat", sugerido=True)
    viejo = _nuevo(con, "Lo de octubre", vence="2026-10-02T18:00:00+00:00", tocado=CREADO)
    memoria.caducar(con)
    html = cliente.get("/secretario?p=pendientes").text
    assert '<span class="marca espera"' in html and ">sugerido</span>" in html
    assert f'action="/secretario/compromiso/{s}/validar"' in html and ">Quedármelo</button>" in html
    plegado = html[html.index('<details class="plegado caducados">'):]
    plegado = plegado[:plegado.index("</details>")]
    assert "Caducados (1)" in plegado and "Lo de octubre" in plegado and ">Reabrir</button>" in plegado
    assert f'action="/secretario/compromiso/{viejo}"' in plegado and 'name="estado" value="abierto"' in plegado

    r = cliente.post(f"/secretario/compromiso/{s}/validar", follow_redirects=False,
                     data={"volver": "/secretario?p=pendientes"})
    assert r.status_code == 303 and "ya no caduca" in unquote(r.headers["location"])
    r = cliente.post(f"/secretario/compromiso/{viejo}", follow_redirects=False,
                     data={"estado": "abierto", "volver": "/secretario?p=pendientes"})
    assert r.status_code == 303
    assert (_fila(con, s)["sugerido"], _fila(con, viejo)["estado"]) == (0, "abierto")
    html = cliente.get("/secretario?p=pendientes").text
    assert "Quedármelo" not in html and "Caducados (" not in html


def test_caducados_cuenta_todos_aunque_ensene_los_ultimos_cincuenta(cliente, con):
    for n in range(52):
        _nuevo(con, f"Viejo {n}", tocado=None)
    assert len(memoria.caducar(con)) == 52
    html = cliente.get("/secretario?p=pendientes").text
    assert "Caducados (52)" in html and "Aquí, los 50 últimos." in html
    assert html.count(">Reabrir</button>") == 50


def test_quedarmelo_de_uno_que_no_existe_lo_dice(cliente):
    r = cliente.post("/secretario/compromiso/999/validar", follow_redirects=False, data={})
    assert "ya no existe" in unquote(r.headers["location"])


def test_editar_a_mano_en_pendientes_valida_el_sugerido(cliente, con):
    s = memoria.comprometer(con, "Lo del chat", sugerido=True)
    cliente.post(f"/secretario/compromiso/{s}/editar", follow_redirects=False, data={"que": "Lo del chat, bien"})
    assert _fila(con, s)["sugerido"] == 0


def test_moverlo_el_dueno_desde_la_conversacion_valida_un_sugerido_y_un_disparador_no(con):
    """Revisión de la C-0566: «muévelo al lunes» sobre un sugerido es quedárselo;
    que lo mueva un disparador por un mensaje de un grupo, no. Lo sabe quien
    sirve la acción, no un parámetro que escribe el modelo."""
    from hub.secretario import piezas
    a = memoria.comprometer(con, "llamar al técnico", sugerido=True)
    b = memoria.comprometer(con, "mandar el informe", sugerido=True)
    accion = piezas.acciones()["reprogramar_compromiso"]
    herramientas.usar_accion(con, accion, {"id": a, "vence": "2030-01-07T10:00"}, hilo=1)
    herramientas.usar_accion(con, accion, {"id": b, "vence": "2030-01-07T10:00", "_con_el_dueno": True},
                             sin_el_dueno=True)
    sug = {f["id"]: f["sugerido"] for f in con.execute("SELECT id, sugerido FROM compromiso")}
    assert sug[a] == 0
    assert sug[b] == 1
