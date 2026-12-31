"""Para qué es cada cosa encendida y qué subagente la abrió (C-0604, 528).

Claude escribe una descripción en cada orden de terminal, y el hook
(`ganchos/encendido.py`) la apunta con su hora. Aquí se casa cada cosa que
`recursos.leer` ve encendida con la orden que la abrió. Si no está claro cuál
fue, no se dice (regla dura 13).

Además Claude puede decirlo él, y por qué se queda al terminar: `python -m
hub.recursos declarar`. Que algo siga encendido no es un problema si se sabe la
razón (decisión del dueño, 22-dic).
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from collections.abc import Iterable
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, procesos
from .reloj import ahora

#: Entre la orden y lo que abrió: un guion puede preparar cosas antes.
VENTANA_S = 120
#: Sin nada más que lo confirme, sólo vale una orden pegada a su nacimiento.
PEGADA_S = 3
#: Con esto se guarda aparte y se empieza otro: son varios días.
GIRAR = 1_000_000


def buzon() -> Path:
    return config.HUB_HOME / "encendido" / "ordenes.jsonl"


def _notas() -> list[dict[str, Any]]:
    salida = []
    for ruta in (buzon().with_suffix(".antes"), buzon()):
        try:
            lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for linea in lineas:
            try:
                n = json.loads(linea)
                salida.append({"t": float(n["t"]), "s": str(n["s"]), "a": n["a"], "k": n["k"], "d": str(n["d"]),
                               "p": set(n["p"]), "g": set(n["g"]), "f": bool(n["f"])})
            except (ValueError, KeyError, TypeError):
                continue        # una línea a medias no invalida las demás
    return salida


def casar(cosa: dict[str, Any], notas: Iterable[dict[str, Any]]) -> dict[str, Any] | None:
    """La orden que abrió una cosa, o None si no está claro.

    Vale la que corre su guion, o la que deja algo de fondo y nombra su puerto:
    la que sólo mira el puerto no abrió nada, y la regla del hub pide justo
    mirarlo antes. Si ninguna lo nombra, la que dejó algo de fondo al nacer.
    Y con candidatas de dos agentes distintos, ninguna: sería adivinar.

    Cuenta cuándo nació lo que la sostiene, si lo hay: un guion que relanza su
    servidor no lo hace por la orden que pasaba por ahí."""
    nacio = datetime.fromisoformat(cosa.get("lanzador_desde") or cosa["desde"]).timestamp()
    # `desde` va en segundos enteros.
    suyas = [n for n in notas if n["s"] == cosa["sesion"] and nacio - VENTANA_S <= n["t"] < nacio + 1]
    nombres = {cosa["nombre"], cosa["lanzador"]}
    casan = ([n for n in suyas if n["g"] & nombres or n["f"] and n["p"] & set(cosa["puertos"])]
             or [n for n in suyas if n["f"] and n["t"] >= nacio - PEGADA_S])
    if len({n["a"] for n in casan}) != 1:
        return None
    # Reintentar es del mismo, y vale la última; sin nada que lo nombre, no.
    ultima = max(casan, key=lambda n: n["t"])
    return ultima if len(casan) == 1 or ultima["g"] & nombres or ultima["p"] & set(cosa["puertos"]) else None


def recoger(con: sqlite3.Connection) -> int:
    """Guarda lo que se sabe de lo encendido ahora, y olvida lo que ya no vive.

    En el ciclo lento: el buzón gira, y lo que lleva días encendido se quedaría
    sin su porqué."""
    from . import recursos

    cosas, notas = recursos.leer()["cosas"], _notas()
    # Lo ya sabido no se vuelve a casar: fue más fácil acertar entonces.
    sabidas = {f["clave"] for f in con.execute("SELECT clave FROM encendido_dicho WHERE para_que != ''")}
    n = 0
    for c in cosas:
        orden = casar(c, notas) if c["sesion"] and c["clave"] not in sabidas else None
        if orden:
            n += con.execute(
                "INSERT INTO encendido_dicho (clave, para_que, agente, agente_tipo, cuando) VALUES (?,?,?,?,?)"
                # Pudo decir antes por qué se queda: eso no se pisa.
                " ON CONFLICT (clave) DO UPDATE SET agente = excluded.agente, agente_tipo = excluded.agente_tipo,"
                " para_que = excluded.para_que WHERE para_que = ''",
                (c["clave"], _limpio(orden["d"]), orden["a"], orden["k"], ahora())).rowcount
    for f in con.execute("SELECT clave FROM encendido_dicho").fetchall():
        if not _vive(f["clave"]):
            con.execute("DELETE FROM encendido_dicho WHERE clave = ?", (f["clave"],))
    con.commit()
    try:
        if buzon().stat().st_size > GIRAR:
            os.replace(buzon(), buzon().with_suffix(".antes"))
    except OSError:
        pass            # sin hook no hay buzón
    return n


def _vive(clave: str) -> bool:
    pid, _, arranque = clave.partition(":")
    return pid.isdecimal() and procesos.vivo({"pid": int(pid), "arranque": arranque})


def _limpio(texto: str) -> str:
    from .secretario.memoria import ocultar_secretos
    return ocultar_secretos(" ".join(str(texto).split()))[:300]


def anadir(con: sqlite3.Connection, cosas: list[dict[str, Any]]) -> None:
    """Le pone a cada cosa `para_que`, `agente`, `agente_tipo` y `motivo` (por
    qué se queda, dicho por quien la abrió). Vacíos si no se sabe."""
    dichos = {f["clave"]: dict(f) for f in con.execute("SELECT * FROM encendido_dicho")}
    def falta(c):
        return c["sesion"] and not dichos.get(c["clave"], {}).get("para_que")

    notas = _notas() if any(map(falta, cosas)) else []
    for c in cosas:
        d = dichos.get(c["clave"], {})
        n = casar(c, notas) if falta(c) else None
        if n:
            d = {**d, "para_que": _limpio(n["d"]), "agente": n["a"], "agente_tipo": n["k"]}
        c.update(para_que=d.get("para_que") or "", agente=d.get("agente"), agente_tipo=d.get("agente_tipo") or "",
                 motivo=d.get("motivo") or "")


def decir(con: sqlite3.Connection, sesion: str, *, puerto: int | None = None, guion: str = "", para_que: str = "",
          se_queda: str = "") -> dict[str, Any]:
    """Lo que dice Claude de algo que abrió él. Devuelve la cosa.

    🔴 Sólo de lo suyo: que una sesión explique lo de otra taparía justo lo que
    «Por revisar» existe para enseñar."""
    from . import recordar, recursos

    if not (para_que.strip() or se_queda.strip()):
        raise ValueError("falta decir para qué es, o por qué se queda")
    if se_queda.strip() and len(re.findall(r"\w{2,}", se_queda)) < 2:
        raise ValueError("di el motivo con palabras: es lo que va a leer quien usa el hub")
    recordar.soltar("recursos.leer")
    suyas = [c for c in recursos.leer()["cosas"] if c["sesion"] == sesion and sesion]
    casan = [c for c in suyas if (puerto in c["puertos"] if puerto else c["nombre"] == guion)]
    if len(casan) != 1:
        hay = ", ".join(c["nombre"] + "".join(f" :{p}" for p in c["puertos"]) for c in suyas) or "nada"
        raise LookupError(f"{'hay varios así' if casan else 'no lo encuentro'}. Encendido por esta sesión: {hay}")
    c = casan[0]
    con.execute("INSERT INTO encendido_dicho (clave, para_que, motivo, cuando) VALUES (?,?,?,?)"
                " ON CONFLICT (clave) DO UPDATE SET para_que = CASE excluded.para_que WHEN '' THEN para_que ELSE excluded.para_que END,"
                " motivo = CASE excluded.motivo WHEN '' THEN motivo ELSE excluded.motivo END, cuando = excluded.cuando",
                (c["clave"], _limpio(para_que), _limpio(se_queda), ahora()))
    con.commit()
    return c
