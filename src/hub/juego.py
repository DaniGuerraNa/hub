"""«Voy a jugar»: el dueño lo dice, y mientras dure Claude deja procesador y
memoria para el juego (C-0615, decisión 538).

Es un modo que enciende él, y se quita con el mismo botón o solo: a los cinco
minutos de ver cerrado el juego, o si en dos horas no se ve ninguno. **Sólo con
el modo encendido se mira qué proceso usa la tarjeta gráfica**, y sólo para saber
cuándo acabó.

Aquí vive el modo; lo que cambia lo aplica cada puerta: los hilos,
`reparto.cumplir`; la memoria, `reparto.cabe_mb`. Encenderlo no cierra nada: las
partes encogen y se avisa (537).

🔴 No saber no es haber cerrado: si Windows no contesta, no cambia nada.
"""

from __future__ import annotations

import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from . import maquina
from .reloj import ahora, instante

#: Lo que se le aparta a un juego, sin pasar de un tercio de la PC.
RESERVA_MB = 10 * 1024
#: Cerrado este rato y visto así en tantas medidas, se acabó: reabrirlo al
#: momento, o pasar del lanzador al juego, no lo es.
CERRADO_S, CERRADAS = 300, 3
#: Sin ver ningún juego en este rato, se quita.
SIN_VER_S = 2 * 3600
#: Los que no se llaman como el juego.
COMO = {"javaw": "Minecraft (Java)", "java": "Minecraft (Java)"}


class NoSePuede(Exception):
    """Por qué no se puede encender, para enseñarlo tal cual."""


def _fila(con: sqlite3.Connection) -> dict[str, Any] | None:
    f = con.execute("SELECT * FROM jugando WHERE id = 1").fetchone()
    return dict(f) if f else None


def _puesto(con: sqlite3.Connection) -> dict[str, Any] | None:
    f = _fila(con)
    return f if f and not f["quitando"] else None


def poner(con: sqlite3.Connection, si: bool) -> None:
    """Encenderlo otra vez empieza de nuevo la cuenta de las dos horas."""
    if not si:
        con.execute("UPDATE jugando SET quitando = 1 WHERE id = 1")
        return
    if maquina.memoria_pc(con) is None:
        raise NoSePuede("Ahora mismo el hub no ve Windows, y no sabría cuándo terminaste de jugar.")
    con.execute("INSERT OR REPLACE INTO jugando (id, desde) VALUES (1, ?)", (ahora(),))


def quitando(con: sqlite3.Connection) -> bool:
    """Se quitó, y falta devolver los hilos (`reparto.cumplir`)."""
    f = _fila(con)
    return bool(f and f["quitando"])


def soltado(con: sqlite3.Connection) -> None:
    con.execute("DELETE FROM jugando WHERE id = 1 AND quitando = 1")


def hilos(con: sqlite3.Connection) -> int | None:
    """De cuántos no pasa Claude mientras tanto; None, sin decir nada. Un tercio:
    con dos, un juego de siete hilos y lo de Windows dejaban la PC al 100 % (C-0625)."""
    return max(1, (os.cpu_count() or 1) // 3) if _puesto(con) else None


def puesto(con: sqlite3.Connection) -> bool:
    return _puesto(con) is not None


def reserva_mb(con: sqlite3.Connection) -> int:
    """Lo que aún hay que apartarle: lo que el juego ya ocupa no se cuenta dos veces."""
    f, pc = _puesto(con), maquina.memoria_pc(con)
    return max(0, min(RESERVA_MB, pc["total"] // 3) - (f["mb"] or 0)) if f and pc else 0


def que_mirar(con: sqlite3.Connection) -> tuple[int, int] | None:
    """Para `maquina.escanear_ups`: None, no mires la gráfica; si no, el proceso
    que ya se sigue y su arranque, o `(0, 0)` para buscarlo."""
    f = _puesto(con)
    return (f["pid"] or 0, int(f["arranque"] or 0)) if f else None


def _vence(f: dict[str, Any]) -> datetime:
    return instante(f["visto"] or f["desde"]) + timedelta(seconds=SIN_VER_S)


def repasar(con: sqlite3.Connection) -> str:
    """Tras cada medida, en el latido. Devuelve por qué se quitó, o vacío."""
    f = _puesto(con)
    if not f:
        return ""
    m = maquina.ultimas(con).get("win.juego")
    if m and m["valor"] is not None and m["medido_en"] > f["desde"] and m["medido_en"] != f["medido"]:
        f["medido"] = m["medido_en"]
        arranque, mb, nombre = (m["texto"] or "||").split("|", 2)
        visto, seguido = f"{int(m['valor'])}|{arranque}|{nombre}", f"{f['pid']}|{f['arranque']}|{f['nombre']}"
        if m["valor"] and visto in (seguido, f["candidato"]):
            # Dos medidas seguidas con el mismo: un vídeo o un arranque no es un juego.
            f.update(pid=int(m["valor"]), arranque=arranque, nombre=nombre, mb=int(mb or 0), visto=m["medido_en"], candidato=None, cerrado=None, cerradas=0)
        else:
            f["candidato"] = visto if m["valor"] else None
            if f["pid"]:
                f.update(cerrado=f["cerrado"] or m["medido_en"], cerradas=f["cerradas"] + 1, mb=0)
        con.execute("UPDATE jugando SET visto=:visto, medido=:medido, candidato=:candidato, pid=:pid, arranque=:arranque, nombre=:nombre, mb=:mb,"
                    " cerrado=:cerrado, cerradas=:cerradas WHERE id = 1", f)
    por = ""
    if f["cerradas"] >= CERRADAS and time.time() - instante(f["cerrado"]).timestamp() >= CERRADO_S:
        por = f"se cerró {f['nombre']}"
    elif datetime.now(timezone.utc) >= _vence(f):
        por = "dos horas sin ver un juego"
    if por:
        poner(con, False)
    return por


def estado(con: sqlite3.Connection) -> dict[str, Any]:
    """`puede`: si hay cómo saber cuándo acaba. `puesto`, None o cómo va; en él,
    `hilos` es None si aquí no se le pueden limitar: no se promete (547)."""
    from . import reparto

    f = _puesto(con)
    return {"puede": maquina.memoria_pc(con) is not None,
            "puesto": f and {"desde": f["desde"], "sigue": COMO.get(f["nombre"].lower(), f["nombre"]) if f["pid"] and not f["cerrado"] else "", "cerrado": bool(f["cerrado"]),
                             "se_quita_a": _vence(f).isoformat(), "hilos": hilos(con) if reparto.limita_hilos() else None}}
