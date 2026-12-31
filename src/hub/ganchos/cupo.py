"""Que ningún subagente arranque si no hay memoria para él (C-0611 y C-0616,
decisiones 535 y 539).

Es un hook de Claude Code. Al empezar le dice a la sesión cómo va esto: los que
necesite, mientras quepan en su memoria (`SessionStart`, `UserPromptSubmit`,
`PostToolBatch`). Y mira cada subagente antes de que salga (`PreToolUse` de
`Agent` y `Workflow`): si a la PC no le queda memoria, o la sesión ya se pasó de
su parte, no arranca. No hay un número: el dueño lo quitó, porque tres tareas
pequeñas no pesan nada. El primero de una sesión arranca siempre (547): una cuenta
mala no puede dejar a nadie sin trabajar.

Cuántos hay vivos lo cuenta de las fichas que Claude Code deja de cada uno, para
que se vea; el hub importa esto y así todos cuentan igual.

No importa el hub: lee `cupo.json` (`hub.cupo`) y `ram.json` (`hub.vigilancia`).
Ante cualquier fallo, deja pasar y calla.

    python3 -I -S cupo.py <carpeta>
"""

import fcntl
import glob
import json
import os
import re
import sys
import time

#: Uno que lleva esto sin escribir se cortó sin despedirse. Medido: los que
#: acaban, los que se paran y los que se reanudan sí lo dejan dicho.
QUIETO_S = 900
#: Lo que dice `ram.json` vale si el hub lo miró hace menos: parado, no frena a nadie.
VALE_S = 120
#: El primero tarda un momento en dejar su ficha: hasta entonces cuenta como vivo,
#: o una tanda pedida de golpe pasaría entera por ser «el primero».
NACE_S = 15
_COLA = 65_536


def leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def casa():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


# ── Los que hay en marcha ────────────────────────────────────────────────────


def fichas(carpeta):
    """Los `agent-*.jsonl` de una sesión, también los de sus workflows."""
    return glob.glob(os.path.join(glob.escape(carpeta), "agent-*.jsonl")) + glob.glob(os.path.join(glob.escape(carpeta), "workflows", "*", "agent-*.jsonl"))


def _se_despidio(jsonl):
    """Su última línea es la respuesta final, o que lo pararon."""
    try:
        with open(jsonl, "rb") as f:
            f.seek(max(0, os.path.getsize(jsonl) - _COLA))
            m = json.loads(f.read().splitlines()[-1]).get("message") or {}
    except (OSError, ValueError, IndexError, AttributeError):
        return False
    partes = m.get("content") if isinstance(m.get("content"), list) else [{"type": "text", "text": m.get("content")}]
    if m.get("role") == "user":
        return any(isinstance(b, dict) and str(b.get("text") or "").startswith("[Request interrupted") for b in partes)
    return m.get("stop_reason") in ("end_turn", "stop_sequence") and not any(isinstance(b, dict) and b.get("type") == "tool_use" for b in partes)


def vivo(jsonl, ahora=None):
    """Si ese subagente está trabajando. Al acabar, su ficha dice `finished`, y
    al reanudarlo deja de decirlo; los de un workflow no lo dicen nunca."""
    try:
        if (ahora or time.time()) - os.path.getmtime(jsonl) > QUIETO_S:
            return False
    except OSError:
        return False
    return not (leer(jsonl[:-6] + ".meta.json") or {}).get("finished") and not _se_despidio(jsonl)


def _arranque(pid):
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as f:
            return f.read().rsplit(b")", 1)[1].split()[19].decode()
    except (OSError, ValueError, IndexError, TypeError):
        return ""


def abiertas():
    """`{sesión: desde cuándo}` de los Claude abiertos en esta máquina."""
    salida = {}
    for ruta in glob.glob(os.path.join(glob.escape(casa()), "sessions", "*.json")):
        s = leer(ruta)
        if isinstance(s, dict) and s.get("sessionId") and str(s.get("procStart") or "") == _arranque(s.get("pid")) != "":
            salida[str(s["sessionId"])] = float(s.get("startedAt") or 0) / 1000
    return salida


def en_marcha(sesion, desde=0):
    """Los `toolUseId` de sus subagentes vivos (o su archivo, si no lo dicen). Lo
    de antes de `desde` murió con el proceso anterior."""
    salida = set()
    for carpeta in glob.glob(os.path.join(glob.escape(casa()), "projects", "*", glob.escape(sesion), "subagents")):
        for jsonl in fichas(carpeta):
            if vivo(jsonl) and os.path.getmtime(jsonl) >= desde:
                salida.add((leer(jsonl[:-6] + ".meta.json") or {}).get("toolUseId") or jsonl)
    return salida


def hace_falta_mb(total):
    """Con menos libre que esto en Linux no arranca otro: 1,5 GB o el 10 %, y en
    una máquina de menos de 7,5 GB, el 20 % (547): si no, en una de 2 no cabía ninguno."""
    return max(min(1500, total // 5), total // 10)


def libre_mb(pc=None):
    """`(memoria libre, la que hace falta)`, en MB. Con `pc` —lo que Windows
    tenía libre o dado a Linux, cuánta hay y cuándo se midió—, la más justa de las dos."""
    m = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as f:
            for linea in f:
                m[linea.split(":")[0]] = int(linea.split()[1]) // 1024
        pares = [(m["MemAvailable"], hace_falta_mb(m["MemTotal"]))]
        if pc and 0 <= time.time() - pc["medido"] <= 180:
            pares.append((pc["suma_mb"] - (m["MemTotal"] - m["MemAvailable"]), min(3000, pc.get("total_mb", 15000) // 5)))
        return min(pares, key=lambda p: p[0] - p[1])
    except (OSError, ValueError, KeyError, IndexError):
        return 1, 0


# ── Si cabe otro ─────────────────────────────────────────────────────────────


def no_cabe(datos, carpeta, sesion):
    """Por qué no cabe otro subagente, o vacío."""
    libre, falta = libre_mb(datos.get("pc"))
    if libre < falta:
        return f"a la PC le queda poca memoria ({max(0, libre) / 1024:.1f} GB)".replace(".", ",")
    ruta = os.path.join(carpeta, "ram.json")
    try:
        vale = time.time() - os.stat(ruta).st_mtime < VALE_S
    except OSError:
        return ""
    mia = ((leer(ruta) or {}).get("sesiones") or {}).get(sesion) or {}
    return str(mia.get("frena") or "") if vale else ""


def es_el_primero(sesion, carpeta, apunta=False):
    """Si esa sesión no tiene ninguno en marcha ni a punto de nacer. `apunta` se queda
    el sitio, y de los que preguntan a la vez sólo uno."""
    if en_marcha(sesion, abiertas().get(sesion, 0)):
        return False
    marca = os.path.join(carpeta, "dicho", f"primero-{sesion}")
    if not apunta:
        try:
            return not 0 <= time.time() - os.stat(marca).st_mtime < NACE_S
        except OSError:
            return True
    os.makedirs(os.path.dirname(marca), mode=0o700, exist_ok=True)
    try:
        os.close(os.open(marca, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        return True
    except FileExistsError:
        pass
    # Caducada, la renueva uno solo: borrarla y volver a crearla dejaría un hueco en
    # el que otro borra la recién hecha.
    with open(marca, "r+", encoding="utf-8") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        if 0 <= time.time() - os.fstat(f.fileno()).st_mtime < NACE_S:
            return False
        os.utime(f.fileno())
        return True


def mirar(e, carpeta, datos):
    """Antes de lanzar uno: nada, o por qué no cabe. Un workflow lanza muchos de
    una vez, así que no cuenta como «el primero»."""
    sesion = str(e.get("session_id") or "")
    motivo = no_cabe(datos, carpeta, sesion)
    if not motivo or (e.get("tool_name") == "Agent" and not e.get("agent_id") and es_el_primero(sesion, carpeta, apunta=True)):
        return None         # sin «allow»: eso se saltaría los permisos de su usuario
    sigue = "Haz tú esta parte." if e.get("agent_id") else \
        f"No lo reintentes en bucle: cierra lo que no uses o sigue tú con otra parte, y al acabar cada paso mira si ya cabe con `{datos['orden']}`."
    return {"permissionDecision": "deny", "permissionDecisionReason": f"No cabe otro subagente: {motivo}. {sigue}"}


# ── Lo que se le dice ────────────────────────────────────────────────────────

#: Al cambiar lo que se explica, sube: las que ya estaban abiertas lo oyen.
REGLA = 2


def explica(datos):
    return ("Subagentes: no hay un número máximo; el límite es tu memoria, que cuenta lo que ellos abran. Lanza los que necesites: los de leer, buscar o escribir casi no pesan y pueden ir juntos; "
            f"los que corren pruebas, servidores o navegadores, de pocos en pocos. Antes de una tanda pesada, mira cómo vas: `{datos['orden']}`. "
            "Si no queda memoria, el hub de tu usuario no deja arrancar el siguiente y te dice por qué: no es un fallo.")


def aviso(e, carpeta, datos):
    if e.get("agent_id"):
        return ""
    memoria = os.path.join(carpeta, "dicho", "cupo-" + str(e.get("session_id") or "") + ".json")
    antes = None if e.get("hook_event_name") == "SessionStart" else leer(memoria)
    if isinstance(antes, dict) and antes.get("regla") == REGLA:
        return ""
    os.makedirs(os.path.dirname(memoria), mode=0o700, exist_ok=True)
    tmp = f"{memoria}.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"regla": REGLA}, f)
    os.replace(tmp, memoria)
    return explica(datos)


def main():
    try:
        e, carpeta = json.load(sys.stdin), sys.argv[1]
        datos = leer(os.path.join(carpeta, "cupo.json"))
        hub = os.path.realpath(os.path.dirname(os.path.abspath(carpeta)))
        donde = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or e.get("cwd") or "/")
        # Ni los agentes que lanza el hub ni un `claude -p`.
        if not isinstance(datos, dict) or not re.fullmatch(r"[0-9a-f-]{36}", str(e.get("session_id") or "")) \
                or os.path.commonpath([hub, donde]) == hub or (os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "cli").startswith("sdk"):
            return 0
        evento = e.get("hook_event_name")
        if evento == "PreToolUse":
            sale = mirar(e, carpeta, datos)
        else:
            texto = aviso(e, carpeta, datos)
            sale = {"additionalContext": texto} if texto else None
        if sale:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": evento, **sale}}, ensure_ascii=False))
    except Exception:  # noqa: BLE001 — si falla, no estorba el trabajo de nadie
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
