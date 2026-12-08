# Laboratorio de arquitecturas

Un simulador para **practicar arquitecturas serverless**, misión a misión, con
un profesor que te explica cada una. Es un programa aparte, del kit
`lab-arquitecturas`, y es **experimental**: aún se está probando.

Su código **no es público**: está en un repositorio privado, y sólo puede
instalarlo quien recibió una invitación a ese repositorio. El hub no trae ni
el código ni la dirección: cada instalación la apunta la primera vez que lo
prepara.

Es un programa aparte: su servicio (la unidad de usuario `lab-arquitecturas`)
no es del hub, y el hub no lo instala, no lo arranca ni lo reinicia por su
cuenta. El hub sólo enseña cómo está y te lleva a él.

🔴 **Su web de esta máquina (el puerto 8799) no se publica ni se reenvía**,
tampoco con `tailscale serve`: dentro puede lanzar Claude Code. Escucha sólo en
`127.0.0.1` y así se queda. Para abrirlo desde otro aparato tiene **un segundo
puerto**, también sólo en `127.0.0.1`, que sí se puede publicar en tu red
privada y por el que sólo entra un aparato dado de alta en el hub (ver «Desde
otro aparato»). El hub no hace de intermediario: ni lo reenvía ni lo mete en
su página.

## Viene apagado

Es una herramienta opcional. Apagada, no sale en ningún menú ni en ninguna
búsqueda. Se enciende en **Ajustes → Guía**, «Herramientas opcionales» (lleva
la marca «Experimental»), y vale para todos los aparatos de esta instalación.
Encendida, sale en el menú (Agentes; en la interfaz nueva, Herramientas) y su
pantalla es [`/arquitecturas`](/arquitecturas).

## La pantalla

- **Cómo está:** si contesta, con qué versión, y si su profesor tiene Claude
  Code. Para volver a mirar, «Volver a mirar».
- **«Abrir el laboratorio»**, en una pestaña aparte. En la PC donde corre, por
  su dirección de esa máquina; desde otro aparato, por su segundo puerto
  publicado en tu red privada (ver «Desde otro aparato»). Las misiones y el
  profesor están allí, no en el hub.
- **«Abrirlo desde otro aparato»**: «Preparar con Claude» que lo publica en tu
  red privada, una vez.
- **Si hay una versión nueva** en su repositorio (se mira como mucho una vez
  por hora), lo dice y ofrece ponerlo al día con «Preparar con Claude».
- **Si no contesta**, por qué y sus pasos para instalarlo y arrancarlo, con
  «Preparar con Claude».

Todos los «Preparar con Claude» salen en la PC donde corre el hub y, desde
otro aparato, sólo con la **terminal remota abierta** (pantalla Acceso): la
ventana se abre en la máquina del hub y se lanza con Enter desde la terminal
web, así que quien no tiene la terminal no puede lanzarla. Sin ella, la
pantalla te dice dónde abrirla.

## Instalarlo la primera vez

1. Acepta la **invitación al repositorio** que te llegó (por correo o en
   GitHub).
2. Abre `/arquitecturas` (en la PC donde corre el hub o, si el hub está en un
   servidor, desde tu PC con la terminal remota abierta) y pulsa **«Preparar
   con Claude»**. Se abre una ventana en Trabajo con Claude y el encargo
   escrito; pulsa Enter en ella.
3. Claude te pide **la dirección del repositorio** que te dieron. Pégala.
4. Comprueba que tu cuenta tiene acceso. Si no, te explica qué hacer: aceptar
   la invitación, o que git use tu cuenta de GitHub (`gh auth login`) o tu
   llave SSH. **Nunca te pide una contraseña ni un token**, y el hub no guarda
   ninguno: usa el acceso que ya tiene tu git.
5. Apunta la dirección en el catálogo propio de esta instalación
   (`~/.local/share/hub/kits.yml`, o el de tu `HUB_HOME`), trae la última
   versión, la instala como servicio (o en una ventana propia, si no hay
   systemd) y comprueba que contesta.
6. Vuelve a la pantalla y pulsa «Volver a mirar»: sale «En marcha» y «Abrir el
   laboratorio».

## Desde otro aparato

Para cuando el hub está en un servidor (o en otra PC) y lo usas desde la tuya
por la red privada de Tailscale, con el aparato dado de alta en Acceso.

1. Hace falta la versión **0.2** del laboratorio o más nueva: si la pantalla
   dice que esta versión sólo se abre en la PC donde corre, ponlo al día.
2. Una vez: en `/arquitecturas`, «Abrirlo desde otro aparato» → **«Preparar
   con Claude»**. Claude publica en tu red privada **sólo** el puerto de otros
   aparatos (el 8800, salvo que se instalara en otro), nunca el 8799 y nunca
   hacia internet. Te pide permiso para cada orden, siempre, porque cambia lo
   que la máquina deja ver a la red. El hub ya tiene que estar publicado (si
   no, Claude te manda antes a Acceso).
3. Desde tu PC, en `/arquitecturas`, **«Abrir el laboratorio»**. Se abre con el
   mismo nombre por el que entras al hub.

Por ese puerto sólo entra un aparato dado de alta en el hub: el laboratorio se
lo pregunta al hub en cada visita (y lo recuerda unos segundos), así que quitar
un aparato en Acceso le cierra también el laboratorio. Si el hub no contesta,
no se entra. Lo que no cubre: el profesor usa la cuenta de Claude de la
máquina del hub, también cuando pregunta un aparato de fuera.

## El profesor

Explica cada misión con **tu cuenta de Claude**, como el resto del hub. Si en
esa máquina no está Claude Code, el laboratorio funciona igual, sólo con sus
guías escritas, y la pantalla del hub lo dice. No tiene herramientas: no
ejecuta nada ni lee archivos, sólo contesta con lo que le pasa la misión.

## Los puertos

Escucha en el **8799** en esa máquina y, para otros aparatos, en el **8800**.
Si el 8799 lo usa otra cosa, arranca el hub con `ARQUITECTURAS_PUERTO`
apuntando a otro; «Preparar con Claude» lo instala en el que mira el hub. El
de otros aparatos lo dice el propio laboratorio: el hub lo lee de él.
