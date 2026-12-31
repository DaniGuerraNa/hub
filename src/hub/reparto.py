"""Cuánta máquina le deja el dueño a Claude: RAM e hilos (C-0604, decisión 530).

Todas las sesiones que abre su lanzador viven en un mismo grupo de systemd,
`claude.slice`. Aquí se guarda lo que él decide para ese grupo y se hace
cumplir. Vale al momento, con las sesiones en marcha, y se quita igual. Quien no
tiene un lanzador así tampoco tiene el grupo: lo crea el hub al decidir el primer
tope o al encender «Voy a jugar», y nunca antes (`asegurar_grupo`, 547).

- **RAM**: `MemoryHigh`. Al llegar, el kernel recupera memoria y frena a quien
  pide más; no mata a nadie. El tope que sí mata (`MemoryMax`) es del lanzador
  y no se toca.
- **Hilos**: `CPUQuota`. Es cuánto procesador a la vez, no cuáles: 16 hilos son
  16 de los que haya libres.

🔴 El lanzador vuelve a escribir su propio tope de RAM **cada vez que abre una
sesión**. Por eso el latido del hub compara y lo repone (`cumplir`): lee dos
archivos y sólo llama a systemd si algo cambió.

Debajo de ese total, el dueño reparte la RAM por equipos y sesiones en el
organigrama (`guardar`): un equipo no pasa del total ni sus sesiones de lo del
equipo. Quien no tiene una fija recibe su
parte de lo que hay, y `hub.vigilancia` mira que se respete (536). La prioridad del equipo sí se cumple (`pesar`): cuando falta
procesador, a sus sesiones les toca más o menos parte; si sobra, no se nota.

La que se abrió sin el lanzador —desde un slot, a mano— entra en el siguiente
latido (`recoger`, 540), y también lo que una lanzó en un grupo suelto (541). Quedan fuera, y `estado` las cuenta, las del propio hub
y las que él abrió a propósito sin límite.
"""

from __future__ import annotations

import hashlib
import os
import pwd
import re
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import config, db, equipos, procesos, semana

GRUPO = "claude.slice"
TODO = "todo"
#: Menos que esto no da para una sesión trabajando; en una máquina pequeña, la mitad.
MINIMO_MB = 4096
#: Al quitar el tope, lo que pone el lanzador: el 90 % de su máximo.
DE_FABRICA = 0.9
#: Lo que se le deja libre a Windows al contar lo que cabe.
MARGEN_PC_MB = 1024

#: Prioridad del equipo → `CPUWeight`. 100 es lo de siempre: sin equipo, eso.
PESOS = {3: 300, 2: 100, 1: 30}

#: Tras un fallo de systemd no se le insiste en cada latido. Cada cosa con su
#: espera: que falte el control del procesador no deja sin reponer la RAM.
_espera, _espera_peso, _espera_grupo = ({"hasta": 0.0, "fallos": 0} for _ in range(3))


class NoSePuede(ValueError):
    """No se puede poner, y por qué."""


class Apretado(NoSePuede):
    """Se puede, pero Claude ya usa más que eso: que lo confirme."""


def _carpeta() -> Path:
    uid = os.getuid()
    return Path(f"/sys/fs/cgroup/user.slice/user-{uid}.slice/user@{uid}.service/{GRUPO}")


def _leer(nombre: str) -> str:
    try:
        return (_carpeta() / nombre).read_text(encoding="ascii").strip()
    except OSError:
        return ""


def _mb(nombre: str) -> int | None:
    """None: sin límite, o no se pudo leer."""
    valor = _leer(nombre)
    return round(int(valor) / 1024**2) if valor.isdecimal() else None


def _hilos_puestos() -> int | None:
    cuota, _, periodo = _leer("cpu.max").partition(" ")
    return round(int(cuota) / int(periodo)) if cuota.isdecimal() and periodo.isdecimal() else None


def _usa_mb() -> int | None:
    """Lo que ocupa de verdad. `memory.current` cuenta también los archivos
    guardados por si acaso, que se sueltan solos: medido, una sesión marcaba
    9,1 GB y ocupaba 0,45."""
    campos = dict(x.split(" ", 1) for x in _leer("memory.stat").splitlines() if " " in x)
    try:
        return round((int(campos["anon"]) + int(campos["shmem"])) / 1024**2)
    except (KeyError, ValueError):
        return None


def total_mb() -> int:
    return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024**2)


def minimo_mb(total: int) -> int:
    return max(1024, min(MINIMO_MB, total // 2))


def _controles() -> set[str]:
    """Qué le deja repartir el sistema a su usuario."""
    try:
        return set((_carpeta().parent / "cgroup.controllers").read_text(encoding="ascii").split())
    except OSError:
        return {"memory", "cpu"} if _carpeta().is_dir() else set()


def puede_hilos() -> bool:
    """Si aquí se puede limitar el procesador. En Ubuntu 22.04 (systemd 249), de
    fábrica, no: a su usuario sólo le deja la memoria. Y systemd no avisa: acepta el
    cambio y no hace nada."""
    return "cpu" in _controles()


SIN_HILOS = "En este Linux no se pueden limitar los hilos: el sistema sólo deja la memoria."


def _ram_no(maximo: int) -> str:
    """Por qué en esta máquina no cabe un tope de RAM, o vacío."""
    return "" if maximo // 1024 > -(-minimo_mb(maximo) // 1024) else \
        f"Esta máquina tiene {maximo / 1024:.1f} GB: con un tope menor, Claude no podría trabajar.".replace(".", ",", 1)


def _porque_no() -> str:
    """Por qué no se podría crear el grupo aquí, o vacío."""
    return "" if "memory" in _controles() and procesos.puede_desasir() else \
        "Aquí no se puede poner un tope: a este Linux le falta systemd de usuario, que es quien lo hace cumplir. El reparto y los avisos funcionan igual."


def asegurar_grupo() -> None:
    """Que exista el grupo al que se le ponen los límites (547). Lo llaman `poner` y
    «Voy a jugar», con el dueño delante; a las sesiones las mete `recoger`."""
    if _carpeta().is_dir():
        return
    no = _porque_no()
    if no:
        raise NoSePuede(no)
    if not procesos.abrir_grupo(GRUPO) or not _quedo(_carpeta().is_dir):
        raise NoSePuede("El sistema no aceptó el cambio, así que se queda como estaba.")


def limita_hilos() -> bool:
    """Si el grupo ya existe y tiene control del procesador: sólo entonces se puede
    decir de cuántos hilos no pasan."""
    return bool(_leer("cpu.max"))


def _ocupan_mb(sesiones: dict[str, dict[str, Any]] | None = None) -> int | None:
    """Lo que usan sus sesiones. Con lanzador nacen en el grupo y él lo sabe; sin él,
    lo que ocupaban al entrar no se cuenta ahí (540), y se suma sesión a sesión.
    `sesiones`, las de `recursos.leer`, si quien llama ya las midió."""
    from . import cupo, recursos

    if _mb("memory.max") is not None:
        return _usa_mb()
    if sesiones is not None:
        return sum(s.get("ram_mb") or 0 for s in sesiones.values() if s.get("viva", True) and not cupo.del_hub(s))
    suyas = {k for k, s in recursos.sesiones().items() if s["viva"] and not cupo.del_hub(s)}
    return sum(m["mb"] for k, m in recursos.de_sesiones(0).items() if k in suyas)


def tope_que_frena_mb(con: sqlite3.Connection) -> int | None:
    """El tope que él puso aquí, si está en vigor y no hay otro del lanzador: a sus
    sesiones nadie más se lo cuenta (547)."""
    ram = (_decidido(con) or {}).get("ram_mb")
    return ram if ram and _mb("memory.max") is None and _mb("memory.high") == ram else None


def _decidido(con: sqlite3.Connection, ambito: str = TODO) -> dict[str, int | None] | None:
    fila = con.execute("SELECT ram_mb, hilos FROM reparto WHERE ambito = ?", (ambito,)).fetchone()
    return dict(fila) if fila else None


VIGILAR = ("apagado", "avisar", "cerrar")


def vigilancia(con: sqlite3.Connection) -> str:
    """Qué hace el hub si una sesión se pasa de su RAM (`hub.vigilancia`, 536)."""
    f = con.execute("SELECT vigila FROM reparto WHERE ambito = ?", (TODO,)).fetchone()
    return f["vigila"] if f and f["vigila"] in VIGILAR else "avisar"


def poner_vigilancia(con: sqlite3.Connection, modo: str) -> None:
    if modo not in VIGILAR:
        raise equipos.NoVale("Eso no se entiende.")
    con.execute("INSERT INTO reparto (ambito, vigila) VALUES (?,?) ON CONFLICT (ambito) DO UPDATE SET vigila = excluded.vigila", (TODO, modo))


def _techo(pid: int) -> tuple[str, Path] | None:
    """El grupo propio de esa sesión, el que le hace su lanzador, y su carpeta."""
    try:
        m = re.search(rf"/({re.escape(GRUPO)}/(claude-techo-\d+\.scope))", Path(f"/proc/{pid}/cgroup").read_text(encoding="ascii"))
    except OSError:
        return None
    return (m[2], _carpeta() / m[2]) if m else None


def pesar(con: sqlite3.Connection) -> int:
    """Pone a cada sesión la parte de procesador que le toca por la prioridad
    de su equipo, y a la que no tiene, la de siempre. Va en el latido y tras
    cada cambio: leer cuesta un archivo por sesión, y a systemd sólo se le llama
    si algo cambió. Dice a cuántas."""
    from . import recursos

    if time.monotonic() < _espera_peso["hasta"] or not puede_hilos():
        return 0
    pesos = {f["sesion"]: PESOS[f["prioridad"]] for f in con.execute(
        "SELECT s.sesion, e.prioridad FROM equipo_sesion s JOIN equipo e ON e.id = s.equipo_id")}
    n = 0
    for sid, s in recursos.sesiones().items():
        techo = _techo(s["pid"]) if s["viva"] else None
        if not techo:
            continue
        if _peso(techo[1] / "cpu.weight") != pesos.get(sid, 100):
            quiere = pesos.get(sid, 100)
            if not procesos.limitar(techo[0], peso=quiere) or not _quedo(lambda r=techo[1] / "cpu.weight", q=quiere: _peso(r) == q):
                _fallo(_espera_peso)
            n += 1
    _espera_peso.update(hasta=0.0, fallos=0)
    return n


def _peso(ruta: Path) -> int:
    try:
        return int(ruta.read_text(encoding="ascii"))
    except (OSError, ValueError):
        return 100          # sin el archivo nadie se lo ha cambiado


def _quedo(esta: Callable[[], bool]) -> bool:
    """Si lo que aceptó systemd se ve ya puesto. En una máquina sin ese control
    dice que sí y no cambia nada: se cuenta como fallo, para no repetirlo en
    cada latido."""
    for _ in range(10):
        if esta():
            return True
        time.sleep(0.05)
    return False


def _fallo(espera: dict[str, float]) -> None:
    """Espera cada vez más antes de insistirle a systemd, y lo dice."""
    espera["fallos"] += 1
    espera["hasta"] = time.monotonic() + min(600, 20 * 2 ** espera["fallos"])
    raise OSError("systemd no aceptó el cambio; se vuelve a intentar más tarde")


#: Su escotilla: abierta así, se queda sin límite.
_SIN_LIMITE = (b"CLAUDE_SIN_TECHO=1", b"CLAUDE_SIN_SLICE=1")


def _cgroup(pid: int) -> str:
    try:
        return Path(f"/proc/{pid}/cgroup").read_text(encoding="ascii").strip().rpartition("::")[2]
    except OSError:
        return ""


def _sigue_al_salir() -> bool:
    """Si lo de su usuario sigue vivo sin nadie conectado (`loginctl enable-linger`)."""
    return Path("/var/lib/systemd/linger", pwd.getpwuid(os.getuid()).pw_name).exists()


def _de_ssh(pid: int) -> bool:
    return bool(re.search(r"/session-[^/]+\.scope", _cgroup(pid)))


def _suelta(s: dict[str, Any]) -> bool:
    """Si es una sesión suya, interactiva, que se quedó fuera sin querer."""
    from . import cupo

    donde = _cgroup(s["pid"])
    if cupo.del_hub(s) or s.get("entrada", "").startswith("sdk") or f"/{GRUPO}/" in donde or re.search(r"/claude-techo-\d+\.scope", donde):
        return False
    # 🔴 De un servicio no se saca a nadie: al reiniciarlo se quedaría huérfano.
    # Una pestaña de WSL sin tmux nace en `/init.scope`, y también se puede.
    if not re.match(r"/init\.scope|/user\.slice/", donde) or re.search(r"/(?!user@)[^/]+\.service(/|$)", donde):
        return False
    # 🔴 Ni de una conexión de SSH si lo de su usuario se apaga al salir: hoy un tmux
    # abierto ahí sobrevive, y dentro del grupo se cerraría con ella (547).
    if _de_ssh(s["pid"]) and not _sigue_al_salir():
        return False
    try:
        return os.stat(f"/proc/{s['pid']}").st_uid == os.getuid() and not any(v in _SIN_LIMITE for v in Path(f"/proc/{s['pid']}/environ").read_bytes().split(b"\0"))
    except OSError:
        return False


def _con_lo_suyo(pid: int) -> list[int]:
    """Ese proceso y los que cuelgan de él en su mismo grupo: lo que lanzó en
    uno propio se queda donde está."""
    donde, salen, faltan = _cgroup(pid), [], [pid]
    while faltan:
        p = faltan.pop()
        if _cgroup(p) == donde:
            salen.append(p)
        faltan += procesos.hijos(p) or []
    return salen


def recoger(con: sqlite3.Connection) -> int:
    """Mete en el grupo a la que se abrió sin el lanzador (540), en marcha y sin
    interrumpirla. Va en el latido, antes de `cumplir`: lo que ya ocupaba al
    entrar no cuenta para el tope, así que cuanto antes. Dice a cuántas.

    Sólo si el grupo limita algo —el lanzador, o él—, ya decidió un tope o está jugando:
    a quien no tiene lanzador ni ha pedido nada no se le toca una sesión, tampoco si
    crear el grupo se quedó a medias."""
    from . import recursos

    if time.monotonic() < _espera_grupo["hasta"]:
        return 0
    d = _en_vigor(con, _decidido(con) or {"ram_mb": None, "hilos": None})
    limita = _mb("memory.max") or _mb("memory.high") or _hilos_puestos()
    if not (limita or d["ram_mb"] or d["hilos"]) or not procesos.puede_desasir():
        return 0
    n, mal = 0, False
    for s in recursos.sesiones().values():
        quien = {"pid": s["pid"], "arranque": s["arranque"]}
        if not s["viva"] or not _suelta(s) or not procesos.vivo(quien):
            continue
        pid = s["pid"]
        # Dos veces: con que un hijo acabe entre medias, systemd no mueve a ninguno.
        if any(procesos.agrupar(f"claude-techo-{pid}.scope", GRUPO, _con_lo_suyo(pid)) for _ in range(2)) and _quedo(lambda p=pid: f"/{GRUPO}/" in _cgroup(p)):
            n += 1
        elif procesos.vivo(quien):      # si se cerró entretanto, no es un fallo
            mal = True                  # y que una no pueda no deja fuera a las demás
    mas, no = _meter_sueltos({k: s for k, s in recursos.sesiones().items() if s["viva"]})
    n, mal = n + mas, mal or no
    if mal:
        _fallo(_espera_grupo)
    _espera_grupo.update(hasta=0.0, fallos=0)
    return n


#: Lo que ya limitaba al grupo suelto, y cómo lo llama systemd.
_TOPES = {"memory.max": "MemoryMax", "memory.high": "MemoryHigh", "memory.swap.max": "MemorySwapMax"}


def _la_lanzo(carpeta: Path, vivas: dict[str, dict[str, Any]]) -> list[int]:
    """Los procesos de ese grupo suelto, si lo abrió una sesión suya; si no, nada.
    Un navegador borra el entorno de sus hijos: ésos entran con quien los abrió.
    Con uno de otra sesión, o con un tmux, que lleva dentro las que no son, ninguno."""
    from . import cupo, recursos

    pids, suya = [int(x) for x in (carpeta / "cgroup.procs").read_text(encoding="ascii").split()], False
    for p in pids:
        try:
            entorno, nombre = Path(f"/proc/{p}/environ").read_bytes(), Path(f"/proc/{p}/comm").read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue            # acaba de terminar: lo dirá systemd si importa
        if nombre.startswith("tmux") or any(v in _SIN_LIMITE for v in entorno.split(b"\0")):
            return []
        quien = recursos.sesion_de(entorno)
        if not quien:
            continue
        s = vivas.get(quien)
        if not s or cupo.del_hub(s) or s.get("entrada", "").startswith("sdk") or f"/{GRUPO}/" not in _cgroup(s["pid"]):
            return []
        suya = True
    return pids if suya else []


def _meter_sueltos(vivas: dict[str, dict[str, Any]]) -> tuple[int, bool]:
    """Mete en el grupo lo que una sesión lanzó con `systemd-run --scope`: pruebas
    pesadas aparte de su techo, que se iban también del de todas (541). Conserva los
    topes que llevaba, y cede el paso a las sesiones. `(cuántos, si alguno no quiso)`."""
    n, mal, en_sesion = 0, False, {s["pid"] for s in vivas.values()}
    for carpeta in sorted(_carpeta().parent.glob("app.slice/run-*.scope")):
        for _ in range(2):          # con que uno acabe entre medias, systemd no mueve a ninguno
            try:
                pids = _la_lanzo(carpeta, vivas)
                topes = {t: int(v) for a, t in _TOPES.items() if (v := (carpeta / a).read_text(encoding="ascii").strip()) != "max"} if pids else {}
            except (OSError, ValueError):
                pids = []
            if not pids or en_sesion & set(pids):
                break
            quien = min(pids)
            if procesos.agrupar(f"claude-suelto-{quien}.scope", GRUPO, pids, topes={**topes, "CPUWeight": PESOS[1]}) \
                    and _quedo(lambda p=quien: f"/{GRUPO}/" in _cgroup(p) or not _cgroup(p)):
                n += 1
                break
        else:
            mal = mal or carpeta.is_dir()
    return n, mal


def _fuera() -> int:
    """Cuántas sesiones vivas no están en el grupo, y por eso no cuentan."""
    from . import recursos

    n = 0
    for s in recursos.sesiones().values():
        if s["viva"]:
            try:
                n += f"/{GRUPO}/" not in Path(f"/proc/{s['pid']}/cgroup").read_text(encoding="ascii")
            except OSError:
                continue
    return n


def estado(con: sqlite3.Connection, sesiones: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """`disponible` dice si el grupo ya existe; si no, `puede_crearse` o `motivo`, por
    qué aquí no se puede (547). `puesto` es lo decidido y ya en vigor. `sesiones`, las
    de `recursos.leer`."""
    d = _decidido(con) or {"ram_mb": None, "hilos": None}
    disponible, maximo = _carpeta().is_dir(), _mb("memory.max") or total_mb()
    from . import cupo, recursos

    motivo = "" if disponible else _porque_no()
    return {**d, "hilos_ahora": _en_vigor(con, d)["hilos"] or None, "disponible": disponible, "puede_crearse": not disponible and not motivo, "motivo": motivo,
            "usa_mb": None if motivo else _ocupan_mb(sesiones), "maximo_mb": maximo, "maximo_hilos": os.cpu_count() or 1,
            "minimo_mb": minimo_mb(maximo), "ram_no": _ram_no(maximo), "puede_hilos": puede_hilos(),
            "por_ssh": 0 if motivo or _sigue_al_salir() else sum(s["viva"] and not cupo.del_hub(s) and _de_ssh(s["pid"]) for s in recursos.sesiones().values()), "fuera": _fuera() if disponible else 0,
            "puesto": disponible and not _falta(_en_vigor(con, d))}


def poner(con: sqlite3.Connection, *, ram_mb: int | None, hilos: int | None, aunque: bool = False) -> str:
    """Lo que él decide para todas las sesiones juntas. None quita ese tope. Devuelve
    lo que haya que contarle, o vacío.

    Bajar la RAM de lo que ya usan las frena a todas hasta que suelten, y eso
    se confirma (`aunque`). Si nadie había creado el grupo, se crea aquí (547)."""
    maximo, cuantos = _mb("memory.max") or total_mb(), os.cpu_count() or 1
    if ram_mb is not None and _ram_no(maximo):
        raise NoSePuede(_ram_no(maximo))
    if ram_mb is not None and not minimo_mb(maximo) <= ram_mb <= maximo:
        raise NoSePuede(f"La RAM va de {-(-minimo_mb(maximo) // 1024)} a {maximo // 1024} GB.")
    if hilos is not None and not 1 <= hilos <= cuantos:
        raise NoSePuede(f"Los hilos van de 1 a {cuantos}.")
    hilos, nota = None if hilos == cuantos else hilos, ""
    if hilos is not None and not puede_hilos():
        if ram_mb is None:
            raise NoSePuede(("" if _carpeta().is_dir() else _porque_no()) or SIN_HILOS)
        hilos, nota = None, f"Guardada la memoria. {SIN_HILOS}"
    usa = _ocupan_mb() if ram_mb is not None else None
    if ram_mb is not None and usa is not None and ram_mb < usa and not aunque:
        raise Apretado(f"Tus sesiones ya usan {usa / 1024:.1f} GB. Con menos irán a tirones hasta que suelten memoria.".replace(".", ",", 1))
    antes, pone = _decidido(con), ram_mb is not None or hilos is not None
    if pone:
        asegurar_grupo()
        # Apuntado antes que puesto: un tope que nadie recuerda no se podría quitar.
        _apuntar(con, ram_mb, hilos)
    try:
        if _carpeta().is_dir():
            _poner_ya(con, ram_mb, hilos, antes, maximo)
    except BaseException:
        if pone:
            _apuntar(con, *((antes["ram_mb"], antes["hilos"]) if antes else (None, None)))
        raise
    if not pone:
        _apuntar(con, None, None)       # al quitar, al revés: si falla aquí, el latido lo repone
    _espera.update(hasta=0.0, fallos=0)
    return nota


def _apuntar(con: sqlite3.Connection, ram_mb: int | None, hilos: int | None) -> None:
    con.execute("INSERT INTO reparto (ambito, ram_mb, hilos) VALUES (?,?,?) ON CONFLICT (ambito) DO UPDATE"
                " SET ram_mb = excluded.ram_mb, hilos = excluded.hilos", (TODO, ram_mb, hilos))


def soltar(con: sqlite3.Connection) -> bool:
    """Devuelve lo que el hub le puso al grupo, también lo de «Voy a jugar»: al
    desinstalar o al volver a una versión que no sabría quitarlo. Dice si había algo."""
    from . import juego

    d, jugaba = _decidido(con), juego.puesto(con) or juego.quitando(con)
    if not (d and (d["ram_mb"] or d["hilos"])) and not jugaba:
        return False
    if jugaba:
        juego.poner(con, False)
    poner(con, ram_mb=None, hilos=None)
    cumplir(con, ya=True)
    return True


def _poner_ya(con: sqlite3.Connection, ram_mb: int | None, hilos: int | None, antes: dict[str, int | None] | None, maximo: int) -> None:
    """Lo pone en el grupo, o lo deja como estaba y lanza `NoSePuede`. `antes`, lo que
    tenía decidido."""
    nuevo = _en_vigor(con, {"ram_mb": ram_mb, "hilos": hilos})
    habia = {"alto_mb": 0 if _leer("memory.high") == "max" else _mb("memory.high"), "hilos": _hilos_puestos() or 0}
    # Lo que se suelta hay que devolverlo ahora: `cumplir` no repone lo que ya no se pide.
    # Sin un máximo del lanzador no había nada puesto: se quita del todo (547).
    soltar = {"alto_mb": (round(maximo * DE_FABRICA) if _mb("memory.max") else 0) if antes and antes["ram_mb"] and ram_mb is None else None,
              "hilos": 0 if antes and antes["hilos"] and nuevo["hilos"] is None else None}
    if not procesos.limitar(GRUPO, **soltar) or not _aplicar(nuevo):
        procesos.limitar(GRUPO, **habia)        # que no quede puesta la mitad
        raise NoSePuede("El sistema no aceptó el cambio, así que se queda como estaba.")


def _en_vigor(con: sqlite3.Connection, d: dict[str, int | None]) -> dict[str, int | None]:
    """Lo que él decidió, con lo que pida «Voy a jugar» (538): el menor de los
    dos, sin tocar lo suyo. Al quitarse, `0` es «devuélvelos todos». Donde no se
    pueden limitar, ninguno: pedirlo sería repetirlo en cada latido."""
    from . import juego

    if not puede_hilos():
        return {**d, "hilos": None}

    hilos = min((n for n in (d["hilos"], juego.hilos(con)) if n), default=None)
    return {**d, "hilos": 0 if hilos is None and juego.quitando(con) else hilos}


def _falta(d: dict[str, int | None]) -> dict[str, int]:
    """Lo que tendría que estar puesto y hoy no."""
    falta = {}
    if d["ram_mb"] is not None and _mb("memory.high") != d["ram_mb"]:
        falta["alto_mb"] = d["ram_mb"]
    if d["hilos"] is not None and (_hilos_puestos() or 0) != d["hilos"]:
        falta["hilos"] = d["hilos"]
    return falta


def _aplicar(d: dict[str, int | None]) -> bool:
    return procesos.limitar(GRUPO, **_falta(d)) and _quedo(lambda: not _falta(d))


def cumplir(con: sqlite3.Connection, ya: bool = False) -> bool:
    """Repone lo decidido si algo lo cambió. Va en el latido: si no hay nada
    decidido no mira nada, y si systemd no contesta espera cada vez más en vez
    de frenar el muestreo (regla dura 2). `ya`, sin esa espera: lo pulsó él.
    Dice si repuso algo."""
    from . import juego

    d = _en_vigor(con, _decidido(con) or {"ram_mb": None, "hilos": None})
    if juego.quitando(con) and not (_carpeta().is_dir() and puede_hilos()):
        juego.soltado(con)      # no hay hilos que devolver
    if d["ram_mb"] is None and d["hilos"] is None or not _carpeta().is_dir() or not ya and time.monotonic() < _espera["hasta"]:
        return False
    if not _falta(d):
        juego.soltado(con)
        return False
    if _aplicar(d):
        _espera.update(hasta=0.0, fallos=0)
        juego.soltado(con)
        return True
    _fallo(_espera)
    return False


# ── El organigrama con su RAM ────────────────────────────────────────────────


def _ambitos(con: sqlite3.Connection) -> dict[str, int]:
    return {f["ambito"]: f["ram_mb"] for f in con.execute(
        "SELECT ambito, ram_mb FROM reparto WHERE ambito != ? AND ram_mb IS NOT NULL ORDER BY ambito", (TODO,))}


def para_repartir_mb(con: sqlite3.Connection) -> int:
    """Lo que hay para los equipos: lo que él le deja a Claude, o lo que cabe."""
    return (_decidido(con) or {}).get("ram_mb") or _mb("memory.max") or total_mb()


def para_claude_mb(con: sqlite3.Connection) -> int:
    """El límite global: lo que él le deja a Claude o, sin decidir, desde donde
    el sistema empieza a frenarlo. Es lo que se reparte entre las que trabajan (536)."""
    return (_decidido(con) or {}).get("ram_mb") or _mb("memory.high") or round((_mb("memory.max") or total_mb()) * DE_FABRICA)


def cabe_mb(con: sqlite3.Connection, claude_mb: int | None = None, reserva: bool = True) -> int | None:
    """Lo que cabe para Claude contando lo que usa Windows (537), si se sabe.
    Lo reservado por Linux sin usar cuenta como libre. `claude_mb`, lo que ya
    ocupa; sin decirlo, lo del grupo. Con «Voy a jugar», se aparta lo del juego (538), salvo
    con `reserva=False`. En un Linux sin Windows debajo, lo libre más lo suyo, menos
    lo que hace falta para lanzar otro subagente (547): ahí también hay otros servicios."""
    from . import juego, maquina
    from .ganchos import cupo as gancho

    pc, usa = maquina.memoria_pc(con), claude_mb if claude_mb is not None else _usa_mb()
    if usa is None:
        return None
    if pc is None:
        if maquina.en_wsl():
            return None         # con Windows debajo y sin su medida, no se sabe
        total, libre = maquina.linux_mb()
        return max(0, min(total, libre + usa) - gancho.hace_falta_mb(total))
    return max(0, min(pc["disponible"] + usa - MARGEN_PC_MB - (juego.reserva_mb(con) if reserva else 0), pc["linux_total"] - (pc["linux"] - usa)))


def cerca_del_tope(parte: float) -> bool:
    """Si Claude entero ocupa más que esa parte de donde el sistema mata."""
    usa, maximo = _usa_mb(), _mb("memory.max")
    return bool(usa and maximo and usa > maximo * parte)


def organigrama(con: sqlite3.Connection) -> dict[str, Any]:
    """`equipos.estructura` con la RAM de cada equipo y cada sesión, y cuánta
    hay para repartir. Su `version` cubre las dos cosas."""
    d, ram = equipos.estructura(con), _ambitos(con)
    for e in d["equipos"]:
        e["ram_mb"] = ram.get(f"e:{e['id']}")
    for sid, s in d["sesiones"].items():
        s["ram_mb"] = ram.get(f"s:{sid}")
    return {**d, "version": f"{d['version']}.{_huella(ram)}", "ram_total_mb": para_repartir_mb(con)}


def _huella(ram: dict[str, int]) -> str:
    return hashlib.sha256(repr(sorted(ram.items())).encode()).hexdigest()[:8]


def guardar(con: sqlite3.Connection, nueva: dict[str, Any]) -> dict[str, Any]:
    """Guarda el organigrama entero, con su RAM. Todo o nada."""
    de_equipos, _, de_ram = str(nueva.get("version") or "").partition(".")
    with db.transaccion(con):
        antes = _ambitos(con)
        if de_ram != _huella(antes):
            raise equipos.Cambio("El organigrama cambió en otra ventana: vuelve a mirarlo.")
        ram = _ram_de(nueva, para_repartir_mb(con), sum(v for a, v in antes.items() if a.startswith("e:")))
        habia = equipos.estructura(con)["sesiones"]
        guardada = equipos.guardar(con, {**nueva, "version": de_equipos})
        # El límite que acaba de poner aquí es más nuevo que el que dijo en el chat (533).
        for sid in {*habia, *guardada["sesiones"]}:
            va, iba = (((x.get(sid) or {}).get("blando"), (x.get(sid) or {}).get("duro")) for x in (guardada["sesiones"], habia))
            if va != iba:
                semana.olvidar(con, sid)
        # Sólo de lo que quedó guardado: lo que se cayó no se lleva su RAM.
        validos = {f"e:{e['id']}" for e in guardada["equipos"]} | {f"s:{s}" for s, x in guardada["sesiones"].items() if x["equipo"]}
        con.execute("DELETE FROM reparto WHERE ambito != ?", (TODO,))
        con.executemany("INSERT INTO reparto (ambito, ram_mb) VALUES (?,?)", [(a, mb) for a, mb in ram.items() if a in validos])
    return organigrama(con)


def _ram_de(nueva: dict[str, Any], hay: int, habia: int) -> dict[str, int]:
    """La RAM que pide, comprobada. `habia` es lo que ya estaba repartido: si él
    bajó el total después, sobra, y se le deja guardar mientras no suba más; si
    no, no podría ni bajarla."""
    def cantidad(x: Any) -> int | None:
        v = x.get("ram_mb")
        if v is not None and (not isinstance(v, int) or isinstance(v, bool) or v <= 0):
            raise equipos.NoVale("Esa cantidad de RAM no vale.")
        return v

    try:
        por_equipo = {e["id"]: cantidad(e) for e in nueva["equipos"]}
        nombres = {e["id"]: e["nombre"] for e in nueva["equipos"]}
        ram = {f"e:{k}": v for k, v in por_equipo.items() if v}
        dentro: dict[str, int] = {}
        for sid, s in nueva["sesiones"].items():
            v = cantidad(s)
            if v and s.get("equipo"):
                ram[f"s:{sid}"] = v
                dentro[s["equipo"]] = dentro.get(s["equipo"], 0) + v
    except (KeyError, TypeError, AttributeError) as exc:
        raise equipos.NoVale("Esa estructura no se entiende.") from exc
    if sum(v or 0 for v in por_equipo.values()) > max(hay, habia):
        raise equipos.NoVale(f"Eso pasa de los {hay // 1024} GB que hay para repartir.")
    for k, v in dentro.items():
        if v > (por_equipo.get(k) or 0):
            raise equipos.NoVale(f"Las sesiones de {nombres.get(k, 'ese equipo')} pasan de lo que tiene el equipo.")
    return ram


def heredar(con: sqlite3.Connection, antes: str, ahora: str) -> None:
    """El sitio y la RAM de una sesión, a la que la sigue tras `/clear`."""
    with db.transaccion(con):
        if equipos.heredar(con, antes, ahora):
            con.execute("UPDATE OR IGNORE reparto SET ambito = ? WHERE ambito = ?", (f"s:{ahora}", f"s:{antes}"))


def main(argv: list[str] | None = None) -> int:
    if (sys.argv[1:] if argv is None else argv) != ["soltar"]:
        print("uso: python -m hub.reparto soltar", file=sys.stderr)
        return 2
    if not config.DB_PATH.exists():
        print("No había ningún tope puesto.")
        return 0
    try:
        con = db.abrir()
        try:
            print("Quitado el tope de Claude." if soltar(con) else "No había ningún tope puesto.")
        finally:
            con.close()
    except (NoSePuede, OSError, sqlite3.Error, db.BaseIlegible) as exc:
        print(f"No se pudo quitar el tope de Claude; se va solo al reiniciar la máquina. {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
