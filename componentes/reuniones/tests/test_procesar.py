import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from reuniones import carpeta, procesar, transcribir

MUESTRAS = Path.home() / "projects/voice-assistant/tests/voice-layer/fixtures/audio"


def test_el_eco_del_micro_se_quita_pero_lo_que_dices_tu_se_queda():
    reunion = [{"ini": 1.0, "fin": 4.0, "texto": "Hay que revisar el despliegue de mañana."}]
    micro = [{"ini": 1.3, "fin": 4.2, "texto": "hay que revisar el despliegue de mañana"},
             {"ini": 6.0, "fin": 8.0, "texto": "Yo me encargo."}]
    f = transcribir.fusionar(reunion, micro)
    assert [(s["quien"], s["texto"]) for s in f] == [("Reunión", "Hay que revisar el despliegue de mañana."),
                                                     ("Yo", "Yo me encargo.")]


def test_las_capturas_se_intercalan_por_su_segundo_antes_de_lo_que_se_dice_a_la_vez():
    md = procesar.markdown([{"ini": 4.0, "quien": "Yo", "texto": "mira esto"}],
                           [{"t": 4, "archivo": "000004.jpg"}, {"t": 0, "archivo": "000000.jpg"}], {"id": "x"})
    lineas = [l for l in md.splitlines() if l.startswith(("📷", "["))]
    assert lineas == ["📷 [00:00:00] cambió la pantalla (000000.jpg)",
                      "📷 [00:00:04] cambió la pantalla (000004.jpg)",
                      "[00:00:04] **Yo:** mira esto"]


def test_un_id_que_no_es_fecha_no_llega_a_ser_ruta():
    for malo in ("../etc", "20261020-0900", "x/20261020-090000"):
        with pytest.raises(ValueError):
            carpeta.de(malo)


def test_el_id_de_una_reunion_del_puente_lleva_kvm_y_ningun_otro_sufijo_vale(tmp_path, monkeypatch):
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path))
    assert carpeta.de("20261120-093000-kvm") == tmp_path / "20261120-093000-kvm"
    for malo in ("20261120-093000-mac", "20261120-093000-kvm/..", "20261120-093000kvm"):
        with pytest.raises(ValueError):
            carpeta.de(malo)


@pytest.mark.skipif(not MUESTRAS.exists() or not shutil.which("ffmpeg"), reason="hacen falta las muestras y ffmpeg")
def test_transcribe_las_dos_pistas_de_verdad_y_sabe_quien_hablo(tmp_path):
    """Con faster-whisper real (GPU si hay): «la reunión» dice dos frases y
    «yo» una en medio. Lento la primera vez (carga el modelo)."""
    c = tmp_path / "20261020-090000"
    c.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", MUESTRAS / "sample_reminder.wav", "-i",
                    MUESTRAS / "sample_cancel.wav", "-filter_complex",
                    "[0]apad=pad_dur=4[a];[a][1]concat=n=2:v=0:a=1,aresample=48000", "-ac", "2",
                    c / "reunion.wav"], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-t", "3", "-i", "anullsrc=r=16000:cl=mono",
                    "-i", MUESTRAS / "sample_add_note.wav", "-filter_complex",
                    "[0][1]concat=n=2:v=0:a=1,aresample=16000", "-ac", "1", c / "micro.wav"], check=True)
    procesar.procesar(c, resumen=False)
    segs = json.loads((c / "transcripcion.json").read_text())
    assert [s["quien"] for s in segs] == ["Reunión", "Yo", "Reunión"]
    assert "weather observer" in segs[1]["texto"].lower()
    assert json.loads((c / "procesado.json").read_text())["estado"] == "hecho"


@pytest.mark.skipif(not MUESTRAS.exists() or not shutil.which("ffmpeg"), reason="hacen falta las muestras y ffmpeg")
def test_comprimir_deja_opus_que_dura_lo_mismo_borra_el_wav_y_se_sigue_transcribiendo(tmp_path):
    from reuniones import comprimir
    c = tmp_path / "20261020-100000"
    c.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", MUESTRAS / "sample_reminder.wav", "-ar", "48000",
                    "-ac", "2", c / "reunion.wav"], check=True)
    (c / "meta.json").write_text(json.dumps({"id": c.name, "inicio": 0, "fin": 8}))
    (c / "compartida.json").write_text('{"partes": ["resumen"]}')
    dur = comprimir.duracion(c / "reunion.wav")
    r = comprimir.comprimir(c)
    assert not (c / "reunion.wav").exists() and (c / "reunion.opus").exists()
    assert (c / "compartida.json").read_text() == '{"partes": ["resumen"]}', "lo deja el puente: no se toca"
    assert abs(comprimir.duracion(c / "reunion.opus") - dur) < 0.5
    assert r["despues"] < r["antes"] / 10
    assert comprimir.comprimida(c)
    procesar.procesar(c, resumen=False)
    assert "infraestructura" in (c / "transcripcion.md").read_text()


def test_no_se_comprime_lo_que_se_esta_grabando(tmp_path):
    from reuniones import comprimir
    c = tmp_path / "20261020-100000"
    c.mkdir()
    (c / "meta.json").write_text(json.dumps({"id": c.name, "inicio": 0}))
    (c / "reunion.wav").write_bytes(b"RIFF" + b"\0" * 10000)
    with pytest.raises(RuntimeError, match="grabando"):
        comprimir.comprimir(c)
    assert (c / "reunion.wav").exists()


def test_no_se_comprime_mientras_se_procesa(tmp_path):
    from reuniones import comprimir
    c = tmp_path / "20261020-100000"
    c.mkdir()
    (c / "meta.json").write_text(json.dumps({"id": c.name, "inicio": 0, "fin": 9}))
    (c / "procesado.json").write_text(json.dumps({"estado": "procesando"}))
    (c / "reunion.wav").write_bytes(b"RIFF" + b"\0" * 10000)
    with pytest.raises(RuntimeError, match="procesando"):
        comprimir.comprimir(c)
    assert (c / "reunion.wav").exists()


def test_rehacer_borra_lo_procesado_pero_no_lo_que_la_persona_compartio(tmp_path, monkeypatch):
    """`compartida.json` lo deja el Puente KVM (decisión 494 del hub): volver
    a procesar no le quita a Claude lo que ella le dio."""
    import sys
    monkeypatch.setenv("REUNIONES_RAIZ", str(tmp_path))
    c = tmp_path / "20261020-100000-kvm"
    c.mkdir()
    for n in ("transcripcion.json", "transcripcion.md", "resumen.json", "resumen.md", "procesado.json"):
        (c / n).write_text("{}")
    (c / "compartida.json").write_text('{"partes": ["transcripcion"]}')
    vistos = []
    monkeypatch.setattr(procesar, "procesar", lambda d, resumen=True: vistos.append(sorted(p.name for p in d.iterdir())) or {})
    monkeypatch.setattr(sys, "argv", ["reuniones", "procesar", c.name, "--rehacer"])
    procesar.main()
    assert vistos == [["compartida.json"]]


def _sin_whisper(monkeypatch, falla_gpu=False):
    import sys
    import types

    class Modelo:
        def __init__(self, nombre, device, compute_type):
            if device == "cuda" and falla_gpu:
                raise RuntimeError("no hay CUDA")

        def transcribe(self, *_, **__):
            return iter([types.SimpleNamespace(start=0, end=1, text="hola")]), None
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Modelo))
    monkeypatch.setattr(transcribir, "_MODELO", None)
    monkeypatch.setattr(transcribir, "_USADO", None)
    monkeypatch.setattr(transcribir, "_cargar_cuda", lambda: None)
    monkeypatch.setattr(procesar.tasa, "corregir", lambda *a: None)


@pytest.mark.parametrize("falla_gpu, en", [(False, "gpu"), (True, "cpu")])
def test_queda_apuntado_con_que_modelo_y_donde_se_transcribio_de_verdad(tmp_path, monkeypatch, falla_gpu, en):
    """El hub da el tiempo de cada modelo con esto: si la GPU falla y acaba en
    la CPU, tiene que decir CPU."""
    _sin_whisper(monkeypatch, falla_gpu)
    monkeypatch.setenv("REUNIONES_WHISPER", "small")
    (tmp_path / "micro.wav").write_bytes(b"0" * 5000)
    procesar.procesar(tmp_path, resumen=False, separar=False)
    w = json.loads((tmp_path / "procesado.json").read_text())["whisper"]
    assert (w["modelo"], w["en"]) == ("small", en) and w["segundos"] >= 0


def test_sin_nada_que_transcribir_no_se_apunta_ningun_modelo(tmp_path, monkeypatch):
    _sin_whisper(monkeypatch)
    procesar.procesar(tmp_path, resumen=False, separar=False)
    assert "whisper" not in json.loads((tmp_path / "procesado.json").read_text())


def test_el_tiempo_apuntado_no_cuenta_descargar_ni_cargar_el_modelo(tmp_path, monkeypatch):
    """La primera vez se descargan 3 GB: la pantalla daba esa cifra como lo que
    tarda aquí una hora de reunión."""
    import sys
    import time
    import types
    _sin_whisper(monkeypatch)
    Rapido = sys.modules["faster_whisper"].WhisperModel

    class Lento(Rapido):
        def __init__(self, *a, **k):
            time.sleep(1)
            super().__init__(*a, **k)
    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Lento))
    (tmp_path / "micro.wav").write_bytes(b"0" * 5000)
    procesar.procesar(tmp_path, resumen=False, separar=False)
    e = json.loads((tmp_path / "procesado.json").read_text())
    assert e["whisper"]["segundos"] < 0.5 and e["etapas"]["transcribir"] == "hecho en 1 s"
