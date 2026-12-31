"""El organigrama: qué sesiones forman equipo, quién lo lleva y quién puede
hablarle a quién (C-0603, decisión 531).

La estructura es la que decidió el dueño: él → la coordinación, que es este
código y no una sesión → el líder de cada equipo → los suyos → los subagentes
que cada cual lance. Todo lo de aquí lo decide él en `/equipos`; el hub no
mete ni saca a nadie.

La pantalla manda la estructura **entera** y aquí se comprueba entera
(`guardar`): así «Deshacer» es mandar la de antes, y no hay forma de dejarla a
medias. `version` evita pisar un cambio hecho desde otra ventana.

No sabe de RAM (`reparto`) ni de qué mensajes pasan (`mensajeria`).
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from typing import Any

from . import modelos

PRIORIDADES = {3: "Va primero", 2: "Normal", 1: "Puede esperar"}
COLORES = 8
ICONOS = ("bolsa", "tarjeta", "pin", "lapiz", "casa", "libro", "llave", "barras", "mando", "nube", "foto", "rayo")
#: Límites que se le pueden poner a una sesión, y entre qué valores.
LIMITES = {"blando": (5, 100), "duro": (5, 100)}

_ID_EQUIPO = re.compile(r"[a-z0-9]{1,16}")


class NoVale(ValueError):
    """La estructura no se puede guardar así, y por qué."""


class Cambio(NoVale):
    """Alguien la cambió mientras tanto."""


def estructura(con: sqlite3.Connection) -> dict[str, Any]:
    """`{"equipos": [...], "sesiones": {id: {...}}, "habla": [[desde, hacia]], "version"}`.
    Los equipos van en su orden."""
    datos = {
        "equipos": [dict(f) for f in con.execute("SELECT id, nombre, icono, color, prioridad FROM equipo ORDER BY orden")],
        "sesiones": {f["sesion"]: {"equipo": f["equipo_id"], "lider": bool(f["lider"]), "rol": f["rol"], "nombre": f["nombre"], "apodo": f["apodo"],
                                   **{k: f[k] for k in LIMITES}}
                     for f in con.execute("SELECT * FROM equipo_sesion ORDER BY sesion")},
        "habla": [[f["desde"], f["hacia"]] for f in con.execute("SELECT desde, hacia FROM habla ORDER BY desde, hacia")]}
    return {**datos, "version": _version(datos)}


def _version(datos: dict[str, Any]) -> str:
    # Sin el nombre: lo pone el hub solo, y no es un cambio del dueño.
    sesiones = {k: {c: v for c, v in s.items() if c != "nombre"} for k, s in datos["sesiones"].items()}
    crudo = json.dumps([datos["equipos"], sesiones, datos["habla"]], ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(crudo.encode()).hexdigest()[:12]


def guardar(con: sqlite3.Connection, nueva: dict[str, Any]) -> dict[str, Any]:
    """Comprueba la estructura entera y la guarda, o `NoVale`. Devuelve cómo
    quedó. La transacción la abre quien llama (`reparto.guardar`), que guarda
    con ella la RAM: o entra todo o no entra nada."""
    limpia = _comprobar(nueva, apodos(con))
    if nueva.get("version") != estructura(con)["version"]:
        raise Cambio("El organigrama cambió en otra ventana: vuelve a mirarlo.")
    antes = {f["sesion"]: f for f in con.execute("SELECT sesion, nombre, proceso, carpeta FROM equipo_sesion")}
    for tabla in ("habla", "equipo_sesion", "equipo"):
        con.execute(f"DELETE FROM {tabla}")     # noqa: S608 — nombres de aquí arriba
    con.executemany("INSERT INTO equipo (id, nombre, icono, color, prioridad, orden) VALUES (:id,:nombre,:icono,:color,:prioridad,:orden)",
                    [{**e, "orden": i} for i, e in enumerate(limpia["equipos"])])
    con.executemany(
        "INSERT INTO equipo_sesion (sesion, equipo_id, lider, rol, nombre, apodo, blando, duro, proceso, carpeta) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(sid, s["equipo"], int(s["lider"]), s["rol"], s["nombre"] or (antes[sid]["nombre"] if sid in antes else ""),
          s["apodo"], s["blando"], s["duro"], *((antes[sid]["proceso"], antes[sid]["carpeta"]) if sid in antes else (None, None)))
         for sid, s in limpia["sesiones"].items()])
    con.executemany("INSERT INTO habla (desde, hacia) VALUES (?,?)", limpia["habla"])
    return estructura(con)


def _texto(valor: Any, tope: int) -> str:
    return " ".join(str(valor or "").split())[:tope]


def _comprobar(d: dict[str, Any], puestos: dict[str, str]) -> dict[str, Any]:
    """`puestos`: los nombres que ya hay, por si manda una página que no los conoce."""
    try:
        equipos, sesiones, habla = list(d["equipos"]), dict(d["sesiones"]), [tuple(x) for x in d["habla"]]
        salida: dict[str, Any] = {"equipos": [], "sesiones": {}, "habla": []}
        for e in equipos:
            nombre = _texto(e["nombre"], 40)
            if not _ID_EQUIPO.fullmatch(str(e["id"])) or e["icono"] not in ICONOS or e["color"] not in range(COLORES) \
                    or e["prioridad"] not in PRIORIDADES:
                raise NoVale("Ese equipo no se entiende.")
            if not nombre:
                raise NoVale("Un equipo necesita nombre.")
            salida["equipos"].append({"id": e["id"], "nombre": nombre, "icono": e["icono"], "color": e["color"], "prioridad": e["prioridad"]})
        ids = {e["id"] for e in salida["equipos"]}
        if len(ids) != len(equipos):
            raise NoVale("Hay dos equipos con el mismo identificador.")
        for sid, s in sesiones.items():
            if not modelos.es_sesion(sid) or s.get("equipo") not in {None, *ids}:
                raise NoVale("Esa sesión no se entiende.")
            limites = {k: _limite(k, s.get(k)) for k in LIMITES}
            if None not in (limites["blando"], limites["duro"]) and limites["blando"] > limites["duro"]:
                raise NoVale("El límite blando no puede pasar del duro.")
            fila = {"equipo": s.get("equipo"), "lider": s.get("lider") is True and s.get("equipo") is not None,
                    "rol": _texto(s.get("rol"), 30) if s.get("equipo") else "", "nombre": _texto(s.get("nombre"), 120),
                    "apodo": nombre_limpio(s["apodo"] if "apodo" in s else puestos.get(sid)), **limites}
            # Sin equipo, sin nombre suyo y sin límites no hay nada que guardar de ella.
            if fila["equipo"] or fila["apodo"] or any(v is not None for v in limites.values()):
                salida["sesiones"][sid] = fila
    except NoVale:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise NoVale("Esa estructura no se entiende.") from exc
    for e in salida["equipos"]:
        suyas = [s for s in salida["sesiones"].values() if s["equipo"] == e["id"]]
        if not suyas:
            raise NoVale(f"{e['nombre']} se quedó sin sesiones.")
        if sum(s["lider"] for s in suyas) != 1:
            raise NoVale(f"{e['nombre']} necesita un líder, y sólo uno.")
    for par in habla:
        if len(par) != 2:
            raise NoVale("Esa conexión no se entiende.")
        # Lo que ya no tiene sentido —se cambió de equipo, o ya se hablan por
        # jerarquía— se cae solo: no es un error del dueño.
        if par not in salida["habla"] and _hace_falta(salida, *par):
            salida["habla"].append(par)
    return salida


def _limite(clave: str, valor: Any) -> int | None:
    if valor is None:
        return None
    menos, mas = LIMITES[clave]
    if not isinstance(valor, int) or isinstance(valor, bool) or not menos <= valor <= mas:
        raise NoVale(f"Ese límite va de {menos} a {mas}.")
    return valor


def _hace_falta(d: dict[str, Any], desde: str, hacia: str) -> bool:
    equipo_de = {}
    for lado in (desde, hacia):
        clase, _, cual = str(lado).partition(":")
        equipo_de[lado] = cual if clase == "e" and any(e["id"] == cual for e in d["equipos"]) \
            else (d["sesiones"].get(cual) or {}).get("equipo") if clase == "s" else None
    if desde == hacia or None in equipo_de.values():
        return False
    if equipo_de[desde] != equipo_de[hacia]:
        return True
    # Dentro del mismo equipo sólo cabe entre dos subordinadas.
    return desde[0] == hacia[0] == "s" and not any(d["sesiones"][x[2:]]["lider"] for x in (desde, hacia))


def nombre_limpio(nombre: Any) -> str:
    return _texto(nombre, 60)


def apodar(con: sqlite3.Connection, sesion: str, nombre: str) -> None:
    """Sólo el nombre de una, esté o no en el organigrama: lo que hace
    «Renombrar» en Trabajo (`nombre_sesion`)."""
    con.execute("INSERT INTO equipo_sesion (sesion, apodo) VALUES (?,?) ON CONFLICT(sesion) DO UPDATE SET apodo = excluded.apodo", (sesion, nombre_limpio(nombre)))


def apodos(con: sqlite3.Connection) -> dict[str, str]:
    """Las sesiones a las que el dueño les puso nombre (C-0608). Es el que se
    enseña, y Claude Code lo toma en su siguiente mensaje (C-0613)."""
    return {f["sesion"]: f["apodo"] for f in con.execute("SELECT sesion, apodo FROM equipo_sesion WHERE apodo != ''")}


# ── Seguirle la pista a cada sesión ──────────────────────────────────────────


def ver(con: sqlite3.Connection, vivas: dict[str, dict[str, Any]]) -> None:
    """Apunta el nombre, el proceso y la carpeta de las que están en el organigrama, tal
    como los da `recursos.sesiones`."""
    for f in con.execute("SELECT sesion, nombre, proceso, carpeta FROM equipo_sesion").fetchall():
        s = vivas.get(f["sesion"])
        if not s or not s.get("viva"):
            continue
        nombre, proceso = _texto(s.get("nombre"), 120) or f["nombre"], f"{s['pid']}:{s['arranque']}"
        carpeta = s.get("carpeta") or f["carpeta"]
        if (nombre, proceso, carpeta) != (f["nombre"], f["proceso"], f["carpeta"]):
            # Un proceso es de una sola: con `/resume` pasa de una a otra.
            con.execute("UPDATE equipo_sesion SET proceso = NULL WHERE proceso = ?", (proceso,))
            con.execute("UPDATE equipo_sesion SET nombre = ?, proceso = ?, carpeta = ? WHERE sesion = ?", (nombre, proceso, carpeta, f["sesion"]))


def heredar(con: sqlite3.Connection, antes: str, ahora: str) -> bool:
    """El sitio de una sesión pasa a la que la sigue tras `/clear`. Si la nueva
    ya tiene el suyo, no se toca nada. Dentro de la transacción de quien llama."""
    if antes == ahora or not con.execute("SELECT 1 FROM equipo_sesion WHERE sesion = ?", (antes,)).fetchone() \
            or con.execute("SELECT 1 FROM equipo_sesion WHERE sesion = ?", (ahora,)).fetchone():
        return False
    con.execute("UPDATE equipo_sesion SET sesion = ? WHERE sesion = ?", (ahora, antes))
    for lado in ("desde", "hacia"):
        con.execute(f"UPDATE habla SET {lado} = ? WHERE {lado} = ?", (f"s:{ahora}", f"s:{antes}"))  # noqa: S608
    return True


def de_proceso(con: sqlite3.Connection, proceso: str) -> str | None:
    """Qué sesión del organigrama corría en ese proceso."""
    f = con.execute("SELECT sesion FROM equipo_sesion WHERE proceso = ?", (proceso,)).fetchone()
    return f["sesion"] if f else None
