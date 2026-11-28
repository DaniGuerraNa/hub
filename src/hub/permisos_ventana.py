"""Cómo trabaja Claude en una ventana de «Preparar con Claude»: pidiendo
permiso para cada orden o sin pedirlo (C-0522, decisiones 480 y 481).

Lo elige la persona en el mismo formulario del botón, y el hub lo recuerda
para la próxima vez. Pase lo que pase, hay unas cuantas cosas que Claude
tiene prohibidas en las dos formas (`PROHIBIDO`): van por `--settings` y
Claude Code las niega sin diálogo.

🔴 **Un dato que sólo vive aquí** (regla dura 1): `HUB_HOME/ventanas-claude.json`
no se reconstruye escaneando y la copia diaria no lo lleva. Perderlo sólo
vuelve a «Que me pida permiso», que es como viene. Ausente, ilegible o con
un valor que no está en `MODOS` vale lo mismo al leerlo; al escribirlo, uno
que existe y no se entiende no se pisa (`Ilegible`).

Módulo hoja: dice qué se elige, qué se prohíbe y dónde no se ofrece. Abrir
la ventana es de `agentes.preparar_ventana`, la única puerta (468).
"""

from __future__ import annotations

import json
import os
import threading
from pathlib import Path

from . import config, recordar

#: Las dos formas, con la clave que viaja en el formulario y el modo que
#: recibe `claude --permission-mode`. Lista cerrada: otra clave no se guarda.
MODOS: dict[str, str] = {"pedir": "manual", "sin-preguntar": "bypassPermissions"}
PEDIR = "pedir"
SIN_PREGUNTAR = "sin-preguntar"

#: Lo que Claude no puede hacer en ninguna ventana de «Preparar con Claude»,
#: ni pidiendo permiso ni sin pedirlo. Medido el 28-nov con Claude Code
#: 2.1.322 en sesiones interactivas en `bypassPermissions` (C-0522, «Cómo
#: se probó» de su ficha): cada orden peligrosa que se probó salió «has been
#: denied» sin tocar el disco, `Read(./.env)` niega también `cat`, `head` y
#: `grep` sobre ese archivo, y lo que no casa (`rm -rf ./dentro`, `rm -rf
#: dentro2`, `mkdir`) se ejecutó.
#:
#: 🔴 Es una red, no una garantía (468): las reglas `Bash(…)` casan por el
#: principio de la orden, así que `rm -r -f /ruta`, `cd / && rm -rf x` o un
#: script que llame a `sudo` por dentro no los pilla. Lo que se le dice a la
#: persona es «le prohibimos lo más peligroso», nunca «no puede».
#:
#: - Túneles que abrirían la máquina a internet (regla dura 8). `tailscale`
#:   entero no: el encargo de /acceso usa `tailscale serve` y `status`.
#: - Las llaves de `~/.ssh` y los `.env`: secretos (regla dura 5).
#: - `docker compose down -v`: borra los datos de la base de una app.
#: - Desarmar el cortafuegos.
#: - `sudo`: lo que lo necesita (instalar Node, ffmpeg, o `tailscale serve` en
#:   un Linux sin `--operator`) lo hace la persona. No se exceptúa en ningún
#:   encargo: la frase del modo (`frase`) le dice a Claude, en los dos, que le
#:   pase el comando exacto y espere, para que un «has been denied» no lo deje
#:   atascado.
#: - `rm -rf` con ruta absoluta, `~` o `..`: borrar fuera del proyecto. Dentro
#:   (una ruta relativa) sigue pudiendo.
#: - `git push`: ningún encargo sube nada, y sin preguntar un kit podría
#:   publicar commits en un repo que no es suyo.
#: Sin `Write(…)`: Claude Code avisa al arrancar de que nunca casa, y `Edit(…)`
#: ya cubre escribir (468).
PROHIBIDO: tuple[str, ...] = (
    "Bash(ssh -R:*)", "Bash(ssh -L:*)", "Bash(ssh -D:*)", "Bash(ssh -w:*)",
    "Bash(tailscale funnel:*)", "Bash(tailscale.exe funnel:*)",
    "Bash(cloudflared:*)", "Bash(ngrok:*)",
    "Read(~/.ssh/**)", "Edit(~/.ssh/**)",
    "Read(./.env)", "Read(**/.env)", "Edit(**/.env)",
    "Bash(docker compose down -v:*)", "Bash(docker compose down --volumes:*)",
    "Bash(ufw disable:*)", "Bash(ufw reset:*)", "Bash(ufw delete:*)",
    "Bash(sudo:*)",
    "Bash(rm -rf /*)", "Bash(rm -rf ~*)", "Bash(rm -rf ..*)",
    "Bash(rm -fr /*)", "Bash(rm -fr ~*)", "Bash(rm -fr ..*)",
    "Bash(git push:*)",
)

#: Lo mismo, dicho para quien no programa. Es lo que nombra el aviso.
PROHIBIDO_EN_LLANO: tuple[str, ...] = (
    "abrir tu máquina a internet (túneles)",
    "leer tus llaves SSH y los archivos .env",
    "usar sudo",
    "borrar carpetas fuera del proyecto con rm -rf",
    "borrar los datos de Docker (down -v)",
    "apagar o resetear el cortafuegos",
    "subir cambios con git push",
)

#: Los guardrails donde no se ofrece «Sin pedir permiso» (regla dura 7).
#: Sólo `never`. `ask` se quedó fuera el 28-nov: es el valor por omisión del
#: registro, la 279 dice que lo que la persona lanza con un botón ya es su sí,
#: y el dueño pidió la opción «siempre que se abre una ventana» (decisión 480).
SIN_OFRECER_EN: tuple[str, ...] = ("never",)


class NoAqui(ValueError):
    """Se pidió «Sin pedir permiso» donde no se ofrece (`posible`). La puerta
    lo lanza sin abrir nada; la ruta que la llama abre en `manual` y lo dice
    (decisión 480: el lado seguro, sin cortar a quien no programa)."""


def frase(modo: str) -> str:
    """La frase con la que acaba el encargo, según el modo.

    Antes cada encargo llevaba escrito «Pide permiso antes de cada orden»; con
    la ventana sin permisos esa frase haría que Claude preguntara en el chat
    lo que el modo ya no pregunta, y se cortaría a cada paso. La pone aquí la
    puerta (`agentes.preparar_ventana`), y ningún encargo la lleva escrita."""
    sudo = (" Si algo necesita sudo, no lo intentes: dime el comando exacto y espera a que lo haga "
            "yo.")
    if modo == MODOS[SIN_PREGUNTAR]:
        return sudo + (" Esta ventana trabaja sin pedir permiso: no me preguntes antes de cada orden; "
                "hazla y dime en una frase qué haces. Lo que este encargo dice que hagas sólo "
                "si te digo que sí, pregúntamelo y espera mi respuesta. Para también cuando algo "
                "sólo lo pueda hacer yo. Algunas órdenes peligrosas están prohibidas y fallarán "
                "(«has been denied»): no intentes rodearlas; dime qué querías hacer y sigue.")
    if modo == MODOS[PEDIR]:
        return sudo + " Pide permiso antes de cada orden."
    raise ValueError(f"modo «{modo}» desconocido")


def ajustes(modo: str, extra: dict | None = None) -> dict:
    """El JSON de `--settings` de la ventana: `PROHIBIDO` siempre, más el
    `deny` propio que traiga `extra` (el de publicar, 468), sin repetir.

    En `bypassPermissions` lleva además `skipDangerousModePermissionPrompt`.
    Medido el 28-nov en una sesión interactiva: sin él, Claude Code enseña
    «WARNING: Claude Code running in Bypass Permissions mode» con «No, exit»
    marcado, y el Enter de quien no programa cierra Claude y el encargo se
    pierde. Dentro de `--settings` no toca los ajustes de la persona (no
    escribe en su `settings.json`). Lo sustituye el aviso del hub, que se ve
    bajo la opción cada vez que se elige (decisión 480; diverge de la 448 a
    propósito: allí no hay un aviso propio que lo sustituya)."""
    if modo not in MODOS.values():
        raise ValueError(f"modo «{modo}» desconocido")
    base = json.loads(json.dumps(extra or {}))   # una copia: no se toca la del llamante
    permisos = base.setdefault("permissions", {})
    propios = [r for r in permisos.get("deny", []) if r not in PROHIBIDO]
    permisos["deny"] = [*PROHIBIDO, *propios]
    if modo == MODOS[SIN_PREGUNTAR]:
        base["skipDangerousModePermissionPrompt"] = True
    return base


def posible(carpeta: str | Path, red: bool = False) -> tuple[bool, str]:
    """Si en `carpeta` se puede abrir una ventana sin pedir permiso, y si no, por
    qué, dicho para acabar «Aquí siempre te pide permiso: …».

    No en un proyecto con un guardrail de `SIN_OFRECER_EN` (regla dura 7), ni
    si el registro no se lee (no se sabría si lo es), ni en un encargo que
    cambia lo que la máquina deja ver a la red (`red`: /acceso, el puerto del
    teléfono del puente; regla dura 8). Ahí un `deny` no distingue un puerto
    bueno de uno con terminal, y lo que protege es aprobar cada orden."""
    from . import registry

    if red:
        return False, ("este encargo cambia lo que tu máquina deja ver a la red, y cada paso "
                       "se aprueba uno a uno")
    try:
        proyecto = registry.de_carpeta(carpeta)
    except Exception:  # noqa: BLE001 — cualquier fallo del registro cierra
        return False, "no se pudo leer el registro de proyectos para saber si este lo permite"
    if proyecto is not None and proyecto.guardrail in SIN_OFRECER_EN:
        return False, (f"el proyecto «{proyecto.nombre or proyecto.id}» tiene guardrail "
                       f"{proyecto.guardrail}")
    return True, ""


# ── La elección que se recuerda ─────────────────────────────────────────────

_cerrojo = threading.Lock()


class Ilegible(Exception):
    """`ventanas-claude.json` existe y no se entiende: no se escribe encima."""


def archivo() -> Path:
    return config.HUB_HOME / "ventanas-claude.json"


def _leer(ruta: Path) -> str:
    try:
        datos = json.loads(ruta.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return PEDIR
    clave = datos.get("modo") if isinstance(datos, dict) else None
    return clave if clave in MODOS else PEDIR


def preferencia() -> str:
    """`pedir` o `sin-preguntar`: la última que eligió. Sin elegir, `pedir`."""
    return recordar.por_archivo(archivo(), _leer)


def elegir(clave: str) -> str:
    """Recuerda la forma elegida y la devuelve. Una clave fuera de `MODOS`
    lanza `ValueError`; un archivo que existe y no se entiende, `Ilegible`.
    Lo que el archivo diga y esta versión no conozca se conserva. Se escribe
    aparte, al disco, y se renombra: un corte deja el de antes."""
    if clave not in MODOS:
        raise ValueError(f"no hay ninguna forma «{clave}»: son {', '.join(MODOS)}")
    with _cerrojo:
        ruta = archivo()
        try:
            texto = ruta.read_text(encoding="utf-8")
        except FileNotFoundError:
            texto = "{}"
        except OSError as exc:
            raise Ilegible(f"no se puede leer {ruta}: {exc}") from exc
        try:
            datos = json.loads(texto)
        except ValueError as exc:
            raise Ilegible(f"{ruta} no es un JSON que se entienda; arréglalo o bórralo") from exc
        if not isinstance(datos, dict):
            raise Ilegible(f"{ruta} no tiene la forma de siempre; arréglalo o bórralo")
        if datos.get("modo") == clave:
            return clave
        ruta.parent.mkdir(parents=True, exist_ok=True)
        aparte = ruta.with_name(ruta.name + ".tmp")
        with aparte.open("w", encoding="utf-8") as f:
            f.write(json.dumps({**datos, "modo": clave}, ensure_ascii=False) + "\n")
            f.flush()
            os.fsync(f.fileno())
        aparte.replace(ruta)
    return clave
