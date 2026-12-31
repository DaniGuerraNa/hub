"""El propio hub como fuente (definición 1.3): las reuniones grabadas.

🔴 Las notas de los slots ya no entran (decisión 512): son del dueño y no las
lee ningún agente. Las copias que dejó la versión anterior las borra
`memoria.conectar`.

Va primero porque no pide nada: ni cuentas, ni llaves, ni salir de la máquina
para leer. Lo vivo —qué sesiones hay, qué proyectos— no se copia aquí: lo
consulta el modelo en el momento con las herramientas del hub
(`herramientas.py`), porque guardarlo sería guardar algo que caduca en 20 s.

Una reunión es **un evento**: título, resumen, decisiones, tareas y la
transcripción entera. Se mete cuando ya tiene resumen: antes, la transcripción
sola no dice quién dijo qué ni qué quedó.
"""

from __future__ import annotations

import json
import re
from datetime import date, timedelta

from ... import reuniones, reuniones_proceso
from ..piezas import Evento, Fuente

# Una reunión de dos horas son ~20 000 palabras; más que esto no ayuda a
# buscar y engorda la base.
TOPE_TRANSCRIPCION = 60_000


def _lista(valor) -> list:
    return valor if isinstance(valor, list) else []


def _cuando_absoluto(cuando: str, dia: date | None) -> str:
    """«hoy» y «mañana» de una tarea, con su fecha (C-0566): el triaje lee la
    reunión días después, y «(Hoy)» sin más se volvía un pendiente sin plazo
    o con el plazo del día en que lo leía. Lo demás, tal cual."""
    if dia is None:
        return cuando
    bajo = cuando.lower()
    if re.search(r"\bhoy\b", bajo):
        fecha = dia
    elif re.search(r"\bpasado mañana\b", bajo):
        fecha = dia + timedelta(days=2)
    elif re.match(r"\s*mañana\b", bajo):
        fecha = dia + timedelta(days=1)
    else:
        return cuando
    return f"{cuando}, {fecha.isoformat()}"


def _texto_reunion(det: dict, dia: date | None = None) -> str:
    """`dia`: el de la reunión, en su hora local, para escribir «hoy» y
    «mañana» como fecha antes de que lo lea el modelo."""
    res = det.get("resumen") or {}
    partes = [res.get("titulo") or "", res.get("resumen") or ""]
    if _lista(res.get("decisiones")):
        partes.append("Decisiones: " + "; ".join(map(str, res["decisiones"])))
    tareas = []
    for t in _lista(res.get("tareas")):
        if isinstance(t, dict):
            tareas.append(f"{t.get('quien') or '?'}: {t.get('que') or ''}"
                          + (f" ({_cuando_absoluto(str(t['cuando']), dia)})" if t.get("cuando") else ""))
    if tareas:
        partes.append("Tareas: " + "; ".join(tareas))
    if _lista(res.get("para_mi")):
        partes.append("Para mí: " + "; ".join(map(str, res["para_mi"])))
    if _lista(res.get("preguntas_abiertas")):
        partes.append("Preguntas abiertas: " + "; ".join(map(str, res["preguntas_abiertas"])))
    frases = [f"{s.get('quien') or ''}: {s.get('texto') or ''}" for s in _lista(det.get("transcripcion"))
              if isinstance(s, dict)]
    if frases:
        partes.append("Transcripción:\n" + "\n".join(frases)[:TOPE_TRANSCRIPCION])
    return "\n\n".join(p for p in partes if p.strip())


def clave_reunion(id_: str) -> str:
    """El `id_externo` con que una reunión entra en la memoria. Aparte porque
    la reunión cierra sus compromisos buscando su evento por él (C-0380):
    escrito en dos sitios, el día que cambiara uno el botón no encontraría nada."""
    return f"reunion:{id_}"


def _fecha_de_id(id_: str) -> str:
    # Los ids de Reuniones son `AAAAMMDD-HHMMSS`, en hora local de quien graba;
    # en la memoria todo va en UTC para poder ordenar fuentes distintas juntas.
    from ..tiempo import a_utc
    return a_utc(f"{id_[0:4]}-{id_[4:6]}-{id_[6:8]}T{id_[9:11]}:{id_[11:13]}:{id_[13:15]}")


def _dia_de_id(id_: str) -> date | None:
    """El día de la reunión en la hora de quien graba (su id empieza por
    `AAAAMMDD`), o None si el id no lo trae."""
    try:
        return date(int(id_[0:4]), int(id_[4:6]), int(id_[6:8]))
    except (TypeError, ValueError):
        return None


class FuenteHub(Fuente):
    id = "hub"
    nombre = "El hub"
    descripcion = "Reuniones grabadas con su resumen."
    intervalo = 120

    def conversaciones(self) -> list[str]:
        return ["reuniones"]

    def leer(self, cursor: str, ajustes: dict) -> tuple[list[Evento], str]:
        """El cursor guarda lo justo para no releer, acotado: las reuniones
        vistas de entre las que aún lista Reuniones. Repetir algo no duplica,
        porque la memoria ignora un evento que ya tiene (`UNIQUE (fuente,
        id_externo)`). Las huellas de notas de slot de antes (`slots`) se
        sueltan al reescribirlo."""
        previo = json.loads(cursor) if cursor else {}
        if isinstance(previo, list):  # el formato viejo: una lista de claves
            previo = {"reuniones": [c.split(":", 1)[1] for c in previo if c.startswith("reunion:")]}
        vistas = set(previo.get("reuniones") or [])
        eventos = self._reuniones(vistas)
        return eventos, json.dumps({"reuniones": sorted(vistas)})

    def _reuniones(self, vistas: set) -> list[Evento]:
        out = []
        try:
            lista = reuniones.lista(200)
        except (OSError, ValueError):
            return []
        # Sólo se recuerdan las que siguen en la lista: las que salen de ella ya
        # no pueden volver a leerse, y recordarlas era lo que hacía crecer el cursor.
        vistas &= {r["id"] for r in lista}
        for r in lista:
            if r["id"] in vistas or not r.get("terminada"):
                continue
            # Sin contarla como vista: si luego se permite, se lee (550).
            if not reuniones_proceso.puede_leerla(r["id"], r["reservada"]):
                continue
            try:
                det = reuniones.detalle(r["id"])
            except (OSError, ValueError):
                continue
            if not det.get("resumen"):
                continue
            out.append(Evento(fuente=self.id, id_externo=clave_reunion(r["id"]), fecha=_fecha_de_id(r["id"]),
                              conversacion="reuniones", autor="Reunión",
                              texto=_texto_reunion(det, _dia_de_id(r["id"])), enlace=f"/reuniones/{r['id']}"))
            vistas.add(r["id"])
        return out


FUENTE = FuenteHub()
