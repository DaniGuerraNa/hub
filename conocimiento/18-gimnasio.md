# Gimnasio

Una app para **el teléfono** que registra tus series en el gimnasio y lo que
comes, también **sin cobertura**, y sigue el **plan de alimentación de tu
nutriólogo**. Es un programa aparte, del kit público `registro-gym`, y es
**experimental**: aún se está probando.

Es un programa aparte: su servicio (la unidad de usuario `registro-gym`) no es
del hub, y el hub no lo instala, no lo arranca ni lo reinicia por su cuenta. El
hub sólo enseña cómo está y te lleva a ella. **Lo que registras vive en la
app** (en `~/.local/share/registro-gym/`), nunca en el hub: ni el hub ni el
secretario lo leen.

🔴 **Su web de esta máquina (el puerto 8790) no se publica ni se reenvía**,
tampoco con `tailscale serve`: no pregunta por el aparato. Escucha sólo en
`127.0.0.1`. Para el teléfono tiene **un segundo puerto** (el 8443), también
sólo en `127.0.0.1`, que sí se publica en tu red privada y por el que sólo
entra un aparato dado de alta en el hub. El hub no hace de intermediario: ni
la reenvía ni la mete en su página.

## Viene apagada

Es una herramienta opcional. Apagada, no sale en ningún menú. Se enciende en
**Ajustes → Guía**, «Herramientas opcionales» (lleva la marca
«Experimental»), y vale para todos los aparatos de esta instalación. Encendida,
sale en el menú (Agentes; en la interfaz nueva, Herramientas) y su pantalla es
[`/gimnasio`](/gimnasio).

## La pantalla

- **Cómo está:** si contesta, con qué versión, y si tiene Claude Code para
  estimar calorías y leer el plan. Para volver a mirar, «Volver a mirar».
- **«Abrir la app»**, en una pestaña aparte. En la PC donde corre, por su
  dirección de esa máquina; desde el teléfono, por su segundo puerto publicado
  en tu red privada.
- **«Abrirlo desde otro aparato»**: «Preparar con Claude» que lo publica en tu
  red privada, una vez.
- **Si hay una versión nueva** (se mira como mucho una vez por hora), lo dice y
  ofrece ponerla al día con «Preparar con Claude». Lo que registraste no se
  toca.
- **Si no contesta**, por qué y sus pasos para instalarla y arrancarla, con
  «Preparar con Claude».

Todos los «Preparar con Claude» salen en la PC donde corre el hub y, desde
otro aparato, sólo con la **terminal remota abierta** (pantalla Acceso).

## Instalarla

1. Abre `/gimnasio` en la PC donde corre el hub y pulsa **«Preparar con
   Claude»**. Se abre una ventana en Trabajo con Claude y el encargo escrito;
   pulsa Enter en ella.
2. Claude trae el kit del catálogo, lo instala como servicio (o en una ventana
   propia, si no hay systemd) y comprueba que contesta.
3. Vuelve a la pantalla y pulsa «Volver a mirar»: sale «En marcha» y «Abrir la
   app».

## En el teléfono

1. El teléfono tiene que estar **dado de alta en el hub** (pantalla Acceso,
   «Generar el QR»), y el hub publicado en tu red privada.
2. Una vez, en la PC: en `/gimnasio`, «Abrirlo desde otro aparato» →
   **«Preparar con Claude»**. Claude publica **sólo** el puerto para otros
   aparatos (el 8443, salvo que se instalara en otro), nunca el 8790 y nunca
   hacia internet. Te pide permiso para cada orden, siempre.
3. En el teléfono, abre el hub, pantalla Gimnasio, **«Abrir la app»**, en el
   **mismo navegador** con el que diste de alta el teléfono: el alta es una
   cookie de ese navegador. Instálala desde allí («Añadir a pantalla de
   inicio» en iPhone; «Instalar app» en Android).

**iPhone, sin medir.** En un iPhone, la app instalada en la pantalla de
inicio puede no compartir la cookie del alta con Safari, y entonces se queda
en «no está dado de alta» (un 403) aunque el teléfono sí lo esté. No se ha
probado en un iPhone. Si te pasa: ábrela en Safari, o bórrala de la pantalla
de inicio y vuelve a instalarla desde Safari después de dar de alta el
teléfono. En Android con Chrome la cookie es la misma.

Por ese puerto la app le pregunta al hub en cada visita si el aparato está dado
de alta (y lo recuerda unos segundos), así que quitar un aparato en Acceso le
cierra también la app. Si el hub no contesta, no se entra: la app lo dice, y lo
que registres se queda en el teléfono hasta que vuelva.

## Claude en la app

Estimar las calorías de una comida (por texto o foto), leer fotos de tus
máquinas y **leer el plan de tu nutriólogo** usan **tu cuenta de Claude** en la
máquina del hub, sin herramientas: no ejecuta nada ni lee archivos. Sin Claude
Code la app registra igual, pero no estima ni lee el plan, y la pantalla del
hub lo dice. 🔴 La app nunca genera ni cambia un plan: lo transcribe para que
lo revises. En «¿Qué como ahora?» lo que se marca es siempre una opción de tu
plan de ese día (la app lo comprueba); la explicación que lo acompaña la
escribe Claude: se le pide que sólo hable de esas opciones, pero ese texto no
se puede comprobar igual.

El original que subes es un dato de salud: si lo lees y no lo guardas, se
borra; al borrar un plan, se borra también su original.

## Colores

Sigue los colores que elegiste en el hub (los lee de su carpeta de datos). En
Ajustes de la app se elige, por teléfono, otro juego del hub o «Claro».

## Los puertos

Escucha en el **8790** en esa máquina y, para otros aparatos, en el **8443**.
Si el 8790 lo usa otra cosa, arranca el hub con `REGISTRO_GYM_PUERTO`
apuntando a otro; «Preparar con Claude» la instala en el que mira el hub. El
de otros aparatos lo dice la propia app: el hub lo lee de ella.
