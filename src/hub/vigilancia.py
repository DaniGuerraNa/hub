"""Reparte la memoria entre las sesiones de Claude que trabajan, y vigila que se
respete (C-0612, decisión 536).

El dueño pone un límite global y el hub lo divide entre las que están
trabajando, según la prioridad de su equipo (`cupo.parte`). Lo primero es
prevenir: cada sesión sabe cuánta le toca, a qué se le avisa y qué pasa si se
excede; y si algo se le cierra, qué fue y por qué (`ganchos/ram.py`).

**La parte de cada una es prestable.** Si sobra memoria puede pasarse: sólo se le
avisa. Cuando falta para todas, se cierra lo mayor de la que más se haya pasado de
la suya. La que él fija a mano a una sesión o a un equipo no se presta: al pasarla
en dos medidas seguidas, se cierra.

🔴 Es lo único del hub que apaga algo sin que nadie pulse, y sólo con «Cerrar»
encendido por él: es su sí por adelantado, también para los proyectos con
«preguntar antes». Apagar lo hace `recursos.apagar` con todas sus
comprobaciones: nunca un Claude, un tmux, un servicio, algo de un proyecto que no
se toca ni lo que él dijo que se queda. SIGTERM y nada más; lo que no se va, se
dice. Así elige el hub, con lo que sabe de cada cosa, antes de que el sistema mate
a ciegas y se lleve quizá al propio Claude.
"""

from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from . import cupo, declarado, juego, maquina, recursos, reparto
from .ganchos import cupo as _cupo
from .reloj import ahora, instante

#: A qué parte del límite se avisa, y por debajo de cuál se olvida el aviso: sin
#: ese margen, una que baila en el 80 % recibiría uno en cada vuelta.
AVISA, SUELTA = 0.8, 0.7
#: Medidas seguidas por encima antes de cerrar: un pico de unos segundos no es pasarse.
SEGUIDAS = 2
#: Si vuelve a levantar lo mismo tantas veces en este tiempo, cerrarlo no sirve.
RELANZA, RELANZA_S = 3, 900
#: Cerrar algo menor que esto no arregla nada.
MENOR_MB = 100
#: Cuánto vale lo publicado sin que nadie lo repase: cinco latidos.
VIEJO_S = 100
#: Lo mínimo que se reparte.
MINIMO_MB = 2048
#: Desde cuánto se mira en qué se le va a una: por debajo del aviso de la parte
#: más pequeña, que es de 1 GB. Lo que fije él puede ser menos.
DETALLE_MB = 700
#: Desde qué parte del límite global ya no se presta.
LLENA = 0.75
#: De lo que puede ocupar Claude entero antes de que el sistema mate.
APURO = 0.85
CIERRES = 200
#: Con menos que esto en Windows, y sin nada reservado que devolverle, va a tirones.
WINDOWS_MB = 2048
#: De cuánto en cuánto encoge o crece lo que se reparte por lo que use Windows:
#: cada cambio se le dice a la sesión, y eso le cuesta tokens.
ESCALON_MB = 2048
#: En una máquina pequeña, o en un Linux sin Windows, esos tres pasos son demasiado
#: gruesos (547): «2 GB» donde caben 0,7 es mentira. Lo más fino, una décima de GB.
PEQUENA_MB, FINO_MB = 16 * 1024, 1024 / 10
#: Ahí, menos que esto no cuenta como pasarse: un Claude solo ya ocupa la mitad.
PISO_MB = 512

_nivel: dict[str, int] = {}
_seguidas: dict[str, int] = defaultdict(int)
_sordos: set[str] = set()
_negadas: set[tuple[str, str]] = set()
_cerradas: dict[tuple[str, str], list[float]] = defaultdict(list)
_podado = 0.0
#: La última medida de Windows que se miró: cuántas seguidas malas y si ya se
#: cerró algo por ella; y lo que se reparte, con lo que esperaría para crecer.
_pc: dict[str, Any] = {"medido": None, "malas": 0, "cerro": None, "techo": None, "crece": None}


def archivo() -> Path:
    """Lo que lee el hook."""
    return declarado.buzon().with_name("ram.json")


def tocan() -> dict[str, int]:
    """Lo que le toca ahora a cada una de las que entran al reparto, en MB, de la
    última vuelta. Vacío si no se reparte o si hace rato que nadie mira."""
    try:
        if time.time() - archivo().stat().st_mtime > VIEJO_S:
            return {}
        d = json.loads(archivo().read_text(encoding="utf-8"))
        return {s: x["mb"] for s, x in d["sesiones"].items() if x.get("entra")} if d["frase"] else {}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}


def _repartir(con: sqlite3.Connection, vivas: dict[str, dict[str, Any]], mb: dict[str, int]) -> tuple[list[dict[str, Any]], int]:
    """`(grupos, lo que tocaría a una nueva)`. Un grupo es quien responde de un
    límite: cada sesión con su parte o con la que él le fijó, y cada equipo con
    la suya, por la suma de sus sesiones."""
    ram = {f["ambito"]: f["ram_mb"] for f in con.execute("SELECT ambito, ram_mb FROM reparto WHERE ram_mb IS NOT NULL")}
    equipo = {f["sesion"]: f["equipo_id"] for f in con.execute("SELECT sesion, equipo_id FROM equipo_sesion WHERE equipo_id IS NOT NULL") if f["sesion"] in vivas}
    grupos = [{"clave": f"s:{s}", "sesiones": [s], "limite": ram[f"s:{s}"], "fijo": True} for s in vivas if f"s:{s}" in ram]
    grupos += [{"clave": f"e:{e}", "sesiones": [s for s in equipo if equipo[s] == e], "limite": ram[f"e:{e}"], "fijo": True} for e in sorted(set(equipo.values())) if f"e:{e}" in ram]
    fijas = {s for g in grupos for s in g["sesiones"]}
    sueltas, activas, peso = vivas.keys() - fijas, cupo.trabajando(vivas) - fijas, cupo.pesos(con)
    # Lo reservado a mano y lo que ocupan las que no trabajan ya no se reparte.
    reservado = sum(ram.get(f"e:{e}", 0) for e in set(equipo.values())) + sum(ram[f"s:{s}"] for s in vivas if f"s:{s}" in ram and f"e:{equipo.get(s)}" not in ram)
    fino = _fino()
    # En una máquina pequeña cuentan todas: cinco paradas de 450 MB son la mitad.
    cuenta, minimo = (1, 0) if fino else (512, MINIMO_MB)
    paradas = reservado + sum(mb.get(s, 0) for s in sueltas - activas if mb.get(s, 0) >= cuenta)

    def toca(total: int, s: str | None, piso: int = 0) -> int:
        suyo = mb.get(s, 0) if s and s not in activas and mb.get(s, 0) >= cuenta else 0
        mia = cupo.parte(max(minimo, total - paradas) + suyo, s, activas, peso)
        # En GB enteros: si no, cambiaría en cada latido y habría que volver a decirlo.
        paso = FINO_MB if fino and mia < 4096 else 1024
        return max(piso, round(max(1, int(mia / paso)) * paso))

    # `limite` es lo que se le dice, y encoge con Windows; `tope`, lo que cuenta
    # para cerrar, que no: una sesión no se pasa porque se abra un juego (537).
    entero, cabe = reparto.para_claude_mb(con), _para_repartir(con, sum(mb.values()))
    # `apuro`, lo que cuenta si es Windows quien se ahoga: encogido, pero sin lo
    # apartado por «Voy a jugar», que no puede hacer que se cierre nada (538).
    # Siempre aparte: `cabe` recuerda lo apartado una medida más.
    sin = reparto.cabe_mb(con, sum(mb.values()), reserva=False)
    ahoga = max(cabe, entero if sin is None or sin >= entero else _escalonado(sin))
    for g in grupos:
        g["tope"] = g["apuro"] = g["limite"]
        g["entra"] = g["clave"].startswith("s:")       # lo de un equipo no es de una sesión sola
    return grupos + [{"clave": f"s:{s}", "sesiones": [s], "limite": toca(cabe, s), "apuro": toca(ahoga, s, PISO_MB), "tope": toca(entero, s, PISO_MB), "fijo": False, "entra": s in activas} for s in sorted(sueltas)], toca(cabe, None)


def _fino() -> bool:
    return not maquina.en_wsl() or reparto.total_mb() < PEQUENA_MB


def _escalonado(cabe: int) -> int:
    """`cabe`, hacia abajo y a saltos: de 2 en 2 GB o, en una máquina pequeña, del
    último doble que quepa cuatro veces, que con 0,8 GB son 128 MB."""
    salto = min(ESCALON_MB, max(128, 2 ** max(0, (cabe // 4).bit_length() - 1))) if _fino() else ESCALON_MB
    return cabe // salto * salto


def _para_repartir(con: sqlite3.Connection, claude_mb: int) -> int:
    """Su límite, o lo que cabe si Windows está usando más (537). Encoger no
    cierra nada: las partes se prestan. Baja en cuanto se ve y sólo sube a la
    segunda medida; en una máquina pequeña, además, sólo si sobra un margen: con lo
    justo bailaría con cada servicio que respira, y cada cambio se le dice."""
    limite, cabe, pc = reparto.para_claude_mb(con), reparto.cabe_mb(con, claude_mb), maquina.memoria_pc(con)
    fino, techo = _fino(), _pc["techo"]

    def sale(mb: int | None) -> int:
        return limite if mb is None or mb >= limite else max(0 if fino else MINIMO_MB, _escalonado(mb))
    nuevo = sale(cabe)
    if fino and cabe is not None and techo is not None and nuevo > techo:
        nuevo = max(techo, sale(cabe - max(256, reparto.total_mb() // 20)))
    # Sin Windows se mira en cada latido: ahí la segunda es la de un minuto después.
    medido = pc["medido_en"] if pc else time.monotonic()
    if cabe is None or _pc["techo"] is None or nuevo <= _pc["techo"] or limite < _pc["techo"]:
        _pc.update(techo=nuevo, crece=None)
    elif _pc["crece"] is None:
        _pc["crece"] = medido
    elif _pc["crece"] != medido if pc else medido - _pc["crece"] >= 60:
        _pc.update(techo=nuevo, crece=None)
    return _pc["techo"]


def vuelta(con: sqlite3.Connection) -> str:
    """Una mirada. En cada latido; cierra como mucho una cosa y vuelve a medir
    en el siguiente. Devuelve qué cerró, o vacío."""
    modo = reparto.vigilancia(con)
    if modo == "apagado":
        _nivel.clear()
        _seguidas.clear()
        _publicar(con, modo, {}, [], 0)
        return ""
    recursos.repasar_marcas(con, pasar=True)
    vivas = {s: x for s, x in recursos.sesiones().items() if x["viva"] and not cupo.del_hub(x)}
    detalle = min(DETALLE_MB, _la_menor_fija(con), reparto.para_claude_mb(con) // 4)      # en una de 2 GB las partes son menores
    medidas = {s: m for s, m in recursos.de_sesiones(detalle).items() if s in vivas}
    # Lo que está en el disco no deja sitio en la memoria al soltarlo (547).
    fino = _fino()
    grupos, nueva = _repartir(con, vivas, {s: m["mb"] - (m.get("swap", 0) if fino else 0) for s, m in medidas.items()})
    llena = sum(m["mb"] for m in medidas.values()) >= LLENA * reparto.para_claude_mb(con)
    for g in grupos:
        g["mb"] = sum(medidas[s]["mb"] for s in g["sesiones"] if s in medidas)
        k, va = g["clave"], g["mb"] / g["limite"]
        _nivel[k] = 2 if va > 1 or (_nivel.get(k) == 2 and va >= 0.9) else 1 if va >= AVISA or (_nivel.get(k) and va >= SUELTA) else 0
        _seguidas[k] = _seguidas[k] + 1 if g["mb"] > g["tope"] else 0
        # Lo mismo que haría cerrar, pero a la primera medida: se deshace solo (539).
        g["frena"] = "" if g["mb"] <= g["tope"] or not (g["fijo"] or llena) else (
            "ya te pasaste de la memoria que te toca, y no sobra" if not g["fijo"] else
            f"{'tu equipo ya se pasó' if k.startswith('e:') else 'ya te pasaste'} de los {_gb(g['tope'])} que fijó tu usuario")
    for viejo in _nivel.keys() - {g["clave"] for g in grupos}:
        _nivel.pop(viejo)
        _seguidas.pop(viejo, None)
    cerro = ""
    if modo == "cerrar":
        pasadas = sorted((g for g in grupos if _seguidas[g["clave"]] >= SEGUIDAS and (g["fijo"] or llena)), key=lambda g: -g["mb"] / g["tope"])
        for g in pasadas:
            cerro = cerro or _cerrar(con, g, medidas, g["tope"], "limite" if g["fijo"] else "parte")
        por = "" if cerro else _apurada(con)
        if por:
            # Sin esperar otra medida. A la que está dentro de su parte no se le
            # toca: quien se come la memoria es otro.
            # La parte encogida sólo cuenta cuando Windows ya dio dos medidas malas.
            cual = "apuro" if por == "windows" else "tope"
            for g in sorted((g for g in grupos if g["mb"] > g[cual]), key=lambda g: -g["mb"] / g[cual]):
                cerro = cerro or _cerrar(con, g, medidas, g[cual], "apuro")
            if cerro and por == "windows":
                _pc["cerro"] = _pc["medido"]        # hasta la siguiente medida no se sabe si bastó
    _publicar(con, modo, medidas, grupos, nueva)
    return cerro


def _la_menor_fija(con: sqlite3.Connection) -> int:
    f = con.execute("SELECT MIN(ram_mb) AS mb FROM reparto WHERE ram_mb IS NOT NULL AND ambito <> ?", (reparto.TODO,)).fetchone()
    return int((f["mb"] or DETALLE_MB) * SUELTA)


def _apurada(con: sqlite3.Connection) -> str:
    """Quién se está quedando sin memoria: `linux`, porque queda poca o Claude
    entero roza lo que el sistema le permite antes de matar; `windows`; o nadie."""
    libre, falta = _cupo.libre_mb()
    mal = _windows_mal(maquina.memoria_pc(con))
    if libre < falta or reparto.cerca_del_tope(APURO):
        return "linux"
    return "windows" if mal else ""


def _windows_mal(pc: dict[str, Any] | None) -> bool:
    """🔴 Una medida mala no puede cerrar nada: hacen falta dos distintas y
    seguidas, con poca libre **y** sin reservada que devolver, y se cierra una
    cosa por medida."""
    if pc is None:
        _pc.update(medido=None, malas=0)
        return False
    if pc["medido_en"] != _pc["medido"]:
        poca = min(WINDOWS_MB, pc["total"] // 5)
        falta = pc["libre"] < poca and pc["disponible"] < poca
        # Seguidas de verdad: si la anterior es de hace rato, se empieza de nuevo.
        antes = _pc["medido"] and instante(pc["medido_en"]).timestamp() - instante(_pc["medido"]).timestamp() <= maquina.VALE_S
        _pc.update(medido=pc["medido_en"], malas=(_pc["malas"] if antes else 0) + 1 if falta else 0)
    return _pc["malas"] >= SEGUIDAS and _pc["cerro"] != _pc["medido"]


def _cerrar(con: sqlite3.Connection, g: dict[str, Any], medidas: dict[str, Any], limite: int, motivo: str) -> str:
    """Cierra una cosa del grupo y lo apunta. Si basta con un servidor o un
    navegador, eso; si no, lo mayor, que suele ser la orden que está corriendo."""
    sobra = g["mb"] - limite
    dejadas, hace = recursos.no_caen(con), time.monotonic() - RELANZA_S
    cosas = [{**c, "sesion": s} for s in g["sesiones"] for c in medidas.get(s, {}).get("cosas", ()) if c["mb"] >= MENOR_MB and c["clave"] not in _sordos]
    for c in sorted(cosas, key=lambda c: (not (c["tipo"] != "script" and c["mb"] >= max(sobra, 1)), -c["mb"])):
        veces = _cerradas[(c["sesion"], c["nombre"])]
        veces[:] = [t for t in veces if t > hace]
        if len(veces) >= RELANZA:
            continue
        try:
            # También si la orden corre en otra carpeta: el trabajo es de ahí.
            vedada = recursos.vedada(medidas[c["sesion"]]["carpeta"])
            if vedada:
                raise recursos.NoSeApaga(f"Es de una sesión de «{vedada}», que tiene puesto «no tocar nunca».")
            plan = recursos.plan_de_apagado(c["clave"])
            todo = bool(plan["lanzador"] and plan["todo"])
            ademas = [*([plan["lanzador"]] if todo else []), *plan["todo" if todo else "uno"]["otras"]]
            r = recursos.apagar(c["clave"], todo=todo, firma=plan["todo" if todo else "uno"]["firma"], respetar=dejadas)
        except (recursos.NoSeApaga, LookupError) as exc:
            if (c["clave"], str(exc)) not in _negadas:      # una vez: esto late cada 20 s
                _negadas.add((c["clave"], str(exc)))
                print(f"[vigilancia] no se cierra {c['nombre']}: {exc}", flush=True)
            continue
        if not r["nombre"]:
            continue            # se fue sola
        veces.append(time.monotonic())
        if not r["apagado"]:
            _sordos.add(c["clave"])
        _apuntar(con, g, c, limite, motivo, ", ".join(ademas[:6]) + (" y más" if len(ademas) > 6 else ""), r["apagado"])
        return f"{c['nombre']} ({_gb(c['mb'])}) de {medidas[c['sesion']]['nombre'] or c['sesion'][:8]}" + ("" if r["apagado"] else ": no hizo caso")
    return ""


def _apuntar(con: sqlite3.Connection, g: dict[str, Any], c: dict[str, Any], limite: int, motivo: str, con_ello: str, hecho: bool) -> None:
    con.execute("INSERT INTO cierre (cuando, sesion, que, mb, usaba_mb, limite_mb, motivo, con_ello, hecho) VALUES (?,?,?,?,?,?,?,?,?)",
                (ahora(), c["sesion"], c["nombre"], c["mb"], g["mb"], limite, motivo, con_ello, int(hecho)))
    con.execute("DELETE FROM cierre WHERE id <= (SELECT MAX(id) FROM cierre) - ?", (CIERRES,))
    con.commit()


def cierres(con: sqlite3.Connection, cuantos: int = 10) -> list[dict[str, Any]]:
    """Lo último que cerró, de lo más nuevo a lo más viejo."""
    return [dict(f) for f in con.execute("SELECT * FROM cierre ORDER BY id DESC LIMIT ?", (cuantos,))]


# ── Lo que se le dice a cada una ─────────────────────────────────────────────


def _gb(mb: float) -> str:
    return f"{mb / 1024:.1f}".replace(".", ",").removesuffix(",0") + " GB"


def _frase(modo: str, fija: bool, tope: int | None = None) -> str:
    """Lo que se explica una vez. Los números van aparte, que cambian. `tope`, el que
    de verdad las frena a todas, si lo puso su usuario aquí."""
    if modo == "cerrar":
        que = ("si la pasas, cierra lo que más ocupe de lo tuyo" if fija else
               "si la pasas y sobra memoria, no pasa nada; si falta para las demás, cierra lo que más ocupe de la que más se haya pasado de su parte") \
            + ". Nunca te cierra a ti, y te dice qué cerró y por qué"
    else:
        que = "no cierra nada"
    return ("Memoria: " + ("tu usuario te fijó una cantidad" if fija else "el hub de tu usuario reparte la de la máquina entre las sesiones que están trabajando, según su prioridad")
            + f". Cuenta lo que abras y lo de tus subagentes; el hub lo mide cada 20 segundos y te avisa al 80 %; {que}. "
            "Planea con eso: pruebas por partes, lo pesado de uno en uno y los servidores cerrados al acabar."
            + (f" Entre todas tienen un tope de {_gb(tope)}: al llegar, el sistema las frena y van más lentas." if tope else "")
            + (" Si algo tuyo termina solo, con «Terminated» o código 143, puede ser esto: no lo relances igual." if modo == "cerrar" else ""))


def _parte(g: dict[str, Any] | None, nueva: int = 0) -> str:
    if g is None:
        return f"Memoria: ahora te tocan {_gb(nueva)}."
    if g["fijo"]:
        return f"Memoria: {'a tu equipo entero, ' if g['clave'].startswith('e:') else ''}{_gb(g['limite'])}, fijos."
    return f"Memoria: ahora te tocan {_gb(g['limite'])}."


def _aviso(modo: str, g: dict[str, Any], medidas: dict[str, Any]) -> str:
    mayores = sorted((c for s in g["sesiones"] for c in medidas.get(s, {}).get("cosas", ())), key=lambda c: -c["mb"])[:2]
    ocupa = f" Lo que más ocupa: {' y '.join(f'{c['nombre']} ({_gb(c['mb'])})' for c in mayores)}." if mayores else ""
    quien = "tu equipo va" if g["clave"].startswith("e:") else "vas"
    luego = "" if modo != "cerrar" else f" {'La has pasado: si sigue así' if g['mb'] > g['limite'] else 'Si la pasas'}, el hub cerrará lo mayor." if g["fijo"] else " Si falta para las demás, el hub cerrará lo mayor."
    return f"Memoria: {quien} en {_gb(g['mb'])} de {_gb(g['limite'])}.{ocupa} Suelta lo que no uses antes de abrir más.{luego}"


_PORQUE = {"limite": "ibas en {va} y tu usuario te fijó {tope}",
           "parte": "ibas en {va}, tu parte eran {tope} y hacía falta memoria para las demás sesiones",
           "apuro": "la máquina se estaba quedando sin memoria e ibas en {va}, con {tope} de parte"}


def _dice_cierre(f: dict[str, Any]) -> str:
    porque = _PORQUE[f["motivo"]].format(va=_gb(f["usaba_mb"]), tope=_gb(f["limite_mb"]))
    if not f["hecho"]:
        return f"El hub le pidió a «{f['que']}» ({_gb(f['mb'])}) que terminara y no hizo caso: {porque}. Ciérralo tú."
    ademas = f", y con ello {f['con_ello']}" if f["con_ello"] else ""
    return f"El hub cerró «{f['que']}» ({_gb(f['mb'])}){ademas}: {porque}. No falló el programa. No lo relances igual: pártelo, o que use menos memoria."


def _publicar(con: sqlite3.Connection, modo: str, medidas: dict[str, Any], grupos: list[dict[str, Any]], nueva: int) -> None:
    sesiones: dict[str, dict[str, Any]] = defaultdict(dict)
    tope = reparto.tope_que_frena_mb(con)
    for g in grupos:            # la fijada a la sesión va antes que la de su equipo
        for s in g["sesiones"]:
            d = sesiones[s]
            d.setdefault("mb", g["limite"])
            d["entra"] = d.get("entra", False) or g.get("entra", False)
            d["parte"] = f"{d['parte']} {_parte(g)}" if "parte" in d else _parte(g)
            if g["frena"]:
                d.setdefault("frena", g["frena"])       # por qué no arranca otro subagente suyo
            if g["fijo"]:
                d["frase"] = _frase(modo, True, tope)
            if _nivel.get(g["clave"], 0) > d.get("nivel", 0):
                d.update(nivel=_nivel[g["clave"]], aviso=_aviso(modo, g, medidas))
    if modo != "apagado":
        for f in reversed(cierres(con, 20)):
            if time.time() - instante(f["cuando"]).timestamp() < 3600:
                sesiones[f["sesion"]].setdefault("cierres", []).append({"id": f["id"], "cuando": f["cuando"], "dice": _dice_cierre(f)})
    texto = json.dumps({"formato": 1, "jugando": juego.puesto(con), "frase": "" if modo == "apagado" else _frase(modo, False, tope), "mb": nueva,
                        "parte": "" if modo == "apagado" else _parte(None, nueva), "sesiones": sesiones}, ensure_ascii=False, sort_keys=True)
    _podar()
    try:
        if archivo().read_text(encoding="utf-8") == texto:
            os.utime(archivo())         # sigue mirando: sin esto, lo de ahora parecería viejo
            return
    except OSError:
        pass
    archivo().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=archivo().parent, prefix="ram.")      # nace 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, archivo())
    finally:
        Path(tmp).unlink(missing_ok=True)


def _podar() -> None:
    """Fuera lo que se apuntó haber dicho a quien ya no está. Una vez por hora."""
    global _podado
    if time.time() - _podado < 3600:
        return
    _podado = time.time()
    for r in (archivo().parent / "dicho").glob("*"):
        try:
            if time.time() - r.stat().st_mtime > 14 * 86400:
                r.unlink()
        except OSError:
            continue
