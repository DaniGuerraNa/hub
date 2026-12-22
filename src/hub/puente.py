"""El Puente KVM visto desde el hub: si contesta, y poco más (decisión 438).

El puente es un programa aparte —su repo, su servicio `puente-kvm`, su web
sólo en 127.0.0.1— que teclea en un Mac de otra persona a través de un JetKVM.
El hub no lo funde ni lo envuelve: **sólo apunta**. Pregunta si contesta, con
un GET a loopback que tarda como mucho `ESPERA_S`, y enseña el enlace para
abrirlo en una pestaña aparte.

🔴 Lo que esto no hace, y no debe hacer nunca:

- **Un POST al puente.** Dar el control a Claude, parar y aprobar un cambio
  son de la persona, en la pantalla del puente: el hub no tiene botón para
  nada de eso.
- **Leer su archivo de entorno**, donde vive la contraseña del JetKVM (regla
  dura 5). Ni para saber si está puesta.
- **Hacer de proxy** de su web o de su terminal (regla dura 8). En la PC donde
  corre se abre por su dirección, literal, nunca sacada de la petición; desde
  otro aparato, por el puerto del teléfono del puente, que tiene su propia
  puerta y le pregunta al hub por el aparato (decisiones 472 y 522).
- **Dejar pasar lo que lee del Mac.** Su `/api/estado` trae la tarea, las
  lecturas y los cambios con sus descripciones, que es trabajo de otra
  persona. De aquí sólo salen las claves de `CLAVES`, y cada una de una lista
  cerrada o recortada.

La pregunta la hace `consulta_local`, el cliente común de los programas
aparte (decisión 461): un GET HTTP/1.0 por un socket propio, con un plazo
absoluto y un tope de bytes.

**La segunda pregunta, `novedades`** (decisión 471): si el puente ve el Mac y
si apareció algo nuevo en Teams, para los avisos del secretario
(`secretario.disparadores.por_puente`). Es la única que se hace fuera de
/puente, y sólo con un aviso del puente encendido: de lo que contesta sólo
pasa por qué no ve el Mac (lista cerrada), cuántas novedades hay y, de cada
una, su zona y —si la persona eligió esa lista en el puente— de quién es.
Nunca lo que dice el aviso.
"""

from __future__ import annotations

import re
from typing import Any

from . import consulta_local

PUERTO_POR_OMISION = 8794
#: Cuánto se espera como mucho a que conteste, en total.
ESPERA_S = 0.8
#: Lo más que se lee de su estado. Trae diez lecturas y diez cambios: sobra.
TOPE_BYTES = 256 * 1024

_ANFITRION = consulta_local.ANFITRION

#: Lo único que sale de aquí. `movil`: qué deja hacer desde otro aparato y por
#: qué puerto (`_movil`, decisiones 472 y 522).
CLAVES = ("vivo", "aparato", "conectado", "control", "motivo", "version", "movil")

#: Con qué está conectado, por su `tipo`. Otro tipo no se nombra.
APARATOS = {"jetkvm": "JetKVM", "simulador": "Mac simulado (sin aparato)"}

#: Quién tiene el teclado del Mac, por su `modo`.
CONTROLES = {
    "libre": "La persona: Claude no puede tocar el Mac",
    "claude": "Claude, porque la persona se lo dio",
    "parado": "Nadie: alguien pulsó Parar",
}

#: Por qué no llega al aparato, para quien mira desde otro aparato. El detalle
#: —el fallo al conectar, que con un JetKVM puede llevar su dirección en la
#: red de casa— se queda en la PC donde corre (`para_fuera`).
SIN_APARATO = "no está conectado al aparato"
SIN_APARATO_DESDE_FUERA = "no está conectado al aparato; el detalle, en la PC donde corre"

_VERSION = re.compile(r"[0-9][0-9A-Za-z.+-]{0,31}")
MOTIVO_MAX = 160


def puerto() -> int:
    """`PUENTE_PUERTO` si es un puerto; si no, el de siempre."""
    return consulta_local.puerto("PUENTE_PUERTO", PUERTO_POR_OMISION)


def direccion() -> str:
    """Dónde se abre el puente, en la PC donde corre."""
    return f"http://{_ANFITRION}:{puerto()}"


def _sin_estado(motivo: str) -> dict[str, Any]:
    return {"vivo": False, "aparato": None, "conectado": None, "control": None, "motivo": motivo}


def _recortar(texto: object) -> str | None:
    return consulta_local.recortar(texto, MOTIVO_MAX)


def _filtrar(datos: dict) -> dict[str, Any]:
    """Del estado entero del puente, sólo lo de `CLAVES` y de listas cerradas."""
    disp = datos.get("dispositivo") if isinstance(datos.get("dispositivo"), dict) else {}
    ctl = datos.get("control") if isinstance(datos.get("control"), dict) else {}
    tipo, modo = disp.get("tipo"), ctl.get("modo")
    conectado = disp.get("conectado") if isinstance(disp.get("conectado"), bool) else None
    motivo = None
    if conectado is False:
        # Por qué no llega al aparato: el fallo al conectar y, si no lo hay, lo
        # que dice el aparato (con un JetKVM real, un «sin conectar» que no
        # explica nada). Es diagnóstico, no lo que se leyó del Mac.
        motivo = (_recortar(datos.get("error_conexion")) or _recortar(disp.get("motivo"))
                  or SIN_APARATO)
    salida: dict[str, Any] = {
        "vivo": True,
        "aparato": tipo if tipo in APARATOS else None,
        "conectado": conectado,
        "control": modo if modo in CONTROLES else None,
        "motivo": motivo,
    }
    version = datos.get("version")
    if isinstance(version, str) and _VERSION.fullmatch(version):
        salida["version"] = version
    movil = _movil(datos.get("movil"))
    if movil:
        salida["movil"] = movil
    return salida


def _movil(m: object) -> dict[str, Any] | None:
    """Lo que el puente deja hacer desde otro aparato: `encendido` (ver el
    Mac), `puerto`, `completo` (el puente entero) y `escucha` (si ese puerto
    está abierto). Sin quién lo ha mirado: los nombres de los aparatos son de
    su pantalla.

    `completo` y `escucha` faltan en un puente de antes, y entonces no van: «no
    lo sabe hacer» no es «está apagado», y la pantalla dice cosas distintas."""
    if not isinstance(m, dict):
        return None
    puerto_movil = m.get("puerto")
    if not isinstance(puerto_movil, int) or isinstance(puerto_movil, bool) or not 0 < puerto_movil < 65536:
        return None
    salida: dict[str, Any] = {"encendido": m.get("encendido") is True, "puerto": puerto_movil}
    for clave in ("completo", "escucha"):
        if isinstance(m.get(clave), bool):
            salida[clave] = m[clave]
    return salida


def estado(espera: float = ESPERA_S) -> dict[str, Any]:
    """Cómo está el puente: `vivo`, `aparato`, `conectado`, `control` y
    `motivo` (y `version`, si el puente la da). Nunca lanza.

    `vivo` es que contestó con su estado. Si no, `motivo` dice por qué, sin
    la dirección: quien mira desde otro aparato no la necesita.
    """
    try:
        datos = consulta_local.pedir_json(puerto(), "/api/estado", espera, TOPE_BYTES)
    except consulta_local.NoContesta as exc:
        return _sin_estado(exc.motivo)
    if not isinstance(datos, dict):
        return _sin_estado("contesta algo que no es su estado")
    return _filtrar(datos)


#: Por qué no ve el Mac, como lo dice el puente (su `vigilancia.VISTAS`), en llano.
VISTAS = {
    "ok": "lo ve",
    "sin_aparato": "no está conectado al JetKVM",
    "reposo": "el Mac está en reposo",
    "sin_usb": "el JetKVM no ve el Mac por USB",
    "sin_senal": "no le llega la imagen del Mac",
    "sin_imagen": "no le llega la imagen del Mac",
}
#: Las zonas que vigila: el icono de Teams en el Dock y la franja de los avisos.
ZONAS = ("insignia", "franja")
QUIEN_MAX = 60
TITULO_MAX = 120
EVENTOS_MAX = 40
_FECHA = re.compile(r"\d{4}-\d{2}-\d{2}")
_HORA = re.compile(r"(?:[01]\d|2[0-3]):[0-5]\d")
NOVEDADES_MAX = 50


def _numero(valor: object) -> float | None:
    return float(valor) if isinstance(valor, (int, float)) and not isinstance(valor, bool) else None


def novedades(desde: int = 0, espera: float = ESPERA_S) -> dict[str, Any]:
    """Lo nuevo que vio la vigilancia de Teams del puente después de la novedad `desde`.

    `vivo`, `activa` (si vigila), `vista` (de `VISTAS`) y desde cuándo,
    `arranque` (si cambia, el puente se reinició y su cuenta empezó de cero),
    `ultima` y `novedades`: cada una con `n`, `t`, `zona` y, si la persona
    eligió esa lista en el puente, `quien`. Nunca lanza."""
    try:
        datos = consulta_local.pedir_json(puerto(), f"/api/novedades?desde={max(0, int(desde))}", espera,
                                          TOPE_BYTES, que="sus novedades")
    except consulta_local.NoContesta as exc:
        return {"vivo": False, "motivo": exc.motivo}
    if not isinstance(datos, dict):
        return {"vivo": False, "motivo": "contesta algo que no son sus novedades"}
    lista = []
    for x in datos.get("novedades") if isinstance(datos.get("novedades"), list) else []:
        if not isinstance(x, dict) or x.get("zona") not in ZONAS or _numero(x.get("n")) is None:
            continue
        nov: dict[str, Any] = {"n": int(x["n"]), "t": _numero(x.get("t")), "zona": x["zona"]}
        quien = consulta_local.recortar(x.get("quien"), QUIEN_MAX)
        if quien:
            nov["quien"] = quien
        lista.append(nov)
    return {"vivo": True, "activa": datos.get("activa") is True,
            "vista": datos.get("vista") if datos.get("vista") in VISTAS else None,
            "vista_desde": _numero(datos.get("vista_desde")), "arranque": _numero(datos.get("arranque")),
            "ultima": int(_numero(datos.get("ultima")) or 0), "novedades": lista[-NOVEDADES_MAX:],
            "agenda": _agenda(datos.get("agenda"))}


def _agenda(a: Any) -> dict[str, Any] | None:
    """La agenda del día que Claude leyó del calendario de Teams y apuntó en el
    puente (decisión 473): fecha, y de cada evento sólo título, inicio y fin.
    Lo que no tenga esa forma no pasa."""
    if not isinstance(a, dict) or not isinstance(a.get("fecha"), str) or not _FECHA.fullmatch(a["fecha"]):
        return None
    eventos = []
    for e in a.get("eventos") if isinstance(a.get("eventos"), list) else []:
        if not isinstance(e, dict) or not isinstance(e.get("inicio"), str) or not _HORA.fullmatch(e["inicio"]):
            continue
        titulo = consulta_local.recortar(e.get("titulo"), TITULO_MAX)
        if not titulo:
            continue
        fin = e.get("fin") if isinstance(e.get("fin"), str) and _HORA.fullmatch(e["fin"]) else None
        eventos.append({"titulo": titulo, "inicio": e["inicio"], "fin": fin})
    return {"fecha": a["fecha"], "eventos": eventos[:EVENTOS_MAX]}


def para_fuera(e: dict[str, Any]) -> dict[str, Any]:
    """El estado para quien mira desde otro aparato: sin el detalle de por qué
    no llega al aparato, que puede llevar su dirección en la red de casa."""
    if e.get("vivo") and e.get("conectado") is False:
        return {**e, "motivo": SIN_APARATO_DESDE_FUERA}
    return e
