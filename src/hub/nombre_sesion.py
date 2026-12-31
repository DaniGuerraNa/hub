"""El nombre de una sesión de Claude, uno solo en todo el hub (C-0610, decisión 534).

Manda el que le puso el dueño (`equipo_sesion.apodo`) y la ventana de tmux es su
reflejo: así la pestaña, el árbol, los selectores y la barra de tmux dicen lo
mismo sin que ninguno sepa de apodos. Se puede poner desde Equipos o desde
Trabajo, y es el mismo.

El reflejo va por comparación y no por aviso: cada ventana lleva una marca
(`@hub_nombre`) con qué sesión es, qué nombre se le puso y cómo le quedó. Si el
de Equipos cambió, se pone en la ventana; si cambió el de la ventana —la renombró
desde tmux—, ése pasa a ser el de la sesión. Lo mismo una que él ya había
nombrado a mano y no tenía marca. Una sesión que vuelve con `--resume` en otra
ventana lo recupera en un latido, y la que lo tenía deja de llevarlo.

Una ventana con dos Claude no tiene un nombre claro: se queda como está. Las
que abre el hub para sus agentes, también. Y un nombre repetido en dos ventanas
no dice cuál es cuál: no se adopta.

Y el que usa Claude Code —el de su cuadro, el de `/resume` y con el que las
sesiones se escriben entre ellas— también es ése (C-0613): se deja en
`nombres.json` y lo pone el hook `ganchos/semana.py` en el siguiente mensaje. Si
él la llama de otra forma con `/rename`, manda lo último que hizo.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
from collections import Counter
from pathlib import Path
from typing import Any

from . import config, declarado, equipos, tmux


#: El nombre lo escribió él en la ventana, no en Equipos.
_DE_LA_VENTANA = ":ventana"


def _huella(apodo: str) -> str:
    return hashlib.sha256(apodo.encode()).hexdigest()[:8]


def _poner(pane: str, sesion: str, apodo: str) -> None:
    quedo = tmux.poner_nombre(pane, apodo)
    tmux.marcar_nombre(pane, f"{sesion}:{_huella(apodo)}:{_huella(quedo)}")


def _ventanas() -> list[dict[str, Any]]:
    """Las ventanas de ahora: `{pane, session, indice, nombre, marca, sesiones}`,
    sin las de los agentes del hub. `sesiones`: los Claude que hay dentro."""
    from . import asistente, snapshotter      # aquí: `snapshotter` importa este módulo

    paneles = tmux.listar_paneles()
    claudes = snapshotter.claude_por_panel() if paneles else {}
    juntas: dict[tuple[str, int], dict[str, Any]] = {}
    for p in paneles:
        v = juntas.setdefault((p["session"], p["window_idx"]), {
            "pane": p["pane_id"], "session": p["session"], "indice": p["window_idx"], "nombre": p.get("nombre_ventana") or "",
            "a_mano": bool(p.get("a_mano")), "marca": p.get("marca") or "", "sesiones": set(), "del_hub": p["session"] == asistente.SESION})
        if p["pane_id"] in claudes:
            v["sesiones"].add(claudes[p["pane_id"]])
            v["programa"] = p["comando"]
            v["del_hub"] |= Path(p["cwd"]).is_relative_to(config.HUB_HOME)
    return [v for v in juntas.values() if not v["del_hub"]]


def _suyos(con: sqlite3.Connection, ventanas: list[dict[str, Any]], apodos: dict[str, str]) -> set[str]:
    """Los nombres de ventana que escribió él y señalan a una sola sesión."""
    dados = {f["nombre"] for f in con.execute("SELECT nombre FROM slot")}
    veces = Counter([*(v["nombre"] for v in ventanas), *(a for s, a in apodos.items() if not any(s in v["sesiones"] for v in ventanas))])
    return {v["nombre"] for v in ventanas if v["a_mano"] and veces[v["nombre"]] == 1 and v["nombre"] not in apodos.values()
            and v["nombre"] != v.get("programa") and tmux.lo_puso_el(v["nombre"], {*dados, v["session"]})}


def proyectar(con: sqlite3.Connection) -> int:
    """Deja igual el nombre de cada sesión y el de su ventana. Devuelve cuántas
    cambió. En cada latido y tras guardar en Equipos."""
    _de_rename(con)
    _publicar(equipos.apodos(con))
    apodos, ventanas, cambiadas = equipos.apodos(con), _ventanas(), 0
    abiertas = {s for v in ventanas for s in v["sesiones"]}
    suyos = _suyos(con, ventanas, apodos)
    for v in ventanas:
        una = next(iter(v["sesiones"])) if len(v["sesiones"]) == 1 else ""
        apodo, (de, puesto, quedo) = apodos.get(una), (v["marca"].split(":") + ["", ""])[:3]
        igual, adopta = _huella(v["nombre"]) == quedo, una and v["nombre"] in suyos
        try:
            if apodo and (de, puesto) == (una, _huella(apodo)):
                if igual or not adopta:
                    continue
                _adoptar(con, v, una)                   # la renombró él desde tmux
            elif apodo:
                _poner(v["pane"], una, apodo)
            elif de and (de == una or (de not in v["sesiones"] and (una or de in abiertas))):
                # Él lo quitó, o la sesión que se llamaba así ya no es la de
                # aquí. Cerrada y sin nadie en su sitio, se deja: puede volver.
                # Con otro Claude dentro, el que él escribió en la propia ventana
                # se queda en ella: borrarlo lo perdería.
                es_de_la_ventana = una and de != una and v["marca"].endswith(_DE_LA_VENTANA)
                (tmux.soltar_nombre if igual and not es_de_la_ventana else tmux.quitar_marca)(v["pane"])
            elif adopta and not de:
                _adoptar(con, v, una)                   # ya la había nombrado a mano
            else:
                continue
            cambiadas += 1
        except (RuntimeError, tmux.DestinoInvalido) as exc:     # una que se cerró justo ahora no deja a las demás sin el suyo
            print(f"[nombres] no se pudo poner el de {v['session']}:{v['indice']}: {exc}", flush=True)
    return cambiadas


def archivo() -> Path:
    """Lo que lee el hook."""
    return declarado.buzon().with_name("nombres.json")


def _publicar(apodos: dict[str, str]) -> None:
    texto = json.dumps({"formato": 1, "sesiones": apodos}, ensure_ascii=False, sort_keys=True)
    try:
        if archivo().read_text(encoding="utf-8") == texto:
            return
    except OSError:
        pass
    archivo().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd, tmp = tempfile.mkstemp(dir=archivo().parent, prefix="nombres.")      # nace 600
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(texto)
        os.replace(tmp, archivo())
    finally:
        Path(tmp).unlink(missing_ok=True)


def _de_rename(con: sqlite3.Connection) -> None:
    """La que él llamó de otra forma con `/rename`, después de que el hub le
    pusiera el suyo: si no se lo había puesto aún, manda Equipos."""
    from . import recursos

    apodos = equipos.apodos(con)
    for s, x in recursos.sesiones().items():
        nombre = equipos.nombre_limpio(x.get("nombre") or "")
        if not (x["viva"] and x.get("lo_llamo_el") and apodos.get(s) and nombre and nombre != apodos[s]):
            continue
        try:
            puesto = json.loads((archivo().parent / "dicho" / f"nombre-{s}.json").read_text(encoding="utf-8")).get("n")
        except (OSError, ValueError, AttributeError):
            continue
        if puesto == apodos[s]:
            equipos.apodar(con, s, nombre)


def _adoptar(con: sqlite3.Connection, v: dict[str, Any], sesion: str) -> None:
    apodo = equipos.nombre_limpio(v["nombre"])
    # Primero guardarlo: con la marca y sin guardar, el siguiente latido lo daría
    # por quitado. La ventana ya se llama así: sólo se marca. 🔴 No se vuelve a
    # escribir, que un signo que tmux escapa crecería en cada latido.
    equipos.apodar(con, sesion, apodo)
    tmux.marcar_nombre(v["pane"], f"{sesion}:{_huella(apodo)}:{_huella(v['nombre'])}{_DE_LA_VENTANA}")


def renombrar(con: sqlite3.Connection, session: str, indice: int, nombre: str) -> None:
    """Lo que hace «Renombrar» en Trabajo: si en esa ventana hay un solo Claude,
    es el nombre de su sesión; si no, sólo el de la ventana."""
    tmux.validar_sesion(session)
    v = next((x for x in _ventanas() if (x["session"], x["indice"]) == (session, int(indice))), None)
    limpio = equipos.nombre_limpio(nombre)
    if v and limpio and len(v["sesiones"]) == 1:
        # Primero tmux, que es lo que puede fallar y él está mirando.
        (sesion,) = v["sesiones"]
        _poner(v["pane"], sesion, limpio)
        equipos.apodar(con, sesion, limpio)
        return
    tmux.renombrar_ventana(session, indice, nombre)
    if v and v["marca"]:
        tmux.quitar_marca(v["pane"])
