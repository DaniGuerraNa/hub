"""El agente de Reuniones de otro Windows: su alta, su llave y su `.zip` (545)."""
from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pytest
import yaml
from fastapi.testclient import TestClient

from hub import agente_windows, reuniones, web

FUERA = "servidor.tail1a2b3c.ts.net"
INICIAR = "@echo off\nset REUNIONES_HUB=http://127.0.0.1:8787\nstart agente.py\n"


@pytest.fixture
def componente(tmp_path, monkeypatch):
    """El agente que trae el hub, en su versión que sabe subir."""
    d = tmp_path / "componente" / "agente"
    d.mkdir(parents=True)
    for n in agente_windows.ARCHIVOS:
        (d / n).write_text("echo hola\n")
    (d / "agente.py").write_text('VERSION = "0.5.0"\n')
    (d / "iniciar.cmd").write_text(INICIAR)
    monkeypatch.setenv("REUNIONES_PROYECTO", str(d.parent))
    return d


@pytest.fixture
def con_nombre(tmp_path, monkeypatch):
    ruta = tmp_path / "acceso.yml"
    ruta.write_text(yaml.safe_dump({"hosts": [FUERA]}))
    monkeypatch.setenv("HUB_ACCESO_YML", str(ruta))


def _dentro(respuesta) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(respuesta.content)) as z:
        return {n: z.read(n) for n in z.namelist()}


def test_el_zip_lleva_la_direccion_de_la_red_privada_la_llave_y_los_saltos_de_windows(componente, con_nombre):
    r = TestClient(web.app).post("/reuniones/agente", data={"nombre": "Laptop de Ana"})
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    assert r.headers["cache-control"] == "no-store" and 'reuniones-laptop-de-ana.zip"' in r.headers["content-disposition"]
    f = _dentro(r)
    base = "reuniones-laptop-de-ana"
    assert set(f) == {f"{base}/LEEME.txt", f"{base}/agente/token",
                      *(f"{base}/agente/{n}" for n in agente_windows.ARCHIVOS)}
    assert f[f"{base}/agente/iniciar.cmd"] == INICIAR.replace("http://127.0.0.1:8787", f"https://{FUERA}") \
        .replace("\n", "\r\n").encode()
    llave = f[f"{base}/agente/token"].decode().strip()
    assert agente_windows.reconocer(llave)["nombre"] == "Laptop de Ana"


def test_en_disco_queda_el_hash_y_nunca_la_llave(componente, con_nombre):
    llave = _dentro(TestClient(web.app).post("/reuniones/agente", data={"nombre": "PC"}))[
        "reuniones-pc/agente/token"].decode().strip()
    from hub import config
    for f in config.HUB_HOME.rglob("*"):
        assert not f.is_file() or llave.encode() not in f.read_bytes(), f
    assert agente_windows.archivo().stat().st_mode & 0o777 == 0o600
    assert "hash" not in json.dumps(agente_windows.lista())


def test_cada_windows_tiene_su_llave_y_quitar_uno_no_toca_al_otro():
    a, b = agente_windows.alta("Laptop"), agente_windows.alta("PC")
    assert agente_windows.reconocer(a["llave"])["id"] == a["id"] != agente_windows.reconocer(b["llave"])["id"]
    TestClient(web.app).post("/reuniones/agente/quitar", data={"id": a["id"]})
    assert agente_windows.reconocer(a["llave"]) is None and agente_windows.reconocer(b["llave"])["id"] == b["id"]


def test_bajarlo_otra_vez_no_desconecta_al_que_esta_hasta_que_llama_el_nuevo():
    a = agente_windows.alta("Laptop")
    nueva = agente_windows.renovar(a["id"])
    assert nueva["id"] == a["id"] and nueva["llave"] != a["llave"]
    assert agente_windows.reconocer(a["llave"])["id"] == a["id"]
    assert agente_windows.reconocer(nueva["llave"])["id"] == a["id"]
    assert agente_windows.reconocer(a["llave"]) is None, "estrenada la nueva, la vieja deja de valer"


def test_la_llave_del_agente_de_este_equipo_no_es_la_de_ningun_otro():
    assert agente_windows.reconocer(reuniones.conectar_agente()["llave"]) is None


@pytest.mark.parametrize("nombre", ["", "   ", "x" * 41, "a\x00b"])
def test_un_nombre_que_no_sirve_no_da_de_alta_a_nadie(nombre):
    with pytest.raises(ValueError):
        agente_windows.alta(nombre)
    assert agente_windows.lista() == []


def test_dos_con_el_mismo_nombre_no_se_distinguirian_en_la_pantalla():
    agente_windows.alta("Laptop")
    with pytest.raises(ValueError, match="ya hay uno"):
        agente_windows.alta("laptop")


def test_un_archivo_roto_no_deja_entrar_a_nadie_ni_se_pisa():
    a = agente_windows.alta("Laptop")
    agente_windows.archivo().write_text("{roto")
    assert agente_windows.reconocer(a["llave"]) is None and agente_windows.lista() == []
    with pytest.raises(ValueError, match="no se entiende"):
        agente_windows.alta("Otro")
    assert agente_windows.archivo().read_text() == "{roto"


def test_sin_nombre_de_red_privada_o_con_un_agente_que_no_sube_no_se_da_de_alta(componente, tmp_path, monkeypatch):
    c = TestClient(web.app)
    r = c.post("/reuniones/agente", data={"nombre": "Laptop"}, follow_redirects=False)
    assert r.status_code == 303 and "Ponlo en Acceso" in unquote(r.headers["location"])
    ruta = tmp_path / "acceso.yml"
    ruta.write_text(yaml.safe_dump({"hosts": [FUERA]}))
    monkeypatch.setenv("HUB_ACCESO_YML", str(ruta))
    (componente / "agente.py").write_text('VERSION = "0.4.0"\n')
    r = c.post("/reuniones/agente", data={"nombre": "Laptop"}, follow_redirects=False)
    assert "no sabe subir" in unquote(r.headers["location"]) and agente_windows.lista() == []


@pytest.mark.parametrize("url", ["https://a.ts.net&calc.exe", "https://a b", "http://x/../y", "ftp://a", "https://%PATH%"])
def test_en_el_cmd_no_entra_nada_que_no_sea_una_direccion(componente, url):
    with pytest.raises(ValueError):
        agente_windows.archivos(componente, url)


def test_ni_desde_otra_web_ni_desde_un_aparato_sin_alta_se_baja_o_se_quita(componente, con_nombre):
    casa, fuera = TestClient(web.app), TestClient(web.app, base_url=f"https://{FUERA}")
    for ruta in ("/reuniones/agente", "/reuniones/agente/quitar"):
        assert casa.post(ruta, data={"nombre": "x"}, headers={"origin": "https://otra.example"}).status_code == 403
        assert fuera.post(ruta, data={"nombre": "x"}).status_code == 403
    assert agente_windows.lista() == []


def test_copiar_el_agente_en_este_equipo_sigue_igual(componente, tmp_path, monkeypatch):
    from hub import config
    destino = tmp_path / "c" / "reuniones" / "agente"
    (tmp_path / "c").mkdir()
    monkeypatch.setenv("REUNIONES_AGENTE", str(destino))
    destino.mkdir(parents=True)
    (destino / "token").write_text("la mia")
    reuniones.copiar_agente()
    assert (destino / "token").read_text() == "la mia"
    assert (destino / "iniciar.cmd").read_bytes() == INICIAR.replace("8787", str(config.WEB_PORT)).replace(
        "\n", "\r\n").encode()
    assert {p.name for p in Path(destino).iterdir()} == {*agente_windows.ARCHIVOS, "token"}
