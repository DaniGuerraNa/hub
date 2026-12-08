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

🔴 **Su web no se publica ni se reenvía**, tampoco con `tailscale serve`:
dentro puede lanzar Claude Code. Escucha sólo en `127.0.0.1` y así se queda.

## Viene apagado

Es una herramienta opcional. Apagada, no sale en ningún menú ni en ninguna
búsqueda. Se enciende en **Ajustes → Guía**, «Herramientas opcionales» (lleva
la marca «Experimental»), y vale para todos los aparatos de esta instalación.
Encendida, sale en el menú (Agentes; en la interfaz nueva, Herramientas) y su
pantalla es [`/arquitecturas`](/arquitecturas).

## La pantalla

- **Cómo está:** si contesta, con qué versión, y si su profesor tiene Claude
  Code. Para volver a mirar, «Volver a mirar».
- **«Abrir el laboratorio»**, en una pestaña aparte y **sólo desde la PC
  donde corre**. Desde el teléfono u otro aparato ves cómo está, sin el botón
  ni la dirección. Las misiones y el profesor están allí, no en el hub.
- **Si hay una versión nueva** en su repositorio (se mira como mucho una vez
  por hora), lo dice y ofrece ponerlo al día con «Preparar con Claude».
- **Si no contesta**, por qué y sus pasos para instalarlo y arrancarlo, con
  «Preparar con Claude».

## Instalarlo la primera vez

1. Acepta la **invitación al repositorio** que te llegó (por correo o en
   GitHub).
2. En la PC donde corre el hub, abre `/arquitecturas` y pulsa **«Preparar con
   Claude»**. Se abre una ventana en Trabajo con Claude y el encargo escrito;
   pulsa Enter en ella.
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

## El profesor

Explica cada misión con **tu cuenta de Claude**, como el resto del hub. Si en
esa máquina no está Claude Code, el laboratorio funciona igual, sólo con sus
guías escritas, y la pantalla del hub lo dice.

## El puerto

Escucha en el **8799**. Si ese puerto lo usa otra cosa, arranca el hub con
`ARQUITECTURAS_PUERTO` apuntando a otro; «Preparar con Claude» lo instala en
el que mira el hub.
