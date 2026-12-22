"""Búsqueda sobre todo lo que el hub indexa.

Es lo que hace navegable un sistema con ~20 ubicaciones y ~60 capacidades: para
nombres de proyecto, de archivo y de agente, FTS5 le gana a los embeddings y
cabe en el mismo archivo de SQLite, sin infraestructura nueva.

Alimenta la paleta de comandos (Ctrl+K). El índice se reconstruye entero cada
vez: son unos miles de filas y así nunca queda desincronizado — que es el modo
de falla que de verdad importa en un buscador.
"""

from __future__ import annotations

import contextlib
import re
import sqlite3
from urllib.parse import quote

from . import db
from .secretario.memoria import ocultar_secretos

# Cada clase sabe a dónde lleva su resultado. Sin esto la búsqueda encuentra
# cosas pero no te lleva a ellas, que es la mitad inútil del trabajo.
_DESTINOS = {
    "proyecto": lambda ref, pid: f"/proyecto/{ref}",
    "slot": lambda ref, pid: f"/trabajo?slot={ref}",
    "capacidad": lambda ref, pid: f"/inventario?proyecto={pid}" if pid else "/inventario",
    "servicio": lambda ref, pid: "/servicios",
    "conexion": lambda ref, pid: "/conexiones",
    "sesion": lambda ref, pid: f"/trabajo?session={ref}",
    # La ruta va entera y codificada: es absoluta y trae barras, dos puntos en
    # `/mnt/c` y espacios en los árboles que vienen de OneDrive.
    "repo": lambda ref, pid: f"/archivos?ruta={quote(ref)}",
}


def reindexar(con: sqlite3.Connection) -> int:
    """Repuebla el índice desde las tablas ya pobladas. Devuelve cuántas filas."""
    if not db.hay_fts(con):
        return 0
    filas: list[tuple] = []

    for f in con.execute("SELECT id, nombre, nota, dominio, status FROM proyecto"):
        filas.append(
            ("proyecto", f["id"], f["nombre"], f"{f['nota']} {f['dominio']} {f['status']}", f["id"])
        )
    for f in con.execute(
        """SELECT s.id, s.nombre, s.nota, s.ruta, s.proyecto_id, p.nombre AS proyecto
           FROM slot s LEFT JOIN proyecto p ON p.id = s.proyecto_id
           WHERE s.status = 'activo'"""
    ):
        # La nota sigue encontrándose por sus palabras en la paleta del dueño
        # (un agente busca con `por_la_nota=False`, decisión 512), pero se
        # indexa ya tapada (C-0255): buscar un trozo de una llave no la encuentra
        # porque no está. Red de patrones, no garantía (regla dura 22); por
        # eso, además, la nota no se enseña nunca (`_detalle_de_slots`).
        filas.append(
            ("slot", str(f["id"]), f["nombre"],
             f"{ocultar_secretos(f['nota'] or '')} {f['ruta'] or ''} {f['proyecto'] or ''}", f["proyecto_id"])
        )
    for f in con.execute("SELECT tipo, nombre, descripcion, ruta, proyecto_id FROM capacidad"):
        filas.append(
            ("capacidad", f["nombre"], f["nombre"],
             f"{f['tipo']} {f['descripcion']} {f['ruta']}", f["proyecto_id"])
        )
    for f in con.execute("SELECT contenedor, imagen, estado, proyecto_id FROM servicio"):
        filas.append(
            ("servicio", f["contenedor"], f["contenedor"],
             f"{f['imagen']} {f['estado']} docker contenedor", f["proyecto_id"])
        )
    # Los repos entran aquí y no en el navegador porque la pregunta que se hace
    # estando fuera —«¿tengo el repo tal?»— se contesta escribiendo su nombre, no
    # recorriendo 24 raíces con el pulgar. Son 86 hoy, y el grueso son los del
    # trabajo, que es justo lo que se pregunta.
    for f in con.execute(
        "SELECT ruta, rama, proyecto_id FROM repo"
    ):
        filas.append(
            ("repo", f["ruta"], f["ruta"].rstrip("/").rsplit("/", 1)[-1],
             f"{f['ruta']} {f['rama'] or ''} repositorio git", f["proyecto_id"])
        )
    for f in con.execute("SELECT alias, host, proposito FROM conexion"):
        filas.append(
            ("conexion", f["alias"], f["alias"], f"{f['host'] or ''} {f['proposito']}", None)
        )

    # En una transacción (C-0429): en autocommit, una búsqueda que llegara
    # entre el DELETE y los INSERT —el ciclo lento reindexa desde su hilo—
    # no encontraba nada. Si quien llama ya tiene una abierta, en la suya.
    with contextlib.nullcontext() if con.in_transaction else db.transaccion(con):
        con.execute("DELETE FROM indice")
        con.executemany(
            "INSERT INTO indice (clase, ref, titulo, cuerpo, proyecto_id) VALUES (?,?,?,?,?)", filas
        )
    return len(filas)


# Qué clase de resultado quieres ver primero cuando todo empata. Un proyecto es
# un sitio al que ir; un contenedor casi nunca lo es. Sin esto, buscar
# el nombre de un proyecto devolvía catorce contenedores suyos y el proyecto no.
_PRIORIDAD = {"proyecto": 0, "slot": 1, "repo": 2, "capacidad": 3, "conexion": 4,
              "servicio": 5}


def _orden(fila, texto: str) -> tuple:
    """Coincidencia más exacta primero, y a igualdad, la clase más navegable."""
    titulo = (fila["titulo"] or "").lower()
    consulta = texto.lower()
    exactitud = 0 if titulo == consulta else (1 if titulo.startswith(consulta) else 2)
    return (exactitud, _PRIORIDAD.get(fila["clase"], 9), len(titulo))


def _consulta_fts(texto: str) -> str:
    """Convierte lo tecleado en una consulta FTS de prefijo, término a término.

    Se citan los términos porque el texto es libre: un guion, un punto o un
    paréntesis sueltos son sintaxis para FTS5 y harían reventar la consulta
    justo cuando alguien busca `dev-backend` o `mutar.py`.
    """
    terminos = [t for t in re.split(r"\W+", texto, flags=re.UNICODE) if t]
    return " AND ".join(f'"{t}"*' for t in terminos)


def buscar(con: sqlite3.Connection, texto: str, limite: int = 20, *, por_la_nota: bool = True) -> list[dict]:
    """Resultados ordenados por relevancia, cada uno con su destino.

    `por_la_nota=False` es como busca un agente (el secretario): un slot sólo
    se encuentra por su nombre, su ruta o su proyecto, nunca por lo que dice
    su nota, que es del dueño (decisión 512). Encontrarlo por una palabra
    suya sería leerla a trozos. La paleta (Ctrl+K) sí busca en ella."""
    texto = (texto or "").strip()
    if len(texto) < 2:
        return []

    if db.hay_fts(con):
        consulta = _consulta_fts(texto)
        if not consulta:
            return []
        try:
            # Se pide de más y se reordena abajo: recortar antes del reordenado
            # dejaría fuera el proyecto que se buscaba porque catorce
            # contenedores puntúan mejor en bm25.
            filas = con.execute(
                """SELECT clase, ref, titulo, cuerpo, proyecto_id
                   FROM indice WHERE indice MATCH ? ORDER BY rank LIMIT ?""",
                (consulta, limite * 5),
            ).fetchall()
        except sqlite3.OperationalError:
            filas = []
    else:
        filas = _buscar_like(con, texto, limite * 5)

    if not por_la_nota:
        filas = [f for f in filas if f["clase"] != "slot"] + _slots_sin_nota(con, texto, limite)
    filas = sorted(filas, key=lambda f: _orden(f, texto))[:limite]
    de_slots = _detalle_de_slots(con, [f["ref"] for f in filas if f["clase"] == "slot"])

    return [
        {
            "clase": f["clase"],
            "ref": f["ref"],
            "titulo": f["titulo"],
            "detalle": (de_slots.get(str(f["ref"]), "") if f["clase"] == "slot"
                        else " ".join((f["cuerpo"] or "").split())[:120]),
            "proyecto_id": f["proyecto_id"],
            "url": _DESTINOS.get(f["clase"], lambda r, p: "/")(f["ref"], f["proyecto_id"]),
        }
        for f in filas
    ]


def _detalle_de_slots(con: sqlite3.Connection, refs: list) -> dict[str, str]:
    """Lo que se enseña de un slot encontrado: su proyecto y su ruta, nunca su
    nota (C-0356). En la nota puede haber una llave pegada, y la paleta se
    abre con un atajo, también desde el teléfono; taparla con patrones es una
    red, no una garantía (regla dura 5). Se sigue encontrando por la nota."""
    ids = [int(r) for r in refs if str(r).isdigit()]
    if not ids:
        return {}
    filas = con.execute(
        f"""SELECT s.id, s.ruta, COALESCE(p.nombre, s.proyecto_id) AS proyecto
            FROM slot s LEFT JOIN proyecto p ON p.id = s.proyecto_id
            WHERE s.id IN ({",".join("?" * len(ids))})""",
        ids,
    )
    return {str(f["id"]): " · ".join(x for x in (f["proyecto"], f["ruta"]) if x) for f in filas}


def _slots_sin_nota(con: sqlite3.Connection, texto: str, limite: int) -> list[dict]:
    """Los slots activos cuyo nombre, ruta o proyecto contienen cada palabra
    buscada, sin mirar su nota (decisión 512). Por la puerta de los agentes."""
    from . import api
    terminos = [t.casefold() for t in re.split(r"\W+", texto, flags=re.UNICODE) if t]
    if not terminos:
        return []
    salida = []
    for s in api.slots_para_agentes(con):
        donde = " ".join(str(x or "") for x in (s["nombre"], s.get("ruta"), s.get("proyecto_nombre"))).casefold()
        if all(t in donde for t in terminos):
            salida.append({"clase": "slot", "ref": str(s["id"]), "titulo": s["nombre"], "cuerpo": "",
                           "proyecto_id": s["proyecto_id"]})
    return salida[:limite]


def _buscar_like(con: sqlite3.Connection, texto: str, limite: int) -> list[sqlite3.Row]:
    """Respaldo sin FTS5. Peor ordenado, pero encuentra."""
    patron = f"%{texto}%"
    salida: list[sqlite3.Row] = []
    salida += con.execute(
        """SELECT 'proyecto' AS clase, id AS ref, nombre AS titulo, nota AS cuerpo,
                  id AS proyecto_id
           FROM proyecto WHERE nombre LIKE ? OR nota LIKE ? LIMIT ?""",
        (patron, patron, limite),
    ).fetchall()
    salida += con.execute(
        """SELECT 'slot' AS clase, CAST(id AS TEXT) AS ref, nombre AS titulo,
                  nota AS cuerpo, proyecto_id
           FROM slot WHERE status='activo' AND (nombre LIKE ? OR nota LIKE ?) LIMIT ?""",
        (patron, patron, limite),
    ).fetchall()
    # El respaldo lee la nota cruda de la tabla: se tapa aquí, como el índice.
    salida = [{**dict(f), "cuerpo": ocultar_secretos(f["cuerpo"] or "")} if f["clase"] == "slot" else f
              for f in salida]
    salida += con.execute(
        """SELECT 'capacidad' AS clase, nombre AS ref, nombre AS titulo,
                  descripcion AS cuerpo, proyecto_id
           FROM capacidad WHERE nombre LIKE ? OR descripcion LIKE ? LIMIT ?""",
        (patron, patron, limite),
    ).fetchall()
    # 🔴 Los repos también aquí. Un respaldo que encuentra menos clases que el
    # camino bueno convierte «no hay FTS5» en «ese repo no existe», y el que
    # pregunta está lejos de la máquina y no puede comprobarlo.
    #
    # Se arman como diccionarios y no con SQL porque el título es el último
    # tramo de la ruta y SQLite no sabe partir una cadena por la derecha sin
    # tres funciones anidadas. El resto del módulo indexa por clave, así que un
    # diccionario le vale igual que una fila.
    salida += [
        {"clase": "repo", "ref": f["ruta"],
         "titulo": f["ruta"].rstrip("/").rsplit("/", 1)[-1],
         "cuerpo": f"{f['ruta']} {f['rama'] or ''}", "proyecto_id": f["proyecto_id"]}
        for f in con.execute(
            "SELECT ruta, rama, proyecto_id FROM repo WHERE ruta LIKE ? LIMIT ?",
            (patron, limite),
        )
    ]
    return salida[:limite]
