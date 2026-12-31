"""Qué lleva un informe de fallo, y nada más (C-0510, decisión 475).

Un informe sale de la máquina de quien usa el hub —compañeros y amigos, que no
programan— hacia el servidor de quien lo mantiene. Lo que interesa es **la
falla y por qué ocurrió**: nunca quién es, en qué equipo, dónde tiene sus
cosas ni en qué trabaja.

🔴 **Limpio por construcción, no por filtro.** `limpiar` no busca datos
personales en un texto para taparlos —una red de patrones deja pasar lo que no
se le ocurrió a nadie (regla dura 22)—: arma el informe **campo a campo desde
una lista blanca**, y cada campo sólo admite valores de una lista cerrada o
con una forma que no puede llevar un nombre (una versión, un número, un
identificador al azar). Lo que no casa no sale, sin avisar. No hay ningún
campo de texto libre: ni el mensaje de una excepción, ni lo que contestó una
orden, ni una ruta.

- `clase`, `de`, `paso`, `resultado`, `causa` y `esquivo`: listas cerradas
  (el `de` de `migracion` y de `estudio`, una versión por su forma).
- `error`: una plantilla (`orden`, `plazo` o `senal`) con sus huecos; la orden
  y sus opciones, de `ORDENES`.
- `excepcion`: el nombre de la clase, y sólo si existe de verdad.
- `marcos`: los de la traza que son de `src/hub/` (nunca de `especial/`), con
  su archivo relativo, su función —que tiene que estar definida en ese
  archivo— y su línea.
- `version`, `python`, `sistema` (familia, distribución de una lista, su
  número, el núcleo mayor.menor), `shell` y `systemd`.
- `instalacion` e `id`: al azar, para contar instalaciones y no repetir.

`receptor=True` es la misma limpieza en el servidor, que no tiene el código
del hub para comprobar que una función o una excepción existen: ahí basta la
forma. El servidor vuelve a limpiar todo lo que le llega, así que un cliente
modificado no le cuela rutas, espacios ni texto fuera de las listas; lo único
que podría inventar es una palabra con forma de identificador en el nombre de
una función de un marco o de una excepción `hub.…` (regla dura 22: es una red,
no una garantía, y lo que llega así lo mandó a propósito quien lo modificó).

Sólo biblioteca estándar: lo usan `scripts/informe.sh` (con el `python3` del
sistema si `uv` aún no está, al instalar) y el receptor, que no tiene las
dependencias del hub.
"""

from __future__ import annotations

import builtins
import hashlib
import importlib
import json
import re
from pathlib import Path

ESQUEMA = 1

#: De dónde sale cada informe. Añadir una es añadir un punto de disparo con su
#: test (C-0510 b), no un texto nuevo.
CLASES: dict[str, str] = {
    "actualizar": "Al actualizar el hub",
    "migracion": "En un paso propio de una versión",
    "instalar": "Al instalar el hub",
    "preparar": "Con «Preparar con Claude»",
    "web": "Una pantalla o una llamada del hub falló",
    "servicio": "Un servicio del hub caído",
    "kit": "Al instalar un kit",
    # El estudio los apunta por la orden del hub (`python -m hub.informes
    # apuntar`), sin texto: su `de` es la versión del kit (C-0548, 495).
    "estudio": "En el estudio",
}

#: Los pasos de los guiones, por su nombre (no el número: cambia al añadir uno).
PASOS: dict[str, tuple[str, ...]] = {
    "actualizar": ("clon", "bajar", "dependencias", "doctor", "copias", "versiones", "servicios",
                   "puente", "asistente", "comprobacion", "registrar"),
    "migracion": (),
    "instalar": ("entorno", "dependencias", "datos", "servicios", "puerto", "comprobacion",
                 "registrar"),
    "preparar": (),
    "web": (),
    "servicio": ("parado", "no_arranca", "sin_senal"),
    "kit": ("clonar",),
    "estudio": ("arrancar", "turno", "silencio"),
}

#: Lo que se prepara con «Preparar con Claude» (`componentes.ENCARGOS` y el de
#: Acceso). Lo compara con aquéllos `tests/test_informes_esquema.py`.
PREPARABLES = ("navegador-lab", "reuniones", "puente-kvm", "puente-kvm-movil", "estudio", "arquitecturas",
               "arquitecturas-fuera", "gimnasio", "gimnasio-fuera", "acceso", "actualizacion")
#: Los servicios del hub (`salud.SERVICIOS`, que los lee de `unidades.sh`).
SERVICIOS = ("hub-web", "hub-snapshotter", "hub-canal", "hub-encargos", "hub-secretario")
DE_WEB = ("pantalla", "api")

RESULTADOS: dict[str, str] = {
    "bien": "salió bien",
    "mal": "no se pudo",
    "a_medias": "quedó a medias",
    "sin_cierre": "no se cerró en dos horas",
}

#: Por qué falló. Las elige quien informa —el guion, el hub o Claude al cerrar
#: un encargo— y nunca se escriben a mano.
CAUSAS: dict[str, str] = {
    "sin_red": "no había red o no se llegaba al servidor",
    "sin_permiso": "faltaba permiso sobre un archivo o una carpeta",
    "falta_programa": "faltaba un programa del sistema",
    "programa_viejo": "un programa del sistema era demasiado viejo",
    "cambios_locales": "había cambios sin guardar en el clon",
    "no_avanza": "el clon tenía commits propios y no avanzaba en línea recta",
    "puerto_ocupado": "el puerto lo usaba otro programa",
    "sin_systemd": "no había systemd de usuario",
    "disco_lleno": "el disco estaba lleno",
    "base_ocupada": "la base estaba ocupada",
    "base_ilegible": "la base no se podía leer",
    "copia_fallo": "no se pudieron copiar las bases",
    "tiempo_agotado": "algo tardó más de lo que se le dejaba",
    "servicio_no_arranca": "un servicio no arrancó o se cayó al arrancar",
    "servicio_parado": "un servicio estaba parado",
    "sin_senal": "un servicio arrancó pero no daba señales",
    "no_contesta": "el hub no contestaba",
    "archivo_mal_escrito": "un archivo de ajustes estaba mal escrito",
    "version_no_publicada": "esa versión no estaba publicada",
    "sin_acceso_repo": "no se tenía acceso al repositorio",
    "dependencia_falla": "una dependencia no se pudo instalar",
    "encargo_no_lanzado": "la ventana se abrió pero el encargo no se lanzó",
    "la_persona_paro": "la persona lo paró",
    "otra": "otra causa",
    "desconocida": "no se sabe",
}

#: Cómo se rodeó, si se rodeó. «Si Claude lo esquiva pero lo identifica, que
#: nos lo reporte»: un encargo que salió bien rodeando un fallo es un informe.
ESQUIVOS: dict[str, str] = {
    "ninguno": "no hizo falta rodear nada",
    "reintento": "volver a intentarlo bastó",
    "otra_orden": "otra orden en lugar de la que fallaba",
    "instalo_dependencia": "la persona instaló algo del sistema",
    "cambio_ajuste": "se cambió un ajuste",
    "paso_a_mano": "un paso se hizo a mano",
    "salto_paso": "se saltó un paso",
    "otro": "de otra forma",
}

#: Las órdenes que puede nombrar un error, y las opciones que se pueden decir
#: de cada una. Una opción fuera de su lista no sale: los argumentos llevan
#: rutas y nombres.
ORDENES: dict[str, tuple[str, ...]] = {
    "git": ("pull", "clone", "fetch", "status", "rev-parse", "ls-remote", "show", "switch",
            "checkout", "--ff-only", "--tags", "--depth", "--branch", "--porcelain"),
    "uv": ("sync", "run", "--quiet", "--frozen", "python"),
    "python": ("-m", "-c"),
    "python3": ("-m", "-c"),
    "bash": (),
    "sh": (),
    # Lo que se puede decir de `systemctl`, no algo que se haga: la línea va
    # partida para que `test_puertas` no lo tome por una orden.
    "systemctl": (
        "--user", "restart", "start", "stop", "enable", "--now", "daemon-reload", "is-active",
        "show-environment"),
    "loginctl": ("enable-linger", "show-user"),
    "curl": (),
    "tmux": ("new-session", "new-window", "-V"),
    "npm": ("ci", "install"),
    "npx": ("playwright", "install", "chromium"),
    "docker": (),
    "claude": ("--version",),  # nombra la orden de un informe, no la arranca (modelo: hereda)
    "sha256sum": (),
    "cp": (),
    "mkdir": ("-p",),
    "doctor.sh": (),
    "sembrar-asistente.sh": ("--refrescar",),
    "kit.sh": ("instalar", "ruta", "aplicar"),
    "install.sh": ("--sin-servicio", "--puerto"),
    "arrancar.sh": ("--parar",),
    "hub.copia_base": ("antes",),
    "hub.version": ("codigo", "instalada", "migraciones", "registrar", "novedades"),
    "hub.salud": ("senal",),
}
PLANTILLAS_ERROR = ("orden", "plazo", "senal")

FAMILIAS = ("linux", "wsl1", "wsl2", "macos", "otra")
#: `ID` de `/etc/os-release`. Otro, `otra`.
DISTROS = ("ubuntu", "debian", "fedora", "arch", "manjaro", "opensuse-leap", "opensuse-tumbleweed",
           "linuxmint", "pop", "elementary", "centos", "rhel", "rocky", "almalinux", "alpine",
           "nixos", "gentoo", "kali", "zorin", "endeavouros", "macos", "otra")
SHELLS = ("bash", "zsh", "fish", "sh", "dash", "ksh", "tcsh", "csh", "nu", "otra")

#: Los módulos cuyas excepciones se pueden nombrar. Las del hub, sólo si la
#: clase existe; las demás son de la biblioteca o de dependencias.
MODULOS_EXCEPCION = ("hub", "sqlite3", "subprocess", "json", "yaml", "jinja2", "starlette", "fastapi",
                     "urllib", "http", "socket", "ssl", "asyncio", "concurrent", "httpx", "httpcore",
                     "uvicorn", "pydantic", "tomllib", "zipfile", "shutil", "os", "zoneinfo")
MAX_MARCOS = 15

_VERSION = re.compile(r"\d{1,4}\.\d{1,4}\.\d{1,4}")
_NUMERO_VERSION = re.compile(r"\d{1,4}(\.\d{1,4}){0,2}")
_NUCLEO = re.compile(r"\d{1,2}\.\d{1,3}")
_HEX32 = re.compile(r"[0-9a-f]{32}")
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}Z")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,79}")
_FUNCIONES_ESPECIALES = ("<module>", "<lambda>", "<genexpr>", "<listcomp>", "<dictcomp>", "<setcomp>")
#: Las carpetas de `src/hub/` con código (lo comprueba su test). Un marco de
#: otra carpeta no sale: en el servidor no se puede mirar el disco, y un
#: nombre de carpeta inventado podría ser cualquier cosa.
CARPETAS = ("ganchos", "secretario", "secretario/acciones", "secretario/agenda", "secretario/avisos",
            "secretario/fuentes")
_ARCHIVO = re.compile(r"((" + "|".join(re.escape(c) for c in CARPETAS) + r")/)?[a-z_][a-z0-9_]*\.py")
_EXCEPCION = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,60}(\.[A-Za-z_][A-Za-z0-9_]{0,60}){0,6}")

#: Donde vive el código del hub: los marcos de fuera no salen.
SRC_HUB = Path(__file__).resolve().parent


def _de_lista(valor: object, lista) -> str | None:
    return valor if isinstance(valor, str) and valor in lista else None


def _entero(valor: object, minimo: int, maximo: int) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int):
        return None
    return valor if minimo <= valor <= maximo else None


def _de(clase: str, valor: object, kits: frozenset[str] | None, receptor: bool) -> str | None:
    if clase == "migracion":
        return valor if isinstance(valor, str) and _VERSION.fullmatch(valor) else None
    if clase == "estudio":
        # La versión del kit, por su forma: las del estudio son `0.18`.
        return valor if isinstance(valor, str) and _NUMERO_VERSION.fullmatch(valor) else None
    if clase == "preparar":
        return _de_lista(valor, PREPARABLES)
    if clase == "servicio":
        return _de_lista(valor, SERVICIOS)
    if clase == "web":
        return _de_lista(valor, DE_WEB)
    if clase == "kit":
        # Sólo un kit del catálogo PÚBLICO (`kits.yml` del repo): los del
        # catálogo propio (`HUB_HOME/kits.yml`) pueden llevar el nombre de un
        # proyecto suyo. El servidor lleva su copia del público.
        return valor if isinstance(valor, str) and kits and valor in kits else None
    return None


def _error(valor: object) -> dict | None:
    if not isinstance(valor, dict):
        return None
    plantilla = valor.get("plantilla")
    if plantilla == "orden":
        orden = _de_lista(valor.get("orden"), ORDENES)
        if not orden:
            return None
        opciones = valor.get("opciones") if isinstance(valor.get("opciones"), list) else []
        limpias = [o for o in opciones if isinstance(o, str) and o in ORDENES[orden]]
        salida: dict = {"plantilla": "orden", "orden": orden, "opciones": list(dict.fromkeys(limpias))[:8]}
        codigo = _entero(valor.get("codigo"), 0, 255)
        if codigo is not None:
            salida["codigo"] = codigo
        return salida
    if plantilla == "plazo":
        segundos = _entero(valor.get("segundos"), 1, 86400)
        return {"plantilla": "plazo", "segundos": segundos} if segundos else None
    if plantilla == "senal":
        segundos = _entero(valor.get("segundos"), 1, 3600)
        return {"plantilla": "senal", **({"segundos": segundos} if segundos else {})}
    return None


def _excepcion_existe(nombre: str) -> bool:
    if "." not in nombre:
        clase = getattr(builtins, nombre, None)
        return isinstance(clase, type) and issubclass(clase, BaseException)
    modulo, _, clase = nombre.rpartition(".")
    if modulo.split(".")[0] not in MODULOS_EXCEPCION or modulo.startswith("hub.especial"):
        return False
    try:
        objeto = getattr(importlib.import_module(modulo), clase, None)
    except Exception:  # noqa: BLE001 — no importa: no se nombra
        return False
    return isinstance(objeto, type) and issubclass(objeto, BaseException)


def _excepcion(valor: object, receptor: bool) -> str | None:
    if not isinstance(valor, str) or not _EXCEPCION.fullmatch(valor):
        return None
    if "." not in valor:
        return valor if _excepcion_existe(valor) else None
    if receptor:
        # El servidor no tiene el código del hub: ahí basta la forma, y un
        # cliente modificado podría inventar un nombre de clase —nunca una
        # ruta ni un texto con espacios—.
        if valor.split(".")[0] not in MODULOS_EXCEPCION or valor.startswith("hub.especial"):
            return None
        return valor
    return valor if _excepcion_existe(valor) else None


def _relativo(archivo: str) -> str | None:
    """`web.py` o `secretario/memoria.py` si `archivo` es del código del hub."""
    try:
        ruta = Path(archivo).resolve()
        relativo = ruta.relative_to(SRC_HUB).as_posix()
    except (OSError, ValueError):
        return None
    return relativo if _ARCHIVO.fullmatch(relativo) and not relativo.startswith("especial/") else None


def _definida_en(relativo: str, funcion: str) -> bool:
    """Que la función esté definida en ese archivo: una traza la da el
    intérprete, pero quien llama a `limpiar` podría pasar cualquier cosa."""
    if funcion in _FUNCIONES_ESPECIALES:
        return True
    try:
        texto = (SRC_HUB / relativo).read_text(encoding="utf-8")
    except OSError:
        return False
    return re.search(rf"^\s*(async\s+)?def\s+{re.escape(funcion)}\s*\(", texto, re.M) is not None


def _marcos(valor: object, receptor: bool) -> list[dict]:
    if not isinstance(valor, list):
        return []
    salida = []
    for marco in valor:
        if not isinstance(marco, dict):
            continue
        archivo, funcion = marco.get("archivo"), marco.get("funcion")
        linea = _entero(marco.get("linea"), 1, 200000)
        if not isinstance(archivo, str) or not isinstance(funcion, str) or linea is None:
            continue
        if not (_IDENT.fullmatch(funcion) or funcion in _FUNCIONES_ESPECIALES):
            continue
        if receptor:
            relativo = archivo if _ARCHIVO.fullmatch(archivo) else None
        elif archivo.startswith("/"):
            relativo = _relativo(archivo)
        else:
            relativo = archivo if _ARCHIVO.fullmatch(archivo) and (SRC_HUB / archivo).is_file() else None
        if relativo and relativo.startswith("especial/"):
            relativo = None
        if relativo and not receptor and not _definida_en(relativo, funcion):
            relativo = None
        if relativo:
            salida.append({"archivo": relativo, "funcion": funcion, "linea": linea})
    return salida[-MAX_MARCOS:]


def _sistema(valor: object) -> dict | None:
    if not isinstance(valor, dict):
        return None
    familia = _de_lista(valor.get("familia"), FAMILIAS)
    if not familia:
        return None
    salida = {"familia": familia}
    distro = _de_lista(valor.get("distro"), DISTROS)
    if distro:
        salida["distro"] = distro
        numero = valor.get("distro_version")
        if isinstance(numero, str) and _NUMERO_VERSION.fullmatch(numero):
            salida["distro_version"] = numero
    nucleo = valor.get("nucleo")
    if isinstance(nucleo, str) and _NUCLEO.fullmatch(nucleo):
        salida["nucleo"] = nucleo
    return salida


def limpiar(crudo: dict, *, kits: frozenset[str] | None = None, receptor: bool = False) -> dict:
    """El informe que puede salir de la máquina, armado desde la lista blanca.

    Sin `clase` válida no hay informe (`ValueError`): es un error de quien
    llama, no algo que mandar. Lo demás que no casa se queda fuera, sin más.
    `kits` es el catálogo público (`kits.yml` del repo)."""
    if not isinstance(crudo, dict):
        raise ValueError("un informe es un diccionario")
    clase = _de_lista(crudo.get("clase"), CLASES)
    if not clase:
        raise ValueError(f"clase de informe desconocida: {crudo.get('clase')!r}")
    informe: dict = {"esquema": ESQUEMA, "clase": clase}
    for campo, valor in (
        ("id", crudo.get("id") if isinstance(crudo.get("id"), str) and _HEX32.fullmatch(crudo["id"]) else None),
        ("instalacion", crudo.get("instalacion") if isinstance(crudo.get("instalacion"), str)
         and _HEX32.fullmatch(crudo["instalacion"]) else None),
        ("fecha", crudo.get("fecha") if isinstance(crudo.get("fecha"), str) and _FECHA.fullmatch(crudo["fecha"]) else None),
        ("de", _de(clase, crudo.get("de"), kits, receptor)),
        ("paso", _de_lista(crudo.get("paso"), PASOS[clase])),
        ("resultado", _de_lista(crudo.get("resultado"), RESULTADOS) if clase == "preparar" else None),
        ("error", _error(crudo.get("error"))),
        ("causa", _de_lista(crudo.get("causa"), CAUSAS)),
        ("esquivo", _de_lista(crudo.get("esquivo"), ESQUIVOS)),
        ("excepcion", _excepcion(crudo.get("excepcion"), receptor)),
        ("version", crudo.get("version") if isinstance(crudo.get("version"), str) and _VERSION.fullmatch(crudo["version"]) else None),
        ("python", crudo.get("python") if isinstance(crudo.get("python"), str) and _VERSION.fullmatch(crudo["python"]) else None),
        ("sistema", _sistema(crudo.get("sistema"))),
        ("shell", _de_lista(crudo.get("shell"), SHELLS)),
        ("systemd", crudo.get("systemd") if isinstance(crudo.get("systemd"), bool) else None),
    ):
        if valor is not None:
            informe[campo] = valor
    marcos = _marcos(crudo.get("marcos"), receptor)
    if marcos:
        informe["marcos"] = marcos
    informe["huella"] = huella(informe)
    return informe


def huella(informe: dict) -> str:
    """Lo que hace que dos informes sean el mismo fallo. **Sin la versión**
    (ni la del hub ni las líneas de la traza, que se mueven con cada una):
    así un fallo que sigue igual en la versión siguiente cae en el mismo
    grupo. Sin `id`, `instalacion`, `fecha` ni nada del equipo."""
    error = dict(informe.get("error") or {})
    clave = {
        "clase": informe.get("clase"), "de": informe.get("de"), "paso": informe.get("paso"),
        "resultado": informe.get("resultado"), "error": error, "causa": informe.get("causa"),
        "esquivo": informe.get("esquivo"), "excepcion": informe.get("excepcion"),
        "marcos": [(m.get("archivo"), m.get("funcion")) for m in informe.get("marcos") or []],
    }
    return hashlib.sha256(json.dumps(clave, sort_keys=True).encode("utf-8")).hexdigest()[:16]


def resumen(informe: dict) -> str:
    """El informe dicho en una línea, para las pantallas."""
    partes = [CLASES.get(informe.get("clase"), str(informe.get("clase")))]
    if informe.get("de"):
        partes.append(str(informe["de"]))
    if informe.get("paso"):
        partes.append(f"paso «{informe['paso']}»")
    if informe.get("resultado"):
        partes.append(RESULTADOS[informe["resultado"]])
    error = informe.get("error") or {}
    if error.get("plantilla") == "orden":
        orden = " ".join([error["orden"], *error.get("opciones", [])])
        partes.append(f"falló «{orden}»" + (f" (salió con {error['codigo']})" if "codigo" in error else ""))
    elif error.get("plantilla") == "plazo":
        partes.append(f"más de {error['segundos']} s")
    if informe.get("excepcion"):
        partes.append(informe["excepcion"])
    if informe.get("causa"):
        partes.append(CAUSAS[informe["causa"]])
    if informe.get("esquivo") and informe["esquivo"] != "ninguno":
        partes.append(f"rodeado: {ESQUIVOS[informe['esquivo']]}")
    return " · ".join(partes)
