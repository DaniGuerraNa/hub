"""Lanzar algo que siga corriendo cuando el servicio que lo lanzó se reinicia.

🔴 **El cgroup, no la sesión** (decisión 344, que generaliza la 153). Los
servicios del hub corren bajo systemd con `KillMode=control-group`: al parar o
reiniciar uno, systemd mata todo lo que cuelga de su cgroup. `start_new_session`
cambia la sesión del proceso, no su cgroup, así que un hijo lanzado así muere
igual. Pasó el 2026-11-03: reiniciar `hub-web` mató a medias el resumen de una
reunión y se quedó en «procesando» para siempre (C-0148).

`desasir` lo lanza dentro de un *scope* propio (`systemd-run --scope`), que hace
`exec` del comando: el pid que devuelve es el del comando, y se conservan el
directorio, el entorno y la salida que se le den. Sin systemd se lanza como
antes: quedarse sin el proceso por no poder aislarlo cambiaría un riesgo por
una avería.

`correr_fuera` es lo mismo para algo cuyo resultado se espera (C-0637): lo que
ocupa no cuenta para el tope de memoria del servicio que lo pide, pero muere
con él.

`huella` y `vivo` sirven a quien guarda el pid para saber después si lo que
lanzó sigue en marcha, sin confundirlo con otro proceso que herede el número.

Es la única puerta: `tests/test_puertas.py` vigila que `systemd-run` y
`start_new_session` no aparezcan fuera de aquí. Y también la única que cambia
los límites de lo que ya corre (`limitar`, decisión 530).
"""

from __future__ import annotations

import os
import re
import shutil
import signal
import subprocess
import time
from pathlib import Path

# Un cgroup propio y transitorio. `--collect` lo recoge solo cuando ya no queda
# nada dentro. 🔴 La descripción, siempre fija: sin ella es la orden entera, y
# systemd la escribe en el journal. Ahí van el glosario del dictado, los
# nombres de una reunión o el encargo de una sesión (C-0637).
_SCOPE = ["systemd-run", "--user", "--scope", "--quiet", "--collect", "--description=Hub: proceso aparte"]
# `OOMPolicy=continue` (C-0592): con el `stop` de omisión, que el
# kernel mate UN proceso por falta de memoria hace que systemd pare el scope
# entero. El 2026-12-18 uno llegó a 43 GB dentro del scope del servidor de
# tmux y se llevó todas las sesiones de trabajo; muerto el culpable, lo demás
# tiene que seguir. Un scope sólo la admite desde systemd 253: antes, el
# `systemd-run` de Ubuntu 22.04 rechaza la orden entera, y ese systemd tampoco
# para un scope por eso.
_SIN_PARAR = ["-p", "OOMPolicy=continue"]

# Lo que systemd le pone al proceso del servicio y no debe heredar lo lanzado:
# con `NOTIFY_SOCKET`, un hijo podría hablarle a systemd en nombre de `hub-web`.
_DEL_SERVICIO = ("INVOCATION_ID", "JOURNAL_STREAM", "NOTIFY_SOCKET", "MANAGERPID", "WATCHDOG_PID",
                 "WATCHDOG_USEC")

# Se prueba una vez por proceso: preguntar en cada llamada costaría un
# subproceso de más en el camino más caliente del hub (tmux).
_puede: bool | None = None
_oom = True   # si el scope admite `_SIN_PARAR`; lo decide la misma sonda


def prefijo_scope() -> list[str]:
    """Lo que se antepone a una orden para que corra en su propio cgroup. Una
    función y no una constante: depende de lo que contestó la sonda, y quien se
    lo quedara al importar tendría el de antes de preguntar."""
    return [*_SCOPE, *(_SIN_PARAR if _oom else [])]


def puede_desasir() -> bool:
    """Si esta máquina puede darle a un proceso un cgroup propio.

    Se comprueba ejecutando de verdad, no mirando si el binario existe: en un
    contenedor `systemd-run` está instalado y falla igual por no haber bus. Y
    se repite sin `OOMPolicy` (C-0637): por esa propiedad, que es de más, un
    systemd viejo decía que no podía, y tmux y Whisper se quedaban dentro de
    `hub-web`, compartiendo su tope de memoria. Sólo si se queja de ella: un
    fallo pasajero dejaría sin esa protección (C-0592) hasta reiniciar.
    """
    global _puede, _oom
    if _puede is None:
        _puede = False
        if shutil.which("systemd-run") and os.environ.get("DBUS_SESSION_BUS_ADDRESS"):
            for _oom in (True, False):
                try:
                    sonda = subprocess.run([*prefijo_scope(), "true"], capture_output=True, timeout=10, check=False)
                    _puede = sonda.returncode == 0
                    vieja = b"OOMPolicy" in (sonda.stderr or b"")
                except (OSError, subprocess.SubprocessError):
                    _puede = vieja = False
                if _puede or not vieja:
                    break
    return _puede


def _sin_lo_del_servicio(env: dict | None) -> dict:
    return {k: v for k, v in (os.environ if env is None else env).items() if k not in _DEL_SERVICIO}


def _abrir(orden: list[str], cwd, env, salida, heredar=()) -> subprocess.Popen:
    return subprocess.Popen(orden, cwd=cwd, env=env, start_new_session=True, stdin=subprocess.DEVNULL,
                            pass_fds=tuple(heredar),
                            stdout=salida if salida is not None else subprocess.DEVNULL,
                            stderr=subprocess.STDOUT if salida is not None else subprocess.DEVNULL)


def desasir(orden: list[str], *, cwd: str | Path | None = None, env: dict | None = None,
            salida=None, heredar: tuple[int, ...] = ()) -> subprocess.Popen:
    """Lanza `orden` fuera del cgroup de quien llama y vuelve en el acto.

    `salida` es un archivo abierto donde van stdout y stderr juntos; sin ella,
    a ninguna parte. La sonda de `puede_desasir` ya probó que el scope se
    monta; si aun así `systemd-run` fallara, el proceso devuelto termina en el
    acto con código distinto de 0, y quien necesite saberlo lo mira con
    `poll()` (como `actualizacion.lanzar`). `heredar` son los descriptores
    que se le pasan abiertos (el socket de lo encerrado, `encierro`). No se reintenta a pelo: con
    `--scope` no se distingue el código de systemd-run del de la orden, y
    repetir una orden que sí corrió sería ejecutarla dos veces.
    """
    return _abrir([*prefijo_scope(), *orden] if puede_desasir() else orden, cwd, _sin_lo_del_servicio(env), salida, heredar)


_atar: list[str] | None = None


def _atado() -> list[str]:
    """Lo que se antepone para que un proceso reciba SIGTERM si muere quien lo
    lanzó, o nada si esta máquina no sabe (`setpriv --pdeathsig`, util-linux
    2.33). Se prueba una vez, ejecutando."""
    global _atar
    if _atar is None:
        prefijo = ["setpriv", "--pdeathsig", "TERM"]
        try:
            _atar = prefijo if subprocess.run([*prefijo, "true"], capture_output=True, timeout=10,
                                              check=False).returncode == 0 else []
        except (OSError, subprocess.SubprocessError):
            _atar = []
    return _atar


def correr_fuera(orden: list[str], *, timeout: float) -> subprocess.CompletedProcess:
    """`subprocess.run` con la salida en texto, pero fuera del cgroup de quien
    llama: lo que ocupe no cuenta para el `MemoryMax` de su servicio (546).
    Mismo resultado y mismos errores: `FileNotFoundError` si no existe y
    `TimeoutExpired`, con todo lo suyo muerto, si se pasa del tiempo.

    Al revés que `desasir`, no debe sobrevivir a quien espera, y systemd ya no
    lo mata al reiniciar el servicio. Van dos seguros: `_atado`, que lo termina
    en cuanto muere quien lo lanzó, y `timeout`, que pasa esa señal a todo su
    grupo y le pone un final aunque el primero no exista. `timeout` muere de la
    misma señal que su hijo, así que un -9 sigue siendo un -9.

    Sin systemd de usuario no hay de dónde sacarlo: corre como siempre."""
    if not puede_desasir():
        return subprocess.run(orden, capture_output=True, text=True, timeout=timeout, check=False)
    # `systemd-run` saldría con un 1 y su propio mensaje.
    if shutil.which(orden[0]) is None:
        raise FileNotFoundError(2, "No such file or directory", orden[0])
    linea = [*prefijo_scope(), *_atado(), "timeout", "-k", "5", str(int(timeout) + 15), *orden]
    with subprocess.Popen(linea, env=_sin_lo_del_servicio(None), start_new_session=True, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as p:
        try:
            dicho, queja = p.communicate(timeout=timeout)
        except BaseException:   # el plazo, o que paren a quien espera
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            raise
    return subprocess.CompletedProcess(orden, p.returncode, dicho, queja)


#: Lo único a lo que el hub le pone límites: el grupo donde viven las sesiones
#: de Claude y el de cada una. Otra unidad sería frenar algo que no es suyo.
_LIMITABLE = re.compile(r"claude\.slice|claude-techo-\d+\.scope")


def abrir_grupo(grupo: str, *, timeout: float = 5) -> bool:
    """Crea el grupo donde van las sesiones de Claude, si no existe (547). Sólo ése.
    Dice si systemd lo aceptó. Vive hasta reiniciar la máquina."""
    if not _AGRUPABLE[1].fullmatch(grupo):
        raise ValueError(f"el hub no crea el grupo {grupo!r}")
    try:
        return subprocess.run(["systemctl", "--user", "start", grupo], capture_output=True, timeout=timeout, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def limitar(unidad: str, *, alto_mb: int | None = None, hilos: int | None = None, peso: int | None = None,
            timeout: float = 5) -> bool:
    """Cambia los límites de un grupo de systemd **en marcha**. None no toca
    ese límite; `alto_mb=0` y `hilos=0` lo quitan. Dice si systemd lo aceptó.

    🔴 Sólo `MemoryHigh`, que frena. `MemoryMax` no se toca nunca: bajarlo por
    debajo de lo que se está usando mata (decisión 530). `--runtime`: vive en
    `/run` y se va al reiniciar; quien lo quiera siempre lo repone."""
    if not _LIMITABLE.fullmatch(unidad):
        raise ValueError(f"el hub no le pone límites a {unidad!r}")
    pide = ([f"MemoryHigh={int(alto_mb)}M" if alto_mb else "MemoryHigh=infinity"] if alto_mb is not None else []) \
        + ([f"CPUQuota={int(hilos) * 100}%" if hilos else "CPUQuota="] if hilos is not None else []) \
        + ([f"CPUWeight={int(peso)}"] if peso is not None else [])
    if not pide:
        return True
    try:
        return subprocess.run(["systemctl", "--user", "set-property", "--runtime", unidad, *pide],
                              capture_output=True, timeout=timeout, check=False).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


#: Lo que el hub junta en un grupo, y en cuál (decisión 540): el mismo nombre
#: que pone el lanzador del dueño, para que valga lo que ya lo reconoce.
_AGRUPABLE = re.compile(r"claude-(techo|suelto)-\d+\.scope"), re.compile(r"claude\.slice")


def agrupar(unidad: str, grupo: str, pids: list[int], *, topes: dict[str, int] | None = None, timeout: float = 3) -> bool:
    """Mete procesos **en marcha** en un scope nuevo dentro de `grupo`, sin
    interrumpirlos. Dice si systemd lo aceptó, que no es que ya esté hecho: sólo
    lo encola.

    Sin `topes` valen los del grupo; con ellos, los que ya tenía donde estaba
    (`MemoryMax`… en bytes): moverlo no se los quita. `OOMPolicy=continue` para que un
    navegador que muera por memoria no se lleve la sesión, y `CollectMode` para
    que un scope fallido no se quede ocupando su nombre."""
    if not _AGRUPABLE[0].fullmatch(unidad) or not _AGRUPABLE[1].fullmatch(grupo):
        raise ValueError(f"el hub no junta procesos en {unidad!r} de {grupo!r}")
    if not pids or not puede_desasir():
        return False
    propiedades = [["PIDs", "au", str(len(pids)), *(str(int(p)) for p in pids)], ["Slice", "s", grupo],
                   ["CollectMode", "s", "inactive-or-failed"],
                   *([clave, "t", str(int(valor))] for clave, valor in (topes or {}).items())]

    def pide(props: list[list[str]]) -> subprocess.CompletedProcess[bytes]:
        return subprocess.run(["busctl", "--user", "call", "org.freedesktop.systemd1", "/org/freedesktop/systemd1", "org.freedesktop.systemd1.Manager",
                               "StartTransientUnit", "ssa(sv)a(sa(sv))", unidad, "fail", str(len(props)), *(x for p in props for x in p), "0"],
                              capture_output=True, timeout=timeout, check=False)
    try:
        r = pide([*propiedades, ["OOMPolicy", "s", "continue"]])
        # Antes de systemd 253 (Ubuntu 22.04) un scope no la conoce y se niega a todo.
        # Ahí tampoco hace falta: el que muere por memoria no se lleva a los demás.
        if r.returncode and b"OOMPolicy" in (r.stderr or b""):
            r = pide(propiedades)
        return r.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def huella(pid: int) -> dict | None:
    """El pid y su instante de arranque (campo 22 de /proc/pid/stat).

    El arranque distingue a este proceso de otro que reciba el mismo número
    cuando el primero ya murió.
    """
    campos = _stat(pid)
    return {"pid": int(pid), "arranque": campos[19]} if campos else None


def vivo(h: dict | None) -> bool:
    """Si el proceso de la huella sigue en marcha.

    Un zombi cuenta como muerto: un `Popen` que nadie espera sigue en /proc
    con su mismo arranque hasta que Python lo recoge.
    """
    if not h or not h.get("pid"):
        return False
    campos = _stat(h["pid"])
    return bool(campos) and campos[19] == h.get("arranque") and campos[0] not in ("Z", "X")


def pedir_que_termine(h: dict) -> None:
    """SIGTERM a ese proceso y a ningún otro: el descriptor se abre primero y
    el arranque se comprueba después, con lo que el número ya no puede cambiar
    de dueño entre medias."""
    try:
        fd = os.pidfd_open(h["pid"])
    except ProcessLookupError:
        return
    try:
        if vivo(h):
            signal.pidfd_send_signal(fd, signal.SIGTERM)
    except ProcessLookupError:
        pass
    finally:
        os.close(fd)


def terminar(huellas: list[dict], espera: float = 4) -> bool:
    """Pide que terminen esos procesos y lo que cuelga de ellos, y dice si se
    fueron. Sólo para lo que lanzó el hub y con un botón delante; lo que
    encendió una sesión se apaga con `recursos.apagar`, que pregunta más."""
    todos: list[dict] = []
    por_ver = [h for h in huellas if vivo(h)]
    while por_ver:
        h = por_ver.pop(0)
        if h not in todos:
            todos.append(h)
            por_ver += [x for x in (huella(p) for p in hijos(h["pid"]) or []) if x]
    for h in todos:
        pedir_que_termine(h)
    fin = time.monotonic() + espera
    while any(map(vivo, todos)) and time.monotonic() < fin:
        time.sleep(0.05)
    return not any(map(vivo, todos))


# Lo que puede llevar una shell interactiva en su línea de órdenes y seguir
# siendo sólo eso. Con cualquier otra cosa —un guion, `-c "…"`— está
# ejecutando algo, aunque tmux la llame `bash`.
_OPCIONES_DE_SHELL = frozenset({"-l", "-i", "-il", "-li", "--login", "--norc", "--noprofile",
                                "--noediting", "--posix"})


def shell_en_reposo(pid: int, shells: frozenset[str] | set[str]) -> bool:
    """Si `pid` es una shell interactiva sin nada en marcha (C-0352, revisión
    cruzada).

    `pane_current_command` dice `bash` con `bash x.sh` o con un comando
    compuesto, y con eso las «shells sin usar» se inflaban (regla 13). Dos
    señales de /proc, baratas y sin `pgrep`: su línea de órdenes es la de una
    shell a secas (su nombre, con el `-` de login, y opciones de
    `_OPCIONES_DE_SHELL`) y no tiene ningún hijo (`/proc/pid/task/*/children`:
    ni en primer plano ni en segundo, ni un trabajo parado). Lo que no se puede
    leer cuenta como no en reposo: mejor quedarse corto que cerrar algo vivo.
    """
    try:
        argv = [a.decode(errors="replace")
                for a in Path(f"/proc/{int(pid)}/cmdline").read_bytes().split(b"\0") if a]
        hilos = list(Path(f"/proc/{int(pid)}/task").iterdir())
        if any((h / "children").read_text().strip() for h in hilos):
            return False
    except (OSError, ValueError):
        return False
    if not argv or not hilos:
        return False
    return es_shell_a_secas(argv, shells)


def hijos(pid: int) -> list[int] | None:
    """Los hijos directos de `pid`, de todos sus hilos (`/proc/pid/task/*/children`);
    None si no se puede leer (C-0565). Un Claude Code ocioso no tiene ninguno
    —medido el 10-dic en 2.1.322: 17 de 17 en la máquina del dueño, sin
    servidores MCP locales—; uno con trabajo de fondo tiene el `bash` de su
    herramienta."""
    try:
        return [int(h) for hilo in Path(f"/proc/{int(pid)}/task").iterdir()
                for h in (hilo / "children").read_text().split()]
    except (OSError, ValueError):
        return None


def desciende_de(pid: int, raiz: int, *, hasta: int = 8) -> bool:
    """Si `pid` es `raiz` o cuelga de ella (subiendo por el padre, `hasta`
    niveles). Lo que no se puede leer, no."""
    actual = int(pid)
    for _ in range(hasta + 1):
        if actual == int(raiz):
            return True
        campos = _stat(actual)
        if not campos or len(campos) < 2 or not campos[1].isdigit() or int(campos[1]) <= 1:
            return False
        actual = int(campos[1])
    return False


def en_primer_plano(pid: int) -> tuple[list[str], bool] | None:
    """La línea de órdenes de lo que tiene el terminal de `pid`, y si está solo:
    sin ningún hijo suyo delante (un paginador). `None` si no se puede saber, y
    una tubería es eso: en `ssh … | less` manda `ssh` y quien lee es `less`.

    🔴 `pane_current_command` no vale para afirmar que hay una shell: con
    `git log | less`, cuando `git` acaba, tmux ya no encuentra a quien nombrar y
    dice la orden con la que nació el panel. Medido el 30-dic (C-0639).
    """
    campos = _stat(pid)
    if not campos or len(campos) < 6 or not campos[5].isdigit():
        return None
    grupo = campos[5]                     # el que manda en el tty (campo 8)
    try:
        argv = [a.decode(errors="replace")
                for a in Path(f"/proc/{grupo}/cmdline").read_bytes().split(b"\0") if a]
    except OSError:
        return None
    suyos = hijos(int(grupo))
    lider = _stat(int(grupo))
    al_lado = hijos(int(lider[1])) if lider and lider[1].isdigit() else None
    if not argv or suyos is None or al_lado is None:
        return None
    delante = lambda pid: (_stat(pid) or [""] * 3)[2] == grupo  # noqa: E731
    if any(delante(h) for h in al_lado if h != int(grupo)):
        return None
    return argv, not any(delante(h) for h in suyos)


def es_shell_a_secas(argv: list[str], shells: frozenset[str] | set[str]) -> bool:
    """Si esa línea de órdenes es una shell interactiva y no un guion suyo."""
    return bool(argv) and Path(argv[0]).name.lstrip("-") in shells and all(a in _OPCIONES_DE_SHELL for a in argv[1:])


def _stat(pid: int) -> list[str] | None:
    """Los campos de /proc/pid/stat a partir del estado (campo 3).

    El nombre (campo 2) va entre paréntesis y puede llevar espacios, así que se
    corta por el último «)».
    """
    try:
        texto = Path(f"/proc/{int(pid)}/stat").read_text()
    except (OSError, ValueError):
        return None
    return texto.rsplit(")", 1)[1].split()
