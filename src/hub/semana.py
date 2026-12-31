"""Cuánto va gastado de la semana de Claude, y hasta dónde deja llegar el
dueño (C-0607, decisión 533).

La cifra sólo se la cuenta Claude Code a su barra de estado; quien la guarda en
`~/.claude/ultimo-uso.json` la ve bailar: cada sesión escribe ahí la última que
vio, y una que lleva rato parada pisa la buena con una vieja. Dentro de la misma
semana el uso sólo sube, así que **vale la mayor que se haya visto**.

Salvo que él use un reinicio gratis (C-0622): vuelve a cero sin que cambie la
fecha. Se nota en que **la misma sesión** que apuntaba 98 apunta de pronto 1; una
parada repite siempre la suya. Desde ahí, las cifras de antes ya no cuentan.

Los límites son del dueño, blando y duro, y manda lo último que dijo: el que
una sesión apunta porque él se lo dijo en el chat (sólo para ella, y hasta que
la semana se reinicia), el que le puso en Equipos, o el general.

El hub no frena a nadie: `ganchos/semana.py` se lo dice a cada sesión, para que
planee con lo que le queda. Desde una sesión:

    python -P -m hub.semana                         cuánto va y cuánto le queda
    python -P -m hub.semana poner --blando 60 --duro 65
    python -P -m hub.semana quitar
"""

from __future__ import annotations

import argparse
import fcntl
import json
import os
import shlex
import sqlite3
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from . import config, db, modelos, reloj

TODO = "todo"
#: La fila que dice cuándo se paran todas, y cuánto vale después: al día
#: siguiente ya es otra semana normal y un «párate» olvidado estorbaría.
PARAR, PARAR_S = "parar", 86400
MIN, MAX = 5, 100
#: El reinicio de la misma semana puede bailar unos segundos entre lecturas.
MISMA_S = 3600
#: Con menos gastado, una bajada a la mitad no distingue un reinicio gratis.
REINICIO_DESDE = 20
#: Lo más que sube de golpe, y otro tanto por hora, en puntos.
SALTO = 10
_DIAS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")


class NoVale(ValueError):
    """Ese límite no se puede poner, y por qué."""


def archivo() -> Path:
    """Lo que lee el hook: la cifra y los límites de cada cual."""
    return config.HUB_HOME / "encendido" / "semana.json"


# ── La cifra ─────────────────────────────────────────────────────────────────


def _leer(ruta: Path) -> dict[str, Any]:
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def _cifra(d: Any) -> tuple[float, float] | None:
    try:
        uso, fin = float(d["used_percentage"]), float(d["resets_at"])
    except (KeyError, TypeError, ValueError):
        return None
    return (uso, fin) if fin > time.time() else None


def _mirar() -> dict[str, Any] | None:
    """Lo guardado, puesto al día con lo último que apuntó una sesión. `vistas`
    es la última cifra de cada una; `reinicio`, cuándo usó él uno gratis."""
    casa = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    antes, ultimo = _leer(archivo()).get("uso"), _leer(casa / "ultimo-uso.json")
    limites = ultimo.get("rate_limits")
    nueva = _cifra(limites.get("seven_day") if isinstance(limites, dict) else None)
    sesion, ya = str(ultimo.get("session_id") or ""), round(time.time())
    tenia = _cifra(antes)
    if nueva is None or (tenia and tenia[1] - nueva[1] >= MISMA_S):
        return antes if tenia else None
    va, fin = nueva
    if not tenia or fin - tenia[1] >= MISMA_S:
        return {"used_percentage": va, "resets_at": fin, "sube": ya, "reinicio": None, "vistas": {sesion: va} if sesion else {}}
    e = {"sube": ya, "reinicio": None, **antes, "resets_at": max(fin, tenia[1]), "vistas": dict(antes.get("vistas") or {})}
    suya = e["vistas"].get(sesion)
    if sesion and suya is not None and va <= suya / 2 and suya >= REINICIO_DESDE and va < tenia[0]:
        return {**e, "used_percentage": va, "sube": ya, "reinicio": ya, "vistas": {**e["vistas"], sesion: va}}
    if e["reinicio"] and va > tenia[0]:
        # Una parada repite la de antes del reinicio; y de golpe no sube tanto.
        cabe = tenia[0] + SALTO * (1 + (ya - e["sube"]) / 3600)
        if va == suya or va > cabe:
            if sesion:
                e["vistas"][sesion] = va
            return e
    if sesion:
        e["vistas"][sesion] = va
    if va > tenia[0]:
        e.update(used_percentage=va, sube=ya)
    return e


def uso() -> tuple[float, float] | None:
    """`(% gastado, cuándo se reinicia)`, o None si nadie lo apunta o es de una
    semana que ya acabó: sin cifra no se inventa una (regla dura 13)."""
    return _cifra(_mirar())


# ── Los límites ──────────────────────────────────────────────────────────────


def _comprobar(blando: Any, duro: Any) -> tuple[int | None, int | None]:
    for v in (blando, duro):
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or not MIN <= v <= MAX):
            raise NoVale(f"Un límite va de {MIN} a {MAX} %.")
    if None not in (blando, duro) and blando > duro:
        raise NoVale("El límite blando no puede pasar del duro.")
    return blando, duro


def poner(con: sqlite3.Connection, ambito: str, blando: int | None, duro: int | None) -> None:
    """El general (`TODO`) o el que se dijo en el chat de una sesión (`s:<id>`)."""
    if ambito != TODO and not (ambito.startswith("s:") and modelos.es_sesion(ambito[2:])):
        raise NoVale("Esa sesión no se entiende.")
    blando, duro = _comprobar(blando, duro)
    # El del chat es para lo de estos días: se va con la semana. Sin cifra no
    # se sabe cuándo acaba, pero en siete días habrá acabado.
    va = uso()
    hasta = None if ambito == TODO else va[1] if va else time.time() + 7 * 86400
    with db.transaccion(con):
        con.execute("DELETE FROM limite_semana WHERE ambito = ?", (ambito,))
        if (blando, duro) != (None, None):
            con.execute("INSERT INTO limite_semana (ambito, blando, duro, hasta) VALUES (?,?,?,?)", (ambito, blando, duro, hasta))


def parar(con: sqlite3.Connection, si: bool) -> None:
    """Que todas se paren cuando se reinicie la semana (C-0628): sin esto, a esa
    hora cada una vería el margen entero otra vez y seguiría."""
    va = uso()
    if si and not va:
        raise NoVale("Sin saber cuándo se reinicia tu semana, no se puede.")
    with db.transaccion(con):
        con.execute("DELETE FROM limite_semana WHERE ambito = ?", (PARAR,))
        if si:
            con.execute("INSERT INTO limite_semana (ambito, hasta) VALUES (?,?)", (PARAR, va[1]))


def se_paran(con: sqlite3.Connection) -> float | None:
    """Cuándo se paran todas, si él lo pidió."""
    f = con.execute("SELECT hasta FROM limite_semana WHERE ambito = ? AND hasta > ?", (PARAR, time.time() - PARAR_S)).fetchone()
    return f["hasta"] if f else None


def olvidar(con: sqlite3.Connection, sesion: str) -> None:
    """El del chat, fuera: él puso otro en Equipos, que es más nuevo."""
    con.execute("DELETE FROM limite_semana WHERE ambito = ?", (f"s:{sesion}",))


def limites(con: sqlite3.Connection) -> dict[str, Any]:
    """`{"general": [blando, duro], "chat": {sesión: [...]}, "equipos": {...}}`."""
    d: dict[str, Any] = {"general": [None, None], "chat": {}, "equipos": {}}
    for f in con.execute("SELECT ambito, blando, duro FROM limite_semana WHERE ambito != ? AND (hasta IS NULL OR hasta > ?)", (PARAR, time.time())):
        if f["ambito"] == TODO:
            d["general"] = [f["blando"], f["duro"]]
        else:
            d["chat"][f["ambito"][2:]] = [f["blando"], f["duro"]]
    for f in con.execute("SELECT sesion, blando, duro FROM equipo_sesion WHERE blando IS NOT NULL OR duro IS NOT NULL"):
        d["equipos"][f["sesion"]] = [f["blando"], f["duro"]]
    return d


def _el_suyo(d: dict[str, Any], sesion: str) -> list[int | None]:
    """Los que valen para esa sesión. Se mira cada uno por separado: con sólo el
    blando puesto, el duro sigue siendo el de todas."""
    fuentes = [d["chat"].get(sesion), d["equipos"].get(sesion), d["general"]]
    blando, duro = (next((f[i] for f in fuentes if f and f[i] is not None), None) for i in (0, 1))
    return [min(blando, duro) if None not in (blando, duro) else blando, duro]


# ── Lo que leen los hooks ────────────────────────────────────────────────────


def orden() -> str:
    casa = "" if config.HUB_HOME == Path.home() / ".local/share/hub" else f"HUB_HOME={shlex.quote(str(config.HUB_HOME))} "
    return f"{casa}{shlex.quote(str(Path(sys.prefix) / 'bin' / 'python'))} -P -m hub.semana"


def publicar(con: sqlite3.Connection) -> bool:
    """Deja la cifra y los límites donde los lee el hook, sólo si cambiaron. En
    cada latido, que es quien se queda con la mayor, y al cambiar un límite."""
    archivo().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    # Lo escriben el latido, la web y las sesiones: de uno en uno, y leyendo ya
    # dentro, o el que se atrasó repondría un límite viejo.
    with open(archivo().with_suffix(".cerrojo"), "a") as cerrojo:
        fcntl.flock(cerrojo, fcntl.LOCK_EX)
        return _publicar(con)


def _publicar(con: sqlite3.Connection) -> bool:
    d = limites(con)
    datos = {"uso": _mirar(), "orden": orden(), "general": d["general"], "parar": se_paran(con),
             "sesiones": {s: _el_suyo(d, s) for s in sorted({*d["chat"], *d["equipos"]})}}
    texto = json.dumps(datos, ensure_ascii=False)
    try:
        if archivo().read_text(encoding="utf-8") == texto:
            return False
    except OSError:
        pass
    fd, tmp = tempfile.mkstemp(dir=archivo().parent, prefix="semana.")      # nace 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, archivo())
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True


# ── Desde una sesión ─────────────────────────────────────────────────────────


def _de_donde(d: dict[str, Any], sesion: str, i: int) -> str:
    return next((dice for dice, f in (("dicho en tu chat", d["chat"].get(sesion)), ("puesto para ti en Equipos", d["equipos"].get(sesion)))
                 if f and f[i] is not None), "el de todas")


def decir(con: sqlite3.Connection, sesion: str) -> str:
    d, va = limites(con), uso()
    if not va:
        lineas = ["Semana de Claude: sin cifra. Nada la está apuntando, o acaba de empezar otra."]
    else:
        cuando = datetime.fromtimestamp(va[1]).astimezone()
        lineas = [f"Semana de Claude: {va[0]:.0f} %. Se reinicia el {_DIAS[cuando.weekday()]} {cuando.day} a las {cuando:%H:%M}, dentro de {reloj.duracion(int(va[1] - time.time()))}."]
    blando, duro = _el_suyo(d, sesion)
    if blando is duro is None:
        return "\n".join([*lineas, "No hay límite apuntado para ti. Si tu usuario te dijo uno en el chat, vale ése: apúntalo con `poner`."])
    for i, (nombre, v) in enumerate((("blando", blando), ("duro", duro))):
        if v is not None:
            n = v - round(va[0]) if va else 0
            falta = "" if not va else f": te queda{'' if n == 1 else 'n'} {n} punto{'' if n == 1 else 's'}" if n > 0 else ": ya llegaste"
            lineas.append(f"Límite {nombre}: {v} % ({_de_donde(d, sesion, i)}){falta}.")
    if se_paran(con):
        lineas.append("Al reiniciarse la semana, tu usuario quiere que pares.")
    return "\n".join(lineas)


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m hub.semana", description="La semana de Claude y tus límites.")
    sub = p.add_subparsers(dest="que")
    s = sub.add_parser("poner", help="apunta para esta sesión el límite que tu usuario te dijo")
    s.add_argument("--blando", type=int)
    s.add_argument("--duro", type=int)
    sub.add_parser("quitar", help="quita el que se apuntó para esta sesión")
    a = p.parse_args(argv)
    sesion = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    con = db.conectar()
    try:
        if a.que:
            if not sesion:
                raise NoVale("Esto se corre desde una sesión de Claude Code. El límite de todas se pone en el hub, en Equipos → Coordinación.")
            if a.que == "poner" and a.blando is a.duro is None:
                raise NoVale("Di al menos uno: --blando N o --duro N.")
            poner(con, f"s:{sesion}", *((a.blando, a.duro) if a.que == "poner" else (None, None)))
            publicar(con)
        print(decir(con, sesion))
        return 0
    except NoVale as exc:
        print(exc, file=sys.stderr)
        return 1
    finally:
        con.close()


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
