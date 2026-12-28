# Puente KVM

Para quien tiene un **JetKVM**: deja que Claude Code, en esta máquina, lea y
escriba en un **Mac donde no se puede instalar nada**. El JetKVM ve la salida
HDMI del Mac y teclea en él como un teclado USB; el puente es el programa que
lo maneja, con su propia web y su propia terminal de Claude.

Viene con el hub, en `componentes/puente-kvm` del clon, pero es un programa
aparte: su servicio (`puente-kvm`) no es del hub, y el hub no lo arranca ni lo
reinicia. El hub sólo enseña cómo está y te lleva a él.

🔴 **Aún no se ha probado con un JetKVM de verdad.** Todo lo medido es con el
Mac simulado que trae el puente. Qué está medido, qué no y cómo probarlo con
el aparato delante: `componentes/puente-kvm/docs/pruebas-con-el-aparato.md`.

🔴 **La dirección de su web en la PC no se publica ni se reenvía**, tampoco con
`tailscale serve`: ahí no se pregunta qué aparato entra, y dentro hay una
terminal con Claude Code que teclea en otra máquina. Escucha sólo en
`127.0.0.1` y así se queda. Para usarlo desde otro aparato está su otro puerto,
que sí pregunta: «Usarlo entero desde el teléfono u otro aparato», abajo.

## Viene apagado

Es una herramienta opcional. Apagada, no sale en ningún menú ni en ninguna
búsqueda, y el hub se ve como si no existiera. Se enciende en **Ajustes →
Guía**, «Herramientas opcionales», y vale para todos los aparatos de esta
instalación. Encendida, sale en el menú (Agentes) y su pantalla es
[`/puente`](/puente).

## La pantalla

- **Cómo está:** si el puente está en marcha, con qué aparato (el JetKVM o el
  Mac simulado), si llega a él y quién tiene el teclado del Mac (la persona,
  Claude porque la persona se lo dio, o nadie tras «Parar»). Para volver a
  mirar, «Volver a mirar».
- **«Abrir el puente»**, en una pestaña aparte. En la PC donde corre sale
  siempre que conteste; desde el teléfono u otro aparato, sólo si encendiste
  usarlo completo desde fuera (abajo). Si no, ahí sale «Ver el Mac».
- **«La terminal desde fuera está cerrada»**, sólo desde otro aparato: el botón
  que la abre, que hace falta para el Claude del puente.
- **«Usarlo desde el teléfono u otro aparato»**, sólo en la PC: qué está
  encendido y «Preparar con Claude» para publicarlo en tu red privada.
- **Lo que le falta**, mientras falte algo, con «Preparar con Claude».

En la pantalla del puente, la imagen del Mac es **el vídeo del JetKVM tal
cual**, decodificado por el navegador: va a los fotogramas que mande el
aparato y el puntero responde casi como en su web. Con el Mac simulado, o en
un navegador que no sabe decodificar ese vídeo, va por imágenes sueltas (unas
12 por segundo usándolo). `/panel?medir=1` enseña cuántos fotogramas se pintan
y el retraso del puntero, por si algo va lento.

Dar el control a Claude, pararlo y aprobar un cambio se hace **en la pantalla
del puente**, no desde el hub. El hub no le manda nada: sólo le pregunta cómo
está, y de lo que contesta no enseña lo que se ha leído del Mac.

**Cuándo vuelve el control.** Una vez dado, Claude lo conserva durante **todo
el encargo** (una lectura, repetirla si salió mal, varios cambios seguidos) y
vuelve a ti cuando termina su turno o te pregunta algo. También vuelve con
«Parar», «Retomar el Mac», a los 10 minutos sin que Claude haga nada y al
pulsar **«Usar el Mac desde aquí»**, que se lo quita al momento (lo que
estuviera haciendo se corta en su siguiente tecla). Si interrumpes a Claude con
Esc, vuelve al empezar el encargo siguiente. Si el puente no recibe los avisos
de la terminal de Claude, devuelve el control tras cada lectura o escritura,
como antes.

**Correcciones pequeñas sin aprobar cada una.** En el diálogo de «Dar el
control a Claude» hay una casilla: con ella, durante ese encargo, las
correcciones que quepan en 20 líneas y 1 500 caracteres **en total** se
escriben sin tu clic (un documento nuevo, o quitar más de la mitad de uno,
nunca; tampoco lo escrito en otra ventana que la región del editor de Ajustes,
porque los atajos son los del programa calibrado). Si sale marcada o no lo
eliges en Ajustes → **«Permisos de Claude»**; la casilla **«Trabajo delicado:
pregúntame todo»** las desmarca todas para ese encargo. «Leer» y «Escribir»
desde la pantalla del puente dan el control sin permisos.

**La ventana en la que trabaja Claude.** Claude puede leer cualquier ventana
dándole su zona, y el cambio se escribe en la misma zona que se leyó: no hace
falta mover la región del editor en Ajustes para cada trabajo. El panel
recuadra la zona de la tarea en marcha. Escribir por partes necesita números
de línea y los atajos del programa calibrado: Notas y el navegador se pueden
leer, pero no editar por partes.
El panel dice cuánto lleva, el cambio lleva la placa «aprobado por tu permiso»
y, al volver el control, la bitácora dice cuántas escribió sin pedirte:
revísalas antes de guardar.

**Mediciones de uso** (Ajustes): tiempos, cuántas veces y si salió bien o mal,
sin texto, nombres ni capturas; 30 días en tu máquina. «Preparar para enviar»
da un .zip para mandarlo tú; el hub nunca lo pide ni lo recibe.

**El retraso del vídeo.** El vídeo del JetKVM llega 1-2 s tarde. Tras cada
tecla, el puente espera a **ver** el cambio antes de capturar, hasta el
**Retraso del vídeo** de Ajustes (3000 ms de fábrica). Si una lectura avisa de
que tardó cerca del tope, súbelo.

La terminal de Claude del puente vive en una sesión de tmux, `puente-claude`,
y por eso sale en **Trabajo** como cualquier otra. En **Talleres** no sale:
el puente lanza Claude desde una `bash`, y Talleres sólo enseña las sesiones
donde ve un agente. **No la
hagas slot**: teclea en otra máquina, y lo que el hub ofrece para un slot
(escribirle, retomarlo, encargarle trabajo) no es para ella.

Esa terminal **sólo carga lo del puente** (sus skills, sus permisos y su
servidor MCP), no tus conectores, skills, agentes ni plugins de Claude Code,
y no sale en su control remoto; de tus ajustes se lleva el modelo, el
esfuerzo, la interfaz, la barra de estado, los avisos al teléfono y lo que
tengas prohibido o te pregunta. Si tus ajustes dicen cómo autenticarse
(`apiKeyHelper`, `env`…), los carga para poder arrancar.

## Prepararlo

«Preparar con Claude» abre en `/trabajo` una ventana en su carpeta con `claude`
y el encargo **escrito y sin lanzar**: pulsa Enter ahí. Esa sesión sigue el
`INSTALAR.md` del puente, pidiendo permiso antes de cada orden o sin pedirlo,
como elijas junto al botón (el del teléfono del puente, siempre pidiéndolo). A mano, en
`componentes/puente-kvm` (siempre con `uv run --frozen`, y sin `git pull` ahí:
el puente se actualiza con el hub):

| Paso | Cómo |
|---|---|
| Su entorno | `uv sync --frozen` (no reescribe `uv.lock`: `componentes/` está dentro del clon) |
| Qué le falta | `uv run --frozen puente-kvm comprobar --sin-entrar` |
| Con systemd | `PUENTE_TRABAJO="$HOME/puente-trabajo" bash scripts/servicio.sh unidad` enseña la unidad; `PUENTE_TRABAJO="$HOME/puente-trabajo" bash scripts/servicio.sh instalar` la instala y lo arranca. La variable, delante de las dos: sin ella, la unidad que ves no es la que se instala |
| Sin systemd | `PUENTE_TRABAJO="$HOME/puente-trabajo" bash scripts/arrancar.sh`, en su propia ventana (Ctrl+C lo para) |
| Comprobar | `uv run --frozen puente-kvm comprobar --sin-entrar`, y la pantalla `/puente` |

`comprobar` **sin** `--sin-entrar` entra en el JetKVM con la contraseña, y
eso le cierra su web si la tienes abierta en un navegador: úsalo así sólo
cuando quieras probar el aparato.

**`PUENTE_TRABAJO`, fuera del clon del hub.** Es la carpeta donde trabaja la
sesión de Claude del puente y donde queda lo que se trae del Mac. Dentro del
clon, Claude Code cargaría también el `CLAUDE.md` del hub y lo leído del Mac
acabaría en una carpeta que se vuelve a clonar. El puente prepara esa carpeta
solo. Con systemd, la variable queda dentro de la unidad al instalar; sin
systemd, hay que ponerla cada vez que se lanza.

**La contraseña del JetKVM la pones tú**, nunca Claude: una línea
`JETKVM_CLAVE=…` en `~/.config/puente-kvm/entorno`, con permisos 600. No va en
ningún archivo del clon ni en los ajustes del puente, y Claude no la toca: sus
permisos le niegan leerlo y editarlo. La dirección del aparato se elige en
**Ajustes**, en la web del puente.

## Despertar el Mac, el jiggler y pegar texto

En la pantalla del puente, bajo la imagen del Mac:

- **«Despertar el Mac»** lo saca del reposo, como «Intentar despertar» de la
  web del JetKVM (una tecla normal no lo despierta), y dice si volvió la
  imagen. Si el puente conectó con el Mac dormido (sin imagen), al despertarlo
  la conexión vuelve sola. Un Mac apagado no se enciende así. Claude también
  puede despertarlo (`despertar_mac`), pero sólo con el control.
- **Saber si el Mac está en reposo**: el JetKVM se lo dice al puente en el
  momento (por el USB), así que la placa de arriba pone «Mac en reposo» y el
  panel enseña «El Mac está en reposo» con «Despertar el Mac». El aviso se va
  solo, sin recargar, en cuanto vuelve la imagen (despiertes el Mac desde aquí
  o tocando su teclado). Si el JetKVM no ve el Mac por USB, también lo dice:
  sin USB no llegan ni el teclado ni la señal de despertar.
- **«Reconectar»**, junto a «Despertar el Mac»: vuelve a conectar con el
  JetKVM si se perdió la conexión. Cierra su web si alguien la tiene abierta
  (el aparato admite una sola sesión) y el control vuelve a ti. No deja con
  Claude haciendo una tarea ni con una reunión grabándose.
- **«Jiggler»** lo enciende y lo apaga: el JetKVM mueve el ratón 1 a 3 píxeles
  cuando nadie lo toca, para que el Mac no se bloquee ni te ponga «ausente».
  El botón pone «Frecuente, cada 30 s»; Claude puede ponerle horario si se lo
  pides («de 9 a 18 entre semana»: un cron con segundos y tu zona horaria) y
  te pide permiso antes. Queda guardado en el aparato: **sigue aunque cierres
  el puente**, y el botón dice cuál corre.
- **«Teclado del Mac»**, junto a «Pegar texto» mientras usas el Mac: «Pegar
  texto» (y Claude al teclear) escribe tecla a tecla, y el Mac convierte cada
  tecla según su fuente de entrada. Si no es la misma, los acentos salen como
  símbolos raros (con «U.S.» en un Mac español, «á» sale «€a»). Un Mac en
  español de España suele tener «Español - ISO».
- **Calibrar el teclado**, para una fuente que el puente no trae (la
  latinoamericana, por ejemplo). No hay botón: se le pide al Claude del puente
  («calibra el teclado») y lo hace en dos partes, sin pedir ningún programa en
  concreto:
  1. **Medir, en un TextEdit vacío** en texto normal, con las comillas
     inteligentes y la corrección automática apagadas. Pulsa cada tecla en sus
     cuatro capas (sin nada, Mayús, Opción, Mayús+Opción), una línea numerada
     por tecla, y lee lo que sale.
  2. **Comprobar, en el programa donde escribes tus consultas** (el que uses,
     con SQL Server o PostgreSQL): teclea una consulta que no lee ninguna tabla
     ni cambia nada, la ejecutas tú, y con las huellas que devuelve se verifica
     cada carácter. Así se comprueba también que ese programa no cambia lo
     tecleado (cierre automático de paréntesis, atajos con Opción).

  Al final, en **Ajustes → Teclado** sale «Medida: … verificada» con el botón
  **«Usar»**: lo pulsas tú. ¿Por qué no basta con el texto? El puente no abre
  archivos del Mac, sólo ve su pantalla, y a la vista se confunden `´` `'` `’`
  o `^` `ˆ`, justo lo que rompe un SQL; la huella la calcula el Mac con lo que
  de verdad llegó. En Ajustes están también las **teclas que el puente nunca
  pulsa** al teclear (de fábrica Opción+X, que en DBeaver ejecuta el script;
  en VS Code conviene añadir `alt+z, shift+alt+a, shift+alt+f, shift+alt+i`).
  «Latinoamericano ISO» son dos cosas: «Latinoamericano» es la fuente que se
  mide; ISO es la forma de tu teclado físico, y no cuenta, porque para el Mac
  el JetKVM es otro teclado. Si al conectarlo el Mac pregunta qué tipo de
  teclado es, contesta lo que quieras, pero no lo cambies después de calibrar.

## Grabar una reunión del Mac

Encima de la pantalla del Mac, en la web del puente, hay un botón: **«Estoy en
reunión»** empieza a grabar lo que suena en el Mac y su pantalla, y **«Salí de
la reunión»** lo para. Lo pulsas tú: ni Claude, ni el secretario, ni el hub lo
empiezan, porque graba a otras personas.

- **Tu voz no se graba.** El JetKVM no tiene micrófono: graba lo que el Mac
  manda a su salida de sonido, o sea a los demás. Lo que dices entra al Mac
  por su micro y no pasa por el JetKVM.
- **En el Mac, elige la salida del JetKVM:** Ajustes del Sistema → Sonido →
  Salida → el dispositivo USB del JetKVM. **No «JetKVM v1»**: ésa es la del
  HDMI, y por ahí no llega nada. Si no llega sonido, el puente lo avisa;
  en silencio no se distingue de una salida mal elegida.
- **Para oír y grabar a la vez:** «Configuración de Audio MIDI» (viene con
  macOS) → «+» → «Crear dispositivo de salida múltiple», con el JetKVM y tus
  auriculares, y elígelo como salida. Con él no van las teclas de volumen.
  Aún no se ha comprobado en un Mac.
- **Firmware del JetKVM 0.5.9 o posterior.** Su audio viene apagado: al
  empezar cada reunión el puente lo enciende y reconecta (la imagen se corta
  unos segundos y, si Claude tenía el control, vuelve a ti), y al pararla lo
  apaga. Con una tarea de Claude a medias no empieza: espera a que acabe.
- **Se procesa sola en Reuniones.** Al pararla, Reuniones la encuentra en unos
  minutos (sale como «Mac (JetKVM)») y la transcribe y resume como las demás;
  si no quieres esperar, «Procesar» en su página. Hace falta el procesado de
  Reuniones preparado (su parte de WSL); el agente de Windows no. Lo grabado
  se queda en los datos del puente (`PUENTE_HOME/reuniones`), y la
  transcripción va a Claude para el resumen, como la de cualquier reunión.

### Darle una reunión al Claude del puente

El Claude del puente no abre la carpeta de las grabaciones: son de otras
personas. Si quieres que use lo que se explicó en una reunión, **se la das
tú**: en la pantalla del puente, «Darle una reunión a Claude» (o se abre
sola cuando él te la pide, diciendo para qué) enseña tus reuniones grabadas
por el puente. Marcas una y qué puede leer de ella:

- **Transcripción**: lo dicho, con la hora y el nombre de cada voz si se
  los pusiste en Reuniones.
- **Resumen**: el que hizo Reuniones del hub.
- **Fotos**: las capturas de la pantalla compartida, una a una.

El audio no está entre las opciones: no se le da nunca. Lo que marcas queda
compartido para esa reunión hasta que lo desmarques, y Claude lo consulta las
veces que necesite sin volver a preguntarte; lo que ya leyó no se borra de su
conversación al quitarlo. Una reunión que aún se está procesando no le da
texto: tiene que terminar. Por dentro, Claude se la pide al hub, que sólo
contesta a programas de esta misma máquina y sólo con lo que marcaste.

## Al actualizar y al desinstalar el hub

- **Al actualizar el hub, el puente se reinicia solo** si tiene su servicio
  de systemd y no está ocupado (una lectura, una escritura, el control dado
  a Claude, una reunión grabando o tú con «Usar el Mac desde aquí» abierto en
  su pantalla, aunque no estés moviendo nada). Si lo está, la actualización no
  lo corta, y Actualizaciones te dice cómo quedó con un enlace a esta pantalla.
- **Lo que falte, con botones, en la pantalla del puente.** Mientras siga con
  el código de antes, arriba sale un aviso con dos pasos:
  1. **«Reiniciar el puente»**: la imagen del Mac y la terminal se cortan
     unos segundos y la página vuelve sola. Si está ocupado, te dice por qué
     y no lo corta: vuelve a pulsarlo cuando acabe.
  2. **«Reabrir la conversación de Claude»**, para que Claude tenga las
     herramientas nuevas (la conversación sigue: Claude Code la retoma). Si
     Claude está trabajando, o recién reiniciado el puente no se sabe si lo
     estaba, te pregunta antes; igual al abrir otra conversación o una nueva.
  **Sin systemd** no hay botón de reiniciar: el aviso dice el comando. Vuelve
  a lanzar `scripts/arrancar.sh` **con la misma `PUENTE_TRABAJO` delante**
  (sin ella, Claude volvería a trabajar dentro del clon); el paso 2 sí tiene
  botón.
- **Desinstalar el hub no quita su servicio.** Antes, en
  `componentes/puente-kvm`: `bash scripts/servicio.sh quitar`. Se quedan sus
  datos (`~/.local/share/puente-kvm`, con las reuniones grabadas), la contraseña y la carpeta de trabajo
  (`~/puente-trabajo`, con lo leído del Mac): bórralos a mano si quieres.

## Teams en el teléfono: avisos y ver el Mac

Para cuando no estás delante del Mac. Lo que ve el puente es tu pantalla de
trabajo: **no se guarda ninguna imagen**, y del Mac sólo sale de tu PC el
aviso a tu teléfono, sin lo que te escribieron.

- **Avisos de Teams.** El puente mira, sin tocar el Mac, dos sitios de su
  pantalla: el icono de Teams en el Dock (el globo rojo de «tienes algo») y
  la franja donde salen los avisos, arriba. Se marcan una vez en la web del
  puente, Ajustes → «Avisos de Teams en tu teléfono»: «Marcar el icono de
  Teams» y arrastrar sobre él, «Marcar la franja de avisos» y arrastrar,
  «Así se ve sin nada nuevo» con Teams sin globo, y encender. Después, en el
  hub, pantalla Puente KVM → «Avisos al teléfono», encender «Algo nuevo en
  Teams». Te lo manda el secretario, como sus recordatorios, y lo que llega
  seguido sale junto (uno cada 5 min, se cambia ahí mismo). Mientras Claude o
  tú usáis el Mac desde el puente no cuenta nada: lo que cambia entonces lo
  habéis cambiado vosotros. No distingue un globo de «1» de uno de «2»: avisa
  cuando aparece.
- **De ciertas personas.** En la web del puente, Ajustes → «De ciertas
  personas»: escribe los nombres (uno por línea, como salen en Teams), pulsa
  «Instalar el lector» una vez (unos 500 MB, tarda unos minutos) y «Guardar
  la lista». El aviso dice «Algo nuevo en Teams de Ana Pérez»; con «Avisarme
  sólo de estas personas», los demás no avisan (el globo del icono tampoco,
  que no dice de quién). El nombre se busca en la línea de quién escribe, no
  en el mensaje.
- **«No puedo ver tu Mac».** En el mismo sitio del hub: si el puente no ve la
  pantalla (Mac en reposo, sin imagen, el puente caído) durante unos minutos,
  te avisa una vez por corte, en el horario que elijas.
- **Ver el Mac desde el teléfono.** Desde un teléfono dado de alta en
  Acceso, en la pantalla Puente KVM del hub, «Ver el Mac»: la pantalla del
  Mac, que se renueva cada 2 s (con «Acercar» para leer), y lo nuevo de
  Teams. Desde allí no se escribe nada en el Mac: para manejarlo está «Abrir
  el puente», con su propio interruptor («Usarlo entero desde el teléfono u
  otro aparato», abajo). La primera vez, en la PC, en esa misma
  pantalla, «Usarlo desde el teléfono u otro aparato» → «Preparar con Claude»:
  publica en tu red privada sólo el puerto del puente para otros aparatos
  (8797), nunca el de su web en la PC. **Viene apagado**: se enciende desde el propio teléfono («Ver el
  Mac» → «Encender») o en la web del puente, Ajustes → «Ver el Mac desde el
  teléfono», y se queda como lo dejes, también si el puente se reinicia o se
  actualiza. Abajo de la página del teléfono está «Apagar». Apagado, el
  teléfono sólo ve que está apagado y el botón. Si dice «no está dado de
  alta», dale de alta en Acceso; si dice que no puede preguntarle al hub, el
  hub de la PC no contesta.
- **Pedirle a Claude que mire.** En «Ver el Mac», escribe por ejemplo «entra a
  Teams y mira si tengo algo» o «léeme la agenda de hoy» y «Pedir»: Claude
  mira y te contesta ahí mismo (un par de minutos). **Sólo navega**: cambia
  de vista en Teams (Actividad, Chat, Calendario), desplaza y hace clic en el
  icono de Teams del Dock (el que marcaste para los avisos; sin marcarlo, no
  puede traer Teams al frente). No escribe, no pulsa Enter y no hace clic en
  nada más, así que no puede contestar, enviar ni unirse a una reunión: si se
  lo pides, te dirá que desde el teléfono no se puede. Si alguien está usando
  el Mac por el puente, espera. «Parar» lo corta y devuelve el Mac.
- **Avisos antes de cada reunión.** Cuando Claude lee la agenda (porque se
  lo pides, o solo por la mañana si en la web del puente, Ajustes → «La
  agenda de la mañana», pones una hora), apunta las reuniones de hoy. En el
  hub, Puente KVM → «Avisos al teléfono», enciende «Antes de cada reunión de
  Teams»: el secretario te avisa unos minutos antes de cada una, con su
  título. La de la mañana sólo se lee si la pantalla lleva un par de minutos
  quieta (si estás trabajando en el Mac, lo intenta más tarde, hasta dos
  horas después) y necesita la vigilancia encendida. Una reunión añadida a
  última hora te llega igual por el aviso de Teams («empieza en 15 min»).

## Pasar archivos: del Claude del puente a ti, y al revés

En **«Archivos»**, arriba en la pantalla del puente, sin salir de él y también con
el teléfono. El puente no le mete ni le saca archivos al Mac: los llevas tú, por
ejemplo con Teams.

- **De la PC al Mac.** Pídele a Claude, en la terminal del puente, «hazme un PDF
  con esto y déjamelo». Al dejarlo te llega un aviso al teléfono y, si
  tienes el puente abierto, otro ahí con «Ver». En *Archivos → De Claude* pulsas *Descargar*;
  de ahí lo mandas por Teams y lo abres en el Mac.
- **Del Mac a la PC.** Mándalo por Teams, bájalo en el teléfono y, en *Archivos →
  Para Claude*, pulsa *Subir un archivo*. Dile a Claude «ya lo subí, recógelo»:
  él no se entera solo.

Son los mismos que ves en el **Intercambio** del hub, en *Puente KVM*: ahí también
puedes bajarlos, subir uno eligiendo **«Puente KVM · para Claude»** y borrarlos, que
desde el puente no se puede. Desde fuera de casa no hace falta tener abierta la
terminal para ver, bajar o subir. Si *Archivos* dice que falta reiniciar el puente,
abre primero la terminal desde fuera en el hub y pulsa «Reiniciar el puente».

Hasta 64 MB por archivo. El aviso no dice cómo se llama ni lo que lleva; lo manda
el secretario, así que hace falta tenerlo en marcha y los avisos puestos en ese
teléfono. **Es el único aviso del puente que viene encendido**: se apaga en
Puente KVM → «Avisos al teléfono» → «Claude te dejó un archivo». Llegue o no,
Claude te lo dice también en el chat.

Claude sólo puede dejarte lo que tenga en su carpeta de trabajo, y sólo lo que le
pidas. Las reuniones no salen por aquí.

## Usarlo entero desde el teléfono u otro aparato

El mismo puente que en la PC, desde un teléfono, una tablet u otra PC: usar el
Mac, dar el control a Claude, aprobar cambios y hablar con él en su terminal.
Por tu red privada y sólo desde un aparato dado de alta en Acceso.

### Prepararlo, una vez, en la PC

1. **Que el aparato ya entre al hub.** Si no, pantalla [Acceso](/acceso):
   preparar la red privada y «Generar el QR»
   ([`10-mas-pantallas.md`](10-mas-pantallas.md)).
2. **Publicar su puerto para otros aparatos.** En el hub, Puente KVM → «Usarlo
   desde el teléfono u otro aparato» → «Preparar con Claude», y Enter en la
   ventana que se abre. Te pide permiso para cada orden. **Si ya usabas «Ver el
   Mac» desde el teléfono, esto ya está hecho**: es el mismo puerto.
3. **Encenderlo.** En la web del puente, Ajustes → **«Usar el puente completo
   desde fuera»** → Encender. Viene apagado, es aparte de «Ver el Mac desde el
   teléfono», y se queda como lo dejes, también si el puente se reinicia o se
   actualiza. Si ya estás fuera, se enciende en «Ver el Mac», con la terminal
   desde fuera abierta.

### Entrar

1. En el aparato, con Tailscale conectado, abre el hub → **Puente KVM**.
2. **«Abrir el puente».** Se abre en su pestaña. Usar el Mac ya funciona.
3. **Para el Claude del puente, abre además la terminal:** en esa misma pantalla
   del hub, «Abrir la terminal desde fuera». Es la misma que la de Acceso, vale
   también para las terminales del hub y **se cierra sola cada vez que se
   reinicia el hub**: es un toque, y se puede dar desde el teléfono.

### Con el dedo

En un teléfono hay dos pestañas, **«Mac»** y **«Claude»**. En «Mac», pulsa
«Usar el Mac desde aquí» y:

| Gesto | Qué hace en el Mac |
|---|---|
| Tocar | Clic |
| Dos toques | Doble clic |
| Mantener y soltar | Clic derecho |
| Arrastrar | Arrastrar con el botón pulsado (seleccionar, mover). Con la imagen ampliada, recorrerla |
| Mantener y arrastrar | Arrastrar siempre, también con la imagen ampliada |
| Dos dedos | Desplazar |
| Pellizcar | Ampliar la imagen; al Mac no le llega |

- **«Teclado»** abre el del teléfono, y debajo salen las teclas que no tiene:
  Esc, Tab, flechas, ⌘C, ⌘V… **«Puntero»** hace que el dedo mueva la flecha,
  para acertar en botones pequeños. **«Gestos»** recuerda esta lista.
- En «Claude», escribe en el cuadro de abajo y «Enviar»; debajo tienes Esc,
  Enter, Tab, Ctrl+C y flechas. Si Claude te está preguntando algo (un permiso),
  tu mensaje no sale hasta que le contestes, con las flechas y Enter o con el
  número: así un mensaje no acepta nada por ti.
- El teclado del teléfono puede recordar lo que escribes. Para una contraseña,
  cópiala de tu gestor y usa «Pegar texto».
- Con teclado y ratón (otra PC, o una tablet que los tenga) se usa como en casa.
- El Mac lo usa un aparato a la vez: el último que pulsa «Usar el Mac desde
  aquí» se lo quita al otro, y se dice.

### Si algo se cierra

- **«Sin conexión: lo que toques no llega al Mac».** Espera a que se quite. Lo
  que toques mientras tanto se descarta, no se guarda para después.
- **«No sé si llegó»** al enviarle algo a Claude: tu texto sigue en el cuadro.
  Mira arriba si ya lo tiene antes de reenviarlo.
- **«Claude» dice que la terminal está cerrada:** se reinició el hub, o la
  cerraste en Acceso. En el hub, Puente KVM → «Abrir la terminal desde fuera», y
  vuelve al puente. La conversación sigue donde estaba.
- **Se cortó al bloquear el teléfono, cambiar de app o quedarte sin
  cobertura:** vuelve a la pestaña y recárgala si no engancha sola. Lo que
  Claude estuviera haciendo sigue en la PC, y si tenías una tecla o el botón
  pulsados se sueltan solos en un par de segundos.
- **«Caído» en la pantalla del hub:** el puente se vuelve a levantar solo en
  unos segundos (si está puesto como servicio). «Volver a mirar».
- **«Su puerto para otros aparatos no…»:** en la PC lo tiene otro programa. En
  cuanto lo suelte, el puente lo abre solo; si no, se arregla allí, con
  «Preparar con Claude».
- **«No está dado de alta»:** lo quitaron en Acceso, o borraste los datos del
  navegador. Hace falta otro QR, y desde fuera sólo lo genera un aparato que ya
  entre.
- **El hub tampoco abre:** mira que Tailscale esté conectado en el teléfono. Si
  lo está, la PC está apagada, suspendida o sin internet, y eso desde fuera no
  se arregla.

### Antes de un viaje

- **La PC, encendida y sin suspenderse**: ni sola, ni al cerrar la tapa si es un
  portátil. Mejor enchufada.
- **El JetKVM, conectado** a la corriente, a la red y al Mac. Que el Mac se
  duerma no importa: «Despertar el Mac». Uno apagado no se enciende así.
- **Pruébalo con los datos del móvil**, sin el wifi de casa: abrir el hub, abrir
  el puente, un clic, escribir algo y hablar con Claude. Es la única prueba que
  se parece a estar fuera.
- **El teléfono, con bloqueo de pantalla.** Quien lo tenga desbloqueado tiene
  el Mac y, con la terminal abierta, tu PC.
- **Da de alta también un segundo aparato** si llevas dos: es la forma de
  quitar el primero si se pierde.
- **Si se pierde uno:** en el hub, [Acceso](/acceso) → «Quitar», desde cualquier
  otro aparato. Deja de entrar, y lo que tuviera abierto se corta en segundos.

## Si algo no va

- **«Caído · no hay nada escuchando en su puerto»:** no está arrancado, o el
  puente y el hub miran puertos distintos (si cambiaste `PUENTE_PUERTO`, tiene
  que valer lo mismo para los dos). Con systemd, `journalctl --user -u
  puente-kvm` dice por qué no arranca.
- **«Contesta, pero con un error (HTTP …)»:** en ese puerto contesta algo que
  no es el puente. Mira qué lo ocupa, o mueve el puente a otro con
  `PUENTE_PUERTO` (para los dos).
- **No llega al aparato:** en la PC, `/puente` dice por qué (desde fuera sólo
  que no está conectado). `uv run --frozen puente-kvm diagnostico` deja un
  informe sin secretos ni contenido del trabajo, para mandarlo; no entra en
  el JetKVM.
- **Avisar a quien mantiene el puente:** en `/puente` del hub, «Avisar de un
  fallo del puente» abre «Contar un fallo o una idea» ya marcado como del
  puente, con la versión del hub y lo justo del equipo. El diagnóstico del
  puente se copia en la pantalla del puente, Ajustes → «Copiar diagnóstico»
  (sin la contraseña, lo tecleado ni las direcciones de tu red); si lo pegas,
  léelo antes: lo que se envía a GitHub es público
  ([`06-problemas.md`](06-problemas.md), «Contárselo a quien mantiene el hub»).

## Variables

Ninguna hace falta.

| Variable | Por omisión | Para qué |
|---|---|---|
| `PUENTE_KVM` | `componentes/puente-kvm` del clon | Dónde lo busca el hub |
| `PUENTE_PUERTO` | `8794` | Su puerto; el mismo para el puente y para el hub |
| `PUENTE_TRABAJO` | la carpeta del código | Dónde trabaja Claude; ponla fuera del clon |
| `PUENTE_HOME` | `~/.local/share/puente-kvm` | Sus lecturas, cambios, bitácora y reuniones grabadas; si la cambias, la misma para el puente y para el hub, que lee ahí las reuniones |
