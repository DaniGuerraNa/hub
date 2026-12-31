"""El agente que trae el hub, de verdad y de punta a punta: en este equipo, si
se reinicia a mitad de una reunión (C-0583), y desde otra máquina (C-0215)."""
from __future__ import annotations

import json
import struct
import wave
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from arnes_agente_windows import Agente, agente_nuevo, espera, hub_sirviendo
from hub import acceso, agente_windows, db, reuniones, reuniones_subida, web

NUEVO = agente_nuevo()
pytestmark = pytest.mark.skipif(NUEVO is None, reason="no está el agente 0.5.0 o posterior del componente")
FUERA = "servidor.tail1a2b3c.ts.net"


@pytest.fixture
def lanzados(tmp_path, monkeypatch):
    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)
    out = []
    monkeypatch.setattr(reuniones, "lanzar_procesado", out.append)
    return out


@pytest.fixture
def agente(tmp_path):
    a = Agente(tmp_path / "windows", NUEVO)
    yield a
    a.matar()


def _graba(segundos: int, de: str = reuniones.ESTE):
    espera(lambda: ((reuniones.agente(de).get("grabando") or {}).get("segundos") or 0) >= segundos,
           f"que lleve {segundos} s grabando")


def _muestras(p: Path) -> set[int]:
    with wave.open(str(p)) as w:
        return {x for x, in struct.iter_unpack("<h", w.readframes(w.getnframes()))} - {0}


def test_en_este_equipo_reiniciarlo_a_mitad_no_pierde_lo_grabado(agente, lanzados, monkeypatch):
    monkeypatch.setenv("REUNIONES_AGENTE", str(agente.carpeta))
    monkeypatch.delenv("REUNIONES_RAIZ")
    (agente.carpeta / "token").write_text(reuniones.conectar_agente()["llave"])
    with hub_sirviendo() as puerto:
        agente.arrancar(f"http://127.0.0.1:{puerto}", FALSO_APP="111", FALSO_MICRO="112")
        espera(lambda: reuniones.agente()["vivo"], "el primer latido")
        o = reuniones.grabar("1", "ms-teams.exe", "0")
        _graba(2)
        agente.matar()
        antes = {n: (agente.grabaciones / o["id"] / n).read_bytes() for n in ("reunion.wav", "micro.wav")}
        agente.arrancar(f"http://127.0.0.1:{puerto}", FALSO_APP="221", FALSO_MICRO="222")
        espera(lambda: "retomo" in agente.log(), "que retome la orden")
        _graba(5)
        reuniones.parar()
        espera(lambda: lanzados, "que se lance su procesado")
    d = agente.grabaciones / o["id"]
    assert lanzados == [o["id"]]
    for n, b in antes.items():
        assert (d / n).read_bytes() == b, f"{n} cambió al reiniciar el agente"
    assert _muestras(d / "reunion.wav") == {111} and _muestras(d / "reunion-2.wav") == {221}
    assert _muestras(d / "micro.wav") == {112} and _muestras(d / "micro-2.wav") == {222}
    meta = json.loads((d / "meta.json").read_text())
    assert [t["n"] for t in meta["tomas"]] == [1, 2] and meta["fin"] - meta["inicio"] > 4
    # En la misma máquina no hay nada que subir, ni marca de que lo haya.
    assert not (d / "subida.json").exists() and "subida" not in agente.log()


def test_un_hub_que_se_reinicia_justo_al_parar_no_cambia_lo_que_dura(agente, lanzados, monkeypatch):
    """Con la 0.4.0, `fin` acababa unos segundos después del audio y el
    procesado lo tomaba por otra frecuencia."""
    monkeypatch.setenv("REUNIONES_AGENTE", str(agente.carpeta))
    monkeypatch.delenv("REUNIONES_RAIZ")
    (agente.carpeta / "token").write_text(reuniones.conectar_agente()["llave"])
    de_verdad, fallos = reuniones.latido, []

    def latido(datos, de=reuniones.ESTE):
        if datos.get("terminada") and not fallos:
            fallos.append(datos["terminada"])
            raise OSError("reiniciando")
        return de_verdad(datos, de)
    monkeypatch.setattr(reuniones, "latido", latido)
    with hub_sirviendo() as puerto:
        agente.arrancar(f"http://127.0.0.1:{puerto}")
        espera(lambda: reuniones.agente()["vivo"], "el primer latido")
        o = reuniones.grabar("1", "ms-teams.exe", "0")
        _graba(3)
        reuniones.parar()
        espera(lambda: lanzados, "que se lance su procesado")
    d = agente.grabaciones / o["id"]
    meta = json.loads((d / "meta.json").read_text())
    with wave.open(str(d / "reunion.wav")) as w:
        dura = w.getnframes() / w.getframerate()
    assert fallos == lanzados == [o["id"]]
    assert abs(meta["fin"] - meta["inicio"] - dura) < 1


def test_desde_otra_maquina_un_corte_a_media_subida_sigue_donde_iba_y_llega_igual(
        agente, lanzados, tmp_path, monkeypatch):
    servidor = tmp_path / "servidor" / "grabaciones"
    monkeypatch.setenv("REUNIONES_RAIZ", str(servidor))
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}))
    laptop = agente_windows.alta("Laptop")
    (agente.carpeta / "token").write_text(laptop["llave"])
    monkeypatch.setattr(reuniones_subida, "PARTE", 50_000)

    partes, de_verdad, cortar = [], reuniones_subida.parte, []

    def parte(de, id_, ruta, desde, datos):
        if len(cortar) == 1:
            raise OSError("el hub se está apagando")
        r = de_verdad(de, id_, ruta, desde, datos)
        partes.append((ruta, desde))
        if ruta == "reunion.wav" and desde >= 100_000 and not cortar:
            cortar.append(1)
        return r
    monkeypatch.setattr(reuniones_subida, "parte", parte)

    with hub_sirviendo() as puerto:
        agente.arrancar(f"http://{FUERA}:{puerto}", FALSO_NOMBRE=FUERA)
        espera(lambda: reuniones.agente(laptop["id"])["vivo"], "el primer latido, por el nombre de la red privada")
        casa = TestClient(web.app)
        casa.post("/reuniones/accion", data={"que": "grabar", "agente": laptop["id"], "monitor": "ventana",
                                             "app": "ms-teams.exe", "micro": "0", "titulo": "Desde la laptop"})
        id_ = reuniones.orden(laptop["id"])["id"]
        _graba(2, laptop["id"])
        assert partes == [] and not servidor.exists(), "mientras graba no sube"
        casa.post("/reuniones/accion", data={"que": "parar"})
        espera(lambda: cortar, "que vaya por la mitad de la subida")
    # El hub está apagado; a medias no es una reunión.
    assert reuniones.lista() == [] and lanzados == []
    a_medias = (servidor / ".subiendo" / laptop["id"] / id_ / "reunion.wav").stat().st_size
    assert a_medias >= 150_000
    reuniones_subida._PLANES.clear()
    cortar.append(2)
    antes_del_corte = len(partes)
    with hub_sirviendo(puerto):
        espera(lambda: lanzados, "que acabe de subir y se lance su procesado", 60)
        espera(lambda: (reuniones.agente(laptop["id"])["subida"] or {}).get("guardadas") == 1, "que diga que la subió")
        cuenta = reuniones.agente(laptop["id"])["subida"]
        assert TestClient(web.app).get("/reuniones").status_code == 200
    assert lanzados == [id_]
    assert ("reunion.wav", a_medias) in partes[antes_del_corte:] and len(set(partes)) == len(partes), "nada dos veces"
    alli, aqui = agente.grabaciones / id_, reuniones.carpeta_de(id_)
    assert aqui == servidor / id_
    propios = {"subida.json"}
    lo = lambda d, fuera: {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*")  # noqa: E731
                           if p.is_file() and p.name not in fuera}
    assert lo(alli, propios) == lo(aqui, {"recibida.json"}), "llega byte a byte, y la copia de allí sigue"
    assert _muestras(aqui / "reunion.wav") == {5000} and list((aqui / "fotos").glob("*.jpg"))
    assert json.loads((alli / "subida.json").read_text())["estado"] == "subida"
    assert cuenta["pendientes"] == 0 and cuenta["ocupa"] > a_medias
    assert reuniones.lista()[0]["titulo"] == "Desde la laptop"


def test_quitado_en_el_hub_deja_de_poder_hablarle_al_momento(agente, lanzados, tmp_path):
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}))
    laptop = agente_windows.alta("Laptop")
    (agente.carpeta / "token").write_text(laptop["llave"])
    with hub_sirviendo() as puerto:
        agente.arrancar(f"http://{FUERA}:{puerto}", FALSO_NOMBRE=FUERA)
        espera(lambda: reuniones.agente(laptop["id"])["vivo"], "el primer latido")
        reuniones.quitar_agente(laptop["id"])
        espera(lambda: "el hub rechaza la llave" in agente.log(), "que se entere")
    assert reuniones.agente(laptop["id"])["hace"] is None


def test_desde_otra_maquina_manda_su_pantalla_cuando_se_le_pide_y_no_antes(agente, lanzados, tmp_path, monkeypatch):
    """Con eso para sola una reunión que empezó sola allí (548)."""
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "servidor"))
    acceso.archivo().parent.mkdir(parents=True, exist_ok=True)
    acceso.archivo().write_text(yaml.safe_dump({"hosts": [FUERA]}))
    laptop = agente_windows.alta("Laptop")
    (agente.carpeta / "token").write_text(laptop["llave"])
    with hub_sirviendo() as puerto:
        agente.arrancar(f"http://{FUERA}:{puerto}", FALSO_NOMBRE=FUERA)
        espera(lambda: reuniones.agente(laptop["id"])["vivo"], "el primer latido")
        reuniones.poner_sola(laptop["id"], True)
        o = reuniones.grabar("1", "ms-teams.exe", "0", de=laptop["id"])
        _graba(2, laptop["id"])
        assert not (reuniones._casa(laptop["id"]) / "ultima-foto.jpg").exists()
        foto = reuniones.pedir_foto(laptop["id"])
        suya = sorted((agente.grabaciones / o["id"] / "fotos").glob("*.jpg"))
        assert foto and foto.read_bytes() in [f.read_bytes() for f in suya]
        reuniones.parar()
