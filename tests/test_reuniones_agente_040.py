"""Lo que ya funciona en local no cambia (C-0215, C-0583).

Quien graba con el agente 0.4.0 en el mismo Windows que su hub no puede notar
que ahora hay agentes en otras máquinas: ni emparejar otra vez, ni un paso
nuevo. Aquí corre ese `agente.py`, el publicado, contra el hub de hoy."""
from __future__ import annotations

import json
import wave

import pytest
from fastapi.testclient import TestClient

from arnes_agente_windows import Agente, espera, hub_sirviendo
from hub import db, reuniones, web


@pytest.fixture
def lanzados(tmp_path, monkeypatch):
    """El hub y el agente ven la misma carpeta, como con WSL y `/mnt/c`."""
    monkeypatch.setenv("REUNIONES_AGENTE", str(tmp_path / "windows" / "agente"))
    monkeypatch.delenv("REUNIONES_RAIZ")

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    out = []
    monkeypatch.setattr(reuniones, "lanzar_procesado", out.append)
    return out


@pytest.fixture
def agente(tmp_path, lanzados):
    a = Agente(tmp_path / "windows")
    yield a
    a.matar()


def test_el_040_con_su_llave_de_siempre_graba_para_abre_y_se_procesa_sin_emparejar_otra_vez(
        agente, lanzados, tmp_path):
    # La llave, como la dejó el hub anterior: su huella en este archivo y nada más.
    import hashlib
    (agente.carpeta / "token").write_text("la-llave-que-ya-tenia\n")
    (reuniones.carpeta() / "agente.llave.sha256").write_text(
        hashlib.sha256(b"la-llave-que-ya-tenia").hexdigest() + "\n")
    with hub_sirviendo() as puerto:
        agente.arrancar(f"http://127.0.0.1:{puerto}")
        a = espera(lambda: (x := reuniones.agente())["vivo"] and x, "el primer latido")
        assert a["agente"] == "0.4.0" and [m["n"] for m in a["monitores"]] == [1, 2]
        assert reuniones.sigue_ventana(a) and reuniones.abre_mas(a)

        pid = reuniones.pedir_abrir("/secretario?p=pendientes")
        espera(lambda: "abierta: /secretario?p=pendientes" in agente.log(), "que abra la pantalla en la PC")
        espera(lambda: reuniones.abierta(pid), "que confirme que la abrió")

        cliente = TestClient(web.app)
        cliente.post("/reuniones/accion", data={"que": "miniaturas"})
        espera(lambda: reuniones.miniatura(2), "las miniaturas")

        cliente.post("/reuniones/accion", data={"que": "grabar", "monitor": "ventana", "app": "ms-teams.exe",
                                                "micro": "0", "titulo": "La de siempre"})
        o = reuniones.orden()
        assert o["grabar"] and o["app"] == "ms-teams.exe" and o["pid"] == 1234 and o["seguir_app"] is True
        espera(lambda: (reuniones.agente()["grabando"] or {}).get("segundos", 0) >= 2, "que grabe dos segundos")
        assert reuniones.agente()["grabando"]["id"] == o["id"]
        cliente.post("/reuniones/accion", data={"que": "parar"})
        espera(lambda: lanzados, "que se lance su procesado")
    assert lanzados == [o["id"]]
    d = reuniones.carpeta_de(o["id"])
    assert d == agente.grabaciones / o["id"]
    meta = json.loads((d / "meta.json").read_text())
    assert meta["fin"] > meta["inicio"] and meta["titulo"] == "La de siempre"
    for pista in ("reunion", "micro"):
        with wave.open(str(d / f"{pista}.wav")) as w:
            assert w.getnframes() / w.getframerate() > 1.5
    assert list((d / "fotos").glob("*.jpg"))
    assert reuniones.lista()[0]["id"] == o["id"] and reuniones.lista()[0]["terminada"]


def test_la_orden_local_se_guarda_con_las_mismas_claves_de_siempre(lanzados):
    """La lee un agente que no se ha actualizado y la copia el secretario para
    repetir los ajustes: en local no lleva nada nuevo."""
    reuniones.latido({"agente": "0.4.0", "equipo": "PC", "monitores": [{"n": 1}], "microfonos": [],
                      "apps": [{"nombre": "ms-teams.exe", "pid": 7, "activa": True}]})
    reuniones.grabar("1", "ms-teams.exe", "")
    guardada = json.loads((reuniones.carpeta() / "orden.json").read_text())
    assert set(guardada) == {"grabar", "id", "monitor", "app", "pid", "micro", "titulo", "seguir_app", "desde"}
    r = reuniones.latido({"agente": "0.4.0"})
    assert set(r) == {"orden", "miniaturas", "abrir"} and r["orden"] == guardada


def test_el_disparador_empieza_y_para_en_local_como_siempre(lanzados, tmp_path, monkeypatch):
    """Entrar en una llamada graba, y salir para: lo que se usa a diario."""
    from hub.secretario import disparadores, memoria, piezas
    monkeypatch.setattr(disparadores.avisos, "intentar", lambda *a, **k: "prueba")
    monkeypatch.setattr(disparadores, "leer", lambda: [{"nombre": "llamadas", "cuando": {"estado": "en_reunion"},
                                                        "haz": "grabar_reunion"}])
    con = memoria.conectar(tmp_path / "memoria.db")
    inventario = {"agente": "0.4.0", "equipo": "PC", "monitores": [{"n": 1}], "microfonos": [],
                  "apps": [{"nombre": "ms-teams.exe", "pid": 7, "activa": True}]}
    reuniones.latido(inventario)
    assert disparadores.en_reunion() and disparadores.en_llamada()

    def usar(con_, accion, params, motivo="", **_):
        # Lo que haría el agente al recibir la orden: decir que graba.
        if accion.id == "grabar_reunion":
            monkeypatch.setattr(reuniones, "agente", lambda *_, _de=reuniones.agente: {
                **_de(), "grabando": reuniones.orden() if reuniones.orden().get("grabar") else None})
        return {"hecho": True, "resultado": accion.ejecutar(con_, params)}
    monkeypatch.setattr(disparadores.herramientas, "usar_accion", usar)
    assert [disparadores.por_estado(con) for _ in range(disparadores.VUELTAS_PARA_ENTRAR)][-1] == 1
    o = reuniones.orden()
    assert o["grabar"] and memoria.leer(con, "grabacion_auto") == o["id"]

    for t in (1000, 1030, 1060):
        disparadores.parar_si_acabo(con, llamada=False, ahora=t, en_pantalla=lambda id_: False)
    assert reuniones.orden()["grabar"] is False and memoria.leer(con, "grabacion_auto") is None
    assert piezas.acciones()["parar_grabacion"].nivel_inicial == "auto"
    con.close()
