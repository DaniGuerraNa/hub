# Navegante y Reuniones

Dos pantallas que hacen algo fuera del hub: **Navegante** maneja un navegador
de verdad, y **Reuniones** graba una reunión de otro monitor y la procesa. Lo
que hace el trabajo viene con el hub, en la carpeta `componentes/` del clon,
pero hay que prepararlo una vez.

Mientras no está preparado, cada pantalla enseña sus pasos: qué falta, por qué
y cómo se consigue, medido en tu máquina. Lo mismo, desde el asistente:

```bash
hub componentes                 # qué falta en cada uno
hub preparar navegante          # o reuniones
```

## «Preparar con Claude»

El botón (y `hub preparar`) abre en `/trabajo` una ventana en la carpeta del
componente con `claude` y el encargo de prepararlo **escrito y sin lanzar**.
Pulsa Enter ahí. Junto al botón eliges si esa sesión te pide permiso antes de
cada orden o trabaja sin pedirlo (ver «Ventanas de Claude» en
`10-mas-pantallas.md`); `hub preparar` siempre lo pide. Lo que necesite `sudo`
(Node, ffmpeg, Xvfb) te lo dice para que lo instales tú.

Se prepara con `uv sync --frozen` y `npm ci`, que no reescriben los archivos de
bloqueo. Importa: `componentes/` está dentro del clon, y un archivo cambiado ahí
haría que `actualizar.sh` se parase la próxima vez.

**«Guíame»** abre el chat del asistente con la pregunta hecha, si lo que quieres
es que te lo explique.

## Navegante

Un Chrome con perfil propio que maneja Claude, y un **guardián** que pausa cada
petición que modifica algo hasta que tú la permites en la pantalla. Se le enseña
un flujo haciéndolo una vez, y lo repite.

Lo que necesita, en `componentes/navegador-lab`:

| Paso | A mano |
|---|---|
| Su entorno | `uv sync --frozen && npm ci` |
| Un Chrome o Chromium | Si no tienes uno en el PATH: `npx playwright install chromium` |
| Xvfb *(opcional)* | `sudo apt install xvfb`. Sin él el navegador va sin ventana, y algunos sitios lo bloquean |

Preparado, la pantalla enseña los mandos: encender, vigilar con una política,
la vista en vivo, grabar y correr flujos. Cómo se usa paso a paso está en
`componentes/navegador-lab/README.md`, y Claude lo sabe por su skill
`navegador` si abres `claude` en esa carpeta.

Sus datos —el perfil de Chrome con tus cookies, las preguntas del guardián, las
corridas— viven en `~/.local/share/navegador-lab/`, fuera del clon. **No se
respaldan.**

## Reuniones

Graba la pantalla, el audio **sólo de la aplicación** de la reunión y tu micro
aparte. Luego lo procesa en esta máquina: transcripción con Whisper, y un
resumen con tareas y decisiones. Al resumen sólo va el texto de la
transcripción, nunca el audio.

Son dos piezas:

1. **El procesado, en WSL** (`componentes/reuniones`): `uv sync --frozen`. Con
   una GPU NVIDIA transcribe mucho más rápido; sin ella va en la CPU. `ffmpeg`
   hace falta para comprimir las grabaciones (`sudo apt install ffmpeg`).
2. **El agente, en Windows.** Es el único que ve tu escritorio y el audio de las
   aplicaciones. No abre ningún puerto: llama al hub cada segundo.

Para el agente, la pantalla va en orden:

1. **Dónde va en Windows.** Una carpeta, por ejemplo `C:\reuniones\agente`.
   Las grabaciones irán a la de al lado (`C:\reuniones\grabaciones`), y el hub
   las lee desde WSL (`/mnt/c/reuniones/grabaciones`).
2. **Copiar el agente.** El hub deja ahí sus archivos, con el puerto de tu hub
   ya puesto.
3. **Instalarlo.** Hace falta [uv para Windows](https://docs.astral.sh/uv/)
   (en PowerShell: `powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`).
   Después, doble clic en `instalar.cmd` dentro de esa carpeta: prepara su
   entorno, lo deja arrancando al iniciar sesión y lo lanza.
4. **La llave.** «Generar la llave»: el agente demuestra con ella que es él.
   El hub la escribe en la carpeta del agente y guarda sólo su huella.

En unos segundos la pantalla dice «agente conectado» y ya puedes grabar.

**Qué pantalla se graba.** Por omisión, «Donde esté la ventana de la
aplicación»: el agente busca la ventana de la llamada (la de la reunión, no la
principal de Teams), graba el monitor donde está y, si la mueves, la sigue. Si
no la encuentra (minimizada, por ejemplo), graba el monitor de la última vez y
lo dice, mientras graba y en la página de la reunión. También puedes elegir un
monitor fijo. Necesita el agente 0.3.0 o posterior; con uno anterior, la opción
sale apagada hasta que lo actualices.

Si usas el secretario, lo que saca de cada reunión («te lo mando mañana») queda
entre tus compromisos. En la página de una reunión vieja salen los que siguen
abiertos, y se cierran de una vez: «Darlos por hechos» o «Descartarlos», con
confirmación. Sólo los de esa reunión.

**Separar las voces** de los demás (Persona 1, Persona 2…) es opcional y pide
un token de Hugging Face una vez: los pasos están en
`componentes/reuniones/README.md`, «Separar las voces».

🔴 Lo grabado es contenido de tu trabajo y de otras personas. Se queda en tus
máquinas; lo único que sale es el texto: el de la transcripción, para el resumen
de Claude; lo que lee el secretario, si lo usas; y lo que tú le des a una sesión
de Claude o, de una reunión del Mac, al Claude del Puente KVM. Las dos primeras se
apagan en «Cómo se procesan».

### Cómo se procesan

En Reuniones, «Cómo se procesan». De fábrica no hay nada que tocar: Whisper
Large v3, en cuanto termina cada una.

- **Con qué se transcribe.** Large v3 es el que menos se equivoca y pide una GPU
  NVIDIA con unos 6 GB; con menos, Large v3 turbo; sin GPU, Small. La pantalla
  marca el recomendado para tu máquina y dice cuáles hay que descargar, que se hace
  solo la primera vez. El tiempo por hora de reunión se mide con las que ya
  procesaste ahí (las de menos de cinco minutos no cuentan). Donde pone
  «aproximado», la cifra es de otra máquina.
- **Cuándo.** En cuanto terminan, o sólo entre dos horas. Con horario, la máquina
  del hub tiene que estar encendida entonces; «Procesar», en la página de la
  reunión, no espera, y lo que ya empezó no se corta.
- **`ffmpeg`** sólo hace falta para comprimir. Si no está, ahí sale la orden para tu
  Linux.

Vale para las siguientes: las ya transcritas se quedan como están.

**Quién hace el resumen**, y qué sale de tu máquina con cada uno:

| | Qué sale | Qué tienes |
|---|---|---|
| **Claude** (como viene) | El texto de la transcripción, a Anthropic, con tu cuenta de Claude Code | Resumen, tareas, decisiones |
| **Un modelo en esta máquina** | Nada para resumir | Lo mismo, normalmente peor |
| **Nadie** | Nada al procesarla | Transcripción y capturas |

- El local usa [Ollama](https://ollama.com), abierto en la **misma máquina que el
  hub** (con WSL, dentro de WSL) y con un modelo ya descargado. Sólo se ofrecen los
  que corren ahí: los de la nube de Ollama no. Una reunión larga la resume por
  partes. Si falla, lo dice y puedes reintentar; nunca se manda a Claude en su lugar.
- **El secretario es otra puerta.** Trabaja con Claude, así que lo que lee sale a
  Anthropic. Por su cuenta lee las reuniones que resumió Claude, con su
  transcripción; para que no lea ninguna, quita «El secretario puede leerlas». Al
  pasar de Claude a otra opción esa casilla **se quita sola**, y puedes volver a
  marcarla; al volver a Claude no se marca sola. Si la marcas de nuevo, leerá también
  las que resumió Claude mientras estuvo quitada.
- **Las que se quedaron en tu máquina** (resumen local, o sin resumen porque lo
  elegiste) no las lee nunca, tampoco si le preguntas ni con la casilla marcada, ni
  aunque luego las resuma Claude. En la página de cada una hay un botón, «Dejar que la
  lea», y otro para quitar el permiso. Lo que ya leyó se queda en su memoria.
- **Rehacer el resumen** usa lo que tengas elegido en ese momento. Si la reunión se
  había quedado en tu máquina y ahora resume Claude, la página lo dice antes, y ni
  poner nombres ni separar las voces la manda por su cuenta.
- **Si el hub no puede leer lo que elegiste** (un archivo dañado), no procesa ni deja
  leer ninguna hasta que guardes «Cómo se procesan» otra vez: lo grabado espera.
- El audio y las capturas no salen con ninguna opción.

### Grabar en otro Windows

Si la reunión la ves en otra máquina —el hub está en un servidor, o usas un
portátil además de tu PC—, el agente puede vivir allí. Hace falta que las dos
estén en tu red privada y que el hub tenga su nombre en [Acceso](/acceso).

1. En Reuniones, «Grabar en otro Windows»: ponle un nombre («Laptop») y
   **descárgalo**. Es un `.zip` con el agente, la dirección del hub y la llave de
   ese Windows ya puestas.
2. En ese Windows, extráelo **entero** en una carpeta que se quede, como `C:\`, y
   abre `agente\instalar.cmd`. Necesita uv para Windows, como el de siempre.
3. En unos segundos sale conectado, y se graba y se para desde la misma pantalla.

Al parar, la grabación **sube al hub** por partes. Si se corta la red o se apaga
algo, sigue donde iba. El hub comprueba que llegó igual, y entonces aparece en
la lista y se procesa sola, de una en una. Mientras se graba no se sube nada,
para no quitarle red a la llamada.

- **Su copia no se borra sola.** La pantalla dice cuánto ocupa y en qué carpeta:
  bórrala tú cuando quieras. Una hora es más o menos 1 GB.
- **Se graba en uno a la vez.** Con varios, eliges arriba con «Grabar desde», y
  se queda elegido, también para cuando se lo pides al secretario. Sin elegir se
  usa el de este equipo; si no llama, el que esté en una llamada. Si el que graba
  se apaga o se queda sin red, a los veinte segundos deja de contar y puedes
  grabar desde otro: al volver, para la suya y sube lo que tenga.
- **«Quitar»** corta su llave al momento. Lo que tuviera sin subir se queda en
  su disco.
- La llave sólo sirve para grabar y subir: con ella no se entra al hub. Aun así,
  no mandes el `.zip` a nadie y bórralo de Descargas al terminar.
- **Tope:** 8 GB por reunión, y el hub se guarda 5 GB libres. Si no cabe, lo dice
  y lo vuelve a intentar.

Dos cosas más se eligen ahí, y vienen como siempre —las hace el de este equipo—:

- **«Grabar sola al entrar en una llamada»**, en la fila de cada Windows, apagado
  hasta que lo enciendas. Necesita el agente 0.6.0 y el disparador «al entrar en
  una reunión, grabar» del secretario; si falta, la pantalla lo dice. Usa el
  micrófono de tu última grabación allí; si no hay ninguna, no graba tu voz. Para
  sola cuando la reunión deja de verse: el hub le pide la última captura, la lee
  en tu máquina y la borra. Avisa a los demás de que grabas.
- **«Las pantallas que te abre el hub, en»**: en qué Windows se abre lo que el
  secretario te enseña y lo que sólo puedes hacer tú. El navegador de ese Windows
  necesita su alta en [Acceso](/acceso). Los archivos de este equipo sólo se
  abren en este equipo.

Lo que llega se guarda en `REUNIONES_RAIZ` si la pusiste y, si no, en
`~/.local/share/hub/reuniones/grabaciones`. La copia diaria no lleva grabaciones.

### Grabar una reunión del Mac

Si tienes un JetKVM y el **Puente KVM** encendido, una reunión del Mac se
graba con el botón «Estoy en reunión» de la pantalla del puente, no desde
aquí (ni el secretario la empieza). Graba lo que el Mac manda a la salida USB
del JetKVM —en el Mac, Ajustes del Sistema → Sonido → Salida → el dispositivo
USB del JetKVM, no «JetKVM v1»— y su pantalla; **tu voz no**, porque el JetKVM
no tiene micrófono. Para oírla a la vez, un dispositivo de salida múltiple en
«Configuración de Audio MIDI». Hace falta el firmware 0.5.9 o posterior.

Al pararla sale aquí, como «Mac (JetKVM)», y **se procesa sola en unos
minutos**, de una en una y nunca a la vez que otra; si no quieres esperar,
«Procesar» en su página. Con el puente apagado, sus reuniones no se ven aquí.
Más detalle: «Puente KVM», «Grabar una reunión del Mac».

El Claude del puente puede leer una de estas reuniones sólo si se la das tú,
desde la pantalla del puente y con las partes que elijas (transcripción,
resumen, fotos; el audio nunca): «Puente KVM», «Darle una reunión al Claude
del puente».

## Si algo no va

- **Navegante dice que falta el entorno después de prepararlo:** mira la
  ventana de `/trabajo` donde corrió; si `npm ci` falló, suele ser que no hay
  Node (`node --version`).
- **Reuniones: «no se ve … desde aquí»** al copiar el agente: esa unidad de
  Windows no está montada en WSL. Usa una que sí (`ls /mnt`).
- **El agente no conecta:** su log está junto a su carpeta (`C:\reuniones\agente.log`).
  Si dice 401, falta la llave o es una vieja: sácala otra vez.
- **El agente de otro Windows no conecta:** su log está en su carpeta
  (`C:\reuniones-laptop\agente.log`). «El hub rechaza la llave» es que se quitó
  o se descargó otra vez: descárgalo e instálalo de nuevo. «Sin hub o fallo» es
  que no llega: abre la dirección del hub en el navegador de ese Windows.
- **Se reinició el agente a mitad de una reunión:** desde la 0.5.0 sigue grabando
  la misma en otro archivo y la transcripción los une; el rato que estuvo
  apagado no está. Con uno anterior, lo de antes del reinicio se pierde.
- **Una reunión dice «espera turno»:** se procesan de una en una, primero las de
  este equipo. Sale sola cuando acaba la otra; con «Procesar» no espera.
- **Una dice «tarda demasiado»:** lleva más de una hora y diez veces lo que
  dura, así que puede haberse colgado. Las demás ya no la esperan. Ábrela y
  pulsa «Detenerlo»; la grabación no se toca y puedes reintentarla.
- **Actualizar el agente** tras una versión nueva del hub, nunca a mitad de una
  reunión: «Copiar el agente»
  otra vez (no toca la llave), cierra `pythonw.exe` en el Administrador de
  tareas y abre `instalar.cmd`. La pantalla compara la versión del agente que
  llama con la que trae el hub: dice «al día», «hay una versión nueva» (con el
  botón de copiar) o «falta reiniciarlo» si ya está copiada. El de otro Windows
  se descarga otra vez desde su fila; el que está sigue valiendo hasta que llame
  el nuevo.

## Variables

Ninguna hace falta. Sirven si ya tenías los componentes en otro sitio.

| Variable | Por omisión | Para qué |
|---|---|---|
| `REUNIONES_WHISPER` | `large-v3` | Modelo de Whisper mientras no elijas uno en la pantalla. Ponla en `hub-web` y en `hub-snapshotter` |
| `NAV_LAB` | `componentes/navegador-lab` del clon | Dónde está el laboratorio |
| `NAV_DATOS` | `~/.local/share/navegador-lab` | Sus datos: perfil, preguntas, corridas |
| `REUNIONES_PROYECTO` | `componentes/reuniones` del clon | Dónde está el procesado |
| `REUNIONES_AGENTE` | la carpeta que elegiste, vista desde WSL | Dónde está el agente |
| `REUNIONES_RAIZ` | junto al agente (`…/grabaciones`) | Dónde están las grabaciones, y adónde llegan las de otro Windows. Ponla en `hub-web`, `hub-snapshotter` y `hub-secretario` |
