"""Un programa del hub que corre en OTRO Windows: su alta, su llave y su `.zip`
(decisión 545).

El agente de Reuniones que vive en el mismo Windows que el hub no pasa por
aquí: tiene su llave de siempre (`reuniones.conectar_agente`, decisión 280) y
no se da de alta. Esto es para el de otra máquina, que entra por la red privada:

- **Cada uno su nombre y su llave**, para poder quitar uno sin tocar los demás.
- **La llave sólo vale en las rutas exactas del agente** (`web._RUTAS_DEL_AGENTE`).
  No es un alta de aparato: ésa abre el hub entero (`acceso.reconocer`).
- **Aquí queda el hash, nunca la llave** (regla dura 5). La llave en claro viaja
  una vez, dentro del `.zip`, y vive junto al agente. Perderla es sacar otra.
- **Se lee en cada petición**, como los aparatos: quitarlo corta en la siguiente.

Vive sólo en `HUB_HOME/agentes-windows.json`; perderlo obliga a volver a bajar
el agente en cada Windows, y nada más.
"""
from __future__ import annotations

import contextlib
import fcntl
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import threading
import time
import unicodedata
import zipfile
from pathlib import Path

from . import config

ID = re.compile(r"[0-9a-f]{12}")
#: Más que esto no es «las máquinas de una persona», y cada petición los compara.
MAXIMO = 10
_ESCRITURA = threading.Lock()


def archivo() -> Path:
    return config.HUB_HOME / "agentes-windows.json"


def _hash(llave: str) -> str:
    return hashlib.sha256(llave.strip().encode()).hexdigest()


def _leer() -> list[dict]:
    try:
        datos = json.loads(archivo().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return []
    if not isinstance(datos, list):
        raise ValueError("no es una lista")
    return [d for d in datos if isinstance(d, dict) and ID.fullmatch(str(d.get("id")))]


@contextlib.contextmanager
def _cambiar():
    """La lista, para cambiarla: con el archivo cerrado de punta a punta y
    escrita entera, como `acceso._actualizar` (184). Un archivo que no se
    entiende no se pisa: se dice."""
    ruta = archivo()
    ruta.parent.mkdir(parents=True, exist_ok=True)
    with _ESCRITURA, open(ruta.with_name(ruta.name + ".lock"), "w") as cerrojo:
        fcntl.flock(cerrojo, fcntl.LOCK_EX)
        try:
            lista_ = _leer()
        except (OSError, ValueError) as exc:
            raise ValueError(f"{ruta} no se entiende ({exc}): muévelo a otro sitio y vuelve a dar de alta") from exc
        yield lista_
        tmp = ruta.with_name(ruta.name + ".tmp")
        with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
            json.dump(lista_, f, ensure_ascii=False, indent=1)
        tmp.replace(ruta)


def lista() -> list[dict]:
    """Los dados de alta, sin sus hashes. Un archivo roto es «ninguno»: así no
    entra nadie."""
    try:
        return [{"id": d["id"], "nombre": str(d.get("nombre") or ""), "alta": d.get("alta")} for d in _leer()]
    except (OSError, ValueError):
        return []


def _nombre(crudo: str) -> str:
    nombre = " ".join(str(crudo or "").split())
    if not 1 <= len(nombre) <= 40 or any(unicodedata.category(c)[0] == "C" for c in nombre):
        raise ValueError("ponle un nombre de hasta 40 letras, como «Laptop»")
    return nombre


def alta(nombre: str) -> dict:
    """Da de alta otro Windows. `llave` sólo sale aquí: no se guarda."""
    nombre = _nombre(nombre)
    llave = secrets.token_urlsafe(32)
    with _cambiar() as todos:
        if any(str(d.get("nombre", "")).casefold() == nombre.casefold() for d in todos):
            raise ValueError(f"ya hay uno que se llama «{nombre}»: ponle otro nombre o quita el que está")
        if len(todos) >= MAXIMO:
            raise ValueError(f"ya hay {MAXIMO} dados de alta: quita uno antes")
        id_ = secrets.token_hex(6)
        todos.append({"id": id_, "nombre": nombre, "hash": _hash(llave), "alta": time.time()})
    return {"id": id_, "nombre": nombre, "llave": llave}


def renovar(id_: str) -> dict:
    """Otra llave para uno que ya está, al volver a bajarlo. La de antes sigue
    valiendo hasta que llame con la nueva: bajar el `.zip` no puede desconectar
    al que está grabando."""
    llave = secrets.token_urlsafe(32)
    with _cambiar() as todos:
        d = next((d for d in todos if d["id"] == id_), None)
        if not d:
            raise ValueError("ese Windows ya no está dado de alta")
        d["hash_nuevo"] = _hash(llave)
        nombre = str(d.get("nombre") or "")
    return {"id": id_, "nombre": nombre, "llave": llave}


def revocar(id_: str) -> bool:
    with _cambiar() as todos:
        n = len(todos)
        todos[:] = [d for d in todos if d["id"] != id_]
        return len(todos) < n


def reconocer(llave: str | None) -> dict | None:
    """De quién es esta llave: `{id, nombre}`, o None. Nunca la del agente de
    este equipo, que no se da de alta."""
    if not llave:
        return None
    buscado = _hash(llave)
    try:
        todos = _leer()
    except (OSError, ValueError):
        return None
    for d in todos:
        if hmac.compare_digest(str(d.get("hash") or ""), buscado):
            return {"id": d["id"], "nombre": str(d.get("nombre") or "")}
        if hmac.compare_digest(str(d.get("hash_nuevo") or ""), buscado):
            _estrenar(d["id"], buscado)
            return {"id": d["id"], "nombre": str(d.get("nombre") or "")}
    return None


def _estrenar(id_: str, nuevo: str) -> None:
    # Corre dentro de la puerta: no poder apuntarlo no puede ser un 500. Se
    # vuelve a intentar en el latido siguiente, y mientras valen las dos.
    with contextlib.suppress(OSError, ValueError), _cambiar() as todos:
        for d in todos:
            if d["id"] == id_ and d.get("hash_nuevo") == nuevo:
                d["hash"] = d.pop("hash_nuevo")


# ───────────────────────────── lo que se instala ─────────────────────────────

# Lo que el agente necesita en Windows. El `token` no está: copiarlo otra vez
# al Windows del hub no puede borrar la llave que hay.
ARCHIVOS = ("agente.py", "pyproject.toml", "uv.lock", "iniciar.cmd", "instalar.cmd")
# Acaba en un `.cmd`: sólo lo que puede ser un esquema, un nombre y un puerto.
_URL = re.compile(r"https?://[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::[0-9]{1,5})?")


def archivos(origen: Path, url_hub: str) -> dict[str, bytes]:
    """Los del agente, listos para Windows: `iniciar.cmd` con la dirección de
    este hub y los `.cmd` con saltos de Windows, que es donde se ejecutan."""
    if not (origen / "agente.py").exists():
        raise ValueError(f"no encuentro el agente en {origen}")
    if not _URL.fullmatch(url_hub):
        raise ValueError(f"«{url_hub}» no sirve como dirección del hub")
    out = {}
    for nombre in ARCHIVOS:
        datos = (origen / nombre).read_bytes()
        if nombre.endswith(".cmd"):
            texto = datos.decode("utf-8").replace("\r\n", "\n")
            if nombre == "iniciar.cmd":
                texto = re.sub(r"set REUNIONES_HUB=\S+", f"set REUNIONES_HUB={url_hub}", texto)
            datos = texto.replace("\n", "\r\n").encode("utf-8")
        out[nombre] = datos
    return out


_LEEME = """\
Agente de Reuniones para «{nombre}»
Hub: {url}

1. Extrae este .zip ENTERO en una carpeta que se quede, por ejemplo en C:\\
   (queda C:\\{carpeta}). No lo abras desde dentro del .zip.
2. Hace falta uv para Windows. Si no lo tienes, en PowerShell:
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
3. Si ya había un agente en marcha en este Windows, ciérralo antes: Administrador
   de tareas, pythonw.exe. Nunca a mitad de una reunión.
4. Doble clic en agente\\instalar.cmd. Arranca solo al iniciar sesión.
5. Vuelve a la pantalla Reuniones del hub: en unos segundos sale conectado.

agente\\token es la llave de este Windows: no la mandes a nadie, y borra el .zip
de Descargas cuando acabes. Si se pierde, en Reuniones se quita con un botón.

Lo que se graba queda en C:\\{carpeta}\\grabaciones y sube al hub al terminar. La
copia de aquí no se borra sola: bórrala tú cuando quieras.
"""


def carpeta_de(nombre: str) -> str:
    """`Laptop de Ana` → `reuniones-laptop-de-ana`. No `reuniones` a secas: es
    la del agente de este equipo, y extraer encima le cambiaría la llave."""
    llano = unicodedata.normalize("NFKD", nombre).encode("ascii", "ignore").decode().lower()
    return "reuniones-" + (re.sub(r"[^a-z0-9]+", "-", llano).strip("-") or "otro")


def paquete(nombre: str, llave: str, url_hub: str, origen: Path) -> bytes:
    """El `.zip` que se baja: el agente, con la dirección del hub y su llave
    puestas. Con la llave dentro son menos pasos; a cambio queda en Descargas,
    y por eso se dice y se puede quitar (lo decidió el dueño, 545)."""
    carpeta = carpeta_de(nombre)
    contenido = {f"{carpeta}/agente/{n}": datos for n, datos in archivos(origen, url_hub).items()}
    contenido[f"{carpeta}/agente/token"] = (llave + "\n").encode()
    contenido[f"{carpeta}/LEEME.txt"] = _LEEME.format(nombre=nombre, url=url_hub, carpeta=carpeta) \
        .replace("\n", "\r\n").encode("utf-8-sig")
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w", zipfile.ZIP_DEFLATED) as z:
        for ruta, datos in contenido.items():
            z.writestr(ruta, datos)
    return b.getvalue()
