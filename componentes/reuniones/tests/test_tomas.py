"""Si el agente se reinicia mientras graba, no pisa lo grabado y el procesado
une las dos partes (C-0583 del hub: se perdieron 24 minutos de una reunión)."""
from __future__ import annotations

import importlib.util
import json
import struct
import subprocess
import sys
import time
import types
import wave
from pathlib import Path

import pytest

from reuniones import carpeta, comprimir, procesar, tasa, tomas, transcribir, voces

RAIZ = Path(__file__).resolve().parents[1]
ID = "20261214-130535"
ORDEN = {"grabar": True, "id": ID, "monitor": 1, "app": "ms-teams.exe", "pid": 7, "micro": "0", "titulo": "Semanal"}
PROCTAP = """#!/usr/bin/env python3
import os, sys, time
while True:
    time.sleep(0.05)
    try: sys.stdout.buffer.write(bytes([int(os.environ["VALOR"]), 0] * 2 * 2400)); sys.stdout.buffer.flush()
    except BrokenPipeError: os._exit(0)
"""


@pytest.fixture
def agente(tmp_path, monkeypatch):
    """El agente con un micro y un proctap que entregan la muestra `VALOR`."""
    (tmp_path / "bin").mkdir()
    (tmp_path / "bin" / "proctap").write_text(PROCTAP)
    (tmp_path / "bin" / "proctap").chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path / 'bin'}:/usr/bin:/bin")
    monkeypatch.setenv("REUNIONES_LOG", str(tmp_path / "agente.log"))
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path / "grabaciones"))

    class Micro:
        def __init__(self, callback, **_):
            self.dar = callback

        def __enter__(self):
            import os
            self.dar(struct.pack("<h", int(os.environ["VALOR"])) * 8000, 0, 0, None)

        def __exit__(self, *_):
            return False
    falso = types.SimpleNamespace(RawInputStream=Micro, query_devices=lambda *a: {"default_samplerate": 16000})
    monkeypatch.setitem(sys.modules, "sounddevice", falso)
    spec = importlib.util.spec_from_file_location("agente_tomas", RAIZ / "agente" / "agente.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    monkeypatch.setattr(m.Grabacion, "_pantalla", lambda self: None)
    return m


def _grabar(agente, monkeypatch, valor, segundos=0.8, cerrar=True):
    monkeypatch.setenv("VALOR", str(valor))
    g = agente.Grabacion(ORDEN)
    g.empezar()
    time.sleep(segundos)
    if cerrar:
        g.parar()
    else:       # el proceso muere: nadie escribe `fin` ni vuelve a tocar la carpeta
        g.parar_.set()
        g.proc_audio.kill()
        for h in g.hilos:
            h.join(5)
    return g


def test_mientras_procesa_dice_que_proceso_es(tmp_path, monkeypatch):
    """Lanzado a mano y muerto a medias, el hub no tenía cómo saberlo: esperaba
    a uno que ya no existía y no procesaba ninguna más."""
    import os
    d = tmp_path / ID
    d.mkdir()
    carpeta.escribir(d / "meta.json", {"id": ID, "inicio": 1, "fin": 2})
    visto = {}
    monkeypatch.setattr(procesar, "_transcribir", lambda c, p: visto.update(carpeta.leer(c / "procesado.json")) or [])
    procesar.procesar(d, resumen=False)
    arranque = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19]
    assert visto["estado"] == "procesando" and visto["proceso"] == {"pid": os.getpid(), "arranque": arranque}


def test_parar_dos_veces_no_mueve_el_final_ni_toca_el_audio(agente, monkeypatch):
    g = _grabar(agente, monkeypatch, 3)
    meta = json.loads((g.dir / "meta.json").read_text())
    audio = (g.dir / "reunion.wav").read_bytes()
    time.sleep(0.3)
    g.parar()
    assert json.loads((g.dir / "meta.json").read_text()) == meta and (g.dir / "reunion.wav").read_bytes() == audio


def test_si_no_se_pudo_apuntar_el_final_se_apunta_despues_el_mismo(agente, monkeypatch):
    """Un antivirus con `meta.json` abierto: se reintenta, con la hora de verdad."""
    g = _grabar(agente, monkeypatch, 3, segundos=0.3, cerrar=False)
    de_verdad, veces = g.meta, []

    def meta(**k):
        veces.append(k)
        if len(veces) == 1:
            raise PermissionError("en uso")
        de_verdad(**k)
    monkeypatch.setattr(g, "meta", meta)
    with pytest.raises(PermissionError):
        g.parar()
    time.sleep(0.2)
    g.parar()
    assert veces[0]["fin"] == veces[1]["fin"] == json.loads((g.dir / "meta.json").read_text())["fin"]


def _muestras(p: Path) -> set[int]:
    with wave.open(str(p)) as w:
        b = w.readframes(w.getnframes())
    return {x for x, in struct.iter_unpack("<h", b)}


def test_retomar_una_orden_no_trunca_el_audio_que_ya_habia(agente, monkeypatch):
    primera = _grabar(agente, monkeypatch, 11, cerrar=False)
    antes = {n: (primera.dir / n).read_bytes() for n in ("reunion.wav", "micro.wav")}
    time.sleep(0.5)
    segunda = _grabar(agente, monkeypatch, 22)
    for n, b in antes.items():
        assert (segunda.dir / n).read_bytes() == b, f"{n} cambió"
    assert 11 in _muestras(segunda.dir / "reunion.wav") and 22 not in _muestras(segunda.dir / "reunion.wav")
    assert 22 in _muestras(segunda.dir / "reunion-2.wav") and _muestras(segunda.dir / "micro-2.wav") == {22}
    meta = json.loads((segunda.dir / "meta.json").read_text())
    assert meta["inicio"] == primera.inicio, "los segundos de las fotos siguen contando desde el principio"
    una, dos = meta["tomas"]
    assert una["n"] == 1 and dos["n"] == 2 and una["inicio"] < una["fin"] <= dos["inicio"] < dos["fin"] == meta["fin"]
    assert segunda.estado()["segundos"] >= 1


def test_un_tercer_arranque_sigue_en_otra_toma_mas(agente, monkeypatch):
    for v in (11, 22, 33):
        g = _grabar(agente, monkeypatch, v, 0.4, cerrar=v == 33)
    assert tomas.nombres(g.dir) == ["reunion", "reunion-2", "reunion-3", "micro", "micro-2", "micro-3"]
    assert [t["n"] for t in json.loads((g.dir / "meta.json").read_text())["tomas"]] == [1, 2, 3]


def test_con_el_meta_a_medio_escribir_tampoco_se_pisa_nada(agente, monkeypatch):
    primera = _grabar(agente, monkeypatch, 11, 0.4, cerrar=False)
    (primera.dir / "meta.json").write_text('{"id": "2026')
    antes = (primera.dir / "reunion.wav").read_bytes()
    segunda = _grabar(agente, monkeypatch, 22, 0.4)
    assert (primera.dir / "reunion.wav").read_bytes() == antes and segunda.toma == 2


def test_una_grabacion_normal_queda_como_siempre(agente, monkeypatch):
    g = _grabar(agente, monkeypatch, 11, 0.4)
    assert tomas.nombres(g.dir) == ["reunion", "micro"]
    meta = json.loads((g.dir / "meta.json").read_text())
    assert set(meta) == {"id", "inicio", "monitor", "monitor_pedido", "monitor_origen", "cambios_monitor", "proceso",
                         "micro", "titulo", "agente", "fin", "fotos", "errores"}


# ── un solo agente por Windows ──

def test_un_segundo_agente_no_arranca_y_al_morir_el_primero_si(tmp_path):
    codigo = ("import importlib.util, sys, time\n"
              f"s = importlib.util.spec_from_file_location('a', {str(RAIZ / 'agente' / 'agente.py')!r})\n"
              "m = importlib.util.module_from_spec(s); s.loader.exec_module(m)\n"
              "print(m.candado(), flush=True); time.sleep(30)\n")
    entorno = {"REUNIONES_CANDADO": str(tmp_path / "candado"), "REUNIONES_LOG": str(tmp_path / "log"),
               "PATH": "/usr/bin:/bin"}

    def abrir():
        return subprocess.Popen([sys.executable, "-c", codigo], env=entorno, stdout=subprocess.PIPE, text=True)
    vivos = [abrir()]
    try:
        assert vivos[0].stdout.readline().strip() == "True"
        vivos.append(abrir())
        assert vivos[1].stdout.readline().strip() == "False"
        vivos[0].kill()
        vivos[0].wait(5)
        vivos.append(abrir())
        assert vivos[2].stdout.readline().strip() == "True", "lo suelta el sistema aunque muera de golpe"
    finally:
        for p in vivos:
            p.kill()
            p.wait(5)


# ── el procesado las une ──

def _wav(p: Path, segundos: float, canales=1, tasa_=16000):
    with wave.open(str(p), "wb") as w:
        w.setnchannels(canales), w.setsampwidth(2), w.setframerate(tasa_)
        w.writeframes(b"\x01\x00" * canales * int(tasa_ * segundos))


@pytest.fixture
def cortada(tmp_path):
    """Dos tomas: 0–10 s, corte de 20 s, 30–36 s."""
    c = tmp_path / ID
    c.mkdir()
    carpeta.escribir(c / "meta.json", {"id": ID, "inicio": 1000.0, "fin": 1036.0, "tomas": [
        {"n": 1, "inicio": 1000.0, "fin": 1010.0}, {"n": 2, "inicio": 1030.0, "fin": 1036.0}]})
    for n, s in (("reunion", 10), ("reunion-2", 6), ("micro", 10), ("micro-2", 6)):
        _wav(c / f"{n}.wav", s)
    return c


def test_la_transcripcion_pone_cada_toma_en_su_segundo(cortada, monkeypatch):
    dicho = {"reunion.wav": "hola a todos", "reunion-2.wav": "seguimos con lo otro",
             "micro.wav": "buenas", "micro-2.wav": "ya he vuelto"}
    monkeypatch.setattr(transcribir, "pista", lambda p, idioma="es": [
        {"ini": 1.0 if "reunion" in p.name else 3.0, "fin": 4.0, "texto": dicho[p.name]}])
    procesar.procesar(cortada, resumen=False, separar=False)
    segs = carpeta.leer(cortada / "transcripcion.json")
    assert [(s["ini"], s["quien"], s["texto"]) for s in segs] == [
        (1.0, "Reunión", "hola a todos"), (3.0, "Yo", "buenas"),
        (31.0, "Reunión", "seguimos con lo otro"), (33.0, "Yo", "ya he vuelto")]


def test_las_voces_se_separan_sobre_la_reunion_entera(cortada):
    pytest.importorskip("torch")
    onda = voces._onda_unida(tomas.de(cortada, "reunion"))["waveform"]
    assert abs(onda.shape[1] / 16000 - 36) < 0.1
    assert onda[0, 5 * 16000] != 0 and onda[0, 20 * 16000] == 0 and onda[0, 33 * 16000] != 0


def test_la_frecuencia_se_comprueba_toma_a_toma(cortada):
    _wav(cortada / "reunion-2.wav", 12)         # 12 s de muestras en 6 s de reloj: iba al doble
    assert tasa.corregir(cortada, "reunion") is None
    assert tasa.corregir(cortada, "reunion-2")["a"] == 32000


def test_comprimir_comprime_todas_las_tomas_y_se_siguen_encontrando(cortada):
    comprimir.comprimir(cortada)
    assert sorted(p.name for p in cortada.glob("*.opus")) == ["micro-2.opus", "micro.opus", "reunion-2.opus",
                                                              "reunion.opus"]
    assert comprimir.comprimida(cortada) and not list(cortada.glob("*.wav"))
    assert [(p.name, d) for p, d in tomas.de(cortada, "reunion")] == [("reunion.opus", 0.0), ("reunion-2.opus", 30.0)]


def test_una_toma_sin_su_hora_va_detras_de_la_anterior(cortada):
    carpeta.escribir(cortada / "meta.json", {"id": ID, "inicio": 1000.0, "fin": 1036.0})
    assert [round(d) for _, d in tomas.de(cortada, "reunion")] == [0, 10]


def test_sin_tomas_todo_sigue_igual(tmp_path):
    carpeta.escribir(tmp_path / "meta.json", {"id": "x", "inicio": 5.0, "fin": 6.0})
    _wav(tmp_path / "reunion.wav", 1)
    assert tomas.de(tmp_path, "reunion") == [(tmp_path / "reunion.wav", 0.0)] and tomas.de(tmp_path, "micro") == []
