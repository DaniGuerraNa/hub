"""Lanzar agentes de Claude Code desde la UI.

El hub no ejecuta el agente: abre una ventana de tmux donde corre `claude` con
un prompt inicial. El trabajo sigue pasando donde siempre, y tú lo ves en la
terminal embebida.

Nunca se usa `send-keys` (decisión 22): inyectar teclas en una shell cuyo estado
se desconoce ejecuta comandos reales con consecuencias reales.
"""

from __future__ import annotations

import json
import os
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import time
from pathlib import Path

from . import api, config, modelos, registry, slots, tmux

class GuardrailBloqueado(PermissionError):
    """El proyecto declara `never`: no se lanza nada, aunque lo pida la UI."""


# «Preparar con Claude» se abre en uno de dos modos, el que elige la persona
# (C-0522, decisión 480): pidiendo permiso para cada orden o sin pedirlo. Sin
# el modo escrito la ventana heredaría su `defaultMode` (`auto`…) y no sería
# ninguno de los dos (C-0518). El primero es el de quien no elige: la API, el
# CLI, el secretario y el orquestador. La sesión que el secretario abre en un
# slot (`abrir_en_slot`, C-0585) sigue en cambio el ajuste del dueño: él lo
# eligió así, porque desde el teléfono no se aprueba cada paso.
MODO_PREPARAR = "manual"
MODOS_PREPARAR = ("manual", "bypassPermissions")


def comando(prompt: str, sin_preguntar: bool = False, modo: str = "", ajustes: dict | None = None,
            prompt_de: Path | None = None) -> str:
    """`claude` con un prompt inicial. Sin `-p`: queremos sesión interactiva.

    `sin_preguntar` arranca en `bypassPermissions`. Lo usa `crear_proyecto`,
    donde nadie mira la ventana. El mismo modo lo pide, por `modo`, la
    ventana de «Preparar con Claude» cuando la persona elige «Sin pedir
    permiso» (`preparar_ventana`, 481): es el modo en que más se trabaja, y lo
    decide ella con el aviso delante. Lo que
    sigue sin poder usarlo es lo que el hub lanza solo a partir de lo que
    cuenta alguien de fuera (constructor, implementador, entrevistador; 222 y
    226): ahí la pregunta es la última señal de que el agente se sale del
    guion.

    🔴 `modo` existe porque **sin él se hereda el del usuario, y eso no es
    ninguno**. Se descubrió el 18-sep mirando un agente real: el `settings.json`
    que lo acota estaba puesto y aun así corría en `auto`, o sea aprobándose
    todo — el valor por omisión de esta instalación. Un agente que trabaja a
    partir de lo que cuenta alguien de fuera **tiene que decir en qué modo
    corre**, no confiar en el que hubiera. Los modos que acepta Claude Code son
    `manual`, `acceptEdits`, `auto`, `dontAsk`, `plan` y `bypassPermissions`; el
    de «pregunta siempre» es `manual`.

    🔴 **`manual` es el nombre desde la 2.1.2xx; antes se llamaba `default`**, y
    la 2.1.112 rechaza `manual` y muere al arrancar. Se descubrió con dos
    binarios en la misma máquina y ventanas que encontraban uno u otro según
    quién las abría (decisión 231). No se adivina la versión aquí: se abre con
    el PATH del usuario, que es donde está el `claude` que él usa, y una
    ventana que muere al arrancar se dice en vez de darse por abierta.
    """
    # El modelo va SIEMPRE explícito: sin `--model`, la ventana hereda el
    # `"model"` de `~/.claude/settings.json` —un ajuste suyo, para sus ventanas—
    # y el agente nace en lo que hubiera ahí. Ver `modelos.py`.
    if modo and sin_preguntar:
        raise ValueError("o un modo de permisos o sin preguntar, no los dos")
    permisos = modo or ""
    if sin_preguntar:
        # `--permission-mode` y no `--dangerously-skip-permissions`: son
        # equivalentes, pero el segundo lleva el nombre puesto para que dé
        # miedo escribirlo, y el modo es lo que Claude Code muestra en su barra
        # («⏵⏵ bypass permissions on»). Que se vea en pantalla importa: el
        # usuario tiene que poder saber en qué modo corre lo que está mirando.
        permisos = "bypassPermissions"
    return modelos.linea_claude(modelos.AGENTE, permisos=permisos, prompt=prompt, ajustes=ajustes,
                                prompt_de=prompt_de).comando


_NOMBRE_ENCARGO = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")


def _guardar_encargo(nombre: str, texto: str) -> Path:
    """El encargo de una ventana de «Preparar con Claude», en
    `HUB_HOME/ventanas/<nombre>.txt` (600). Se rehace en cada apertura: es
    lo que Claude lee al arrancar, no un dato que haya que conservar."""
    if not _NOMBRE_ENCARGO.fullmatch(nombre):
        raise ValueError(f"nombre de ventana no válido: «{nombre}»")
    carpeta = config.HUB_HOME / "ventanas"
    carpeta.mkdir(mode=0o700, parents=True, exist_ok=True)
    destino = carpeta / f"{nombre}.txt"
    temporal = carpeta / f".{nombre}.{os.getpid()}.tmp"
    fd = os.open(temporal, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write(texto)
    os.replace(temporal, destino)
    return destino


def linea_completa(linea: str) -> str:
    """La línea con el encargo que lee de su archivo puesto en su sitio, como
    la vería escrita entera: para comprobar qué se le encarga (tests)."""
    def poner(m: re.Match) -> str:
        ruta = shlex.split(m.group(1))[0]
        return shlex.quote(Path(ruta).read_text(encoding="utf-8"))
    return re.sub(r'"\$\(cat (.+?)\)"', poner, linea)


def preparar_ventana(carpeta: str | Path, nombre: str, encargo: str, modo: str = MODO_PREPARAR,
                     ajustes: dict | None = None, session: str = "hub", red: bool = False) -> dict:
    """La ventana de «Preparar con Claude»: `claude` con su encargo, escrito y
    SIN Enter, en `carpeta` (el tercer caso de la regla dura 15).

    La única puerta (decisión 468): la usan los componentes, la red privada de
    /acceso, aplicar kits y publicar una app del estudio. Antes cada uno la
    copiaba, y la de aplicar kits nació sin modo de permisos: heredaba el de la
    persona.

    🔴 `modo` es `manual` o `bypassPermissions` (480); otro, o vacío, lanza
    `ValueError` y no abre nada. Las prohibiciones fijas
    (`permisos_ventana.PROHIBIDO`) van SIEMPRE por `--settings`, en los dos,
    sumadas al `deny` propio de `ajustes`: lo denegado no se aprueba desde el
    diálogo ni se salta sin él. Sin pedir permiso se comprueba aquí, en el
    instante, que la carpeta lo admita (`permisos_ventana.posible`, con `red`
    para lo que cambia lo que la máquina deja ver a la red): quien cae a
    `manual` es la ruta que llama, nunca esta puerta. Y la frase del modo
    (`permisos_ventana.frase`) cierra el encargo.

    Devuelve dónde quedó (`session` y `ventana`) y en qué modo, para que la
    web vaya allí."""
    linea = _linea_preparar(carpeta, nombre, encargo, modo, ajustes, red)
    pane_id = slots.abrir_en(str(carpeta), nombre, session, linea)
    indice = next((p["window_idx"] for p in tmux.listar_paneles() if p["pane_id"] == pane_id), None)
    return {"session": session, "ventana": indice, "modo": modo}


def _linea_preparar(carpeta: str | Path, nombre: str, encargo: str, modo: str,
                    ajustes: dict | None = None, red: bool = False, frase_aparte: bool = False) -> str:
    """El `claude` de una ventana de «Preparar con Claude»: el modo
    comprobado, las prohibiciones fijas en `--settings` y el encargo, con la
    frase del modo al final, leído de su archivo. `frase_aparte` la deja en
    un párrafo propio (lo que necesita un encargo con `/skill`, C-0585).

    Lo comparten la ventana con el comando escrito y sin Enter
    (`preparar_ventana`) y la que se lanza ya corriendo dentro de un slot
    (`abrir_en_slot`, C-0585): las dos tienen que comprobar lo mismo, y una
    copia nacería sin algo (como nació aplicar kits sin modo, 468)."""
    from . import permisos_ventana

    if modo not in MODOS_PREPARAR:
        raise ValueError(f"«Preparar con Claude» se abre pidiendo permiso o sin pedirlo: el modo «{modo}» no es ninguno")
    if not Path(carpeta).is_dir():
        raise ValueError(f"no está en {carpeta}")
    if modo != MODO_PREPARAR:
        se_puede, motivo = permisos_ventana.posible(carpeta, red=red)
        if not se_puede:
            raise permisos_ventana.NoAqui(motivo)
    # El encargo va en un archivo y la línea lo lee: escrito en línea pasaba
    # de los 4095 bytes que admite una shell recién nacida y se cortaba (C-0524).
    frase = permisos_ventana.frase(modo)
    texto = f"{encargo}\n\n{frase.strip()}" if frase_aparte else encargo + frase
    archivo = _guardar_encargo(nombre, texto)
    return comando("", modo=modo, ajustes=permisos_ventana.ajustes(modo, ajustes), prompt_de=archivo)


class SlotOcupado(PermissionError):
    """El slot es de la tarea viva del orquestador: otra sesión dentro le
    mezclaría el trabajo que está esperando (254-256)."""


def abrir_en_slot(con: sqlite3.Connection, slot_id: int, encargo: str, marca: str) -> dict:
    """Una ventana nueva DENTRO de un slot que ya existe, con `claude`
    corriendo y su encargo ya lanzado (C-0585): «ábreme una sesión de Claude
    para X en mi slot de trabajo».

    No es el tercer caso de la regla dura 15 ni pega nada en un panel: el
    encargo es el argumento del proceso (`claude "$(cat <archivo>)"`), como
    el `claude --resume` de «Retomar» (290). Quien llama ya tiene el sí del
    dueño a ese texto; por eso arranca sin que nadie pulse Enter.

    - 🔴 El modo es el del ajuste de «Preparar con Claude»
      (`permisos_ventana.preferencia`, 480), elegido por el dueño para esto
      también: un `/trace` en `manual` se para en cada paso y desde el
      teléfono no se puede aprobar. `PROHIBIDO` va siempre. Donde «Sin pedir
      permiso» no se ofrece (`permisos_ventana.posible`), cae a `manual` y lo
      dice en `nota`: el lado seguro, como `web._preparar_en_modo`.
    - 🔴 La forma del texto está medida en un panel real (C-0585, Claude Code
      2.1.322): `marca` en la primera línea, el encargo y la frase del modo
      en un párrafo aparte. Un encargo que EMPIEZA por `/skill` se come como
      argumentos de la skill todo lo que venga detrás, frase incluida, y con
      la marca detrás de la skill el modelo la tomó por una inyección. Con la
      marca delante es un mensaje normal: el modelo llama a la skill con sus
      argumentos limpios y lee la frase como del dueño. Por eso `marca` no es
      opcional.
    - Nunca en un proyecto `never` (regla dura 7) ni en el slot de la tarea
      viva del orquestador.
    - Se ata al slot (`slots.abrir`), y una ventana que muere al arrancar se
      dice con su motivo (`entrevistador.comprobar_arranque`, 231).

    Devuelve `pane_id`, `modo` y `nota` (lo que haya que decir si cayó a
    `manual`, o None)."""
    from . import entrevistador, orquestador

    encargo = (encargo or "").strip()
    marca = (marca or "").strip()
    if not encargo:
        raise ValueError("hace falta un encargo: sin él la sesión se abre sin nada que hacer")
    if not marca or "\n" in marca:
        raise ValueError("la marca es una línea: es lo que deja leer un /skill del encargo (C-0585)")
    slot = api.slot_para_agentes(con, int(slot_id))
    if not slot:
        raise ValueError(f"no hay ningún slot {slot_id}")
    proyecto = api.obtener_proyecto(con, slot["proyecto_id"])
    # Uno que no está en el índice cuenta como `never`: ante la duda, no.
    if not proyecto or proyecto["guardrail"] == "never":
        raise GuardrailBloqueado(
            f"el proyecto «{slot['proyecto_id']}» tiene guardrail `never` o no está en el registro: "
            "no se abre ninguna sesión ahí")
    viva = orquestador.viva()
    if viva and any(int(a.get("slot_id") or 0) == int(slot_id) for a in viva.get("abiertas", [])):
        raise SlotOcupado(f"ese slot es de la tarea del orquestador {viva['id']}, que sigue viva: "
                          "no abro otra sesión dentro")
    carpeta = _carpeta_de(con, slot)
    if not carpeta:
        raise ValueError(f"«{slot['nombre']}» no tiene ruta y su proyecto no tiene asiento")

    modo, nota = _modo_del_ajuste(carpeta)
    # Un nombre por apertura: dos seguidas al mismo slot no se pisan el
    # archivo antes de que la shell lo lea.
    nombre = f"slot-{int(slot_id)}-{time.strftime('%Y%m%d%H%M%S')}-{secrets.token_hex(3)}"
    _barrer_encargos_de_slot()
    linea = _linea_preparar(carpeta, nombre, f"{marca}\n{encargo}", modo, frase_aparte=True)
    pane_id = slots.abrir(con, int(slot_id), comando=linea, conservar_al_morir=True)
    if not pane_id:
        raise RuntimeError("tmux no devolvió la ventana")
    entrevistador.comprobar_arranque(pane_id)
    return {"pane_id": pane_id, "modo": modo, "nota": nota}


def _carpeta_de(con: sqlite3.Connection, slot: dict) -> str | None:
    """Donde se abre la ventana de un slot: su ruta o el asiento de su proyecto (`slots.abrir`)."""
    return slot["ruta"] or (api.obtener_proyecto(con, slot["proyecto_id"]) or {}).get("asiento")


def _modo_del_ajuste(carpeta: str) -> tuple[str, str | None]:
    """El modo del ajuste de «Preparar con Claude» en esa carpeta, y qué
    decir si cae a `manual` porque ahí no se ofrece sin pedir permiso."""
    from . import permisos_ventana

    modo = permisos_ventana.MODOS[permisos_ventana.preferencia()]
    if modo != MODO_PREPARAR:
        se_puede, motivo = permisos_ventana.posible(carpeta)
        if not se_puede:
            return MODO_PREPARAR, f"Se abrió pidiendo permiso para cada orden: {motivo}."
    return modo, None


def modo_en_slot(con: sqlite3.Connection, slot_id: int) -> str:
    """El modo en que `abrir_en_slot` abriría ahora en ese slot, caída a
    `manual` incluida: lo que el dueño ve al aprobar, y lo que liga su sí
    (`abrir_sesion_en_slot.huella`). Sin slot o sin carpeta, `manual`."""
    slot = api.slot_para_agentes(con, int(slot_id))
    carpeta = _carpeta_de(con, slot) if slot else None
    return _modo_del_ajuste(carpeta)[0] if carpeta else MODO_PREPARAR


#: Lo que vive el archivo del encargo de `abrir_en_slot`. La shell lo lee al
#: nacer, pero no se borra al abrir: con la máquina cargada podría llegar
#: tarde y `claude` arrancaría sin encargo, sin que nada lo dijera. Lo barre
#: la apertura siguiente, así que el último queda hasta que haya otra.
VIDA_ENCARGO_S = 3600


def _barrer_encargos_de_slot() -> None:
    """Fuera los encargos de `abrir_en_slot` de hace más de una hora, al abrir
    otro: cada apertura deja uno con nombre propio, y el texto puede nombrar algo suyo
    que no tiene por qué quedarse en el disco."""
    limite = time.time() - VIDA_ENCARGO_S
    for viejo in (config.HUB_HOME / "ventanas").glob("slot-*.txt"):
        try:
            if viejo.stat().st_mtime < limite:
                viejo.unlink()
        except OSError as exc:
            print(f"[agentes] no se pudo borrar el encargo viejo {viejo.name}: {exc}", flush=True)


def lanzar(
    con: sqlite3.Connection,
    proyecto_id: str,
    prompt: str,
    nombre_ventana: str = "agente",
    ruta: str | None = None,
    sin_preguntar: bool = False,
) -> dict:
    """Abre la ventana y devuelve dónde quedó, para que la UI navegue allí."""
    proyecto = api.obtener_proyecto(con, proyecto_id)
    if not proyecto:
        raise ValueError(f"proyecto desconocido: {proyecto_id}")

    # `claude ''` abre una sesión con un argumento vacío en vez de fallar, así
    # que la ventana se crearía y nadie sabría por qué el agente no hace nada.
    if not prompt.strip():
        raise ValueError("hace falta un prompt: sin él la ventana se abre sin encargo")

    # `never` significa nunca, aunque la petición venga de la propia UI:
    # primero se cambia el guardrail en projects.yml (regla dura 7).
    if proyecto["guardrail"] == "never":
        raise GuardrailBloqueado(
            f"«{proyecto['nombre']}» tiene guardrail `never`. "
            "Cámbialo en projects.yml si de verdad quieres lanzar agentes ahí."
        )

    destino = ruta or proyecto["asiento"]
    if not destino:
        raise ValueError(f"«{proyecto['nombre']}» no tiene asiento donde abrir la ventana")

    session = slots.sesion_para(con, proyecto_id)
    # El PATH de usuario, o el agente arranca sin las herramientas del usuario:
    # `hub-web` corre bajo systemd y su PATH no trae `~/.local/bin`.
    entorno = {"PATH": tmux.path_de_usuario()}
    if not tmux.existe_sesion(session):
        tmux.nueva_sesion(session, destino)

    indice = tmux.nueva_ventana(session, destino, nombre_ventana[:40],
                                comando(prompt, sin_preguntar), entorno)
    return {"session": session, "ventana": indice, "ruta": destino}


# ─────────────────────── crear un proyecto desde el chat ───────────────────
#
# El reparto, y es lo que hace que esto sea seguro sin pedirle permisos al
# asistente:
#
#   El hub   crea la carpeta VACÍA, la acota con permisos y da el alta en su
#            propio registro. Nada de eso toca un repo ajeno.
#   El agente rellena el proyecto, dentro de esa carpeta y sólo dentro.
#
# El asistente sigue siendo de sólo lectura: no escribe nada de esto. Pide, y el
# hub lanza. Así los permisos no dependen de qué proyecto se esté hablando en
# mitad de una conversación, que era lo que hacía frágil la otra vía.

_ID_VALIDO = re.compile(r"[a-z0-9][a-z0-9-]*")


class CarpetaOcupada(FileExistsError):
    """La ruta ya tiene contenido: no es un proyecto en blanco."""


def _acotar_permisos(destino: Path) -> None:
    """Deja al agente escribir en su carpeta y en ninguna otra.

    🔴 Tres cosas que se pagaron midiéndolas, y que parecen detalles:

    1. `Edit(ruta)` y NO `Write(ruta)`. Las reglas de ruta sólo se evalúan para
       `Edit`, que cubre todas las herramientas de edición; un `Write(ruta)` se
       ignora y el agente acaba pidiendo permiso para todo.
    2. La ruta absoluta necesita `//` delante. Sin la doble barra el patrón no
       casa con nada y no avisa: parecería concedido y no lo estaría.
    3. `hasTrustDialogAccepted`. Un workspace sin confiar **descarta el `allow`
       entero**, así que sin esto el agente arrancaría sin ninguno de sus
       permisos en una máquina recién instalada.
    """
    conf = destino / ".claude"
    conf.mkdir(parents=True, exist_ok=True)
    patron = "//" + str(destino).lstrip("/").rstrip("/") + "/**"

    # 🔴 Y LEER las skills y semillas del hub. Salió probándolo de verdad: el
    # agente arrancaba, leía «usa la skill nuevo-proyecto», no la encontraba
    # —vive en el repo del hub y él corre en la carpeta nueva— y se ponía a
    # rastrear `~/.claude/skills/` pidiendo permisos. El prompt mandaba usar
    # algo que el agente no podía ver.
    #
    # Lectura y sólo lectura, y sólo de esas dos carpetas: es lo que necesita
    # para seguir el procedimiento y aplicar la capa base.
    hub = str(config.RAIZ_REPO).lstrip("/").rstrip("/")
    (conf / "settings.json").write_text(
        json.dumps(
            {
                "permissions": {
                    "allow": [
                        f"Edit({patron})",
                        f"Read(//{hub}/.claude/skills/**)",
                        f"Read(//{hub}/semillas/**)",
                        # El gestor de kits, que sólo consulta: `listar` y
                        # `ruta`. Sin esto el agente se queda pidiendo permiso
                        # en mitad del procedimiento que se le acaba de mandar
                        # seguir. Y poder LEERLO antes de ejecutarlo, que es lo
                        # que hace por su cuenta y es buena costumbre.
                        f"Bash(bash {config.RAIZ_REPO}/scripts/kit.sh:*)",
                        f"Read(//{hub}/scripts/**)",
                    ],
                    # Y hasta aquí. La lista cubre el procedimiento entero.
                    # Fuera de su carpeta no escribe. No está en `deny` a
                    # propósito: si de verdad hace falta tocar algo de fuera,
                    # que lo pregunte y lo apruebe un humano — `deny` ni
                    # siquiera deja llegar la pregunta.
                    #
                    # 🔴 Ojo: `crear_proyecto` lanza al agente en
                    # `bypassPermissions`, así que en la PRIMERA sesión esta
                    # lista no le frena — la premisa de «que pregunte, con el
                    # usuario mirando» no se cumplía ahí, porque quien lanza es
                    # el asistente y nadie está mirando esa ventana. Esto sigue
                    # escrito porque vale para todo lo demás: cualquier agente
                    # lanzado luego sobre esta carpeta, o esta misma sesión si
                    # se reanuda sin el modo, quedan acotados por él.
                    "deny": [],
                }
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    confiar(destino)


def confiar(destino: Path) -> None:
    """Marca la carpeta como de confianza en `~/.claude.json`.

    Sin esto Claude Code ignora las entradas de `allow` del proyecto —lo dice
    por stderr y sigue— y el agente se queda pidiendo permiso para cada archivo
    de su propia carpeta.
    """
    conf = Path.home() / ".claude.json"
    try:
        datos = json.loads(conf.read_text(encoding="utf-8")) if conf.exists() else {}
    except (OSError, json.JSONDecodeError):
        # No poder marcar la confianza no impide crear el proyecto: el agente
        # pedirá permiso y el usuario lo dará. Romper `~/.claude.json` sí sería
        # grave, así que ante la duda no se toca.
        return
    proyectos = datos.setdefault("projects", {})
    if not isinstance(proyectos, dict):
        return
    proyectos.setdefault(str(destino), {})["hasTrustDialogAccepted"] = True
    tmp = conf.with_suffix(".json.hub-tmp")
    try:
        tmp.write_text(json.dumps(datos), encoding="utf-8")
        tmp.replace(conf)   # atómico: nunca se queda a medias
    except OSError:
        tmp.unlink(missing_ok=True)


def _rutas_existentes(rutas: list[str] | None) -> list[str]:
    """Las rutas declaradas, absolutas y comprobadas. Las usan crear y anexar.

    🔴 Se comprueba que existan, y no es puntillismo: lo que se declara SE MIDE,
    y medir sobre una carpeta inexistente no da error, da un cero. Un cero en
    «commits sin respaldo» se lee como «está todo a salvo», así que una ruta
    mal escrita aquí produce exactamente la tranquilidad falsa que el hub
    existe para evitar.
    """
    apuntadas: list[str] = []
    for cruda in (rutas or []):
        cruda = str(cruda).strip()
        if not cruda:
            continue
        camino = Path(cruda).expanduser()
        if not camino.is_absolute():
            raise ValueError(f"la ruta tiene que ser absoluta: «{cruda}»")
        if not camino.is_dir():
            raise ValueError(
                f"«{camino}» no existe o no es una carpeta. Lo que se declara se"
                " mide, y medir sobre algo que no está da un cero que parece"
                " «no hay nada sin respaldar»."
            )
        apuntadas.append(str(camino))
    return apuntadas


def anexar_proyecto(
    con: sqlite3.Connection,
    id_proyecto: str,
    nombre: str,
    ruta: str,
    dominio: str = "personal",
    guardrail: str = "ask",
    estado_ref: str = "",
    rutas: list[str] | None = None,
    patrones: list[str] | None = None,
    contenedores: list[str] | None = None,
    tipo: str = "proyecto",
) -> dict:
    """Da de alta en el registro un proyecto que YA existe. Sin tocarlo.

    Es lo primero que hace quien estrena el hub, y hasta ahora sólo se podía
    con la skill `anexar-proyecto` desde una sesión de Claude Code o editando
    `projects.yml` a mano: desde el chat del asistente, no (decisión 271).

    🔴 Ni `git init`, ni permisos, ni ningún agente dentro: anexar es declarar
    lo que hay. Lo único que se escribe es el registro del hub, que es suyo.
    Y el `estado_ref`, si se da, **tiene que existir**: un puntero inventado hace
    que el hub enseñe como «estado actual» algo que no lo es.
    """
    id_proyecto = (id_proyecto or "").strip()
    nombre = (nombre or "").strip()
    estado_ref = (estado_ref or "").strip()
    if not _ID_VALIDO.fullmatch(id_proyecto):
        raise ValueError(
            f"«{id_proyecto}» no sirve como id: minúsculas, números y guiones."
            " El id no se puede cambiar después."
        )
    if not nombre:
        raise ValueError("hace falta un nombre.")
    if dominio not in ("personal", "laboral"):
        raise ValueError("el dominio es `personal` o `laboral`.")
    if guardrail not in ("auto", "ask", "never"):
        raise ValueError("el guardrail es `auto`, `ask` o `never`.")
    if tipo not in ("proyecto", "kit"):
        raise ValueError("el tipo es `proyecto` o `kit`.")
    for campo, valor in (("rutas", rutas), ("patrones", patrones), ("contenedores", contenedores)):
        if valor is not None and not isinstance(valor, list):
            raise ValueError(f"`{campo}` es una lista, aunque sólo haya una: [{valor!r}]")
    carpeta = Path(ruta or "").expanduser()
    if not carpeta.is_absolute():
        raise ValueError(f"la ruta tiene que ser absoluta: «{ruta}»")
    if not carpeta.is_dir():
        raise ValueError(f"«{carpeta}» no existe o no es una carpeta.")
    if not any(carpeta.iterdir()):
        raise ValueError(
            f"«{carpeta}» está vacía: eso es un proyecto nuevo, no uno que anexar"
            " (`hub nuevo-proyecto`)."
        )
    if estado_ref and not (carpeta / estado_ref).is_file():
        raise ValueError(
            f"«{estado_ref}» no existe dentro de {carpeta}. Si el proyecto no tiene"
            " documento de estado, déjalo vacío: no tener puntero también es información."
        )
    if api.obtener_proyecto(con, id_proyecto):
        raise ValueError(f"ya hay un proyecto con el id «{id_proyecto}».")
    for otro in registry.cargar():
        if otro.asiento and Path(otro.asiento).expanduser() == carpeta:
            raise ValueError(f"esa carpeta ya está registrada como «{otro.id}».")

    # `rutas`, `patrones` y `contenedores` son lo que antes obligaba a editar
    # el registro a mano desde la skill (C-0039): ahora todo alta pasa por aquí.
    registry.añadir_proyecto({
        "id": id_proyecto, "nombre": nombre, "dominio": dominio,
        "asiento": str(carpeta), "estado_ref": estado_ref,
        "guardrail": guardrail, "status": "activo",
        "rutas": _rutas_existentes(rutas), "patrones": patrones or [],
        "contenedores": contenedores or [], "tipo": "" if tipo == "proyecto" else tipo,
    })
    registry.sincronizar(con, registry.cargar())
    return {"id": id_proyecto, "ruta": str(carpeta), "estado_ref": estado_ref or None,
            "git": (carpeta / ".git").exists()}


def crear_proyecto(
    con: sqlite3.Connection,
    id_proyecto: str,
    nombre: str,
    ruta: str,
    dominio: str = "personal",
    guardrail: str = "ask",
    estado_ref: str = "ESTADO.md",
    rutas: list[str] | None = None,
) -> dict:
    """Crea la carpeta, la acota, da el alta y lanza al agente a rellenarla.

    `rutas` son repos que YA EXISTEN y que no se tocan: se declaran para que el
    hub los mida —commits sin respaldo, ramas, worktrees— y nada más. Es el
    patrón del asiento de orquestación: una carpeta nueva donde vive la
    estructura del hub, y el código donde ya estaba.

    🔴 Sirve para repos que no se pueden modificar, y esa garantía no la da esta
    función: la da `_acotar_permisos`, que acota al agente a la carpeta creada.
    Lo que se declara aquí queda FUERA de ese permiso, así que es medible y no
    escribible — que es justo lo que se quiere.
    """
    id_proyecto = (id_proyecto or "").strip()
    nombre = (nombre or "").strip()
    if not _ID_VALIDO.fullmatch(id_proyecto):
        raise ValueError(
            f"«{id_proyecto}» no sirve como id: minúsculas, números y guiones."
            " El id no se puede cambiar después."
        )
    if not nombre:
        raise ValueError("hace falta un nombre.")
    if dominio not in ("personal", "laboral"):
        raise ValueError("el dominio es `personal` o `laboral`.")
    if guardrail not in ("auto", "ask", "never"):
        raise ValueError("el guardrail es `auto`, `ask` o `never`.")

    destino = Path(ruta).expanduser()
    if not destino.is_absolute():
        raise ValueError(f"la ruta tiene que ser absoluta: «{ruta}»")

    # 🔴 «Una carpeta en blanco no tiene nada que perder» es cierto — pero es una
    # garantía que hay que COMPROBAR, no suponer. Una ruta mal escrita apuntando
    # a algo que ya existe es justo el caso en que dar permisos amplios duele, y
    # es el error más fácil de cometer dictando una ruta por chat.
    if destino.exists() and any(destino.iterdir()):
        raise CarpetaOcupada(
            f"«{destino}» ya tiene contenido. Para eso está «anexa mi proyecto»,"
            " que registra lo que ya existe sin tocarlo."
        )

    if api.obtener_proyecto(con, id_proyecto):
        raise ValueError(f"ya hay un proyecto con el id «{id_proyecto}».")

    apuntadas = _rutas_existentes(rutas)

    destino.mkdir(parents=True, exist_ok=True)
    # Con git desde el minuto uno: el hub mide commits sin respaldo, y un
    # proyecto sin git es invisible para esa medición.
    subprocess.run(["git", "init", "-b", "main"], cwd=destino,
                   capture_output=True, check=False)
    _acotar_permisos(destino)

    # El alta la hace el hub: `projects.yml` es su registro. Si el agente tuviera
    # que escribirlo, necesitaría permiso fuera de su carpeta.
    registry.añadir_proyecto({
        "id": id_proyecto, "nombre": nombre, "dominio": dominio,
        "asiento": str(destino), "estado_ref": estado_ref,
        "guardrail": guardrail, "status": "activo", "rutas": apuntadas,
    })
    proyectos = registry.cargar()
    registry.sincronizar(con, proyectos)

    # 🔴 El guardrail se comprueba DESPUÉS de crear, y el fallo no se propaga.
    # Salió probándolo: con `never` la llamada devolvía error mientras el
    # proyecto quedaba creado y dado de alta — el usuario veía «bloqueado» y no
    # se enteraba de que ya existía. Crear la identidad es legítimo con
    # cualquier guardrail; lo que `never` prohíbe es poner a trabajar a un
    # agente dentro. Así que se crea, no se lanza, y se DICE.
    try:
        lanzado = lanzar(
            con, id_proyecto, _PROMPT_NUEVO.format(
                nombre=nombre, id=id_proyecto, ruta=destino, estado_ref=estado_ref,
            skill=config.RAIZ_REPO / '.claude' / 'skills' / 'nuevo-proyecto' / 'SKILL.md',
            hub=config.RAIZ_REPO,
            apuntadas=_texto_apuntadas(apuntadas),
            ),
            nombre_ventana="nuevo-proyecto", ruta=str(destino),
            # 🔴 Sin preguntar, y SÓLO aquí. La razón no es la comodidad: es que
            # quien lanza esto es el asistente desde el chat, así que **nadie
            # está mirando esa ventana**. Una pregunta en un panel que nadie ve
            # no es una salvaguarda, es un cuelgue: el asistente informa de que
            # «la otra sesión está trabajando» —el hub sólo distingue
            # `trabajando` de `detenido`, no sabe que hay una aprobación
            # esperando— y el trabajo se queda parado sin que se sepa por qué.
            # Pasó el 2026-09-02 y es lo que lo motiva.
            #
            # Lo que lo hace aceptable es que aquí la carpeta la acaba de crear
            # el hub y está VACÍA: no hay nada que romper dentro, y el
            # `settings.json` de al lado sigue acotando al agente si alguien
            # reanuda la sesión sin este modo.
            sin_preguntar=True,
        )
    except GuardrailBloqueado as exc:
        return {
            "id": id_proyecto, "ruta": str(destino), "agente": False,
            "aviso": f"{exc} El proyecto está creado y registrado, pero vacío:"
                     " tendrás que montarlo tú o cambiar el guardrail.",
        }
    return {"id": id_proyecto, "ruta": str(destino), "agente": True, **lanzado}


def _texto_apuntadas(rutas: list[str]) -> str:
    """El párrafo del prompt que nombra los repos declarados, si los hay.

    🔴 Decírselo importa tanto como acotarle el permiso. El agente que ve un
    proyecto «vacío» cuyo código está en otra parte tiende a proponer moverlo o
    clonarlo ahí — que es exactamente lo que no se puede hacer cuando esos repos
    son de otro equipo. Que lo lea evita la propuesta, no sólo el destrozo.
    """
    if not rutas:
        return ""
    lista = "\n".join(f"    - {r}" for r in rutas)
    return (
        "\nEste proyecto se orquesta desde esta carpeta, pero SU CÓDIGO VIVE"
        " FUERA, en repos que ya existen y que están declarados en el hub para"
        f" medirlos:\n\n{lista}\n\n"
        "🔴 Esos repos son de SÓLO LECTURA para ti, y no por una limitación"
        " técnica que haya que rodear: puede que sean de otro equipo o que no se"
        " puedan tocar. No escribas en ellos, no los muevas, no los clones aquí y"
        " no propongas reorganizarlos. Toda la estructura del hub —capa base,"
        " kits, documento de estado— va en ESTA carpeta, y desde aquí se apunta a"
        " ellos. Si crees que hace falta tocar alguno, dilo y para.\n"
    )


# El encargo. No repite la skill `nuevo-proyecto`: la INVOCA, para que no haya
# dos versiones del procedimiento que se separen con el tiempo. Y le dice qué
# está hecho ya, o el agente volvería a preguntar lo que el usuario acaba de
# contestar en el chat.
_PROMPT_NUEVO = """\
Lee y sigue este procedimiento para terminar de montar este proyecto:

    {skill}

Es la skill `nuevo-proyecto` del hub. No la tienes cargada como skill porque
corres en la carpeta del proyecto y ella vive en la del hub: léela con Read, que
para eso tienes permiso. No la copies aquí.

El hub está en {hub}. Todo lo que necesitas de allí, con la ruta hecha — úsalas
tal cual en vez de buscar, que es lo único que tienes permiso para tocar fuera:

    bash {hub}/scripts/kit.sh listar        # qué kits hay y qué aporta cada uno
    bash {hub}/scripts/kit.sh ruta base     # dónde está la semilla de la capa base

Ya está hecho, NO lo repitas ni lo preguntes:
- La carpeta existe y tiene `git init` (rama main): {ruta}
- El alta en el registro del hub: id `{id}`, nombre «{nombre}», estado_ref `{estado_ref}`
{apuntadas}

Te toca, dentro de ESTA carpeta y sólo dentro:
1. Aplicar la capa base y rellenar sus marcadores.
2. Crear `{estado_ref}` vacío pero con su forma: qué estado tiene, qué hacer al
   volver, qué está bloqueado.
3. Un primer commit.
4. Terminar con un resumen de tres líneas: qué quedó creado, en qué rama, y la
   lista de kits disponibles con lo que aporta cada uno.

🔴 **NO te pares a preguntar nada, ni siquiera qué kits aplicar.** Nadie está
mirando esta ventana: la lanzó el asistente desde el chat, y una pregunta aquí
no espera a nadie — deja el trabajo colgado y desde fuera se ve como «está
trabajando». Aplicar kits es una decisión suya y la tomará después, con tu lista
delante y en la conversación donde sí está. Tú déjalo montado y termina.

**No apliques ningún kit por tu cuenta**, ni siquiera si parece obvio: el único
que se aplica sin preguntar es la capa base, y ya está en el paso 1.

Si algo te pide escribir fuera de esta carpeta, para y dilo: no tienes permiso ahí
y es a propósito.
"""


# ─────────────────────── aplicar kits, pedido desde el chat ─────────────────
#
# 🔴 El asistente no escribe en los proyectos (decisión 69) y un kit toca
# muchos archivos de un repo con historia: eso se revisa mirando los diffs.
# Pero «aplícale los kits» dicho en el chat se quedaba en un «hazlo tú» con
# un prompt que copiar, y el 21-oct ni eso: el asistente no sabía qué kits
# había. Así que el hub prepara la ventana y no la lanza (decisión 287): la
# abre en la carpeta del proyecto con el encargo ESCRITO y sin Enter —el
# tercer caso de la regla dura 15, el de «Restaurar»—. El Enter lo pone la
# persona, y la sesión que arranca es la suya, con sus permisos y sus diffs.


def preparar_kits(con: sqlite3.Connection, proyecto_id: str, ids: list[str],
                  modo: str = MODO_PREPARAR) -> dict:
    """Abre una ventana en el proyecto con el encargo de aplicar esos kits, sin Enter.

    `modo` es el de `preparar_ventana`. Sin pedir permiso, el guardrail del
    índice también cuenta (`permisos_ventana.SIN_OFRECER_EN`), además del del
    registro que mira la puerta: lanza `permisos_ventana.NoAqui`."""
    from . import kits as _kits
    from . import permisos_ventana

    proyecto = api.obtener_proyecto(con, proyecto_id)
    if not proyecto:
        raise ValueError(f"no hay ningún proyecto «{proyecto_id}».")
    if proyecto["guardrail"] == "never":
        raise GuardrailBloqueado(
            f"«{proyecto['nombre']}» tiene guardrail `never`: ahí no se prepara "
            "trabajo. Cámbialo en projects.yml si de verdad quieres aplicarle kits."
        )
    if not proyecto["asiento"] or not Path(proyecto["asiento"]).is_dir():
        raise ValueError(f"«{proyecto['nombre']}» no tiene una carpeta donde aplicarlos.")
    if modo != MODO_PREPARAR and proyecto["guardrail"] in permisos_ventana.SIN_OFRECER_EN:
        raise permisos_ventana.NoAqui(
            f"el proyecto «{proyecto['nombre']}» tiene guardrail {proyecto['guardrail']}")

    catalogo = _kits.catalogo()
    pedidos = list(dict.fromkeys(i.strip() for i in ids if i and i.strip()))
    if not pedidos:
        raise ValueError("hace falta al menos un kit.")
    desconocidos = [i for i in pedidos if i not in catalogo]
    if desconocidos:
        raise ValueError(
            f"no están en el catálogo: {', '.join(desconocidos)}. "
            f"Los que hay: {', '.join(sorted(catalogo))}."
        )

    hub = config.RAIZ_REPO
    lista = ", ".join(f"`{i}`" for i in pedidos)
    prompt = (
        f"Aplica a este proyecto los kits {lista} del hub, de uno en uno y en ese orden. "
        f"El procedimiento es la skill aplicar-kit del hub: léela en "
        f"{hub}/.claude/skills/aplicar-kit/SKILL.md. Para cada kit, "
        f"`bash {hub}/scripts/kit.sh aplicar <kit> {proyecto_id}` te da el plan. "
        + ("Enséñame lo que vas a escribir antes de escribirlo, y haz un commit por kit. "
           if modo == MODO_PREPARAR else
           "Haz un commit por kit, y al acabar cada uno dime en llano qué archivos cambió. ")
        + "Si un kit pide algo fuera de esta carpeta (un bot, un servicio, una clave), "
        "no lo hagas: apúntalo y dímelo al final, con los pasos."
    )
    # Por la puerta común y con su modo escrito: antes nacía sin modo y
    # heredaba el de la persona (468). Sin pedir permiso, «Enséñame lo que vas
    # a escribir» sería una pregunta en el chat a cada archivo: se cuenta al
    # acabar cada kit, en su commit.
    hecho = preparar_ventana(proyecto["asiento"], "kits", prompt, modo=modo,
                             session=slots.sesion_para(con, proyecto_id))
    return {**hecho, "kits": pedidos, "ruta": proyecto["asiento"]}


# --------------------------------------------------------------------------- #
# Kits
# --------------------------------------------------------------------------- #

# 🔴 Las dos líneas de la semilla que el hub sí rellena, y sólo esas dos.
#
# `semillas/kit/kit.yml` trae `id: mi-kit` y `nombre: Mi kit` como valores de
# EJEMPLO —no marcadores `@ASI@`, porque `@` no puede abrir un escalar plano en
# YAML y la plantilla no parseaba—. Copiarla tal cual dejaba un kit recién
# creado llamándose `mi-kit`: el segundo que hicieras chocaba con el primero, y
# el choque aparecía mucho después, al medirlo.
#
# Se anclan al principio de línea a propósito. Un reemplazo del texto suelto
# tocaría también los comentarios que explican por qué son valores de ejemplo, y
# el archivo dejaría de contar su propio porqué.
_ID_SEMILLA = re.compile(r"^id: mi-kit$", re.MULTILINE)
_NOMBRE_SEMILLA = re.compile(r"^nombre: Mi kit$", re.MULTILINE)


def crear_kit(
    con: sqlite3.Connection,
    id_kit: str,
    nombre: str,
    ruta: str,
    guardrail: str = "ask",
) -> dict:
    """Crea el repo de un kit desde la semilla y lanza al agente que lo diseña.

    Mismo reparto que `crear_proyecto`, y por el mismo motivo: el hub pone la
    carpeta, la semilla y el alta —cosas suyas—, y el contenido lo escribe un
    agente dentro de esa carpeta y sólo dentro.

    🔴 El kit se crea en SU PROPIO REPO, nunca dentro de
    `~/.local/share/hub/kits/<id>/<versión>/`. Esa otra carpeta es el repositorio
    local de instalación, con la versión en la ruta —el equivalente de `~/.m2`—:
    escribir ahí hace que `kit.sh instalar` vea la carpeta, se cortocircuite y
    responda `✓ instalado` sin haber clonado ni resuelto ningún tag. Un éxito que
    no ocurrió.
    """
    id_kit = (id_kit or "").strip()
    nombre = (nombre or "").strip()
    if not _ID_VALIDO.fullmatch(id_kit):
        raise ValueError(
            f"«{id_kit}» no sirve como id de kit: minúsculas, números y guiones."
            " El id no se puede cambiar después: es como lo referencian sus"
            " consumidores."
        )
    if not nombre:
        raise ValueError("hace falta un nombre.")
    if guardrail not in ("auto", "ask", "never"):
        raise ValueError("el guardrail es `auto`, `ask` o `never`.")

    destino = Path(ruta).expanduser()
    if not destino.is_absolute():
        raise ValueError(f"la ruta tiene que ser absoluta: «{ruta}»")
    if destino.exists() and any(destino.iterdir()):
        raise CarpetaOcupada(
            f"«{destino}» ya tiene contenido. Un kit nace vacío, desde la"
            " semilla: extraerlo de un proyecto que ya lo tenía produce una"
            " copia de ese proyecto, con sus rutas y su stack dentro."
        )
    if api.obtener_proyecto(con, id_kit):
        raise ValueError(f"ya hay un proyecto o kit con el id «{id_kit}».")

    semilla = config.RAIZ_REPO / "semillas" / "kit"
    if not (semilla / "kit.yml").is_file():
        raise RuntimeError(f"no encuentro la semilla de kit en {semilla}")

    destino.mkdir(parents=True, exist_ok=True)
    shutil.copytree(semilla, destino, dirs_exist_ok=True)

    manifiesto = destino / "kit.yml"
    texto = manifiesto.read_text(encoding="utf-8")
    texto = _ID_SEMILLA.sub(f"id: {id_kit}", texto, count=1)
    texto = _NOMBRE_SEMILLA.sub(f"nombre: {nombre}", texto, count=1)
    manifiesto.write_text(texto, encoding="utf-8")

    subprocess.run(["git", "init", "-b", "main"], cwd=destino,
                   capture_output=True, check=False)
    _acotar_permisos(destino)

    registry.añadir_proyecto({
        "id": id_kit, "nombre": nombre, "tipo": "kit", "dominio": "personal",
        "asiento": str(destino), "estado_ref": "CHANGELOG.md",
        "guardrail": guardrail, "status": "activo",
    })
    registry.sincronizar(con, registry.cargar())

    # Mismo orden que en `crear_proyecto`, y por el mismo fallo medido: con
    # `never` el kit queda creado y registrado, y decirlo evita que el usuario
    # crea que no ha pasado nada.
    try:
        lanzado = lanzar(
            con, id_kit, _PROMPT_KIT.format(
                nombre=nombre, id=id_kit, ruta=destino,
                skill=config.RAIZ_REPO / ".claude" / "skills" / "nuevo-kit" / "SKILL.md",
                hub=config.RAIZ_REPO,
            ),
            nombre_ventana="nuevo-kit", ruta=str(destino),
        )
    except GuardrailBloqueado as exc:
        return {
            "id": id_kit, "ruta": str(destino), "agente": False,
            "aviso": f"{exc} El kit está creado y registrado, con la semilla"
                     " dentro, pero sin diseñar: tendrás que montarlo tú o"
                     " cambiar el guardrail.",
        }
    return {"id": id_kit, "ruta": str(destino), "agente": True, **lanzado}


# Igual que `_PROMPT_NUEVO`: INVOCA la skill en vez de repetirla, para que no
# haya dos versiones del procedimiento separándose con el tiempo.
_PROMPT_KIT = """\
Lee y sigue este procedimiento para diseñar este kit:

    {skill}

Es la skill `nuevo-kit` del hub. No la tienes cargada como skill porque corres
en la carpeta del kit y ella vive en la del hub: léela con Read, que para eso
tienes permiso. No la copies aquí.

El hub está en {hub}:

    bash {hub}/scripts/kit.sh listar        # qué kits hay ya, para no duplicar
    bash {hub}/scripts/kit.sh verificar {id}   # comprueba este manifiesto

Ya está hecho, NO lo repitas ni lo preguntes:
- La carpeta existe, con la semilla dentro y `git init` (rama main): {ruta}
- `kit.yml` ya tiene su `id` (`{id}`) y su `nombre` («{nombre}») puestos
- El alta en el registro del hub, con `tipo: kit`

Te toca, dentro de ESTA carpeta y sólo dentro. Empieza por el paso 1 de la
skill, que son las cuatro preguntas: PREGÚNTALAS antes de escribir nada, porque
de la primera —qué capacidad aporta, en una frase que empiece por un verbo— sale
todo lo demás.

Después, rellena el manifiesto: `descripcion`, `expone`, `consume`, `requiere` y
`aplica` con el modo de cada archivo. Y las notas de mantenimiento.

🔴 Dos cosas que la skill explica y que no puedes saltarte:
- Una plantilla que nombra el proyecto que la originó no es una plantilla, es
  una copia. Si aquí acaba una ruta, un stack o un concepto de un proyecto
  concreto, el segundo consumidor tendrá que reescribirlo entero.
- Un kit no se da por bueno hasta verlo acertar Y verlo fallar. Aplicarlo a un
  consumidor real, romper un archivo a propósito, comprobar que la deriva lo
  marca, restaurarlo y comprobar que vuelve. Un verde que nadie ha visto en rojo
  no es evidencia.

Si algo te pide escribir fuera de esta carpeta, para y dilo: no tienes permiso
ahí y es a propósito.
"""
