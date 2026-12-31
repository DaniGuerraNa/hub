# La API de lectura

Todo lo que el hub mide se puede leer en JSON. No es una función aparte: **es la
misma costura que consume su propia interfaz**, así que lo que ves en pantalla y
lo que sale por aquí no se pueden contradecir.

Sirve para lo de siempre — un script tuyo, un `jq` rápido, un panel propio — y
para lo que originó el asistente: pegar el estado al principio de una sesión de
Claude sin tener que contarlo a mano.

## Verla entera

```bash
curl -s localhost:8787/openapi.json | jq '.paths | keys'
```

Es el esquema que FastAPI genera del código, así que **no puede quedarse
desactualizado**: si un endpoint cambia, cambia ahí. Empieza por ahí antes que
por esta lista, que es un resumen. No hay página de documentación
(`/api/docs`): FastAPI la sirve cargando Swagger de internet, y el hub no
carga nada de fuera.

## Lo que más se usa

| Endpoint | Qué devuelve |
|---|---|
| `/api/contexto` | **Todo el estado en una llamada**: proyectos, respaldo, servicios, conexiones, bandeja, paneles, capacidades y kits |
| `/api/contexto?formato=md` | Lo mismo en markdown, escrito para pegarlo tal cual |
| `/api/resumen` | Lo que pinta la portada |
| `/api/proyectos` · `/api/proyecto/<id>` | El registro, ya indexado |
| `/api/respaldo` | Commits sin respaldar, repos en riesgo, y `hay_git` |
| `/api/servicios` | Contenedores, con su dueño |
| `/api/conexiones` | Datos de conexión y el estado del puntero — **nunca la credencial** |
| `/api/inventario` | Capacidades, con `medido_en` para saber de cuándo es la foto |
| `/api/kits` | Kits, su deriva y sus consumidores |
| `/api/paneles` | Los paneles de tmux del último muestreo |
| `/api/buscar?q=` | Búsqueda sobre todo lo indexado |
| `/api/sesiones` · `/api/sesion/<id>` | Sesiones de Claude Code y su contenido, ya filtrado |
| `/api/sesion/<sesión de tmux>/ventana/<n>/entrada` | Qué acepta ahora esa ventana: si hay un agente listo, si pregunta algo, si piden una contraseña, si es un programa donde lo escrito es un texto. Sólo eso, nunca lo que hay en pantalla |
| `/api/componentes` | Qué les falta a Navegante y Reuniones, paso a paso |

```bash
curl -s localhost:8787/api/respaldo | jq .commits_sin_respaldo
curl -s "localhost:8787/api/contexto?formato=md"
```

## Lo que hay que saber antes de automatizar nada

**Las cifras son del último escaneo, no de este instante.** Medir cuesta —git y
docker son procesos externos— así que el hub guarda lo medido y lo refresca por
ciclos o cuando se lo pides. `/api/respaldo` y `/api/inventario` traen su
`medido_en`: úsalo, o acabarás tratando una foto de la semana pasada como si
fuera de ahora.

**Un cero puede significar «no he podido mirar».** Por eso `/api/respaldo` trae
`hay_git`: si es `false`, el cero no dice que no tengas trabajo sin respaldar,
dice que no se pudo comprobar. La regla vale para todo el hub.

🔴 **Escribir es otra cosa.** Los endpoints que cambian algo comprueban de dónde
viene la petición: un `POST` desde otra página web se rechaza con 403. Desde
`curl` o desde un script tuyo funcionan —no mandan cabecera `Origin`—, pero eso
es deliberado y no un descuido: quien puede ejecutar `curl` en tu máquina ya
puede ejecutar cualquier cosa. Lo que se cierra es que una web que visites
maneje tu hub por detrás.

Y por lo mismo: **no expongas el puerto a la red**. La API es de lectura, pero
`/terminal` da acceso de shell y vive en el mismo servidor. El hub escucha sólo
en `127.0.0.1`; para entrar desde otro aparato está [Acceso](/acceso) —red
privada, nombres exactos, aparatos dados de alta con un QR y la terminal tras
su propio interruptor—, explicado en [`10-mas-pantallas.md`](10-mas-pantallas.md).
Nunca `0.0.0.0` ni internet.

### Los que crean cosas

| Endpoint | Cuerpo | Qué hace |
|---|---|---|
| `POST /api/proyecto/nuevo` | `{id, nombre, ruta, dominio?, guardrail?, estado_ref?, rutas?}` | Carpeta **vacía** + alta + agente dentro |
| `POST /api/kit/nuevo` | `{id, nombre, ruta, guardrail?}` | Igual, copiando `semillas/kit/` |
| `POST /api/proyecto/anexar` | `{id, nombre, ruta, dominio?, guardrail?, estado_ref?}` | Sólo el alta de una carpeta que **ya existe**. No escribe dentro ni lanza a nadie |
| `POST /api/slot` | `{proyecto_id, nombre, ruta?}` | Un slot |
| `POST /api/nota` | `{texto, slot_id?}` | Una nota. Sin `slot_id`, en el slot del panel donde estás |
| `POST /api/programado` | `{slot_id, texto, cuando}` | Un mensaje programado; `cuando` con zona horaria |
| `POST /api/lienzo` | `{proyecto_id, titulo, cuerpo, plantilla?, slot?}` | Un lienzo. Si ya existe y lo editaste tú, contesta 409. Cada valor va en su línea: en `decisiones` uno escrito en bloque (`>-`, `\|`) se pasa a una; en las demás, si una clave que se pinta lleva `>-` o `\|`, contesta 400 diciendo la línea |

En `proyecto/nuevo`, `estado_ref` vale `ESTADO.md` si no lo mandas, y `rutas`
es una lista (o un texto con una ruta por línea). `dominio` vale `personal` y
`guardrail`, `ask`.

Los dos primeros contestan siempre con `ok`, sin lanzar excepciones a la cara:

- `{"ok": false, "ocupada": true}` — la ruta ya tiene contenido. No se toca nada.
- `{"ok": false, "bloqueado": true}` — el guardrail del proyecto lo impide.
- `{"ok": true, "agente": false, "aviso": "…"}` — con `guardrail: never` la cosa
  **queda creada y registrada**, pero no se lanza a nadie. 🔴 Míralo: dar por
  hecho que `ok` implica agente deja un proyecto que existe y que nadie sabe que
  existe.
- `{"ok": true, "agente": true, "session": "…", "ventana": N}` — dónde mirarlo.

### Preparar Navegante o Reuniones

| Endpoint | Cuerpo | Qué hace |
|---|---|---|
| `POST /api/componentes/preparar` | `{nombre}` (`navegante` o `reuniones`) | Abre en `/trabajo` una ventana en su carpeta con Claude y el encargo de prepararlo, **sin Enter**. Contesta `{ok, session, ventana}` |

### Los que llama el agente de Reuniones

Sólo los usa el agente de Windows, y todos exigen su llave en la cabecera
`X-Reuniones-Token`, venga la petición de donde venga. Sin ella contestan 401;
desde otra máquina, 403. El agente de otro Windows entra en estas rutas, y en
ninguna otra, con la llave que se le dio al descargarlo.

| Endpoint | Qué hace |
|---|---|
| `POST /api/reuniones/latido` | Cada segundo: qué ve el agente (monitores, micros, apps con audio, si graba). Devuelve la orden vigente |
| `POST /api/reuniones/miniatura/<n>` | Una captura pequeña del monitor `n`, para elegir cuál grabar |
| `POST /api/reuniones/subida/<id>/plan` | Sólo otro Windows: `{archivos: [{ruta, bytes, sha256}]}` de una grabación suya. Devuelve qué falta y desde qué byte, o `{hecha: true}` |
| `POST /api/reuniones/subida/<id>/parte?ruta=&desde=` | Un trozo, de 8 MB como mucho. Si no va por ahí, 409 con `hasta` |
| `POST /api/reuniones/subida/<id>/cerrar` | Comprueba el SHA-256 de cada archivo; hasta entonces la reunión no existe para el hub |

### Los que llama el Puente KVM

Sólo contestan a otro programa de esta máquina (el nombre de casa, la
conexión de loopback y **sin `Origin`**: con él, 403), sólo de reuniones del
puente (`AAAAMMDD-HHMMSS-kvm`) y con la herramienta encendida (si no, 404).
Lo que se lee lo eligió la persona en el panel del puente: sin nada
compartido, 403.

| Endpoint | Qué hace |
|---|---|
| `GET /api/reuniones/puente` | Las últimas 50 reuniones del puente: `id`, `titulo`, `fecha`, `duracion_s`, `estado` (grabando, sin-procesar, procesando, hecho o fallo) y `partes` compartidas |
| `GET /api/reuniones/puente/<id>?desde=N` | Una página (unos 30.000 caracteres) desde el segundo `N`: `resumen` (sólo en la primera), `lineas` (`[hh:mm:ss] Quien: texto`), `fotos` (sus segundos), cada una sólo si está compartida; `siguiente` dice desde dónde sigue, o `null`; `aviso`, si aún no está procesada o falló |
| `GET /api/reuniones/puente/<id>/foto/<segundo>` | Una foto en JPEG, sólo con las fotos compartidas |
