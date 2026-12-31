"""El relé: el único proceso que habla con Telegram.

Uno solo, y no uno por proyecto, porque **un bot admite un único consumidor de
updates**: la cola es única y el `offset` la confirma para todos. Con dos
pollers, Telegram corta uno con un 409 y entre medias se roban mensajes.

Repartir a varios proyectos no le exige ser listo, y no lo es a propósito: cada
pregunta que sale guarda su `message_id`, la respuesta llega con
`reply_to_message` apuntando a él, y casar es una consulta. **El relé no
interpreta el contenido de nada.** Es lo que le permite servir a diez proyectos
sin convertirse en el sitio donde todo se rompe.

Corre como servicio propio (`hub-canal.service`), separado de `hub-web`: es el
único que lee el token, y el que expone el puerto no debe verlo.
"""

from __future__ import annotations

import contextlib
import sqlite3
import time
from typing import Any

from . import avisos, canal, config, db, entrega, llavero, panico, rele_base, telegram, timbre

def ajustes() -> dict:
    """Lee `canal.yml`. Un canal sin configurar no es un error: es lo normal."""
    return config.leer_ajustes(config.canal_yml())


def token_configurado() -> str:
    return str(ajustes().get("token_ref") or "").strip()


#: Para el inventario del llavero (C-0143): dónde vive, nunca el valor.
LLAVES = (llavero.Llave("telegram-canal", "el bot del canal de consulta (hub-canal)", token_configurado),)


def bot() -> telegram.Bot:
    """Sólo el relé lo abre; deja su veredicto para la web (C-0144)."""
    referencia = token_configurado()
    try:
        token = telegram.leer_token(referencia)
    except telegram.SinToken as exc:
        rele_base.anotar_token("canal", referencia, str(exc))
        raise
    rele_base.anotar_token("canal", referencia, None)
    return telegram.Bot(token)


def estado() -> dict[str, Any]:
    """Qué le pasa al canal, para poder enseñarlo sin arrancar nada.

    Se enseña **si el relé pudo leer el token**, no si Telegram responde:
    esto lo llama la web en cada carga y una llamada de red ahí la haría lenta
    de forma intermitente.
    """
    referencia = token_configurado()
    if not referencia:
        return {"configurado": False, "detalle": "no hay `token_ref` en canal.yml"}
    # 🔴 Sin abrir el token: `hub-web` no lo toca (C-0144). Lo dice el relé.
    return rele_base.estado_token("canal", referencia, "hub-canal")


# --------------------------------------------------------------------------- #
# Lo que entra
# --------------------------------------------------------------------------- #


def procesar_mensaje(con: sqlite3.Connection, msg: dict) -> str:
    """Un mensaje entrante. Devuelve qué se hizo, para registrarlo y probarlo.

    🔴 El orden de las comprobaciones no es casual: primero se anota QUIÉN
    escribió —sin darle nada— y sólo después se mira si podía. Así una persona
    desconocida aparece en el hub para poder aprobarla, que es el único camino de
    alta que existe, y a la vez no consigue ningún efecto por haber escrito.
    """
    usuario = canal.anotar_contacto(
        con, msg["user_id"], msg.get("username", ""), msg.get("nombre", "")
    )

    if usuario["estado"] != "activo":
        canal.registrar(
            con, "falla", "mensaje de alguien sin alta", user_id=msg["user_id"],
            cuerpo=msg["texto"],
        )
        return "sin-alta"

    # 🔴 Antes de exigir `reply`, porque el botón de pánico es un mensaje suelto
    # —y tiene que poder escribirse con el hub caído, que es cuando no hay
    # ninguna pregunta a la que responder—. Sólo el dueño: para cualquier otro
    # es un mensaje suelto más y cae en la rama de abajo.
    if panico.reconocer(msg["texto"]):
        propietario = canal.dueno(con)
        if not propietario or propietario["user_id"] != msg["user_id"]:
            canal.registrar(
                con, "falla", "pidió el botón de pánico sin ser el dueño",
                user_id=msg["user_id"],
            )
            return "panico-denegado"
        canal.registrar(con, "entra", "botón de pánico", user_id=msg["user_id"])
        return "panico"

    responde_a = msg.get("responde_a")
    if not responde_a:
        # 🔴 No se adivina. Con varias preguntas abiertas, elegir "la última"
        # escribe la respuesta de una cosa en el hilo de otra, y eso no deja
        # rastro de haberse equivocado.
        canal.registrar(
            con, "falla", "respuesta sin reply: no se sabe a qué contesta",
            user_id=msg["user_id"], cuerpo=msg["texto"],
        )
        return "sin-reply"

    # ¿Está practicando el `reply` con el último mensaje del tutorial? Es lo
    # único que se le pide hacer para aprender, y tiene que responder algo: un
    # ensayo que no confirma nada no enseña que haya salido bien.
    if canal.por_mensaje_de_tutorial(con, int(responde_a)):
        canal.registrar(
            con, "entra", "ensayo del tutorial: contestó con reply",
            user_id=msg["user_id"], cuerpo=msg["texto"],
        )
        return "ensayo"

    pregunta = canal.por_message_id(con, int(responde_a))
    if not pregunta:
        canal.registrar(
            con, "falla", "reply a un mensaje que no es una pregunta del hub",
            user_id=msg["user_id"], cuerpo=msg["texto"],
        )
        return "sin-pregunta"

    try:
        canal.anotar_respuesta(con, pregunta["id"], msg["user_id"], msg["texto"])
    except canal.SinPermiso:
        return "denegada"      # `exigir` y `anotar_respuesta` ya dejaron rastro
    except canal.CanalInvalido:
        return "invalida"

    # Una del lote no vuelve sola: espera a las demás. Lo que la libera está en
    # `canal.lotes_listos` y lo mira el bucle, no esta función — así una
    # respuesta que llega tarde no se cuela por un camino distinto.
    if not pregunta["lote"]:
        # Pega en un panel: fuera de la transacción del mensaje (C-0152). Si
        # no llega, la cola de no entregadas la reintenta (`reintentar_entregas`).
        pid = pregunta["id"]
        rele_base.efecto(lambda: entregar_respuesta(con, pid))
    return "respondida"


def entregar_respuesta(con: sqlite3.Connection, pregunta_id: int) -> bool:
    """Lleva la respuesta al panel donde está trabajando Claude.

    La verificación de que ahí sigue corriendo Claude Code la hace `entrega`, en
    el instante de escribir. Si falla, la respuesta **no se pierde**: se queda en
    `respondida` con el motivo, sale como pendiente de entregar y se reintenta en
    la siguiente vuelta.
    """
    pregunta = canal.ver_pregunta(con, pregunta_id)
    if not pregunta or not pregunta["pane_id"] or not pregunta["respuesta"]:
        return False

    quien = canal.nombre_visible(canal.ver_usuario(con, pregunta["user_id"] or 0))
    # Una tardía se anuncia como tardía: llega cuando su lote ya se dio por
    # cerrado, y puede contradecir una decisión que ya se tomó sin ella.
    referencia = f"la pregunta #{pregunta['id']}"
    if pregunta["lote"]:
        referencia += f" (llega TARDE: su lote «{pregunta['lote']}» ya se entregó sin ella)"
    texto = entrega.marcar(quien, referencia, pregunta["respuesta"])

    try:
        entrega.entregar(pregunta["pane_id"], texto)
    except entrega.EscritoSinConfirmar as exc:
        # 🔴 ANTES que `PanelNoApto`, del que hereda — misma trampa que el
        # `HTTPError` sobre `URLError` del CLI. Aquí el texto YA está escrito:
        # reintentarlo lo duplicaría, y en un panel de Claude Code eso es una
        # instrucción repetida. Sale de la cola y se enseña para que lo mire un
        # humano, que es el único que puede ver si salió.
        canal.marcar_escrita_sin_confirmar(con, pregunta_id, str(exc))
        return False
    except entrega.PanelNoApto as exc:
        # Aquí no se tocó el panel, así que reintentar es seguro: se queda en
        # `respondida` y vuelve a intentarse cuando el panel esté.
        canal.marcar_fallo_de_entrega(con, pregunta_id, str(exc))
        return False

    canal.marcar_entregada(con, pregunta_id)
    canal.registrar(
        con, "sale", "respuesta entregada al panel",
        proyecto_id=pregunta["proyecto_id"], pregunta_id=pregunta_id,
    )
    return True


def entregar_lote(con: sqlite3.Connection, lote: str) -> bool:
    """Las respuestas de un lote, en un solo mensaje y por tanto en un solo turno.

    🔴 El estado se mueve para TODAS las del lote a la vez, incluidas las que
    nadie contestó. Si una se quedara en `respondida` o `enviada`, el lote
    volvería a salir como listo en la vuelta siguiente y se entregaría otra vez
    — el mismo modo de fallo que casi duplica una respuesta suelta, sólo que
    multiplicado por cinco.
    """
    preguntas_ = canal.preguntas_del_lote(con, lote)
    if not preguntas_:
        return False

    contestadas = [p for p in preguntas_ if p["estado"] == "respondida"]
    if not contestadas:
        return False

    pane_id = next((p["pane_id"] for p in preguntas_ if p["pane_id"]), None)
    if not pane_id:
        return False

    quien = canal.nombre_visible(canal.ver_usuario(con, contestadas[0]["user_id"] or 0))
    texto = entrega.marcar_lote(
        quien,
        [(f"la pregunta #{p['id']}: {p['texto']}", p["respuesta"]) for p in contestadas],
        [f"#{p['id']}: {p['texto']}" for p in preguntas_ if p["estado"] != "respondida"],
    )

    try:
        entrega.entregar(pane_id, texto)
    except entrega.EscritoSinConfirmar as exc:
        for p in preguntas_:
            canal.marcar_escrita_sin_confirmar(con, p["id"], str(exc))
        return False
    except entrega.PanelNoApto as exc:
        canal.marcar_fallo_de_entrega(con, contestadas[0]["id"], str(exc))
        return False

    for p in preguntas_:
        canal.marcar_entregada(con, p["id"])
    canal.registrar(
        con, "sale",
        f"lote «{lote}» entregado al panel: {len(contestadas)} de {len(preguntas_)}",
        proyecto_id=preguntas_[0]["proyecto_id"], pregunta_id=contestadas[0]["id"],
    )
    return True


# --------------------------------------------------------------------------- #
# Lo que sale
# --------------------------------------------------------------------------- #


def enviar_tutoriales(con: sqlite3.Connection, bot_: telegram.Bot) -> int:
    """Manda el tutorial a quien lo tenga encolado. Devuelve a cuántos.

    El `message_id` que se guarda es el del ÚLTIMO mensaje, que es el que pide
    practicar el *reply*: contestarlo es el único ensayo posible sin gastar una
    pregunta de verdad.

    Si se cae a mitad, la persona se queda con parte del tutorial y sin la
    marca, así que en la vuelta siguiente lo recibe entero otra vez. Repetirlo
    es molesto; dejarlo a medias sin saber cuál falta, peor.
    """
    quien_avisa = canal.dueno(con)
    nombre_dueno = canal.nombre_visible(quien_avisa) if quien_avisa else "tu contacto"

    enviados = 0
    for usuario in canal.esperan_tutorial(con):
        ultimo = None
        try:
            for texto in canal.TUTORIAL:
                ultimo = bot_.enviar(
                    int(usuario["user_id"]), texto.format(dueno=nombre_dueno)
                )
        except telegram.TelegramCaido as exc:
            canal.registrar(
                con, "falla", f"no salió el tutorial: {exc}", user_id=usuario["user_id"]
            )
            continue
        canal.marcar_tutorial_enviado(con, usuario["user_id"], ultimo)
        canal.registrar(
            con, "sale", "tutorial enviado", user_id=usuario["user_id"]
        )
        enviados += 1
    return enviados


def avisar_al_dueno(con: sqlite3.Connection, bot_: telegram.Bot, pregunta: dict) -> bool:
    """«Hay una pregunta para ti.» Y nada más: el contenido NO viaja.

    🔴 Este es el punto donde es más fácil arruinar la propiedad que sostiene
    todo el diseño. Meter aquí el texto —«para que se vea desde el móvil sin
    entrar»— saca de la máquina justo lo que se decidió que no saliera, y lo
    haría de la forma más difícil de notar: funcionando mejor.

    Si no hay nadie marcado como dueño no se manda nada y se dice. Callarlo
    dejaría la pregunta esperando un aviso que no existe, que es exactamente lo
    que pasó con la primera pregunta real del canal.
    """
    quien = canal.dueno(con)
    if not quien:
        canal.registrar(
            con, "falla",
            "hay una pregunta para el dueño y nadie está marcado como dueño en /canal",
            proyecto_id=pregunta["proyecto_id"], pregunta_id=pregunta["id"],
        )
        return False

    aviso = (
        f"Tienes una pregunta pendiente del proyecto «{pregunta['proyecto_id']}».\n"
        "El contenido no viaja por aquí: léela en el hub, en /canal."
    )
    try:
        message_id = bot_.enviar(int(quien["user_id"]), aviso)
    except telegram.TelegramCaido as exc:
        canal.registrar(
            con, "falla", f"no salió el aviso al dueño: {exc}",
            proyecto_id=pregunta["proyecto_id"], pregunta_id=pregunta["id"],
        )
        return False

    # Se marca enviada aunque lo que salió fuera el aviso: si no, cada vuelta
    # del relé mandaría otro, y un aviso cada 27 segundos se silencia el mismo
    # día. El `message_id` es el del aviso, así que responderle por Telegram
    # también funciona — pero es su decisión, no la vía que se le propone.
    canal.marcar_enviada(con, pregunta["id"], int(message_id) if message_id else None)
    canal.registrar(
        con, "sale", "avisado el dueño (sin contenido)",
        user_id=quien["user_id"], proyecto_id=pregunta["proyecto_id"],
        pregunta_id=pregunta["id"],
    )
    return True


def enviar_avisos(con: sqlite3.Connection, bot_: telegram.Bot) -> int:
    """Los avisos de `avisos.CLASES`. Devuelve cuántos salieron por Telegram.

    Con `solo_preguntas` (542), por aquí sólo salen las preguntas, y van
    también a la app; la salud del equipo va a la app, que la manda
    `hub-secretario`. Si es él quien no late, todo vuelve a salir por aquí.

    Lo manda el relé y no el snapshotter por la regla dura 22: aquí es donde
    vive el token. Quién decide qué avisar es `avisos.py`, que no toca la red.

    🔴 Sólo al dueño, y sólo el aviso. Un aviso de sistema mandado a quien tiene
    permiso sobre un proyecto sacaría de la máquina que hay una sesión suya
    corriendo, que es información que nadie de fuera ha pedido.
    """
    quien = canal.dueno(con)
    salidos = 0
    config_ = ajustes()
    solo = avisos.solo_preguntas(config_)
    for aviso in avisos.revisar(con, ajustes=config_):
        if solo and aviso["clase"] != "secretario-caido" and avisos.secretario_late():
            nuevo = avisos.encolar_app(con, aviso["clave"], aviso["texto"])
            if aviso["clase"] != "preguntando":
                # Sin marcar: lo marca quien lo manda. Si se cae antes, a la
                # vuelta siguiente no late y sale por Telegram.
                if nuevo:
                    canal.registrar(con, "sale", f"aviso «{aviso['clase']}» a la cola de la app (sin contenido)")
                continue
        if not quien:
            # Se marca igual para no repetir esto en cada vuelta: el registro es
            # donde se mira qué pasó, y un mismo fallo cada 25 s lo hace ilegible.
            avisos.marcar_avisado(con, aviso["clave"])
            canal.registrar(
                con, "falla",
                f"aviso «{aviso['clase']}» sin destino: nadie está marcado como dueño en /canal",
            )
            continue
        try:
            bot_.enviar(int(quien["user_id"]), aviso["texto"])
        except telegram.TelegramCaido as exc:
            # Sin marcar: la red se cae 46 veces en cinco días en este canal y
            # el aviso sigue siendo cierto en la vuelta siguiente.
            canal.registrar(con, "falla", f"no salió el aviso «{aviso['clase']}»: {exc}")
            continue
        avisos.marcar_avisado(con, aviso["clave"])
        canal.registrar(
            con, "sale", f"aviso «{aviso['clase']}» (sin contenido)",
            user_id=quien["user_id"],
        )
        salidos += 1
    return salidos


def enviar_timbres(con: sqlite3.Connection, bot_: telegram.Bot) -> int:
    """La cola de `timbre` (341): los del orquestador («hay una pregunta»,
    «terminó») y los del secretario cuando su app no llega. Sólo al dueño.

    🔴 Timbre y no mensaje (regla dura 22): sale el id de la tarea y qué pasó;
    el pedido, la pregunta o la respuesta de una sesión se leen en el hub. Un timbre que no sale se queda para la vuelta siguiente; uno sin
    dueño se descarta y se dice, igual que los avisos.
    """
    quien = canal.dueno(con)
    salidos = 0
    for ruta in timbre.pendientes():
        try:
            datos = timbre.leer(ruta)
            pantalla = datos["pantalla"]
        except (OSError, ValueError, KeyError) as exc:
            if timbre.reciente(ruta):
                continue   # quizá a medio escribir por quien no usa `.tmp` (C-0062)
            canal.registrar(con, "falla", f"timbre ilegible {ruta.name}: {exc}")
            ruta.unlink(missing_ok=True)
            continue
        if not quien:
            canal.registrar(con, "falla", f"timbre ({pantalla}) sin destino: nadie es dueño en /canal")
            ruta.unlink(missing_ok=True)
            continue
        # Con título (un recordatorio del secretario, «⏰ Recordatorio»), el
        # título encabeza: sin él, de respaldo llegaba sin decir qué era.
        cabeza = f"{datos['titulo']}\n" if datos["titulo"] else "🧭 "
        try:
            bot_.enviar(int(quien["user_id"]), f"{cabeza}{datos['texto']}\nMíralo en el hub → {pantalla}.")
        except telegram.TelegramCaido as exc:
            canal.registrar(con, "falla", f"no salió un timbre ({pantalla}): {exc}")
            break
        ruta.unlink(missing_ok=True)
        canal.registrar(con, "sale", f"timbre ({pantalla})", user_id=quien["user_id"])
        salidos += 1
    return salidos


def enviar_pendientes(con: sqlite3.Connection, bot_: telegram.Bot) -> int:
    """Manda las preguntas que todavía no salieron. Devuelve cuántas.

    Las que son para el dueño del hub (`user_id` nulo) **no se mandan por aquí**:
    a él sólo se le avisa y lee el contenido en el hub. Es petición suya y es lo
    que mantiene dentro de la máquina todo lo que puede quedarse dentro.
    """
    enviadas = 0
    for pregunta in canal.preguntas(con, estado="pendiente"):
        if pregunta["user_id"] is None:
            avisar_al_dueno(con, bot_, pregunta)
            continue
        try:
            message_id = bot_.enviar(int(pregunta["user_id"]), pregunta["texto"])
        except telegram.TelegramCaido as exc:
            canal.registrar(
                con, "falla", f"no salió: {exc}",
                user_id=pregunta["user_id"], proyecto_id=pregunta["proyecto_id"],
                pregunta_id=pregunta["id"],
            )
            continue
        if message_id is None:
            # Sin `message_id` no hay forma de casar la respuesta. Darla por
            # enviada la dejaría esperando algo que nunca podría llegarle.
            canal.registrar(
                con, "falla", "Telegram no devolvió message_id: no se podría casar",
                pregunta_id=pregunta["id"],
            )
            continue
        canal.marcar_enviada(con, pregunta["id"], int(message_id))
        canal.registrar(
            con, "sale", "pregunta enviada", user_id=pregunta["user_id"],
            proyecto_id=pregunta["proyecto_id"], pregunta_id=pregunta["id"],
            cuerpo=pregunta["texto"],
        )
        enviadas += 1
    return enviadas


def revisar_vencimientos(con: sqlite3.Connection, momento: str | None = None) -> int:
    """Marca las que se pasaron de plazo. Quién escala y cuándo lo dice el pacto.

    🔴 El hub **no decide** aquí: sólo compara `vence_en`, que llegó de fuera con
    la pregunta. Un temporizador con reglas propias chocaría con el principio 9,
    que es lo que ha mantenido el hub habitable; una contingencia acordada por
    escrito antes de ausentarse es otra cosa.

    Lo hace el relé porque ya es un bucle vivo: no hace falta ningún reloj nuevo.
    """
    n = 0
    for pregunta in canal.vencidas(con, momento):
        canal.marcar_vencida(con, pregunta["id"])
        n += 1
    return n


def reintentar_entregas(con: sqlite3.Connection) -> int:
    """Respuestas que llegaron pero no se pudieron escribir en su panel.

    Las de un lote **no entran aquí**: su momento lo decide `entregar_lotes`, y
    dejarlas pasar por los dos caminos las entregaría sueltas — que es justo lo
    que el lote existe para evitar.
    """
    n = 0
    for pregunta in canal.preguntas(con, estado="respondida"):
        # Una del lote espera a las suyas... salvo que el lote ya se entregara
        # sin ella, por vencimiento. Entonces llega tarde y vuelve sola: alguien
        # se molestó en contestarla, y descartarla en silencio sería peor que
        # entregarla a destiempo.
        if pregunta["lote"] and not canal.lote_entregado(con, pregunta["lote"]):
            continue
        # 🔴 Sin panel al que volver no hay entrega posible, pero **se dice**.
        # Esto era un `continue` silencioso, y por eso siete respuestas de un
        # proyecto real se quedaron esperando un reintento que no existía.
        if not pregunta["pane_id"]:
            canal.marcar_sin_destino(con, pregunta["id"])
            continue
        if entregar_respuesta(con, pregunta["id"]):
            n += 1
    return n


def entregar_lotes(con: sqlite3.Connection, momento: str | None = None) -> int:
    """Los lotes que ya pueden volver: todos contestados, o vencido el plazo."""
    n = 0
    for lote in canal.lotes_listos(con, momento):
        if entregar_lote(con, lote):
            n += 1
    return n


# --------------------------------------------------------------------------- #
# El bucle
# --------------------------------------------------------------------------- #


def atender_panico(con: sqlite3.Connection, bot_: telegram.Bot, user_id: int) -> bool:
    """Reinicia el hub y **cuenta si quedó vivo**, no si la orden salió.

    Va aquí y no en `procesar_mensaje` por lo mismo que el ensayo: esa función
    es la única sin red, y es lo que permite probar el dominio entero sin tocar
    internet. Se avisa antes de empezar porque reiniciar tarda unos segundos y
    un silencio, cuando alguien acaba de escribir «pánico» desde 2 000 km, se
    lee como que tampoco eso funcionó.
    """
    with contextlib.suppress(telegram.TelegramCaido):
        bot_.enviar(user_id, "Reiniciando el hub, dame unos segundos…")

    bien, detalle = panico.reiniciar()
    canal.registrar(
        con, "sale" if bien else "falla", f"botón de pánico: {detalle}", user_id=user_id,
    )
    with contextlib.suppress(telegram.TelegramCaido):
        bot_.enviar(user_id, ("✅ " if bien else "🔴 ") + detalle)
    return bien


#: Cuántas veces ha fallado cada update, entre vuelta y vuelta (`rele_base`).
FALLOS: dict = {}
#: Qué paso de la vuelta está fallando y con qué, para apuntarlo una vez (`rele_base.pasos`).
FALLANDO: dict = {}


def _lotes_y_vencimientos(con: sqlite3.Connection) -> None:
    # Antes de `revisar_vencimientos`: una pregunta vencida de un lote es lo que
    # LIBERA al lote —se entrega lo que haya diciendo cuál falta—, y marcarla
    # `vencida` primero la sacaría del lote sin que nadie hubiera entregado nada.
    # Por eso van juntos en un solo paso: si entregar falla, no se vence nada.
    entregar_lotes(con)
    revisar_vencimientos(con)


def una_vuelta(con: sqlite3.Connection, bot_: telegram.Bot, offset: int | None) -> int | None:
    """Una iteración completa. Devuelve el offset siguiente.

    Separada del bucle para poder probarla entera sin dormir ni tocar la red.
    Cada paso en su `try` (`rele_base.pasos`, C-0186): uno que falla siempre
    no puede impedir que se pida lo nuevo, que va el último.
    """
    rele_base.pasos("canal", [
        ("enviar_tutoriales", lambda: enviar_tutoriales(con, bot_)),
        ("enviar_pendientes", lambda: enviar_pendientes(con, bot_)),
        ("enviar_avisos", lambda: enviar_avisos(con, bot_)),
        ("enviar_timbres", lambda: enviar_timbres(con, bot_)),
        ("reintentar_entregas", lambda: reintentar_entregas(con)),
        ("lotes_y_vencimientos", lambda: _lotes_y_vencimientos(con)),
    ], registrar=lambda texto: canal.registrar(con, "falla", texto), fallando=FALLANDO)

    # El offset avanza mensaje a mensaje (345): ni se repite lo ya tratado ni
    # se atasca el canal en uno que no se puede tratar.
    def tratar(update: dict) -> tuple[dict, str, list] | None:
        msg = telegram.partes_del_mensaje(update)
        if not msg:
            return None
        # Atómico: lo que se guarda de un mensaje, o todo o nada (C-0152).
        with rele_base.diferidos() as efectos, db.transaccion(con):
            que = procesar_mensaje(con, msg)
        # El pánico es el efecto mismo, no un acuse: si falla, que se reintente.
        if que == "panico":
            atender_panico(con, bot_, int(msg["user_id"]))
        return msg, que, efectos

    def despues(_update: dict, hecho: tuple[dict, str, list]) -> None:
        msg, que, efectos = hecho
        rele_base.ejecutar(efectos)
        if que == "ensayo":
            # Se contesta desde aquí y no desde `procesar_mensaje`: esa
            # función es la única sin red, y es lo que permite probar el
            # dominio entero sin tocar internet.
            try:
                bot_.enviar(int(msg["user_id"]), canal.RESPUESTA_AL_ENSAYO)
            except telegram.TelegramCaido:
                pass   # el ensayo salió bien igual; sólo se queda sin el «✅»

    return rele_base.recorrer(con, bot_.actualizaciones(offset), offset, tratar, despues=despues,
                              registrar=lambda texto: canal.registrar(con, "falla", texto), fallos=FALLOS)


def correr() -> None:
    """El proceso: el bucle común de los relés (`rele_base.correr`, regla dura 2)."""
    con = db.conectar(config.DB_PATH)
    db.inicializar(con)

    def apuntar(texto: str) -> None:
        canal.registrar(con, "falla", texto)
        con.commit()

    rele_base.correr("canal", bot, lambda bot_, offset: una_vuelta(con, bot_, offset), apuntar,
                     dormir=time.sleep)


if __name__ == "__main__":  # pragma: no cover
    correr()
