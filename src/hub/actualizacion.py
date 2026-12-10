"""Actualizar el hub con un botón (decisión 296).

Es `bash scripts/actualizar.sh`, el mismo y entero, lanzado desde la pantalla
Actualizaciones en vez de copiado a una terminal. Lo que importa es DÓNDE corre.

🔴 **Fuera del grupo de procesos de `hub-web`.** `actualizar.sh` reinicia
`hub-web`, y systemd mata al reiniciar todo lo que cuelga de su cgroup: lanzado
como hijo normal, la actualización moriría a medias justo al reiniciar el
servicio que la lanzó —la decisión 153 cuenta lo mismo con tmux—. Por eso se
lanza con `procesos.desasir`, en un scope propio que sobrevive al reinicio
(decisión 344). Sin systemd, en una sesión nueva, y detrás se rearranca el
hub con `arrancar.sh`, que es lo que ahí hace las veces de servicio.

Lo que pasa se escribe en `HUB_HOME/actualizacion/`: el registro entero y el
resultado. La pantalla lo va leyendo, también cuando el hub vuelve del reinicio
—por eso no puede vivir en la memoria del proceso que se reinicia—.

No hay nada automático: lo lanza la persona, después de confirmar (regla dura 3).
"""

from __future__ import annotations

import json
import os
import shlex
import shutil
import subprocess
import time
from pathlib import Path

from . import config, procesos, version


def carpeta() -> Path:
    d = config.HUB_HOME / "actualizacion"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _registro() -> Path:
    return carpeta() / "registro.log"


def _resultado() -> Path:
    return carpeta() / "resultado.json"


def _inicio() -> Path:
    return carpeta() / "inicio.json"


def _puente() -> Path:
    return carpeta() / "puente.json"


# Cómo quedó el Puente KVM al actualizar, lo que escribe `scripts/lib/puente.sh`
# (decisión 446). Sin el motivo de «ocupado»: lleva nombres del trabajo.
PUENTE = ("reiniciado", "ocupado", "no_pudo", "sin_servicio")


# Lo que la instalación genera y no es de la persona (decisión 497): `uv`
# reescribe `uv.lock` si no casa con `pyproject.toml`, y la v0.24.0 salió así.
# `actualizar.sh` excluye lo mismo en su paso 1 (lo comprueba test_version).
REGENERABLES: tuple[str, ...] = ("uv.lock",)


def cambios_locales(raiz: Path | None = None) -> list[str]:
    """Lo que `actualizar.sh` encontraría en su paso 1 y le haría parar.

    Se enseña ANTES del botón: descubrirlo después, en un registro, es lo que
    le pasó a la primera persona que actualizó (23-oct). Sin `REGENERABLES`:
    el guion los descarta solo."""
    try:
        r = subprocess.run(["git", "-C", str(raiz or config.RAIZ_REPO), "status", "--porcelain",
                            "--untracked-files=no", "--", ".", *(f":!{n}" for n in REGENERABLES)],
                           capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return []
    return [l for l in r.stdout.splitlines() if l.strip()]


def _con_systemd() -> bool:
    """Si los servicios van con systemd de usuario: la pregunta es la de
    `salud` (C-0115); aquí además hace falta `systemd-run` para lanzar fuera
    del cgroup."""
    from . import salud
    return bool(shutil.which("systemd-run")) and salud.hay_systemd_de_usuario()


def en_marcha() -> bool:
    """Si hay una actualización corriendo: empezó y aún no dejó su resultado."""
    inicio = _leer(_inicio())
    if not inicio:
        return False
    resultado = _leer(_resultado())
    if resultado and resultado.get("t", 0) >= inicio.get("t", 0):
        return False
    # Una que lleva más de media hora sin resultado no está corriendo: murió.
    return time.time() - inicio.get("t", 0) < 1800


def _leer(ruta: Path) -> dict | None:
    try:
        return json.loads(ruta.read_text())
    except (OSError, ValueError):
        return None


def lanzar(sin_bajar: bool = False) -> dict:
    """Arranca `actualizar.sh` por su cuenta y vuelve en el acto."""
    from . import tmux

    if en_marcha():
        raise RuntimeError("ya hay una actualización en marcha")
    raiz = config.RAIZ_REPO
    guion = raiz / "scripts" / "actualizar.sh"
    if not guion.is_file():
        raise RuntimeError(f"no encuentro {guion}")
    con_systemd = _con_systemd()
    # Fuera del cgroup de `hub-web` (decisión 344): `actualizar.sh` lo reinicia,
    # y un hijo suyo moriría a mitad de la actualización.
    if con_systemd and not procesos.puede_desasir():
        # Antes: «Córrela en una terminal». Quien usa el hub no escribe
        # órdenes (C-0509, decisión 479): la pantalla ofrece «Resolver con
        # Claude», que la corre desde una ventana de tmux, con su propio scope.
        raise RuntimeError("los servicios van con systemd pero no puedo lanzarla fuera de hub-web: "
                           "moriría al reiniciarlo. Pulsa «Resolver con Claude»: la corre desde una "
                           "ventana aparte, que no muere al reiniciar")
    orden = f"bash {shlex.quote(str(guion))}" + (" --sin-bajar" if sin_bajar else "")
    if not con_systemd:
        # Sin servicios, actualizar.sh no reinicia nada: lo hace arrancar.sh.
        orden += f" && bash {shlex.quote(str(raiz / 'scripts' / 'arrancar.sh'))}"
    resultado = shlex.quote(str(_resultado()))
    linea = (f"cd {shlex.quote(str(raiz))} && {{ {orden}; }} > {shlex.quote(str(_registro()))} 2>&1; "
             f"rc=$?; printf '{{\"rc\": %d, \"t\": %d}}\\n' \"$rc\" \"$(date +%s)\" > {resultado}")
    entorno = {**os.environ, "PATH": tmux.path_de_usuario(), "HUB_HOME": str(config.HUB_HOME)}
    _registro().write_text("")
    _inicio().write_text(json.dumps({"t": int(time.time()), "sin_bajar": sin_bajar}))
    proceso = procesos.desasir(["bash", "-c", linea], env=entorno)
    # Si systemd-run no monta el scope, la orden ni arranca y nunca dejaría su
    # resultado: «en marcha» durante media hora. Se ve en el primer instante.
    time.sleep(0.3)
    if proceso.poll() not in (None, 0) and en_marcha():
        _inicio().unlink(missing_ok=True)
        raise RuntimeError("no se pudo lanzar la actualización fuera de hub-web")
    return {"systemd": con_systemd}


def estado() -> dict:
    """Lo que pinta la pantalla mientras actualiza, y cuando vuelve del reinicio."""
    inicio = _leer(_inicio())
    resultado = _leer(_resultado())
    if resultado and inicio and resultado.get("t", 0) < inicio.get("t", 0):
        resultado = None
    # Un fallo que superó una instalación posterior ya no es la última
    # actualización (C-0557): «Resolver con Claude» la termina desde una
    # ventana aparte, que no escribe este resultado, y el «falló» de antes se
    # quedaba para siempre aunque la versión ya estuviera instalada.
    if resultado and resultado.get("rc") != 0 and not en_marcha() \
            and version.instalada_en() > resultado.get("t", 0):
        return {"en_marcha": False, "lanzada": None, "rc": None, "registro": "", "puente": None}
    try:
        texto = _registro().read_text(errors="replace")
    except OSError:
        texto = ""
    return {
        "en_marcha": en_marcha(),
        "lanzada": inicio.get("t") if inicio else None,
        "rc": resultado.get("rc") if resultado else None,
        "registro": _limpio(texto)[-12000:],
        "puente": _como_quedo_el_puente(inicio, resultado),
    }


def _como_quedo_el_puente(inicio: dict | None, resultado: dict | None) -> str | None:
    """Lo apuntado del Puente KVM, sólo si es de ESTA actualización: escrito
    después de lanzarla y, si ya terminó, antes de su resultado. Uno de una
    vuelta anterior, o de `actualizar.sh` corrido a mano después, contaría de
    otra actualización que la que enseña la pantalla."""
    datos = _leer(_puente())
    if not inicio or not datos or datos.get("puente") not in PUENTE:
        return None
    t = datos.get("t", 0)
    if not isinstance(t, (int, float)) or t < inicio.get("t", 0):
        return None
    if resultado and t > resultado.get("t", 0):
        return None
    return datos["puente"]


def _limpio(texto: str) -> str:
    """Sin los códigos de color de la terminal, que en la página son basura."""
    import re
    return re.sub(r"\x1b\[[0-9;]*m", "", texto)
