"""Lo que tiene quien no toca nada en Reuniones: escrito antes de las fases 2, 3
y 4 de C-0215, para que añadir opciones no cambie lo que ya hacía cada día."""
from __future__ import annotations

import json
import subprocess

import pytest
from fastapi.testclient import TestClient

from hub import agente_windows, db, procesos, reuniones, web

ID = "20261230-101500"
INVENTARIO = {"agente": "0.4.0", "equipo": "PC", "monitores": [{"n": 1, "ancho": 1920, "alto": 1080}],
              "microfonos": [{"n": 4, "nombre": "Micrófono"}],
              "apps": [{"nombre": "ms-teams.exe", "pid": 7, "activa": True}]}


@pytest.fixture(autouse=True)
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))
    for k in ("REUNIONES_WHISPER", "REUNIONES_MODELO", "REUNIONES_RESUMEN"):
        monkeypatch.delenv(k, raising=False)
    d = tmp_path / "grabaciones" / ID
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": ID, "inicio": 1000, "fin": 4600}))

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    return d


@pytest.fixture
def ordenes(monkeypatch):
    out = []

    def desasir(orden, env, **_):
        out.append((orden[orden.index("reuniones") + 1:], {k: v for k, v in env.items() if k.startswith("REUNIONES_")
                                                              and k not in ("REUNIONES_AGENTE", "REUNIONES_PROYECTO")}))
        return subprocess.Popen(["true"])
    monkeypatch.setattr(procesos, "desasir", desasir)
    return out


def test_se_procesa_al_terminar_con_la_misma_orden_y_el_mismo_entorno(ordenes, hub):
    """Sin decirle modelo ni resumen: los elige el componente, `large-v3` en la
    GPU y el resumen con Claude."""
    reuniones.latido({**INVENTARIO, "terminada": ID})
    assert ordenes == [(["procesar", ID], {"REUNIONES_RAIZ": str(hub.parent)})]


def test_el_modelo_que_se_puso_en_el_servicio_sigue_mandando(ordenes, hub, monkeypatch):
    monkeypatch.setenv("REUNIONES_WHISPER", "small")
    reuniones.lanzar_procesado(ID)
    assert ordenes[0][1]["REUNIONES_WHISPER"] == "small"


def test_las_voces_y_los_nombres_rehacen_el_resumen_como_siempre(ordenes):
    reuniones.lanzar_voces(ID)
    reuniones.lanzar_nombres(ID, {"Persona 1": "Ana"}, resumen=True)
    assert [o for o, _ in ordenes] == [["voces", ID, "--resumen"], ["nombres", ID, "Persona 1=Ana", "--resumen"]]


def test_el_agente_de_este_equipo_recibe_lo_mismo_en_cada_latido():
    r = reuniones.latido(INVENTARIO)
    assert r == {"orden": {"grabar": False}, "miniaturas": False, "abrir": []}


def test_las_pantallas_se_abren_en_este_equipo_aunque_haya_otro_dado_de_alta():
    otro = agente_windows.alta("Laptop")
    reuniones.latido(INVENTARIO, otro["id"])
    pid = reuniones.pedir_abrir("/trabajo")
    assert reuniones.latido(INVENTARIO, otro["id"])["abrir"] == []
    assert [p["id"] for p in reuniones.latido(INVENTARIO)["abrir"]] == [pid]


def test_se_graba_en_este_equipo_mientras_llame_y_la_pantalla_no_pregunta_nada_nuevo():
    reuniones.conectar_agente()
    reuniones.latido(INVENTARIO)
    o = reuniones.grabar("1", "ms-teams.exe", "4")
    assert reuniones.en_curso() == reuniones.ESTE and set(o) == {
        "grabar", "id", "monitor", "app", "pid", "micro", "titulo", "seguir_app", "desde"}
    reuniones.parar()
    assert "agente conectado · PC" in " ".join(TestClient(web.app).get("/reuniones").text.split())
