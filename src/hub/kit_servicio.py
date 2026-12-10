"""Lo común de los kits con servicio que el hub sólo mira: su salud (decisión 500).

El laboratorio de arquitecturas (492) y el gimnasio (499) son programas aparte,
de su kit, con su unidad de usuario y su web sólo en 127.0.0.1. El hub les hace
la misma pregunta —`GET /api/salud` a loopback por `consulta_local`, con su
plazo— y deja pasar lo mismo: que contesta el programa que dice ser él, su
versión y el puerto de su segundo socket, el de fuera (493). Cada uno añade
sus claves, de lista cerrada, con su propio validador (`claves_extra`): el
profesor del laboratorio, si la app del gimnasio tiene `claude`.

Módulo hoja: no sabe de ningún kit en concreto. Los suyos (`arquitecturas.py`,
`gimnasio.py`) dicen su programa, su puerto y qué más dejan pasar.

🔴 Lo que esto no hace, para ninguno: un POST, hacer de proxy de su web,
embeberla, ni dejar pasar una clave que no esté en su lista.
"""

from __future__ import annotations

import re
from typing import Any, Callable

from . import consulta_local

#: Cuánto se espera como mucho a que conteste.
ESPERA_S = 0.8
#: Lo más que se lee de una salud: son unas pocas claves.
TOPE_SALUD = 4 * 1024

_VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,31}")


def puerto_de_fuera(valor: object, de_casa: int) -> int | None:
    """Su `fuera.puerto` si es un puerto (1-65535, entero de verdad: ni texto
    ni booleano); lo demás no pasa. Va a un enlace: nada más que un número.

    🔴 Nunca el de casa: es el que se publica en la red privada, y el socket de
    casa no pregunta por el aparato (493)."""
    if isinstance(valor, dict):
        n = valor.get("puerto")
        if isinstance(n, int) and not isinstance(n, bool) and 1 <= n <= 65535 and n != de_casa:
            return n
    return None


def estado(programa: str, puerto: int, claves_extra: dict[str, Callable[[object], Any]] | None = None,
           espera: float = ESPERA_S) -> dict[str, Any]:
    """Cómo está: `vivo`, `motivo`, `version`, `fuera` y, de `claves_extra`,
    lo que su validador devuelva distinto de None. Vivo sólo si contesta con
    su `programa`: en su puerto puede contestar otro. Nunca lanza, y no tarda
    más que `espera`."""
    salida: dict[str, Any] = {"vivo": False, "motivo": None}
    try:
        salud = consulta_local.pedir_json(puerto, "/api/salud", espera, TOPE_SALUD)
    except consulta_local.NoContesta as exc:
        return {**salida, "motivo": exc.motivo}
    if not isinstance(salud, dict) or salud.get("programa") != programa:
        return {**salida, "motivo": "contesta otro programa, no el que se espera"}
    salida["vivo"] = True
    version = salud.get("version")
    if isinstance(version, str) and _VERSION.fullmatch(version):
        salida["version"] = version
    for clave, validar in (claves_extra or {}).items():
        valor = validar(salud.get(clave))
        if valor is not None:
            salida[clave] = valor
    fuera = puerto_de_fuera(salud.get("fuera"), puerto)
    if fuera:
        salida["fuera"] = fuera
    return salida
