"""Reuniones para Claude: qué reunión grabada comparte la persona con el Claude del puente (decisión 494 del hub).

Las reuniones son de otras personas, y la sesión de Claude tiene negada su
carpeta (decisión 443 del hub): eso no cambia. Lo que cambia es que **ella**
elige, en la pantalla del puente, qué reunión puede leer Claude y qué partes
—la transcripción, el resumen, las fotos de la pantalla—. El audio, nunca:
Claude Code no lo puede escuchar, y la transcripción es ese audio en texto.

Lo que elige queda en `compartida.json`, dentro de la carpeta de la reunión,
y vale hasta que ella lo quite: Claude la consulta las veces que quiera sin
volver a preguntar. Ese archivo lo escribe sólo el servicio del puente, desde
la petición de la persona (`POST /api/reuniones/{id}/compartir`, con `Origin`);
lo lee y lo comprueba sólo el hub, que es quien sirve el texto. El puente no
lee nunca la transcripción ni el resumen: le pregunta al hub
(`movil.al_hub`), y Claude le pregunta al puente (`leer_reunion`).

Claude puede pedirla (`pedir_reunion`): eso abre el panel en la pantalla del
puente con su motivo. Un pedido a la vez, sólo en memoria; uno nuevo
sustituye al anterior.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from . import reunion

#: Lo que se puede compartir, en este orden. Lista cerrada: lo demás (el audio
#: incluido) se ignora.
PARTES = ("transcripcion", "resumen", "fotos")
#: El id de una reunión del puente: el de su carpeta (`reunion.Grabacion`).
ID = re.compile(r"\d{8}-\d{6}-kvm")
ARCHIVO = "compartida.json"
#: Lo que se le enseña a la persona del motivo de Claude, como mucho.
MOTIVO_MAX = 300


class NoExiste(LookupError):
    """No hay una reunión del puente con ese id."""


def valido(id_: str) -> bool:
    return isinstance(id_, str) and ID.fullmatch(id_) is not None


def carpeta(id_: str) -> Path:
    """La carpeta de la reunión, si el id tiene su forma y existe. Por la forma
    primero: un id con `..` o `/` no llega a formar una ruta."""
    if not valido(id_):
        raise NoExiste("ese id no es el de una reunión del puente (AAAAMMDD-HHMMSS-kvm)")
    d = reunion.raiz() / id_
    if not d.is_dir():
        raise NoExiste("no existe esa reunión en el puente")
    return d


def filtrar(partes) -> list[str]:
    """Las partes de la lista cerrada que vienen en `partes`, en su orden y sin repetir."""
    if not isinstance(partes, (list, tuple, set, frozenset)):
        return []
    pedidas = {p for p in partes if isinstance(p, str)}
    return [p for p in PARTES if p in pedidas]


def poner(id_: str, partes) -> list[str]:
    """Escribe lo que la persona comparte de esta reunión, o lo quita con una lista
    vacía. Atómico (`.tmp` y `replace`): el hub nunca lee un archivo a medias.
    Devuelve las partes que quedaron."""
    d = carpeta(id_)
    quedan = filtrar(partes)
    ruta = d / ARCHIVO
    if not quedan:
        ruta.unlink(missing_ok=True)
        return []
    tmp = ruta.with_suffix(".tmp")
    tmp.write_text(json.dumps({"partes": quedan, "cuando": int(time.time())}), encoding="utf-8")
    tmp.replace(ruta)
    return quedan


def compartidas(reuniones: list) -> list[dict]:
    """De la lista del hub, sólo las que tienen algo compartido: es lo único que
    Claude ve sin id."""
    salida = []
    for r in reuniones if isinstance(reuniones, list) else []:
        if isinstance(r, dict) and valido(r.get("id")) and filtrar(r.get("partes")):
            salida.append({k: r.get(k) for k in ("id", "titulo", "fecha", "duracion_s", "estado")}
                          | {"partes": filtrar(r.get("partes"))})
    return salida


def limpiar_motivo(motivo) -> str:
    """El motivo de Claude en una línea y con tope: lo lee la persona en el panel
    (que lo pinta como texto, nunca como HTML)."""
    texto = re.sub(r"\s+", " ", str(motivo or "")).strip()
    return texto[:MOTIVO_MAX]


# ── el pedido de Claude (uno a la vez, sólo en memoria) ─────────────────────
ESTADOS = ("abierto", "guardado", "descartado", "sustituido")


@dataclass
class Pedido:
    motivo: str
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:12])
    desde: float = field(default_factory=time.time)
    estado: str = "abierto"
    hasta: float | None = None

    def publico(self) -> dict:
        return {"id": self.id, "motivo": self.motivo, "desde": round(self.desde, 1), "estado": self.estado,
                "hasta": round(self.hasta, 1) if self.hasta else None}


class Pedidos:
    """El pedido de Claude en curso, si lo hay. Uno nuevo sustituye al anterior:
    el panel enseña un solo motivo, y quien esperaba el viejo se entera por su id."""

    def __init__(self):
        self.actual: Pedido | None = None

    def abrir(self, motivo) -> Pedido:
        texto = limpiar_motivo(motivo)
        if not texto:
            raise ValueError("di para qué quieres la reunión (motivo): es lo que ella lee antes de elegir")
        if self.actual and self.actual.estado == "abierto":
            self.actual.estado, self.actual.hasta = "sustituido", time.time()
        self.actual = Pedido(texto)
        return self.actual

    def cerrar(self, id_: str, como: str) -> Pedido:
        """Ella guardó o lo descartó. Sólo el abierto, y por su id: uno que ya se
        sustituyó no se cierra por equivocación desde una pestaña vieja."""
        if como not in ("guardado", "descartado"):
            raise ValueError("«como» va como «guardado» o «descartado»")
        p = self.actual
        if p is None or p.id != id_ or p.estado != "abierto":
            raise NoExiste("ese pedido ya no está abierto")
        p.estado, p.hasta = como, time.time()
        return p

    def de(self, id_: str) -> dict:
        """Cómo está el pedido `id_` para quien lo espera: si ya no es el actual,
        es que otro lo sustituyó."""
        p = self.actual
        if p is None or p.id != id_:
            return {"id": id_, "estado": "sustituido"}
        return p.publico()

    def abierto(self) -> dict | None:
        p = self.actual
        return p.publico() if p and p.estado == "abierto" else None
