"""Con qué Whisper y a qué hora se procesa (C-0215 fase 3, decisión 549)."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

from hub import api, componentes, db, maquina, procesos, recordar, reuniones, reuniones_proceso as rp, web

ID = "20261230-101500"


@pytest.fixture(autouse=True)
def hub(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))
    monkeypatch.setenv("HF_HOME", str(tmp_path / "hf"))
    for k in ("REUNIONES_WHISPER", "HF_HUB_CACHE"):
        monkeypatch.delenv(k, raising=False)
    _gpu(monkeypatch, 12_000)

    def conexion():
        c = db.conectar(tmp_path / "hub.db")
        db.inicializar(c)
        return c
    monkeypatch.setattr(web, "conexion", conexion)


def _gpu(monkeypatch, mb):
    recordar._por_tiempo.pop("reuniones_proceso.gpu", None)
    monkeypatch.setattr(maquina, "gpu_memoria", lambda: (1000, mb) if mb else None)


def _una(id_=ID, minutos=60, **procesado):
    d = reuniones.raiz() / id_
    d.mkdir(parents=True)
    (d / "meta.json").write_text(json.dumps({"id": id_, "inicio": 1000, "fin": 1000 + minutos * 60}))
    if procesado:
        (d / "procesado.json").write_text(json.dumps({"estado": "hecho", "etapas": {}, **procesado}))


@pytest.fixture
def ordenes(monkeypatch):
    out = []
    monkeypatch.setattr(procesos, "desasir", lambda orden, env, **_: out.append(env) or subprocess.Popen(["true"]))
    return out


def _a_las(monkeypatch, hora):
    monkeypatch.setattr(rp, "ahora_local", lambda: datetime.strptime(f"2026-12-30 {hora}", "%Y-%m-%d %H:%M"))


def _guardar(**datos):
    return TestClient(web.app).post("/reuniones/accion", data={"que": "proceso", **datos}, follow_redirects=False)


def _pagina(ruta="/reuniones"):
    return " ".join(TestClient(web.app).get(ruta).text.split())


def _modelo(id_):
    return next(m for m in api.reuniones()["proceso"]["modelos"] if m["id"] == id_)


# ── el modelo ──

def test_el_modelo_elegido_en_la_pantalla_llega_al_que_transcribe(ordenes):
    _una()
    _guardar(whisper="small", cuando="ya")
    reuniones.lanzar_procesado(ID)
    assert ordenes[0]["REUNIONES_WHISPER"] == "small" and rp.whisper() == "small"


def test_guardar_sin_cambiar_nada_no_elige_nada(ordenes):
    """Quien sólo pone un horario no puede acabar con el modelo fijado."""
    _una()
    _guardar(whisper="large-v3", cuando="ya")
    reuniones.lanzar_procesado(ID)
    assert "REUNIONES_WHISPER" not in ordenes[0] and rp.entorno() == {}


def test_lo_elegido_manda_sobre_lo_que_dice_el_servicio_y_sin_elegir_se_ve_el_suyo(monkeypatch, ordenes):
    _una()
    monkeypatch.setenv("REUNIONES_WHISPER", "distil-large-v3")
    assert "distil-large-v3" in _pagina()
    _guardar(whisper="medium", cuando="ya")
    reuniones.lanzar_procesado(ID)
    assert ordenes[0]["REUNIONES_WHISPER"] == "medium"


def test_un_modelo_que_no_se_ofrece_no_se_guarda():
    assert "No+se+hizo" in _guardar(whisper="../../otro", cuando="ya").headers["location"].replace("%20", "+")
    assert rp.entorno() == {}


@pytest.mark.parametrize("mb, mejor", [(12_000, "large-v3"), (4_096, "large-v3-turbo"), (2_000, "small"), (0, "small")])
def test_se_recomienda_segun_la_gpu(monkeypatch, mb, mejor):
    _gpu(monkeypatch, mb)
    assert [m["id"] for m in api.reuniones()["proceso"]["modelos"] if m["recomendado"]] == [mejor]


def test_si_la_ultima_fue_por_cpu_no_se_fia_de_que_haya_gpu():
    _una(whisper={"modelo": "large-v3", "en": "cpu", "segundos": 7200})
    p = api.reuniones()["proceso"]
    assert p["en"] == "cpu" and p["gpu_sin_usar"] and _modelo("small")["recomendado"]
    assert "la última vez no se pudo usar" in _pagina()


# ── el tiempo que se dice ──

def test_el_tiempo_sale_de_lo_que_tardaron_aqui_con_ese_modelo():
    _una("20261228-100000", 60, whisper={"modelo": "large-v3", "en": "gpu", "segundos": 240})
    _una("20261229-100000", 30, whisper={"modelo": "large-v3", "en": "gpu", "segundos": 180})
    _una("20261230-100000", 60, whisper={"modelo": "small", "en": "gpu", "segundos": 60})
    assert _modelo("large-v3")["tiempo"] == {"medido": True, "minutos": 5, "de": 2}
    assert "Unos 5 min por hora de reunión, medido aquí en 2" in _pagina()


def test_lo_que_no_se_midio_aqui_se_dice_aproximado_o_que_no_se_sabe():
    _una(etapas={"transcribir": "hecho en 200 s"})      # de antes de apuntar con qué
    _una("20261230-110000", 1, whisper={"modelo": "large-v3", "en": "gpu", "segundos": 30})     # cargarlo pesa más que oírla
    _una("20261230-120000", 60, whisper="roto")
    html = _pagina()
    assert _modelo("large-v3")["tiempo"]["medido"] is False and _modelo("medium")["tiempo"] is None
    assert "Aproximado: de 5 a 10 min por hora de reunión, medido en una RTX 3070 Ti" in html
    assert "Aún no se sabe cuánto tarda aquí" in html


def test_dice_si_hay_que_descargarlo(tmp_path):
    f = tmp_path / "hf/hub/models--Systran--faster-whisper-small/snapshots/abc/model.bin"
    f.parent.mkdir(parents=True)
    f.touch()
    assert _modelo("small")["descargado"] and not _modelo("medium")["descargado"]
    assert "se descarga la primera vez" in _pagina()


# ── el horario ──

def test_sin_horario_se_procesa_al_terminar_y_con_horario_espera_a_su_hora(ordenes, monkeypatch):
    _una()
    _guardar(whisper="large-v3", cuando="franja", desde="22:00", hasta="07:00")
    _a_las(monkeypatch, "18:30")
    reuniones.latido({"agente": "0.6.0", "terminada": ID})
    assert not ordenes
    assert "espera a las 22:00" in _pagina() and "a partir de las 22:00" in _pagina(f"/reuniones/{ID}")
    _a_las(monkeypatch, "23:00")
    assert reuniones.procesar_pendientes() == ID and len(ordenes) == 1


def test_el_boton_procesar_no_espera(ordenes, monkeypatch):
    _una()
    rp.guardar(desde="22:00", hasta="07:00")
    _a_las(monkeypatch, "12:00")
    TestClient(web.app).post("/reuniones/accion", data={"que": "procesar", "id": ID})
    assert len(ordenes) == 1


@pytest.mark.parametrize("franja, dentro, fuera", [
    (("22:00", "07:00"), ["22:00", "23:59", "00:00", "06:59"], ["07:00", "21:59"]),
    (("01:00", "05:00"), ["01:00", "04:59"], ["00:59", "05:00", "13:00"])])
def test_la_franja_puede_cruzar_la_medianoche(monkeypatch, franja, dentro, fuera):
    rp.guardar(desde=franja[0], hasta=franja[1])
    for hora in dentro + fuera:
        _a_las(monkeypatch, hora)
        assert rp.toca_ahora() is (hora in dentro), hora


def test_un_horario_a_medias_o_roto_no_deja_nada_esperando_para_siempre(monkeypatch):
    for mala in (("22:00", ""), ("25:00", "07:00"), ("22:00", "22:00")):
        with pytest.raises(ValueError):
            rp.guardar(desde=mala[0], hasta=mala[1])
    reuniones.ajustar(horario={"desde": "x"})
    assert rp.toca_ahora()
    rp.guardar(desde="22:00", hasta="07:00")
    _guardar(whisper="large-v3", cuando="ya", desde="22:00", hasta="07:00")
    assert rp.horario() is None


# ── ffmpeg ──

@pytest.mark.parametrize("texto, orden", [
    ("ID=ubuntu\nID_LIKE=debian\n", "sudo apt install ffmpeg"), ('ID="linuxmint"\nID_LIKE="ubuntu debian"\n', "sudo apt install ffmpeg"),
    ("ID=fedora\n", "sudo dnf install ffmpeg-free"), ('ID="opensuse-leap"\nID_LIKE="suse opensuse"\n', "sudo zypper install ffmpeg"),
    ("ID=manjaro\nID_LIKE=arch\n", "sudo pacman -S ffmpeg"), ("ID=nixos\n", None), ("", None)])
def test_se_dice_como_instalar_ffmpeg_en_esta_distribucion(tmp_path, texto, orden):
    (tmp_path / "os").write_text(texto)
    assert componentes.instalar_ffmpeg(tmp_path / "os") == orden


def test_si_falta_ffmpeg_se_ve_tambien_con_todo_preparado(monkeypatch):
    monkeypatch.setattr(componentes, "hay_ffmpeg", lambda: False)
    monkeypatch.setattr(componentes, "instalar_ffmpeg", lambda *_: "sudo apt install ffmpeg")
    assert "falta ffmpeg" in _pagina() and "<code>sudo apt install ffmpeg</code>" in _pagina()
    monkeypatch.setattr(componentes, "hay_ffmpeg", lambda: True)
    assert "falta ffmpeg" not in _pagina()


def test_la_gpu_se_encuentra_tambien_en_un_linux_sin_windows(monkeypatch):
    monkeypatch.undo()

    def salida(orden):
        if orden[0] == "nvidia-smi.exe":
            raise maquina.NoHay("no hay")
        return "500, 8192"
    monkeypatch.setattr(maquina, "_salida", salida)
    assert maquina.gpu_memoria() == (500, 8192)


def test_el_tiempo_medido_no_cuesta_leer_nada_que_la_lista_no_leyera_ya(monkeypatch):
    """Las grabaciones están en el disco de Windows, y la pantalla se repinta
    cada 5 s mientras se graba (C-0276)."""
    for i in range(10, 22):
        _una(f"20261230-{i}0000", whisper={"modelo": "large-v3", "en": "gpu", "segundos": 240})
    leidos, leer = [], reuniones.leer
    monkeypatch.setattr(reuniones, "leer", lambda ruta: leidos.append(ruta) or leer(ruta))
    grabado = str(reuniones.raiz())

    def cuantos(f):
        leidos.clear()
        f()
        return sum(str(r).startswith(grabado) for r in leidos)
    assert cuantos(api.reuniones) == cuantos(reuniones.lista) > 0
    assert _modelo("large-v3")["tiempo"]["de"] == 12
