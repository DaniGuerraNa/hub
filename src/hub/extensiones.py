"""Lo que sólo tiene el hub de quien lo mantiene, y no viaja al producto (C-0510 c, decisión 477).

Hay cosas que el hub del autor hace y el de nadie más: recoger los informes de
fallos que mandan los otros hubs y agruparlos (`/informes`). No son del
producto —quien instala el hub no recibe informes de nadie—, y escribirlas
dentro de él con un «si soy el autor» las publicaría igual, con el código que
habla con su servidor.

Así que viven aparte, en `src/hub/especial/`, `src/hub/templates/especial/`,
`scripts/informes-web/` y `scripts/especial/`, todas en
`publicacion.EXCLUIDOS`, y entran por aquí: el hub pregunta a `cargar()` qué
rutas, qué pasos del ciclo lento y qué enlaces añadir.

🔴 **En el producto, `cargar()` devuelve todo vacío y nunca lanza.** Allí
`hub.especial` no existe, y eso es lo normal, no un fallo. Si existe y está
roto, se dice en voz alta (regla dura 21) y también devuelve vacío: lo del
autor no puede tumbar el hub.
"""

from __future__ import annotations

import importlib
import sys
from collections.abc import Callable
from dataclasses import dataclass

PAQUETE = "hub.especial"


@dataclass(frozen=True)
class Extensiones:
    #: `APIRouter`s que se añaden a la web. Pasan por la misma puerta y el
    #: mismo `Origin` que el resto (`web._la_puerta`).
    rutas: tuple = ()
    #: `(clave, función)` que corren en el ciclo lento, cada una en su `try`.
    ciclos: tuple[tuple[str, Callable], ...] = ()
    #: `(texto, ruta)` que la Guía enseña en «Informes de fallos».
    enlaces: tuple[tuple[str, str], ...] = ()


VACIAS = Extensiones()


def cargar() -> Extensiones:
    """Las del hub de quien lo mantiene, o `VACIAS`. Nunca lanza."""
    try:
        modulo = importlib.import_module(PAQUETE)
    except ModuleNotFoundError as exc:
        if exc.name == PAQUETE:
            return VACIAS   # el producto: no está, y es lo normal
        print(f"[extensiones] {PAQUETE} no carga: {exc}", file=sys.stderr, flush=True)
        return VACIAS
    except Exception as exc:  # noqa: BLE001 — lo del autor no tumba el hub
        print(f"[extensiones] {PAQUETE} no carga: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        return VACIAS
    try:
        hechas = modulo.extensiones()
    except Exception as exc:  # noqa: BLE001
        print(f"[extensiones] {PAQUETE}.extensiones() falló: {type(exc).__name__}: {exc}",
              file=sys.stderr, flush=True)
        return VACIAS
    return hechas if isinstance(hechas, Extensiones) else VACIAS
