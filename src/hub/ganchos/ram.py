"""Que cada Claude sepa cuánta memoria tiene y por qué se le cerró algo (C-0612,
decisión 536).

Es un hook de Claude Code (`SessionStart`, `UserPromptSubmit`, `PostToolBatch`).
Al empezar dice cuánta tiene y qué pasa si se excede; después, un aviso al
acercarse, y si el hub le cerró algo, qué fue y por qué. Lo del cierre se le dice
también al subagente que esté trabajando: puede ser suyo.

No mide ni cierra nada: lo que dice viene escrito en `ram.json` (`hub.vigilancia`).
No importa el hub. Ante cualquier fallo, calla.

    python3 -I -S ram.py <carpeta>
"""

import json
import os
import re
import sys
from datetime import datetime, timezone

#: A un subagente que no ha oído nada aún sólo le interesa lo que acaba de pasar.
RECIENTE_S = 120


def leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


JUGANDO = ("Tu usuario está jugando en esta PC y le dejas sitio: no abras nada en Windows (juegos, servidores, compilaciones) hasta que se te diga que acabó, "
           "y cierra lo que tengas tú abierto ahí si puedes repetirlo. En Linux sigue, con menos hilos: pruebas pesadas, de una en una.")


def aviso(e, carpeta, datos):
    yo, agente, evento = str(e["session_id"]), str(e.get("agent_id") or ""), e.get("hook_event_name")
    if agente and not re.fullmatch(r"\w+", agente):
        return ""
    mia = (datos.get("sesiones") or {}).get(yo) or {}
    ahora = {"frase": mia.get("frase") or datos.get("frase") or "", "mb": mia.get("mb") or datos.get("mb") or 0, "nivel": mia.get("nivel", 0)}
    cierres = mia.get("cierres") or []
    memoria = os.path.join(carpeta, "dicho", f"ram-{yo}{'-' + agente if agente else ''}.json")
    antes = None if evento == "SessionStart" else leer(memoria)
    nuevo, antes = not isinstance(antes, dict), antes if isinstance(antes, dict) else {}
    partes = []
    if not agente:
        if ahora["frase"] != antes.get("frase", ""):
            partes.append(ahora["frase"] or "El hub de tu usuario ya no vigila tu memoria.")
        # A mitad de un turno, sólo si le toca bastante menos.
        cambia = ahora["mb"] != antes.get("mb") if evento != "PostToolBatch" or nuevo else ahora["mb"] < 0.8 * antes.get("mb", 0)
        if cambia and ahora["frase"]:
            partes.append(mia.get("parte") or datos.get("parte") or "")
        elif not cambia:
            ahora["mb"] = antes.get("mb", ahora["mb"])
    # Lo que una sesión abre en Windows no lo limita su grupo: sólo ella puede no
    # abrirlo (C-0625). Se dice también a mitad de un turno, y a los subagentes.
    ahora["jugando"] = bool(datos.get("jugando"))
    if ahora["jugando"] != antes.get("jugando", False):
        partes.append(JUGANDO if ahora["jugando"] else "Tu usuario ya terminó de jugar: puedes volver a usar Windows y lo pesado.")
    for c in cierres:
        hace = (datetime.now(timezone.utc) - datetime.fromisoformat(c["cuando"])).total_seconds()
        if c["id"] > antes.get("cierre", 0) and (not nuevo or hace < RECIENTE_S):
            partes.append(c["dice"])
    if ahora["nivel"] > antes.get("nivel", 0):
        partes.append(mia.get("aviso") or "")
    ahora["cierre"] = max([antes.get("cierre", 0), *(c["id"] for c in cierres)])
    if ahora != antes and (partes or not agente or antes):
        os.makedirs(os.path.dirname(memoria), mode=0o700, exist_ok=True)
        tmp = f"{memoria}.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ahora, f, ensure_ascii=False)
        os.replace(tmp, memoria)
    return "\n".join(p for p in partes if p)


def main():
    try:
        e, carpeta = json.load(sys.stdin), sys.argv[1]
        datos = leer(os.path.join(carpeta, "ram.json"))
        hub = os.path.realpath(os.path.dirname(os.path.abspath(carpeta)))
        donde = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or e.get("cwd") or "/")
        # Ni los agentes que lanza el hub ni un `claude -p`.
        if not isinstance(datos, dict) or not re.fullmatch(r"[0-9a-f-]{36}", str(e.get("session_id") or "")) \
                or os.path.commonpath([hub, donde]) == hub or (os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "cli").startswith("sdk"):
            return 0
        texto = aviso(e, carpeta, datos)
        if texto:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": e["hook_event_name"], "additionalContext": texto}}, ensure_ascii=False))
    except Exception:  # noqa: BLE001 — es una ayuda: si falla, no estorba el trabajo de nadie
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
