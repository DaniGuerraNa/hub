"""Apunta cada orden de terminal que va a correr Claude Code (C-0604, 528).

Es un hook `PreToolUse` de Bash: lo lanza Claude Code antes de cada orden, en
todas las sesiones, así que va sin importar el hub (12 ms en vez de 102) y
🔴 nunca estorba: no escribe nada en la salida, no niega y acaba siempre en 0.

De la orden sólo se quedan los puertos, los guiones que corre y si deja algo de
fondo, que es lo que hace falta para saber qué abrió: lo demás puede llevar
llaves (regla dura 5).

    python3 -I -S encendido.py <archivo donde apuntar>
"""

import json
import os
import re
import sys
import time

#: Más que esto es que el hub lleva semanas sin recogerlo: se deja de apuntar.
TOPE = 8_000_000

#: Un número sólo es un puerto donde se escribe un puerto: suelto puede ser un PIN.
PUERTO = re.compile(r"(?::|-p[ =]?|port[a-z]{0,5}[ =]+|puerto[ =]+|http\.server +)[\"']?(\d{4,5})(?!\w)", re.I)
#: Un guion que se corre, no uno que se lee (`cat web.py`).
GUION = re.compile(r"(?:^|[;&|(\n]|\b(?:python[\d.]*|node|bash|sh|zsh|run|tsx|deno|bun|ruby|php|perl|nohup|setsid|exec|env|time"
                   r"|timeout +[\d.]+[smh]?))[ \t]*(?:-\S+[ \t]+){0,6}([\w./\-]{1,200}\.(?:sh|py|js|mjs|cjs|ts|rb|php|pl))\b")
#: Lo que deja algo vivo tras la orden: `… &`, `nohup`, `setsid`, `--daemon`.
DE_FONDO = re.compile(r"(?<![&>|\\])&(?=\s|$|\))|\b(?:nohup|setsid)\b|--(?:daemon|detach)\b")


def nota(e):
    entrada = e.get("tool_input") or {}
    orden = str(entrada.get("command") or "")[:20000]
    return {
        "t": round(time.time(), 2), "s": e.get("session_id"), "a": e.get("agent_id"), "k": e.get("agent_type"),
        "d": " ".join(str(entrada.get("description") or "").split())[:200],
        "p": sorted({int(n) for n in PUERTO.findall(orden) if int(n) < 65536})[:20],
        "g": sorted({n.rsplit("/", 1)[-1] for n in GUION.findall(orden)})[:20],
        "f": bool(entrada.get("run_in_background") or DE_FONDO.search(orden)),
    }


def main():
    destino = sys.argv[1]
    linea = json.dumps(nota(json.load(sys.stdin)), ensure_ascii=False, separators=(",", ":")) + "\n"
    if os.path.exists(destino) and os.path.getsize(destino) > TOPE:
        return
    # De una vez y añadiendo: varias sesiones escriben a la vez.
    fd = os.open(destino, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, linea.encode())
    finally:
        os.close(fd)


if __name__ == "__main__":
    try:
        main()
    except Exception:  # noqa: BLE001 — un hook que falla se nota en todas las sesiones
        pass
