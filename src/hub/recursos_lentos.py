"""Lo encendido que cuesta preguntar: tareas programadas y Windows (C-0604).

La otra mitad de `recursos`, que lee `/proc` al pedirlo. Esto lanza un
`powershell` (0,8 s medidos el 22-dic), así que se mide en el ciclo lento
(regla dura 14) y se guarda la última lectura, con su hora. Derivado: volver a
medir lo rehace entero (decisión 527).

🔴 De una orden de cron o de una tarea de Windows sale **el nombre del
programa y a qué hora corre, nunca la orden**: ahí se escriben llaves (regla
dura 5).

Si Windows no contesta se conserva lo anterior (regla dura 4): «no tiene
nada» y «no pude preguntar» no son lo mismo.
"""

from __future__ import annotations

import json
import re
import shlex
import sqlite3
import subprocess
import time
from datetime import datetime, timezone
from typing import Any

from . import db, diagnostico
from .reloj import ahora

ESPERA_S = 10

#: Los que sólo dan paso a otro programa: se sigue buscando detrás de ellos.
_DAN_PASO = frozenset({"bash", "sh", "zsh", "dash", "env", "timeout", "flock", "nohup", "nice", "ionice", "setsid", "time",
                       "sudo", "chronic", "node", "uv", "uvx", "npx", "run", "ruby", "perl", "php", "deno", "bun", "exec"})
_SHELLS = frozenset({"bash", "sh", "zsh", "dash"})
_PYTHON = re.compile(r"python[\d.]*")
_NOMBRE = re.compile(r"[\w.+\-]{1,60}")
_ES_GUION = re.compile(r"[\w.\-]{1,60}\.(?:py|sh|js|mjs|ts|rb|pl|php)")
_SEPARA = {"&&", "||", ";", "|", "&", "(", ")", "{", "}"}
_DIAS = ("domingos", "lunes", "martes", "miércoles", "jueves", "viernes", "sábados", "domingos")


# ── Decir qué corre, sin enseñar la orden ────────────────────────────────────


def programa_de(orden: str) -> str:
    """El programa que corre una orden de shell: `respaldo.sh`, `rclone`.

    Sólo lo que está donde va un programa, nunca un argumento suyo. Vacío si no
    se sabe: mejor sin nombre que con un trozo de la orden."""
    try:
        lexico = shlex.shlex(orden, posix=True, punctuation_chars=True)
        lexico.whitespace_split = True
        lexico.commenters = ""
        palabras = list(lexico)
    except ValueError:
        return ""
    manda = True
    for i, p in enumerate(palabras):
        if p in _SEPARA:
            manda = True
            continue
        if not manda or re.match(r"[A-Za-z_]\w*=", p):
            continue
        antes = palabras[i - 1] if i else ""
        base = p.rstrip("/").rsplit("/", 1)[-1]
        if p in ("-c", "-lc", "-m"):
            quien, sigue = antes.rsplit("/", 1)[-1], palabras[i + 1] if i + 1 < len(palabras) else ""
            if p != "-m" and quien in _SHELLS:
                return programa_de(sigue)
            return sigue if p == "-m" and _PYTHON.fullmatch(quien) and _NOMBRE.fullmatch(sigue) else ""
        # El plazo o el número de quien da paso (`timeout 30m`, `nice -n 10`).
        if p.startswith("-") or re.fullmatch(r"[\d.]+[smhd]?", p):
            continue
        da_paso = base in _DAN_PASO or bool(_PYTHON.fullmatch(base))
        # 🔴 Detrás de una opción no se sabe si va su valor o ya el programa, y
        # lo que siga puede ser una llave: o se ve que es un guion, o se deja.
        if antes.startswith("-") and not da_paso and not _ES_GUION.fullmatch(base) and not base.endswith(".lock"):
            return ""
        if da_paso or base.endswith((".lock", ".pid")):
            continue
        if base in ("cd", "test", "[", "export", "source", ".", "mkdir", "sleep"):
            manda = False
            continue
        return base if _NOMBRE.fullmatch(base) else ""
    return ""


def cuando_cron(campos: list[str]) -> str:
    """`*/15 * * * *` → «cada 15 min». Lo que no se sabe decir, tal cual."""
    crudo = " ".join(campos)
    if len(campos) == 1:
        return {"@reboot": "al encender", "@hourly": "cada hora", "@daily": "cada día a las 0:00",
                "@midnight": "cada día a las 0:00", "@weekly": "cada domingo a las 0:00",
                "@monthly": "el día 1 de cada mes"}.get(crudo, crudo)
    m, h, dia, mes, semana = campos
    if (dia, mes) != ("*", "*"):
        return crudo
    if semana == "*":
        dias = ""
    elif semana == "1-5":
        dias = ", de lunes a viernes"
    elif re.fullmatch(r"[0-7]", semana):
        dias = f", los {_DIAS[int(semana)]}"
    else:
        return crudo
    # `*/45` corre a los minutos 0 y 45: sólo es «cada N» si N cabe justo.
    if h == "*" and re.fullmatch(r"\*/\d+", m):
        if not int(m[2:]) or 60 % int(m[2:]):
            return crudo
        return f"cada {m[2:]} min{dias}"
    if h == "*" and m == "*":
        return f"cada minuto{dias}"
    if not m.isdigit():
        return crudo
    if h == "*":
        return f"cada hora{dias}"
    if re.fullmatch(r"\*/\d+", h):
        if not int(h[2:]) or 24 % int(h[2:]):
            return crudo
        return f"cada {h[2:]} h{dias}"
    if re.fullmatch(r"\d+(,\d+)*", h):
        return "a las " + ", ".join(f"{x}:{int(m):02}" for x in h.split(",")) + dias
    return crudo


# ── Leer cada sitio ──────────────────────────────────────────────────────────


def _salida(orden: list[str], vacio: str = "") -> str | None:
    """Lo que dijo, o None si no está el programa, falló o no contestó.
    `vacio` es lo que dice al fallar cuando de verdad no hay nada."""
    try:
        r = subprocess.run(orden, capture_output=True, text=True, timeout=ESPERA_S, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode:
        return "" if vacio and vacio in r.stderr else None
    return r.stdout


def de_cron() -> list[dict[str, Any]] | None:
    texto = _salida(["crontab", "-l"], vacio="no crontab for")
    if texto is None:
        return None
    tareas = []
    for linea in texto.splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or re.match(r"[A-Za-z_]\w*\s*=", linea):
            continue
        n = 1 if linea.startswith("@") else 5
        partes = linea.split(None, n)
        if len(partes) == n + 1:
            tareas.append({"origen": "cron", "nombre": programa_de(partes[n]) or "Tarea de cron",
                           "cuando": cuando_cron(partes[:n]), "proxima": None, "propia": True, "activa": True})
    return tareas


def de_systemd() -> list[dict[str, Any]] | None:
    texto = _salida(["systemctl", "--user", "list-timers", "--all", "--output=json", "--no-pager"])
    try:
        filas = json.loads(texto or "")
    except ValueError:
        return None
    return [{"origen": "systemd", "nombre": str(f.get("activates") or f.get("unit") or "").removesuffix(".service"),
             "cuando": "", "proxima": _de_us(f.get("next")), "propia": True, "activa": bool(f.get("next"))}
            for f in filas if isinstance(f, dict)]


def _de_us(valor: Any) -> str | None:
    try:
        return datetime.fromtimestamp(int(valor) / 1e6, timezone.utc).isoformat(timespec="seconds") if valor else None
    except (TypeError, ValueError, OverflowError, OSError):
        return None


#: Lo que en una tarea de Windows es «alguien la escribió» y no «la puso un
#: programa al instalarse»: corre un guion o una consola, y no como el sistema.
_DE_GUION = re.compile(r"(cmd|powershell|pwsh|wsl|python\w*|node|bash|wscript|cscript)\.exe", re.I)
_ARCHIVO_DE_GUION = re.compile(r".+\.(cmd|bat|vbs|vbe|js|wsf|ps1|pyw?|ahk)", re.I)
_DISPARO = {"Logon": "al iniciar sesión", "Boot": "al encender", "Daily": "cada día", "Weekly": "cada semana",
            "Idle": "con el equipo parado", "Event": "cuando pasa algo", "Time": "a su hora"}


def de_windows(crudo: dict[str, Any]) -> list[dict[str, Any]] | None:
    if crudo["tareas"] is None:
        return None
    tareas = []
    for t in crudo["tareas"]:
        programa = str(t.get("x") or "").strip('"')
        usuario = str(t.get("u") or "").upper()
        tareas.append({
            "origen": "windows", "nombre": str(t.get("n") or "")[:120],
            "cuando": ", ".join(dict.fromkeys(_DISPARO.get(d, "") for d in t.get("d") or () if _DISPARO.get(d))),
            "proxima": t.get("p") or None, "activa": t.get("e") != "Disabled",
            "propia": bool(_DE_GUION.fullmatch(programa)) and usuario not in ("SYSTEM", "S-1-5-18", "")})
    # Lo de su carpeta de inicio no es una tarea para Windows, pero para él sí:
    # algo que se abre solo.
    for i in crudo.get("inicio") or ():
        programa = str(i.get("x") or "")
        tareas.append({"origen": "windows", "nombre": str(i.get("n") or "")[:120], "cuando": _DISPARO["Logon"], "proxima": None, "activa": True,
                       "propia": bool(_DE_GUION.fullmatch(programa) or _ARCHIVO_DE_GUION.fullmatch(programa))})
    return tareas


def guiones_de_windows(crudo: dict[str, Any]) -> list[str]:
    """«widget.py (hub-widget)»: el archivo y su carpeta, sin repetir los que
    corren dos veces (el lanzador de un entorno de Python y el de verdad)."""
    return sorted({f"{str(g['g'])[:60]}" + (f" ({str(g['c'])[:40]})" if g.get("c") else "") for g in crudo.get("guiones") or () if g.get("g")})


#: Un guion de Windows que no escucha en ninguno se guarda con este puerto.
SIN_PUERTO = 0


# ── Guardar y servir ─────────────────────────────────────────────────────────


def escanear(con: sqlite3.Connection) -> int:
    """Mide y guarda. Cada sitio por su lado: que Windows no conteste no deja
    sin apuntar lo de cron, y lo suyo se queda como estaba."""
    momento = ahora()
    tareas = {"cron": de_cron(), "systemd": de_systemd()}
    fallo, puertos = None, None
    try:
        crudo = diagnostico.encendido()
        tareas["windows"] = de_windows(crudo)
        puertos = [*crudo["puertos"], *({"p": SIN_PUERTO, "n": g} for g in guiones_de_windows(crudo))]
    except diagnostico.SinWindows:
        tareas["windows"], puertos = [], []           # no hay Windows debajo: no hay nada suyo
    except diagnostico.NoContesto as exc:
        fallo = exc
    with db.transaccion(con):
        for origen, lista in tareas.items():
            if lista is None:
                continue
            con.execute("DELETE FROM tarea_programada WHERE origen = ?", (origen,))
            con.executemany(
                "INSERT INTO tarea_programada (origen, nombre, cuando, proxima, propia, activa, medido_en)"
                " VALUES (?,?,?,?,?,?,?)",
                [(origen, t["nombre"], t["cuando"], t["proxima"], t["propia"], t["activa"], momento) for t in lista])
        if puertos is not None:
            con.execute("DELETE FROM puerto_windows")
            con.executemany("INSERT OR IGNORE INTO puerto_windows (puerto, programa, medido_en) VALUES (?,?,?)",
                            [(int(p["p"]), str(p.get("n") or ""), momento) for p in puertos])
    if fallo:
        raise fallo
    return sum(len(x) for x in tareas.values() if x)


def tareas(con: sqlite3.Connection) -> list[dict[str, Any]]:
    filas = [dict(f) for f in con.execute("SELECT * FROM tarea_programada ORDER BY origen, nombre COLLATE NOCASE")]
    return [{**f, "propia": bool(f["propia"]), "activa": bool(f["activa"])} for f in filas]


#: Pasado esto, lo medido ya no vale para decir que algo está libre: el ciclo
#: lento va cada diez minutos, así que son tres vueltas sin contestar.
VIGENTE_S = 1800


def vigente(medido_en: str | None) -> bool:
    return bool(medido_en) and time.time() - datetime.fromisoformat(medido_en).timestamp() < VIGENTE_S


#: Quien abre en Windows los puertos de WSL: no usa ninguno propio.
_REENVIA = "wslrelay"
#: Lo que Windows tiene siempre abierto. Ocupa su puerto, pero no es algo que
#: alguien encendiera.
_DEL_SISTEMA = frozenset({"", "system", "idle", "svchost", "services", "spoolsv", "lsass", "wininit", "vmms", "mdnsresponder"})


def windows(con: sqlite3.Connection) -> dict[str, Any] | None:
    """`{"puertos": {puerto: programa}, "programas": [{nombre, puertos}],
    "medido_en", "vigente"}`, o None si nunca se midió o no hay Windows debajo.
    `programas` va sin los del propio Windows; `puertos`, con todos."""
    filas = [f for f in con.execute("SELECT puerto, programa, medido_en FROM puerto_windows ORDER BY puerto, programa")
             if f["programa"] != _REENVIA]
    if not filas:
        return None
    programas: dict[str, list[int]] = {}
    for f in filas:
        if f["programa"].lower() not in _DEL_SISTEMA:
            suyos = programas.setdefault(f["programa"], [])
            if f["puerto"] != SIN_PUERTO:
                suyos.append(f["puerto"])
    return {"puertos": {f["puerto"]: f["programa"] or "Windows" for f in filas if f["puerto"] != SIN_PUERTO},
            "programas": [{"nombre": k, "puertos": v} for k, v in sorted(programas.items(), key=lambda x: x[0].lower())],
            "medido_en": filas[0]["medido_en"], "vigente": vigente(filas[0]["medido_en"])}
