"""Recibir por HTTP una grabación hecha en otra máquina (decisión 545).

El agente de este equipo deja sus archivos donde el hub los lee; el de otro
Windows los manda por la red privada, en tres pasos:

    plan    qué archivos son, cuánto pesan y su SHA-256 → qué falta y desde dónde
    parte   un trozo de uno, desde ese byte
    cerrar  se comprueba todo y la reunión aparece, entera, de una vez

Un corte no cuesta empezar de nuevo: se pide otro plan y se sigue donde se
quedó. Hasta `cerrar`, lo recibido está en `<raíz>/.subiendo/<agente>/<id>/`,
que no tiene nombre de reunión: para el resto del hub no existe.

🔴 La llave de un agente demuestra quién es, no que lo que manda sea bueno.
Sólo entran las reuniones que el hub le encargó, los archivos de una lista
cerrada y con topes; y nada pisa una reunión que ya esté.
"""
from __future__ import annotations

import collections
import hashlib
import json
import os
import re
import shutil
import threading
import time
from pathlib import Path

from . import agente_windows, reuniones

MB, GB = 1024 ** 2, 1024 ** 3
PARTE = 8 * MB
#: Lo que cabe en un WAV; medido, una reunión de 3 h pesa 3,4 GB entera.
TOPE_ARCHIVO = 4 * GB
TOPE_REUNION = 8 * GB
#: Lo que se deja libre: ahí viven también la base y lo que se está grabando.
MARGEN = 5 * GB
#: Una foto por segundo durante casi siete horas.
TOPE_ARCHIVOS = 25_000
TOPE_PLAN = 6 * MB
_TOMA = r"(?:-(?:[2-9]|[1-9][0-9]))?"
_RUTA = re.compile(rf"meta\.json|(?:reunion|micro){_TOMA}\.wav|fotos/[0-9]{{6}}\.jpg")
_SHA = re.compile(r"[0-9a-f]{64}")

# Un agente, una petición cada vez: el reintento de un `cerrar` que tardó de
# más espera al primero en vez de comprobar 3 GB dos veces.
_CERROJOS: dict[str, threading.Lock] = collections.defaultdict(threading.Lock)
# El plan de cada subida, ya leído: sus partes son miles y el plan no cambia.
_PLANES: dict[tuple[str, str], dict[str, dict]] = {}


class Rechazo(Exception):
    """Lo que se le contesta al agente cuando no: el código y el porqué. Con
    `definitivo`, insistir no lo arregla: la aparta y sigue con la siguiente."""

    def __init__(self, codigo: int, error: str, **datos):
        super().__init__(error)
        self.codigo, self.datos = codigo, {"error": error, **datos}


def _carpeta(de: str) -> Path:
    return reuniones.raiz_subidas() / ".subiendo" / de


def _suya(de: str, id_: str) -> None:
    if de == reuniones.ESTE:
        raise Rechazo(403, "el agente de este equipo no sube: el hub lee su carpeta", definitivo=True)
    if id_ not in reuniones.encargadas(de):
        raise Rechazo(404, "esa reunión no se le encargó a este Windows", definitivo=True)


def _recibida(de: str, id_: str) -> bool:
    d = reuniones.raiz_subidas() / id_
    # `lexists`: un enlace que no lleva a ningún sitio también ocupa el nombre.
    if not os.path.lexists(d):
        return False
    if (reuniones.leer(d / "recibida.json") or {}).get("agente") != de:
        raise Rechazo(409, "ya hay otra reunión con ese id", definitivo=True)
    return True


def _validar(archivos) -> dict[str, dict]:
    if not isinstance(archivos, list) or not 1 <= len(archivos) <= TOPE_ARCHIVOS:
        raise Rechazo(422, f"hacen falta entre 1 y {TOPE_ARCHIVOS} archivos", definitivo=True)
    plan: dict[str, dict] = {}
    for a in archivos:
        ruta, n, sha = (a.get(k) for k in ("ruta", "bytes", "sha256")) if isinstance(a, dict) else (None,) * 3
        if not isinstance(ruta, str) or not _RUTA.fullmatch(ruta) or ruta in plan:
            raise Rechazo(422, f"no se admite el archivo «{str(ruta)[:60]}»", definitivo=True)
        if type(n) is not int or n < 0 or not isinstance(sha, str) or not _SHA.fullmatch(sha):
            raise Rechazo(422, f"faltan el tamaño o el SHA-256 de {ruta}", definitivo=True)
        if n > (MB if ruta == "meta.json" else TOPE_ARCHIVO):
            raise Rechazo(413, f"{ruta} pesa demasiado", definitivo=True)
        plan[ruta] = {"bytes": n, "sha256": sha}
    if "meta.json" not in plan:
        raise Rechazo(422, "falta meta.json", definitivo=True)
    if sum(a["bytes"] for a in plan.values()) > TOPE_REUNION:
        raise Rechazo(413, "la reunión pesa más de 8 GB", definitivo=True)
    return plan


def _cabe(bytes_: int) -> None:
    libre = shutil.disk_usage(reuniones.raiz_subidas()).free
    if libre < bytes_ + MARGEN:
        raise Rechazo(507, f"no cabe en el hub: quedan {libre / GB:.1f} GB y se dejan libres {MARGEN // GB}")


def _tamano(p: Path) -> int:
    try:
        return p.stat().st_size
    except FileNotFoundError:
        return 0


def plan(de: str, id_: str, archivos) -> dict:
    """Qué falta por mandar. `{"hecha": True}` si ya llegó entera."""
    with _CERROJOS[de]:
        _suya(de, id_)
        if _recibida(de, id_):
            return {"hecha": True}
        nuevo = _validar(archivos)
        base, d = _carpeta(de), _carpeta(de) / id_
        (d / "fotos").mkdir(parents=True, exist_ok=True)
        # Una subida a medias por agente: así lo que ocupa tiene un tope.
        for otra in base.iterdir():
            if otra.name not in (id_, f"{id_}.json"):
                shutil.rmtree(otra) if otra.is_dir() else otra.unlink()
        antes = reuniones.leer(base / f"{id_}.json") or {}
        for f in [*d.iterdir(), *(d / "fotos").iterdir()]:
            ruta = str(f.relative_to(d))
            # Lo que ya no está en el plan, cambió en origen o pesa de más, fuera.
            if f.is_file() and (ruta not in nuevo or antes.get(ruta) != nuevo[ruta]
                                or _tamano(f) > nuevo[ruta]["bytes"]):
                f.unlink()
        faltan = [{"ruta": r, "desde": hay} for r, a in nuevo.items()
                  if (hay := _tamano(d / r)) < a["bytes"]]
        _cabe(sum(nuevo[f["ruta"]]["bytes"] - f["desde"] for f in faltan))
        reuniones.escribir(base / f"{id_}.json", nuevo)
        _PLANES[de, id_] = nuevo
        return {"parte": PARTE, "faltan": faltan}


def _plan_de(de: str, id_: str) -> dict[str, dict]:
    p = _PLANES.get((de, id_)) or reuniones.leer(_carpeta(de) / f"{id_}.json")
    if not p:
        raise Rechazo(409, "no hay ninguna subida de esa reunión: pide el plan", hasta=0)
    _PLANES[de, id_] = p
    return p


def parte(de: str, id_: str, ruta: str, desde: int, datos: bytes) -> dict:
    """Añade un trozo. Si no empieza donde se quedó —una respuesta que se
    perdió, un reintento—, no se escribe y se dice por dónde va (`hasta`)."""
    with _CERROJOS[de]:
        _suya(de, id_)
        if _recibida(de, id_):
            raise Rechazo(409, "esa reunión ya llegó entera")
        a = _plan_de(de, id_).get(ruta)
        if a is None:
            raise Rechazo(422, "ese archivo no está en el plan")
        f = _carpeta(de) / id_ / ruta
        va = _tamano(f)
        if desde != va:
            raise Rechazo(409, f"va por el byte {va}", hasta=va)
        if not datos or va + len(datos) > a["bytes"]:
            raise Rechazo(422, "ese trozo está vacío o se sale del archivo")
        _cabe(len(datos))
        with open(f, "ab") as s:
            s.write(datos)
        return {"hasta": va + len(datos)}


def _al_disco(p: Path) -> None:
    """Que esté escrito, y no sólo en memoria: con el «ok» de `cerrar`, el
    agente da la reunión por entregada."""
    fd = os.open(p, os.O_RDONLY)
    try:
        os.fsync(fd)
    except OSError:
        # Hay discos montados (los de Windows en WSL) que no lo admiten en una carpeta.
        if not p.is_dir():
            raise
    finally:
        os.close(fd)


def _sha(p: Path) -> str:
    with open(p, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _meta_buena(p: Path, id_: str) -> bool:
    """Lo que la lista y la página leen de `meta.json` sin preguntar: uno raro
    las tumbaría a todas, no sólo a la suya."""
    m = reuniones.leer(p)
    numeros = lambda x, *claves: all(type(x.get(k)) in (int, float) and 0 < x[k] < 1e11 for k in claves)  # noqa: E731
    if not isinstance(m, dict) or m.get("id") != id_ or not numeros(m, "inicio", "fin") or m["fin"] < m["inicio"]:
        return False
    proceso, tomas, cambios = m.get("proceso"), m.get("tomas"), m.get("cambios_monitor")
    return ((proceso is None or isinstance(proceso, dict)) and isinstance(m.get("titulo", ""), str)
            and (tomas is None or isinstance(tomas, list) and all(
                isinstance(t, dict) and numeros(t, "n", "inicio") for t in tomas))
            and (cambios is None or isinstance(cambios, list) and all(
                isinstance(c, dict) and type(c.get("segundo")) in (int, float) for c in cambios)))


def cerrar(de: str, id_: str) -> dict:
    """Comprueba cada archivo y mueve la reunión a su sitio, entera. Lo que no
    coincide se borra de aquí y se dice (`mal`), para volver a mandarlo."""
    with _CERROJOS[de]:
        _suya(de, id_)
        if _recibida(de, id_):
            return {"ok": True}
        plan_, d = _plan_de(de, id_), _carpeta(de) / id_
        for ruta, a in plan_.items():
            if a["bytes"] == 0:
                (d / ruta).touch()
        a_medias = [r for r, a in plan_.items() if _tamano(d / r) != a["bytes"] or not (d / r).is_file()]
        if a_medias:
            raise Rechazo(409, "faltan partes por llegar", faltan=a_medias[:20])
        mal = [r for r, a in plan_.items() if _sha(d / r) != a["sha256"]]
        if mal:
            for r in mal:
                (d / r).unlink()
            raise Rechazo(409, "algo llegó distinto de como salió: hay que mandarlo otra vez", mal=mal[:20])
        if not _meta_buena(d / "meta.json", id_):
            raise Rechazo(422, "meta.json no es el de esta reunión terminada", definitivo=True)
        # Ya comprobado contra su SHA-256: se guarda como lo entiende el hub,
        # que quien procesa también lo lee y con medio carácter no puede.
        if reuniones.entender((d / "meta.json").read_text(encoding="utf-8")) != json.loads((d / "meta.json").read_bytes()):
            reuniones.escribir(d / "meta.json", reuniones.leer(d / "meta.json"))
        # Dentro de la carpeta, para que llegue con ella en el mismo `rename`:
        # aparte, un corte entre los dos dejaría una reunión que nadie procesa.
        nombre = next((a["nombre"] for a in agente_windows.lista() if a["id"] == de), "")
        reuniones.escribir(d / "recibida.json", {"agente": de, "nombre": nombre, "cuando": time.time()})
        for p in (*d.rglob("*"), d):
            _al_disco(p)
        os.rename(d, reuniones.raiz_subidas() / id_)
        _al_disco(reuniones.raiz_subidas())
        (_carpeta(de) / f"{id_}.json").unlink(missing_ok=True)
        _PLANES.pop((de, id_), None)
    # Ya está aquí y comprobada: que su procesado no arranque no es cosa del
    # agente. Si no es ahora, la coge el ciclo lento del muestreo.
    try:
        reuniones.procesar_pendientes()
    except (OSError, ValueError) as exc:
        print(f"[reuniones] {id_} llegó, pero no se lanza su procesado: {exc}", flush=True)
    return {"ok": True}


def olvidar(de: str) -> None:
    """Lo que estuviera a medias de un agente que se quita."""
    with _CERROJOS[de]:
        for clave in [k for k in _PLANES if k[0] == de]:
            del _PLANES[clave]
        shutil.rmtree(_carpeta(de), ignore_errors=True)
