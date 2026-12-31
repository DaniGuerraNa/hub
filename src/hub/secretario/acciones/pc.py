"""Hacer cosas en la PC del dueño (definición 5.3, decisión 313).

- **Abrir una pantalla del hub** en su navegador de Windows: la abre el agente
  de Reuniones, que ya habla con el hub cada segundo y la abre pegada a su
  sesión de Windows. Sólo pantallas del hub, nunca una web de fuera. (La 313
  decía que WSL no podía lanzar programas de Windows; desde el 7-nov se sabe
  que sí, también bajo systemd de usuario, y por eso leer la PC va directo por
  `hub.diagnostico`. Lo que cambie algo en la PC sigue por el agente, o no va:
  decisión 386.)
- **Abrir en su PC una página web o un archivo** (C-0572, decisión 505): por
  el mismo agente. Una página sólo http(s), y en `auto` sólo si la dirección
  la escribió él o salió de una investigación; si no, pide su sí viéndola. Un
  archivo o una carpeta de sus lugares de la PC (C-0573), sólo de ver. Abrir
  una pestaña no es manejar el navegador (390). Programas, no.
- **Abrir la ventana de un slot** en tmux, como el botón «Lanzar»: la misma
  función (`slots.abrir`), que deja la shell lista y no escribe nada en ella.
- **Escribirle a la sesión de un slot** (C-0225, decisión 395): el mensaje que
  el dueño le pidió pasar a su Claude Code ya abierto, para seguir él después
  en esa misma sesión. Por `entrega.entregar`, con su sí a ese texto.
- **Abrir una sesión de Claude nueva en un slot** (C-0585, decisión 513): con
  su encargo ya lanzado, por `agentes.abrir_en_slot`, con su sí a ese texto.
- **Mirar y cambiar en su Windows con una orden de PowerShell** (C-0240,
  decisión 404): `mirar_en_pc` sólo corre lo que `orden_pc` admite como
  lectura del estado del sistema; `cambiar_en_pc`, lo demás, con su sí a esa
  orden exacta y caducado a los 15 min. Las dos, sólo con él delante.
- **Arreglar la PC** (C-0575, decisión 508): `arreglar_pc`, uno de la lista
  cerrada `hub.arreglo_pc.ARREGLOS`; y `administrar_en_pc`, una orden suya
  con administrador, siempre con su sí a la orden exacta (huella), un revisor
  aparte, nunca tras leer texto de terceros y con el aviso de UAC de Windows.
  Lo que pide administrador sólo sale por `orden_pc.administrar`.

🔴 Todas comprueban que salió (regla dura 17): abrir en la PC espera a que el
agente confirme que la abrió; abrir un slot, a que tmux devuelva el panel;
abrir una sesión, además, a que no muera al arrancar; y escribir en una
sesión, a ver salir el mensaje (`entrega.entregar`).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time

from ... import api, arreglo_pc, db, entrega, orden_pc, orquestador, reuniones, slots, tmux, tui
from .. import admin_pc, archivos, memoria
from ..piezas import Accion

#: La primera línea de lo que el secretario escribe en una sesión. Lo redacta
#: el modelo a partir de lo que dijo el dueño, no lo escribió él (como razona
#: la 351): la sesión tiene que saber quién le habla, y es también lo que busca
#: `respuesta_de_sesion` para leer lo que contestó. No es `entrega.marcar`, que
#: es para lo que llega de terceros.
MARCA_SESION = "[Del secretario, por encargo del dueño]"

ESPERA_S = 6


class AbrirEnPc(Accion):
    id = "abrir_en_pc"
    gesto = "pc"
    nombre = "Abrirte una pantalla en la PC"
    resumen = "Abre una pantalla del hub en el navegador de tu PC (lo hace el agente de Windows)."
    descripcion = ("Abre una pantalla del hub en el navegador de la PC del dueño, para que la vea en grande. "
                   "`ruta` es una ruta del hub: «/trabajo», «/trabajo?slot=3», «/reuniones/AAAAMMDD-HHMMSS», "
                   "«/proyecto/<id>», «/respaldo», «/secretario?p=pendientes». Una página de fuera, con "
                   "abrir_web_en_pc; un archivo o carpeta, con abrir_archivo_en_pc.")
    parametros = {"type": "object", "properties": {"ruta": {"type": "string"}}, "required": ["ruta"]}
    riesgo = "reversible"
    nivel_inicial = "auto"

    def ejecutar(self, con, params):
        a = reuniones.agente_que_abre()
        if not a.get("vivo"):
            raise RuntimeError("el agente de Windows no está conectado: sin él no puedo abrir nada en la PC")
        pid = reuniones.pedir_abrir(params["ruta"])
        fin = time.monotonic() + ESPERA_S
        while time.monotonic() < fin:
            if reuniones.abierta(pid):
                return f"abierta en la PC: {params['ruta']}"
            time.sleep(0.3)
        raise RuntimeError("el agente no confirmó que la abriera: puede que tenga una versión vieja "
                           "(Reuniones → «Copiar el agente» y reiniciarlo)")


def _abrir(destino: str, tipo: str, que: str) -> str:
    """Pide al agente que lo abra y espera a que diga que lo abrió (regla 17)."""
    a = reuniones.agente_que_abre()
    if not a.get("vivo"):
        raise RuntimeError("el agente de Windows no está conectado: sin él no puedo abrir nada en la PC")
    if not reuniones.abre_mas(a):
        raise RuntimeError("el agente de Windows es de una versión que sólo abre pantallas del hub: Reuniones → "
                           "«Copiar el agente» y reiniciarlo")
    pid = reuniones.pedir_abrir(destino, tipo)
    fin = time.monotonic() + ESPERA_S
    while time.monotonic() < fin:
        if reuniones.abierta(pid):
            return f"abierto en la PC: {que}"
        time.sleep(0.3)
    raise RuntimeError("el agente no confirmó que lo abriera: puede que no exista, que no sea de los que se abren, o "
                       "que tenga una versión vieja (Reuniones → «Copiar el agente»)")


#: Una dirección dentro de lo que escribió él. Se compara entera: buscarla
#: como trozo daba por suya la que va dentro de otra (`…?u=https://otra/`).
_URL_EN_TEXTO = re.compile(r"https?://[^\s<>\"'«»]+")


def _urls_suyas(texto: str) -> set[str]:
    return {u.rstrip(".,;:!?)]}") for u in _URL_EN_TEXTO.findall(texto or "")}


def _urls_investigadas(tarjetas: str) -> set[str]:
    """Las direcciones de las columnas de enlaces (`enlaces`) de las tarjetas
    de un turno. Sólo las pone `investigar` (sus fuentes y sus opciones): la
    herramienta `tarjeta` del modelo no deja ponerlas, así que una dirección
    que el modelo copió de un texto de otro a una tarjeta suya no cuenta."""
    try:
        lista = json.loads(tarjetas or "[]")
    except ValueError:
        return set()
    urls = set()
    for t in lista if isinstance(lista, list) else []:
        enlaces = t.get("enlaces") if isinstance(t, dict) else None
        if not isinstance(enlaces, list):
            continue
        for fila in t.get("filas") or []:
            for k in enlaces:
                if isinstance(fila, list) and isinstance(k, int) and 0 <= k < len(fila):
                    urls.add(str(fila[k]).strip())
    return urls


def _url_dicha_en_el_hilo(con, hilo, url: str) -> bool:
    """Si `url` está, entera, en lo que escribió él en ese hilo o en las
    fuentes de una investigación que se le dejó ahí."""
    if not hilo or not url:
        return False
    for t in con.execute("SELECT rol, texto, tarjetas FROM turno WHERE hilo = ?", (int(hilo),)):
        if t["rol"] == "dueno" and url in _urls_suyas(t["texto"]):
            return True
        if t["rol"] == "secretario" and url in _urls_investigadas(t["tarjetas"]):
            return True
    return False


class AbrirWebEnPc(Accion):
    id = "abrir_web_en_pc"
    gesto = "pc"
    nombre = "Abrirte una página web en la PC"
    resumen = ("Abre una página web en el navegador de tu PC. Sin preguntar si la dirección la escribiste tú o salió "
               "de una investigación; si no, te pide el sí enseñándotela.")
    descripcion = ("Abre una página web (http o https) en el navegador de la PC del dueño, por el agente de Windows. "
                   "`url`: la dirección entera. Sin preguntar sólo si está tal cual en lo que él te escribió en esta "
                   "conversación o en las fuentes de una investigación de aquí; si no, le pide permiso viéndola. "
                   "Sólo abre la pestaña: no maneja el navegador. Pantallas del hub, con abrir_en_pc.")
    parametros = {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}
    riesgo = "reversible"
    nivel_inicial = "auto"
    solo_con_el_dueno = True

    def comprobar(self, params):
        if not reuniones.url_valida(str(params.get("url") or "")):
            raise ValueError("sólo se abren páginas http o https, sin usuario delante ni espacios")
        return ""

    def subir_a_ask(self, con, params, hilo=None):
        url = str(params.get("url") or "").strip()
        if _url_dicha_en_el_hilo(con, hilo, url):
            return None
        return f"«{url}»: esa dirección no la escribiste tú ni salió de una investigación: mírala antes de abrirla"

    def ejecutar(self, con, params):
        url = str(params.get("url") or "").strip()
        return _abrir(url, "web", url)


class AbrirArchivoEnPc(Accion):
    id = "abrir_archivo_en_pc"
    gesto = "pc"
    nombre = "Abrirte un archivo o una carpeta en la PC"
    resumen = ("Abre en tu PC un documento, una imagen, un audio o un vídeo de tus lugares (Documentos, Descargas…) "
               "con su programa, o una carpeta en el Explorador. Nunca un programa ni un acceso directo.")
    descripcion = ("Abre en la PC del dueño, por el agente de Windows, un archivo de sus lugares de la PC con su "
                   "programa, o una carpeta en el Explorador. `lugar` y `ruta` como en leer_archivo (la ruta, "
                   "relativa al lugar o absoluta). Sólo archivos de ver: pdf, texto, Word/Excel/PowerPoint sin macros "
                   "(docx, xlsx, pptx), OpenDocument, imágenes, audio y vídeo. Nunca un ejecutable, un guion, un "
                   "acceso directo ni un instalador. Lo de un proyecto registrado sólo si está en un disco de "
                   "Windows.")
    parametros = {"type": "object", "properties": {"lugar": {"type": "string"}, "ruta": {"type": "string"}},
                  "required": ["ruta"]}
    riesgo = "reversible"
    nivel_inicial = "auto"
    solo_con_el_dueno = True

    def _destino(self, params) -> tuple[str, str]:
        _, ruta = archivos.resolver(str(params.get("lugar") or ""), str(params.get("ruta") or ""))
        if ruta.is_dir():
            destino = reuniones.a_windows(ruta, carpeta_=True)
        elif ruta.is_file():
            destino = reuniones.a_windows(ruta)
        else:
            raise ValueError(f"no existe {params.get('ruta')}")
        if not reuniones.archivo_valido(destino):
            raise ValueError(f"«{ruta.name}» no es de los que se abren: sólo carpetas y archivos de ver (pdf, texto, "
                             "Office sin macros, imágenes, audio, vídeo)")
        return destino, ruta.name

    def comprobar(self, params):
        self._destino(params)
        return ""

    def ejecutar(self, con, params):
        destino, nombre = self._destino(params)
        return _abrir(destino, "archivo", nombre)


class AbrirSlot(Accion):
    id = "abrir_slot"
    gesto = "pc"
    nombre = "Abrir la ventana de un slot"
    resumen = "Abre la terminal de un slot en Trabajo, como el botón «Lanzar»."
    descripcion = ("Abre la ventana de trabajo (tmux) de un slot por su id, como el botón «Lanzar». No escribe "
                   "nada en ella ni le encarga nada: si pide una sesión de Claude con algo que hacer, "
                   "abrir_sesion_en_slot. Para que la vea en la PC, después usa abrir_en_pc con «/trabajo?slot=<id>».")
    parametros = {"type": "object", "properties": {"slot": {"type": "integer"}}, "required": ["slot"]}
    riesgo = "reversible"
    nivel_inicial = "ask"

    def ejecutar(self, con, params):
        h = db.conectar()
        try:
            panel = slots.abrir(h, int(params["slot"]))
        finally:
            h.close()
        if not panel:
            raise RuntimeError("tmux no devolvió la ventana")
        return f"ventana del slot {params['slot']} abierta ({panel}); se ve en /trabajo?slot={params['slot']}"


class EscribirEnSesion(Accion):
    id = "escribir_en_sesion"
    gesto = "pc"
    nombre = "Escribirle a una sesión de trabajo"
    resumen = ("Le pasa un mensaje tuyo a la sesión de Claude Code (o Codex) que ya tienes abierta en un slot, "
               "para que trabaje con su contexto y sigas tú en ella.")
    descripcion = ("Escribe un mensaje en la sesión de un agente (Claude Code, Codex) YA ABIERTA en un slot, como "
                   "si lo tecleara el dueño: úsala cuando te pida «díselo a la sesión que tengo abierta», «pásale "
                   "esto a mi terminal de trabajo», para que esa sesión lo haga con su contexto y él siga en ella. "
                   "`slot`: su id (`hub_slots`). `ventana`: la de `hub_slots` → `agentes`, sólo si el slot tiene "
                   "más de una con agente. `texto`: el encargo completo y autocontenido, en sus palabras; va con "
                   "una primera línea que dice que es tuyo por encargo suyo. Un solo intento: si la sesión está "
                   "trabajando, con un permiso o un menú abierto, no se escribe y te dice por qué. Lo que conteste, "
                   "con `respuesta_de_sesion`. No es el orquestador: no sigue la tarea. Y no abre sesiones: si el "
                   "slot no tiene ninguna con agente, o quiere una nueva, abrir_sesion_en_slot.")
    parametros = {"type": "object", "properties": {
        "slot": {"type": "integer"}, "texto": {"type": "string"}, "ventana": {"type": "string"}},
        "required": ["slot", "texto"]}
    # 🔴 Irreversible: un mensaje en un agente es una instrucción, no se
    # deshace. Por eso pregunta SIEMPRE, aunque lo pongan en `auto` (techo de la
    # 303), y se decide viendo el texto exacto. En `auto` sería un segundo
    # orquestador sin cerradura ni alcance (254-256).
    riesgo = "irreversible"
    nivel_inicial = "ask"
    saca_datos = True

    def ejecutar(self, con, params):
        texto = (params.get("texto") or "").strip()
        if not texto:
            raise ValueError("un mensaje vacío no se escribe")
        h = db.conectar()
        try:
            slot = api.slot_para_agentes(h, int(params["slot"]))
            if not slot:
                raise ValueError(f"no hay ningún slot {params['slot']}")
            # Regla dura 7. Con `ask`, su aprobación de este texto ya es su sí (279).
            if orquestador.guardrail_de(h, slot["proyecto_id"]) == "never":
                raise PermissionError(f"el proyecto {slot['proyecto_id']} tiene guardrail never: no se le escribe")
            panel = elegir_ventana(api.paneles_de_slot(h, slot["id"]), params.get("ventana"))
            # Los `%N` se reutilizan al reiniciar tmux: con un muestreo de otro
            # servidor, ese id podría ser ya el agente de otro proyecto (revisor).
            muestra = api.snapshot_actual(h)
            if not muestra or str(muestra["server_pid"]) != str(tmux.servidor()):
                raise RuntimeError("tmux se reinició después del último muestreo: espera unos segundos "
                                   "a que se vuelva a mirar y pídemelo otra vez")
        finally:
            h.close()
        # Si el orquestador espera algo de esa ventana, un mensaje encima le
        # mezclaría la respuesta que está esperando.
        viva = orquestador.viva()
        if viva and any(e["pane_id"] == panel["pane_id"] and e["estado"] == "esperando"
                        for e in viva.get("esperas", [])):
            raise RuntimeError(f"el orquestador espera una respuesta de esa ventana (tarea {viva['id']}): "
                               "no le escribo encima")
        try:
            entrega.entregar(panel["pane_id"], f"{MARCA_SESION}\n{texto}")
        except entrega.EscritoSinConfirmar as exc:
            # 🔴 Antes que `PanelNoApto`, del que hereda: el texto ya está en el
            # cuadro. Ni se da por hecho ni se repite (sería repetir la orden).
            raise RuntimeError(f"lo escribí en {panel['pane_id']} pero no vi que saliera: míralo en la "
                               "ventana antes de pedírmelo otra vez") from exc
        except entrega.PanelNoApto as exc:
            raise RuntimeError(f"no le escribí a {panel['pane_id']}: {exc}") from exc
        return (f"escrito en la sesión del slot «{slot['nombre']}» ({panel['pane_id']}); lo que conteste, "
                "con respuesta_de_sesion")


class AbrirSesionEnSlot(Accion):
    """Una sesión de Claude nueva, con su encargo, dentro de un slot que ya
    existe (C-0585, decisión 513).

    Medido en su memoria: tres veces le pidió «ábreme una sesión de Claude
    para X» y las tres se resolvió con la herramienta equivocada —dos
    `crear_slot` y un `abrir_slot`— que él rechazó. Lo hace
    `agentes.abrir_en_slot`: el encargo es el argumento del proceso (nada
    se pega en un panel), en el modo del ajuste de «Preparar con Claude»
    (480), con las prohibiciones fijas siempre."""

    id = "abrir_sesion_en_slot"
    gesto = "pc"
    nombre = "Abrir una sesión de Claude en un slot"
    resumen = ("Abre una ventana nueva con Claude Code dentro de un slot tuyo que ya existe, con el encargo que "
               "le digas ya lanzado (puede empezar por una skill, como «/trace …»). Siempre con tu sí a ese texto, "
               "en el modo de «Preparar con Claude» que elegiste; si apruebas pasados 15 minutos, no la abre.")
    descripcion = ("Abre una sesión NUEVA de Claude Code en un slot que YA EXISTE y la arranca con un encargo: úsala "
                   "cuando pida «ábreme una sesión de Claude para X», «abre un /trace en mi slot de trabajo», "
                   "«lánzale esto a Claude en tal slot». `slot`: su id (`hub_slots`); si no sabes cuál, pregúntale. "
                   "`encargo`: lo que tiene que hacer, completo y autocontenido, en sus palabras; puede empezar por "
                   "una skill del proyecto («/trace la segunda petición»). Va con una primera línea que dice que es "
                   "tuyo por encargo suyo. No es crear_slot (eso crea un slot vacío), ni abrir_slot (eso abre una "
                   "terminal sin nada), ni escribir_en_sesion (eso le escribe a una sesión que ya está abierta). "
                   "Una vez abierta no la sigues: no eres el orquestador. Dile que se lo pediste, no que ya está.")
    parametros = {"type": "object", "properties": {
        "slot": {"type": "integer"}, "encargo": {"type": "string"}}, "required": ["slot", "encargo"]}
    # 🔴 Irreversible: un encargo lanzado a un agente es una instrucción que
    # ya corre, y sin pedir permiso si así lo eligió él. Pregunta SIEMPRE
    # (techo de la 303), con el texto exacto delante, y su sí caduca: horas
    # después la ventana se abriría sobre otro estado del proyecto.
    riesgo = "irreversible"
    nivel_inicial = "ask"
    quiere_aprobacion = True
    solo_con_el_dueno = True
    saca_datos = True
    caduca_s = 15 * 60

    def comprobar(self, params):
        if not str(params.get("encargo") or "").strip():
            raise ValueError("hace falta el encargo: sin él la sesión se abre sin nada que hacer")
        return ""

    def _ahora(self, params) -> tuple[dict | None, str]:
        """El slot y el modo en que se abriría ahora, caída a `manual` incluida."""
        from ... import agentes

        h = db.conectar()
        try:
            try:
                slot_id = int(params.get("slot") or 0)
            except (TypeError, ValueError):
                return None, agentes.MODO_PREPARAR
            return api.slot_para_agentes(h, slot_id), agentes.modo_en_slot(h, slot_id)
        finally:
            h.close()

    def huella(self, params):
        """Liga su sí al modo que vio (como la 508 a la orden): si cambia el
        ajuste entre que abre Pendientes y aprueba, la web no la aprueba y le
        pide volver a mirarla. Aprobar sin verla, tampoco."""
        _, modo = self._ahora(params)
        datos = json.dumps([params.get("slot"), params.get("encargo"), modo], ensure_ascii=False)
        return hashlib.sha256(datos.encode("utf-8")).hexdigest()

    def detalle(self, con, params):
        """El slot y el modo, leídos ahora: con el modo delante decide si
        quiere que trabaje sin pedir permiso."""
        slot, modo = self._ahora(params)
        como = ("sin pedir permiso (las órdenes más peligrosas siguen prohibidas)"
                if modo == "bypassPermissions" else "pidiéndote permiso para cada orden")
        return [("slot", f"«{slot['nombre']}», de {slot['proyecto_id']}" if slot else "no existe"),
                ("cómo trabajará", como + "; lo cambias en Guía → «Preparar con Claude»")]

    def ejecutar(self, con, params, aprobada: bool = False):
        from ... import agentes

        if not aprobada:
            raise RuntimeError("esto sólo se hace con el sí del dueño a este encargo")
        h = db.conectar()
        try:
            hecho = agentes.abrir_en_slot(h, int(params["slot"]), str(params.get("encargo") or ""),
                                          marca=MARCA_SESION)
        finally:
            h.close()
        cuenta = (f"sesión de Claude abierta en el slot {params['slot']} ({hecho['pane_id']}), con el encargo "
                  f"ya lanzado; se ve en /trabajo?slot={params['slot']}")
        return f"{cuenta}. {hecho['nota']}" if hecho["nota"] else cuenta


def elegir_ventana(paneles: list[dict], ventana: str | None) -> dict:
    """La ventana con agente del slot a la que escribir, resuelta al ejecutar.

    🔴 Nunca la primera a secas: «Trabajo» tenía un `claude` y ocho `bash`
    restaurados con el glifo de Claude en el título (261), y otro slot dos
    agentes. Con una sola, ésa; con varias, la pedida o un error que las
    enumera para que pregunte en vez de adivinar."""
    con_agente = [p for p in paneles if tui.reconocer(p.get("comando") or "", p.get("titulo") or "")]
    if ventana:
        elegida = next((p for p in con_agente if p["pane_id"] == str(ventana).strip()), None)
        if not elegida:
            raise ValueError(f"la ventana {ventana} no es de ese slot o no tiene un agente abierto")
        return elegida
    if len(con_agente) == 1:
        return con_agente[0]
    if not con_agente:
        raise ValueError("ese slot no tiene ninguna ventana con un agente abierto: ábrela o pídele que la abra")
    lista = "; ".join(f"{p['pane_id']}: {p.get('etiqueta') or p.get('titulo') or ''}".strip() for p in con_agente)
    raise ValueError(f"ese slot tiene {len(con_agente)} ventanas con agente, dime cuál: {lista}")


class GrabarReunion(Accion):
    """Empezar a grabar con lo de la última vez (definición 9.1).

    Sin preguntar monitor, app ni micrófono: se repite el micro de la última
    grabación y, si ahora hay una app de llamadas sonando, se graba ésa. Con
    app, el monitor es donde esté su ventana (C-0456): repetir el de la vez
    anterior grabó semanas una pantalla sin la reunión. La reserva, si el
    agente no la encuentra, la pone `reuniones.grabar`."""

    id = "grabar_reunion"
    gesto = "grabar"
    nombre = "Grabar una reunión"
    resumen = "Empieza a grabar en Reuniones la pantalla donde está la llamada, su audio y el micro de la última vez."
    # Sólo el agente de Windows: una reunión del Mac la graba el Puente KVM con
    # su botón, y la empieza la persona (decisiones 438 y 443): el hub no le
    # hace POST al puente, y grabar a otros no lo decide el modelo.
    descripcion = ("Empieza a grabar una reunión en Reuniones con los ajustes de la última grabación (app de la "
                   "llamada y micrófono); si ahora hay una app de llamadas sonando, graba ésa, y la pantalla "
                   "donde esté su ventana. Graba sólo en el PC con Windows, por su agente. Una reunión del Mac "
                   "por el JetKVM no se graba desde aquí: la empieza la persona con el botón del Puente KVM, "
                   "y se procesa sola en Reuniones. "
                   "`titulo` opcional. Graba voces de otras personas: úsala sólo si el dueño lo pide.")
    parametros = {"type": "object", "properties": {"titulo": {"type": "string"}}}
    riesgo = "reversible"
    nivel_inicial = "ask"

    def ejecutar(self, con, params):
        from ..disparadores import agente_de, apps_sonando, en_llamada_donde
        # Donde diga el disparador; pedido por el dueño, en el que eligió y, si
        # no eligió, en el que está en la llamada. Sin otros Windows, siempre
        # éste (548).
        de = params.get("de") or reuniones.elegido("graba") or en_llamada_donde() or reuniones.donde_grabar()
        a = agente_de(de)
        orden = reuniones.orden if de == reuniones.ESTE else lambda: reuniones.orden(de)
        aparte = {} if de == reuniones.ESTE else {"de": de}
        if not a.get("vivo"):
            raise RuntimeError("el agente de Windows no está conectado: sin él no se puede grabar")
        if a.get("grabando") or orden().get("grabar"):
            return "ya estaba grabando: no empiezo otra"
        previa = orden()
        apps = a.get("apps") or []
        sonando = apps_sonando(a)
        app = sonando[0] if sonando else (previa.get("app") or "")
        if app and app not in {x["nombre"] for x in apps}:
            app = ""   # la de la última vez no tiene audio ahora: sólo pantalla y micro
        # Sin orden previa sólo se graba si el agente buscará la ventana: uno
        # anterior a la 0.3.0 grabaría la reserva sin que nada lo dijera.
        busca = bool(app) and reuniones.sigue_ventana(a)
        if aparte and not busca and previa.get("monitor") is None and a.get("monitores"):
            previa = {**previa, "monitor": a["monitores"][0]["n"]}    # la primera en otro Windows
        if not busca and not previa.get("monitor") and previa.get("monitor") != 0:
            raise RuntimeError("no hay una grabación anterior de la que copiar los ajustes: la primera, "
                               "desde la pantalla Reuniones")
        micro = str(previa.get("micro") or "")
        if micro and micro not in {str(m["n"]) for m in a.get("microfonos") or []}:
            micro = ""   # Windows renumera los micros: mejor grabar sin él que no grabar
        try:
            o = self._ordenar("" if busca else str(previa["monitor"]), app, micro,
                              str(params.get("titulo") or ""), seguir_app=busca, **aparte)
        except reuniones.YaSeGraba as exc:
            # Como arriba con la de este mismo: no es un fallo, es que ya hay una.
            return f"{exc}: no empiezo otra"
        except ValueError as exc:
            raise RuntimeError(str(exc)) from None
        # Regla dura 17: no está grabando hasta que el agente lo dice.
        fin = time.monotonic() + ESPERA_S
        while time.monotonic() < fin:
            if agente_de(de).get("grabando"):
                return (f"grabando ({o['id']}){' el audio de ' + app if app else ' sin audio de app'}"
                        + (f" en «{reuniones.nombre_de(de)}»" if aparte else ""))
            time.sleep(0.3)
        raise RuntimeError("di la orden de grabar, pero el agente no confirmó que empezara: mira la pantalla "
                           "Reuniones")


    @staticmethod
    def _ordenar(*args, **mas) -> dict:
        """Si graba un agente de otra máquina, se espera a saber si sigue ahí:
        un disparador lo intenta una sola vez, al entrar en la llamada, y si el
        otro se acaba de apagar contestar que no es perder la reunión."""
        visto, fin = None, time.monotonic() + reuniones.ABANDONO_S + 2
        while True:
            try:
                return reuniones.grabar(*args, **mas)
            except reuniones.YaSeGraba as exc:
                t = reuniones.agente(exc.de).get("t")
                if exc.de == reuniones.ESTE or (visto is not None and t != visto) or time.monotonic() > fin:
                    raise
                visto = t
            time.sleep(1)


class PararGrabacion(Accion):
    id = "parar_grabacion"
    gesto = "grabar"
    nombre = "Parar la grabación"
    resumen = "Para la grabación de Reuniones en curso; luego se procesa sola."
    descripcion = "Para la grabación de reunión en curso. Después se transcribe y resume sola."
    parametros = {"type": "object", "properties": {}}
    riesgo = "reversible"
    nivel_inicial = "auto"

    def ejecutar(self, con, params):
        try:
            o = reuniones.parar()
        except ValueError as exc:
            raise RuntimeError(str(exc)) from None
        return f"parada la grabación {o.get('id')}; se procesa sola cuando el agente cierre los archivos"


_PUEDE_MIRAR = ", ".join(sorted(orden_pc.CMDLETS_LECTURA))
_CLASES = ", ".join(sorted(orden_pc.CLASES_LECTURA))
_PROGRAMAS = "; ".join(" o ".join("«" + " ".join((n, *f)) + "»" for f in formas)
                       for n, formas in orden_pc.NATIVOS_LECTURA.items())


class MirarEnPc(Accion):
    id = "mirar_en_pc"
    gesto = "pc"
    nombre = "Mirar en tu PC"
    resumen = ("Corre en tu Windows una orden de PowerShell que sólo mira (monitores, aparatos, controladores, "
               "discos, red, servicios) y te dice lo que sale. Lo que no sea sólo mirar no lo corre.")
    descripcion = ("Corre en el Windows del dueño una orden de PowerShell que SÓLO MIRA el estado del sistema y "
                   "devuelve lo que escribe: modelos de monitores (Get-CimInstance WmiMonitorID -Namespace root\\wmi), "
                   "aparatos (Get-PnpDevice -Class Monitor|USB|Keyboard…), controladores, discos, red, servicios, "
                   "procesos, eventos y el registro (Get-ItemProperty 'HKLM:\\…'). Admite estos comandos y sus alias "
                   f"de siempre: {_PUEDE_MIRAR}; y solos, exactamente así: {_PROGRAMAS}. Con Get-CimInstance o "
                   f"Get-WmiObject, sólo estas clases (sin mayúsculas importa): {_CLASES}. Los argumentos, escritos "
                   "tal cual (sin $variables ni (expresiones)), salvo en Select-Object, Where-Object, ForEach-Object, "
                   "Sort-Object y Format-*; el valor separado del parámetro (-Path X, no -Path:X). Sin métodos "
                   "(.Algo()), sin `>`, sin -ComputerName, sin $env:, ForEach-Object sólo con { … }; Get-ChildItem y "
                   "Get-ItemProperty sólo en el registro. No lee archivos (para eso, leer_archivo). Si la orden no "
                   "es sólo mirar, no corre y te dice por qué: entonces, si hace falta, cambiar_en_pc. Para "
                   "pantallazos, red o programas instalados ya está diagnosticar_pc. Tarda unos segundos.")
    parametros = {"type": "object", "properties": {"comando": {"type": "string"}}, "required": ["comando"]}
    riesgo = "lectura"
    nivel_inicial = "auto"
    solo_con_el_dueno = True

    def ejecutar(self, con, params):
        try:
            r = orden_pc.leer(str(params.get("comando") or ""))
        except orden_pc.NoEsLectura as exc:
            raise RuntimeError(f"{exc}. Si de verdad hace falta, pídela con cambiar_en_pc: la aprueba él") from None
        # Lo que escribe la PC puede llevar una llave: no sale al modelo (302).
        return memoria.ocultar_secretos(orden_pc.legible(r))


class CambiarEnPc(Accion):
    id = "cambiar_en_pc"
    gesto = "pc"
    nombre = "Cambiar algo en tu PC"
    resumen = ("Corre en tu Windows una orden de PowerShell que cambia algo. Siempre con tu sí a esa orden "
               "exacta, que ves entera; si apruebas pasados 15 minutos, no la corre.")
    descripcion = ("Corre en el Windows del dueño una orden de PowerShell que cambia algo, o que mirar_en_pc no "
                   "admite. SIEMPRE pide su sí a la orden exacta, que él lee entera antes: escríbela clara, sin "
                   "abreviar ni codificar, con rutas enteras (sin cd ni Set-Location) y una sola cosa por orden. Corre "
                   "en la carpeta temporal de Windows. En `motivo`, qué hace y por qué. No se aceptan "
                   "ni con su sí: las carpetas de sus proyectos (o una que las contenga), puertos, cortafuegos o "
                   "tailscale, docker, volver a WSL (wsl, bash, \\\\wsl$), pedir administrador desde la orden "
                   "(RunAs: si hace falta administrador, administrar_en_pc o un arreglar_pc) ni Invoke-Expression "
                   "o nada codificado. Dile que se lo pediste, no que ya está.")
    parametros = {"type": "object", "properties": {"comando": {"type": "string"}}, "required": ["comando"]}
    riesgo = "irreversible"
    nivel_inicial = "ask"
    # Sólo `ejecutar_aprobadas` sabe que la aprobó (como `encargar_al_orquestador`).
    quiere_aprobacion = True
    solo_con_el_dueno = True
    caduca_s = 15 * 60

    def comprobar(self, params):
        v = orden_pc.clasificar(str(params.get("comando") or ""))
        if v.nunca:
            raise ValueError(f"esa orden no se puede ni pedir: {v.nunca}")
        # Lo que la hace no ser lectura, sacado del analizador: lo lee el dueño.
        return "sólo mira: podías correrla sin preguntar" if v.lectura else "; ".join(v.motivos[:4])

    def ejecutar(self, con, params, aprobada: bool = False):
        if not aprobada:
            raise RuntimeError("esto sólo se hace con el sí del dueño a esta orden")
        r = orden_pc.cambiar(str(params.get("comando") or ""))
        return memoria.ocultar_secretos(orden_pc.legible(r))


_ARREGLOS = "; ".join(f"«{a['id']}» ({a['nombre']}{', con administrador' if a['admin'] else ''}"
                      f"{', con `aparato` ' + a['aparato'] if a['aparato'] else ''}): {a['para_que']}"
                      for a in arreglo_pc.lista())
def _hilo(hilo):
    """El hilo donde contar el resultado: el de la solicitud o, en `auto`, el
    de la conversación que la pidió (lo pone el servicio en el MCP)."""
    if hilo:
        return int(hilo)
    valor = os.environ.get("SECRETARIO_HILO")
    return int(valor) if valor else None


def _sin_aviso_de_windows() -> None:
    """Lo que pide administrador no se pide si no va a haber aviso (C-0579)."""
    try:
        if orden_pc.wsl_es_administrador():
            raise ValueError(orden_pc.SIN_AVISO)
    except (RuntimeError, orden_pc.diagnostico.SinWindows) as exc:
        raise ValueError(f"no puedo saber si Windows enseñará su aviso: {exc}") from None


class ArreglarPc(Accion):
    id = "arreglar_pc"
    gesto = "pc"
    nombre = "Arreglar algo de tu PC"
    resumen = ("Uno de los arreglos conocidos (teclas atascadas, teclado o ratón que no responden, audio, "
               "Bluetooth, impresora, DNS…). Los que piden administrador te enseñan el aviso de Windows en la PC.")
    descripcion = ("Arregla un problema conocido de la PC del dueño con una orden fija de una lista cerrada; no "
                   "escribes tú la orden. `arreglo`, uno de: " + _ARREGLOS + ". `aparato`: el InstanceId de Windows "
                   "(léelo con mirar_en_pc, p. ej. Get-PnpDevice -Class Keyboard -PresentOnly); sin él, en teclados "
                   "y ratones se reinician todos. Los de administrador hacen salir el aviso de Windows en la PC: "
                   "sólo sirven con él delante. Si ninguno encaja, administrar_en_pc.")
    parametros = {"type": "object", "properties": {
        "arreglo": {"type": "string", "enum": list(arreglo_pc.ARREGLOS)}, "aparato": {"type": "string"}},
        "required": ["arreglo"]}
    # Reversible: todos se deshacen solos o repitiéndolos. Por eso se puede
    # subir a `auto` en Confianza; aun así, los de administrador siguen con
    # el aviso de Windows, que no se puede saltar (508).
    riesgo = "reversible"
    nivel_inicial = "ask"
    solo_con_el_dueno = True
    quiere_aprobacion = True
    quiere_hilo = True

    def comprobar(self, params):
        a = arreglo_pc.arreglo(params.get("arreglo"))
        if a.admin:
            _sin_aviso_de_windows()
        if a.aparato == "obligatorio" or params.get("aparato"):
            arreglo_pc.orden(a.id, params)      # que el aparato exista ahora
        return f"{a.nombre}" + (" — con administrador: te saldrá el aviso de Windows en la PC" if a.admin else "")

    def detalle(self, con, params):
        try:
            a = arreglo_pc.arreglo(params.get("arreglo"))
        except ValueError as exc:
            return [("no se puede", str(exc))]
        aparato = str(params.get("aparato") or "").strip()
        orden = (arreglo_pc.texto(a.id, [aparato]) if a.aparato and aparato else
                 "pnputil.exe /restart-device <cada aparato que Windows vea al correrlo>" if a.aparato else
                 arreglo_pc.texto(a.id))
        return [("para qué", a.para_que), ("orden", orden),
                ("administrador", "sí: te saldrá el aviso de Windows en la PC" if a.admin else "no")]

    def ejecutar(self, con, params, aprobada: bool = False, hilo: int | None = None):
        # En `auto` no pasa por su sí (es reversible), pero lo de administrador
        # sigue con el aviso de Windows: eso no lo salta ningún nivel (508).
        return admin_pc.arreglar(con, str(params.get("arreglo") or ""), params, _hilo(hilo))


class AdministrarEnPc(Accion):
    id = "administrar_en_pc"
    gesto = "pc"
    nombre = "Correr algo con administrador en tu PC"
    resumen = ("Una orden de PowerShell con administrador para un problema que no está en los arreglos conocidos. "
               "Siempre con tu sí a la orden exacta, con su riesgo según un revisor aparte, y con el aviso de "
               "Windows en la PC; si apruebas pasados 15 minutos, no la corre.")
    descripcion = ("Corre en el Windows del dueño, COMO ADMINISTRADOR, una orden de PowerShell que escribes tú, para "
                   "un problema que ningún arreglar_pc cubre. SIEMPRE pide su sí en Pendientes a la orden exacta, "
                   "y después Windows le enseña su aviso en la PC: sólo sirve con él delante. Un revisor aparte, que "
                   "sólo ve la orden, dice su riesgo y puede vetarla. Escríbela clara y corta, una cosa por orden, "
                   "sin comentarios (#), sin métodos (.Algo()) ni tipos ([Algo]), sin lanzar otros programas "
                   "(Start-Process, cmd…) ni guiones, sólo programas de Windows. No se aceptan: red, Tailscale, "
                   "cortafuegos, Defender, UAC, cuentas, arranque, discos, puntos de restauración, BitLocker, WSL, "
                   "tareas o servicios nuevos, certificados, reiniciar o apagar. No se pide en una conversación "
                   "donde hayas leído mensajes, adjuntos o investigaciones de otros. Dile que se lo pediste, no "
                   "que ya está.")
    parametros = {"type": "object", "properties": {"comando": {"type": "string"}}, "required": ["comando"]}
    # 🔴 Lo que redacta el modelo con administrador: irreversible (techo de la
    # 303) y además nunca `auto`, ni en permisos.yml. Su sí va ligado a la
    # huella de la orden (`huella`), y el aviso de Windows es el segundo sí.
    riesgo = "irreversible"
    nivel_inicial = "ask"
    nunca_auto = True
    no_tras_terceros = True
    quiere_aprobacion = True
    quiere_hilo = True
    solo_con_el_dueno = True
    caduca_s = 15 * 60

    def huella(self, params):
        try:
            return orden_pc.huella(str(params.get("comando") or ""))
        except ValueError:
            return "orden-no-valida"     # nunca None: sin huella se aprobaría sin comprobar

    def comprobar(self, params):
        comando = str(params.get("comando") or "")
        v = orden_pc.clasificar(comando, admin=True)
        if v.nunca:
            raise ValueError(f"esa orden no se puede pedir con administrador: {v.nunca}")
        _sin_aviso_de_windows()
        # El revisor sólo ve la orden: ni la conversación ni el `motivo`.
        con = memoria.conectar()
        try:
            r = admin_pc.revisar(con, comando)
        finally:
            con.close()
        if r["riesgo"] == "alto":
            raise ValueError(f"el revisor la ve de riesgo alto y no la pido: {r['motivo']}")
        return f"riesgo {r['riesgo']} según el revisor"

    def detalle(self, con, params):
        comando = str(params.get("comando") or "")
        r = admin_pc.riesgo(con, comando) or {}
        return [("riesgo según el revisor", f"{r.get('riesgo', '¿?')}: {r.get('motivo', 'sin revisión')}"),
                ("cómo deshacer", r.get("como_deshacer") or "—"),
                ("huella", (self.huella(params) or "")[:16]),
                ("antes de correr", "se crea un punto de restauración y Windows te enseña su aviso en la PC: "
                                    f"lo aceptas tú, en {orden_pc.ESPERA_UAC_S // 60} min o caduca")]

    def ejecutar(self, con, params, aprobada: bool = False, hilo: int | None = None):
        if not aprobada:
            raise RuntimeError("esto sólo se hace con el sí del dueño a esta orden")
        if memoria.leyo_terceros(con, hilo):
            raise RuntimeError("en esa conversación se leyó texto de otros: con administrador, no")
        comando = str(params.get("comando") or "")
        r = admin_pc.riesgo(con, comando)
        if not r or r.get("riesgo") not in ("bajo", "medio"):
            raise RuntimeError("esa orden no tiene una revisión de riesgo que la deje pasar: no la corro")
        try:
            lanzada = orden_pc.administrar(comando, huella=orden_pc.huella(comando))
        except orden_pc.SinAvisoDeWindows as exc:
            raise RuntimeError(str(exc)) from None
        admin_pc.encargar(con, lanzada, hilo, "La orden con administrador")
        return admin_pc.AVISO_UAC


ACCIONES = [EscribirEnSesion(), AbrirSesionEnSlot(), AbrirEnPc(), AbrirWebEnPc(), AbrirArchivoEnPc(), AbrirSlot(), GrabarReunion(),
            PararGrabacion(), MirarEnPc(), CambiarEnPc(), ArreglarPc(), AdministrarEnPc()]
