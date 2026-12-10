"""Qué versión del hub corre aquí, cuál se terminó de instalar y si hay otra.

Tres números distintos, y confundirlos es el fallo que esto existe para evitar
(decisión 286):

- **la del código** — `pyproject.toml` de este clon. Cambia con un `git pull`.
- **la instalada** — la que `instalar.sh` o `actualizar.sh` dejaron escrita en
  `HUB_HOME/version.json` al TERMINAR. Si es menor que la del código, alguien
  hizo `git pull` y reinició (lo que decía la documentación hasta la 0.2.0)
  sin completar los pasos de la versión: servicios regenerados, asistente
  refrescado, migraciones. El hub lo dice en todas las pantallas.
- **la publicada** — la etiqueta `vX.Y.Z` más alta del remoto. Se mira cada
  hora desde el ciclo lento, y al entrar en Actualizaciones si lo apuntado
  tiene más de cinco minutos, con `git ls-remote`, que no descarga nada.

🔴 **Nada se actualiza solo** (principio 9). Saber que hay una versión nueva
es información; aplicarla es una acción de la persona, con `actualizar.sh` o
con su botón en Actualizaciones (`actualizacion.py`).

🔴 Mirar el remoto es una consulta a internet, la única que hace el hub por su
cuenta. Se apaga con `HUB_BUSCAR_VERSIONES=0`, y el resultado vive en un
archivo de `HUB_HOME`, no en la base: es un dato que se rehace mirando.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tomllib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import config, reloj

PATRON = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")
ETIQUETA = re.compile(r"refs/tags/v(\d+\.\d+\.\d+)$")
# La versión que se da por instalada cuando no hay `version.json`: todo lo
# anterior al protocolo. Con ella, las migraciones desde la 0.2.0 se aplican.
ANTES_DEL_PROTOCOLO = "0.1.0"
CADA = timedelta(hours=1)
# Al entrar en la pantalla Actualizaciones se mira otra vez si lo apuntado tiene
# más de esto (decisión 296): quien entra ahí quiere saberlo ahora, y un día de
# retraso dejó a un usuario viendo la 0.3.0 con la 0.3.1 ya publicada.
AL_ENTRAR = timedelta(minutes=5)
# Lo apuntado con más de esto ya no es «se mira cada hora»: el ciclo lento no
# está mirando, y la pantalla lo dice en vez de prometerlo (C-0294).
ATRASADO = 2 * CADA


def clave(version: str) -> tuple[int, int, int]:
    """`"0.10.0"` > `"0.9.3"`: se compara por números, nunca como texto."""
    m = PATRON.match(version.strip())
    if not m:
        raise ValueError(f"versión no válida: {version!r} (se espera X.Y.Z)")
    return tuple(int(x) for x in m.groups())  # type: ignore[return-value]


def del_codigo(raiz: Path | None = None) -> str:
    with open((raiz or config.RAIZ_REPO) / "pyproject.toml", "rb") as f:
        return tomllib.load(f)["project"]["version"]


def _archivo_instalada() -> Path:
    return config.HUB_HOME / "version.json"


def _archivo_remota() -> Path:
    return config.HUB_HOME / "version-remota.json"


def instalada() -> str | None:
    """La versión que terminó de instalarse, o `None` si nunca se apuntó."""
    try:
        return json.loads(_archivo_instalada().read_text())["version"]
    except (OSError, ValueError, KeyError):
        return None


def instalada_en() -> float:
    """Cuándo se apuntó la versión instalada, en segundos; 0 si no se sabe."""
    try:
        return datetime.fromisoformat(json.loads(_archivo_instalada().read_text())["en"]).timestamp()
    except (OSError, ValueError, KeyError, TypeError):
        return 0


def registrar(version: str) -> None:
    """La apunta `actualizar.sh` (e `instalar.sh`) al terminar, y sólo entonces."""
    clave(version)
    destino = _archivo_instalada()
    destino.parent.mkdir(parents=True, exist_ok=True)
    tmp = destino.with_suffix(".tmp")
    tmp.write_text(json.dumps({
        "version": version,
        "en": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }) + "\n")
    tmp.replace(destino)


def etiquetas(salida_ls_remote: str, forma: re.Pattern = ETIQUETA, orden=None) -> list[str]:
    """Las versiones de una salida de `git ls-remote --tags`, de menor a mayor.

    Ignora lo que no case con `forma` —por omisión `vX.Y.Z`, la del hub— y
    las referencias `^{}` de etiquetas anotadas. Los kits van por `vX.Y` y
    piden lo mismo con su forma y su `orden` (`kits.ultima_etiqueta`, 492):
    una sola lectura de etiquetas, no dos que divergen.
    """
    vistas = {m.group(1) for linea in salida_ls_remote.splitlines()
              if (m := forma.search(linea.split("\t")[-1].strip()))}
    return sorted(vistas, key=orden or clave)


def buscar_remota(raiz: Path | None = None, *, ahora: datetime | None = None,
                  forzar: bool = False, cada: timedelta | None = None) -> dict | None:
    """Mira la etiqueta más alta del remoto, como mucho una vez cada `cada`
    (por omisión `CADA`, una hora).

    Devuelve lo apuntado, o `None` si está apagado o no hay remoto. Un fallo de
    red no borra la lectura anterior: se apunta el error junto a ella.
    """
    if os.environ.get("HUB_BUSCAR_VERSIONES", "1") == "0":
        return None
    ahora = ahora or datetime.now(timezone.utc)
    previa = remota()
    if previa and not forzar:
        try:
            if ahora - datetime.fromisoformat(previa["mirado_en"]) < (cada or CADA):
                return previa
        except (KeyError, ValueError):
            pass
    raiz = raiz or config.RAIZ_REPO
    datos = dict(previa or {})
    datos["mirado_en"] = ahora.isoformat(timespec="seconds")
    # Un clon sin `origin` (el de desarrollo, una copia suelta) no tiene de
    # dónde mirar: no es un fallo que enseñar, es que no aplica. Sin git, o
    # con git colgado, sí lo es, y se dice en vez de dar un 500 (C-0121).
    try:
        if sin_remoto(raiz):
            return None
    except (OSError, subprocess.SubprocessError) as exc:
        datos["error"] = f"no se pudo ejecutar git: {exc}"[:200]
        return _apuntar(datos)
    try:
        r = subprocess.run(
            ["git", "-C", str(raiz), "ls-remote", "--tags", "origin"],
            capture_output=True, text=True, timeout=20,
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
        if r.returncode != 0:
            raise RuntimeError(_lo_que_explica(r.stderr) or "git ls-remote falló")
        vistas = etiquetas(r.stdout)
        datos["ultima"] = vistas[-1] if vistas else None
        datos.pop("error", None)
    except Exception as exc:  # noqa: BLE001 — sin red no es una avería del hub
        datos["error"] = str(exc)[:200]
    return _apuntar(datos)


def _origin(raiz: Path | None = None) -> subprocess.CompletedProcess:
    """`git remote get-url origin`, la única forma de preguntarlo aquí: lo
    usan `sin_remoto` y `repo_github`, que antes lo repetían cada uno."""
    return subprocess.run(["git", "-C", str(raiz or config.RAIZ_REPO), "remote", "get-url", "origin"],
                          capture_output=True, text=True, timeout=5)


def sin_remoto(raiz: Path | None = None) -> bool:
    """Si este clon no tiene `origin`, o sea de dónde mirar. Lanza si git no se
    puede ejecutar: eso sí es un fallo, y quien llama decide cómo decirlo."""
    return _origin(raiz).returncode != 0


def _lo_que_explica(stderr: str | None) -> str:
    """De lo que git escribe al fallar, las líneas que dicen qué pasó.

    Antes se guardaba la última, y la última de un «no se pudo leer el remoto»
    es «and the repository exists.», media frase de un consejo (C-0294). Las
    que empiezan por `fatal:` o `error:` son las que explican; sin ninguna, las
    dos últimas.
    """
    lineas = [x.strip() for x in (stderr or "").splitlines() if x.strip()]
    explican = [x for x in lineas if x.lower().startswith(("fatal:", "error:"))]
    return " · ".join(explican or lineas[-2:])[:300]


def _apuntar(datos: dict) -> dict:
    """Lo escribe aparte y lo cambia de un golpe, como `registrar`: un corte a
    mitad no puede dejar el archivo truncado y hacer olvidar la última
    publicada. Si ni eso se puede, se dice y se devuelve lo leído igual."""
    destino = _archivo_remota()
    tmp = destino.with_suffix(".tmp")
    try:
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(datos) + "\n")
        tmp.replace(destino)
    except OSError as exc:
        print(f"[version] no se pudo apuntar la versión publicada: {exc}", file=sys.stderr, flush=True)
    return datos


def remota() -> dict | None:
    try:
        return json.loads(_archivo_remota().read_text())
    except (OSError, ValueError):
        return None


def estado(raiz: Path | None = None) -> dict:
    """Lo que necesita la UI: barato, se pinta en cada pantalla."""
    codigo = del_codigo(raiz)
    hecha = instalada()
    leida = remota() or {}
    ultima = leida.get("ultima")
    falta_terminar = clave(hecha or ANTES_DEL_PROTOCOLO) < clave(codigo)
    return {
        "codigo": codigo,
        "instalada": hecha,
        "falta_terminar": falta_terminar,
        "publicada": ultima,
        "hay_nueva": bool(ultima) and clave(ultima) > clave(codigo),
        "mirado_en": leida.get("mirado_en"),
        "error": leida.get("error"),
        "buscar": os.environ.get("HUB_BUSCAR_VERSIONES", "1") != "0",
    }


def migraciones(desde: str | None, hasta: str, carpeta: Path) -> list[Path]:
    """Los pasos de cada versión cruzada, en orden: `(desde, hasta]`.

    Un paso es `scripts/migraciones/X.Y.Z.sh`. Sin `desde` (instalación anterior
    al protocolo) se parte de la 0.1.0.
    """
    inicio, fin = clave(desde or ANTES_DEL_PROTOCOLO), clave(hasta)
    pasos = []
    for p in carpeta.glob("*.sh"):
        try:
            v = clave(p.stem)
        except ValueError:
            continue
        if inicio < v <= fin:
            pasos.append((v, p))
    return [p for _, p in sorted(pasos)]


def novedades(changelog: str, desde: str | None, hasta: str) -> str:
    """Las secciones `## X.Y.Z` del CHANGELOG entre dos versiones: `(desde, hasta]`."""
    inicio, fin = clave(desde or ANTES_DEL_PROTOCOLO), clave(hasta)
    fuera, dentro = [], False
    for linea in changelog.splitlines():
        m = re.match(r"^## \[?(\d+\.\d+\.\d+)\]?", linea)
        if m:
            dentro = inicio < clave(m.group(1)) <= fin
        elif linea.startswith("# "):
            dentro = False
        if dentro:
            fuera.append(linea)
    return "\n".join(fuera).strip()


# Un `origin` de GitHub, en sus formas: https (con usuario y token delante si
# el clon se hizo así), ssh corto y ssh largo. Sólo se saca `dueño/repo`.
_DE_GITHUB = re.compile(
    r"^(?:https://(?:[^@/\s]+@)?github\.com/|git@github\.com:|ssh://git@github\.com/)"
    r"([\w.-]+/[\w.-]+?)(?:\.git)?/?$")


def repo_github(raiz: Path | None = None) -> str | None:
    """`dueño/repo` del `origin` de este clon, si es de GitHub; si no, None.

    La puerta para saber a qué repositorio de GitHub enlazar: el CHANGELOG
    publicado (`url_novedades`) y las incidencias (`incidencias.destino`,
    C-0468). 🔴 Nunca devuelve la URL tal cual: un clon hecho con
    `https://usuario:token@github.com/…` lleva la llave dentro (regla dura 5),
    y lo que sale de aquí acaba en una página. Con otro alojamiento no se
    adivina nada: mejor ningún enlace que uno roto."""
    try:
        r = _origin(raiz)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    m = _DE_GITHUB.match(r.stdout.strip())
    return m.group(1) if m else None


def commit(raiz: Path | None = None) -> str | None:
    """El commit corto en el que está este clon, o None si no se puede saber
    (sin git, o una copia que no es un clon). Para quien cuenta un fallo
    (C-0468): dos personas con la misma versión pueden no tener el mismo
    código. Sólo pasa algo con forma de commit."""
    try:
        r = subprocess.run(["git", "-C", str(raiz or config.RAIZ_REPO), "rev-parse", "--short", "HEAD"],
                           capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        return None
    hecho = r.stdout.strip()
    return hecho if r.returncode == 0 and re.fullmatch(r"[0-9a-f]{7,40}", hecho) else None


def url_novedades(raiz: Path | None = None) -> str | None:
    """El CHANGELOG de la rama `main` publicada, si el remoto es de GitHub.

    Para enseñar qué trae una versión que aún no está en este clon."""
    repo = repo_github(raiz)
    return f"https://github.com/{repo}/blob/main/CHANGELOG.md" if repo else None


def para_la_guia(raiz: Path | None = None) -> dict:
    """La sección «Versión» de `/guia`: los tres números y lo que trae la tuya."""
    raiz = raiz or config.RAIZ_REPO
    datos = estado(raiz)
    try:
        texto = (raiz / "CHANGELOG.md").read_text()
        anteriores = [v for v in re.findall(r"^## \[?(\d+\.\d+\.\d+)", texto, re.M)
                      if clave(v) < clave(datos["codigo"])]
        previa = max(anteriores, key=clave) if anteriores else None
        datos["novedades"] = novedades(texto, previa, datos["codigo"])
    except OSError:
        datos["novedades"] = ""
    datos["url_novedades"] = url_novedades(raiz) if datos["hay_nueva"] else None
    # Sólo en esta pantalla, que ya sale a mirar al entrar: en el raíl sería un
    # `git` por petición. Un clon sin `origin` no busca, y lo apuntado de antes
    # —un error de cuando lo tenía, o de otro clon— no dice nada de éste
    # (C-0294). Si git no se puede ejecutar, se deja como está: el error ya lo
    # apunta `buscar_remota`.
    try:
        datos["sin_remoto"] = sin_remoto(raiz)
    except (OSError, subprocess.SubprocessError):
        datos["sin_remoto"] = False
    if datos["sin_remoto"] or not datos["buscar"]:
        datos.update(buscar=False, error=None, mirado_en=None)
    try:
        atraso = datetime.now(timezone.utc) - datetime.fromisoformat(datos["mirado_en"])
    except (TypeError, ValueError):
        atraso = None
    datos["atrasado"] = atraso is not None and atraso > ATRASADO
    datos["mirado_local"] = reloj.a_local(datos["mirado_en"], "%d/%m %H:%M")
    return datos


def main(argv: list[str]) -> int:
    """Lo que usan los scripts: `python -m hub.version <orden>`."""
    orden = argv[0] if argv else "estado"
    if orden == "codigo":
        print(del_codigo())
    elif orden == "instalada":
        print(instalada() or "")
    elif orden == "registrar":
        registrar(argv[1] if len(argv) > 1 else del_codigo())
    elif orden == "migraciones":
        desde = argv[1] or None
        for p in migraciones(desde, argv[2], Path(argv[3])):
            print(p)
    elif orden == "novedades":
        desde = argv[1] or None
        print(novedades(Path(argv[3]).read_text(), desde, argv[2]))
    elif orden == "buscar":
        print(json.dumps(buscar_remota(forzar=True)))
    elif orden == "estado":
        print(json.dumps(estado(), indent=2))
    else:
        print(f"orden desconocida: {orden}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
