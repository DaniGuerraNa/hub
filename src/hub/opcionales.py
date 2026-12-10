"""Las herramientas opcionales del hub: una lista cerrada, apagadas de fábrica (decisión 438).

Una herramienta opcional es algo que viaja con el hub pero que usará una sola
de las personas que lo instalan: el Puente KVM, que sólo sirve a quien
tiene un JetKVM, el estudio (461), que sólo sirve a quien instaló su
kit, el laboratorio de arquitecturas (492), que sólo sirve a quien tiene
acceso a su repositorio privado, y el gimnasio (499). Apagada no sale en ningún menú y las pantallas se pintan como
si no existiera; se enciende y se apaga en Ajustes → Guía, con un formulario
normal.

Por instalación y no por aparato, al revés que la interfaz nueva (413): lo que
decide es si en esta máquina hay con qué usarla, no desde qué navegador se
mira.

🔴 **Un dato que sólo vive aquí** (regla dura 1): `HUB_HOME/opcionales.json`
no se reconstruye escaneando, y la copia diaria no lo lleva. Perderlo sólo
las deja apagadas, que es como vienen. Al leerlo, ausente, ilegible o con una
clave que no está en `OPCIONALES` vale lo mismo: apagada. Al escribirlo, uno
ilegible no se pisa (`Ilegible`).

Módulo hoja: sólo sabe qué hay y qué está encendido. Lo que cada herramienta
hace es de su propio módulo (`puente.py`, `estudio.py`, `arquitecturas.py`, `gimnasio.py`).
"""

from __future__ import annotations

import json
import os
import threading
from dataclasses import dataclass
from pathlib import Path

from . import config, recordar


@dataclass(frozen=True)
class Opcional:
    """Una herramienta opcional: cómo se llama, dónde está su pantalla, su
    icono (de `_ui.html`) y qué es, dicho en llano para la Guía.

    `experimental`: la Guía la marca como tal. Sigue siendo una herramienta,
    con su pantalla y su interruptor de siempre; no es un permiso de
    `EXPERIMENTALES` (492)."""

    nombre: str
    ruta: str
    icono: str
    que_es: str
    quien: str
    experimental: bool = False


#: La lista cerrada. Lo que no esté aquí no se guarda ni se obedece: una
#: herramienta nueva es su entrada aquí, su pantalla y una decisión escrita.
OPCIONALES: dict[str, Opcional] = {
    "puente-kvm": Opcional(
        nombre="Puente KVM",
        ruta="/puente",
        icono="teclado",
        que_es="Deja que Claude lea y escriba en un Mac de otra persona a través de un JetKVM, "
               "sin instalar nada en ese Mac. Es un programa aparte: el hub sólo dice cómo está "
               "y te lleva a él.",
        quien="Sólo tiene sentido si tienes un JetKVM.",
    ),
    # El estudio (461): el kit `estudio`, no un componente del clon.
    "estudio": Opcional(
        nombre="Estudio",
        ruta="/estudio",
        icono="imagen",
        que_es="Una web aparte donde alguien que no programa habla con Claude Code y revisa su "
               "aplicación con maquetas y capturas. Es un programa aparte: el hub sólo dice si "
               "contesta, qué proyectos tiene y te lleva a él.",
        quien="Sólo tiene sentido si has instalado el kit «estudio».",
    ),
    # El laboratorio de arquitecturas (492): un kit de repositorio privado.
    # El código público lo nombra y no más; ni su dirección ni su código.
    "arquitecturas": Opcional(
        nombre="Laboratorio de arquitecturas",
        ruta="/arquitecturas",
        icono="pilas",
        que_es="Un simulador para practicar arquitecturas serverless, misión a misión, con un "
               "profesor que te las explica usando tu cuenta de Claude. Es un programa aparte: el "
               "hub sólo dice si contesta y te lleva a él.",
        quien="Sólo tiene sentido si te han dado acceso a su repositorio.",
        experimental=True,
    ),
    # La app de gimnasio y comida (499): un kit público con su servicio.
    "gimnasio": Opcional(
        nombre="Gimnasio",
        ruta="/gimnasio",
        icono="pesa",
        que_es="Una app para el teléfono que registra tus series en el gimnasio y lo que comes, también "
               "sin cobertura, y sigue el plan de tu nutriólogo. Es un programa aparte: el hub sólo dice "
               "si contesta y te lleva a ella; lo que registras se queda en ella.",
        quien="Sólo tiene sentido si quieres llevar tu gimnasio o tu comida desde el teléfono.",
        experimental=True,
    ),
}


@dataclass(frozen=True)
class Experimental:
    """Un permiso experimental: qué es y qué concede, dicho en llano.

    No es una herramienta: no tiene pantalla propia ni sale en ningún menú.
    Encendido, una pantalla que ya existe hace algo más (C-0526, decisión 489).
    """

    nombre: str
    que_concede: str


#: La segunda lista cerrada, en el mismo archivo (`"experimentales"`). Lo que
#: no esté aquí no se guarda ni se obedece. Apagadas de fábrica, se encienden
#: sólo desde la PC (`web.opcionales_experimental`) y no se apagan solas.
EXPERIMENTALES: dict[str, Experimental] = {
    "editar-archivos": Experimental(
        nombre="Editar archivos",
        que_concede="En «Archivos» podrás abrir, subir, pegar, renombrar, mover y editar los archivos de las "
                    "carpetas que el hub ya mira: tus proyectos y sus repos. Es lo mismo que podrías hacer con "
                    "el explorador de Windows, y con lo mismo de cuidado: cambiar un archivo de un repo puede "
                    "cambiar lo que hace ese programa. No se abren ni se cambian las llaves (.env, .ssh…), el "
                    "interior de .git ni los proyectos con guardrail «never», y no se borra nada. Desde el "
                    "teléfono pide además la terminal remota abierta, también para leer.",
    ),
}

_cerrojo = threading.Lock()


def archivo() -> Path:
    return config.HUB_HOME / "opcionales.json"


def _leer_clave(ruta: Path, clave: str, validas) -> frozenset[str]:
    """Lo encendido según el archivo; cualquier cosa rara, nada encendido."""
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    lista = datos.get(clave) if isinstance(datos, dict) else None
    if not isinstance(lista, list):
        return frozenset()
    return frozenset(c for c in lista if isinstance(c, str) and c in validas)


def _leer(ruta: Path) -> frozenset[str]:
    return _leer_clave(ruta, "encendidas", OPCIONALES)


def _leer_experimentales(ruta: Path) -> frozenset[str]:
    return _leer_clave(ruta, "experimentales", EXPERIMENTALES)


def encendidas() -> frozenset[str]:
    """Las herramientas encendidas en esta instalación.

    Lo pregunta el raíl en cada pantalla: se recuerda mientras el archivo no
    cambie (`recordar.por_archivo`), y un `frozenset` no hace falta copiarlo.
    """
    return recordar.por_archivo(archivo(), _leer)


def encendida(clave: str) -> bool:
    return clave in encendidas()


def experimentales() -> frozenset[str]:
    """Los permisos experimentales encendidos. Se pregunta en cada petición
    del gestor: recordado mientras el archivo no cambie, como `encendidas`."""
    return recordar.por_archivo(archivo(), _leer_experimentales)


def experimental(clave: str) -> bool:
    return clave in experimentales()


class Ilegible(Exception):
    """`opcionales.json` existe y no se entiende: no se escribe encima."""


def _leer_para_escribir(ruta: Path) -> dict:
    """Lo que hay en el archivo, entero, para escribir encima de ello.

    Al revés que `_leer`, aquí lo raro no vale «apagado»: un archivo que
    existe y no se entiende lo pudo dejar otra versión o una mano, y
    reescribirlo borraría lo que dijera. Se dice y no se toca."""
    try:
        texto = ruta.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"encendidas": []}
    except OSError as exc:
        raise Ilegible(f"no se puede leer {ruta}: {exc}") from exc
    try:
        datos = json.loads(texto)
    except ValueError as exc:
        raise Ilegible(f"{ruta} no es un JSON que se entienda; arréglalo o bórralo") from exc
    if not isinstance(datos, dict):
        raise Ilegible(f"{ruta} no tiene la forma de siempre; arréglalo o bórralo")
    for clave in ("encendidas", "experimentales"):
        lista = datos.get(clave, [])
        if not isinstance(lista, list) or not all(isinstance(c, str) for c in lista):
            raise Ilegible(f"{ruta} no tiene la forma de siempre; arréglalo o bórralo")
    return datos


def poner(clave: str, encendida: bool) -> frozenset[str]:
    """Enciende o apaga una herramienta de la lista y devuelve lo encendido.

    Una clave fuera de `OPCIONALES` lanza `ValueError`, y un archivo que
    existe y no se entiende, `Ilegible`: en los dos casos no se escribe nada.
    Lo que el archivo diga y esta versión no conozca —otra herramienta, otra
    clave— se conserva tal cual. Se escribe aparte, se lleva al disco y se
    renombra: un corte a mitad deja el archivo de antes, nunca uno a medias.
    """
    if clave not in OPCIONALES:
        raise ValueError(f"no hay ninguna herramienta opcional «{clave}»")
    return _poner_en("encendidas", clave, encendida, OPCIONALES)


def poner_experimental(clave: str, encendida: bool) -> frozenset[str]:
    """Como `poner`, para la lista de `EXPERIMENTALES` (C-0526). Quién puede
    encenderlo —sólo desde la PC— lo decide la ruta web, no esto."""
    if clave not in EXPERIMENTALES:
        raise ValueError(f"no hay ningún permiso experimental «{clave}»")
    return _poner_en("experimentales", clave, encendida, EXPERIMENTALES)


def _poner_en(lista_de: str, clave: str, encendida: bool, validas) -> frozenset[str]:
    with _cerrojo:
        ruta = archivo()
        # En fresco y no por `encendidas`: lo que se escribe parte del disco.
        datos = _leer_para_escribir(ruta)
        lista = [c for c in datos.get(lista_de, []) if c != clave]
        if encendida:
            lista.append(clave)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        aparte = ruta.with_name(ruta.name + ".tmp")
        with aparte.open("w", encoding="utf-8") as f:
            f.write(json.dumps({**datos, lista_de: sorted(set(lista))}, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        aparte.replace(ruta)
    return frozenset(c for c in lista if c in validas)
