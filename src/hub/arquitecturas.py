"""El laboratorio de arquitecturas visto desde el hub: si contesta y dónde se abre (decisión 492).

El laboratorio es un programa aparte —el kit `lab-arquitecturas`, de un
repositorio privado que cada instalación declara (`kits.declarar_propio`),
con su unidad de usuario y su web sólo en 127.0.0.1— donde se practican
arquitecturas serverless contra un simulador, con un profesor que explica cada
misión. Como con el estudio (461), el hub **sólo apunta**: le hace una pregunta
GET a loopback por el cliente común (`consulta_local`), con su plazo, y enseña
el enlace para abrirlo en una pestaña aparte.

🔴 Lo que esto no hace, y no debe hacer nunca:

- **Un POST al laboratorio.** Las misiones y el profesor son de la persona,
  en su pantalla: el hub no tiene botón para nada de eso.
- **Hacer de proxy** de su web ni embeberla: la puerta de `/acceso` no la
  cubre (regla dura 8), y dentro lanza `claude`. Se abre en la PC donde corre
  y en ningún otro sitio. La dirección es literal.
- **Llamar al profesor.** Es del kit (`claude -p` con la cuenta de quien lo
  usa); el hub sólo dice si lo tiene.
- **Dejar pasar lo que no está en su lista.** De su salud, sólo `vivo`, la
  versión y si el profesor tiene `claude`, y sólo si `programa` es el suyo: en
  su puerto puede contestar otro programa.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import consulta_local, kits

#: Ni el del estudio ni el del puente; ni el de la copia de desarrollo del
#: laboratorio, que escucha en el suyo. El mismo que usa su `install.sh` si
#: no se le dice otro, aunque el encargo se lo dice siempre.
PUERTO_POR_OMISION = 8799
#: Dónde se cambia el puerto, si escucha en otro.
VARIABLE_PUERTO = "ARQUITECTURAS_PUERTO"
#: Cuánto se espera como mucho a que conteste.
ESPERA_S = 0.8
#: Lo más que se lee de su salud: son tres claves.
TOPE_SALUD = 4 * 1024

#: El id del kit en el catálogo, y lo que su salud dice de sí mismo.
KIT = "lab-arquitecturas"
PROGRAMA = "lab-arquitecturas"

#: Lo único que sale de aquí.
CLAVES = ("vivo", "motivo", "version", "profesor")
#: Cómo está el profesor, lista cerrada: con `claude` explica; sin él, el
#: laboratorio enseña sólo sus guías escritas.
PROFESOR = {"listo": "El profesor está listo: usa tu cuenta de Claude",
            "sin-claude": "Sin Claude Code: el profesor no explica, sólo hay guías escritas"}

_VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,31}")


def puerto() -> int:
    """`ARQUITECTURAS_PUERTO` si es un puerto; si no, el de siempre."""
    return consulta_local.puerto(VARIABLE_PUERTO, PUERTO_POR_OMISION)


def direccion() -> str:
    """Dónde se abre el laboratorio, en la PC donde corre."""
    return f"http://{consulta_local.ANFITRION}:{puerto()}"


def _profesor(valor: object) -> str | None:
    """Su `profesor.claude`, verdadero o falso → `listo` o `sin-claude`; lo
    demás, no se sabe."""
    if isinstance(valor, dict) and isinstance(valor.get("claude"), bool):
        return "listo" if valor["claude"] else "sin-claude"
    return None


def estado(espera: float = ESPERA_S) -> dict[str, Any]:
    """Cómo está el laboratorio: `vivo`, `motivo`, `version` y `profesor`.
    Nunca lanza, y no tarda más que `espera`."""
    salida: dict[str, Any] = {"vivo": False, "motivo": None}
    try:
        salud = consulta_local.pedir_json(puerto(), "/api/salud", espera, TOPE_SALUD)
    except consulta_local.NoContesta as exc:
        return {**salida, "motivo": exc.motivo}
    # Su salud trae `programa`, `version` y `profesor`, sin `vivo`: contestar
    # con su `programa` es estar vivo.
    if not isinstance(salud, dict) or salud.get("programa") != PROGRAMA:
        return {**salida, "motivo": "contesta otro programa, no el laboratorio"}
    salida["vivo"] = True
    version = salud.get("version")
    if isinstance(version, str) and _VERSION.fullmatch(version):
        salida["version"] = version
    profesor = _profesor(salud.get("profesor"))
    if profesor:
        salida["profesor"] = profesor
    return salida


def en_catalogo() -> bool:
    """Si este hub sabe de dónde traer el kit: su repositorio es privado y lo
    declara cada instalación, así que de fábrica no."""
    return kits.en_catalogo(KIT)


def version_nueva(corre: str | None) -> str | None:
    """La última publicada si es más nueva que la que corre; si no, None."""
    return kits.version_nueva(KIT, corre)


def kit() -> Path | None:
    """Dónde está instalado el kit, la versión más alta; None si no está."""
    return kits.resolver(KIT)
