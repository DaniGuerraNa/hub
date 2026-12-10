"""La app de gimnasio y comida, vista desde el hub (decisión 499).

Es un programa aparte, del kit público `registro-gym`, con su servicio de
usuario y su web sólo en 127.0.0.1, en dos sockets (493): el de casa, que
nunca se publica, y el de fuera, que pregunta al hub por el aparato
(`/api/acceso/aparato`). El hub sólo enciende la herramienta, le pregunta si
contesta (`GET /api/salud` por `kit_servicio`, 500) y lleva a su web: no
importa nada de ella ni ella del hub, y lo que registra —series, comidas, el
plan del nutriólogo— vive en su carpeta de datos, nunca en `HUB_HOME` ni en
`hub.db`.

De su salud pasan sólo `vivo`, `version`, `fuera` (su segundo puerto, nunca
el de casa) y `estimador`: si tiene Claude Code para estimar y leer el plan. 🔴 Nada de un
POST, de hacer de proxy de su web ni de leer sus datos.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import consulta_local, kit_servicio, kits

#: El de su `install.sh` si no se le dice otro: ni el del estudio, ni el del
#: puente, ni el del laboratorio.
PUERTO_POR_OMISION = 8790
#: Dónde se cambia el puerto, si escucha en otro. El mismo nombre que lee la
#: app: el hub y ella hablan del mismo número.
VARIABLE_PUERTO = "REGISTRO_GYM_PUERTO"
ESPERA_S = kit_servicio.ESPERA_S

#: El id del kit en el catálogo, y lo que su salud dice de sí misma.
KIT = "registro-gym"
PROGRAMA = "registro-gym"

#: Lo único que sale de aquí.
CLAVES = ("vivo", "motivo", "version", "estimador", "fuera")
#: Si la app tiene con qué estimar (Claude Code), lista cerrada: sin él
#: registra igual, pero no estima ni lee el plan.
ESTIMADOR = {"listo": "Estima calorías y lee el plan con tu cuenta de Claude",
          "sin-claude": "Sin Claude Code: registra igual, pero no estima calorías ni lee el plan"}


def puerto() -> int:
    """`REGISTRO_GYM_PUERTO` si es un puerto; si no, el de siempre."""
    return consulta_local.puerto(VARIABLE_PUERTO, PUERTO_POR_OMISION)


def direccion() -> str:
    """Dónde se abre la app, en la PC donde corre."""
    return f"http://{consulta_local.ANFITRION}:{puerto()}"


def _estimador(valor: object) -> str | None:
    """Su `estimador`, verdadero o falso → `listo` o `sin-claude`; lo demás, no se sabe."""
    if isinstance(valor, bool):
        return "listo" if valor else "sin-claude"
    return None


def estado(espera: float = ESPERA_S) -> dict[str, Any]:
    """Cómo está: `vivo`, `motivo`, `version`, `estimador` y `fuera`
    (`kit_servicio.estado`). Nunca lanza, y no tarda más que `espera`."""
    datos = kit_servicio.estado(PROGRAMA, puerto(), {"estimador": _estimador}, espera)
    if datos["motivo"] == "contesta otro programa, no el que se espera":
        datos["motivo"] = "contesta otro programa, no la app de gimnasio"
    return datos


def en_catalogo() -> bool:
    """Si este hub sabe de dónde traer el kit: está en el `kits.yml` del hub."""
    return kits.en_catalogo(KIT)


def version_nueva(corre: str | None) -> str | None:
    """La última publicada si es más nueva que la que corre; si no, None."""
    return kits.version_nueva(KIT, corre)


def kit() -> Path | None:
    """Dónde está instalado el kit, la versión más alta; None si no está."""
    return kits.resolver(KIT)
