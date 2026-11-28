"""Apuntar un fallo y, si la persona quiere, mandarlo a quien mantiene el hub (C-0510, decisión 475).

El hub lo usan personas que no programan, en máquinas que no son la del
autor. Cuando algo les falla no lo cuentan —o lo cuentan sin versión ni
paso—, y lo que Claude rodea al preparar algo no lo cuenta nadie. Esto es **la
única puerta** para apuntarlo: `apuntar`. La llaman puntos fijos, cada uno con
su test (`tests/test_informes_disparo.py`): el `trap` de `actualizar.sh`, de
sus migraciones y de `instalar.sh` (por `scripts/informe.sh`), el cierre de
cada encargo de «Preparar con Claude» —y que no se cierre en dos horas—, el
500 de la web, un servicio caído (`salud`) y `kits.instalar`.

🔴 **Lo que se apunta sale de `informes_esquema.limpiar`**: lista blanca, sin
texto libre. Lo que se guarda en `pendientes/` es exactamente lo que se manda,
byte a byte, y la pantalla enseña ese mismo texto: el botón «Reportar» manda
lo que se ve (decisión 476).

🔴 **Nada sale sin alta.** Mandar exige un código de alta que da quien mantiene
el hub y que la persona pega en Ajustes (Guía → Informes de fallos). El envío
automático viene apagado y lo enciende ella. La llave del código vive fuera de
la base y de `HUB_HOME`, en `~/.secretos/hub-informes.env` con permisos 600
(regla dura 5); en `alta.json` sólo va el puntero.

Un fallo repetido no se apunta otra vez hasta pasadas seis horas
(`REPETIDO_SEGUNDOS`): `salud` se mira en cada pantalla, y una cifra que
cuenta vistas en vez de fallos no se puede defender (regla dura 13).

Sólo biblioteca estándar, como el esquema: `scripts/informe.sh` lo corre con
el `python3` del sistema cuando `uv` todavía no está (al instalar).

    python -m hub.informes apuntar --clase actualizar --paso bajar --orden "git pull --ff-only" --codigo 1
    python -m hub.informes cerrar <id> --resultado bien|mal|a_medias [--causa C] [--esquivo E]
    python -m hub.informes pendientes
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import platform
import re
import shlex
import shutil
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import config
from . import informes_esquema as esquema

#: Un fallo con la misma huella no se vuelve a apuntar antes de esto.
REPETIDO_SEGUNDOS = 6 * 3600
#: Los que esperan a mandarse. Pasado el tope se van los más viejos.
MAX_PENDIENTES = 50
#: Los mandados que se siguen enseñando.
MAX_ENVIADOS = 30
#: Un encargo de «Preparar con Claude» que no se cierra en esto, cuenta.
PLAZO_CIERRE = 2 * 3600
ESPERA_ENVIO = 10
#: Lo que se deja al envío automático en una vuelta del ciclo lento.
TOPE_ENVIO_SEGUNDOS = 60
PREFIJO_CODIGO = "hubinf1."
CLAVE_LLAVE = "HUB_INFORMES_TOKEN"

_TOKEN = re.compile(r"[A-Za-z0-9_-]{24,128}")
_URL = re.compile(r"(https://[A-Za-z0-9.-]{1,200}(:\d{1,5})?|http://(127\.0\.0\.1|localhost)(:\d{1,5})?)(/[A-Za-z0-9._/-]{0,100})?")
_ID = re.compile(r"[0-9a-f]{32}")


class EnvioFallido(Exception):
    """No se pudo mandar: el texto es para la persona."""


class AltaInvalida(ValueError):
    """El código pegado no es un código de alta."""


# ── dónde vive ───────────────────────────────────────────────────────────────

def carpeta() -> Path:
    return config.HUB_HOME / "informes"


def _sub(nombre: str) -> Path:
    d = carpeta() / nombre
    d.mkdir(parents=True, exist_ok=True)
    return d


def llave() -> Path:
    """Dónde vive la llave del alta: fuera de `HUB_HOME` (regla dura 5)."""
    declarada = os.environ.get("HUB_INFORMES_LLAVE")
    return Path(declarada) if declarada else Path.home() / ".secretos" / "hub-informes.env"


def __getattr__(nombre: str):
    """`LLAVES` para el inventario del llavero (C-0143), sin importar `llavero`
    —que lee YAML— al cargar el módulo: `scripts/informe.sh` lo corre con el
    `python3` del sistema, sin dependencias."""
    if nombre == "LLAVES":
        from . import llavero
        return (llavero.Llave("hub-informes", "el alta para mandar informes de fallos",
                              lambda: (alta() or {}).get("token_ref")),)
    raise AttributeError(nombre)


def _leer_json(ruta: Path) -> dict | None:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return datos if isinstance(datos, dict) else None


def _escribir(ruta: Path, texto: str) -> None:
    ruta.parent.mkdir(parents=True, exist_ok=True)
    temporal = ruta.with_name(ruta.name + ".tmp")
    temporal.write_text(texto, encoding="utf-8")
    temporal.replace(ruta)


# ── lo que se mide del equipo ────────────────────────────────────────────────

def instalacion() -> str:
    """Un número al azar de esta instalación, para contar en cuántas pasa un
    fallo. No sale de nada del equipo: se inventa la primera vez."""
    ruta = carpeta() / "instalacion"
    try:
        valor = ruta.read_text(encoding="utf-8").strip()
        if _ID.fullmatch(valor):
            return valor
    except OSError:
        pass
    valor = uuid.uuid4().hex
    _escribir(ruta, valor + "\n")
    return valor


def version() -> str | None:
    try:
        import tomllib
        with (config.RAIZ_REPO / "pyproject.toml").open("rb") as f:
            return str(tomllib.load(f)["project"]["version"])
    except Exception:  # noqa: BLE001 — sin versión, el campo no sale
        return None


def sistema() -> dict:
    """Familia, distribución de la lista y su número, y el núcleo mayor.menor.
    Nunca el nombre del equipo (`platform.node()`)."""
    nucleo = platform.release()
    m = re.match(r"(\d+\.\d+)", nucleo)
    salida: dict = {"nucleo": m.group(1)} if m else {}
    if platform.system() == "Darwin":
        return {**salida, "familia": "macos", "distro": "macos",
                "distro_version": ".".join(platform.mac_ver()[0].split(".")[:2])}
    if platform.system() != "Linux":
        return {**salida, "familia": "otra"}
    minusculas = nucleo.lower()
    familia = ("wsl2" if "wsl2" in minusculas else "wsl1") if "microsoft" in minusculas else "linux"
    salida["familia"] = familia
    try:
        datos = platform.freedesktop_os_release()
    except OSError:
        return salida
    distro = datos.get("ID", "")
    salida["distro"] = distro if distro in esquema.DISTROS else "otra"
    if distro in esquema.DISTROS:
        salida["distro_version"] = datos.get("VERSION_ID", "")
    return salida


def shell() -> str:
    """El shell de la persona, por su nombre: bajo systemd `SHELL` puede no estar."""
    ruta = os.environ.get("SHELL") or ""
    if not ruta:
        try:
            import pwd
            ruta = pwd.getpwuid(os.getuid()).pw_shell
        except (ImportError, KeyError, OSError):
            ruta = ""
    nombre = os.path.basename(ruta)
    return nombre if nombre in esquema.SHELLS else "otra"


def hay_systemd() -> bool:
    if not shutil.which("systemctl"):
        return False
    try:
        return subprocess.run(["systemctl", "--user", "show-environment"], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, timeout=3).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def kits_publicos() -> frozenset[str]:
    """Los ids del catálogo público (`kits.yml` del repo), leídos sin YAML.
    Los del catálogo propio no: pueden llevar el nombre de algo suyo."""
    try:
        texto = (config.RAIZ_REPO / "kits.yml").read_text(encoding="utf-8")
    except OSError:
        return frozenset()
    return frozenset(re.findall(r"^\s*-\s*id:\s*[\"']?([a-z][a-z0-9-]*)", texto, re.M))


def _ahora_iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%MZ")


def _nombre_excepcion(exc: BaseException) -> str:
    tipo = type(exc)
    return tipo.__qualname__ if tipo.__module__ == "builtins" else f"{tipo.__module__}.{tipo.__qualname__}"


def _marcos_de(exc: BaseException) -> list[dict]:
    return [{"archivo": f.filename, "funcion": f.name, "linea": f.lineno}
            for f in traceback.extract_tb(exc.__traceback__)]


# ── apuntar ──────────────────────────────────────────────────────────────────

def _vistos() -> dict:
    return _leer_json(carpeta() / "vistos.json") or {}


def apuntar(clase: str, *, de: str | None = None, paso: str | None = None,
            resultado: str | None = None, error: dict | None = None, causa: str | None = None,
            esquivo: str | None = None, exc: BaseException | None = None,
            ahora: float | None = None) -> dict | None:
    """Apunta un fallo en `pendientes/`. Devuelve el informe, o None si es uno
    repetido o si no se pudo apuntar.

    🔴 **Nunca lanza.** Lo llaman los sitios donde algo ya ha fallado; que
    apuntarlo falle también no puede tapar el primer fallo."""
    try:
        t = time.time() if ahora is None else ahora
        crudo = {
            "clase": clase, "id": uuid.uuid4().hex, "instalacion": instalacion(),
            "fecha": _ahora_iso(t), "de": de, "paso": paso, "resultado": resultado, "error": error,
            "causa": causa, "esquivo": esquivo, "version": version(),
            "python": platform.python_version(), "sistema": sistema(), "shell": shell(),
            "systemd": hay_systemd(),
        }
        if exc is not None:
            crudo["excepcion"] = _nombre_excepcion(exc)
            crudo["marcos"] = _marcos_de(exc)
        informe = esquema.limpiar(crudo, kits=kits_publicos())
        vistos = _vistos()
        antes = vistos.get(informe["huella"])
        if isinstance(antes, (int, float)) and t - antes < REPETIDO_SEGUNDOS:
            return None
        vistos = {h: v for h, v in vistos.items()
                  if isinstance(v, (int, float)) and t - v < REPETIDO_SEGUNDOS}
        vistos[informe["huella"]] = t
        _escribir(_sub("pendientes") / f"{informe['id']}.json", como_texto(informe))
        _escribir(carpeta() / "vistos.json", json.dumps(vistos))
        _podar(_sub("pendientes"), MAX_PENDIENTES)
        return informe
    except Exception as fallo:  # noqa: BLE001 — en voz alta, sin tapar el fallo de quien llama
        print(f"[informes] no se pudo apuntar un informe ({clase}): {type(fallo).__name__}: {fallo}",
              file=sys.stderr, flush=True)
        return None


def como_texto(informe: dict) -> str:
    """El texto que se guarda, se enseña y se manda: el mismo, byte a byte."""
    return json.dumps(informe, ensure_ascii=False, indent=2) + "\n"


def _podar(d: Path, tope: int) -> None:
    archivos = sorted(d.glob("*.json"), key=lambda p: p.stat().st_mtime)
    for viejo in archivos[:-tope] if len(archivos) > tope else []:
        viejo.unlink(missing_ok=True)


_ASIGNACION = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")


def error_de_orden(linea: str, codigo: int | None = None) -> dict | None:
    """La plantilla `orden` de una línea de órdenes, sin sus argumentos.

    Lo que llega de un `trap` es `$BASH_COMMAND` entero, con rutas y nombres:
    de aquí sólo sale el nombre de la orden y las opciones de su lista. El
    guion delante (`bash …/doctor.sh`) y el módulo (`python -m hub.salud`)
    cuentan como la orden. En `cd X && uv sync`, la última que se reconoce."""
    try:
        palabras = shlex.split(linea or "", posix=True)
    except ValueError:
        palabras = (linea or "").split()
    tramos: list[list[str]] = [[]]
    for palabra in palabras:
        if palabra in ("&&", "||", ";", "|"):
            tramos.append([])
        else:
            tramos[-1].append(palabra.strip("()"))
    for tramo in reversed(tramos):
        hallado = _orden_de(tramo, codigo)
        if hallado:
            return hallado
    return None


def _orden_de(palabras: list[str], codigo: int | None) -> dict | None:
    while palabras and (_ASIGNACION.match(palabras[0]) or palabras[0] in ("!", "(", "{", "env", "exec", "command")):
        palabras.pop(0)
    if palabras and palabras[0] == "timeout" and len(palabras) > 2:
        palabras = palabras[2:]
    if not palabras:
        return None
    orden = os.path.basename(palabras[0])
    resto = palabras[1:]
    if orden in ("bash", "sh") and resto and os.path.basename(resto[0]) in esquema.ORDENES:
        orden, resto = os.path.basename(resto[0]), resto[1:]
    if orden in ("uv", "python", "python3") and "-m" in resto:
        i = resto.index("-m")
        if i + 1 < len(resto) and resto[i + 1] in esquema.ORDENES:
            orden, resto = resto[i + 1], resto[i + 2:]
    if orden not in esquema.ORDENES:
        return None
    salida = {"plantilla": "orden", "orden": orden, "opciones": [o for o in resto if o in esquema.ORDENES[orden]]}
    if codigo is not None:
        salida["codigo"] = codigo
    return salida


# ── lo que espera a mandarse ─────────────────────────────────────────────────

def _de_carpeta(nombre: str) -> list[dict]:
    salida = []
    for ruta in sorted(_sub(nombre).glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            texto = ruta.read_text(encoding="utf-8")
            informe = json.loads(texto)
        except (OSError, ValueError):
            continue
        if isinstance(informe, dict) and _ID.fullmatch(ruta.stem):
            salida.append({"id": ruta.stem, "texto": texto, "informe": informe, "visto": huella_de(texto),
                           "resumen": esquema.resumen(informe), "fecha": informe.get("fecha")})
    return salida


def pendientes() -> list[dict]:
    """Los apuntados sin mandar, lo nuevo primero. `texto` es lo que se manda."""
    return _de_carpeta("pendientes")


def enviados() -> list[dict]:
    return _de_carpeta("enviados")


def _ruta_pendiente(id_: str) -> Path:
    if not _ID.fullmatch(id_ or ""):
        raise ValueError("ese informe no existe")
    ruta = _sub("pendientes") / f"{id_}.json"
    if not ruta.is_file():
        raise ValueError("ese informe ya no está: se mandó o se descartó")
    return ruta


def descartar(id_: str) -> None:
    _ruta_pendiente(id_).unlink(missing_ok=True)


# ── el alta ──────────────────────────────────────────────────────────────────

def leer_codigo(codigo: str) -> dict:
    """`{"url", "token"}` de un código de alta, o `AltaInvalida`."""
    codigo = "".join((codigo or "").split())
    if not codigo.startswith(PREFIJO_CODIGO):
        raise AltaInvalida("eso no es un código de alta: empieza por «hubinf1.»")
    try:
        cuerpo = codigo[len(PREFIJO_CODIGO):]
        datos = json.loads(base64.urlsafe_b64decode(cuerpo + "=" * (-len(cuerpo) % 4)))
    except (ValueError, TypeError) as exc:
        raise AltaInvalida("el código está cortado o mal copiado: cópialo entero otra vez") from exc
    url, token = (datos.get("u"), datos.get("t")) if isinstance(datos, dict) else (None, None)
    if not (isinstance(url, str) and _URL.fullmatch(url)) or not (isinstance(token, str) and _TOKEN.fullmatch(token)):
        raise AltaInvalida("el código está cortado o mal copiado: cópialo entero otra vez")
    return {"url": url.rstrip("/"), "token": token}


def hacer_codigo(url: str, token: str) -> str:
    """Lo inverso de `leer_codigo`: lo usa quien da el alta (y las pruebas)."""
    cuerpo = json.dumps({"u": url, "t": token}, separators=(",", ":")).encode("utf-8")
    return PREFIJO_CODIGO + base64.urlsafe_b64encode(cuerpo).decode("ascii").rstrip("=")


def alta() -> dict | None:
    """`{"url", "token_ref", "desde"}` si está dada de alta; nunca la llave."""
    datos = _leer_json(carpeta() / "alta.json")
    if not datos or not isinstance(datos.get("url"), str) or not isinstance(datos.get("token_ref"), str):
        return None
    return {"url": datos["url"], "token_ref": datos["token_ref"], "desde": datos.get("desde")}


def dar_de_alta(codigo: str) -> dict:
    """Guarda la llave en su archivo (600) y el puntero en `alta.json`."""
    datos = leer_codigo(codigo)
    ruta = llave()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(ruta.parent, 0o700)
    except OSError:
        pass
    fd = os.open(ruta, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(f"{CLAVE_LLAVE}={datos['token']}\n")
    os.chmod(ruta, 0o600)
    registro = {"url": datos["url"], "token_ref": f"{ruta}#{CLAVE_LLAVE}", "desde": _ahora_iso(time.time())}
    _escribir(carpeta() / "alta.json", json.dumps(registro, indent=2) + "\n")
    return alta() or registro


def dar_de_baja() -> None:
    datos = alta()
    (carpeta() / "alta.json").unlink(missing_ok=True)
    # Sólo el archivo que escribió el alta: un `alta.json` tocado a mano no
    # puede llevar a borrar otro.
    if datos and Path(datos["token_ref"].split("#", 1)[0]) == llave():
        llave().unlink(missing_ok=True)
    poner_automatico(False)


def _token() -> str:
    datos = alta()
    if not datos:
        raise EnvioFallido("esta instalación no está dada de alta: pega antes el código que te dio quien mantiene el hub")
    ruta_txt, _, clave = datos["token_ref"].partition("#")
    try:
        lineas = Path(ruta_txt).read_text(encoding="utf-8").splitlines()
    except OSError as exc:
        raise EnvioFallido("no encuentro la llave del alta: vuelve a pegar el código") from exc
    for linea in lineas:
        nombre, _, valor = linea.strip().partition("=")
        if nombre == clave and _TOKEN.fullmatch(valor.strip()):
            return valor.strip()
    raise EnvioFallido("la llave del alta está vacía o rota: vuelve a pegar el código")


def automatico() -> bool:
    return bool((_leer_json(carpeta() / "automatico.json") or {}).get("encendido"))


def poner_automatico(encendido: bool) -> None:
    if encendido and not alta():
        raise EnvioFallido("sin alta no hay a dónde mandarlos: pega antes el código")
    _escribir(carpeta() / "automatico.json", json.dumps({"encendido": bool(encendido)}) + "\n")


# ── mandar ───────────────────────────────────────────────────────────────────

def _abrir(peticion):  # aparte para poder sustituirlo en las pruebas
    return urllib.request.urlopen(peticion, timeout=ESPERA_ENVIO)


def huella_de(texto: str) -> str:
    """Lo que el botón dice haber visto: si el archivo cambió desde que se
    pintó, no se manda (decisión 476: se manda exactamente lo que se ve)."""
    import hashlib
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()[:20]


def enviar(id_: str, visto: str | None = None) -> None:
    """Manda un pendiente tal cual está en su archivo, y lo pasa a `enviados/`.

    `visto` es `huella_de` del texto que tenía delante la persona: si no
    coincide con el archivo, no se manda."""
    ruta = _ruta_pendiente(id_)
    cuerpo = ruta.read_bytes()
    if visto is not None and huella_de(cuerpo.decode("utf-8")) != visto:
        raise EnvioFallido("ese informe cambió desde que lo viste: recarga la página y míralo otra vez")
    datos = alta()
    token = _token()
    peticion = urllib.request.Request(
        (datos or {})["url"] + "/informe", data=cuerpo, method="POST",
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json",
                 "User-Agent": "hub-informes"})
    try:
        with _abrir(peticion) as r:
            r.read(2048)
    except urllib.error.HTTPError as exc:
        if exc.code == 409:   # ya lo tenía: cuenta como mandado
            pass
        elif exc.code in (401, 403):
            raise EnvioFallido("el servidor no reconoce el alta: pide otro código a quien mantiene el hub") from exc
        elif exc.code == 429:
            raise EnvioFallido("el servidor ha recibido muchos seguidos: se puede volver a intentar dentro de un rato") from exc
        else:
            raise EnvioFallido(f"el servidor contestó {exc.code}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise EnvioFallido("no se llega al servidor de informes: sin red, o el servidor no está") from exc
    destino = _sub("enviados") / ruta.name
    ruta.replace(destino)
    _podar(_sub("enviados"), MAX_ENVIADOS)


def enviar_pendientes() -> int:
    """El envío automático (C-0510 f): sólo si la persona lo encendió. Para al
    primer fallo: sin red, los demás fallarían igual."""
    if not automatico() or not alta():
        return 0
    mandados = 0
    limite = time.monotonic() + TOPE_ENVIO_SEGUNDOS
    for p in reversed(pendientes()):
        if time.monotonic() > limite:
            break   # el resto, en la vuelta siguiente: el ciclo lento no espera a un servidor lento
        try:
            enviar(p["id"])
        except (EnvioFallido, ValueError) as exc:
            print(f"[informes] el envío automático para: {exc}", file=sys.stderr, flush=True)
            break
        mandados += 1
    return mandados


# ── los encargos de «Preparar con Claude» ────────────────────────────────────

def abrir_preparacion(nombre: str, ahora: float | None = None) -> str:
    """Apunta que se abrió un encargo, para saber si se cierra (C-0510 b)."""
    if nombre not in esquema.PREPARABLES:
        raise ValueError(f"no se prepara «{nombre}»")
    id_ = uuid.uuid4().hex
    _escribir(_sub("preparaciones") / f"{id_}.json",
              json.dumps({"nombre": nombre, "t": time.time() if ahora is None else ahora}) + "\n")
    return id_


def olvidar_preparacion(id_: str) -> None:
    """La ventana no llegó a abrirse: no hay encargo que esperar."""
    if _ID.fullmatch(id_ or ""):
        (_sub("preparaciones") / f"{id_}.json").unlink(missing_ok=True)


def instruccion_de_cierre(id_: str) -> str:
    """Lo que se añade al final de cada encargo: el cierre obligatorio."""
    guion = config.RAIZ_REPO / "scripts" / "informe.sh"
    delante = ""
    if config.HUB_HOME != Path.home() / ".local/share/hub":
        delante = f"HUB_HOME={shlex.quote(str(config.HUB_HOME))} "
    causas = ", ".join(c for c in esquema.CAUSAS)
    esquivos = ", ".join(e for e in esquema.ESQUIVOS)
    return (
        f" Al acabar, haya salido bien o no, cierra este encargo con una sola orden: "
        f"{delante}bash {shlex.quote(str(guion))} cerrar {id_} --resultado bien|mal|a_medias "
        f"--causa <causa> --esquivo <esquivo>. Si salió bien sin rodear nada, --resultado bien "
        f"--esquivo ninguno, sin causa. Si para seguir tuviste que rodear un fallo, dilo con "
        f"--esquivo aunque haya salido bien, y su --causa. Causas: {causas}. Esquivos: {esquivos}. "
        f"No escribas nada más en esa orden: apunta un informe de fallo sin datos de la persona, "
        f"que sólo sale de esta máquina si ella lo manda."
    )


def cerrar_preparacion(id_: str, resultado: str, causa: str | None = None,
                       esquivo: str | None = None) -> dict | None:
    """El cierre del encargo: lo que no salió bien, o salió rodeando algo, se apunta."""
    if not _ID.fullmatch(id_ or ""):
        raise ValueError("ese encargo no existe")
    if resultado not in esquema.RESULTADOS or resultado == "sin_cierre":
        raise ValueError(f"--resultado es uno de: bien, mal, a_medias")
    if causa is not None and causa not in esquema.CAUSAS:
        raise ValueError(f"--causa es una de: {', '.join(esquema.CAUSAS)}")
    if esquivo is not None and esquivo not in esquema.ESQUIVOS:
        raise ValueError(f"--esquivo es uno de: {', '.join(esquema.ESQUIVOS)}")
    ruta = _sub("preparaciones") / f"{id_}.json"
    datos = _leer_json(ruta)
    if not datos or datos.get("nombre") not in esquema.PREPARABLES:
        raise ValueError("ese encargo no existe o ya se cerró")
    ruta.unlink(missing_ok=True)
    if resultado == "bien" and esquivo in (None, "ninguno"):
        return None
    return apuntar("preparar", de=datos["nombre"], resultado=resultado, causa=causa, esquivo=esquivo)


def revisar_preparaciones(ahora: float | None = None) -> int:
    """Los encargos abiertos hace más de `PLAZO_CIERRE` sin cerrar, apuntados."""
    t = time.time() if ahora is None else ahora
    apuntados = 0
    for ruta in _sub("preparaciones").glob("*.json"):
        datos = _leer_json(ruta)
        if not datos:
            ruta.unlink(missing_ok=True)
            continue
        if t - float(datos.get("t") or 0) < PLAZO_CIERRE:
            continue
        ruta.unlink(missing_ok=True)
        if datos.get("nombre") in esquema.PREPARABLES:
            apuntar("preparar", de=datos["nombre"], resultado="sin_cierre", ahora=t)
            apuntados += 1
    return apuntados


# ── el ciclo lento ───────────────────────────────────────────────────────────

def ciclo() -> dict:
    """Lo que hace el ciclo lento del muestreo, cada paso en su `try` (regla
    dura 14): los encargos sin cerrar, los servicios caídos, el envío
    automático, y lo de quien mantiene el hub si esta instalación es la suya
    (`extensiones`)."""
    from . import extensiones, salud

    hechos: dict = {}
    pasos = [("preparaciones", revisar_preparaciones), ("servicios", lambda: len(salud.servicios())),
             ("envio", enviar_pendientes), *extensiones.cargar().ciclos]
    for clave, funcion in pasos:
        try:
            hechos[clave] = funcion()
        except Exception as exc:  # noqa: BLE001 — uno que falla no para a los demás
            print(f"[informes] {clave} falló: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            hechos[clave] = None
    return hechos


# ── la línea de órdenes ──────────────────────────────────────────────────────

def main(argv: list[str] | None = None) -> int:
    lector = argparse.ArgumentParser(prog="python -m hub.informes")
    ordenes = lector.add_subparsers(dest="accion", required=True)
    a = ordenes.add_parser("apuntar", help="apunta un fallo de un guion")
    a.add_argument("--clase", required=True, choices=sorted(esquema.CLASES))
    a.add_argument("--paso")
    a.add_argument("--de")
    a.add_argument("--orden", default="", help="la línea que falló; sólo sale su nombre y opciones conocidas")
    a.add_argument("--codigo", type=int)
    a.add_argument("--causa")
    c = ordenes.add_parser("cerrar", help="cierra un encargo de «Preparar con Claude»")
    c.add_argument("id")
    c.add_argument("--resultado", required=True)
    c.add_argument("--causa")
    c.add_argument("--esquivo")
    ordenes.add_parser("pendientes", help="los que esperan a mandarse")
    args = lector.parse_args(argv)
    if args.accion == "apuntar":
        codigo = args.codigo if args.codigo is None or 0 <= args.codigo <= 255 else None
        informe = apuntar(args.clase, de=args.de, paso=args.paso, causa=args.causa,
                          error=error_de_orden(args.orden, codigo))
        print(f"apuntado {informe['id']}" if informe else "repetido")
        return 0
    if args.accion == "cerrar":
        try:
            informe = cerrar_preparacion(args.id, args.resultado, args.causa, args.esquivo)
        except ValueError as exc:
            print(f"no se cerró: {exc}", file=sys.stderr)
            return 2
        print("cerrado; apuntado un informe" if informe else "cerrado")
        return 0
    for p in pendientes():
        print(f"{p['id']}  {p['resumen']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
