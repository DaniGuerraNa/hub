"""La guía: por dónde empezar y qué hay en cada pantalla.

Existe para quien estrena el hub en otra máquina (decisión 271): quince
pantallas, un registro vacío y nadie al lado que lo explique. La pantalla
`/guia` y la orden `hub guia` del asistente leen de aquí, así que el mapa que ve
una persona y el que usa el asistente para guiarla son **el mismo**: si una
pantalla cambia de sitio, se cambia en un lugar.

🔴 Los pasos se **miden**, no se marcan a mano: «hecho» sale del estado real
del hub (regla dura 13). Una casilla que alguien marcó y que ya no es verdad
—borró su único proyecto— enseñaría un camino recorrido que no lo está. Y no
hay «no volver a mostrar» guardado en ningún sitio: la guía no avisa ni se
impone, está en el raíl para quien la busque (regla 3 del producto).
"""

from __future__ import annotations

from typing import Any

#: Lo que hay en cada pantalla. `que_haces` son acciones, escritas como las
#: diría quien las usa: el asistente las repite al guiar.
PANTALLAS: list[dict[str, Any]] = [
    {"grupo": "El día a día", "ruta": "/", "nombre": "Panorama",
     "para_que": "Lo que pide tu atención ahora: lo que espera en la bandeja, el trabajo sin respaldar y tus proyectos.",
     "que_haces": ["Crear un proyecto nuevo (botón «Proyecto nuevo», junto a Proyectos)",
                   "Entrar a la ficha de un proyecto pulsándolo",
                   "Restaurar tus ventanas si se perdió una sesión de trabajo"]},
    {"grupo": "El día a día", "ruta": "/trabajo", "nombre": "Trabajo",
     "para_que": "Donde se pasa el día: slots a la izquierda, terminal en medio y, a la derecha, cinco pestañas: Nota, Lienzos, Consultas, Programados y Agentes.",
     "que_haces": ["Pulsar un slot para ir a su ventana",
                   "Abrir la ventana de un slot cerrado (botón «Lanzar», bajo su nombre)",
                   "Escribir la nota de lo que estás haciendo (pestaña Nota; se guarda sola)",
                   "Ver y marcar los lienzos que publican tus sesiones (pestaña Lienzos)",
                   "Ver las preguntas que tus sesiones mandaron por Telegram y su respuesta (pestaña Consultas)",
                   "Dejar un mensaje para que Claude lo lea a una hora, una sola vez (pestaña Programados)",
                   "Ver qué hace cada sesión, qué dejó encendido y apagarlo (pestaña Agentes); sacarla en una ventanita",
                   "Organizar desde la bandeja las ventanas que aún no tienen slot"]},
    {"grupo": "El día a día", "ruta": "/secretario", "nombre": "Secretario",
     "para_que": "Lee tus fuentes (reuniones, Telegram, correo), te contesta con de dónde "
                 "lo sacó, apunta lo que quedaste en hacer y te lo recuerda en el teléfono.",
     "que_haces": ["Preguntarle por escrito o con «Hablar», y oír la respuesta («Leer las respuestas en voz alta»)",
                   "Aprobar o rechazar lo que te pide permiso, y cerrar compromisos (pestaña Pendientes)",
                   "Ver y corregir sus notas (pestaña Memoria)",
                   "Encender una fuente y elegir qué conversaciones lee (pestaña Fuentes)",
                   "Decidir qué hace sin preguntar (pestaña Confianza) y ver su bitácora",
                   "Escribir «cuando pase X, haz Y» (pestaña Disparadores)"]},
    {"grupo": "El día a día", "ruta": "/tablero", "nombre": "Tablero",
     "para_que": "Soltar una mejora o una función nueva cuando se te ocurre, sin cortar lo que se esté haciendo; "
                 "espera ahí hasta que se toma.",
     "que_haces": ["Apuntar una idea en una línea, con detalle y proyecto si quieres",
                   "Decírsela al secretario: «anota en el tablero que…»",
                   "Descartar la que ya no tenga sentido, con su motivo",
                   "Ver dónde siguió cada una que se tomó"]},
    {"grupo": "El día a día", "ruta": "/proyecto/<id>", "nombre": "Ficha de un proyecto",
     "para_que": "Todo de un proyecto: su estado, su respaldo, su consumo, sus contenedores y sus slots.",
     "que_haces": ["Crear un slot (sección Slots → «Slot nuevo»)", "Lanzar un slot para abrir su ventana",
                   "Editar o archivar un slot"]},
    {"grupo": "El día a día", "ruta": "/equipos", "nombre": "Equipos",
     "para_que": "El organigrama de tus sesiones de Claude: quién lleva cada equipo, quién le puede escribir a quién, "
                 "qué va primero y cuánta RAM le toca a cada una.",
     "que_haces": ["Arrastrar una sesión a un equipo, o a un hueco para crear otro",
                   "Arrastrar el puntito de una sesión hasta otra para dejar que le hable",
                   "Subir o bajar un equipo de franja: va primero, normal o puede esperar",
                   "Tocar un equipo o una sesión para su líder, su papel, su RAM y sus límites"]},
    {"grupo": "El día a día", "ruta": "/orquestador", "nombre": "Orquestador",
     "para_que": "Le das una tarea (escrita o dictada) y él se la pide a las sesiones de tus proyectos, paso a paso.",
     "que_haces": ["Mandar una tarea nueva", "Contestar lo que te pregunta",
                   "Confirmar o negar que toque un proyecto con guardrail «ask»",
                   "Detener o reanudar una tarea",
                   "Darle alcance por proyecto en Orquestador → Permisos"]},
    {"grupo": "El día a día", "ruta": "/talleres", "nombre": "Talleres",
     "para_que": "Ver trabajar a tus sesiones: cada ventana con Claude Code o Codex es un taller, con la sesión en el yunque y sus subagentes en la estación de su oficio.",
     "que_haces": ["Ver qué sesiones trabajan, cuáles están quietas y cuáles esperan tu permiso",
                   "Ver qué subagentes lanzó cada una y qué hace cada uno",
                   "Tocar la cabecera de un taller para verlo en grande"]},
    {"grupo": "El día a día", "ruta": "/navegante", "nombre": "Navegante",
     "para_que": "El navegador que maneja Claude, con un guardián que pausa lo que modifica. La primera vez enseña cómo prepararlo. Luego: encenderlo, verlo en vivo, enseñarle un flujo haciéndolo tú y contestar lo que pide permiso.",
     "que_haces": ["Encender el navegador y abrir la vista en vivo",
                   "Poner el guardián con una política",
                   "Grabar un flujo haciéndolo tú, y componer fragmentos",
                   "Correr un flujo y ver si falló, con su captura",
                   "Permitir una vez o negar una acción que el guardián pausó"]},
    {"grupo": "El día a día", "ruta": "/reuniones", "nombre": "Reuniones",
     "para_que": "Grabar una reunión que tienes en otro monitor (pantalla, audio de la aplicación y tu micro) y leerla procesada: resumen, decisiones, tareas y transcripción.",
     "que_haces": ["Elegir monitor, aplicación y micrófono, y pulsar Grabar",
                   "Leer el resumen y lo que te toca", "Buscar en la transcripción con sus capturas",
                   "Comprimir el audio de las reuniones ya procesadas",
                   "La primera vez: preparar el procesado e instalar el agente de Windows, paso a paso"]},
    # Herramienta opcional (438): en el mapa sólo si está encendida.
    {"grupo": "El día a día", "ruta": "/puente", "nombre": "Puente KVM", "opcional": "puente-kvm",
     "para_que": "Claude lee y escribe en un Mac de otra persona a través de un JetKVM. Es un programa "
                 "aparte: aquí ves si contesta, si está conectado al aparato y quién tiene el control.",
     "que_haces": ["Ver si el puente contesta y si llega al aparato",
                   "La primera vez: prepararlo paso a paso («Preparar con Claude»)",
                   "Abrirlo en una pestaña aparte, desde la PC donde corre"]},
    {"grupo": "El día a día", "ruta": "/estudio", "nombre": "Estudio", "opcional": "estudio",
     "para_que": "Donde alguien que no programa habla con Claude Code y revisa su aplicación. Es un "
                 "programa aparte: aquí ves si contesta, sus proyectos y cuáles te esperan.",
     "que_haces": ["Ver si el estudio contesta y qué proyectos tiene",
                   "Ver cuántas cosas te espera cada proyecto y si Claude está trabajando",
                   "Abrir el estudio o un proyecto en una pestaña aparte, desde la PC donde corre",
                   # 🔴 El proceso de instalarlo y arrancarlo, en llano y sin un comando:
                   # el secretario guía con esto (`hub_buscar`, C-0503).
                   "Si no contesta: pulsar «Preparar con Claude», debajo de «Instalarlo y arrancarlo». "
                   "Se abre una ventana en Trabajo con Claude y el encargo ya escrito; hay que pulsar "
                   "Enter en ella para que empiece",
                   "Desde otro aparato (por ejemplo, con el hub en un servidor), el botón sólo sale con la "
                   "terminal remota abierta, en Acceso; si no, la pantalla lo dice",
                   "En esa ventana, Claude trae el kit, lo instala, lo arranca y comprueba que contesta, "
                   "pidiendo permiso para cada paso (hay que contestarle) o sin pedirlo, según se elija junto "
                   "al botón. Si falta algo del sistema "
                   "(Python, git o Claude Code), lo dice y espera a que se instale",
                   "Cuando Claude diga que contesta, volver a Estudio y pulsar «Volver a mirar»: sale "
                   "«En marcha» y el botón «Abrir el estudio»",
                   "Si sigue sin contestar: otra vez «Preparar con Claude»; esa ventana lo arranca y dice "
                   "por qué no contestaba. Lo que falta se ve en los pasos de la pantalla, marcados "
                   "como hechos o por hacer. Si no sale el botón, el primer paso dice por qué: no hay "
                   "de dónde traer el kit"]},
    {"grupo": "El día a día", "ruta": "/arquitecturas", "nombre": "Laboratorio de arquitecturas",
     "opcional": "arquitecturas",
     "para_que": "Un simulador para practicar arquitecturas serverless, misión a misión, con un profesor "
                 "que las explica usando tu cuenta de Claude. Es un programa aparte, de un repositorio "
                 "privado: aquí ves si contesta y lo abres.",
     "que_haces": ["Ver si el laboratorio contesta, con qué versión y si su profesor tiene Claude Code",
                   "Abrirlo en una pestaña aparte con «Abrir el laboratorio»; las misiones se hacen allí",
                   # 🔴 En llano y sin un comando: el secretario guía con esto.
                   "Si no contesta: pulsar «Preparar con Claude», debajo de «Instalarlo y arrancarlo». "
                   "Se abre una ventana en Trabajo con Claude y el encargo ya escrito; hay que pulsar "
                   "Enter en ella para que empiece. Desde otro aparato, el botón sólo sale con la terminal "
                   "remota abierta, en Acceso",
                   "Para abrirlo desde otro aparato (por ejemplo, con el hub en un servidor): una vez, "
                   "«Preparar con Claude» bajo «Abrirlo desde otro aparato», que lo publica en la red "
                   "privada pidiendo permiso para cada paso. Después, desde ese aparato, esta pantalla "
                   "tiene «Abrir el laboratorio». Sólo entra un aparato dado de alta en el hub",
                   "La primera vez, Claude pide la dirección del repositorio que te dio quien te invitó, "
                   "comprueba que tu cuenta tiene acceso (si no, te dice cómo aceptar la invitación) y "
                   "después lo trae, lo instala, lo arranca y comprueba que contesta",
                   "Cuando Claude diga que contesta, volver aquí y pulsar «Volver a mirar»: sale "
                   "«En marcha» y el botón «Abrir el laboratorio»"]},
    {"grupo": "El día a día", "ruta": "/gimnasio", "nombre": "Gimnasio",
     "opcional": "gimnasio",
     "para_que": "Una app para el teléfono que registra tus series en el gimnasio y lo que comes, también sin "
                 "cobertura, y sigue el plan de tu nutriólogo. Es un programa aparte: aquí ves si contesta y "
                 "la abres; lo que registras se queda en ella, no en el hub.",
     "que_haces": ["Ver si la app contesta, con qué versión y si tiene Claude Code para estimar calorías y "
                   "leer el plan",
                   "Abrirla en una pestaña aparte con «Abrir la app»; las series, las comidas y el plan se "
                   "llevan allí",
                   # 🔴 En llano y sin un comando: el secretario guía con esto.
                   "Si no contesta: pulsar «Preparar con Claude», debajo de «Instalarlo y arrancarlo». "
                   "Se abre una ventana en Trabajo con Claude y el encargo ya escrito; hay que pulsar "
                   "Enter en ella para que empiece. Claude la trae, la instala, la arranca y comprueba "
                   "que contesta",
                   "Para usarla en el teléfono: una vez, «Preparar con Claude» bajo «Abrirlo desde otro "
                   "aparato», que la publica en la red privada pidiendo permiso para cada paso. Después, "
                   "desde el teléfono, esta pantalla tiene «Abrir la app»; ábrela en el mismo navegador "
                   "con el que diste de alta el teléfono en el hub e instálala desde allí. Sólo entra un "
                   "aparato dado de alta en el hub",
                   "Cuando Claude diga que contesta, volver aquí y pulsar «Volver a mirar»: sale "
                   "«En marcha» y el botón «Abrir la app»"]},
    {"grupo": "El día a día", "ruta": "/intercambio", "nombre": "Intercambio",
     "para_que": "La carpeta por la que pasan archivos entre el teléfono y las sesiones.",
     "que_haces": ["Subir un archivo desde el teléfono", "Bajarte lo que dejó una sesión",
                   "Agrupar por tema, fecha o tipo"]},
    {"grupo": "Vigilar", "ruta": "/respaldo", "nombre": "Respaldo",
     "para_que": "Qué trabajo no está respaldado: commits sin subir y repos sin remoto. La razón de ser del hub.",
     "que_haces": ["Ver qué repos tienen commits sin subir", "Volver a medir con «Medir ahora»"]},
    {"grupo": "Vigilar", "ruta": "/servicios", "nombre": "Servicios",
     "para_que": "De quién es cada contenedor de Docker, antes de parar ninguno.",
     "que_haces": ["Ver qué proyecto es dueño de cada contenedor", "Arrancar, parar o reiniciar uno, de uno en uno"]},
    {"grupo": "Vigilar", "ruta": "/maquina", "nombre": "Máquina",
     "para_que": "Cómo está el equipo cuando no hay nadie delante: disco, memoria, GPU y, si hay un SAI, si se fue la luz.",
     "que_haces": ["Ver cómo va el equipo y lo que el hub no pudo medir"]},
    {"grupo": "Vigilar", "ruta": "/consumo", "nombre": "Consumo",
     "para_que": "Cuántos tokens ha costado cada proyecto en los últimos días (Claude Code borra su registro a los 30).",
     "que_haces": ["Comparar el gasto entre proyectos y por días"]},
    {"grupo": "Consultar", "ruta": "/inventario", "nombre": "Inventario",
     "para_que": "Qué tienes construido (kits, skills, scripts), quién lo usa y qué lleva meses sin tocarse.",
     "que_haces": ["Buscar una capacidad que ya hiciste", "Ver qué kits tiene cada proyecto"]},
    {"grupo": "Consultar", "ruta": "/archivos", "nombre": "Archivos",
     "para_que": "Explorar las carpetas de tus proyectos, sin poder tocarlas.",
     "que_haces": ["Navegar por las carpetas", "Abrir una terminal en una carpeta"]},
    {"grupo": "Consultar", "ruta": "/contexto", "nombre": "Contexto",
     "para_que": "Todo el estado del hub en un texto, para pegarlo al principio de una sesión.",
     "que_haces": ["Copiar el contexto y pegarlo en una sesión nueva"]},
    {"grupo": "Ajustes", "ruta": "/conexiones", "nombre": "Conexiones",
     "para_que": "Dónde despliega cada cosa y dónde vive su credencial (nunca la credencial).",
     "que_haces": ["Declarar un servidor, dónde vive su llave y qué proyectos lo usan"]},
    {"grupo": "Ajustes", "ruta": "/acceso", "nombre": "Acceso",
     "para_que": "Usar el hub desde el teléfono u otro aparato, por una red privada: por qué nombres se entra, qué aparatos pueden y si la terminal se abre desde fuera.",
     "que_haces": ["Dar de alta un aparato con un QR («Generar el QR») o quitarlo",
                   "Abrir o cerrar la terminal desde fuera (interruptor apagado de fábrica y en cada reinicio)",
                   "Ver los nombres admitidos; se declaran en acceso.yml, exactos y sin comodines"]},
    {"grupo": "Ajustes", "ruta": "/actualizaciones", "nombre": "Actualizaciones",
     "para_que": "Qué versión del hub tienes, si hay otra publicada y ponerla con un botón.",
     "que_haces": ["Comprobar si hay versión nueva (se mira sola cada hora y al entrar)",
                   "Actualizar con un botón y ver lo que va pasando",
                   "Leer qué trajo tu versión"]},
    {"grupo": "Ajustes", "ruta": "/incidencia", "nombre": "Contar un fallo o una idea",
     "para_que": "Avisar a quien mantiene el hub de algo que falla o proponerle una idea, con la versión y lo justo "
                 "del equipo. Ves entero lo que sale; lo mandas tú desde GitHub con tu cuenta, o lo copias.",
     "que_haces": ["Elegir si es un fallo o una idea, y contarlo",
                   "Repasar los datos del equipo que se añaden, o quitarlos",
                   "Abrirlo en GitHub ya escrito («Abrir en GitHub»), o copiarlo («Copiar el texto»)"]},
    {"grupo": "Ajustes", "ruta": "/canal", "nombre": "Canal",
     "para_que": "El canal de Telegram: quién puede escribir a qué proyecto, y el registro de lo que entra y sale.",
     "que_haces": ["Conceder o quitar permisos del canal"]},
    {"grupo": "Ajustes", "ruta": "/encargos", "nombre": "Encargos",
     "para_que": "Encargos que te manda otra gente por el bot, y quién puede mandarlos.",
     "que_haces": ["Ver los encargos y su conversación", "Dar de alta a quien puede mandarlos"]},
    {"grupo": "Ajustes", "ruta": "/voz/banco", "nombre": "Banco de dictado",
     "para_que": "Medir qué Whisper te entiende mejor con tu voz: lees unas frases en voz alta y se guardan en "
                 "esta máquina con lo que tenías que decir. Nada sale de aquí.",
     "que_haces": ["Grabar las frases una a una, en la PC y en el teléfono",
                   "Repetir o borrar una toma, o vaciar lo de un aparato",
                   "Medir con «python -m hub.banco_dictado medir» y ver la tabla (sección Medir)"]},
]


def pasos(proyectos: list[dict], slots: list[dict], repos: list[dict], paneles: list[dict],
          niveles: dict[str, str], existe=lambda ruta: True,
          secretario: str | None = None) -> list[dict[str, Any]]:
    """Los primeros pasos, cada uno con `hecho` medido sobre el estado real.

    `secretario` es su nombre cuando él es la voz del hub (C-0160). Entonces
    el asistente está retirado aunque siga declarado, y la guía no puede
    mandar a instalarlo ni a pedirle nada (C-0355): el primer paso es
    conocerle a él, y «Guíame» le pregunta a él.

    Todo llega de fuera —de `api.py`—: el registro entero (archivados incluidos,
    que es como cuenta el raíl), los slots activos, los repos medidos, los
    paneles, los niveles y `existe`. Así esto no lee la base, tmux ni el disco
    por su cuenta (una sola costura de lectura; la base, desde C-0056).

    🔴 Un proyecto cuenta sólo si su carpeta **existe**. El registro recién
    instalado trae dos de ejemplo con rutas inventadas, y contándolos el paso
    «registra tu primer proyecto» salía hecho sin que nadie hubiera registrado
    nada (visto en la sala limpia del 16-oct).
    """
    hay_asistente = any(p.get("tipo") == "asistente" for p in proyectos)
    # Cómo se le nombra en una frase: por su nombre, o «el secretario» si no
    # le han puesto uno (el mismo criterio que la portada).
    a_quien = None
    if secretario:
        a_quien = "al secretario" if secretario == "Secretario" else f"a {secretario}"
    filas = sorted((p for p in proyectos if p.get("tipo") not in ("asistente", "kit")), key=lambda p: p["id"])
    propios = [p["id"] for p in filas if p.get("asiento") and existe(p["asiento"])]
    fantasmas = [p["id"] for p in filas if not (p.get("asiento") and existe(p["asiento"]))]
    con_slot = sum(1 for p in paneles if p.get("slot_id"))
    con_nivel = sum(1 for n in niveles.values() if n and n != "nada")
    primero = propios[0] if propios else None

    voz = {"id": "asistente", "titulo": "Instala el asistente",
           "por_que": "Es el chat de abajo a la derecha. Te explica cada pantalla, te lleva a ella y "
                      "hace contigo lo básico: registrar proyectos, crear slots, apuntar notas.",
           "como": "En una terminal, dentro de la carpeta del hub: bash scripts/sembrar-asistente.sh. "
                   "Se declara solo; en menos de un minuto sale el chat.",
           "hecho": hay_asistente, "enlace": None, "pregunta": None}
    if a_quien:
        # Hecho por definición: sólo es la voz si está montado.
        voz = {"id": "secretario", "titulo": f"Conoce {a_quien}",
               "por_que": "Es quien te habla en todas las pantallas. Te explica cada una y hace contigo "
                          "lo básico: registrar proyectos, crear slots, apuntar lo que quedas en hacer.",
               "como": "Tiene su panel en cada pantalla y su propia pantalla en el menú. "
                       "Pregúntale por escrito o con «Hablar».",
               "hecho": True, "enlace": {"ruta": "/secretario", "etiqueta": "Ir a su pantalla"},
               "pregunta": None}
    lista = [
        voz,
        {"id": "proyecto", "titulo": "Registra tu primer proyecto",
         "por_que": "Todo lo que el hub enseña sale de su registro. Sin proyectos, las pantallas están vacías.",
         "como": f"Si ya existe, pídeselo {a_quien or 'al asistente'} («quiero registrar un proyecto que ya tengo»). "
                 "Si es nuevo, botón «Proyecto nuevo» en el Panorama."
                 + (f" En tu registro hay {len(fantasmas)} cuya carpeta no existe "
                    f"({', '.join(fantasmas[:3])}{'…' if len(fantasmas) > 3 else ''}): no cuentan. "
                    "Si son los de ejemplo, bórralos de projects.yml cuando quieras."
                    if fantasmas else ""),
         "hecho": bool(propios), "enlace": {"ruta": "/", "etiqueta": "Ir al Panorama"},
         "pregunta": "Quiero registrar mi primer proyecto en el hub. Guíame paso a paso."},
        {"id": "slot", "titulo": "Crea un slot",
         "por_que": "Un slot es una línea de trabajo con nombre («bug del login»). Guarda su nota "
                    "aunque se caiga todo, y te lleva a su ventana con un clic.",
         "como": "En la ficha del proyecto, sección Slots: «Slot nuevo», debajo de la lista.",
         "hecho": bool(slots),
         "enlace": {"ruta": f"/proyecto/{primero}#slots" if primero else "/",
                    "etiqueta": "Ir a sus slots" if primero else "Ir al Panorama"},
         "pregunta": "¿Qué es un slot y cómo creo el primero?"},
        {"id": "trabajo", "titulo": "Trabaja desde Trabajo",
         "por_que": "Slots a la izquierda, terminal en medio, nota a la derecha: es donde se pasa el día.",
         "como": "En la lista de la izquierda, «Lanzar» bajo el slot abre su ventana. Lo que abras sin slot cae a la bandeja.",
         "hecho": con_slot > 0, "enlace": {"ruta": "/trabajo", "etiqueta": "Ir a Trabajo"},
         "pregunta": "Explícame la pantalla de Trabajo: qué hay en cada parte y cómo la uso."},
        {"id": "respaldo", "titulo": "Mira qué falta por respaldar",
         "por_que": "Commits sin subir y repos sin remoto: lo que perderías si hoy se rompe el disco.",
         "como": "Respaldo lo mide solo cada rato; «Medir ahora» lo mide en el momento.",
         "hecho": bool(repos), "enlace": {"ruta": "/respaldo", "etiqueta": "Ir a Respaldo"},
         "pregunta": "¿Cómo leo la pantalla de Respaldo y qué hago con lo que sale?"},
        {"id": "orquestador", "titulo": "Prueba el orquestador", "opcional": True,
         "por_que": "Le das una tarea y él se la pide a las sesiones de tus proyectos, sin que estés delante.",
         "como": "Primero dale alcance a un proyecto en Orquestador → Permisos; por defecto no llega a ninguno.",
         "hecho": con_nivel > 0, "enlace": {"ruta": "/orquestador/permisos", "etiqueta": "Ir a Permisos"},
         "pregunta": "¿Cómo funciona el orquestador y qué nivel le doy a un proyecto?"},
    ]
    siguiente = next((p for p in lista if not p["hecho"] and not p.get("opcional")), None)
    for p in lista:
        p.setdefault("opcional", False)
        p["siguiente"] = p is siguiente
        if not (hay_asistente or a_quien):
            p["pregunta"] = None     # sin nadie que conteste, «Guíame» sólo podría fallar
    return lista


def mapa(encendidas: frozenset[str] | set[str] = frozenset()) -> list[dict[str, Any]]:
    """Las pantallas, agrupadas en el orden en que se presentan.

    Las de una herramienta opcional, sólo si está en `encendidas` (438): lo
    encendido llega de `api`, como todo lo demás."""
    grupos: dict[str, list[dict[str, Any]]] = {}
    for p in PANTALLAS:
        if p.get("opcional") and p["opcional"] not in encendidas:
            continue
        grupos.setdefault(p["grupo"], []).append(p)
    return [{"grupo": g, "pantallas": ps} for g, ps in grupos.items()]
