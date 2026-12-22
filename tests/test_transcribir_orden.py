"""La orden `python -m hub.transcribir`, por la que transcribe el estudio (C-0525, decisión 488).

El estudio es un kit aparte, en otro puerto: no puede entrar por `/api/voz`
(su origen no se admite, 162). Lanza esta orden con el python del hub. Aquí
se lanza de verdad, como un proceso, con un transcriptor de mentira declarado
en un `encargos.yml` de una carpeta temporal: lo que se prueba es el trato
entre dos programas (stdout, stderr y el código de salida), y un doble sólo
probaría el doble.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from hub import transcribir


def _orden(hub_home, *args, transcriptor: str | None = None):
    if transcriptor is not None:
        (hub_home / "encargos.yml").write_text(
            "transcripcion:\n  comando: " + json.dumps([sys.executable, "-c", transcriptor, "{audio}"]) + "\n",
            encoding="utf-8")
    entorno = {**os.environ, "HUB_HOME": str(hub_home)}
    entorno.pop("HUB_ENCARGOS_YML", None)
    return subprocess.run([sys.executable, "-m", "hub.transcribir", *map(str, args)],
                          capture_output=True, text=True, env=entorno, timeout=60)


@pytest.fixture
def nota(tmp_path):
    ruta = tmp_path / "adjuntos" / "nota.ogg"
    ruta.parent.mkdir()
    ruta.write_bytes(b"OggS-una-nota-de-voz")
    return ruta


def test_dictar_da_el_texto_por_stdout_y_las_medidas_sin_texto_por_stderr(tmp_path, nota):
    r = _orden(tmp_path, "dictar", nota, "--adjunto", transcriptor="print('nos vemos a las cinco')")
    assert r.returncode == 0, r.stderr
    assert r.stdout == "nos vemos a las cinco"
    assert "[voz]" in r.stderr and "origen=estudio" in r.stderr and "cinco" not in r.stderr
    assert nota.read_bytes() == b"OggS-una-nota-de-voz"          # el original no se toca
    assert not [x for x in (tmp_path / "voz").iterdir() if x.suffix == ".ogg"]


def test_un_programa_aparte_dicta_con_su_origen_y_el_estudio_sigue_igual(tmp_path, nota):
    """Un programa personal de esta máquina (C-0538) entra por la misma orden;
    su dictado no puede quedar en el registro como del estudio (regla 13)."""
    r = _orden(tmp_path, "dictar", nota, "--origen", "aparte", transcriptor="print('hola')")
    assert r.returncode == 0 and "origen=aparte" in r.stderr and "origen=estudio" not in r.stderr
    r = _orden(tmp_path, "dictar", nota, transcriptor="print('hola')")
    assert "origen=estudio" in r.stderr
    r = _orden(tmp_path, "dictar", nota, "--origen", "secretario", transcriptor="print('hola')")
    assert r.returncode != 0


def test_cada_forma_de_no_tener_texto_sale_con_su_codigo(tmp_path, nota):
    vacio = tmp_path / "vacio.webm"
    vacio.write_bytes(b"")
    assert _orden(tmp_path, "dictar", vacio, transcriptor="print('x')").returncode == transcribir.SALIDA_AUDIO_INVALIDO
    assert _orden(tmp_path, "dictar", tmp_path / "no-esta.webm").returncode == transcribir.SALIDA_AUDIO_INVALIDO
    nada = _orden(tmp_path, "dictar", nota, transcriptor="pass")
    assert nada.returncode == transcribir.CODIGO_NADA and "No se oyó nada" in nada.stderr
    sin = _orden(tmp_path, "dictar", nota, transcriptor="import sys; sys.exit(1)")
    assert sin.returncode == transcribir.SALIDA_SIN_TRANSCRIPTOR and "No se pudo pasar a texto" in sin.stderr


def test_un_adjunto_que_falla_no_deja_su_copia_en_voz_y_un_dictado_si(tmp_path, nota):
    assert _orden(tmp_path, "dictar", nota, "--adjunto", transcriptor="pass").returncode == transcribir.CODIGO_NADA
    assert not [x for x in (tmp_path / "voz").iterdir() if x.suffix == ".ogg"]
    assert _orden(tmp_path, "dictar", nota, transcriptor="pass").returncode == transcribir.CODIGO_NADA
    # Lo dictado con el micrófono se queda para reintentarlo, como el de la web (362).
    assert len([x for x in (tmp_path / "voz").iterdir() if x.suffix == ".ogg"]) == 1


def test_el_glosario_va_con_lo_dictado_y_no_con_un_audio_de_otra_persona(tmp_path, monkeypatch):
    from hub import config
    monkeypatch.setattr(config, "HUB_HOME", tmp_path)
    monkeypatch.setattr(transcribir, "_python_del_servidor", lambda aj: "")
    monkeypatch.setattr(transcribir, "eleccion", lambda: "small")
    monkeypatch.setattr(transcribir, "GLOSARIO_MODO", "prompt")
    monkeypatch.setattr(transcribir, "glosario", lambda: {"texto": "hub, Kiro.", "pares": []})
    vistos = []

    def servidor(ruta, python, idioma, medidas, con_glosario=None):
        vistos.append(con_glosario)
        return "hola"
    monkeypatch.setattr(transcribir, "_servidor", servidor)
    transcribir.dictado(b"x", "a.webm")
    transcribir.dictado(b"x", "a.webm", usar_glosario=False)
    assert vistos == [{"modo": "prompt", "texto": "hub, Kiro."}, None]


def test_estado_es_json_con_lo_que_el_estudio_necesita_para_decidir(tmp_path):
    r = _orden(tmp_path, "estado", transcriptor="print('x')")
    assert r.returncode == 0, r.stderr
    estado = json.loads(r.stdout)
    assert {"eleccion", "selector", "motivo", "modelos", "mirado"} <= set(estado)


def test_el_estudio_es_un_origen_del_dictado():
    assert transcribir.origen_valido("estudio") == "estudio"
