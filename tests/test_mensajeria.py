"""Los agentes que lanza el hub no se mandan mensajes con otras sesiones (C-0603)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from hub import constructor, encargos, entrevistador, implementador, mensajeria, orquestador

RAIZ = Path(__file__).resolve().parents[1]


def _ajustes(carpeta: Path) -> dict:
    return json.loads((carpeta / ".claude" / "settings.json").read_text(encoding="utf-8"))


def _cerrado(ajustes: dict) -> bool:
    return ({"SendMessage", "ListAgents"} <= set(ajustes["permissions"]["deny"])
            and ajustes["crossSessionInbound"] == "refuse")


@pytest.mark.parametrize("modulo", [entrevistador, constructor, implementador])
def test_un_agente_de_encargos_ni_escribe_ni_recibe_de_otra_sesion(modulo, tmp_path, monkeypatch):
    """Habla con una persona de fuera: un mensaje suyo a una sesión del dueño
    sería una entrada que nadie enmarcó (regla dura 22)."""
    monkeypatch.setenv("HOME", str(tmp_path))
    carpeta = encargos.carpeta("encargo-1")
    modulo.acotar(carpeta)
    assert _cerrado(_ajustes(carpeta))


def test_el_orquestador_no_se_salta_su_alcance_con_un_mensaje():
    """Lo que puede pedir lo comprueba `./orq` (254); por mensaje no lo miraba nadie."""
    assert _cerrado(_ajustes(orquestador.preparar()))


def test_el_asistente_tampoco():
    assert _cerrado(json.loads((RAIZ / "semillas/asistente/.claude/settings.json").read_text(encoding="utf-8")))


def test_cerrar_conserva_lo_que_ya_habia_y_no_repite():
    antes = {"statusLine": {"type": "command"}, "permissions": {"allow": ["Read"], "deny": ["Edit", "SendMessage"]}}
    despues = mensajeria.cerrar(antes)
    assert despues["statusLine"] == antes["statusLine"] and despues["permissions"]["allow"] == ["Read"]
    assert despues["permissions"]["deny"] == ["Edit", "SendMessage", "ListAgents"]
    assert antes["permissions"]["deny"] == ["Edit", "SendMessage"], "no toca los del que llama"
