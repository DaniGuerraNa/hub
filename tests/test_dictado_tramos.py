"""El tramo en el que Whisper no se cree a sí mismo se vuelve a oír solo (C-0605).

El guion de verdad, con un modelo que contesta lo que se le diga: lo que se
prueba es qué se queda y qué se rehace, no Whisper."""

import importlib.util
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

GUION = Path(__file__).resolve().parent.parent / "scripts" / "transcribir-servidor.py"
PEDIDO = {"language": "es", "vad_filter": True, "initial_prompt": "tmux, Kiro."}


def trozo(texto, desde, hasta, temperatura=0.0, confianza=-0.3, compresion=1.4):
    return SimpleNamespace(text=texto, start=desde, end=hasta, temperature=temperatura,
                           avg_logprob=confianza, compression_ratio=compresion)


@pytest.fixture
def guion(monkeypatch):
    audio = ModuleType("faster_whisper.audio")
    audio.decode_audio = lambda ruta: [0.0] * (16000 * 60)
    monkeypatch.setitem(sys.modules, "faster_whisper", ModuleType("faster_whisper"))
    monkeypatch.setitem(sys.modules, "faster_whisper.audio", audio)
    espec = importlib.util.spec_from_file_location("transcribir_servidor", GUION)
    modulo = importlib.util.module_from_spec(espec)
    espec.loader.exec_module(modulo)
    return modulo


class Modelo:
    def __init__(self, *otra_vez):
        self.otra_vez, self.pedidos = list(otra_vez), []

    def transcribe(self, onda, **k):
        self.pedidos.append((len(onda) / 16000, k))
        return iter(self.otra_vez), None


def textos(trozos):
    return [t.text for t in trozos]


def test_un_dictado_sin_dudas_no_se_vuelve_a_oir(guion):
    m, bien = Modelo(), [trozo("Revisa el hub.", 0, 3), trozo("Y dime.", 3, 5, 0.2)]
    assert guion._sin_tramos_al_azar(m, "a.webm", bien, PEDIDO) == (bien, 0)
    assert m.pedidos == []


def test_el_final_al_azar_se_rehace_solo_ese_tramo_sin_contexto_y_con_el_glosario(guion):
    m = Modelo(trozo("Revisa el latido.", 0, 9))
    salida, n = guion._sin_tramos_al_azar(m, "a.webm", [
        trozo("Haz el commit.", 0, 50), trozo("pásame la Leiansiv", 50, 55, 1.0, -3.8), trozo("¿Colete?", 55, 60, 1.0, -3.8)], PEDIDO)
    assert textos(salida) == ["Haz el commit.", "Revisa el latido."] and n == 1
    [(segundos, k)] = m.pedidos
    assert segundos == 10 and k["condition_on_previous_text"] is False and max(k["temperature"]) <= 0.4
    assert k["initial_prompt"] == PEDIDO["initial_prompt"] and k["vad_filter"] is True


def test_un_tramo_dudoso_en_medio_conserva_lo_de_los_lados_en_su_orden(guion):
    m = Modelo(trozo("en medio", 0, 5))
    salida, _ = guion._sin_tramos_al_azar(m, "a.webm", [
        trozo("antes", 0, 10), trozo("no, no, no, no", 10, 20, compresion=9), trozo("después", 20, 30)], PEDIDO)
    assert textos(salida) == ["antes", "en medio", "después"] and m.pedidos[0][0] == 10


def test_lo_que_sigue_sin_ser_creible_se_quita(guion):
    m = Modelo(trozo("no, no, no, no", 0, 5, 0.4, compresion=9))
    salida, n = guion._sin_tramos_al_azar(m, "a.webm", [
        trozo("Eso es todo.", 0, 50), trozo("Escútil by", 50, 60, 1.0, -2.3)], PEDIDO)
    assert textos(salida) == ["Eso es todo."] and n == 1


def test_si_al_rehacerlo_no_sale_nada_se_queda_la_frase_en_la_que_confiaba(guion):
    dudosa = trozo("Crea un worktree nuevo para esto.", 50, 58, 0.8, -0.7)
    salida, _ = guion._sin_tramos_al_azar(Modelo(), "a.webm", [
        trozo("Hola.", 0, 50), dudosa, trozo("Gracias.", 58, 60, 0.8, -0.9)], PEDIDO)
    assert textos(salida) == ["Hola.", dudosa.text]
