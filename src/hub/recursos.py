"""Qué hay encendido en la máquina, quién lo abrió y qué puerto usa (C-0604).

Una sesión de Claude Code o sus subagentes levantan servidores, navegadores y
scripts; la sesión acaba y nadie sabe qué quedó. Lo que Claude Code lanza
hereda `CLAUDE_CODE_SESSION_ID`, también lo que se queda suelto colgando de
init: con eso se sabe de quién es cada proceso sin que nadie lo apunte. Quien
borra su entorno al arrancar (Chromium) la toma del que lo lanzó mientras viva;
si ya murió, sale sin dueño, pero sale.

🔴 **Aquí nada actúa solo** (regla dura 3). A `apagar` sólo lo llaman el botón
del dueño, de uno en uno (decisión 526), y `vigilancia`, si él la encendió para
que cierre lo que se pase de la RAM que repartió (decisión 536).

🔴 **La línea de comandos y el entorno no salen de este módulo** (regla dura
5): llevan llaves a menudo. Del entorno se extraen dos datos, el id de la
sesión y el pid de su Claude; de la línea, una tecnología de la lista cerrada
(`TECNOLOGIAS`) y, si lo que corre es un guion, el nombre de su archivo.

Se mide al pedirlo, leyendo `/proc` (entre 0,1 y 0,3 s con unos 130 procesos,
casi todo por la memoria; 22-dic), y se recuerda unos segundos. No hay tabla: no es un histórico.

Qué cuenta como una cosa: cada servidor (el proceso que abrió el puerto, con
los que lo comparten y lo que cuelga de él), cada navegador entero, y de cada
orden de una sesión lo que quede sin repartir, junto.
Lo que no escucha y lleva menos de `MINIMO_S` no se enseña: es la orden que
Claude está ejecutando ahora mismo, no algo que dejó encendido.

    uv run python -m hub.recursos lista [--todo]
    uv run python -m hub.recursos puerto 8080
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3
import sys
import threading
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

from . import procesos, recordar
from .reloj import ahora

PROC = Path("/proc")
#: Una orden que no escucha y es más joven que esto es la que se está
#: ejecutando, no algo que quedó encendido.
MINIMO_S = 20
#: Cuánto vale una medida: lo que tardan en pedirla varias vistas a la vez.
RECORDAR_S = 3
_cerrojo = threading.Lock()

_SHELLS = frozenset({"bash", "sh", "zsh", "dash", "fish"})
#: Envoltorios: no dicen qué corre, sólo cómo se lanzó.
_INTERPRETES = _SHELLS | {"node", "nodejs", "deno", "bun", "ruby", "php", "perl", "tsx"}
#: Opciones sin valor tras las que aún puede venir el guion. Cada intérprete
#: las suyas: tras `bash -s` o `perl -E` viene otra cosa.
_SUELTAS_PYTHON = frozenset({"-u", "-B", "-I", "-E", "-s", "-m"})
_SUELTAS_SHELL = frozenset({"-x", "-e", "-u"})
_ENVOLTORIOS = _SHELLS | {"timeout", "flock", "nohup", "setsid", "nice", "env", "sleep", "tail", "tee",
                          "cat", "uv", "npm", "npx", "systemd-run", "time", "sudo"}
#: El nombre de un guion, si parece el nombre de un archivo y nada más.
_GUION = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.\-]{0,59}\.(?:sh|py|js|mjs|cjs|ts|rb|php|pl)")
_SESION = re.compile(rb"(?:^|\0)CLAUDE_CODE_SESSION_ID=([0-9a-fA-F][0-9a-fA-F-]{7,63})(?=\0|$)")
_CLAUDE = re.compile(rb"(?:^|\0)CLAUDE_PID=(\d{1,10})(?=\0|$)")

#: Lista cerrada, y en orden: gana la primera que casa. (nombre, tipo, patrón).
#: El patrón se prueba contra el programa y contra lo que ejecuta (`_piezas`),
#: nunca contra la línea entera.
TECNOLOGIAS: tuple[tuple[str, str, re.Pattern[str]], ...] = tuple(
    (nombre, tipo, re.compile(patron, re.I)) for nombre, tipo, patron in (
        ("Chrome", "navegador", r"(chrome|chromium|headless_shell|chrome-headless-shell)(-.*)?"),
        ("Firefox", "navegador", r"firefox(-bin)?"),
        ("Playwright", "script", r"playwright(-core)?"),
        ("Emulador de Android", "script", r"(qemu-system-.*|emulator(64.*)?)"),
        ("Vite", "script", r"vite(\.js)?"),
        ("Next.js", "script", r"next(-server)?"),
        ("Astro", "script", r"astro(\.js)?"),
        ("Webpack", "script", r"webpack(-dev-server)?(\.js)?"),
        ("Uvicorn", "script", r"uvicorn"),
        ("Gunicorn", "script", r"gunicorn"),
        ("Flask", "script", r"flask"),
        ("Django", "script", r"manage\.py"),
        ("pytest", "script", r"(pytest|py\.test)"),
        ("PostgreSQL", "script", r"postgres"),
        ("Redis", "script", r"redis-server.*"),
        ("Claude Code", "script", r"claude(\.exe|-code)?"),
        ("ffmpeg", "script", r"ffmpeg"),
        ("Java", "script", r"java"),
        ("Node", "script", r"node(js)?"),
        ("Deno", "script", r"deno"),
        ("Bun", "script", r"bun"),
        ("Python", "script", r"python[\d.]*"),
        ("PHP", "script", r"php[\d.]*"),
        ("Ruby", "script", r"ruby[\d.]*"),
        ("Go", "script", r"go"),
        ("Shell", "script", r"(bash|sh|zsh|dash|fish)"),
    ))


# ── Leer /proc ───────────────────────────────────────────────────────────────


def sesion_de(entorno: bytes) -> str | None:
    """La sesión de Claude que lanzó un proceso, según su entorno."""
    m = _SESION.search(entorno)
    return m[1].decode() if m else None


def _bytes(ruta: Path) -> bytes:
    try:
        return ruta.read_bytes()
    except OSError:
        return b""


class NoSePuede(RuntimeError):
    """Aquí no hay `/proc` que leer. Es distinto de «no hay nada encendido»."""


def _escuchan(proc: Path) -> dict[str, tuple[int, str]] | None:
    """`{inodo: (puerto, dirección)}` de lo que escucha por TCP en esta máquina (o este
    WSL). None si no se pudo mirar: no es lo mismo que «nadie escucha»."""
    salida: dict[str, tuple[int, str]] = {}
    tablas = [_bytes(proc / "net" / tabla) for tabla in ("tcp", "tcp6")]
    if not any(tablas):
        return None
    for tabla in tablas:
        for linea in tabla.decode("ascii", "replace").splitlines()[1:]:
            campos = linea.split()
            if len(campos) > 9 and campos[3] == "0A":        # 0A es LISTEN
                donde, _, numero = campos[1].rpartition(":")
                salida[campos[9]] = (int(numero, 16), donde)
    return salida


def _sitios_de(carpeta: Path, inodos: dict[str, tuple[int, str]]) -> list[tuple[int, str]]:
    puertos = set()
    try:
        for fd in os.listdir(carpeta / "fd"):
            try:
                destino = os.readlink(carpeta / "fd" / fd)
            except OSError:
                continue
            if destino.startswith("socket:[") and destino[8:-1] in inodos:
                puertos.add(inodos[destino[8:-1]])
    except OSError:
        pass
    return sorted(puertos)


def _memoria_kb(carpeta: Path) -> int | None:
    """La parte de memoria que le toca (PSS): lo compartido entre varios
    procesos se reparte, así que sumarlos no cuenta nada dos veces. 0 si ya no
    está; None si está y no se deja leer, que no es lo mismo."""
    try:
        for linea in (carpeta / "smaps_rollup").read_bytes().splitlines():
            if linea.startswith(b"Pss:"):
                return int(linea.split()[1])
    except (FileNotFoundError, ProcessLookupError):
        return 0
    except OSError:
        return None
    return 0


def _suya_kb(carpeta: Path) -> int:
    """La memoria que sólo se suelta cerrando: ni archivos ni caché, que el
    sistema recupera cuando los necesita. Lo compartido, repartido."""
    try:
        campos = dict(x.split(b":", 1) for x in (carpeta / "smaps_rollup").read_bytes().splitlines()[1:])
        return sum(int(campos.get(k, b"0").split()[0]) for k in (b"Pss_Anon", b"Pss_Shmem", b"SwapPss"))
    except (OSError, ValueError):
        return 0


def _suya_como_mucho_kb(carpeta: Path) -> tuple[int, int]:
    """Lo mismo por arriba y casi gratis: cuenta entero lo compartido. Y cuánto de
    eso está en el disco (swap)."""
    campos = dict(x.split(b":", 1) for x in _bytes(carpeta / "status").splitlines() if b":" in x)
    try:
        anon, shmem, swap = (int(campos.get(k, b"0").split()[0]) for k in (b"RssAnon", b"RssShmem", b"VmSwap"))
        return anon + shmem + swap, swap
    except (ValueError, IndexError):
        return 0, 0


def _arranque_del_equipo(proc: Path) -> float:
    """Cuándo arrancó, con el reloj de ahora. El `btime` de `/proc/stat` va en
    segundos enteros y no sigue los ajustes del reloj: con él, un proceso
    parecía nacer antes que la orden que lo abrió (visto el 22-dic)."""
    try:
        return time.time() - float(_bytes(proc / "uptime").split()[0])
    except (IndexError, ValueError):
        pass
    for linea in _bytes(proc / "stat").splitlines():
        if linea.startswith(b"btime "):
            return float(linea.split()[1])
    return 0.0


def _disco_de(carpeta: Path) -> tuple[int, int]:
    """Los bytes que leyó y escribió en el disco, con los de sus hijos ya
    recogidos, como el procesador. Lo que salió de la memoria no cuenta. De un
    proceso que no se deja leer (los encerrados de Chrome), cero."""
    pares = dict(x.split(b": ") for x in _bytes(carpeta / "io").splitlines() if b": " in x)
    return int(pares.get(b"read_bytes", 0)), int(pares.get(b"write_bytes", 0))


#: Los discos enteros: sus particiones y lo que va encima repetirían la cuenta.
_ES_DISCO = re.compile(rb"(?:[svh]|xv)d[a-z]+|nvme\d+n\d+|mmcblk\d+")


def _disco_total() -> tuple[int, int]:
    """Los bytes leídos y escritos por todos los discos desde el arranque. En
    WSL, los de Linux: lo que mueve Windows no se ve desde aquí."""
    filas = [x.split() for x in _bytes(PROC / "diskstats").splitlines()]
    suyas = [f for f in filas if len(f) > 9 and _ES_DISCO.fullmatch(f[2])]
    return sum(int(f[5]) for f in suyas) * 512, sum(int(f[9]) for f in suyas) * 512


def _servicio_de(cgroup: str) -> str | None:
    """El servicio de systemd que lo lanzó, si lo hay: `hub-web`."""
    for tramo in reversed(cgroup.strip().split("/")):
        if tramo.endswith(".service") and not tramo.startswith("user@"):
            return tramo.removesuffix(".service")
    return None


def _procesos(proc: Path | None = None) -> tuple[dict[int, dict[str, Any]], set[int] | None]:
    """Los procesos de esta persona y los puertos que escuchan sin dueño
    visible (los de otro usuario: el DNS del sistema, por ejemplo), o None si
    los puertos no se pudieron leer."""
    proc = proc or PROC
    if not (proc / "stat").exists():
        raise NoSePuede("aquí no hay /proc: esto sólo funciona en Linux o en WSL")
    abiertos, yo, inicio = _escuchan(proc), os.getuid(), _arranque_del_equipo(proc)
    inodos = abiertos or {}
    ticks = os.sysconf("SC_CLK_TCK")
    todos: dict[int, dict[str, Any]] = {}
    for nombre in os.listdir(proc):
        if not nombre.isdigit():
            continue
        carpeta = proc / nombre
        try:
            if carpeta.stat().st_uid != yo:
                continue
        except OSError:
            continue
        stat = _bytes(carpeta / "stat").decode(errors="replace")
        if ")" not in stat:
            continue
        campos = stat.rsplit(")", 1)[1].split()
        if len(campos) < 20 or campos[0] in ("Z", "X"):
            continue
        entorno = _bytes(carpeta / "environ")
        sesion, claude = _SESION.search(entorno), _CLAUDE.search(entorno)
        sitios = _sitios_de(carpeta, inodos)
        todos[int(nombre)] = {
            "pid": int(nombre), "padre": int(campos[1]), "arranque": campos[19],
            "desde": inicio + int(campos[19]) / ticks, "gastado": sum(int(x) for x in campos[11:15]), "disco": _disco_de(carpeta),
            "programa": stat[stat.index("(") + 1:stat.rindex(")")],
            "argumentos": [a.decode(errors="replace") for a in _bytes(carpeta / "cmdline").split(b"\0") if a],
            "ejecutable": _enlace(carpeta / "exe") or "",
            "sesion": sesion[1].decode() if sesion else None,
            "pid_claude": int(claude[1]) if claude else None,
            "sitios": sitios, "puertos": sorted({n for n, _ in sitios}),
            "servicio": _servicio_de(_bytes(carpeta / "cgroup").decode(errors="replace")),
            "carpeta": _enlace(carpeta / "cwd"),
        }
    vistos = {p for d in todos.values() for p in d["puertos"]}
    return todos, None if abiertos is None else {n for n, _ in inodos.values()} - vistos


def _enlace(ruta: Path) -> str | None:
    try:
        return os.readlink(ruta)
    except OSError:
        return None


# ── Decir qué es, sin enseñar la línea ───────────────────────────────────────


def _programa(p: dict[str, Any]) -> str:
    """El nombre del programa, a secas. npm se renombra a «npm run dev» y Node
    a «MainThread»: del primero vale la primera palabra; del segundo, cómo se
    le llamó. Y Claude Code trae dentro su `grep`, que corre como «claude.exe»
    sin ser ningún Claude: también manda cómo se le llamó."""
    nombre = p["programa"]
    if (nombre == "MainThread" or nombre[:6] == "claude") and p["argumentos"]:
        nombre = p["argumentos"][0].rsplit("/", 1)[-1]
    return (nombre.split() or [""])[0].rsplit("/", 1)[-1]


def _ejecutado(p: dict[str, Any]) -> str | None:
    """El guion o el módulo que corre un intérprete, tal como se le pasó.

    Sólo de un intérprete: el primer argumento de `curl` o de `mitool login`
    puede ser una dirección con llave o la llave misma. Y sólo hasta la primera
    opción que pueda llevar un valor."""
    argumentos = p["argumentos"]
    if not argumentos:
        return None
    interprete = argumentos[0].rsplit("/", 1)[-1]
    es_python = bool(re.fullmatch(r"python[\d.]*", interprete))
    if interprete not in _INTERPRETES and not es_python:
        return None
    sueltas = _SUELTAS_PYTHON if es_python else _SUELTAS_SHELL if interprete in _SHELLS else ()
    for arg in argumentos[1:4]:
        if arg not in sueltas:
            return None if arg.startswith("-") else arg
    return None


def _piezas(p: dict[str, Any]) -> list[str]:
    """Contra qué se prueban los patrones de `TECNOLOGIAS`."""
    piezas = [_programa(p), *(a.rsplit("/", 1)[-1] for a in p["argumentos"][:1])]
    ejecuta = _ejecutado(p)
    if ejecuta:
        piezas.append(ejecuta.rsplit("/", 1)[-1])
        if "/node_modules/" in ejecuta:          # `node …/node_modules/vite/bin/vite.js`
            paquete = ejecuta.rsplit("/node_modules/", 1)[1].split("/")
            piezas.append(paquete[1] if paquete[0].startswith("@") and len(paquete) > 1 else paquete[0])
    return piezas


def tecnologia(p: dict[str, Any]) -> tuple[str, str]:
    """`(nombre, tipo)` de la lista cerrada, o `("Otro", "script")`."""
    piezas = _piezas(p)
    for nombre, tipo, patron in TECNOLOGIAS:
        if any(patron.fullmatch(x) for x in piezas):
            return nombre, tipo
    return "Otro", "script"


def _guion_de(p: dict[str, Any]) -> str | None:
    """El archivo que ejecuta un intérprete: `beta-local.sh`, `servidor.py`."""
    ejecuta = _ejecutado(p)
    if not ejecuta or "node_modules" in ejecuta:
        return None
    nombre = ejecuta.rsplit("/", 1)[-1]
    return nombre if _GUION.fullmatch(nombre) else None


# ── Juntar procesos en cosas ─────────────────────────────────────────────────


def _ancestros(p: dict[str, Any], todos: dict[int, dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """De su padre hacia arriba. Con tope: `/proc` se lee a trozos y un pid
    reciclado a media lectura podría cerrar un círculo."""
    vistos = {p["pid"]}
    actual = todos.get(p["padre"])
    while actual and actual["pid"] not in vistos:
        yield actual
        vistos.add(actual["pid"])
        actual = todos.get(actual["padre"])


def _es_tmux(p: dict[str, Any]) -> bool:
    return p["programa"].startswith("tmux")


def _marcar(todos: dict[int, dict[str, Any]], vivas: dict[int, str]) -> dict[int, dict[str, Any]]:
    """Los mismos procesos con su sesión ya resuelta y si están en un tmux.

    - Un servidor de tmux vive más que la sesión que lo abrió y todo panel suyo
      nace con su entorno: lo que sólo tiene esa marca no es de nadie.
    - Quien no tiene marca —Chromium pone su entorno a cero— toma la del
      proceso que lo lanzó.
    - Lo que cuelga directamente de un Claude y escucha es de ese Claude."""
    salida = {}
    for p in todos.values():
        sesion, en_tmux = p["sesion"], False
        for a in _ancestros(p, todos):
            if _es_tmux(a):
                en_tmux = True
                if sesion == a["sesion"]:
                    sesion = None
                break
            if sesion is None:
                sesion = a["sesion"] or (vivas.get(a["pid"]) if p["puertos"] else None)
        salida[p["pid"]] = {**p, "sesion": sesion, "en_tmux": en_tmux, "tecnologia": tecnologia(p)}
    return salida


def _cabeza(p: dict[str, Any], todos: dict[int, dict[str, Any]]) -> dict[str, Any]:
    """De qué cosa es este proceso: el servidor o el navegador más cercano
    hacia arriba o, si no hay, el primero de la orden que lanzó la sesión.

    Los trabajadores de un servidor heredan su socket: escuchan en el mismo
    puerto que su padre y son el mismo servidor."""
    cabeza, cima = (p if _es_raiz(p) else None), p
    for a in _ancestros(p, todos):
        if a["sesion"] != p["sesion"] or _es_tmux(a):
            break
        cima = a
        if cabeza is None and _es_raiz(a):
            cabeza = a
        elif cabeza is not None and (set(cabeza["puertos"]) & set(a["puertos"])
                                     or cabeza["tecnologia"][1] == a["tecnologia"][1] == "navegador"):
            cabeza = a
    return cabeza or cima


def _es_raiz(p: dict[str, Any]) -> bool:
    return bool(p["puertos"]) or p["tecnologia"][1] == "navegador"


def _cosa(cabeza: dict[str, Any], suyos: list[dict[str, Any]], nacidos: dict[str, Any]) -> dict[str, Any]:
    # Qué corre lo dice el primero que no es un envoltorio: `bash -c "… vite"`
    # es Vite, no una shell.
    orden = sorted(suyos, key=lambda p: (p is not cabeza, p["desde"], p["pid"]))
    propio = next((p for p in orden if _programa(p) not in _ENVOLTORIOS), cabeza)
    nombre_tec, tipo = propio["tecnologia"]
    guion = next((g for g in map(_guion_de, orden) if g), None) if tipo != "navegador" else None
    if cabeza["puertos"] and tipo != "navegador":
        tipo = "servidor"
    servicio = None if cabeza["sesion"] else cabeza["servicio"]
    return {
        "clave": f"{cabeza['pid']}:{cabeza['arranque']}",
        "tipo": tipo, "tecnologia": nombre_tec, "nombre": guion or servicio or nombre_tec,
        "puertos": sorted({n for p in suyos for n in p["puertos"]}), "procesos": len(suyos), "ram_mb": None,
        "desde": datetime.fromtimestamp(cabeza["desde"], timezone.utc).isoformat(timespec="seconds"),
        "servicio": servicio, "en_tmux": cabeza["en_tmux"], "carpeta": cabeza["carpeta"],
        "huella": {"pid": cabeza["pid"], "arranque": cabeza["arranque"]},
        "pids": sorted(p["pid"] for p in suyos), **nacidos,
    }


def armar(crudos: dict[int, dict[str, Any]], sesiones: dict[str, dict[str, Any]],
          momento: float) -> list[dict[str, Any]]:
    """Las cosas encendidas, de más vieja a más nueva. Pura: no lee nada."""
    vivas = {s["pid"]: sid for sid, s in sesiones.items() if s["viva"]}
    todos = _marcar(crudos, vivas)
    grupos: dict[int, list[dict[str, Any]]] = {}
    hermanos: dict[tuple, dict[str, Any]] = {}
    for p in todos.values():
        # El `chrome_crashpad` se suelta de su navegador al nacer y no es nada
        # por sí solo: recoge los fallos del otro y se va con él.
        if _es_tmux(p) or (p["pid"] in vivas and not p["puertos"]) or p["programa"].startswith("chrome_crashpad"):
            continue
        cabeza = _cabeza(p, todos)
        # Hermanos que abren el mismo puerto cada uno por su lado
        # (`SO_REUSEPORT`) son un servidor repartido, no varios.
        # Del mismo padre, que siga vivo: lo suelto cuelga todo de init.
        for sitio in cabeza["sitios"] if cabeza["padre"] in todos else ():
            cabeza = hermanos.setdefault((cabeza["padre"], cabeza["sesion"], cabeza["tecnologia"], sitio), cabeza)
        if p["sesion"] or _es_raiz(cabeza):
            grupos.setdefault(cabeza["pid"], []).append(p)
    cosas = []
    for pid, suyos in grupos.items():
        cabeza = todos[pid]
        if not cabeza["puertos"] and momento - cabeza["desde"] < MINIMO_S:
            continue
        # Una orden cuya única gracia es haber lanzado algo que ya sale por su
        # cuenta no es otra cosa encendida: es quien lo sostiene.
        if not _es_raiz(cabeza) and all(_programa(p) in _ENVOLTORIOS for p in suyos) and any(
                pid in (a["pid"] for a in _ancestros(todos[c], todos)) for c in grupos if c != pid):
            continue
        sid = _sesion_de(cabeza, sesiones, vivas)
        info = sesiones.get(sid or "", {})
        cosas.append(_cosa(cabeza, suyos, {
            "sesion": sid, "sesion_viva": bool(info.get("viva")), "sesion_nombre": info.get("nombre"),
            **_lanzador(cabeza, todos)}))
    return sorted(cosas, key=lambda c: (c["desde"], c["clave"]))


def _sesion_de(cabeza: dict[str, Any], sesiones: dict[str, dict[str, Any]], vivas: dict[int, str]) -> str | None:
    """Tras `/clear` la conversación cambia de id y su Claude sigue siendo el
    mismo: lo que lanzó antes no es de una sesión cerrada. El mismo es el pid
    y haber arrancado antes que la cosa: los pids se reciclan."""
    sid, claude = cabeza["sesion"], cabeza["pid_claude"]
    if sid and not sesiones.get(sid, {}).get("viva") and claude in vivas:
        arranque = sesiones[vivas[claude]].get("arranque")
        if arranque is not None and int(arranque) <= int(cabeza["arranque"]):
            return vivas[claude]
    return sid


def _lanzador(cabeza: dict[str, Any], todos: dict[int, dict[str, Any]]) -> dict[str, str | None]:
    """El guion que lo sostiene, si lo hay: apagar sólo lo de abajo puede no
    servir, porque él lo vuelve a levantar."""
    if cabeza["sesion"]:
        for a in _ancestros(cabeza, todos):
            if a["sesion"] != cabeza["sesion"]:
                break
            if _guion_de(a):
                return {"lanzador": _guion_de(a), "lanzador_clave": f"{a['pid']}:{a['arranque']}",
                        "lanzador_desde": datetime.fromtimestamp(a["desde"], timezone.utc).isoformat(timespec="seconds")}
    return {"lanzador": None, "lanzador_clave": None, "lanzador_desde": None}


# ── Las sesiones ─────────────────────────────────────────────────────────────


def sesiones() -> dict[str, dict[str, Any]]:
    """`{id: {pid, nombre, viva}}` de lo que Claude Code apunta de sí mismo.

    Los archivos de sesiones muertas se quedan: sirven para decir cómo se
    llamaba la que dejó algo encendido. Vivo es el proceso con el mismo
    arranque, no sólo con el mismo número."""
    from . import orquestador

    salida: dict[str, dict[str, Any]] = {}
    try:
        archivos = sorted(orquestador.sesiones_de_claude().glob("*.json"), key=lambda r: r.name)
    except OSError:
        return salida
    for ruta in archivos:
        try:
            info = json.loads(ruta.read_text(encoding="utf-8"))
            sid, pid = str(info["sessionId"]), int(info["pid"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
        arranque = info.get("procStart")
        huella = procesos.huella(pid)
        # Sin su arranque —las fichas de una versión vieja—, que al menos el
        # número lo siga teniendo un Claude y no un `bash` que lo heredó.
        viva = bool(huella) and (str(arranque) == huella["arranque"] if arranque is not None
                                 else bool(re.match(rb"claude|node|MainThread", _bytes(PROC / str(pid) / "comm"))))
        previa = salida.get(sid)
        if previa and previa["viva"] and not viva:
            continue
        nombre = str(info.get("name") or "").strip() or (previa or {}).get("nombre")
        salida[sid] = {"pid": pid, "nombre": nombre, "viva": viva, "arranque": huella["arranque"] if viva else None,
                       "carpeta": str(info.get("cwd") or "")}
        if viva:
            salida[sid].update(estado=str(info.get("status") or ""), entrada=str(info.get("entrypoint") or ""), lo_llamo_el=info.get("nameSource") == "user", estado_desde=_de_ms(info.get("statusUpdatedAt")), abierta_desde=_de_ms(info.get("startedAt")))
    return salida


def _de_ms(valor: Any) -> str | None:
    try:
        return datetime.fromtimestamp(valor / 1000, timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


# ── Cuánto gasta ─────────────────────────────────────────────────────────────

#: La lectura anterior, para el procesador: su gasto sólo se sabe comparando
#: dos. Más vieja que `_COMPARAR_S` no vale: sería la media de hace un rato.
#: Y más cerca que `_SEPARAR_S`, tampoco: sería ruido.
_antes: dict[str, Any] = {}
_COMPARAR_S, _SEPARAR_S = 30, 1


def _de_cada_sesion(todos: dict[int, dict[str, Any]], sesiones: dict[str, dict[str, Any]]) -> dict[str, set[int]]:
    """Los procesos de cada sesión viva: su Claude, lo que cuelga de él y lo
    que lanzó y se quedó suelto, también antes de un `/clear`. Un Claude que
    lanzó otro Claude carga con los dos: lo que gasta es de quien lo pidió."""
    vivas = {s["pid"]: sid for sid, s in sesiones.items() if s["viva"]}
    hijos: dict[int, list[int]] = {}
    salida: dict[str, set[int]] = {sid: set() for sid in vivas.values()}
    for p in todos.values():
        hijos.setdefault(p["padre"], []).append(p["pid"])
        sid = None if _es_tmux(p) else _sesion_de(p, sesiones, vivas)
        if sid in salida:
            salida[sid].add(p["pid"])
    for claude, sid in vivas.items():
        vistos, faltan = set(), [claude]
        while faltan:
            pid = faltan.pop()
            if pid in todos and pid not in vistos:
                vistos.add(pid)
                faltan += hijos.get(pid, [])
        salida[sid] |= vistos
    return salida


def _gasto(todos: dict[int, dict[str, Any]], grupos: dict[str, set[int]]) -> tuple[dict[str, dict[str, float]], dict[str, float]]:
    """Lo que gastó cada grupo y el equipo entero desde la lectura anterior:
    `cpu`, en tanto por ciento de todo el procesador, y `lee` y `escribe`, en
    bytes por segundo. Vacíos si no hay con qué comparar.

    `gastado` lleva lo suyo y lo de sus hijos ya recogidos, así que lo de una
    orden que nació y murió entre dos lecturas aparece en su padre. A cambio,
    cuando muere una que ya se había contado, el padre la suma entera: se le
    descuenta lo que llevaba."""
    momento = time.monotonic()
    if _antes and momento - _antes["cuando"] < _SEPARAR_S:
        return {}, {}
    tiempos = [int(x) for x in _bytes(PROC / "stat").split(b"\n", 1)[0].split()[1:9]]
    clave = {p["pid"]: (p["pid"], p["arranque"]) for p in todos.values()}
    previa = dict(_antes)
    _antes.clear()
    _antes.update(cuando=momento, total=sum(tiempos), libre=sum(tiempos[3:5]),
                  gasto={clave[p["pid"]]: (p["gastado"], *p["disco"]) for p in todos.values()}, disco=_disco_total(),
                  padre={clave[p["pid"]]: clave.get(p["padre"]) for p in todos.values()},
                  grupos={k: {clave[pid] for pid in pids} for k, pids in grupos.items()})
    if not previa or momento - previa["cuando"] > _COMPARAR_S or _antes["total"] <= previa["total"]:
        return {}, {}
    total, segundos = _antes["total"] - previa["total"], momento - previa["cuando"]

    def lo_recogio_otro_del_grupo(c, grupo) -> bool:
        vistos = set()
        while c is not None and c not in vistos:
            vistos.add(c)
            c = previa["padre"].get(c)
            if c in grupo:
                return True
        return False

    def de(k: str) -> dict[str, float]:
        ahora_ = _antes["grupos"][k]
        recogidos = [c for c in previa["grupos"].get(k, set()) - _antes["gasto"].keys() if lo_recogio_otro_del_grupo(c, ahora_)]
        cpu, lee, escribe = (
            max(0, sum(_antes["gasto"][c][i] - previa["gasto"].get(c, (0, 0, 0))[i] for c in ahora_)
                - sum(previa["gasto"][c][i] for c in recogidos)) for i in range(3))
        return {"cpu": round(min(100, cpu / total * 100), 1), "lee": round(lee / segundos), "escribe": round(escribe / segundos)}

    lee, escribe = (max(0, round((a - b) / segundos)) for a, b in zip(_antes["disco"], previa["disco"]))
    return {k: de(k) for k in grupos}, {
        "cpu": round((1 - (_antes["libre"] - previa["libre"]) / total) * 100, 1), "lee": lee, "escribe": escribe}


# ── La puerta ────────────────────────────────────────────────────────────────


def _medir() -> dict[str, Any]:
    from . import maquina, semana

    todos, ajenos = _procesos()
    abiertas = sesiones()
    cosas = armar(todos, abiertas, time.time())
    grupos = _de_cada_sesion(_marcar(todos, {s["pid"]: k for k, s in abiertas.items() if s["viva"]}), abiertas)
    gasto, equipo = _gasto(todos, grupos)
    nada = {"cpu": None, "lee": None, "escribe": None}
    memoria = {p: _memoria_kb(PROC / str(p)) for p in {*(p for c in cosas for p in c["pids"]), *(p for g in grupos.values() for p in g)}}

    def suma(pids) -> int | None:
        partes = [memoria[p] for p in pids]
        # Una suma a la que le falta un trozo no es la suma (regla dura 13).
        return None if not partes or None in partes else round(sum(partes) / 1024)

    for c in cosas:
        c["ram_mb"] = suma(c.pop("pids"))
    ram = {m.clave: m.valor for m in maquina.memoria_y_carga()}
    uso, libre = ram["memoria.uso"], ram["memoria.libre"]
    return {"cosas": cosas, "ajenos": sorted(ajenos or ()), "puertos_leidos": ajenos is not None, "medido_en": ahora(),
            "sesiones": {sid: {**s, "ram_mb": suma(grupos[sid]), **gasto.get(sid, nada)}
                         for sid, s in abiertas.items() if s["viva"]},
            "maquina": {"ram": round(uso, 1), "ram_total_mb": round(libre / max(0.001, 1 - uso / 100) * 1024),
                        **(equipo or nada), "semana": round(va[0]) if (va := semana.uso()) else None},
            "wsl": maquina.en_wsl()}


def leer() -> dict[str, Any]:
    """`{"cosas", "ajenos", "medido_en"}`.

    De cada cosa: `clave`, `tipo` (servidor, navegador, script), `tecnologia`,
    `nombre`, `puertos`, `procesos`, `ram_mb` (None si no se pudo medir),
    `desde`, `sesion` y si sigue abierta (`sesion_viva`, `sesion_nombre`),
    `servicio` de systemd si no es de una sesión, `en_tmux` si corre en una
    ventana de terminal, `lanzador`, `carpeta` (una ruta: no la enseñes fuera
    de la máquina) y `huella`. `ajenos` son puertos abiertos por algo que no
    se puede mirar: de otro usuario, o protegido.
    Lanza `NoSePuede` donde no hay `/proc`."""
    # De uno en uno: dos a la vez medirían dos veces, y el procesador de la
    # segunda saldría de comparar con hace un instante.
    with _cerrojo:
        return json.loads(json.dumps(recordar.por_tiempo("recursos.leer", _medir, RECORDAR_S)))


def de_sesiones(desde_mb: int) -> dict[str, dict[str, Any]]:
    """`{sesión: {"nombre", "mb", "swap", "cosas"}}`: la memoria que ocupa de verdad cada
    una con todo lo suyo, cuánta de ella está en el disco, y en qué se le va. Para vigilar (536), en el latido: a
    las que seguro no llegan a `desde_mb` no se les mira más. Lo que no se deja
    leer cuenta como cero, así que la cifra es un mínimo."""
    todos, vivas, cosas = _foto()
    abiertas = sesiones()
    salida = {}
    for sid, pids in _de_cada_sesion(todos, {s: x for s, x in abiertas.items() if x["pid"] in vivas}).items():
        mucho, suyas = [_suya_como_mucho_kb(PROC / str(p)) for p in pids], []
        mb, swap = (sum(x[i] for x in mucho) // 1024 for i in (0, 1))
        if mb >= desde_mb:
            memoria = {p: _suya_kb(PROC / str(p)) for p in pids}
            mb = sum(memoria.values()) // 1024
            suyas = [{"clave": c["clave"], "nombre": _nombre_y_puerto(c), "tipo": c["tipo"], "mb": sum(memoria.get(p, 0) for p in c["pids"]) // 1024}
                     for c in cosas.values() if c["sesion"] == sid]
        salida[sid] = {"nombre": abiertas[sid].get("nombre"), "carpeta": abiertas[sid].get("carpeta") or "", "mb": mb, "swap": min(mb, swap), "cosas": suyas}
    return salida


# ── Apagar y dejar, que sólo lo decide el dueño ──────────────────────────────

#: Cuánto se espera a que se vaya tras pedírselo, y cuánto después a ver si
#: alguien lo vuelve a levantar.
ESPERA_S, VUELVE_S = 4, 0.4


class NoSeApaga(ValueError):
    """Esto no se apaga desde aquí, y por qué."""


def _foto() -> tuple[dict[int, dict[str, Any]], dict[int, str], dict[str, dict[str, Any]]]:
    """Los procesos de ahora mismo, los Claude vivos y las cosas por su clave.
    Sin lo recordado: con lo de hace tres segundos no se manda una señal."""
    crudos, _ = _procesos()
    abiertas = sesiones()
    vivas = {s["pid"]: sid for sid, s in abiertas.items() if s["viva"]}
    cosas = armar(crudos, abiertas, time.time() + MINIMO_S)
    return _marcar(crudos, vivas), vivas, {c["clave"]: c for c in cosas}


def _nombre_y_puerto(c: dict[str, Any]) -> str:
    return c["nombre"] + (f" :{c['puertos'][0]}" if c["puertos"] else "")


def _alcance(clave: str, todo: bool, foto) -> dict[str, Any]:
    """A quién le llegaría la señal y qué más caería, o `NoSeApaga`.

    Se comprueba lo que recibe la señal **y todo lo que cuelga de ello**: quien
    termina suele llevarse a sus hijos, y ahí dentro puede haber un Claude o
    algo de un proyecto que no se toca."""
    todos, vivas, cosas = foto
    cosa = cosas.get(clave)
    if cosa is None:
        pid, _, arranque = str(clave).partition(":")
        if pid.isdecimal() and procesos.vivo({"pid": int(pid), "arranque": arranque}):
            raise NoSeApaga("Ha cambiado desde que lo viste: míralo otra vez.")
        raise LookupError(clave)
    if todo:
        raiz = int((cosa["lanzador_clave"] or clave).split(":")[0])
        objetivo = {p["pid"] for p in todos.values() if p["pid"] == raiz or _cuelga(p, {raiz}, todos)}
    else:
        objetivo = set(cosa["pids"])
    caen = {p["pid"] for p in todos.values() if p["pid"] in objetivo or _cuelga(p, objetivo, todos)}
    vedados = _vedados()
    for pid in caen:
        _comprobar_que_se_puede(todos[pid], vivas, todos, vedados)
    otras = [c for c in cosas.values() if c["clave"] != clave and c["huella"]["pid"] in caen]
    # Lo que cae sin ser otra cosa de la lista: dos guiones de una misma orden
    # salen juntos en ella, y aquí se nombra cada uno.
    # Contados: dos `servidor.py` de carpetas distintas se llaman igual.
    caidos = _contados(caen, todos)
    dichos = Counter([cosa["lanzador"] or ""])
    for c in (cosa, *(c for c in otras if c["clave"] != cosa["lanzador_clave"])):
        suyos = [n for n in (_como_se_dice(todos[pid]) for pid in c["pids"]) if n]
        dichos[c["nombre"] if c["nombre"] in suyos else suyos[0] if suyos else ""] += 1
    dentro = [n if veces == 1 else f"{n} (son {veces})" for n, veces in sorted(caidos.items()) if veces > dichos[n]]
    # De arriba abajo: si se fuera antes el hijo, quien lo sostiene lo repondría.
    orden = sorted(objetivo, key=lambda pid: (sum(1 for _ in _ancestros(todos[pid], todos)), pid))
    return {"cosa": cosa, "otras": [*(_nombre_y_puerto(c) for c in otras if c["clave"] != cosa["lanzador_clave"]), *dentro],
            "huellas": [{"pid": pid, "arranque": todos[pid]["arranque"]} for pid in orden],
            # Lo que se confirma. Si al pulsar es otra, no era esto. De lo que
            # hay dentro va el nombre y no el pid: un bucle que relanza lo
            # mismo cambiaría de firma a cada vuelta.
            # Lo que cae y lo que lo sostiene, para no llevarse lo que él dejó.
            "toca": {_clave(p) for pid in caen for p in (todos[pid], *_sostienen(todos[pid], todos))},
            "firma": " ".join(sorted([clave, *(c["clave"] for c in otras), *(f"{n}×{veces}" for n, veces in caidos.items())]))}


def _clave(p: dict[str, Any]) -> str:
    return f"{p['pid']}:{p['arranque']}"


def _sostienen(p: dict[str, Any], todos: dict[int, dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """De quién cuelga dentro de lo que abrió su sesión, sin llegar a Claude ni a tmux."""
    for a in _ancestros(p, todos):
        if a["sesion"] != p["sesion"] or _es_tmux(a) or a["tecnologia"][0] == "Claude Code":
            return
        yield a


def _contados(pids: set[int], todos: dict[int, dict[str, Any]]) -> Counter:
    """Cuántas veces corre cada programa. Los hijos que se llaman como su padre
    son él mismo repartido (los de Chrome, los de un servidor con varios)."""
    nombres = {pid: _como_se_dice(todos[pid]) for pid in pids}
    return Counter(n for pid, n in nombres.items() if n and nombres.get(todos[pid]["padre"]) != n)


def _como_se_dice(p: dict[str, Any]) -> str:
    """El guion que corre, o qué es. Vacío si sólo da paso a otro: `bash -c`,
    `timeout`."""
    if _guion_de(p) or _programa(p) in _ENVOLTORIOS:
        return _guion_de(p) or ""
    return p["tecnologia"][0] if p["tecnologia"][0] != "Otro" else _programa(p)


def _cuelga(p: dict[str, Any], de: set[int], todos: dict[int, dict[str, Any]]) -> bool:
    return any(a["pid"] in de for a in _ancestros(p, todos))


def plan_de_apagado(clave: str) -> dict[str, Any]:
    """Qué pasaría al apagar una cosa, para preguntarlo antes: `{"lanzador",
    "uno", "todo"}`. Cada uno, `{"firma", "otras"}` con lo que caería además; o
    None si así no se puede. Lanza `NoSeApaga` si no se puede de ninguna."""
    foto = _foto()
    try:
        uno = _alcance(clave, False, foto)
    except LookupError:
        raise NoSeApaga("Ya no está encendido.") from None
    todo = None
    if uno["cosa"]["lanzador"] or uno["otras"]:
        try:
            todo = _alcance(clave, True, foto)
        except NoSeApaga:
            pass          # se ofrece sólo lo que sí se puede

    def visto(a):
        return a and {"firma": a["firma"], "otras": a["otras"]}

    return {"lanzador": uno["cosa"]["lanzador"], "uno": visto(uno), "todo": visto(todo)}


def apagar(clave: str, *, firma: str, todo: bool = False, respetar: Iterable[str] = ()) -> dict[str, Any]:
    """Pide que termine una cosa encendida: `{"apagado", "nombre", "libres", "motivo"}`.

    🔴 Sólo el botón del dueño, y lo que él confirmó (decisión 526), o la
    vigilancia que él encendió (536), que pasa en `respetar` las claves que no
    pueden caer: las que él dijo que se quedan. `firma` es
    la de `plan_de_apagado`, y si al pulsar caería otra cosa, no se apaga nada.
    `clave` lleva el pid y su arranque, y la señal va por un descriptor del
    proceso (`pidfd`) comprobado con ese arranque, así que un número que ya es
    de otro no recibe nada.

    Con `todo`, también el guion que lo sostiene y lo que cuelga de él: apagar
    sólo lo de abajo puede no servir, porque lo vuelve a levantar.

    SIGTERM y nada más: quien no se va, sigue, y se dice. Matarlo a la fuerza
    puede dejarle un archivo a medias, y eso no lo decide un botón."""
    try:
        a = _alcance(clave, todo, _foto())
    except LookupError:
        return {"apagado": True, "nombre": "", "libres": [], "motivo": "Ya no estaba encendido."}
    if a["firma"] != firma:
        raise NoSeApaga("Ha cambiado lo que se apagaría: míralo otra vez.")
    if a["toca"] & set(respetar):
        raise NoSeApaga("Se llevaría algo que dijiste que se queda.")
    for h in a["huellas"]:
        _pedir_que_termine(h)
    fin = time.monotonic() + ESPERA_S
    while any(map(procesos.vivo, a["huellas"])) and time.monotonic() < fin:
        time.sleep(0.05)
    recordar.soltar("recursos.leer")
    cosa, apagado = a["cosa"], not any(map(procesos.vivo, a["huellas"]))
    libres, motivo = [], "" if apagado else "Se le pidió que terminara y sigue encendido."
    if apagado and cosa["puertos"]:
        time.sleep(VUELVE_S)
        abiertos = {n for n, _ in (_escuchan(PROC) or {}).values()}
        libres = [n for n in cosa["puertos"] if n not in abiertos]
        siguen = [n for n in cosa["puertos"] if n in abiertos]
        if siguen:
            motivo = f"Se apagó, pero el puerto {siguen[0]} sigue abierto: algo lo volvió a levantar o lo comparte."
    return {"apagado": apagado, "nombre": cosa["nombre"], "libres": libres, "motivo": motivo}


def _vedados() -> list[tuple[str, str]]:
    """`(carpeta, proyecto)` de lo que no se toca nunca (regla dura 7), tal como
    está escrita y resuelta: `/proc` da la ruta real, y la declarada puede ser
    un enlace. Lo que no se puede leer cierra: «no sé» no es «ninguno»."""
    from . import registry

    try:
        return [(forma, p.nombre) for p in registry.cargar(estricto=True) if p.guardrail == "never"
                for r in p.todas_las_rutas() for forma in {str(r).rstrip("/"), os.path.realpath(r)} if forma]
    except Exception as exc:  # noqa: BLE001 — cualquier fallo es «no sé»
        raise NoSeApaga("No se pudo leer el registro de proyectos, así que no se sabe si se puede tocar.") from exc


def _comprobar_que_se_puede(p: dict[str, Any], vivas: dict[int, str], todos: dict[int, dict[str, Any]],
                            vedados: list[tuple[str, str]]) -> None:
    from . import config

    if p["pid"] in vivas or p["tecnologia"][0] == "Claude Code" or _es_tmux(p):
        raise NoSeApaga("Dentro hay una sesión de Claude Code o de tmux: ciérrala desde su ventana.")
    if p["servicio"] and not p["sesion"]:
        raise NoSeApaga(f"Es el servicio «{p['servicio']}» del sistema, que volvería a arrancar solo.")
    # El hub: este proceso, de quien cuelga, y sus otros servicios, que sin
    # systemd (`arrancar.sh`) son procesos sueltos como cualquiera.
    raiz = str(config.RAIZ_REPO)
    if (p["pid"] == os.getpid() or (os.getpid() in todos and p["pid"] in (a["pid"] for a in _ancestros(todos[os.getpid()], todos)))
            or (any(m == "-m" and a.startswith("hub.") for m, a in zip(p["argumentos"], p["argumentos"][1:]))
                and (p["carpeta"] == raiz or p["argumentos"][0].startswith(raiz + "/")))):
        raise NoSeApaga("De eso depende el propio hub.")
    carpeta = (p["carpeta"] or "").removesuffix(" (deleted)")
    if not carpeta:
        raise NoSeApaga("No se pudo saber de qué proyecto es.")
    # Dónde corre y qué se le pasó: `python /vedado/servidor.py` lanzado desde
    # otra carpeta también es de ese proyecto.
    # También por un enlace, por una ruta relativa o dentro de `--dir=…`.
    trozos = {t for a in p["argumentos"] for t in (a, *re.split(r"[\s'\"=;|&<>():,]+", a)) if t}
    trozos |= {t[2:] for t in trozos if re.match(r"-\w.", t)}          # `-C/su/carpeta`
    # Y el programa mismo, que por el PATH llega sin su ruta.
    for sitio in (carpeta, p.get("ejecutable") or "", *trozos, *(os.path.realpath(os.path.join(carpeta, t)) for t in trozos)):
        for vedada, nombre in vedados:
            if _es_de(sitio, vedada):
                raise NoSeApaga(f"Es de «{nombre}», que tiene puesto «no tocar nunca».")


_pedir_que_termine = procesos.pedir_que_termine


def quedarse(con: sqlite3.Connection, clave: str, si: bool = True) -> None:
    """El dueño decide que algo encendido se queda, o que ya no."""
    pid, _, arranque = str(clave).partition(":")
    if si:
        if not pid.isdigit() or not procesos.vivo({"pid": int(pid), "arranque": arranque}):
            raise ValueError("Ya no está encendido.")
        con.execute("INSERT OR IGNORE INTO encendido_queda (clave, cuando) VALUES (?, ?)", (clave, ahora()))
    else:
        con.execute("DELETE FROM encendido_queda WHERE clave = ?", (clave,))
        con.execute("DELETE FROM encendido_sosten WHERE de = ?", (clave,))
    repasar_marcas(con)
    con.commit()


#: Por marca, la última vez que se vio viva: qué corría y qué más había, con de
#: qué colgaba cada cosa. En memoria y sin salir de aquí: lleva argumentos.
_habia: dict[str, tuple[list[str], dict[str, set[str]]]] = {}


def repasar_marcas(con: sqlite3.Connection, pasar: bool = False) -> None:
    """Pone al día lo que él marcó: apunta de qué cuelga y quita lo que ya no vive.

    Con `pasar` (el latido, que mira seguido), la marca va al proceso nuevo cuando
    algo se recarga: uno que no existía mientras lo marcado vivía, que corre
    exactamente lo mismo y cuelga de lo más cercano que lo sostenía, sin que de
    ahí falte nada más ni haya otro candidato u otra marca que lo reclame. 🔴 Ante la duda no se pasa: nada de lo que cuelga de ahí se cierra
    solo, y una marca en el sitio equivocado acabaría cerrando lo que él dejó."""
    marcas = se_quedan(con)
    if not marcas:
        return
    todos, _, cosas = _foto()
    vivos = {_clave(p) for p in todos.values()}

    def cuelga_de(c: dict[str, Any]) -> set[str]:
        return {_clave(p) for pid in c["pids"] if pid in todos for p in (todos[pid], *_sostienen(todos[pid], todos))} - {c["clave"]}

    def apuntar(k: str) -> None:
        con.executemany("INSERT OR IGNORE INTO encendido_sosten (clave, de) VALUES (?, ?)", [(p, k) for p in cuelga_de(cosas[k])])

    def quitar(k: str) -> None:
        con.execute("DELETE FROM encendido_queda WHERE clave = ?", (k,))
        con.execute("DELETE FROM encendido_sosten WHERE de = ?", (k,))
        _habia.pop(k, None)

    for k in marcas & cosas.keys():
        apuntar(k)
        if pasar:
            _habia[k] = (todos[cosas[k]["huella"]["pid"]]["argumentos"], {n: cuelga_de(c) for n, c in cosas.items() if n != k})
    de_quien: dict[str, list[str]] = {}
    for k in marcas - cosas.keys():
        sostenes = {f["clave"] for f in con.execute("SELECT clave FROM encendido_sosten WHERE de = ?", (k,))} & vivos
        if k in vivos:
            # Vive, pero dejó de ser la cabeza: algo que ya era suyo abrió su puerto.
            de_quien.setdefault(k, []).append(k)
        elif sostenes:          # el más cercano es el que nació más tarde
            de_quien.setdefault(max(sostenes, key=lambda c: int(c.split(":")[1])), []).append(k)
        else:
            quitar(k)
    for sosten, (k, *mas) in de_quien.items() if pasar else ():
        if mas or k not in _habia:
            continue
        corria, habia = _habia[k]
        if k in vivos:
            suyos = {f["clave"] for f in con.execute("SELECT clave FROM encendido_sosten WHERE de = ?", (k,))}
            nuevas = [n for n, c in cosas.items() if n in suyos and n not in habia and k in cuelga_de(c)]
        elif any(sosten in de and n not in cosas for n, de in habia.items()):
            continue
        else:
            nuevas = [n for n, c in cosas.items() if n not in marcas and n not in habia and sosten in cuelga_de(c)
                      and todos[c["huella"]["pid"]]["argumentos"] == corria]
        if len(nuevas) == 1:
            con.execute("INSERT OR IGNORE INTO encendido_queda (clave, cuando) SELECT ?, cuando FROM encendido_queda WHERE clave = ?", (nuevas[0], k))
            apuntar(nuevas[0])
            quitar(k)


def se_quedan(con: sqlite3.Connection) -> set[str]:
    """Lo que él marcó."""
    return {f["clave"] for f in con.execute("SELECT clave FROM encendido_queda")}


def no_caen(con: sqlite3.Connection) -> set[str]:
    """Lo que marcó y lo que lo sostiene: lo que `vigilancia` no puede cerrar."""
    return se_quedan(con) | {f["clave"] for f in con.execute("SELECT clave FROM encendido_sosten")}


def vedada(carpeta: str) -> str | None:
    """El proyecto «no tocar nunca» de esa carpeta, o None. Lanza `NoSeApaga` si
    no se puede saber."""
    return next((nombre for ruta, nombre in _vedados() for c in (carpeta, os.path.realpath(carpeta)) if _es_de(c, ruta)), None)


def _es_de(sitio: str, ruta: str) -> bool:
    return bool(re.search(re.escape(ruta) + r"(?![\w.\-])", sitio))


def puerto(con: sqlite3.Connection, n: int) -> dict[str, Any]:
    """Quién usa un puerto: `{"puerto", "estado", "cosa", "otro", "medido_en"}`.

    `estado` es «ocupado», «libre», «libre-aquí» o «no-se-sabe». Con WSL, un
    puerto que ocupa Windows no se nota desde Linux ni intentando abrirlo
    (medido el 22-dic con el de Minecraft): «libre» exige haber mirado los dos
    lados, y de Windows es lo que vio el ciclo lento en `medido_en`. `otro`
    dice quién lo tiene cuando no es un proceso de aquí."""
    from . import recursos_lentos, servicios

    n = int(n)
    if not 1 <= n <= 65535:
        raise ValueError("un puerto va de 1 a 65535")
    datos, fuera = leer(), recursos_lentos.windows(con)
    r = {"puerto": n, "cosa": next((c for c in datos["cosas"] if n in c["puertos"]), None),
         "otro": "", "medido_en": fuera["medido_en"] if fuera else None}
    if not r["cosa"]:
        contenedor = next((c["contenedor"] for c in servicios.encendidos(con) if n in c["puertos"]), None)
        r["otro"] = (f"el contenedor {contenedor}" if contenedor
                     else f"{fuera['puertos'][n]}, en Windows" if fuera and n in fuera["puertos"]
                     else "algo que el hub no puede ver: de otro usuario del sistema, o protegido" if n in datos["ajenos"] else "")
    r["estado"] = ("ocupado" if r["cosa"] or r["otro"] else "no-se-sabe" if not datos["puertos_leidos"]
                   else "libre-aquí" if datos["wsl"] and not (fuera and fuera["vigente"]) else "libre")
    return r


# ── La terminal ──────────────────────────────────────────────────────────────


def _de_quien(c: dict[str, Any]) -> str:
    if c["servicio"]:
        return f"servicio {c['servicio']}"
    if not c["sesion"]:
        return "en una terminal" if c["en_tmux"] else "sin dueño conocido"
    nombre = c["sesion_nombre"] or c["sesion"][:8]
    return nombre if c["sesion_viva"] else f"{nombre} (cerrada)"


def _linea(c: dict[str, Any]) -> str:
    puertos = " ".join(f":{p}" for p in c["puertos"]) or "-"
    ram = f"{c['ram_mb']} MB" if c["ram_mb"] is not None else "?"
    horas = (time.time() - datetime.fromisoformat(c["desde"]).timestamp()) / 3600
    edad = f"{horas / 24:.0f} d" if horas >= 48 else f"{horas:.0f} h" if horas >= 1 else f"{horas * 60:.0f} min"
    return f"{c['tipo']:<10} {c['nombre'][:32]:<32} {puertos:<14} {ram:>8} {edad:>7}  {_de_quien(c)}"


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m hub.recursos", description="Qué hay encendido y quién lo abrió.")
    sub = p.add_subparsers(dest="orden", required=True)
    li = sub.add_parser("lista", help="lo que dejó encendido una sesión de Claude Code")
    li.add_argument("--todo", action="store_true", help="también los servicios y lo que no tiene dueño")
    pu = sub.add_parser("puerto", help="quién usa un puerto")
    pu.add_argument("numero", type=int)
    de = sub.add_parser("declarar", help="para qué es algo que abrió esta sesión, o por qué se queda")
    cual = de.add_mutually_exclusive_group(required=True)
    cual.add_argument("--puerto", type=int)
    cual.add_argument("--guion", help="el nombre con que sale en `lista`")
    de.add_argument("--para-que", default="")
    de.add_argument("--se-queda", default="", metavar="MOTIVO")
    args = p.parse_args(argv)
    try:
        return _puerto(args.numero) if args.orden == "puerto" else _declarar(args) if args.orden == "declarar" else _lista(args.todo)
    except (ValueError, LookupError, NoSePuede) as exc:
        print(exc, file=sys.stderr)
        return 2


def _puerto(n: int) -> int:
    from . import db

    con = db.abrir()
    try:
        r = puerto(con, n)
    finally:
        con.close()
    if r["cosa"]:
        print(_linea(r["cosa"]))
    elif r["estado"] == "ocupado":
        print(f"El {n} lo usa {r['otro']}.")
    elif r["estado"] == "no-se-sabe":
        print("No se pudo leer qué puertos hay abiertos.")
    elif r["estado"] == "libre-aquí":
        print(f"Nadie usa el {n} aquí. De Windows no se sabe ahora mismo.")
    else:
        hace = f" En Windows se miró hace {_minutos(r['medido_en'])} min." if r["medido_en"] else ""
        print(f"El {n} está libre.{hace}")
    return 0


def _declarar(args: argparse.Namespace) -> int:
    from . import db, declarado

    sesion = os.environ.get("CLAUDE_CODE_SESSION_ID", "")
    if not sesion:
        raise ValueError("esto lo dice una sesión de Claude Code de lo que abrió ella")
    con = db.abrir()
    try:
        c = declarado.decir(con, sesion, puerto=args.puerto, guion=args.guion or "", para_que=args.para_que, se_queda=args.se_queda)
    finally:
        con.close()
    print(f"Apuntado: {_nombre_y_puerto(c)}.")
    return 0


def _lista(todo: bool) -> int:
    datos = leer()
    for c in datos["cosas"]:
        if c["sesion"] or todo:
            print(_linea(c))
    return 0


def _minutos(iso: str) -> int:
    return max(0, round((time.time() - datetime.fromisoformat(iso).timestamp()) / 60))


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
