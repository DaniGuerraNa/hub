"""Lo que se le pide a Claude desde el teléfono, y la lectura de la agenda por la mañana (decisión 473 del hub).

Ella está lejos del Mac y le escribe a Claude desde `/movil`: «entra a Teams
y mira si tengo algo», «léeme la agenda». El puente lanza un Claude Code sin
terminal (`claude -p`), con el control en el alcance «sólo navegar»
(`navegar.py`) y sólo las herramientas de mirar y navegar, y le devuelve la
respuesta al teléfono. Lo mismo hace solo una vez por la mañana, a la hora que
ella eligió en Ajustes, para apuntar la agenda del día (`apuntar_agenda`), que
el secretario del hub convierte en avisos antes de cada reunión.

Las condiciones, todas en el momento de empezar:

- Que nadie esté usando el Mac por el puente: ni la conversación de Claude
  con el control, ni el mando de la persona.
- Para la de la mañana, además, que la pantalla lleve quieta un rato (la
  vigilancia lo mide): si ella está trabajando en el Mac, no se le mueve.
- Uno a la vez. Al acabar —bien, mal o por tiempo— el control vuelve a la
  persona, salvo que alguien pulsara Parar, que se queda parado.

Nada de esto se guarda en disco: las preguntas y respuestas viven en memoria
(las últimas `GUARDAR`) y el Claude de aquí va con `--no-session-persistence`.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass, field

from . import config, mediciones, navegar, terminal

#: Las herramientas del servidor del puente que puede usar desde el teléfono.
HERRAMIENTAS = ("estado", "ver_pantalla", "atajo", "clic", "rueda", "apuntar_agenda")
SERVIDOR = "puente-kvm"
TOPE_S = 5 * 60
TEXTO_MAX = 500
GUARDAR = 10
#: La pantalla quieta antes de la lectura de la mañana: si se mueve, hay alguien.
QUIETA_S = 120
#: Hasta cuánto después de la hora elegida se sigue intentando la de la mañana.
VENTANA_MANANA_S = 2 * 3600

REGLAS = """Estás mirando el Mac de trabajo de la persona, a petición suya desde su teléfono: ella no está delante.
Sólo puedes MIRAR y NAVEGAR:
- ver_pantalla para mirar; rueda para desplazar; atajo sólo con flechas, pageup/pagedown, home/end, escape y cmd+1…cmd+9 (en Teams: cmd+1 Actividad, cmd+2 Chat, cmd+4 Calendario);
- clic sólo en el icono de Teams del Dock (para traer Teams al frente). Cualquier otro clic o tecla se rechaza.
Nunca contestes, escribas, envíes, te unas a una llamada ni cambies nada: si te lo pide, dile que desde el teléfono no se puede.
Contesta en español, breve, con lo que ves: quién escribió y de qué va, sin copiar mensajes enteros.
Si te pide la agenda o el calendario: Teams al frente, cmd+4, vista de hoy, y apunta TODOS los eventos de hoy con apuntar_agenda (título, inicio HH:MM, fin HH:MM); luego díselos en una lista corta.
Al acabar, deja Teams como estaba lo mejor que puedas (cmd+1)."""

PEDIDO_MANANA = "Léeme la agenda de hoy del calendario de Teams y apúntala."


@dataclass
class Pedido:
    texto: str
    origen: str  # "telefono" | "manana"
    #: También el `--session-id` de su Claude: sus hooks son de este pedido.
    id: str = field(default_factory=lambda: str(uuid.uuid4()))
    t: float = field(default_factory=time.time)
    estado: str = "trabajando"  # trabajando | hecho | error | parado
    respuesta: str = ""
    fin: float | None = None

    def publico(self) -> dict:
        return {"id": self.id, "texto": self.texto, "origen": self.origen, "t": round(self.t, 1),
                "estado": self.estado, "respuesta": self.respuesta,
                "fin": round(self.fin, 1) if self.fin else None}


class NoAhora(Exception):
    """No se puede empezar ahora, y por qué (para el teléfono)."""


def orden(texto: str, modelo: str, ajustes_sesion: str, sesion: str) -> list[str]:
    """`claude -p` sin herramientas propias (`--tools ""`), sólo las del puente
    de `HERRAMIENTAS` (`--allowedTools` y `dontAsk`: lo demás se niega sin
    preguntar a nadie, que no hay nadie), sin el resto de servidores ni los
    ajustes de usuario, y sin guardar la conversación.

    🔴 Las otras del puente van además en `--disallowedTools`: el
    `settings.json` del proyecto permite muchas (la conversación normal las
    necesita) y un «allow» del proyecto valdría aquí también. Aunque el
    alcance «sólo navegar» las pararía en el motor, no se le ofrecen."""
    claude = terminal.resolver_claude() or "claude"
    permitidas = ",".join(f"mcp__{SERVIDOR}__{h}" for h in HERRAMIENTAS)
    negadas = ",".join(f"mcp__{SERVIDOR}__{h}" for h in sorted(mediciones.HERRAMIENTAS - set(HERRAMIENTAS)))
    o = [claude, "-p", texto, "--output-format", "json", "--permission-mode", "dontAsk",
         "--tools", "", "--allowedTools", permitidas, "--disallowedTools", negadas,
         "--setting-sources", "project,local", "--settings", ajustes_sesion,
         "--strict-mcp-config", "--mcp-config", str(config.espacio() / ".mcp.json"),
         "--session-id", sesion, "--no-session-persistence", "--append-system-prompt", REGLAS]
    if modelo:
        o += ["--model", modelo]
    return o


def _respuesta(salida: bytes) -> str:
    try:
        datos = json.loads(salida.decode(errors="replace") or "{}")
    except ValueError:
        return ""
    r = datos.get("result") if isinstance(datos, dict) else None
    return str(r).strip()[:4000] if r else ""


class Pedidos:
    def __init__(self):
        self.lista: deque[Pedido] = deque(maxlen=GUARDAR)
        self.en_marcha: Pedido | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self.manana_hecha: str = ""  # la fecha de la última lectura de la mañana
        self.lanzar = self._lanzar  # se sustituye en las pruebas

    def publico(self) -> dict:
        return {"en_marcha": self.en_marcha.publico() if self.en_marcha else None,
                "ultimos": [p.publico() for p in reversed(self.lista)]}

    def puede_empezar(self, puente, manana: bool = False) -> None:
        if self.en_marcha is not None:
            raise NoAhora("Claude ya está con otro pedido: espera a que acabe.")
        if puente.control.modo != "libre" or puente.usando_el_mac():
            raise NoAhora("Ahora mismo se está usando el Mac desde el puente. Prueba en un rato.")
        if puente.dispositivo is None or not puente.dispositivo.estado().get("conectado"):
            raise NoAhora("El puente no está conectado al Mac.")
        if manana:
            quieta = puente.vigilante.quieta_desde
            if not (puente.ajustes.get("vigilancia") or {}).get("activa") or quieta is None:
                raise NoAhora("la vigilancia de Teams está apagada: sin ella no se sabe si hay alguien en el Mac")
            if time.time() - quieta < QUIETA_S:
                raise NoAhora("la pantalla del Mac se está moviendo: hay alguien trabajando")

    async def pedir(self, puente, texto: str, origen: str = "telefono") -> Pedido:
        texto = re.sub(r"\s+", " ", texto or "").strip()
        if not texto:
            raise NoAhora("Escribe qué quieres que mire.")
        if len(texto) > TEXTO_MAX:
            raise NoAhora(f"Como mucho {TEXTO_MAX} caracteres.")
        self.puede_empezar(puente, manana=origen == "manana")
        p = Pedido(texto, origen)
        self.en_marcha = p
        self.lista.append(p)
        puente.control.dar_navegar(navegar.zonas_de(puente.ajustes), sesion=p.id)
        puente.bitacora.apuntar("telefono", ("Claude navega por el Mac para leer la agenda de la mañana"
                                             if origen == "manana" else
                                             "Claude navega por el Mac a petición del teléfono"), quien="persona")
        asyncio.create_task(self._correr(puente, p))
        return p

    async def _correr(self, puente, p: Pedido) -> None:
        try:
            p.respuesta = await self.lanzar(puente, p)
            if p.estado == "trabajando":
                p.estado = "hecho" if p.respuesta else "error"
                if not p.respuesta:
                    p.respuesta = "Claude no contestó nada. Prueba otra vez o mira la pantalla."
        except asyncio.TimeoutError:
            p.estado, p.respuesta = "error", f"Se acabó el tiempo ({TOPE_S // 60} min) y lo paré."
        except Exception as e:  # noqa: BLE001 — se le dice al teléfono
            p.estado, p.respuesta = "error", f"No pude: {e}"[:300]
        finally:
            p.fin = time.time()
            self.en_marcha, self._proc = None, None
            if puente.control.modo == "claude" and puente.control.alcance == "navegar":
                puente.control.retomar("acabó lo pedido desde el teléfono")
            puente.bitacora.apuntar("telefono", f"lo pedido desde el teléfono: {p.estado}", quien="persona")

    async def _lanzar(self, puente, p: Pedido) -> str:
        # Su propio archivo: el de la conversación de la persona lleva sus «ask».
        _, ajustes = terminal.ajustes_de_sesion(saltar=True, ruta=config.hogar() / "claude-telefono.json")
        o = terminal._con_entorno(orden(p.texto, terminal.modelo_elegido(), str(ajustes), p.id))
        self._proc = await asyncio.create_subprocess_exec(
            *o, cwd=str(config.espacio()), stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            env=terminal._sin_claves(dict(os.environ)))
        try:
            salida, _ = await asyncio.wait_for(self._proc.communicate(), TOPE_S)
        except asyncio.TimeoutError:
            self._proc.kill()
            await self._proc.wait()
            raise
        return _respuesta(salida)

    def parar(self, puente) -> bool:
        """Desde el teléfono: corta lo que esté haciendo y devuelve el Mac."""
        if self.en_marcha is None:
            return False
        self.en_marcha.estado, self.en_marcha.respuesta = "parado", "Parado desde el teléfono."
        if self._proc is not None and self._proc.returncode is None:
            self._proc.kill()
        if puente.control.modo == "claude" and puente.control.alcance == "navegar":
            puente.control.retomar("parado desde el teléfono")
        return True

    async def quizas_manana(self, puente, ahora: float | None = None) -> bool:
        """Una vez al día, a la hora de Ajustes y de lunes a viernes, si se puede."""
        a = (puente.ajustes.get("vigilancia") or {}).get("agenda_manana")
        if not isinstance(a, str) or not re.fullmatch(r"\d{2}:\d{2}", a):
            return False
        ahora = ahora or time.time()
        local = time.localtime(ahora)
        hoy = time.strftime("%Y-%m-%d", local)
        if self.manana_hecha == hoy or local.tm_wday > 4:
            return False
        h, m = map(int, a.split(":"))
        desde = time.mktime((local.tm_year, local.tm_mon, local.tm_mday, h, m, 0, 0, 0, -1))
        if not (desde <= ahora <= desde + VENTANA_MANANA_S):
            return False
        try:
            await self.pedir(puente, PEDIDO_MANANA, origen="manana")
        except NoAhora:
            return False
        self.manana_hecha = hoy
        return True


async def manana_siempre(puente, cada: float = 60.0) -> None:
    """El bucle de la de la mañana: mira cada minuto y nada lo para salvo cancelarlo."""
    while True:
        try:
            await puente.pedidos.quizas_manana(puente)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — una vuelta mala no apaga la de mañana
            pass
        await asyncio.sleep(cada)
