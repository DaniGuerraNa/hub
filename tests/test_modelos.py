"""Que nada que arranque el hub elija modelo por su cuenta.

El fallo que trajo esto: `agentes.comando()` construía `claude` a secas, así que
la ventana heredaba el `"model"` de `~/.claude/settings.json` —un ajuste del
usuario, para SUS ventanas—. Con `"model": "fable"` ahí, medido el 2026-09-03,
`claude -p` respondía `claude-fable-5-1`, y el agente que iba a sembrar la capa
base murió antes de empezar: «There's an issue with the selected model (fable)».

Dos formas de comprobarlo, y hacen falta las dos:
- **De comportamiento**: los comandos que el hub construye llevan `--model`.
- **De lint**: ningún archivo de `src/` arranca `claude` sin pasar por
  `modelos.bandera()`. Sin esto, el siguiente sitio que lance un agente vuelve a
  nacer sin modelo y nadie se entera hasta que falla en una ventana que nadie
  mira.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from hub import agentes, asistente, modelos

RAIZ = Path(__file__).resolve().parents[1]
SRC = RAIZ / "src" / "hub"

# Los alias son la trampa: `fable`, `sonnet` u `opus` resuelven a lo que toque
# ese día. El fallo lo dio un alias, y la decisión 91 ya lo había dicho.
ALIAS = {"fable", "sonnet", "opus", "haiku"}


def test_el_techo_es_sonnet_salvo_el_orquestador() -> None:
    """Decisión suya: *«nada del hub debería usar más de sonnet»* — y su
    excepción del 2026-09-22 (decisión 257): el orquestador y las sesiones que
    abre van en Opus. Lo mecánico sigue en Sonnet."""
    for mecanico in (modelos.AGENTE, modelos.ASISTENTE):
        assert mecanico in modelos.PERMITIDOS
        assert "opus" not in mecanico and "fable" not in mecanico
    excepciones = {modelos.ORQUESTADOR, modelos.SESION_ORQUESTADA}
    por_encima = {m for m in modelos.PERMITIDOS if "opus" in m or "fable" in m}
    assert por_encima <= excepciones, f"por encima del techo acordado: {por_encima - excepciones}"


def test_ningun_modelo_es_un_alias() -> None:
    for modelo in {modelos.AGENTE, modelos.ASISTENTE, modelos.ORQUESTADOR} | set(modelos.PERMITIDOS):
        assert modelo not in ALIAS, (
            f"«{modelo}» es un alias y resuelve a lo que toque ese día;"
            " va el id exacto (decisión 91)"
        )


def test_un_modelo_fuera_de_la_politica_no_arranca() -> None:
    """Da igual que llegue cableado o por parámetro: muere en el mismo sitio."""
    with pytest.raises(ValueError, match="fable"):
        modelos.bandera("claude-fable-5-1")


def test_el_agente_lanzado_por_el_hub_lleva_su_modelo() -> None:
    for sin_preguntar in (False, True):
        comando = agentes.comando("haz algo", sin_preguntar=sin_preguntar)
        assert f"--model {modelos.AGENTE}" in comando, comando
        # Y va antes del prompt, que es el argumento posicional: un `--model`
        # detrás del prompt sería una palabra más del prompt.
        assert comando.index("--model") < comando.index("haz algo")


def test_el_asistente_lleva_su_modelo() -> None:
    assert f"--model {modelos.ASISTENTE}" in asistente.comando_de_arranque()


def test_el_asistente_no_duplica_la_politica() -> None:
    """Un techo escrito en dos sitios se separa solo."""
    assert asistente.MODELO is modelos.ASISTENTE


def test_nadie_en_src_arranca_claude_sin_modelo() -> None:
    """El lint: `claude` como comando, en un literal, sin `--model` al lado."""
    # `claude` al principio de un literal de shell, o justo tras `env …`. No
    # busca la palabra suelta: `.claude/` y `pane_current_command == "claude"`
    # aparecen por todo el módulo y no arrancan nada.
    arranque = re.compile(r"""["'](?:env [^"']*)?claude(?: |["'])""")
    sospechosos: list[str] = []
    for archivo in sorted(SRC.rglob("*.py")):
        # La puerta misma (decisión 340): es donde se decide el `--model`.
        if archivo == SRC / "modelos.py":
            continue
        lineas = archivo.read_text(encoding="utf-8").splitlines()
        for n, linea in enumerate(lineas, 1):
            if not arranque.search(linea):
                continue
            if "--model" in linea or "modelos.bandera" in linea:
                continue
            # `panel["comando"] == "claude"` mira lo que ya corre; no arranca nada.
            if "==" in linea:
                continue
            # Un `tui.Agente(...)` declara qué agente RECONOCER en un panel que
            # ya existe. Misma categoría que el `==` de arriba: el descriptor no
            # tiene ningún campo con el que se pueda lanzar nada.
            if "Agente(" in linea:
                continue
            # Buscar dónde está (`maquina.encontrar`) no lo arranca: lo que se
            # lanza luego es `claude --version`, para el texto de una incidencia
            # (C-0468), y ahí no hay modelo que decir.
            if "maquina.encontrar(" in linea:
                continue
            # El modo «claude» del Puente KVM —quién tiene el teclado del Mac—
            # es una clave de `puente.CONTROLES` (decisión 438): nombra un
            # estado que lee, no arranca nada. Sólo ese archivo y esa forma.
            if archivo == SRC / "puente.py" and re.match(r"""\s*["']claude["']\s*:""", linea):
                continue
            # Si el profesor del laboratorio de arquitecturas tiene `claude`
            # es una clave de su salud (decisión 492): la lee, no arranca nada.
            # Sólo ese archivo y esa forma.
            if archivo == SRC / "arquitecturas.py" and re.search(r"""valor(\.get\(|\[)["']claude["']""", linea):
                continue
            # La excepción declarada, en el renglón o justo encima —que es donde
            # cae un comentario—. Es lo que la separa de un descuido: se ve con
            # un `grep -rn "modelo: hereda" src/`, y es una lista corta.
            if "modelo: hereda" in linea or "modelo: hereda" in lineas[n - 2]:
                continue
            sospechosos.append(f"{archivo.relative_to(RAIZ)}:{n}: {linea.strip()}")
    assert not sospechosos, (
        "Esto arranca `claude` sin decir con qué modelo, así que hereda el"
        " `\"model\"` de ~/.claude/settings.json:\n  "
        + "\n  ".join(sospechosos)
        + "\n\nUsa `modelos.bandera(modelos.AGENTE)`. Si de verdad tiene que"
        " heredarlo —una ventana de trabajo suya, no un agente del hub—, dilo"
        " en el mismo renglón con un comentario y añádelo aquí."
    )


@pytest.mark.parametrize("modelo, esfuerzo, permisos", [
    ("opus", "high", "plan"), ("sonnet", "", ""), (modelos.HEREDA, "max", "bypassPermissions"),
    (modelos.HEREDA, "", ""),
])
def test_leer_la_linea_de_claude_devuelve_lo_que_linea_claude_escribio(modelo, esfuerzo, permisos):
    """La ida y la vuelta en el mismo módulo (C-0093): `orquestador.ficha`
    interpretaba a mano la línea que arma `linea_claude`, y sus tests la
    sustituían siempre, así que un cambio de formato en un lado no lo veía el
    otro. El prompt va al final y no se lee como banderas."""
    import shlex
    linea = modelos.linea_claude(modelo, esfuerzo=esfuerzo, permisos=permisos, prompt="haz algo --model x")
    leido = modelos.leer_linea(shlex.split(linea.comando))
    assert leido == {"modelo": modelo and modelos.resolver(modelo), "esfuerzo": esfuerzo or None,
                     "permisos": permisos or None}


def test_leer_la_linea_entiende_lo_que_escribe_una_persona():
    """Una sesión del dueño puede venir con `--model=…` o con el atajo de
    saltarse los permisos: también hay que leerla."""
    assert modelos.leer_linea(["claude", "--model=claude-sonnet-5", "--effort=low",
                               "--dangerously-skip-permissions"]) == {
        "modelo": "claude-sonnet-5", "esfuerzo": "low", "permisos": "bypassPermissions"}


def test_fable_solo_se_lanza_si_el_dueno_lo_pide_y_nunca_en_una_terminal() -> None:
    """Decisión 405: `A_PETICION` va aparte del techo. En `PERMITIDOS` lo
    heredarían el orquestador y `modelos.yml`; sólo `resolver(…, a_peticion=True)`
    lo deja pasar, y `bandera`/`linea_claude` nunca."""
    assert not modelos.A_PETICION & modelos.PERMITIDOS
    assert modelos.resolver("fable", a_peticion=True) == "claude-fable-5-2"
    for sin_pedir in ("fable", "claude-fable-5-2"):
        with pytest.raises(ValueError, match="sólo si el dueño lo pide"):
            modelos.resolver(sin_pedir)
    with pytest.raises(ValueError):
        modelos.linea_claude("fable")
    # Lo de siempre no cambia por pedirlo.
    assert modelos.resolver("opus", a_peticion=True) == modelos.resolver("opus") == "claude-opus-5-5"
    with pytest.raises(ValueError):
        modelos.resolver("claude-fable-5-1", a_peticion=True)


def test_cada_alias_dice_para_que_sirve_y_se_lee_como_lo_diria_una_persona() -> None:
    assert set(modelos.PARA_QUE) == set(modelos.ALIAS)
    assert [modelos.legible(modelos.ALIAS[a]) for a in ("haiku", "sonnet", "opus", "fable")] == [
        "Haiku 4.5", "Sonnet 5", "Opus 5.5", "Fable 5.2"]
    assert modelos.alias_de("claude-fable-5-2") == "fable" and modelos.alias_de("otro") == ""
