"""La cola del procesado: de una en una, sin que nada muerto o colgado la pare
para siempre, y con las de este equipo por delante (C-0215, decisión 545)."""
from __future__ import annotations

import os
import subprocess
import time

import pytest
from fastapi.testclient import TestClient

from hub import db, procesos, reuniones, web

VIEJA, ID, OTRA = "20261230-080000", "20261230-101500", "20261230-113000"
HORA = 3600


@pytest.fixture(autouse=True)
def raiz(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))
    (reuniones.carpeta() / "agentes").mkdir()          # hay, o hubo, otro Windows

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    return tmp_path / "grabaciones"


@pytest.fixture
def lanzadas(monkeypatch):
    """Lo que se lanza, con un proceso vivo de verdad detrás de cada una."""
    class Lanzadas(list):
        vivos: list = []
    out = Lanzadas()
    vivos = out.vivos = []

    def desasir(orden, **_):
        vivos.append(subprocess.Popen(["sleep", "60"]))
        out.append(orden[-1])
        return vivos[-1]
    monkeypatch.setattr(procesos, "desasir", desasir)
    yield out
    for p in vivos:
        p.kill()
        p.wait()


def _reunion(raiz, id_, minutos=60, de=None, **procesado):
    d = raiz / id_
    d.mkdir(parents=True)
    reuniones.escribir(d / "meta.json", {"id": id_, "inicio": 1000, "fin": 1000 + minutos * 60})
    if de:
        reuniones.escribir(d / "recibida.json", {"agente": "a" * 12, "nombre": de, "cuando": 1})
    if procesado:
        reuniones.escribir(d / "procesado.json", {"estado": "procesando", "etapas": {}, **procesado})
        os.utime(d / "procesado.json", (procesado["inicio"],) * 2)
    return d


def _pagina(ruta="/reuniones") -> str:
    return " ".join(TestClient(web.app).get(ruta).text.split())


# ── nada muerto ni colgado la para para siempre ──

def _muerto() -> dict:
    p = subprocess.Popen(["true"])
    h = procesos.huella(p.pid)
    p.wait()
    return h


def test_uno_lanzado_a_mano_que_murio_no_la_bloquea(raiz, lanzadas):
    _reunion(raiz, VIEJA, inicio=time.time() - 60, proceso=_muerto())
    _reunion(raiz, ID, de="Laptop")
    assert reuniones.procesar_pendientes() == ID
    assert reuniones.detalle(VIEJA)["estado"] == "se cortó" and "Reintentar" in _pagina(f"/reuniones/{VIEJA}")


def test_sin_saber_que_proceso_era_se_espera_lo_que_puede_tardar_y_no_mas(raiz, lanzadas):
    """Un componente anterior no apunta su proceso: media hora de audio puede
    llevar horas por CPU, pero no días."""
    d = _reunion(raiz, VIEJA, minutos=30, inicio=time.time() - 3 * HORA)
    _reunion(raiz, ID, de="Laptop")
    assert reuniones.procesar_pendientes() is None
    os.utime(d / "procesado.json", (time.time() - 7 * HORA,) * 2)
    assert reuniones.procesar_pendientes() == ID


def test_tres_horas_por_cpu_no_se_dan_por_colgadas_en_todo_un_dia(raiz, lanzadas):
    vivo = subprocess.Popen(["sleep", "60"])
    try:
        _reunion(raiz, VIEJA, minutos=180, inicio=time.time() - 24 * HORA, proceso=procesos.huella(vivo.pid))
        _reunion(raiz, ID, de="Laptop")
        assert reuniones.procesar_pendientes() is None and not reuniones.detalle(VIEJA)["tarda"]
    finally:
        vivo.kill()
        vivo.wait()


@pytest.fixture
def colgada(raiz):
    """Una hora de audio, veinte horas procesándose y el proceso sigue vivo."""
    vivo = subprocess.Popen(["sh", "-c", "sleep 60 & wait"])
    _reunion(raiz, VIEJA, inicio=time.time() - 20 * HORA, proceso=procesos.huella(vivo.pid))
    yield vivo
    vivo.kill()
    vivo.wait()


def test_una_colgada_deja_pasar_a_las_demas_y_el_hub_no_la_mata(raiz, lanzadas, colgada):
    _reunion(raiz, ID, de="Laptop")
    assert reuniones.procesar_pendientes() == ID and colgada.poll() is None
    assert reuniones.procesando() == [VIEJA], "sigue ahí, con su memoria: el banco de dictado no mide encima"
    assert "mucho más de lo normal" in _pagina(f"/reuniones/{VIEJA}") and "tarda demasiado" in _pagina()


def test_se_detiene_con_su_boton_y_se_lleva_lo_que_colgaba(raiz, lanzadas, colgada):
    hijo = procesos.huella(procesos.hijos(colgada.pid)[0])
    assert 'value="detener"' in _pagina(f"/reuniones/{VIEJA}")
    TestClient(web.app).post("/reuniones/accion", data={"que": "detener", "id": VIEJA})
    colgada.wait(5)
    assert not procesos.vivo(hijo) and reuniones.detalle(VIEJA)["estado"] == "se cortó"


def test_detener_no_toca_a_otro_que_herede_el_numero(raiz, colgada):
    reuniones.escribir(raiz / VIEJA / "procesado.json", {
        "estado": "procesando", "inicio": time.time(), "proceso": {"pid": colgada.pid, "arranque": "1"}})
    with pytest.raises(ValueError, match="ya no"):
        reuniones.detener_procesado(VIEJA)
    assert colgada.poll() is None


# ── de una en una, también las de este equipo ──

def _termina(id_):
    reuniones.latido({"agente": "0.4.0", "terminada": id_})


def test_con_la_cola_libre_la_de_este_equipo_se_procesa_al_momento(raiz, lanzadas):
    _reunion(raiz, ID)
    _termina(ID)
    assert lanzadas == [ID] and "Espera turno" not in _pagina(f"/reuniones/{ID}")


def test_con_otra_en_marcha_espera_y_la_pantalla_lo_dice(raiz, lanzadas):
    _reunion(raiz, VIEJA, de="Laptop")
    assert reuniones.procesar_pendientes() == VIEJA
    _reunion(raiz, ID)
    _termina(ID)
    assert lanzadas == [VIEJA], "dos Whisper a la vez no"
    assert "espera turno" in _pagina() and "Espera turno" in _pagina(f"/reuniones/{ID}")
    assert ID not in reuniones.sin_comprimir(), "comprimir borra el audio que falta por transcribir"
    lanzadas.vivos[0].kill()
    lanzadas.vivos[0].wait()
    assert reuniones.procesar_pendientes() == ID


def test_la_de_este_equipo_pasa_delante_de_las_que_llegaron_de_fuera(raiz, lanzadas):
    _reunion(raiz, VIEJA, inicio=time.time())             # algo en marcha, lanzado a mano
    for i in range(3):
        _reunion(raiz, f"20261230-09000{i}", de="Laptop")
    _reunion(raiz, ID)
    _termina(ID)
    assert lanzadas == []
    reuniones.escribir(raiz / VIEJA / "procesado.json", {"estado": "hecho"})
    assert reuniones.procesar_pendientes() == ID


def test_no_hace_falta_esperar_al_muestreo_la_mira_el_latido(raiz, lanzadas, monkeypatch):
    """El ciclo lento pasa cada diez minutos: con el agente llamando, la que
    espera sale en segundos."""
    monkeypatch.setattr(reuniones, "MIRAR_COLA_S", 0)
    _reunion(raiz, VIEJA, inicio=time.time())
    _reunion(raiz, ID)
    _termina(ID)
    reuniones.escribir(raiz / VIEJA / "procesado.json", {"estado": "hecho"})
    fin = time.monotonic() + 5
    while not lanzadas and time.monotonic() < fin:
        reuniones.latido({"agente": "0.4.0"})
        time.sleep(0.05)
    assert lanzadas == [ID]


def test_un_aviso_repetido_no_la_procesa_dos_veces(raiz, lanzadas):
    """La respuesta del primero se perdió y el agente insiste."""
    _reunion(raiz, ID)
    _termina(ID)
    lanzadas.vivos[0].kill()
    lanzadas.vivos[0].wait()
    _termina(ID)
    assert lanzadas == [ID] and reuniones.procesar_pendientes() is None


def test_el_boton_no_espera_turno(raiz, lanzadas):
    """«Procesar» es la mano de quien lo usa: si no quiere esperar, no espera."""
    _reunion(raiz, VIEJA, inicio=time.time())
    _reunion(raiz, ID)
    _termina(ID)
    TestClient(web.app).post("/reuniones/accion", data={"que": "procesar", "id": ID})
    assert lanzadas == [ID]
    reuniones.escribir(raiz / VIEJA / "procesado.json", {"estado": "hecho"})
    lanzadas.vivos[0].kill()
    lanzadas.vivos[0].wait()
    assert reuniones.procesar_pendientes() is None, "ya no espera: no se lanza otra vez"


def test_una_que_no_se_puede_lanzar_no_atasca_a_las_demas(raiz, lanzadas):
    _termina("20261230-070000")                           # su carpeta no se ve desde aquí
    _reunion(raiz, ID)
    _termina(ID)
    assert lanzadas == [ID] and "no se lanza" in (reuniones.carpeta() / "procesado.log").read_text()


def test_si_el_sistema_no_deja_lanzarla_sigue_en_la_cola(raiz, lanzadas, monkeypatch):
    """Con el disco lleno salía de la cola sin procesarse, y no quedaba aviso."""
    _reunion(raiz, "20260101-100000")
    reuniones._esperan().mkdir(parents=True, exist_ok=True)
    (reuniones._esperan() / "20260101-100000").touch()
    bueno = procesos.desasir
    monkeypatch.setattr(procesos, "desasir", lambda *_a, **_k: (_ for _ in ()).throw(OSError(28, "lleno")))
    with pytest.raises(OSError):
        reuniones.procesar_pendientes()
    assert (reuniones._esperan() / "20260101-100000").exists()
    monkeypatch.setattr(procesos, "desasir", bueno)
    assert reuniones.procesar_pendientes() == "20260101-100000"
    assert not (reuniones._esperan() / "20260101-100000").exists()
