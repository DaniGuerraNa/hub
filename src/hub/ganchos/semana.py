"""Que cada Claude sepa cuánto le queda de la semana (C-0607, decisión 533).

Es un hook de Claude Code (`SessionStart`, `UserPromptSubmit`, `PostToolBatch`).
Al empezar le dice lo gastado, sus límites y su margen, para que planee con eso;
después, una línea cuando la cifra cambia; y al acercarse a un límite, llegar o
pasarlo, qué hacer. No frena nada y no gasta más que lo que dice.

Y como viene encendido, le pone también el nombre que su usuario le dio en el hub
(C-0613, decisión 534), de `nombres.json`.

No importa el hub: lee `semana.json` (`hub.semana`) y lo último que apuntó la
barra de estado. Ante cualquier fallo, calla.

    python3 -I -S semana.py <carpeta>
"""

import json
import os
import re
import sys
import time

#: A cuántos puntos de un límite se avisa.
CERCA = 5
#: El 100 % no es un freno, es el fin de la semana: quien lo pone quiere usarla
#: entera. Avisar cinco antes lo convertía en un 95 % (C-0622).
TOPE = 100
ANIMA = 90
MISMA_S = 3600
DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


def leer(ruta):
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def reinicio(datos):
    """Cuándo usó su usuario un reinicio gratis esta semana, o None."""
    try:
        return datos["uso"].get("reinicio") if datos["uso"]["resets_at"] > time.time() else None
    except (AttributeError, KeyError, TypeError):
        return None


def uso(datos):
    """La mayor cifra vista de esta semana: una sesión parada escribe la suya, vieja."""
    casa = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
    vistas = []
    # Tras un reinicio gratis (C-0622) las cifras viejas son de la misma semana:
    # sólo el hub sabe distinguirlas.
    solo_hub = bool(reinicio(datos))
    for d, claves in ((datos, ("uso",)), (leer(os.path.join(casa, "ultimo-uso.json")), ("rate_limits", "seven_day")))[:1 if solo_hub else 2]:
        try:
            for c in claves:
                d = d[c]
            if d["resets_at"] > time.time():
                vistas.append((float(d["used_percentage"]), float(d["resets_at"])))
        except (KeyError, TypeError, ValueError):
            continue
    if not vistas:
        return None
    fin = max(f for _, f in vistas)
    return round(max(u for u, f in vistas if fin - f < MISMA_S)), fin


def puntos(n):
    return f"{n} punto" + ("" if n == 1 else "s")


def nivel(va, blando, duro):
    """`(cuál, qué se le dice)`: sólo lo más grave, que con 60 y 65 coinciden."""
    if duro is not None and va > duro:
        return 5, f"Ya pasaste tu límite duro ({duro} %). No sigas: detén a tus subagentes, guarda lo que tengas, dile a tu usuario qué quedó y para, salvo que él te haya dicho que sigas."
    if duro is not None and va == duro:
        return 4, f"Llegaste a tu límite duro ({duro} %). Detén a tus subagentes, guarda lo que tengas, dile a tu usuario qué falta y para, salvo que él te haya dicho que sigas."
    paso = f"Ya pasaste el blando ({blando} %) y te" if blando is not None and va >= blando else "Te"
    if duro is not None and duro < TOPE and duro - va <= CERCA:
        return 3, f"{paso} faltan {puntos(duro - va)} para tu límite duro ({duro} %). Termina lo que tienes a medias, guarda y no empieces nada."
    if blando is not None and va >= blando:
        return 2, f"Llegaste a tu límite blando ({blando} %). Baja el ritmo: acaba lo empezado y sólo lo que haga falta."
    if blando is not None and blando < TOPE and blando - va <= CERCA:
        return 1, f"Te faltan {puntos(blando - va)} para tu límite blando ({blando} %). Lo importante, primero; no abras nada grande."
    if va >= ANIMA and {blando, duro} & {TOPE}:
        return 1, (f"Tu límite es el {TOPE} %: tu usuario quiere usar la semana entera, así que no frenes antes, aunque una nota tuya diga otra cosa. "
                   "Sigue y empieza lo que toque. Guarda seguido, por si se corta.")
    return 0, ""


def es_del_usuario(e, carpeta):
    """Ni un subagente, ni los agentes que lanza el hub, ni un `claude -p`."""
    if not re.fullmatch(r"[0-9a-f-]{36}", str(e.get("session_id") or "")) or e.get("agent_id"):
        return False
    hub = os.path.realpath(os.path.dirname(os.path.abspath(carpeta)))
    donde = os.path.realpath(os.environ.get("CLAUDE_PROJECT_DIR") or e.get("cwd") or "/")
    return os.path.commonpath([hub, donde]) != hub and not (os.environ.get("CLAUDE_CODE_ENTRYPOINT") or "cli").startswith("sdk")


def guardar(ruta, que):
    os.makedirs(os.path.dirname(ruta), mode=0o700, exist_ok=True)
    tmp = f"{ruta}.{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(que, f)
    os.replace(tmp, ruta)


def titulo(e, carpeta):
    """El nombre que su usuario le puso en el hub, para que Claude Code lo use:
    es con el que otra sesión le escribe. Una vez por nombre, y así no pisa el
    que él ponga después con `/rename`."""
    if e.get("hook_event_name") != "UserPromptSubmit":      # al abrirse no lo toma (medido)
        return ""
    nombre = ((leer(os.path.join(carpeta, "nombres.json")) or {}).get("sesiones") or {}).get(e["session_id"]) or ""
    memoria = os.path.join(carpeta, "dicho", "nombre-" + e["session_id"] + ".json")
    if not nombre or (leer(memoria) or {}).get("n") == nombre:
        return ""
    guardar(memoria, {"n": nombre})
    return nombre


def cuando(fin):
    t = time.localtime(fin)
    return f"el {DIAS[t.tm_wday]} {t.tm_mday} a las {t.tm_hour}:{t.tm_min:02d}"


def paro(yo, datos, carpeta):
    """`(qué se le dice, si ya está parada)`. Va por la hora y no por la cifra: la
    de la semana nueva no llega hasta que alguna conteste."""
    fin = datos.get("parar")
    memoria = os.path.join(carpeta, "dicho", "paro-" + yo + ".json")
    antes = leer(memoria) or {}
    ya = bool(fin and time.time() >= fin)
    ahora = {"fin": fin, "ya": ya}
    if ahora == {"fin": antes.get("fin"), "ya": antes.get("ya", False)}:
        return "", ya
    guardar(memoria, ahora)
    if ya:
        return (f"Tu usuario pidió que todas sus sesiones se paren al reiniciarse la semana, {cuando(fin)}, y ya pasó. Detén a tus subagentes y lo que tengas de fondo, "
                "guarda, dile qué quedó hecho y qué falta, y no sigas hasta que él te lo diga."), True
    if fin:
        return f"Tu usuario quiere que pares cuando se reinicie la semana, {cuando(fin)}: planea para tenerlo todo guardado a esa hora.", False
    return ("" if antes.get("ya") else "Tu usuario ya no pide que pares al reiniciarse la semana."), False


def aviso(e, carpeta):
    yo, evento = str(e["session_id"]), e.get("hook_event_name")
    datos = leer(os.path.join(carpeta, "semana.json"))
    dice, parada = paro(yo, datos, carpeta) if isinstance(datos, dict) else ("", False)
    return " ".join(x for x in ("" if parada else gasto(yo, evento, datos, carpeta), dice) if x)


def gasto(yo, evento, datos, carpeta):
    hay = uso(datos)
    if not isinstance(datos, dict) or not hay:
        return ""
    va, fin = hay
    blando, duro = (datos.get("sesiones") or {}).get(yo) or datos.get("general") or (None, None)
    memoria = os.path.join(carpeta, "dicho", "semana-" + yo + ".json")
    antes = None if evento == "SessionStart" else leer(memoria)
    if isinstance(antes, dict) and fin - antes.get("fin", 0) >= MISMA_S:
        antes = None        # empezó otra semana: se le cuenta entera
    if isinstance(antes, dict) and antes.get("rei") != reinicio(datos):
        antes = None        # o la reinició él antes de tiempo
    if isinstance(antes, dict):
        va = max(va, antes.get("va", 0))      # lo que ya se le dijo no baja aunque el archivo lo haga
    n, dice = nivel(va, blando, duro)
    ahora = {"va": va, "n": n, "lim": [blando, duro], "fin": fin, "rei": reinicio(datos)}
    limites = ", ".join(f"{k} {v} %" for k, v in (("blando", blando), ("duro", duro)) if v is not None)
    partes = []
    if not isinstance(antes, dict):
        partes.append(f"Semana de Claude: {va} % gastado; se reinicia {cuando(fin)}. "
                      + (f"Límites que tu usuario puso en su hub: {limites}." if limites else "En el hub de tu usuario no hay límite puesto para ti."))
        margen = [f"{puntos(v - va)} hasta el {k}" for k, v in (("blando", blando), ("duro", duro)) if v is not None and v > va]
        if margen:
            partes.append(f"Te quedan {' y '.join(margen)}: planea con eso, lo más importante primero.")
        partes.append(f"Míralo al cerrar cada fase, sin que te lo pidan: `{datos['orden']}`. Si tu usuario te dijo ya un límite en este chat, o te dice otro (soft/blando, hard/duro), manda ése: "
                      f"apúntalo con `{datos['orden']} poner --blando N --duro N`. Usa esta cifra: otras pueden ser viejas.")
    elif [blando, duro] != antes.get("lim"):
        partes.append(f"Tus límites de la semana cambiaron: {limites or 'ya no tienes'}. Va {va} %.")
    elif va != antes.get("va") and limites and (evento == "UserPromptSubmit" or n > antes.get("n", 0)):
        partes.append(f"Semana de Claude: {va} % ({limites}).")
    if dice and (n > (antes or {}).get("n", 0) or (antes or {}).get("lim") != [blando, duro]):
        partes.append(dice)
    # Lo que cambió y no se dijo se queda pendiente para el próximo mensaje.
    if partes:
        guardar(memoria, ahora)
    return " ".join(partes)


def tras_clear(e, carpeta):
    """`/clear` cambia de conversación en el mismo proceso: se apunta quién es
    ahora, para que el nombre y los límites que le puso su usuario la sigan. Lo
    mismo que hace `esquema.py`, que puede estar apagado."""
    pid = str(int(os.environ.get("CLAUDE_PID") or 0))
    with open(f"/proc/{pid}/stat", "rb") as f:
        arranque = f.read().rsplit(b")", 1)[1].split()[19].decode()
    linea = json.dumps({"t": round(time.time(), 2), "q": "clear", "s": e["session_id"], "p": f"{pid}:{arranque}"}) + "\n"
    fd = os.open(os.path.join(carpeta, "recados.jsonl"), os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, linea.encode())
    finally:
        os.close(fd)


def main():
    try:
        e = json.load(sys.stdin)
        if e.get("hook_event_name") == "SessionStart" and e.get("source") == "clear":
            try:
                tras_clear(e, sys.argv[1])
            except (OSError, ValueError, IndexError, KeyError):
                pass
        if not es_del_usuario(e, sys.argv[1]):
            return 0
        dice = {"sessionTitle": titulo(e, sys.argv[1]), "additionalContext": aviso(e, sys.argv[1])}
        dice = {k: v for k, v in dice.items() if v}
        if dice:
            print(json.dumps({"hookSpecificOutput": {"hookEventName": e["hook_event_name"], **dice}}, ensure_ascii=False))
    except Exception:  # noqa: BLE001 — es una ayuda: si falla, no estorba el trabajo de nadie
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
