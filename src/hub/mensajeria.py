"""Los mensajes nativos entre sesiones de Claude Code (`SendMessage`, C-0603).

Claude Code deja que una sesión le escriba a otra de la misma máquina. Eso no
pasa por el hub ni por el dueño, así que a los agentes que el hub lanza solo
se les cierra en los dos sentidos: ni escriben ni reciben. El orquestador
tiene su alcance en `./orq` y el agente de un encargo habla con una persona de
fuera (decisiones 224 y 254); un mensaje de otra sesión sería un camino que
no mira ninguno de los dos.

🔴 Es una red, no una cerradura: el mensaje va por un socket local, y un `Bash`
sin acotar podría escribir en él. Los que se cierran aquí lo tienen acotado.

Para las sesiones **del dueño** (decisión 532) la regla es otra: se hablan las
que él dejó en el organigrama (`puede`). Aquí se calcula quién con quién y se
publica en un archivo (`publicar`); el hook `ganchos/esquema.py`, que corre
dentro de cada Claude, sólo lo lee y lo cumple. La regla vive en un sitio.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any

from . import config, equipos, reparto

#: Lo que se niega. `ListAgents` también: la lista enseña los nombres y las
#: carpetas de las demás sesiones, que al agente de un encargo no le tocan.
#: Con `SendMessage` se va seguir hablando con un subagente propio ya
#: terminado; lanzarlos y leer lo que devuelven, no.
NEGADO: tuple[str, ...] = ("SendMessage", "ListAgents")


def cerrar(ajustes: dict[str, Any]) -> dict[str, Any]:
    """Los mismos ajustes de Claude Code, sin mensajes entre sesiones.

    `refuse` en los ajustes de un proyecto manda sobre cualquier otro valor,
    también sobre un `accept` que el dueño ponga en los suyos (documentación
    de Claude Code, `crossSessionInbound`)."""
    permisos = dict(ajustes.get("permissions", {}))
    negados = list(permisos.get("deny", []))
    permisos["deny"] = negados + [r for r in NEGADO if r not in negados]
    return {**ajustes, "permissions": permisos, "crossSessionInbound": "refuse"}


# ── Quién habla con quién, en las sesiones del dueño ─────────────────────────


def puede(d: dict[str, Any], origen: str, destino: str, vedadas: frozenset[str] | set[str] = frozenset()) -> dict[str, Any]:
    """`{"puede", "motivo"}`: si `origen` puede **empezar** a escribirle a
    `destino`. Contestar a quien sí puede no es empezar, y lo mira el hook.

    `d` es `equipos.estructura`. `vedadas`, las de un proyecto `never` (regla
    dura 7)."""
    def no(motivo: str) -> dict[str, Any]:
        return {"puede": False, "motivo": motivo}

    a, b = d["sesiones"].get(origen) or {}, d["sesiones"].get(destino) or {}
    if origen in vedadas or destino in vedadas:
        return no("una de las dos es de un proyecto que no se toca")
    if not a.get("equipo"):
        return no("esta sesión no está en ningún equipo")
    if not b.get("equipo"):
        return no("la otra sesión no está en ningún equipo")
    if a["equipo"] == b["equipo"] and (a["lider"] or b["lider"]):
        return {"puede": True, "motivo": "jerarquía"}
    desde, hacia = {f"s:{origen}", f"e:{a['equipo']}"}, {f"s:{destino}", f"e:{b['equipo']}"}
    if any(x in desde and y in hacia for x, y in d["habla"]):
        return {"puede": True, "motivo": "conexión"}
    return no("no están conectadas en el organigrama")


# ── Lo que leen los hooks ────────────────────────────────────────────────────


def archivo() -> Path:
    return config.HUB_HOME / "encendido" / "esquema.json"


def recados() -> Path:
    """Donde el hook apunta cada mensaje: quién, a quién y si pasó. Sin el texto."""
    return config.HUB_HOME / "encendido" / "recados.jsonl"


def _vedadas(con: sqlite3.Connection, ids: list[str]) -> set[str]:
    """Las de un proyecto `never`, por el último panel en que se la vio y por la
    carpeta donde se abrió (`equipos.ver` la apunta). 🔴 Las dos, y no la última
    muestra: le puede faltar el id, las muestras viejas se borran, y la regla
    dura 7 no se suelta por eso."""
    from . import registry

    nunca = {f["id"] for f in con.execute("SELECT id FROM proyecto WHERE guardrail = 'never'")}
    if not nunca or not ids:
        return set()
    salida = {f["claude_sesion"] for f in con.execute(
        "SELECT claude_sesion, proyecto_id, MAX(snapshot_id) FROM panel"
        f" WHERE claude_sesion IN ({','.join('?' * len(ids))}) AND proyecto_id IS NOT NULL GROUP BY claude_sesion", ids)
        if f["proyecto_id"] in nunca}
    registro = registry.atribuidor(con)
    return salida | {f["sesion"] for f in con.execute("SELECT sesion, carpeta FROM equipo_sesion WHERE carpeta IS NOT NULL")
                     if f["sesion"] in ids and registro.atribuir(f["carpeta"]) in nunca}


def vedadas(con: sqlite3.Connection) -> list[str]:
    """Las del organigrama que no hablan con nadie, para decirlo en pantalla."""
    return sorted(_vedadas(con, list(equipos.estructura(con)["sesiones"])))


def _lista(d: dict[str, Any], ids: list[str], con_rol: bool = False) -> str:
    def uno(sid: str) -> str:
        s = d["sesiones"][sid]
        # Se escriben con el nombre de Claude, que toma el del dueño en su
        # siguiente mensaje: hasta entonces hacen falta los dos.
        notas = [f"tu usuario la llama «{s['apodo']}», pero escríbele con el primer nombre"] if s["apodo"] and s["apodo"] != s["nombre"] else []
        notas += [s["rol"]] if con_rol and s["rol"] else []
        return f"«{s['nombre'] or sid[:8]}»" + (f" ({'; '.join(notas)})" if notas else "")
    return ", ".join(uno(s) for s in ids)


def _que_se_le_dice(d: dict[str, Any], sid: str, habla: list[str], contesta: list[str]) -> str:
    s = d["sesiones"][sid]
    partes = []
    if s["equipo"]:
        e = next(x for x in d["equipos"] if x["id"] == s["equipo"])
        otras = [k for k, x in d["sesiones"].items() if x["equipo"] == s["equipo"] and k != sid]
        lider = next(k for k, x in d["sesiones"].items() if x["equipo"] == s["equipo"] and x["lider"])
        partes.append(f"Equipo «{e['nombre']}». " + ("Eres el líder" if s["lider"] else f"Tu líder es {_lista(d, [lider])}")
                      + (f" y tu papel es: {s['rol']}" if s["rol"] else "") + "."
                      + (f" Contigo: {_lista(d, otras, True)}." if s["lider"] and otras else ""))
        partes.append("Mensajes a otras sesiones (con SendMessage; si no la ves, cárgala con ToolSearch): "
                      + (f"puedes empezar tú con {_lista(d, habla)}. " if habla else "no empieces ninguno. ")
                      + (f"A {_lista(d, contesta)} sólo le contestas si te escribe. " if contesta else "")
                      + "Con nadie más. Con tus subagentes, siempre.")
    return "\n".join(["Lo que tu usuario decidió para esta sesión en su hub:", *(f"- {p}" for p in partes)]) if partes else ""


def esquema(con: sqlite3.Connection) -> dict[str, Any]:
    d = reparto.organigrama(con)
    ids, sesiones = list(d["sesiones"]), {}
    vedadas = _vedadas(con, ids)
    for sid, s in d["sesiones"].items():
        habla = [o for o in ids if o != sid and puede(d, sid, o, vedadas)["puede"]]
        contesta = [o for o in ids if o != sid and o not in habla and puede(d, o, sid, vedadas)["puede"]]
        dice = _que_se_le_dice(d, sid, habla, contesta)
        sesiones[sid] = {"v": hashlib.sha256(dice.encode()).hexdigest()[:12], "dice": dice, "habla": habla, "contesta": contesta,
                         **({"veda": 1} if sid in vedadas else {})}
    return {"formato": 1, "sesiones": sesiones}


def publicar(con: sqlite3.Connection, estrena: bool = False) -> bool:
    """Deja el organigrama donde lo leen los hooks, sólo si cambió. Va en el
    latido y tras cada cambio del dueño. Antes le sigue la pista a las que
    hicieron `/clear` y refresca los nombres. Quien nunca hizo un equipo no
    tiene archivo, salvo que se `estrene` al encender el hook."""
    from . import recursos

    if not estrena and not con.execute("SELECT 1 FROM equipo_sesion LIMIT 1").fetchone() and not archivo().exists():
        return False
    vivas = recursos.sesiones()
    for proceso, ahora in _tras_clear():
        antes = equipos.de_proceso(con, proceso)
        if antes and antes != ahora:
            reparto.heredar(con, antes, ahora)
    equipos.ver(con, vivas)
    texto = json.dumps(esquema(con), ensure_ascii=False, separators=(",", ":"))
    try:
        if archivo().read_text(encoding="utf-8") == texto:
            return False
    except OSError:
        pass
    archivo().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=archivo().parent, prefix="esquema.")      # nace 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, archivo())
    finally:
        Path(tmp).unlink(missing_ok=True)
    return True


#: Un apunte de `/clear` más viejo que esto ya se atendió o ya no sirve.
CLEAR_S = 86400
_GIRAR = 1_000_000


def _apuntes() -> list[dict[str, Any]]:
    salida = []
    for ruta in (recados().with_suffix(".antes"), recados()):
        try:
            lineas = ruta.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for linea in lineas:
            try:
                n = json.loads(linea)
                salida.append({**n, "t": float(n["t"])})
            except (ValueError, KeyError, TypeError):
                continue
    return salida


def _tras_clear() -> list[tuple[str, str]]:
    """`(proceso, sesión nueva)`, sólo la última de cada proceso: con las de
    antes, la herencia iría y vendría."""
    return list({str(n["p"]): str(n["s"]) for n in _apuntes()
                 if n.get("q") == "clear" and time.time() - n["t"] < CLEAR_S and n.get("p") and n.get("s")}.items())


def recientes(cuantos: int = 20) -> list[dict[str, Any]]:
    """Los últimos mensajes entre sesiones: `cuando`, `de`, `a`, `paso` y, si no
    pasó, o si pasó porque sólo se miraba, `motivo`. El texto no se guarda."""
    return [{"cuando": n["t"], "de": n.get("s"), "a": n.get("a"), "paso": bool(n.get("ok") or n.get("o")), "motivo": str(n.get("m") or "")}
            for n in _apuntes() if n.get("q") == "recado"][-cuantos:][::-1]


def podar() -> None:
    """Gira el registro cuando crece. En el ciclo lento."""
    try:
        if recados().stat().st_size > _GIRAR:
            os.replace(recados(), recados().with_suffix(".antes"))
    except OSError:
        pass            # sin hook no hay registro
    # Lo que el hook recuerda haberle dicho a cada sesión, de las que ya no están.
    for ruta in (archivo().parent / "dicho").glob("*.json*"):
        with contextlib.suppress(OSError):
            if time.time() - ruta.stat().st_mtime > 30 * 86400:
                ruta.unlink()
