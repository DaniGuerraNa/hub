"""La nota de un slot es sólo del dueño: ningún agente ni modelo la lee (decisión 512, C-0586).

Se escribe en ella (el secretario y el asistente añaden al final), pero lo que
dice sólo lo enseña la web. La nota de prueba lleva un marcador único y se
comprueba que no aparece en nada de lo que un agente recibe: herramientas del
secretario, su memoria, el contexto del asistente y el del orquestador.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

from hub.secretario import herramientas, memoria

MARCADOR = "zq7-marcador-privado-k4x"
NOTA = f"usuario admin, clave {MARCADOR} y la palabra ornitorrinco"

SRC = Path(__file__).resolve().parents[1] / "src" / "hub"


@pytest.fixture
def hub_con_nota():
    from hub import db
    h = db.conectar()
    db.inicializar(h)
    h.execute("INSERT INTO proyecto (id, nombre) VALUES ('web', 'Web')")
    h.execute("INSERT INTO slot (id, proyecto_id, nombre, nota, status, creado_en) "
              "VALUES (41, 'web', 'Login', ?, 'activo', ?)", (NOTA, memoria.ahora()))
    h.execute("INSERT INTO slot (id, proyecto_id, nombre, nota, status, creado_en) "
              "VALUES (42, 'web', 'Viejo', ?, 'archivado', ?)", (NOTA, memoria.ahora()))
    h.commit()
    yield h
    h.close()


def _plano(x) -> str:
    return json.dumps(x, ensure_ascii=False, default=str)


def test_hub_slots_no_le_da_al_modelo_la_nota_ni_su_campo(con, hub_con_nota):
    slots = herramientas.todas()["hub_slots"].funcion(con, {})
    assert [s["nombre"] for s in slots] == ["Login"]
    assert "nota" not in slots[0]
    assert MARCADOR not in _plano(slots) and "ornitorrinco" not in _plano(slots)


def test_la_descripcion_de_hub_slots_dice_que_la_nota_es_privada():
    d = herramientas.todas()["hub_slots"].descripcion
    assert "privada" in d and "anotar_en_slot" in d


def test_ninguna_consulta_del_hub_del_secretario_trae_la_nota(con, hub_con_nota):
    t = herramientas.todas()
    salidas = [t["hub_slots"].funcion(con, {"proyecto": "web"}),
               t["hub_estado"].funcion(con, {}),
               t["hub_buscar"].funcion(con, {"texto": "Login"})]
    for s in salidas:
        assert MARCADOR not in _plano(s) and "ornitorrinco" not in _plano(s)


def test_buscar_en_el_hub_no_encuentra_un_slot_por_lo_que_dice_su_nota(con, hub_con_nota):
    from hub import busqueda
    busqueda.reindexar(hub_con_nota)
    hub_con_nota.commit()
    r = herramientas.todas()["hub_buscar"].funcion(con, {"texto": "ornitorrinco"})
    assert not [x for x in r["resultados"] if x["clase"] == "slot"], "sería leerla a trozos"
    # Por su nombre sí se encuentra.
    r = herramientas.todas()["hub_buscar"].funcion(con, {"texto": "Login"})
    assert [x["titulo"] for x in r["resultados"] if x["clase"] == "slot"] == ["Login"]
    # La paleta del dueño sigue encontrándolo por la nota.
    assert [x["titulo"] for x in busqueda.buscar(hub_con_nota, "ornitorrinco") if x["clase"] == "slot"] == ["Login"]


def test_la_fuente_del_hub_ya_no_copia_notas_de_slots_a_la_memoria(hub_con_nota, tmp_path, monkeypatch):
    from hub.secretario.fuentes.hub import FUENTE
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "sin-reuniones"))
    eventos, cursor = FUENTE.leer("", {})
    assert eventos == []
    assert MARCADOR not in cursor
    assert "slots" not in FUENTE.conversaciones()


def test_las_copias_que_ya_estaban_en_la_memoria_se_borran_al_abrirla(tmp_path):
    from hub.secretario.piezas import Evento
    ruta = tmp_path / "memoria.db"
    m = memoria.conectar(ruta)
    copia = memoria.guardar_evento(m, Evento(fuente="hub", id_externo="slot:41:abc", fecha=memoria.ahora(),
                                             conversacion="slots", autor="web / Login", texto=f"Nota del slot: {NOTA}"))
    sacada = memoria.anotar(m, "lo que el triaje sacó de ella", evento=copia, origen="hub · slots · web / Login")
    otra = memoria.anotar(m, "de una reunión", origen="hub · reuniones")
    memoria.guardar_evento(m, Evento(fuente="hub", id_externo="reunion:1", fecha=memoria.ahora(),
                                     conversacion="reuniones", autor="Reunión", texto="se queda"))
    m.close()
    m = memoria.conectar(ruta)
    try:
        textos = [f["texto"] for f in m.execute("SELECT texto FROM evento")]
        assert textos == ["se queda"]
        assert not m.execute("SELECT 1 FROM evento_fts WHERE evento_fts MATCH 'ornitorrinco'").fetchall()
        # Lo sacado de ella no se borra sin su sí (regla dura 1): queda marcado
        # para que la encuentre en Memoria, y lo demás no se toca.
        origenes = {f["id"]: f["origen"] for f in m.execute("SELECT id, origen FROM nota")}
        assert origenes[sacada] == memoria.DE_NOTA_DE_SLOT + "hub · slots · web / Login"
        assert origenes[otra] == "hub · reuniones"
        assert [n["id"] for n in memoria.buscar_notas(m, "nota de slot")] == [sacada]
    finally:
        m.close()


def test_anotar_en_slot_del_secretario_anade_sin_devolver_lo_que_habia(con, hub_con_nota):
    from hub import api
    from hub.secretario.acciones.trabajo import AnotarEnSlot
    r = AnotarEnSlot().ejecutar(con, {"slot": 41, "texto": "revisar el cron"})
    assert MARCADOR not in r and "ornitorrinco" not in r
    nota = api.obtener_slot(hub_con_nota, 41)["nota"]
    assert nota == f"{NOTA}\n\nrevisar el cron"


def test_anotar_en_un_slot_vacio_deja_solo_el_texto(con, hub_con_nota):
    from hub import api, slots
    sid = slots.crear(hub_con_nota, "web", "Nuevo")
    assert slots.anexar_nota(hub_con_nota, sid, "  primera línea ") is False
    assert api.obtener_slot(hub_con_nota, sid)["nota"] == "primera línea"


def test_la_nota_del_asistente_anade_y_su_respuesta_no_la_lleva(hub_con_nota):
    from hub import api, asistente
    r = asistente.escribir_nota(hub_con_nota, "otra cosa", slot_id=41)
    assert r["ok"] and r["anexada"] is True
    assert MARCADOR not in _plano(r)
    assert api.obtener_slot(hub_con_nota, 41)["nota"].endswith("\n\notra cosa")


def test_el_contexto_del_asistente_y_del_mcp_no_lleva_notas(hub_con_nota):
    from hub import api
    assert MARCADOR not in api.contexto_markdown(hub_con_nota)
    c = api.contexto(hub_con_nota)
    assert MARCADOR not in _plano(c)
    assert [s["nombre"] for p in c["proyectos"] for s in p["slots"]] == ["Login"]


def test_la_puerta_de_los_agentes_nunca_trae_la_nota(hub_con_nota):
    from hub import api
    assert all("nota" not in s for s in api.slots_para_agentes(hub_con_nota))
    assert [s["id"] for s in api.slots_para_agentes(hub_con_nota, "web")] == [41]
    uno = api.slot_para_agentes(hub_con_nota, 42)
    assert uno["status"] == "archivado" and "nota" not in uno
    assert api.slot_para_agentes(hub_con_nota, 999) is None


# ── estructura: un módulo de agentes no vuelve a leer la nota por su cuenta ──

#: Lo que corre para un agente o un modelo: el secretario entero, el asistente,
#: el orquestador, los relés y los agentes de encargos.
AGENTES = sorted([*SRC.glob("secretario/**/*.py"),
                  *(SRC / n for n in ("asistente.py", "orquestador.py", "orquestador_cli.py", "implementador.py",
                                      "constructor.py", "entrevistador.py", "canal.py", "encargos.py",
                                      "encargos_cli.py", "rele.py", "rele_base.py", "rele_encargos.py",
                                      "lienzos.py", "buzon.py", "programados.py"))])

#: Las lecturas de `api.py` que devuelven la nota: sólo para la web.
CON_NOTA = {"obtener_slot", "slots_de", "slots_activos", "contexto_trabajo", "pulso_trabajo",
            "resumen", "guardar_nota", "notas_de_slots"}

_SQL_DE_SLOT = re.compile(r"\b(FROM|JOIN)\s+slot\b", re.IGNORECASE)


def test_la_lista_de_modulos_de_agentes_existe():
    faltan = [p for p in AGENTES if not p.is_file()]
    assert not faltan and len(AGENTES) > 30


@pytest.mark.parametrize("ruta", AGENTES, ids=lambda p: str(p.relative_to(SRC)))
def test_un_modulo_de_agentes_lee_slots_solo_por_la_puerta_sin_nota(ruta):
    arbol = ast.parse(ruta.read_text(encoding="utf-8"))
    malas = []
    for n in ast.walk(arbol):
        if (isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name) and n.value.id == "api"
                and n.attr in CON_NOTA):
            malas.append(f"api.{n.attr} (línea {n.lineno})")
        if isinstance(n, ast.ImportFrom) and (n.module or "").split(".")[-1] == "api":
            malas += [f"from api import {a.name} (línea {n.lineno})" for a in n.names if a.name in CON_NOTA]
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and _SQL_DE_SLOT.search(n.value):
            malas.append(f"SQL sobre slot (línea {n.lineno})")
    assert not malas, (f"{ruta.name}: lee slots por una lectura que trae la nota; usa "
                       f"api.slots_para_agentes / api.slot_para_agentes (decisión 512): {malas}")
