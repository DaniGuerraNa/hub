"""Hace valer el organigrama dentro de cada Claude (C-0603, decisión 532).

Es un hook de Claude Code. Le dice a la sesión su equipo y su papel (`SessionStart`, `UserPromptSubmit`, `PostToolBatch`), y mira cada
mensaje a otra sesión antes de que salga (`PreToolUse` de `SendMessage`).

No decide nada: qué se le dice y con quién puede hablar ya viene hecho del hub
en `esquema.json` (`hub.mensajeria`). No importa el hub, para no frenar a nadie.

    python3 -I -S esquema.py <carpeta> [aplica]

- Sin `aplica`, observa: deja pasar todo y apunta lo que habría negado.
- Con `aplica`, 🔴 ante la duda niega: sin archivo, con un nombre que puede ser
  de dos o si esto mismo falla, el mensaje a otra sesión no sale. Con sus
  propios subagentes habla siempre.

De un mensaje se apunta quién, a quién y si pasó; el texto, nunca.
"""

import json
import os
import re
import sys
import time

#: Mensajes por hora entre dos sesiones, sumando los dos sentidos. Dos que se
#: contestan solas no paran nunca, y gastan de la semana del dueño.
POR_HORA = 12
#: Hasta cuándo se puede contestar a quien escribió.
CONTESTA_S = 86400
_COLA = 400_000


def leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def casa():
    return os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")


def arranque(pid):
    try:
        with open(f"/proc/{int(pid)}/stat", "rb") as f:
            return f.read().rsplit(b")", 1)[1].split()[19].decode()
    except (OSError, ValueError, IndexError, TypeError):
        return ""


def apuntar(carpeta, nota):
    linea = json.dumps({"t": round(time.time(), 2), **nota}, ensure_ascii=False, separators=(",", ":")) + "\n"
    fd = os.open(os.path.join(carpeta, "recados.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, linea.encode())
    finally:
        os.close(fd)


# ── A quién va ───────────────────────────────────────────────────────────────


def vivas():
    """Las sesiones abiertas de esta máquina, como las apunta Claude Code."""
    carpeta = os.path.join(casa(), "sessions")
    salida = []
    try:
        nombres = os.listdir(carpeta)
    except OSError:
        return salida
    for n in nombres:
        s = leer(os.path.join(carpeta, n)) if n.endswith(".json") else None
        if isinstance(s, dict) and s.get("sessionId") and arranque(s.get("pid")) == str(s.get("procStart") or arranque(s.get("pid")) or "?"):
            salida.append(s)
    return salida


def es_suyo(e, a, clase):
    """Un subagente propio, o el que lo lanzó. `clase` la pone Claude Code, no
    el modelo. Si se llama igual que otra sesión, Claude Code se lo da al
    subagente; pero sólo se cuenta con ello si está en marcha desde que se abrió
    esta sesión: de uno terminado, o cortado por un apagón, no se sabe si lo
    recuerda, y ahí cuenta la otra sesión."""
    if a == "main" or clase == "agent":
        return True
    yo = str(e.get("session_id") or "")
    carpeta = os.path.join(str(e.get("transcript_path") or "").removesuffix(".jsonl"), "subagents")
    try:
        fichas = [os.path.join(carpeta, n) for n in os.listdir(carpeta) if n.endswith(".meta.json")]
    except OSError:
        fichas = []
    if os.path.join(carpeta, f"agent-{a}.meta.json") in fichas:
        return True
    if destinos(a, yo):
        abierta = max((float(s.get("startedAt") or 0) / 1000 for s in vivas() if s["sessionId"] == yo), default=0)
        return any((f := leer(r) or {}).get("name") == a and not f.get("finished") and abierta and os.path.getmtime(r) >= abierta for r in fichas)
    return a == "team-lead" or any((leer(r) or {}).get("name") == a for r in fichas)


def destinos(a, yo):
    """Los ids de sesión a los que puede referirse, o [] si no es de aquí."""
    otras = [s for s in vivas() if s["sessionId"] != yo]
    if a.startswith("uds:"):
        return [s["sessionId"] for s in otras if s.get("messagingSocketPath") == a[4:]]
    # Tal cual, y si no, sin la referencia que pone la lista: «nombre [ref]».
    for x in (a, re.sub(r"\s*\[[^\]]*\]$", "", a)):
        ids = [s["sessionId"] for s in otras if x and x in (s.get("name"), s["sessionId"])]
        if ids:
            return ids
    return []


def ultimos(carpeta):
    """Los mensajes que sí salieron en el último día."""
    lineas = []
    for nombre in ("recados.antes", "recados.jsonl"):       # el primero, si acaba de girar
        try:
            with open(os.path.join(carpeta, nombre), "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - _COLA))
                lineas += f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
    salida = []
    for x in lineas:
        try:
            n = json.loads(x)
            if n["q"] == "recado" and (n["ok"] or n.get("o")) and time.time() - n["t"] < CONTESTA_S:
                salida.append(n)
        except (ValueError, KeyError, TypeError):
            continue
    return salida


def juicio(e, carpeta, yo):
    """`(destino o None, motivo)`: sin motivo, pasa."""
    a = str((e.get("tool_input") or {}).get("to") or "").strip()
    ids = destinos(a, yo)
    if not ids:
        return None, "esa sesión no está abierta en esta máquina"
    datos = leer(os.path.join(carpeta, "esquema.json"))
    if not isinstance(datos, dict) or not isinstance(datos.get("sesiones"), dict):
        return ids[0], "el hub no ha dejado dicho con quién puede hablar"
    mia, antes = datos["sesiones"].get(yo) or {}, ultimos(carpeta)
    if mia.get("veda") or any((datos["sesiones"].get(x) or {}).get("veda") for x in ids):
        return ids[0], "una de las dos es de un proyecto con «no tocar nunca»"
    for otra in ids:
        if otra in mia.get("habla", []):
            continue
        if otra in mia.get("contesta", []):
            if any(n["s"] == otra and n.get("a") == yo for n in antes):
                continue
            return otra, "a esa sesión sólo le puede contestar, y no le ha escrito"
        return otra, "su usuario no las ha conectado en el organigrama" if len(ids) == 1 else "hay varias sesiones con ese nombre y no puede hablar con todas"
    if sum(1 for n in antes if time.time() - n["t"] < 3600 and {n["s"], n.get("a")} == {yo, ids[0]}) >= POR_HORA:
        return ids[0], f"entre las dos ya van {POR_HORA} mensajes en una hora"
    return ids[0], ""


def mensaje(e, carpeta, aplica):
    entrada, yo = e.get("tool_input") or {}, str(e.get("session_id") or "")
    if es_suyo(e, str(entrada.get("to") or "").strip(), entrada.get("recipient_kind")):
        return None
    if not aplica and not os.path.exists(os.path.join(carpeta, "esquema.json")):
        return None
    otra, motivo = juicio(e, carpeta, yo)
    nota = {"q": "recado", "s": yo, "a": otra, "ok": not motivo}
    if motivo:
        nota["m"] = motivo
        if not aplica:
            nota["o"] = 1       # sólo mirando: salió igual
    apuntar(carpeta, nota)
    if not aplica:
        return None
    if motivo:
        return {"permissionDecision": "deny", "permissionDecisionReason":
                f"El hub no dejó salir este mensaje: {motivo}. Con quién se habla lo decide tu usuario en la pantalla Equipos del hub. "
                "No busques otro camino; si te hace falta, díselo."}
    # Ya lo decidió al conectarlas: no se le pregunta otra vez.
    return {"permissionDecision": "allow", "permissionDecisionReason": "Conectadas en el organigrama del hub."}


# ── Lo que se le dice ────────────────────────────────────────────────────────


def aviso(e, carpeta, de_cero):
    """Lo que cambió desde la última vez que se le dijo algo, o vacío."""
    yo = str(e.get("session_id") or "")
    if not re.fullmatch(r"[0-9a-f-]{36}", yo) or e.get("agent_id"):
        return ""
    datos = leer(os.path.join(carpeta, "esquema.json"))
    if not isinstance(datos, dict):
        return ""
    mia = (datos.get("sesiones") or {}).get(yo) or {}
    memoria = os.path.join(carpeta, "dicho", yo + ".json")
    antes = {} if de_cero else leer(memoria) or {}
    if not mia.get("dice") and not antes.get("v"):
        return ""
    ahora, partes = {"v": mia.get("v") if mia.get("dice") else None}, []
    if ahora["v"] != antes.get("v"):
        partes.append(mia.get("dice") or "Tu usuario quitó en su hub lo que había decidido para esta sesión: ni equipo ni papel.")
    if ahora != antes:
        os.makedirs(os.path.dirname(memoria), mode=0o700, exist_ok=True)
        tmp = f"{memoria}.{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ahora, f)
        os.replace(tmp, memoria)
    return "\n\n".join(partes)


def main():
    carpeta, aplica = sys.argv[1], sys.argv[2:] == ["aplica"]
    evento = None
    try:
        e = json.load(sys.stdin)
        evento, sale = e.get("hook_event_name"), None
        if evento == "PreToolUse":
            sale = mensaje(e, carpeta, aplica)
        else:
            if evento == "SessionStart" and e.get("source") == "clear":
                pid = os.environ.get("CLAUDE_PID") or ""
                if arranque(pid):
                    apuntar(carpeta, {"q": "clear", "s": e.get("session_id"), "p": f"{pid}:{arranque(pid)}"})
            # Al empezar y al resumir no queda nada de lo dicho: se repite entero.
            texto = aviso(e, carpeta, evento == "SessionStart")
            sale = {"additionalContext": texto} if texto else None
    except Exception:  # noqa: BLE001 — aquí se decide qué pasa si falla
        # Un mensaje que no se pudo mirar no sale (2 es «no» para Claude Code).
        # En lo demás, callar: no se estorba el trabajo de nadie.
        if aplica and evento not in ("SessionStart", "UserPromptSubmit", "PostToolBatch"):
            print("El hub no pudo mirar este mensaje, así que no salió.", file=sys.stderr)
            return 2
        return 0
    if sale:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": evento, **sale}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
