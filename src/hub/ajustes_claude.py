"""Poner y quitar lo que el hub añade a Claude Code: el hook y la regla
(C-0604, decisión 528).

Son cinco piezas, en todas las sesiones de quien usa el hub, y cada una se pone
y se quita sola:

- **`encendido`** (528): un hook en `~/.claude/settings.json`, que apunta qué
  abre cada orden, y una regla en `~/.claude/rules/hub.md`, que le pide a Claude
  decir para qué es lo que deja encendido y cerrarlo al terminar.
- **`equipos`** (532): el hook del organigrama. Mirando, le dice a cada sesión
  su equipo y apunta los mensajes; aplicando, además niega los que no tocan, y
  a cambio los que sí llegan sin preguntar (`crossSessionInbound: accept`). 🔴
  Las dos cosas entran y salen en **una sola escritura**: sin el freno, ese
  permiso dejaría que cualquier sesión le hablara a cualquiera.
- **`semana`** (533): el hook que le dice a cada sesión cuánto va de la semana de
  Claude y qué margen le queda.
- **`cupo`** (535 y 539): el hook que no deja arrancar al subagente que no cabe en
  la memoria. No hay un número máximo.
- **`ram`** (536): el hook que le dice cuánta memoria tiene, y qué se le cerró y por qué.

🔴 `settings.json` lo escribe su dueño: se cambia sólo la entrada del hub, se
guarda antes una copia, y si no se entiende no se toca. `encendido` y `equipos`
los pulsa el dueño; `semana`, `cupo` y `ram` son parte del funcionamiento normal y los
pone el instalador una vez, diciéndolo (`estrenar`): si él los quita, no vuelven.
`CLAUDE.md` no se toca nunca.
"""

from __future__ import annotations

import hashlib
import json
import os
import shlex
import shutil
import sqlite3
import sys
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import config, db, declarado, incidencias, tmux

_GANCHOS = Path(__file__).resolve().parent / "ganchos"
GANCHO = _GANCHOS / "encendido.py"
ESQUEMA = _GANCHOS / "esquema.py"
SEMANA = _GANCHOS / "semana.py"
CUPO = _GANCHOS / "cupo.py"
RAM = _GANCHOS / "ram.py"
#: Las que vienen encendidas.
DE_SERIE = ("semana", "cupo", "ram")
#: Pieza → cómo se reconoce su hook, sea el de esta instalación o el de otra anterior.
_MARCAS = {"encendido": "/hub/ganchos/encendido.py", "equipos": "/hub/ganchos/esquema.py", "semana": "/hub/ganchos/semana.py", "cupo": "/hub/ganchos/cupo.py", "ram": "/hub/ganchos/ram.py"}
_AVISAN = ("SessionStart", "UserPromptSubmit", "PostToolBatch")
_ENTRADA = "crossSessionInbound"
#: El Claude Code más viejo que se ha mirado y conoce `PostToolBatch` con su
#: `additionalContext` (547). Su historial público no dice cuándo llegó; sí que antes
#: de la 2.1.101 un evento desconocido hacía que ignorara `settings.json` entero, con
#: los permisos de su dueño, y que después abre un aviso en cada sesión.
CLAUDE_MINIMO = (2, 1, 183)
#: El que hace caso de `onFailure: block`, que es lo que frena al aplicar (su documentación).
CLAUDE_APLICA = (2, 1, 295)

REGLA = """\
# Lo que dejas encendido

El hub de esta máquina enseña qué hay encendido y qué sesión lo abrió. Cuando
abras algo que siga vivo después de la orden (un servidor, un navegador, un
guion de fondo):

- Antes de usar un puerto, mira si está libre: `{hub} puerto N`.
- Di para qué es en la descripción de la orden, en español llano.
- Al terminar, ciérralo tú, por su número de proceso.
- Si tiene que quedarse, di por qué:
  `{hub} declarar --puerto N --se-queda "motivo"` (o `--guion nombre.py`).
"""


class NoSeEntiende(ValueError):
    """`settings.json` no se deja leer, o esta máquina no podría cumplirlo: no se toca."""


def _hay_python() -> bool:
    """Si los hooks encontrarán `python3`. Sin contar el del propio hub: `uv run` lo
    pone el primero, y las sesiones de su dueño no lo ven."""
    propio = Path(sys.prefix) / "bin"
    return bool(shutil.which("python3", path=os.pathsep.join(p for p in tmux.path_de_usuario().split(os.pathsep) if Path(p) != propio)))


def _claude() -> tuple[tuple[int, ...] | None, str]:
    """La versión de su Claude Code y cómo se dice; None si no se pudo saber."""
    dice = incidencias.claude_code()
    try:
        return tuple(int(x) for x in dice.split(".")), dice
    except ValueError:
        return None, dice


def _comprobar(pieza: str, aplica: bool = False, seguro: bool = False) -> None:
    """Que esos hooks vayan a funcionar, **antes** de escribir nada. `seguro`: sin
    poder saber la versión, tampoco; a quien lo pulsa sí se le deja."""
    if not _hay_python():
        raise NoSeEntiende("Falta el programa python3, que es quien lo hace. Instálalo y vuelve a intentarlo.")
    if pieza == "encendido":
        return
    hace_falta = CLAUDE_APLICA if aplica else CLAUDE_MINIMO
    version, dice = _claude()
    if version is None and seguro:
        raise NoSeEntiende(f"No se sabe qué Claude Code tienes ({dice}). Si quieres, enciéndelo tú en Equipos → Coordinación.")
    if version is not None and version < hace_falta:
        raise NoSeEntiende(f"Tu Claude Code es el {dice} y hace falta el {'.'.join(map(str, hace_falta))} o uno más nuevo. Actualízalo y enciéndelo en Equipos → Coordinación.")


def _carpeta() -> Path:
    return Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def _ajustes() -> Path:
    # Quien lo tiene en su repositorio de configuración lo enlaza: se escribe
    # el archivo de verdad, no se cambia el enlace por una copia.
    return Path(os.path.realpath(_carpeta() / "settings.json"))


def _regla() -> Path:
    return _carpeta() / "rules" / "hub.md"


def _orden() -> str:
    # Si el hub ya no está, que calle: un hook roto se ve en cada orden.
    g = shlex.quote(str(GANCHO))
    return f"[ ! -r {g} ] || python3 -I -S {g} {shlex.quote(str(declarado.buzon()))}"


def _entradas(pieza: str, aplica: bool = False) -> list[tuple[str, dict[str, Any]]]:
    """Lo que esa pieza pone en `hooks`: `(evento, grupo)`."""
    if pieza == "encendido":
        return [("PreToolUse", {"matcher": "Bash", "hooks": [{"type": "command", "command": _orden(), "timeout": 5}]})]
    g, carpeta = shlex.quote(str({"semana": SEMANA, "cupo": CUPO, "ram": RAM}.get(pieza, ESQUEMA))), shlex.quote(str(declarado.buzon().parent))
    avisa = {"type": "command", "command": f"[ ! -r {g} ] || python3 -I -S {g} {carpeta}", "timeout": 5}
    if pieza in ("semana", "ram"):
        return [(e, {"hooks": [avisa]}) for e in _AVISAN]
    if pieza == "cupo":
        return [*((e, {"hooks": [avisa]}) for e in _AVISAN), ("PreToolUse", {"matcher": "Agent|Workflow", "hooks": [avisa]})]
    # Al aplicar no hay «si no está, que calle»: si falta o tarda, el mensaje no sale.
    mira = {"type": "command", "command": f"python3 -I -S {g} {carpeta} aplica", "timeout": 5, "onFailure": "block"} if aplica else avisa
    return [*((e, {"hooks": [avisa]}) for e in _AVISAN), ("PreToolUse", {"matcher": "SendMessage", "hooks": [mira]})]


def _texto_regla() -> str:
    # `-P`: sin él, un `signal.py` de la carpeta donde se esté se importaría
    # en vez del de Python. Y HUB_HOME, si no es el de siempre: una sesión no
    # lo tiene, y apuntaría en otra base.
    casa = "" if config.HUB_HOME == Path.home() / ".local/share/hub" else f"HUB_HOME={shlex.quote(str(config.HUB_HOME))} "
    texto = REGLA.format(hub=f"{casa}{shlex.quote(str(Path(sys.prefix) / 'bin' / 'python'))} -P -m hub.recursos")
    return f"{texto}\n<!-- hub {_firma(texto)} -->\n"


def _firma(texto: str) -> str:
    return hashlib.sha256(texto.strip().encode()).hexdigest()[:12]


def _regla_hoy() -> str:
    """De quién es `rules/hub.md`: «no» hay, «hub» (tal como la dejó), «suya»
    (la del hub, cambiada por él) o «ajena»."""
    try:
        texto = _regla().read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "no"
    cuerpo, _, cola = texto.rpartition("<!-- hub ")
    if cola.strip() == f"{_firma(cuerpo)} -->":
        return "hub"
    return "suya" if texto.startswith(REGLA.split("\n", 1)[0]) else "ajena"


def _leer() -> tuple[dict[str, Any], bytes | None]:
    """Los ajustes y sus bytes, para saber al guardar si alguien los cambió."""
    try:
        crudo = _ajustes().read_bytes()
        datos = json.loads(crudo)
    except FileNotFoundError:
        return {}, None
    except (OSError, ValueError) as exc:
        raise NoSeEntiende("No se entiende el settings.json de Claude Code, así que no se ha tocado.") from exc
    ganchos = datos.get("hooks", {}) if isinstance(datos, dict) else None
    # Todos los eventos, no sólo los que usa el hub: al quitar se recorren enteros.
    listas = [*ganchos.values()] if isinstance(ganchos, dict) else [None]
    if not all(isinstance(x, list) and all(isinstance(g, dict) and isinstance(g.get("hooks", []), list) for g in x) for x in listas):
        raise NoSeEntiende("El settings.json de Claude Code no tiene la forma esperada, así que no se ha tocado.")
    return datos, crudo


def _es_del_hub(h: Any, pieza: str | None = None) -> bool:
    """El de esta instalación o el de una anterior, en otra carpeta."""
    marcas = _MARCAS.values() if pieza is None else (_MARCAS[pieza],)
    return isinstance(h, dict) and any(m in str(h.get("command") or "") for m in marcas)


def _puestas(datos: dict[str, Any], pieza: str | None = None) -> list[tuple[str, dict[str, Any]]]:
    """Las entradas del hub que hay, con la misma forma que `_entradas`."""
    return [(e, {**g, "hooks": [h]}) for e, grupos in datos.get("hooks", {}).items() if isinstance(grupos, list)
            for g in grupos if isinstance(g, dict) for h in g.get("hooks") or [] if _es_del_hub(h, pieza)]


def _iguales(a: list[tuple[str, dict[str, Any]]], b: list[tuple[str, dict[str, Any]]]) -> bool:
    return sorted(map(repr, a)) == sorted(map(repr, b))


def estado() -> dict[str, Any]:
    """`{"puesto", "gancho", "regla", "error", "equipos", "semana", "cupo", "ram"}`. `puesto`: el hook y
    la regla de lo encendido, los dos y al día; una regla que él retocó vale como
    está. `equipos`: «no», «observa», «aplica» o, si no está entero, «a medias». `semana`,
    `cupo` y `ram`: si ese hook está puesto y al día."""
    try:
        datos, error = _leer()[0], ""
    except NoSeEntiende as exc:
        datos, error = {}, str(exc)
    gancho = _iguales(_puestas(datos, "encendido"), _entradas("encendido"))
    hay = _puestas(datos, "equipos")
    abierto = _freno(datos) or datos.get(_ENTRADA) == "accept" and _de_antes().exists()
    equipos = "a medias" if (hay or abierto) and (not hay or datos.get("disableAllHooks")) else "no" if not hay else "observa" if _iguales(hay, _entradas("equipos")) and not abierto else \
        "aplica" if _iguales(hay, _entradas("equipos", True)) and datos.get(_ENTRADA) == "accept" else "a medias"
    de = _regla_hoy()
    regla = de == "suya" or de == "hub" and _regla().read_text(encoding="utf-8") == _texto_regla()
    return {"puesto": gancho and regla, "gancho": gancho, "regla": regla, "error": error, "equipos": equipos,
            **{p: not datos.get("disableAllHooks") and _iguales(_puestas(datos, p), _entradas(p)) for p in DE_SERIE}}


def _freno(datos: dict[str, Any]) -> bool:
    """Si está el hook que niega, el de esta instalación o el de otra."""
    return any(str(h["command"]).endswith(" aplica") for _, g in _puestas(datos, "equipos") for h in g["hooks"])


def _sin_el_hub(datos: dict[str, Any], pieza: str | None = None) -> dict[str, Any]:
    ganchos = {}
    for evento, grupos in datos.get("hooks", {}).items():
        quedan = []
        for g in grupos if isinstance(grupos, list) else []:
            if isinstance(g, dict) and any(_es_del_hub(h, pieza) for h in g.get("hooks") or []):
                suyos = [h for h in g["hooks"] if not _es_del_hub(h, pieza)]
                if not suyos:
                    continue
                g = {**g, "hooks": suyos}
            quedan.append(g)
        if quedan or not grupos:
            ganchos[evento] = quedan if isinstance(grupos, list) else grupos
    nuevo = {k: v for k, v in datos.items() if k != "hooks"}
    if ganchos or datos.get("hooks") == {}:
        nuevo["hooks"] = ganchos
    if pieza in (None, "equipos") and datos.get(_ENTRADA) == "accept" and (_de_antes().exists() or _freno(datos)):
        # Lo dejó puesto el hub, y él no lo ha cambiado: vuelve lo que había.
        # 🔴 Sin la nota —otra instalación, o se perdió— se quita igual: ese
        # permiso no se queda nunca sin su freno.
        nuevo.pop(_ENTRADA)
        valor = _valor_de_antes()
        if valor is not None:
            nuevo[_ENTRADA] = valor
    return nuevo


def _de_antes() -> Path:
    """Qué tenía él en `crossSessionInbound` cuando el hub lo cambió."""
    return declarado.buzon().with_name("mensajes-antes-del-hub.json")


def _valor_de_antes() -> Any:
    try:
        return json.loads(_de_antes().read_text(encoding="utf-8"))["valor"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def poner(pieza: str = "encendido", aplica: bool = False) -> None:
    """Pone esa pieza, o la cambia a como se pide. `aplica` es sólo de `equipos`."""
    if pieza == "encendido" and _regla_hoy() == "ajena":
        raise NoSeEntiende("Ya tienes un hub.md en las reglas de Claude Code que no es del hub, así que no se ha tocado.")
    _comprobar(pieza, aplica)
    declarado.buzon().parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    abre = pieza == "equipos" and aplica

    def con_el_hub(datos):
        if pieza in ("equipos", *DE_SERIE) and datos.get("disableAllHooks"):
            raise NoSeEntiende("Tu Claude Code tiene apagados todos los hooks (disableAllHooks), así que no haría caso.")
        nuevo = _sin_el_hub(datos, pieza)
        ganchos = dict(nuevo.get("hooks", {}))
        for evento, grupo in _entradas(pieza, aplica):
            ganchos[evento] = [*ganchos.get(evento, []), grupo]
        if abre:
            # Antes de escribir los ajustes: si se corta en medio, sobra una
            # nota y no falta el dato de cómo volver.
            _escribir(_de_antes(), (json.dumps({"valor": nuevo.get(_ENTRADA)}) + "\n").encode(), 0o600)
            nuevo[_ENTRADA] = "accept"
        return {**nuevo, "hooks": ganchos}

    # Primero lo que puede fallar: una regla sin su hook no apunta nada.
    _cambiar(con_el_hub)
    _estreno(pieza)
    if pieza == "equipos" and not abre:
        _de_antes().unlink(missing_ok=True)
    if pieza == "encendido" and _regla_hoy() != "suya":
        _escribir(_regla(), _texto_regla().encode())


def quitar(pieza: str | None = None) -> bool:
    """Esa pieza fuera; sin decir cuál, todo lo del hub. Si él retocó la regla,
    se queda —es suya— y devuelve False."""
    _cambiar(lambda datos: _sin_el_hub(datos, pieza))
    if pieza in (None, "equipos"):
        _de_antes().unlink(missing_ok=True)
    for p in DE_SERIE if pieza is None else (pieza,):
        _estreno(p)
    if pieza in ("equipos", *DE_SERIE):
        return True
    if _regla_hoy() == "hub":
        _regla().unlink(missing_ok=True)
    return _regla_hoy() != "suya"


def _estrenadas() -> Path:
    """Qué piezas de serie ya se pusieron o quitaron alguna vez."""
    return declarado.buzon().with_name("estrenadas.json")


def _estreno(pieza: str | None) -> list[str]:
    try:
        ya = [p for p in json.loads(_estrenadas().read_text(encoding="utf-8")) if p in DE_SERIE]
    except (OSError, ValueError, TypeError):
        ya = []
    if pieza in DE_SERIE and pieza not in ya:
        ya.append(pieza)
        _escribir(_estrenadas(), (json.dumps(ya) + "\n").encode(), 0o600)
    return ya


def estrenar() -> list[str]:
    """Pone las de serie que nunca se han puesto ni quitado, y dice cuáles. Lo
    llaman el instalador y el actualizador. Sin Claude Code no crea nada, y la
    entrada de otra instalación del hub no se pisa. Si no puede, lo dice y no las da
    por estrenadas: se vuelve a intentar en la siguiente actualización."""
    from . import cupo, semana

    if not _carpeta().is_dir():
        return []
    datos = _leer()[0]
    faltan = [p for p in DE_SERIE if p not in _estreno(None) and not _puestas(datos, p)]
    if not faltan or datos.get("disableAllHooks"):
        return []
    _comprobar("ram", seguro=True)
    con = db.abrir()        # con sus tablas: si la web no se reinició, aún no las tiene
    try:            # antes lo que leen que los hooks: que no empiecen callados
        semana.publicar(con)
        cupo.publicar(con)
    finally:
        con.close()
    for p in faltan:
        poner(p)
    return faltan


def _cambiar(como: Callable[[dict[str, Any]], dict[str, Any]]) -> None:
    """Lee, cambia y guarda. Claude Code escribe el mismo archivo: si cambió
    mientras tanto, se vuelve a empezar sobre lo nuevo."""
    for _ in range(5):
        datos, crudo = _leer()
        nuevo = como(datos)
        if nuevo == datos:
            return
        if crudo and not _puestas(datos):
            # Cómo estaba antes del hub. En su carpeta y no al lado: ésta puede
            # ser un repositorio, y ahí dentro puede haber llaves.
            _escribir(declarado.buzon().with_name("settings-antes-del-hub.json"), crudo, 0o600)
        texto = json.dumps(nuevo, ensure_ascii=False, indent=2) + "\n"
        try:
            listo = texto.encode()
        except UnicodeEncodeError:      # medio emoji suelto: escapado, como venía
            listo = (json.dumps(nuevo, indent=2) + "\n").encode()
        if _escribir(_ajustes(), listo, sigue=crudo):
            return
    raise NoSeEntiende("El settings.json de Claude Code está cambiando ahora mismo: vuelve a intentarlo.")


_NO_MIRAR = object()


def _escribir(ruta: Path, datos: bytes, modo: int = 0o644, sigue: Any = _NO_MIRAR) -> bool:
    """Entero o nada: Claude Code lo relee en cuanto cambia. Con `sigue`, sólo
    si el archivo todavía es ése; si no, False."""
    ruta.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=ruta.parent, prefix=ruta.name + ".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(datos)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, (ruta.stat().st_mode & 0o777) if ruta.exists() else modo)
        if sigue is not _NO_MIRAR and (ruta.read_bytes() if ruta.exists() else None) != sigue:
            return False
        os.replace(tmp, ruta)
        return True
    finally:
        Path(tmp).unlink(missing_ok=True)


_QUE_HACE = {"semana": "cada sesión sabe cuánto lleva de tu semana, si tu barra de estado lo apunta", "cupo": "si queda memoria para otro subagente", "ram": "cuánta memoria tiene"}


def main(argv: list[str] | None = None) -> int:
    orden = (sys.argv[1:] if argv is None else argv) or ["estado"]
    if orden[0] not in ("estado", "poner", "quitar", "estrenar"):
        print("uso: python -m hub.ajustes_claude [estado|poner|quitar|estrenar]", file=sys.stderr)
        return 2
    try:
        antes = estado()
        if orden[0] == "estrenar":
            puestas = estrenar()
            if puestas:
                print(f"Añadido a tu Claude Code: {', '.join(_QUE_HACE[p] for p in puestas)}. Se quita en Equipos → Coordinación.")
            return 0
        if orden[0] == "poner":
            poner()
        elif orden[0] == "quitar" and not quitar():
            print("Tu hub.md se queda en las reglas de Claude Code: lo habías cambiado.")
    except (NoSeEntiende, OSError, sqlite3.Error, db.BaseIlegible) as exc:
        print(exc, file=sys.stderr)
        return 1
    e = estado()
    if orden[0] == "quitar" and not (antes["gancho"] or antes["regla"] or antes["equipos"] != "no" or any(antes[p] for p in DE_SERIE)):
        print("No estaba puesto.")
        return 0
    print(e["error"] or ("Puesto." if e["puesto"] else "A medias o de otra instalación." if e["gancho"] or e["regla"] else "Sin poner."))
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
