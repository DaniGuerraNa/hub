"""Navegante, Reuniones, el Puente KVM y el estudio: dónde está lo que hace su trabajo y qué le falta.

Las pantallas son del hub, pero el trabajo lo hacen componentes aparte —el
laboratorio del navegador, el procesado de Reuniones y el Puente KVM—, que en
el producto viajan dentro del clon, en `componentes/` (decisión 293). Sin
preparar, cada pantalla enseña sus pasos en vez de un error: quien instala el
hub ve qué es, qué le falta y cómo se consigue, desde la propia pantalla. El
puente es además una herramienta opcional, apagada de fábrica (438): su
pantalla sólo sale en los menús si se enciende.

🔴 **Preparar no instala nada por su cuenta.** Abre una ventana en la carpeta
del componente con un encargo para Claude escrito y SIN Enter —el tercer caso
de la regla dura 15, el mismo de los kits (decisión 287)—. La sesión que
arranca la lanza la persona, pidiéndole permiso a cada orden o sin pedirlo,
como elija en el mismo botón (C-0522, decisión 480). Lo que pide `sudo`
(Node, ffmpeg, Xvfb) se le dice, no se hace: `sudo` está prohibido en las
dos (`permisos_ventana.PROHIBIDO`).

El estudio no es un componente del clon sino un kit (decisión 461), pero se
prepara por esta misma puerta (C-0503, decisión 463): sus pasos, su encargo y
su ventana. Por eso no está en `NOMBRES`, que es lo que viaja en
`componentes/` (`publicacion.COMPONENTES`), y su ventana se abre en el clon
del hub, donde está `scripts/kit.sh`: el kit puede no estar aún en disco. El
laboratorio de arquitecturas (492) es el segundo kit así y el gimnasio (499)
el tercero: van por una sola tabla, `KITS_CON_SERVICIO`, con unos pasos y un
encargo para todos.
"""

from __future__ import annotations

import importlib
import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from . import config, maquina, mirar

NOMBRES = ("navegador-lab", "reuniones", "puente-kvm")
# Por el nombre de su pantalla, que es como lo llama quien lo usa.
ALIAS = {"navegante": "navegador-lab", "puente": "puente-kvm"}
# La pantalla de cada uno: a donde se vuelve si prepararlo falla.
PANTALLA = {"navegador-lab": "/navegante", "reuniones": "/reuniones", "puente-kvm": "/puente",
            "puente-kvm-movil": "/puente", "estudio": "/estudio", "arquitecturas": "/arquitecturas",
            "arquitecturas-fuera": "/arquitecturas", "gimnasio": "/gimnasio", "gimnasio-fuera": "/gimnasio",
            "actualizacion": "/actualizaciones"}

# 🔴 Los componentes viven DENTRO del clon, y `actualizar.sh` se niega a
# avanzar con cambios sin commit (paso 1). Por eso se preparan con
# `uv sync --frozen` y `npm ci`, que no reescriben `uv.lock` ni
# `package-lock.json`: un `npm install` que tocara el lock bloquearía la
# siguiente actualización sin que nadie supiera por qué.

# La variable que cambia la carpeta de cada uno. Son las de siempre: quien ya
# los tenía en otro sitio no tiene que tocar nada.
VARIABLE = {"navegador-lab": "NAV_LAB", "reuniones": "REUNIONES_PROYECTO", "puente-kvm": "PUENTE_KVM"}


def carpeta(nombre: str) -> Path:
    """La variable si está; si no, la copia del clon; si no, junto a los proyectos.

    El último caso es el de quien desarrolla el hub, que tiene los componentes
    como repos propios y no dentro del clon.
    """
    declarada = os.environ.get(VARIABLE[nombre])
    if declarada:
        return Path(declarada).expanduser()
    dentro = config.RAIZ_REPO / "componentes" / nombre
    if dentro.is_dir():
        return dentro
    return Path.home() / "projects" / nombre


def _hay_chrome() -> bool:
    # Elegir el navegador es de `mirar` (C-0052): el de Windows no cuenta, como
    # antes, y de la caché de Playwright sólo vale un binario de verdad.
    return bool(os.environ.get("NAV_CHROME") or mirar.cual_linux())


def paso(id_: str, titulo: str, hecho: bool, como: str, opcional: bool = False) -> dict:
    """Un paso de lo que le falta a un componente. Pública porque Reuniones
    cuenta con ella la mitad de Windows (`reuniones.preparacion`), y la
    pantalla pinta las dos mitades igual."""
    return {"id": id_, "titulo": titulo, "hecho": hecho, "como": como, "opcional": opcional}


def pasos_navegante() -> list[dict]:
    """Lo que necesita el laboratorio, en el orden en que se consigue."""
    lab = carpeta("navegador-lab")
    return [
        paso("componente", "El laboratorio está en el clon", (lab / "bin" / "nav").exists(),
              f"El hub lo busca en {lab}. Si lo tienes en otro sitio, arranca el hub con NAV_LAB."),
        paso("entorno", "Su entorno de Python y Node está preparado",
              (lab / ".venv").is_dir() and (lab / "node_modules").is_dir(),
              "uv sync --frozen y npm ci en su carpeta. «Preparar con Claude» lo hace contigo."),
        paso("chrome", "Hay un Chrome o Chromium que abrir", _hay_chrome(),
              "npx playwright install chromium en su carpeta, si no tienes Chrome instalado."),
        paso("xvfb", "Pantalla virtual (Xvfb)", bool(shutil.which("Xvfb")),
              "sudo apt install xvfb. Sin ella el navegador va sin ventana, y algunos sitios lo bloquean.",
              opcional=True),
    ]


#: Cómo se instala ffmpeg según la familia de la distribución (`ID` o
#: `ID_LIKE` de `/etc/os-release`). En Fedora, el de sus repositorios.
FFMPEG = {"debian": "sudo apt install ffmpeg", "ubuntu": "sudo apt install ffmpeg", "fedora": "sudo dnf install ffmpeg-free",
          "arch": "sudo pacman -S ffmpeg", "suse": "sudo zypper install ffmpeg", "alpine": "sudo apk add ffmpeg"}


def instalar_ffmpeg(os_release: Path = Path("/etc/os-release")) -> str | None:
    """La orden para instalarlo aquí, o None si esta distribución no se conoce:
    una orden de otra no se enseña."""
    try:
        campos = dict(l.split("=", 1) for l in os_release.read_text(encoding="utf-8").splitlines() if "=" in l)
    except (OSError, UnicodeDecodeError):
        return None
    ids = [x.strip("\"'") for k in ("ID", "ID_LIKE") for x in campos.get(k, "").strip("\"'").split()]
    return next((FFMPEG[i] for i in ids if i in FFMPEG), None)


def hay_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg"))


def pasos_reuniones_wsl() -> list[dict]:
    """La mitad de WSL de Reuniones: el procesado. La de Windows la cuenta
    `reuniones.preparacion()`, que sabe del agente."""
    proyecto = carpeta("reuniones")
    return [
        paso("componente", "El procesado está en el clon", (proyecto / "pyproject.toml").exists(),
              f"El hub lo busca en {proyecto}. Si lo tienes en otro sitio, arranca el hub con REUNIONES_PROYECTO."),
        paso("entorno", "Su entorno de Python está preparado", (proyecto / ".venv").is_dir(),
              "uv sync --frozen en su carpeta. «Preparar con Claude» lo hace contigo; descarga Whisper, que pesa."),
        paso("ffmpeg", "ffmpeg, para comprimir las grabaciones", hay_ffmpeg(),
              f"{orden}." if (orden := instalar_ffmpeg()) else "Con el gestor de paquetes de tu Linux: el paquete ffmpeg.",
              opcional=True),
        # Por `maquina.encontrar` y no `shutil.which`: en WSL está fuera del
        # PATH de la unit de `hub-web` (decisión 81, C-0119).
        paso("gpu", "GPU NVIDIA para transcribir rápido", bool(maquina.encontrar("nvidia-smi")),
              "Sin ella se transcribe en la CPU, mucho más despacio.", opcional=True),
    ]


def pasos_puente(estado: dict | None = None) -> list[dict]:
    """Lo que necesita el Puente KVM, en el orden en que se consigue.

    El último paso, «contesta», sólo va si se da el `estado` que midió
    `puente.estado()`: preguntarle al puente es cosa de su pantalla (438), y un
    paso que no se ha medido no se pinta ni hecho ni por hacer (regla dura 13).
    """
    from . import salud

    raiz = carpeta("puente-kvm")
    servicio = salud.estado_servicio("puente-kvm")
    if servicio is None:
        # Sin systemd no hay servicio que mirar: «parado» sería mentira, y lo
        # que manda entonces es que conteste.
        paso_servicio = paso(
            "servicio", "Su servicio arranca solo", False,
            "Aquí no hay systemd de usuario: arráncalo en su carpeta, en su propia ventana, con "
            f"{TRABAJO_FUERA} bash scripts/arrancar.sh (Ctrl+C lo para). {POR_QUE_TRABAJO_FUERA}",
            opcional=True)
    else:
        paso_servicio = paso(
            "servicio", "Su servicio arranca solo",
            servicio["habilitado"] and servicio["activo"] == "active",
            f"En su carpeta, {TRABAJO_FUERA} bash scripts/servicio.sh unidad enseña lo que "
            f"instalaría, y {TRABAJO_FUERA} bash scripts/servicio.sh instalar lo deja como "
            "servicio de usuario, sólo en esta máquina: con la misma variable delante en las dos, "
            f"para que la unidad que ves sea la que se instala. {POR_QUE_TRABAJO_FUERA} "
            "«Preparar con Claude» lo hace contigo.")
    pasos = [
        paso("componente", "El puente está en el clon", (raiz / "pyproject.toml").is_file(),
             f"Viene con el hub, en componentes/puente-kvm; el hub lo busca en {raiz}. Si lo "
             "tienes en otro sitio, arranca el hub con PUENTE_KVM."),
        paso("entorno", "Su entorno de Python está preparado", (raiz / ".venv").is_dir(),
             "uv sync --frozen en su carpeta, que no reescribe uv.lock. «Preparar con Claude» "
             "lo hace contigo."),
        paso_servicio,
    ]
    if estado is not None:
        pasos.append(paso(
            "contesta", "Contesta en esta máquina", bool(estado.get("vivo")),
            f"Ahora: {estado.get('motivo') or 'no contesta'}. En su carpeta, uv run --frozen "
            "puente-kvm comprobar --sin-entrar dice qué le falta sin entrar en el JetKVM; si el "
            "servicio está instalado, journalctl --user -u puente-kvm dice por qué no arranca."))
    return pasos


# 🔴 Dónde trabaja la sesión de Claude del puente: fuera del clon del hub. Con
# el puente en `componentes/` del clon y sin esto, Claude Code cargaría también
# el `CLAUDE.md` del hub (está en una carpeta de más arriba), y lo leído del Mac
# quedaría dentro de una carpeta que se vuelve a clonar. El puente prepara esa
# carpeta solo (enlaces a sus reglas y skills, y su `.mcp.json`).
TRABAJO_FUERA = 'PUENTE_TRABAJO="$HOME/puente-trabajo"'
POR_QUE_TRABAJO_FUERA = ("PUENTE_TRABAJO es la carpeta donde trabaja Claude: fuera del clon del hub, "
                         "para que lo leído del Mac no quede dentro y Claude no cargue las reglas del hub.")


@dataclass(frozen=True)
class KitConServicio:
    """Un kit de máquina con su servicio y su pantalla en el hub, que se
    prepara por esta puerta (463, 492). Todos comparten pasos y encargo: un
    segundo encargo copiado habría divergido al arreglar el primero.

    `modulo` es el del hub que lo mira (`estado`, `puerto`, `kit`,
    `en_catalogo`, `PUERTO_POR_OMISION`). Su `install.sh` cumple el mismo
    contrato: `--puerto N`, `--sin-servicio` (imprime al final el comando que
    lo arranca) y no reinicia la unidad si ya corría. `puerto_implicito`: su
    `install.sh` usa por omisión el mismo `PUERTO_POR_OMISION` que su módulo,
    y con ése `--puerto` no va; si no, va siempre. El número no se escribe
    aquí: sólo en su módulo (`tests/test_puertas.py`).
    `privado`: su repositorio no es público y no está en el `kits.yml` del
    hub; la sesión pide la dirección y lo declara (`kits.declarar_propio`).
    `salud_dice`: lo que su `/api/salud` tiene que decir además de la
    versión, para saber que es él.
    `publicable`: su web se puede abrir desde otro aparato por un segundo
    puerto con su propia puerta de aparato, y «Preparar con Claude» lo publica
    en la red privada (`<nombre>-fuera`, en `DE_RED`; decisión 493). Por kit y
    no para todos: el estudio crea y corre apps con Claude, y publicarlo es
    otra decisión."""

    kit: str
    opcional: str
    unidad: str
    pantalla: str
    modulo: str
    salud_dice: str
    puerto_implicito: bool = False
    privado: bool = False
    publicable: bool = False


KITS_CON_SERVICIO: dict[str, KitConServicio] = {
    "estudio": KitConServicio(kit="estudio", opcional="estudio", unidad="estudio", pantalla="Estudio",
                              modulo="estudio", salud_dice='"vivo": true', puerto_implicito=True),
    "arquitecturas": KitConServicio(kit="lab-arquitecturas", opcional="arquitecturas",
                                    unidad="lab-arquitecturas", pantalla="Laboratorio de arquitecturas",
                                    modulo="arquitecturas", salud_dice='"programa": "lab-arquitecturas"',
                                    privado=True, publicable=True),
    # La app de gimnasio (499): repositorio público, en el `kits.yml` del hub.
    "gimnasio": KitConServicio(kit="registro-gym", opcional="gimnasio", unidad="registro-gym",
                               pantalla="Gimnasio", modulo="gimnasio", salud_dice='"programa": "registro-gym"',
                               publicable=True),
}

#: Lo que se añade al nombre de un kit `publicable` para su encargo de
#: publicarlo en la red privada (`arquitecturas-fuera`).
FUERA = "-fuera"


def _de_kit(nombre: str) -> tuple[str, KitConServicio, bool] | None:
    """El kit con servicio de ese encargo —el suyo o el de publicarlo— y si es
    el de publicarlo; None si no es de un kit."""
    publicar = nombre.endswith(FUERA)
    clave = nombre[: -len(FUERA)] if publicar else nombre
    k = KITS_CON_SERVICIO.get(clave)
    if k is None or (publicar and not k.publicable):
        return None
    return clave, k, publicar


def modulo_kit(nombre: str):
    """El módulo del hub que mira ese kit. Por nombre y en cada llamada: así
    sus pruebas lo sustituyen donde lo usa todo el hub."""
    return importlib.import_module(f".{KITS_CON_SERVICIO[nombre].modulo}", __package__)


def se_puede_preparar(nombre: str) -> bool:
    """Si «Preparar con Claude» tiene de dónde sacar el kit: ya instalado, en
    el catálogo, o privado (la sesión pide su dirección)."""
    k, m = KITS_CON_SERVICIO[nombre], modulo_kit(nombre)
    return m.kit() is not None or m.en_catalogo() or k.privado


def pasos_kit(nombre: str, estado: dict | None = None) -> list[dict]:
    """Lo que necesita un kit con servicio, en el orden en que se consigue
    (C-0503, C-0544).

    Como en `pasos_puente`, «contesta» sólo va con el `estado` que midió su
    módulo. 🔴 Ningún paso le pide a la persona que escriba un comando: lo que
    falte lo hace la sesión de «Preparar con Claude», y los comandos van sólo
    en su encargo. Sin el kit en el catálogo —y sin ser privado— no hay de
    dónde traerlo, y el paso lo dice sin ofrecer nada."""
    from . import salud

    k, m = KITS_CON_SERVICIO[nombre], modulo_kit(nombre)
    hay_systemd = salud.hay_systemd_de_usuario()
    en_catalogo = m.en_catalogo()
    if en_catalogo:
        como_kit = ("«Preparar con Claude» lo trae del catálogo de kits, en la versión publicada, "
                    "y lo instala contigo.")
    elif k.privado:
        como_kit = ("Su código no es público. «Preparar con Claude» te pedirá la dirección del "
                    "repositorio que te dio quien te invitó, comprobará que tienes acceso y lo "
                    "instalará contigo.")
    else:
        # El `kits.yml` del repo lo trae (C-0503): esto es un clon al que se
        # lo quitaron, y entonces no hay orden que dar ni botón que ofrecer.
        como_kit = "No está en el catálogo de kits de este hub, así que no hay de dónde traerlo."
    pasos = [
        paso("kit", f"El kit «{k.kit}» está en esta máquina", m.kit() is not None, como_kit),
        paso("systemd", "Hay systemd de usuario, para que arranque solo", hay_systemd,
             "Aquí no lo hay: «Preparar con Claude» lo instala sin servicio y lo deja corriendo "
             "en una ventana propia. Al reiniciar la máquina no vuelve solo: se arranca otra vez "
             "con «Preparar con Claude».", opcional=True),
    ]
    if estado is not None:
        # 🔴 Ni un comando para la persona (C-0503): instalado y sin contestar
        # también lo resuelve la sesión, que lo arranca y mira por qué no.
        ahora = f"Ahora: {estado.get('motivo') or 'no contesta'}."
        if pasos[0]["hecho"] or en_catalogo:
            ahora += (" Si ya estaba instalado, «Preparar con Claude» lo arranca, mira contigo por "
                      "qué no contestaba y te lo dice.")
        pasos.append(paso("contesta", "Contesta en esta máquina", bool(estado.get("vivo")), ahora))
    return pasos


def pasos_estudio(estado: dict | None = None) -> list[dict]:
    """Lo que necesita el estudio (`pasos_kit`)."""
    return pasos_kit("estudio", estado)


def listo(pasos: list[dict]) -> bool:
    return all(p["hecho"] for p in pasos if not p["opcional"])


ENCARGOS = {
    "navegador-lab": (
        "Prepara este laboratorio para la pantalla Navegante del hub, siguiendo README.md "
        "(«Arrancar de cero»), pero con uv sync --frozen y npm ci, que no reescriben los archivos "
        "de bloqueo; si no hay Chrome ni Chromium en el PATH, "
        "npx playwright install chromium. Si falta algo del "
        "sistema (Node y npm, Xvfb), dime el comando exacto y espera a que lo instale yo: no uses "
        "sudo. Al terminar comprueba con bin/nav estado y dime que vuelva a la pantalla Navegante."
    ),
    "reuniones": (
        "Prepara el procesado de la pantalla Reuniones del hub en esta carpeta, siguiendo "
        "README.md: uv sync --frozen, que no reescribe uv.lock. Comprueba si hay ffmpeg y una GPU NVIDIA (nvidia-smi). "
        "Si falta algo del sistema, dime el comando exacto y espera a que lo "
        "instale yo: no uses sudo. Al terminar dime que siga en la pantalla Reuniones, que "
        "guía la instalación del agente de Windows."
    ),
    # 🔴 La contraseña del JetKVM no la escribe Claude ni la pide: va en el
    # archivo de entorno del puente, fuera del repo, y la pone la persona
    # (regla dura 5). El encargo dice dónde, y nada más.
    "puente-kvm": (
        "Prepara el Puente KVM para la pantalla Puente KVM del hub, siguiendo INSTALAR.md: "
        "uv sync --frozen, que no reescribe uv.lock, y uv run --frozen puente-kvm comprobar "
        "--sin-entrar para ver qué falta. Usa siempre uv run --frozen, y no hagas git pull en "
        "esta carpeta: el hub se actualiza con su propio actualizador. Si esta carpeta está "
        "dentro del clon del hub (componentes/puente-kvm), propón "
        "PUENTE_TRABAJO=\"$HOME/puente-trabajo\" (u otra carpeta fuera del clon que elija yo), "
        "para que lo leído del Mac no quede dentro del clon y la sesión del puente no cargue el "
        "CLAUDE.md del hub. Con systemd, enséñame la unidad con esa variable delante "
        "(PUENTE_TRABAJO=… bash scripts/servicio.sh unidad) y, si te digo que sí, instálala con "
        "la misma (PUENTE_TRABAJO=… bash scripts/servicio.sh instalar); sin systemd, dime que "
        "lo arranque yo en una ventana aparte con PUENTE_TRABAJO=… bash scripts/arrancar.sh. "
        "Si falta algo del sistema, dime el comando exacto y "
        "espera a que lo instale yo: no uses sudo. La contraseña del JetKVM NO la escribas, no "
        "la leas ni me la pidas: dime que va en ~/.config/puente-kvm/entorno como "
        "JETKVM_CLAVE=…, con permisos 600, y que la ponga yo; la dirección del aparato se elige "
        "en Ajustes, en la web del puente. Al terminar, uv run --frozen puente-kvm comprobar "
        "--sin-entrar (sin --sin-entrar entraría en el JetKVM y le cerraría su web), y dime que "
        "vuelva a la pantalla Puente KVM del hub, que dice si contesta."
    ),
    # 🔴 Publicar en la red privada SÓLO el puerto que el puente tiene para
    # otros aparatos, nunca el de su web en esta PC, que no pregunta por el
    # aparato. El suyo sí: lleva `/movil` (472) y, sólo si la persona enciende
    # aparte el interruptor, el puente completo (522). Encenderlos es de ella:
    # el encargo publica y se para. El puerto lo dice el propio puente
    # (`puente-kvm movil`): el hub no lo escribe aquí. Lo ejecuta la sesión con
    # la persona delante, como el de Acceso (465): `hub-web` nunca ejecuta
    # `tailscale serve`.
    "puente-kvm-movil": (
        "Prepara esta máquina para usar el Puente KVM desde el teléfono u otro aparato, por la red privada de "
        "Tailscale. Desde WSL, Tailscale es el de Windows (tailscale.exe); si no, tailscale. 1) En esta "
        "carpeta, uv run --frozen puente-kvm movil dice el puerto del puente para otros aparatos, si contesta y la "
        "orden exacta para publicarlo. Si no contesta con el puente en marcha, mira qué programa lo tiene y dímelo "
        "antes de cerrar nada; con el puerto libre, reinicia el puente con bash scripts/servicio.sh reiniciar "
        "--si-libre. Después publica SÓLO ese puerto, con esa orden (tailscale serve --bg "
        "--https=<puerto> http://127.0.0.1:<puerto>), y compruébalo con tailscale serve status: puede que ya "
        "estuviera publicado, y entonces pasa al 2. Si pide "
        "activar serve o https en la consola de Tailscale, dame el enlace y espera a que lo haga yo. "
        "2) Comprueba que el hub ya está publicado en la red privada (tailscale serve status lo dice); si "
        "no, dime que antes vaya a la pantalla Acceso del hub y siga «Preparar con Claude» de allí. "
        "🔴 Nunca publiques el puerto de la web del puente (la que se abre en esta PC; puente-kvm movil también "
        "lo dice): ésa no pregunta qué aparato entra. Nunca tailscale funnel, nunca escuchar en "
        "0.0.0.0, abrir puertos ni tocar el cortafuegos. No enciendas nada por mí: ni «Ver el Mac desde el "
        "teléfono», ni «Usar el puente completo desde fuera», ni la terminal remota del hub; no edites "
        "movil.json. Al terminar dime que esos dos interruptores están en Ajustes, en la web del puente, que el "
        "segundo deja manejar el Mac y usar su Claude desde el aparato y viene apagado, y que después en el "
        "teléfono abra el hub, pantalla Puente KVM."
    ),
}


# 🔴 La ventana de un kit con servicio se abre en el clon del hub sólo para
# usar su scripts/kit.sh: el encargo no toca nada más de esta carpeta.
# `install.sh` es de otro repositorio y escribe una unidad de usuario: lo lanza
# esta sesión, con la persona delante y su permiso, nunca `hub-web`
# (decisiones 121, 138 y 400). Uno para todos (`KITS_CON_SERVICIO`, 492).
ENCARGO_KIT = (
    "Deja {pantalla} del hub (el kit {kit}) funcionando en esta máquina, contestando en "
    "http://127.0.0.1:{puerto}/. Estás en la carpeta del hub sólo para usar su gestor de "
    "kits: no cambies nada de ella. {privado}1) bash scripts/kit.sh ruta {kit} dice dónde está el "
    "kit; si dice que no está instalado, o si su versión es más vieja que la versión del "
    "catálogo ({donde_version}), bash scripts/kit.sh instalar {kit}, que clona la "
    "versión del catálogo; usa después esa ruta nueva. Lee su README.md y su install.sh antes de correr nada. 2) Mira si "
    "hay systemd de usuario (systemctl --user show-environment). 3) Con systemd: si la "
    "unidad {unidad} ya existe (systemctl --user cat {unidad}), arráncala (systemctl --user "
    "restart {unidad}), y si acabas de instalar una versión nueva, antes bash \"<ruta del kit>/install.sh\"{opcion_puerto} "
    "para que la unidad apunte a ella y después systemctl --user restart {unidad}, porque "
    "install.sh no la reinicia si ya corría; si no existe, bash \"<ruta del kit>/install.sh\"{opcion_puerto}, que la deja "
    "y la arranca. Sin systemd: bash \"<ruta del kit>/install.sh\" --sin-servicio"
    "{opcion_puerto}, y arranca el comando que imprime al final en una ventana de tmux "
    "(si ya hay una ventana {unidad} con una versión vieja corriendo, ciérrala antes, o la "
    "nueva no podrá usar el puerto) "
    "aparte de esta misma sesión (tmux new-window -d -n {unidad} …), para que siga vivo "
    "cuando cierres esta y yo vea su registro en Trabajo. 4) Comprueba que contesta: "
    "http://127.0.0.1:{puerto}/api/salud tiene que decir {salud_dice} y su \"version\" la "
    "del catálogo, o la misma con un número más (0.1.0 es la 0.1), con curl o con python3. "
    "Si no contesta, averigua por qué (con "
    "systemd, journalctl --user -u {unidad} -n 50; sin él, la ventana de tmux), arréglalo "
    "si está en tu mano y vuelve a comprobar. Si falta "
    "python3 3.10 o más, git o claude, dime qué es y el comando exacto, y espera a que lo "
    "instale yo: no uses sudo. Al terminar dime en llano si contesta, y que vuelva a la "
    "pantalla {pantalla} del hub y pulse «Volver a mirar». Su web escucha sólo en 127.0.0.1: "
    "no la abras a la red ni la publiques."
)

# 🔴 El paso de un kit de repositorio privado (492). La dirección la pega la
# persona y la apunta `kit.sh declarar` en el catálogo propio de esta
# instalación, nunca en el `kits.yml` del hub, que se publica. El acceso es el
# de su cuenta de git: ni el hub ni la sesión guardan ni piden una contraseña
# o un token (regla dura 5).
PASO_PRIVADO = (
    "0) Su código está en un repositorio privado. Si bash scripts/kit.sh listar no trae {kit}, "
    "pídeme la dirección del repositorio que me dio quien me invitó (la pego yo: no la busques "
    "ni la inventes) y comprueba que tengo acceso con GIT_TERMINAL_PROMPT=0 git ls-remote "
    "--tags <dirección>. Si falla, explícame en llano, sin jerga, qué hacer: aceptar la "
    "invitación al repositorio que me llegó por correo o en GitHub, y que git use mi cuenta "
    "(gh auth login y después gh auth setup-git; si no tengo gh, dime el comando exacto para "
    "instalarlo y espera a que lo haga yo) o mi llave SSH, si ya uso una. Nunca me pidas una "
    "contraseña ni un token, ni los escribas en ningún archivo. Cuando git ls-remote conteste, "
    "bash scripts/kit.sh declarar {kit} <dirección>, que la apunta en el catálogo propio de "
    "este hub, y sigue. "
)

# 🔴 Publicar en la red privada SÓLO el segundo puerto de un kit `publicable`
# (decisión 493), el que pregunta al hub por el aparato; nunca el de casa, que
# no pregunta nada. El puerto lo dice su propia salud: el hub no lo escribe
# aquí. Lo ejecuta la sesión con la persona delante y pidiendo permiso a cada
# orden (`DE_RED`), como el del puente (472) y el de Acceso (465): `hub-web`
# nunca ejecuta `tailscale serve`. Encargo aparte del de instalar, para que
# aquél pueda seguir «Sin pedir permiso» y éste siempre pregunte (480).
ENCARGO_FUERA = (
    "Prepara {pantalla} del hub (el kit {kit}) para abrirlo desde otro aparato, por la red privada "
    "de Tailscale. No cambies nada de esta carpeta. Desde WSL, Tailscale es el de Windows "
    "(tailscale.exe); si no, tailscale. 1) Pregunta a http://127.0.0.1:{puerto}/api/salud, con curl "
    "o con python3: tiene que decir {salud_dice}, y su \"fuera\" trae el puerto para otros aparatos "
    "(\"fuera\": {{\"puerto\": N}}). Si no contesta, dime que vuelva a la pantalla {pantalla} y lo "
    "instale y arranque antes con «Preparar con Claude»; si contesta sin \"fuera\", esa versión no "
    "se abre desde fuera: dime que lo actualice desde esa pantalla, y para. 2) Publica SÓLO ese "
    "puerto N, con tailscale serve --bg --https=N http://127.0.0.1:N, y compruébalo con tailscale "
    "serve status. Si pide activar serve o https en la consola de Tailscale, dame el enlace y espera "
    "a que lo haga yo. Si dice que hace falta ser administrador, dame la orden exacta para que la "
    "corra yo y espera: no uses sudo. 3) Comprueba que el hub ya está publicado en la red privada "
    "(tailscale serve status lo dice); si no, dime que antes vaya a la pantalla Acceso del hub y siga "
    "«Preparar con Claude» de allí. 🔴 Nunca publiques el puerto {puerto}: es el de esta máquina y no "
    "pregunta por el aparato. Nunca tailscale funnel, nunca escuchar en 0.0.0.0, abrir puertos ni "
    "tocar el cortafuegos. Al terminar dime que, desde el otro aparato, vuelva a la pantalla "
    "{pantalla} del hub y lo abra desde allí: sólo entra un aparato dado de alta en el hub."
)

for _nombre, _kit in KITS_CON_SERVICIO.items():
    ENCARGOS[_nombre] = ENCARGO_KIT
    if _kit.publicable:
        ENCARGOS[_nombre + FUERA] = ENCARGO_FUERA


ENCARGOS["actualizacion"] = (
    # «Resolver con Claude» en vez de «Córrela en una terminal» (C-0509,
    # decisión 479): quien usa el hub no escribe órdenes. La ventana vive en
    # el servidor de tmux, que tiene su propio scope (153, 344): reiniciar
    # `hub-web` al actualizar no la mata.
    "Pon al día el hub de esta carpeta, que es su clon: bash scripts/actualizar.sh, y lee lo que "
    "dice. Si para, averigua por qué con lo que dice y arréglalo si está en tu mano. Si hay cambios "
    "sin guardar en el clon, enséñame cuáles son (git status y git diff --stat), guarda una copia "
    "(git diff > ~/cambios-hub-$(date +%Y%m%d).patch) y descártalos (git restore .) sólo si te digo "
    "que sí. Si falta algo del sistema, dime qué es y el comando exacto, y espera a que lo instale "
    "yo: no uses sudo. Después vuelve a correrlo, con --sin-bajar si el código ya bajó. No toques mis "
    "datos (la carpeta de datos del hub, ~/.local/share/hub o la que diga HUB_HOME) ni restaures "
    "copias de las bases por tu cuenta: si hiciera falta, dímelo y para. "
    "Al terminar dime en llano si la versión quedó instalada, y que vuelva a la pantalla "
    "Actualizaciones del hub."
)


def _encargo(nombre: str) -> str:
    """El encargo de `ENCARGOS`; el de un kit con servicio, con su puerto
    puesto: el que busca el hub, para que lo instalado sea lo que la pantalla
    va a mirar. El de publicarlo, también: es el que no se publica."""
    de_kit = _de_kit(nombre)
    if de_kit is None:
        return ENCARGOS[nombre]
    clave, k, _ = de_kit
    m = modulo_kit(clave)
    n = m.puerto()
    opcion = "" if k.puerto_implicito and n == m.PUERTO_POR_OMISION else f" --puerto {n}"
    privado = PASO_PRIVADO.format(kit=k.kit) if k.privado else ""
    donde = ("la última etiqueta vX.Y de su repositorio, que kit.sh instalar trae sola" if k.privado
             else "la de kits.yml")
    return ENCARGOS[nombre].format(pantalla=k.pantalla, kit=k.kit, unidad=k.unidad, puerto=n,
                                   opcion_puerto=opcion, salud_dice=k.salud_dice, privado=privado,
                                   donde_version=donde)


def _donde_se_prepara(nombre: str) -> Path:
    """La carpeta de la ventana: la del componente; la de un kit con servicio,
    el clon del hub, porque su kit puede no estar aún en disco. La de
    publicarlo, la del kit: publicar lo instalado exige tenerlo (493)."""
    if nombre == "actualizacion":
        return config.RAIZ_REPO
    de_kit = _de_kit(nombre)
    if de_kit is not None:
        clave, k, publicar = de_kit
        from . import opcionales
        if not opcionales.encendida(k.opcional):
            # Apagado, el hub se ve como si no existiera (438, 461).
            raise ValueError(f"{k.pantalla} está apagado en esta instalación: se enciende en "
                             "Ajustes → Guía, en «Herramientas opcionales»")
        if publicar:
            ruta = modulo_kit(clave).kit()
            if ruta is None:
                raise ValueError(f"el kit «{k.kit}» no está instalado: antes, «Preparar con Claude» "
                                 "lo instala y lo arranca")
            return ruta
        if not se_puede_preparar(clave):
            # Sin kit y sin catálogo el encargo fallaría en su primera orden.
            raise ValueError(f"el kit «{k.kit}» no está instalado ni en el catálogo de kits de este "
                             "hub, así que no hay de dónde traerlo")
        return config.RAIZ_REPO
    if nombre == "puente-kvm-movil":
        return carpeta("puente-kvm")
    return carpeta(nombre)


#: Los encargos que cambian lo que la máquina deja ver a la red: ahí la
#: ventana siempre pide permiso (`permisos_ventana.posible`, decisión 480).
DE_RED = frozenset({"puente-kvm-movil",
                    *(n + FUERA for n, k in KITS_CON_SERVICIO.items() if k.publicable)})


def permisos(nombre: str) -> tuple[bool, str]:
    """Si la ventana de ese componente se puede abrir sin pedir permiso, y si
    no, por qué (lo pinta el formulario, `api.permisos_ventana`)."""
    nombre = ALIAS.get(nombre, nombre)
    if nombre not in ENCARGOS:
        return False, f"no hay ningún componente «{nombre}»"
    try:
        destino = _donde_se_prepara(nombre)
    except ValueError as exc:
        return False, str(exc)
    from . import permisos_ventana
    return permisos_ventana.posible(destino, red=nombre in DE_RED)


def preparar(nombre: str, modo: str = "manual") -> dict:
    """La ventana en la carpeta del componente con el encargo escrito y sin Enter,
    en `modo` (`manual` o `bypassPermissions`, decisión 480).

    🔴 Cada encargo acaba con su cierre obligatorio (C-0510 b, decisión 475):
    Claude dice cómo fue con `scripts/informe.sh cerrar`, y lo que no salió
    bien —o salió rodeando un fallo— queda apuntado como informe. Uno que no
    se cierra en dos horas también cuenta (`informes.revisar_preparaciones`)."""
    from . import agentes, informes

    nombre = ALIAS.get(nombre, nombre)
    if nombre not in ENCARGOS:
        raise ValueError(f"no hay ningún componente «{nombre}»: son navegante, reuniones, puente "
                         "(y su puerto del teléfono, puente-kvm-movil), estudio, arquitecturas "
                         "(y publicarlo en la red privada, arquitecturas-fuera), gimnasio "
                         "(y publicarlo, gimnasio-fuera) y actualizacion")
    destino = _donde_se_prepara(nombre)
    if not destino.is_dir():
        raise ValueError(f"no está en {destino}")
    cierre = informes.abrir_preparacion(nombre)
    try:
        return agentes.preparar_ventana(destino, f"preparar-{nombre}",
                                        _encargo(nombre) + informes.instruccion_de_cierre(cierre),
                                        modo=modo, red=nombre in DE_RED)
    except BaseException:
        # La ventana no se abrió, y eso ya se le dice a la persona: no cuenta
        # como un encargo sin cerrar.
        informes.olvidar_preparacion(cierre)
        raise
