"""El control «sólo navegar»: lo que Claude puede hacer en el Mac cuando se lo piden desde el teléfono (decisión 473 del hub).

Con el control normal (`Control.dar`) Claude teclea lo que haga falta y la
persona está delante. Desde el teléfono no lo está, y lo que pidió es mirar:
«entra a Teams y mira si tengo algo», «léeme la agenda». Así que en este
alcance **sólo se navega**, y se impone en el embudo de cada acción
(`Motor._pulsar` y `Motor.clic`), no en las instrucciones de Claude:

- **Teclas:** flechas, avance y retroceso de página, inicio y fin, Escape, y
  Cmd+1…9 (las vistas de Teams: Actividad, Chat, Calendario…). Nunca Enter,
  ni espacio, ni una letra, ni texto, ni Tab, ni otro atajo.
- **Clic:** sólo izquierdo, sencillo, y sólo dentro del icono de Teams que la
  persona marcó en Ajustes para la vigilancia, que no puede pasar de
  `ICONO_MAX` de lado: trae Teams al frente y no envía, ni se une, ni
  contesta nada. Ningún otro clic.
- **Rueda y mover el puntero:** sí; no activan nada.

Un clic en «Enviar» o en «Unirse» no se evita mirando la pantalla con un
OCR, que puede fallar: no hay clics fuera del icono, y ya. Por eso no se puede
abrir una conversación concreta: se mira lo que Teams enseña en sus vistas.
"""

from __future__ import annotations

from . import hid

#: El lado más grande, en píxeles del Mac, de la zona del icono de Teams: el clic
#: cae en cualquier punto de ella, así que no puede tapar nada más (un icono
#: del Dock mide ~48-128 px; con margen para el globo, 160).
ICONO_MAX = 160

TECLAS_SUELTAS = ("up", "down", "left", "right", "pageup", "pagedown", "home", "end", "escape")
#: Cmd+1…9: las vistas de la barra de Teams.
CON_CMD = tuple(str(i) for i in range(1, 10))

PERMITIDAS: frozenset[hid.Pulsacion] = frozenset(
    [hid.combinacion(t) for t in TECLAS_SUELTAS] + [hid.combinacion(f"cmd+{n}") for n in CON_CMD])


class FueraDeAlcance(PermissionError):
    """Lo que se pidió no es navegar."""


def comprobar_tecla(p: hid.Pulsacion) -> None:
    if p not in PERMITIDAS:
        raise FueraDeAlcance(
            f"{p}: desde el teléfono sólo se navega (flechas, página, inicio/fin, Escape y Cmd+1…9). "
            "Nada de Enter, texto ni otros atajos.")


def comprobar_clic(x: int, y: int, boton: str, doble: bool, zonas: list[tuple[int, int, int, int]]) -> None:
    if boton != "izquierdo" or doble:
        raise FueraDeAlcance("desde el teléfono sólo hay clic izquierdo y sencillo, en el icono de Teams")
    if not any(zx <= x < zx + zw and zy <= y < zy + zh for zx, zy, zw, zh in zonas):
        raise FueraDeAlcance(
            f"({x}, {y}) no está en el icono de Teams que marcó la persona: desde el teléfono no se hace "
            "clic en nada más (ni enviar, ni unirse, ni contestar). Navega con Cmd+1…9 y las flechas.")


def zonas_de(ajustes: dict) -> list[tuple[int, int, int, int]]:
    """Donde se puede hacer clic: el icono de Teams de la vigilancia, si está marcado."""
    z = (ajustes.get("vigilancia") or {}).get("insignia")
    if isinstance(z, (list, tuple)) and len(z) == 4 and all(isinstance(v, int) for v in z) \
            and 0 < z[2] <= ICONO_MAX and 0 < z[3] <= ICONO_MAX:
        return [tuple(z)]
    return []
