# Estudio

Para quien ayuda a alguien que **no programa** a hacer su propia aplicación.
El estudio es una web aparte, del kit `estudio`, donde esa persona habla con
Claude Code y revisa lo que va saliendo: maquetas que se pueden pulsar,
capturas en teléfono y escritorio, y lo que le toca decidir en cada vuelta.

Es un programa aparte: su servicio (la unidad de usuario `estudio`) no es del
hub, y el hub no lo instala, no lo arranca ni lo reinicia. El hub sólo enseña
cómo está y te lleva a él.

🔴 **Su web no se publica ni se reenvía**, tampoco con `tailscale serve`:
dentro hay un Claude Code. Escucha sólo en `127.0.0.1` y así se queda.

## Viene apagado

Es una herramienta opcional. Apagada, no sale en ningún menú ni en ninguna
búsqueda, y el hub se ve como si no existiera. Se enciende en **Ajustes →
Guía**, «Herramientas opcionales», y vale para todos los aparatos de esta
instalación. Encendida, sale en el menú (Agentes; en la interfaz nueva,
Herramientas) y su pantalla es [`/estudio`](/estudio).

## La pantalla

- **Cómo está:** si contesta y con qué versión. Para volver a mirar, «Volver
  a mirar».
- **Sus proyectos:** el nombre de cada uno, en qué momento está, cuántas cosas
  **te espera** (lo que la persona tiene que elegir, aprobar o comentar) y si
  **Claude está trabajando** en él.
- **«Abrir el estudio»** y **«Abrir»** en cada proyecto, en una pestaña aparte
  y **sólo desde la PC donde corre**. Desde el teléfono u otro aparato ves
  cómo está y sus proyectos, sin los botones ni las direcciones.
- **Si no contesta**, por qué (nada escuchando, no contestó a tiempo…) y sus
  pasos para instalarlo y arrancarlo, con «Preparar con Claude». Desde otro
  aparato (por ejemplo, con el hub en un servidor), ese botón sale sólo con la
  **terminal remota abierta** (pantalla Acceso): la ventana se abre en la
  máquina del hub y se lanza con Enter desde la terminal web. Abrir el estudio
  desde otro aparato, en cambio, no se puede.

**Hablarle con la voz.** En el chat del estudio, junto a la caja, hay dos
botones pequeños, como en el del secretario: el **micrófono** (hablas, lo
vuelves a pulsar y lo dicho aparece en la caja para que lo revises) y el
**modo voz** (hablas sin tocar nada: cuando te callas se lo manda a Claude,
te lee su respuesta con la voz de tu computadora y vuelve a escucharte;
«Pausar» y ✕ para salir). También puedes mandarle **audios** con 📎,
pegándolos o soltándolos: una nota de voz de WhatsApp, un mp3 o un m4a de
hasta 25 MB. Claude no oye: el audio lo pasa a texto el dictado del hub, en
tu máquina y sin sacarlo de ella, y le llega ese texto; en el chat puedes
volver a oírlo y ver «Lo que entendí». Hace falta el hub con el modelo del
dictado descargado (el menú junto al micrófono, en Trabajo); si falta, el
estudio te dice dónde bajarlo.

**Mandarle archivos.** Con 📎, pegándolos o soltándolos en el chat, además de
imágenes y audios, **cualquier archivo**: un .md, un .json, un PDF, una hoja
de cálculo, un .zip o un vídeo. Claude los abre con su nombre; un .zip lo
descomprime el estudio al lado (no dentro de tu app) para que Claude lo lea, y
de un vídeo, que Claude no puede ver, le llega lo que se oye pasado a texto
(hasta 25 MB). En el chat salen con su nombre y se pueden volver a bajar;
nunca se abren dentro del estudio. **Desde 100 MB te pregunta antes** de
adjuntarlo, porque subirlo tarda y ocupa disco; el máximo es 2 GB.

Contestar, aprobar y comentar se hace **en el estudio**, no desde el hub. El
hub no le manda nada: le pregunta cómo está y qué proyectos tiene, y de lo que
contesta sólo enseña eso. Ni rutas ni lo que se habla con Claude.

## Instalarlo y arrancarlo

No hay que escribir ningún comando. Con el estudio sin contestar, `/estudio`
enseña tres pasos, cada uno hecho o por hacer:

1. **El kit «estudio» está en esta máquina.** Viene del catálogo de kits
   (Inventario → Kits).
2. **Hay systemd de usuario, para que arranque solo.** Es opcional: sin él,
   el estudio corre en una ventana propia y, al reiniciar la máquina, hay que
   volver a arrancarlo.
3. **Contesta en esta máquina.**

Lo que falte lo hace **«Preparar con Claude»**, desde la PC donde corre (o
desde otro aparato con la terminal remota abierta): abre
una ventana en Trabajo con Claude y el encargo escrito —traer el kit del
catálogo, leer su instalador, instalarlo como servicio de usuario (o sin
servicio, si no hay systemd), arrancarlo y comprobar que contesta— y la
lanzas tú con Enter. Esa sesión te pide permiso para cada orden o trabaja sin
pedirlo, como elijas junto al botón (ver «Ventanas de Claude» en
`10-mas-pantallas.md`); si falta algo
del sistema (Python 3.10 o más, git, Claude Code), te dice qué es y espera a
que lo instales tú. Si ya estaba instalado y no contesta, la misma ventana lo
arranca y te dice por qué no contestaba. Al terminar, «Volver a mirar».

El hub no ejecuta el instalador ni toca el servicio por su cuenta: lo hace esa
sesión, contigo delante.

**Que te guíe el secretario.** «Guíame», junto a «Preparar con Claude», le
pregunta al secretario, que te lleva un paso cada vez con lo mismo que dice
aquí (la Guía de esta pantalla): pulsar el botón, dar Enter en la ventana que
se abre, contestar lo que Claude te pregunte y, al final, «Volver a mirar»
hasta ver «En marcha» y «Abrir el estudio».

**Otro puerto.** El hub lo busca en el 8795, o en el que diga `ESTUDIO_PUERTO`
en su entorno; «Preparar con Claude» lo instala en ese mismo.

## Publicar en tu servidor

Se hace **dentro del chat del proyecto, en el estudio**, no en esta pantalla.
Le dices a Claude «quiero publicarla» o pulsas **«🚀 Publicar»** en el bloque
«Publicar» de la derecha, y te va guiando ahí mismo:

1. **¿Ya tienes un servidor?** Si no, Claude te explica qué contratar: un VPS
   con Ubuntu 24.04 (también sirven 22.04 y Debian 12), de 1 a 2 GB, cerca de
   quien la va a usar, al que se entra como root.
2. **«Agregar mi servidor».** En la tarjeta del chat escribes un nombre y su
   dirección (la IP que te dio el proveedor). El estudio crea una llave sólo
   para ese servidor, y eliges cómo dársela:
   - **«Lo hago yo»**: te la enseña con **«Copiar»** y la pegas en «SSH
     keys» del panel de tu proveedor, o la línea que te da en su consola de
     root.
   - **«Hazlo tú»**: pegas la contraseña de root que te dio el proveedor en
     un campo de la tarjeta. Se usa una sola vez para dejar la llave, no se
     guarda en ningún sitio y Claude no la ve. Después te ofrece cerrar la
     entrada con contraseña.
3. **«Ya la pegué».** Comprueba que entra; si no, te dice qué revisar. Si
   recreas el servidor y cambia su IP, «Cambiar la dirección» no rehace la
   llave.
4. **«🚀 Publicar en …».** Ése es tu sí. Claude hace los pasos y tú ves cada
   uno en el chat («Conectándome a tu servidor», «Instalando Docker»,
   «Levantando tu app»…) hasta **«✓ Lista en https://…»**. Si la app necesita
   un dato que sólo tienes tú (la llave de un servicio de pagos), te sale un
   campo en el chat: lo pegas y va directo a tu servidor, sin que Claude lo
   vea.

Mientras tu clic tiene abierto el permiso de entrar en el servidor (dos horas
como mucho), el chat lo dice, con **«Cerrar ahora»**. Si el servidor ya
tiene cosas, Claude convive con ellas: no reinstala nada ni toca lo que no es
de esta app. **«Quitar del servidor»** es otro clic: para la app y la saca
del proxy, sin borrar sus datos.

**Lo que ya contestaste no se vuelve a preguntar** (el dominio, dónde van
las copias, dónde vive el código), aunque fuera en una versión anterior.
Claude sólo te pregunta, con una opción recomendada, lo que cuesta dinero o
pide una cuenta tuya. Si tienes dominio, te da el registro exacto que hay que
poner en su panel y te dice cuándo ya apunta. Si tu proyecto ya tiene GitHub,
publicar guarda también allí el código.

### Las copias de seguridad

Cada noche tu servidor guarda una copia de la base de tu app y de sus
archivos, y se quedan las 14 últimas. Fuera del servidor, eliges en una
tarjeta del chat:

- **En tu Google Drive** (la recomendada): pulsas **«Conectar mi Google
  Drive»** y das el permiso en tu navegador. Sólo ve la carpeta «Estudio» que
  crea. El permiso se queda en tu servidor: ni en tu computadora ni en el
  chat.
- **En tu computadora**: el estudio se trae la última cada día que está
  abierto, a su carpeta de copias, fuera del proyecto (ni Claude ni git las
  tocan).

Si llevan dos días sin hacerse, el bloque «Publicar» y el chat te lo dicen.
Para volver a una copia, pídeselo a Claude: te pide tu sí en una tarjeta y,
antes de ponerla, guarda lo que hay ahora.

Lo que **no** se guarda en ningún proyecto: la IP del servidor (salvo dentro
de la dirección de prueba, si publicas sin dominio: es la dirección de tu
app), su llave ni los valores del `.env` de la app. La dirección y la llave viven en el `~/.ssh`
de esta máquina; el `.env`, en el servidor, sin que nadie lo lea. El hub no
interviene: publicar funciona igual sin él.

## Si algo no va

- **«No hay nada escuchando en su puerto»:** no está en marcha, o escucha en
  otro puerto. «Preparar con Claude» lo arranca y mira por qué.
- **«No contestó a tiempo»:** está arrancando o atascado. Vuelve a mirar en
  unos segundos; si sigue, «Preparar con Claude».
- **«No se pudo saber qué proyectos tiene»:** el estudio contesta pero su
  lista no; el motivo va al lado.
- **No ves «Abrir»:** estás mirando desde otro aparato. Se abre en la PC donde
  corre.
- **No ves «Publicar» en el estudio:** tu estudio es anterior a la 0.10.
  «Preparar con Claude» lo pone al día.
- **«Todavía no entra»** al comprobar: la llave aún no está pegada en el
  panel del proveedor, o el servidor sigue arrancando. Pégala y vuelve a
  comprobar en un minuto.

## Al desinstalar el hub

`desinstalar.sh` no para ni quita la unidad `estudio`: es de su kit, y
quitarla lo dice el README del kit. Hazlo **antes** si vas a usar `--datos`:
el kit vive en la carpeta de kits del hub, dentro de sus datos, y con ella se
iría también lo que la unidad arranca.
