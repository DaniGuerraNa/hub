# Cambios

Qué trae cada versión del hub, empezando por la más nueva. Cada una dice tres
cosas: **qué hay nuevo**, **qué cambia en lo que ya usabas** y **qué tienes que
hacer tú** —casi siempre nada más que actualizar—.

Para actualizar, en la carpeta del hub:

```bash
bash scripts/actualizar.sh
```

Al terminar te enseña esta misma lista, sólo con las versiones que acabas de
cruzar.

## 0.33.0 — 2026-12-31

### Qué tienes que hacer

- **Nada.** Lo nuevo viene apagado.

### Nuevo

- **Escribir en un cuadro, en la terminal del teléfono.** Si al escribir te cambia
  o te repite palabras, enciéndelo en Trabajo → «⋯» → «Escribir en un cuadro».
  Ves el mensaje entero, con tu corrector, y «Enviar» lo manda de una vez. Si no
  es momento —te piden una contraseña, Claude te está preguntando algo, o hay
  abierto un programa que tomaría tu texto como órdenes—, no lo manda y te dice
  por qué. «Teclado directo» vuelve a la terminal cuando haga
  falta. Se guarda sólo en ese aparato, y en una PC con ratón no cambia nada.
  **Es nuevo:** se ha probado imitando un teléfono, no en uno de verdad. Si algo te
  falla, cuéntalo en Ajustes → «Contar un fallo o una idea», con tu teléfono y tu
  teclado.

### Qué cambia en lo que ya usabas

- **En el teléfono, las teclas de debajo de la terminal ya no se adelantan a la
  palabra que estás escribiendo.** Si pulsabas Enter en la barra a media palabra,
  salía primero el Enter y la palabra caía en la línea siguiente.
- **Si la terminal se corta y vuelve sola, sigue en la ventana que estabas
  viendo.** Volvía a la primera que abriste aunque la pestaña marcara otra, y lo
  que escribías iba a parar allí. También si tocas otra pestaña mientras conecta.
- **El hub ya ve los menús de Claude en una ventana estrecha**, como la del
  teléfono. No los reconocía, y un mensaje programado o una respuesta que
  llegara en ese momento podía elegir la primera opción. Y ya ve también la
  pregunta de cambiar de modelo a media conversación, a cualquier ancho.
- **Una respuesta de Claude que cite «Esc to cancel» ya no se confunde con un
  menú.** Mientras se viera en pantalla, a esa sesión no le llegaba lo que le
  mandaras desde el hub.

## 0.32.0 — 2026-12-30

### Qué tienes que hacer

- **Casi nada.** Al terminar, el actualizador te dice qué añadió a tu Claude Code
  (lo cuenta «Qué cambia en lo que ya usabas»). Si dice que no pudo porque tu
  Claude Code es antiguo, actualízalo y enciéndelo tú en Equipos → Coordinación.
- **Si ya grabas reuniones en el mismo Windows que tu hub**, nada: tu agente y
  su llave siguen valiendo. Cuando te venga bien, y **nunca a mitad de una
  reunión**, pon el agente 0.6.0 (Reuniones → «Copiar el agente», cierra
  `pythonw.exe` y abre `instalar.cmd`): es el que no pierde audio si se reinicia.
- **Si tu hub está en otra máquina**, en Reuniones ponle un nombre a tu Windows,
  descarga el agente e instálalo allí. Hace falta que el hub tenga su nombre de
  la red privada en Acceso.

### Nuevo

- **Avisos sólo cuando una sesión te pregunta algo.** Con `solo_preguntas: true`
  bajo `avisos:` en `canal.yml`, Telegram ya no te dice que una sesión está
  quieta; lo que te pregunta llega ahí y a la app del hub. Y sin tocar nada, la
  que termina con una pregunta ahora se dice así, y no como «quieta».
- **«Agentes», una pestaña nueva a la derecha en Trabajo.** Enseña todas tus
  sesiones de Claude Code y Codex: cuál te espera, cuál trabaja, cuál
  terminó pero dejó algo corriendo y cuál está libre, con sus subagentes y la memoria que usan. Arriba, cómo van la memoria,
  el procesador y a qué velocidad se lee y escribe en el disco. Y qué tiene encendido cada
  una: servidores, navegadores y scripts, con su puerto, aunque la sesión ya se
  haya cerrado. También los contenedores, las tareas programadas (cron y las
  de Windows), lo que se abre al iniciar sesión, y los programas y guiones que
  corren en Windows. En «Encendido»
  puedes escribir un puerto y ver quién lo usa, o si está libre.
  Cada cosa se puede apagar con su botón, que pregunta antes; y lo que nadie
  reclama, marcarlo como «Que se quede». El hub no apaga nada por su cuenta.
  También en la terminal, sólo para mirar: `uv run python -m hub.recursos lista`.
- **«Agentes» en una ventanita que flota sobre lo demás.** El botón de arriba
  a la derecha, en la hoja «Agentes» de Trabajo, la saca del navegador: se queda
  encima de cualquier programa. Tiene tres tamaños —una barrita con las cifras
  y cuántos subagentes corren, la lista, y la lista con el detalle al lado— y recuerda el último. Al cambiar
  de página en el hub se cierra y vuelve con tu primer clic. Hace falta Chrome o
  Edge en la computadora; en otros se abre como una ventana normal.
- **Decidir cuánta memoria y cuántos hilos les dejas a tus sesiones de Claude.**
  En «Agentes» → «Todas», o en Equipos → Coordinación. Vale al momento, sin
  cerrar nada: al llegar al tope van más lentas, no se cierran. Viene sin tope, y
  al quitarlo no queda ninguno. Hace falta un Linux con systemd de usuario (lo
  normal en Ubuntu, también en WSL); si el tuyo no lo tiene, ahí mismo te lo dice.
  En Ubuntu 22.04 sólo se puede la memoria, no los hilos. Alcanza a todas tus
  sesiones: las que ya tenías abiertas entran a los pocos segundos, sin
  interrumpirse y sin contar lo que ocupaban hasta entonces.
- **Equipos: el organigrama de tus sesiones de Claude.** En el menú, en
  Agentes. Arrastra tus sesiones para formar equipos, elige quién lleva cada uno,
  dibuja quién le puede escribir a quién, sube o baja su prioridad y reparte la
  memoria. Al tocar una sesión puedes ponerle el nombre que quieras, y
  es el mismo en todo el hub: también en su pestaña de Trabajo. Cada una
  puede llevar además su límite: hasta qué porcentaje de la semana. Al principio es sólo
  un dibujo; tocando «Coordinación» eliges si tus sesiones le hacen caso:
  «Sólo avisar» se lo cuenta a cada una sin impedir nada, y «Aplicar» además no
  deja salir los mensajes entre dos que no conectaste.
- **Que cada sesión de Claude sepa cuánto le queda de la semana.** En Equipos →
  Coordinación pones un límite blando y uno duro para todas, y en cada sesión
  puedes poner otro, o decírselo en su chat. Con «¿Se lo digo a tus sesiones?» en
  Sí, cada una sabe al empezar cuánto va y qué margen tiene, y se le avisa cinco
  puntos antes de cada límite, al llegar y si se pasa del duro. No la para. Viene encendido, y necesita que
  tu barra de estado guarde el uso en `~/.claude/ultimo-uso.json`.
  Con el límite en 100 % no se le frena antes, y si usas un reinicio gratis, el hub
  lo nota y les dice a todas la cifra nueva. También puedes pedir que todas se
  paren cuando se reinicie la semana.
- **Un límite para todo Claude, y el hub lo reparte.** La memoria se
  divide entre las sesiones que están trabajando, según la prioridad de su
  equipo, y cada una sabe lo que le toca antes de empezar. Los subagentes no
  tienen un número máximo: ves cuántos hay y lo que usan, y sólo se frena al que
  no cabe en la memoria, y el primero de cada sesión arranca siempre. En una
  máquina pequeña o con otros servicios cuenta lo que de verdad queda libre. En
  Equipos → Coordinación eliges qué pasa si una se pasa de memoria:
  nada, avisarle o cerrar lo que más ocupe de lo suyo, diciéndole por qué. Viene
  en «Avisarle»: no cierra nada hasta que tú lo enciendas. En WSL cuenta también
  lo que usa Windows, y distingue lo que Linux usa de lo que sólo tiene reservado.
  En Equipos, cada sesión dice lo que usa y lo que le toca.
- **«Voy a jugar».** Un botón en Equipos → Coordinación y en la ventanita de
  Agentes, si tu hub corre en Windows (WSL): Claude deja dos tercios del procesador,
  no abre nada en Windows y aparta memoria para tu juego, sin cerrar nada. Se quita con el mismo botón, o
  solo a los cinco minutos de cerrar el juego.
- **Que cada sesión de Claude diga para qué enciende algo.** Al final de
  «Encendido», el botón «Ponerlo» añade una regla y un apunte automático a tu
  Claude Code. Desde entonces ves para qué es cada cosa, qué subagente la abrió
  y, si se queda encendida, por qué. Viene sin poner y se quita con otro botón;
  tu `CLAUDE.md` no se toca.
- **Cada servicio del hub tiene un tope de memoria**, para que un fallo suyo no
  deje sin ella a lo demás que corra en la máquina: la cuarta parte de la que
  haya, y la mitad el secretario. Si uno llega, se cierra sólo lo que se pasó y,
  si es el propio servicio, vuelve solo en unos segundos. Si es la web, se cortan
  las terminales abiertas en el navegador, pero tus sesiones de tmux siguen. Se
  puede cambiar («Cuánta memoria puede usar el hub», en
  `conocimiento/06-problemas.md`), y tu cambio sobrevive a las actualizaciones.
  Sin systemd no hay tope.
- **Reuniones con el hub en otra máquina.** Un servidor sin Windows, o un
  portátil además de tu PC: descargas de Reuniones un `.zip` con el agente, que
  ya lleva la dirección del hub y su propia llave. Al parar, la grabación sube
  sola por tu red privada, sigue donde iba si se corta, se comprueba entera y se
  procesa. Cada Windows tiene su nombre y se quita con un botón. Se graba en uno
  a la vez, y su copia se queda allí hasta que tú la borres.
- **Con más de un Windows, tú eliges.** En Reuniones: desde cuál se graba, en
  cuál se abren las pantallas que te abre el hub, y cuáles empiezan a grabar
  solos al entrar en una llamada y paran cuando la reunión deja de verse (viene
  apagado; pide el agente 0.6.0 y el disparador del secretario). Si no eliges
  nada, sigue haciéndolo el de tu hub. **Es nuevo:** se ha probado con otros Windows
  simulados, así que haz una grabación corta antes de una reunión que te importe.
- **Eliges con qué se transcriben las reuniones, y cuándo.** En Reuniones →
  «Cómo se procesan»: cuatro modelos de Whisper, con el recomendado para tu
  equipo, si hay que descargarlo y lo que tarda por hora de reunión. Ese tiempo se
  mide en tu máquina; hasta entonces dice que es aproximado o que no se sabe. Y,
  si quieres, un horario para que se procesen de noche. Sin tocar nada, todo
  sigue como estaba.
- **El resumen, con Claude, en tu máquina o sin él.** Ahí mismo eliges que lo haga
  un modelo de Ollama instalado en la máquina del hub, o que no se haga. La
  pantalla dice qué sale en cada caso, y si el modelo local falla no se manda a
  Claude en su lugar. Las que se resuman ahí, o no se resuman, tampoco las lee el
  secretario, que trabaja con Claude: se le permite una a una, en la página de cada
  reunión. Para las demás hay una casilla, que se quita sola al dejar de resumir
  con Claude. Viene como hasta ahora: resume Claude y el secretario las lee. El
  resumen con Ollama es nuevo y aún no se ha medido con un modelo de verdad:
  compara el primero con la transcripción.
- **Si falta `ffmpeg`, Reuniones dice cómo instalarlo en tu Linux**, no sólo en
  Ubuntu, también cuando lo demás ya está preparado.

### Qué cambia en lo que ya usabas

- **Las palabras del dictado se deciden varias seguidas.** Al aceptar, descartar o
  recuperar una, se marca en su sitio y el menú no se mueve ni se cierra. Y si no se
  pudo guardar (la lista llena), el motivo sale junto a la palabra.
- **Un dictado largo ya no se pierde.** El tope pasa de 25 a 200 MB (de unos 25
  minutos a unas tres horas), se espera más a que termine, y el audio se guarda
  antes de nada: si algo falla, el aviso te dice en qué archivo quedó, diez días.
- **Al actualizar se añaden tres apuntes automáticos a tu Claude Code**
  (`~/.claude/settings.json`, con copia de cómo estaba): el de la semana, el de
  los subagentes y el de la memoria. Desde entonces un subagente no arranca si no
  queda memoria, salvo el primero de cada sesión. Hacen falta `python3` y Claude Code
  2.1.183 o más nuevo: si no, no se toca nada y te dice por qué. Se quitan en Equipos → Coordinación, y si los quitas no vuelven.
- **Renombrar una pestaña de Trabajo nombra también a su sesión de Claude**, y se
  ve igual en Equipos, Agentes y Talleres. Si la cierras y la reabres con
  `--resume`, conserva el nombre. Si ya le habías puesto uno en Equipos, manda
  ése sobre el que tuviera la pestaña. Claude Code también lo toma, en tu
  siguiente mensaje a esa sesión.
- **Los agentes que lanza el hub no se escriben con tus otras sesiones de
  Claude Code.** Claude Code permite que una sesión le mande un mensaje a otra
  de la misma máquina. El orquestador, los de encargos y el asistente ya no
  pueden ni mandarlos ni recibirlos. Tus sesiones de siempre siguen igual.
- **Un archivo demasiado grande ya no carga la memoria del hub.** Los límites son
  los mismos. En la terminal y en el chat del secretario, el aviso de que no cabe
  sale sin llegar a subirlo.
- **Lo que el hub lanza aparte ya no deja su orden en el registro del sistema**
  (`journalctl`). Ahí podían quedar, sólo en tu máquina, el encargo con que se abre
  una sesión o los nombres de quienes hablan en una reunión.
- **Instalar y arrancar ya no dicen «contesta algo, pero no es el hub» cuando sí
  lo es.** Pasaba al reinstalar, o al arrancar a mano, en un hub con bastantes
  datos: el hub estaba bien, pero el instalador paraba antes de terminar.
- **En Trabajo, el panel de Nota, Lienzos y Consultas se queda como lo dejaste.**
  Plegado sigue plegado al recargar o cambiar de proyecto, y abierto sigue
  abierto también con «Foco». Se recuerda en cada aparato. Elegir «Cómodo»,
  «Denso» o «Foco» lo sigue poniendo como dice cada uno.
- **Si el agente de Reuniones se reinicia a mitad de una grabación, ya no se
  pierde lo anterior.** Sigue en otro archivo y la transcripción los une, cada
  uno en su minuto. Con el agente 0.6.0; los anteriores volvían a empezar encima.
- Sólo corre un agente por sesión de Windows: si abres otro sin cerrar el
  primero, el nuevo no arranca y lo dice en su log.
- La pantalla avisa si vas a actualizar el agente mientras está grabando.
- **Un reinicio del hub justo al parar una grabación ya no puede estropear su
  transcripción.** La duración quedaba unos segundos larga y el audio podía
  tomarse por otro formato. Con el agente 0.6.0.
- **Las reuniones se procesan siempre de una en una**, también las que grabas
  seguidas en tu equipo: antes podían ir dos a la vez. La que espera lo dice
  («espera turno») y sale sola: las de tu equipo van primero y tardan segundos, y
  las demás, unos minutos. Con «Procesar» no espera.
- **Un procesado que muere o se cuelga ya no detiene a los demás.** Si uno lleva
  mucho más de lo que dura su reunión, la pantalla lo dice y te deja detenerlo;
  el hub no lo mata.

## 0.31.0 — 2026-12-27

### Qué tienes que hacer

Nada, si no usas el Puente KVM.

**Si lo usas**, lo mismo que en la 0.30.0 (si aún no la tienes, entras directo a
ésta y basta con hacerlo una vez):

1. **Antes de pulsar «Actualizar»**, termina lo que estés haciendo en el puente,
   quítale el control del Mac a Claude si lo tiene («Parar») y cierra la página:
   si el puente está ocupado no se reinicia, y habría que hacerlo después.
2. La página del hub vuelve sola: no hace falta pulsar otra vez.
3. La terminal desde fuera queda cerrada, como en cada reinicio. En Puente KVM
   pulsa «Abrir la terminal desde fuera», y después «Abrir el puente».
4. En el puente, pulsa «Reabrir la conversación de Claude» en el aviso de
   arriba (y antes «Reiniciar el puente», si te lo ofrece).

### Nuevo

- **«Archivos», dentro del Puente KVM.** Lo que Claude te deja se ve y se descarga
  desde un botón arriba en el puente, sin ir al Intercambio, y sin cortar la imagen
  del Mac ni la conversación. Ahí mismo le subes uno a él. Cuando te deja un archivo
  y tienes el puente abierto, sale un aviso con «Ver».

### Qué cambia en lo que ya usabas

- Los mismos archivos siguen en el Intercambio del hub, en «Puente KVM».
- En un teléfono, la barra de Claude ya no enseña el modelo: ese sitio es para
  «Archivos». El modelo sigue en Ajustes del puente.

## 0.30.0 — 2026-12-27

### Qué tienes que hacer

Nada, si no usas el Puente KVM.

**Si lo usas, y más si estás lejos de la PC**, esto es lo normal al actualizar
desde el teléfono, en este orden:

1. **Antes de pulsar «Actualizar»**, termina lo que estés haciendo en el puente,
   quítale el control del Mac a Claude si lo tiene («Parar») y cierra la página:
   si el puente está ocupado no se reinicia, y habría que hacerlo después.
2. El hub deja de contestar un momento, casi siempre menos de un minuto. La
   página vuelve sola: no hace falta pulsar otra vez.
3. La terminal desde fuera queda cerrada, como en cada reinicio. En Puente KVM
   pulsa «Abrir la terminal desde fuera», y después «Abrir el puente».
4. En el puente, pulsa «Reabrir la conversación de Claude» en el aviso de
   arriba (y antes «Reiniciar el puente», si te lo ofrece). Sin eso, Claude
   sigue sin las herramientas nuevas.

Si el hub nuevo no arrancara, vuelve solo al que tenías y Actualizaciones te lo
dice: puedes seguir trabajando con él.

### Nuevo

- **Pasar archivos entre tú y el Claude del Puente KVM, aunque sólo tengas el
  teléfono.** Pídele un PDF y que te lo deje: lo pone en el Intercambio y te
  avisa al teléfono; lo bajas y lo llevas al Mac por donde ya lo haces. Al revés,
  sube el archivo al Intercambio eligiendo «Puente KVM · para Claude» y dile que
  lo recoja. De todo tu Intercambio, él sólo ve lo que subes ahí.
- **Un aviso cuando Claude te deja un archivo.** Viene encendido, porque sólo
  salta con algo que le pediste. No dice cómo se llama ni lo que lleva. Se apaga
  en Puente KVM → «Avisos al teléfono».

### Qué cambia en lo que ya usabas

- **Si el hub nuevo no arranca al actualizar, vuelve solo al que tenías.** Espera
  minuto y medio a que conteste; si no, regresa a la versión de antes. Y si algo
  falla antes de reiniciar nada, el código vuelve a como estaba. Lo intenta una vez
  y no toca tus datos. No lo hace si la versión trae un paso propio que ya corrió, ni
  si lo actualizas a mano con `--sin-bajar`: ahí te dice cómo volver, como siempre.

## 0.29.0 — 2026-12-22

### Qué tienes que hacer

- **Sólo si usas el Puente KVM y quieres manejarlo entero desde el teléfono:**
  en la PC, en la web del puente, Ajustes → «Usar el puente completo desde
  fuera» → Encender. Si ya veías el Mac desde el teléfono no hay que publicar
  nada más; si no, antes, en el hub, Puente KVM → «Usarlo desde el teléfono u
  otro aparato» → «Preparar con Claude». Pruébalo con los datos del móvil antes
  de salir de viaje.

### Nuevo

- **El Puente KVM entero, desde el teléfono, una tablet u otra PC.** Hasta ahora
  desde fuera sólo se podía mirar el Mac. Ahora, si lo enciendes, la pantalla
  Puente KVM del hub enseña «Abrir el puente» también ahí: usas el Mac con el
  dedo o con teclado y ratón, y hablas con su Claude. Entra sólo un aparato dado
  de alta en Acceso, por tu red privada. Para su Claude hace falta además abrir
  la terminal desde fuera, con un botón en esa misma pantalla, y hay que
  volver a abrirla cada vez que se reinicia el hub. Viene apagado.
- **El puente se vuelve a levantar solo** siempre que se cierre, no sólo cuando
  falla. Si lo tenías como servicio, se pone al día al actualizar.
- **El dictado aprende de lo que ya has escrito.** En el menú junto al
  micrófono, «Contar también lo que has escrito a Claude» mira tus
  conversaciones de Claude Code de los dos últimos meses, en tu máquina, y te
  propone las palabras que más repites. Así no empieza de cero.
- **Claude puede revisar esa lista por ti.** Viene apagado; se enciende en el
  mismo menú y necesita el secretario en marcha. Una vez por semana decide qué
  palabras se le enseñan al dictado. Le llegan palabras sueltas, nunca frases, y
  sin los nombres de personas y proyectos que el hub reconoce (es un filtro, no
  una garantía). Lo que hace se ve ahí mismo, con «Deshacer».
- **Lo que dictas al secretario lleva un micrófono.** En su chat, un mensaje
  que redactaste con el micrófono sale con un icono pequeño junto al texto,
  también si luego lo corregiste a mano. Se queda guardado. Los mensajes de
  antes de actualizar no lo llevan: no se sabe cómo se escribieron. Él también
  lo sabe, y si una palabra parece mal oída y tiene consecuencias, te pregunta.
- **Un registro de tus dictados, sin lo que dijiste.** Cuándo, desde dónde
  (terminal, secretario, tablero…), cuánto duró, cuántas palabras, cuántas se
  corrigieron y con qué modelo. Los últimos, en **Banco de dictado → Últimos
  dictados**; todos, con `uv run python -m hub.vocabulario dictados`.

### Qué cambia en lo que ya usabas

- **El clic derecho en la terminal web abre el menú del navegador**, con
  «Copiar» y «Pegar», en vez de pegar nada más pulsarlo. «Copiar» se lleva
  también lo que seleccionas con Claude Code a pantalla completa.

- **Quitar un aparato en Acceso corta también la terminal que tuviera
  abierta**, en unos segundos; y cerrar la terminal desde fuera, las que
  estuvieran abiertas. Antes seguían vivas hasta que se desconectaban solas. En
  la PC del hub no cambia nada.

### Arreglado

- **Dictado: el final de uno largo ya no sale en palabras sin sentido.** Cuando
  Whisper dudaba del último tramo (poca voz, ruido, silencio al acabar) probaba
  palabras casi al azar. Ahora ese tramo se vuelve a oír solo, y lo que siga sin
  ser creíble se quita. Tarda unas décimas de segundo más, y sólo cuando pasa.

## 0.28.0 — 2026-12-21

### Qué tienes que hacer

- **Actualiza Claude Code** (`claude update`) para tener los modelos nuevos.
  Sin hacerlo el hub funciona igual, y te dice en **Actualizaciones → Modelos
  de Claude** si el tuyo va atrasado.
- **Si dictas y dices «MSP» de verdad**, escribe `MSP → MSP` en
  `voz/glosario.txt`: desde ahora sale como «MCP».

### Qué cambia en lo que ya usabas

- **El hub usa los modelos nuevos de Claude: Opus 5.6, Sonnet 5.6 y Haiku 5.5.**
  Vale para el orquestador y las sesiones que abre, el asistente, el
  secretario y las ventanas de «Preparar con Claude». Conviene tener Claude
  Code al día (`claude update`): con la 2.1.322 también funcionan, pero avisa
  de que no reconoce Opus 5.6 ni Sonnet 5.6. Si en tu `modelos.yml` pusiste
  un modelo anterior por su nombre completo, se respeta.
- **Y desde ahora el modelo sube solo cuando actualizas Claude Code.** El hub
  le pregunta a tu Claude Code cuál es el más nuevo de cada tipo (Opus,
  Sonnet, Haiku y Fable) y usa ése, sin esperar a otra versión del hub. No
  gasta ni sale a internet. Cada cosa sigue con su tipo de modelo: nada pasa
  de Sonnet a Opus, y Fable sigue siendo sólo si se lo pides por su nombre al
  secretario. Un modelo nuevo puede gastar más o contestar distinto. Lo ves en
  **Actualizaciones → Modelos de Claude**, y ahí mismo, si algo va peor o tu
  cuenta todavía no tiene el nuevo, pulsa **Usar los que trae el hub** para
  quedarte con ésos; el mismo botón vuelve al más nuevo.
- **Lo que el secretario te pide ya no es sólo aprobar o rechazar.** Si su
  propuesta estaba casi bien, pulsa **Responder** (en la tarjeta del chat o
  en Pendientes), escribe lo que le falta y pulsa **Que la rehaga con
  esto**: esa solicitud se cierra sin hacerse y él te propone una nueva con
  tu aporte, que vuelve a pedir tu sí. Antes había que rechazarla y volver
  a explicarle todo. «Rechazar diciendo por qué» está ahora dentro de
  **Responder**, como su otro botón.
- **El secretario lee lo que le pasas del Intercambio.** Un archivo de
  texto, Word, Excel o PowerPoint que le adjuntas en el chat ya lo lee
  («resúmeme este .txt»), como ya hacía con las imágenes y los PDF. Y si le
  pegas la ruta o el enlace de un archivo del Intercambio («lee
  /intercambio/ver/…»), lo abre también, y mira la imagen si es una. Sólo
  lo que le pasas tú en esa conversación: no ve el resto del Intercambio, ni
  lo busca, ni lo lista; en una conversación nueva, vuelve a pasárselo. Lo
  de la carpeta de un proyecto con guardrail `never` y lo que parece una
  llave no lo abre aunque se lo pases.
- **La nota de un slot ya sólo la lees tú.** Ni el secretario ni ningún
  otro agente del hub (el asistente, el orquestador, los de encargos) la
  leen ya: cuando miran tus slots ven su nombre, su proyecto y sus ventanas,
  pero no lo que escribiste en la nota, y el secretario tampoco encuentra un
  slot buscando una palabra de su nota. Puedes guardar ahí lo que no quieras
  que lea nadie. Siguen pudiendo añadirle texto al final cuando se lo pides.
  El secretario ya no guarda las notas en su memoria: al actualizar se borran
  las copias que tenía. Lo que sacó en limpio de ellas antes queda marcado:
  en Secretario → Memoria, busca «nota de slot» para verlo y borrar lo que
  quieras.

### Arreglado

- **El hub vuelve a reconocer «¿confías en esta carpeta?» de Claude Code.** La
  versión 2.1.354 cambió ese texto y el hub creía que la sesión estaba lista:
  al mandarle un mensaje, la cerraba. Ahora te dice que lo contestes tú.
- **Que un programa se coma la memoria ya no tumba todas tus sesiones.** Si el
  sistema tenía que cerrar un proceso por falta de memoria y ese proceso vivía
  junto al servidor de tmux, se cerraba también el servidor, y con él todas las
  ventanas. Ahora sólo se cierra el culpable. Rige para el servidor de tmux que
  el hub arranque a partir de esta versión.
- **El clic derecho en la terminal web pega lo que copiaste.** Con Claude
  Code a pantalla completa, el clic derecho pegaba lo último que se había
  seleccionado dentro de la terminal, no lo que tenías copiado en tu equipo,
  y lo hacía al primer clic. Ahora pega tu portapapeles (texto, o la captura
  como adjunto). La primera vez el navegador puede pedirte permiso para leer
  el portapapeles. Shift+clic derecho sigue abriendo el menú del navegador.

### Nuevo

- **El dictado corrige las palabras que Whisper confunde siempre.** Al dictar
  en español, «Cloud» sale ya como «Claude», «MSP» como «MCP», «Quiro» como
  «Kiro», «Gira» como «Jira» y «Tilescale» como «Tailscale». Sólo cambia la
  palabra completa y con esas mayúsculas, y respeta «Google Cloud», «AWS
  Cloud» y otros nombres parecidos, o «Gira a la derecha». La lista de
  términos que se le da a Whisper lleva además MCP, Kiro, Jira, AWS, Lambda
  y Ollama. Puedes añadir tus correcciones, cambiar una o
  apagarla en `voz/glosario.txt`, con líneas como
  `Cloud → Claude !Google Cloud`; `python -m hub.banco_dictado glosario` te
  enseña las que hay. Si ya tenías ese archivo, las correcciones funcionan
  sin tocarlo, pero los términos nuevos tienes que añadirlos tú. Y si de
  verdad dices «MSP», escribe `MSP → MSP` para que la deje como está.
- **El dictado aprende las palabras que usas, y tú decides cuáles.** Cuando
  una palabra poco corriente sale en tres dictados distintos, aparece en el
  menú del dictado (la flechita junto al micrófono) con **Aceptar** y
  **Descartar**: o para enseñársela al dictado, o, si suena como algo que ya
  conoce, para corregirla siempre («Cloude → Claude»). Nada se acepta solo ni
  te avisa. Lo que dictas no se guarda: sólo cuántas veces salió cada palabra,
  en tu máquina, y la palabra no queda escrita hasta el tercer dictado
  distinto. Si nombras una contraseña, un usuario o un token, de ese dictado
  no se cuenta nada.
- **En `voz/glosario.txt`, una línea `+ Término` se suma a la lista del hub.**
  Una sin el «+» la sigue sustituyendo entera, como hasta ahora. Un archivo
  que sólo tenga correcciones con flecha ya no te deja sin esa lista.
- **El banco de dictado admite frases nuevas sin empezar de cero.** En
  `/voz/banco`, si ya habías grabado, sale «Añadir 12 frases nuevas»: llevan
  las palabras que el dictado confundía (MCP, Claude, Kiro, Jira, AWS,
  Ollama). Lo que ya grabaste se queda como está.
- **El guardrail de un proyecto se cambia desde su pantalla.** Al pie de la
  ficha del proyecto dice qué permite su guardrail y tiene un botón por cada
  nivel al que puede pasar. Antes había que editar `projects.yml` a mano.
  Dejarle hacer más al hub (de `never` a `ask`, o a `auto`) sólo se puede
  desde la PC del hub, nunca desde un aparato de fuera (el teléfono, un
  portátil por la red privada); apretarlo, desde donde sea. Pasar a `auto` te pregunta dos veces. Sólo cambia esa línea del
  archivo, y si alguien lo cambió mientras mirabas, no hace nada y te lo dice.
- **El secretario te abre una sesión de Claude con un encargo en un slot
  que ya tienes.** Dile «ábreme una sesión de Claude para…» o «abre un
  /trace en mi slot de trabajo» y te pide tu sí al texto exacto, y al modo
  en que trabajará, en Pendientes; al aprobarlo, la ventana se abre dentro de ese slot con el
  encargo ya en marcha. Trabaja como elegiste para «Preparar con Claude»
  (Guía → «Preparar con Claude»): pidiéndote permiso para cada orden o sin
  pedirlo, y lo más peligroso sigue prohibido en los dos. Si apruebas
  pasados 15 minutos, no la abre. Nunca en un proyecto con guardrail
  `never`.

## 0.27.1 — 2026-12-14

### Qué tienes que hacer

- **Si usas el Puente KVM**: después de actualizar, recarga su página una
  vez con Ctrl+Shift+R (Cmd+Shift+R en Mac) por si el navegador guardó la
  versión anterior.

### Qué cambia en lo que ya usabas

- **Puente KVM: la vista en directo ya no se congela con el firmware 0.5.12
  del JetKVM.** El aparato manda a 60 fotogramas por segundo, y el puente
  daba la imagen por atrasada demasiado pronto: la tiraba y pedía una nueva
  completa, que volvía a atascarla. Ahora sólo lo hace si va medio segundo
  atrasada. Medido con el aparato: de unos 30 descartes por minuto a ninguno.
- **Puente KVM: recargar con F5 ya carga el código nuevo**; con la 0.27.0
  el navegador podía seguir usando el de antes.

## 0.27.0 — 2026-12-14

### Qué tienes que hacer

- **Si usas el agente de Windows de Reuniones**: Reuniones → «Copiar el
  agente» y reinícialo (pasa a la 0.4.0), para que el secretario pueda
  abrirte páginas web y archivos en la PC.
- **Si tu WSL arranca como administrador** (una tarea de Windows con
  «privilegios más altos» que lo levanta al encender), el secretario no
  corre nada con administrador: sin el aviso de Windows no lo hace. Te lo
  dice en el chat y en Máquina → Arreglos rápidos. Arranca WSL sin
  administrador para usarlo.

### Nuevo

- **El secretario te manda fotos.** «Mándame la foto del cable que tengo en
  Imágenes»: la busca en tus proyectos o en tu PC y te la enseña en el chat.
  Y cuando investiga algo en la web, si una página trae una imagen que ayuda
  (un conector, un aparato), te trae hasta 3, con de qué fuente salen. Todas
  se copian a la carpeta de intercambio y se borran solas a los diez días;
  sólo imágenes de verdad (png, jpg, gif, webp), y las de la web las baja tu
  máquina por https, nunca de tu red de casa ni de la privada.
- **Investigar a fondo, para elegir qué comprar.** «Busca una pantalla para el
  carro que le quede, con precio, envío e importación, y dime cuál compro»: te
  pide permiso al gasto (hasta 2 USD equivalentes y 40 minutos, se cambia en
  `secretario.yml`), compara varias tiendas y te deja cuál recomienda y por
  qué, en llano, una tabla con cada opción (qué trae, precio, envío e
  importación, si te queda, si se puede arreglar y el enlace para comprarla)
  y la ficha técnica plegada. Cada precio tiene que estar en la página que
  cita, o la opción no sale. Nunca compra. Si una tienda no deja leer sus
  páginas, te lo dice y puedes pegarle los enlaces en el chat. Las fotos que
  le mandes no van a la búsqueda: él cuenta lo que ve en ellas. Mientras
  corre, Memoria → Investigaciones dice cuántas búsquedas y páginas lleva.
- **El secretario te arregla la PC.** Con una lista de arreglos conocidos:
  soltar Ctrl, Alt, Mayús o Win atascadas, apagar las teclas especiales,
  reiniciar el Explorador, y —con administrador— reiniciar teclados,
  ratones, el audio, un concentrador USB, el Bluetooth o el servicio de
  impresión, y vaciar la caché de DNS. Empieza pidiendo tu permiso; en
  Confianza lo puedes subir a «auto». Para lo que no está en la lista, te
  propone una orden con administrador: la ves entera en Pendientes con el
  riesgo que le ve un revisor aparte y cómo deshacerla, y sólo corre si la
  apruebas tú y aceptas el aviso de Windows en la PC. Antes crea un punto de
  restauración. Nunca toca la red, el cortafuegos, el antivirus, las
  cuentas, el arranque, los discos ni WSL, y no lo pide en una conversación
  donde haya leído mensajes de otros.
- **Arreglos rápidos en Máquina**: los mismos arreglos, con un botón, sin
  pasar por el secretario.
- **El secretario te abre en la PC una página web o un archivo**, no sólo
  pantallas del hub: «ábreme esta página», «ábreme el PDF de la garantía de
  Descargas», «ábreme la carpeta de Documentos». Una página la abre sin
  preguntar si la dirección la escribiste tú o salió de una investigación
  suya; si no, te pide el sí enseñándotela. Archivos, sólo de ver (pdf,
  texto, Word/Excel/PowerPoint sin macros, imágenes, audio y vídeo) y de tus
  lugares de la PC; nunca un programa ni un acceso directo. Necesita el
  agente de Windows 0.4.0.
- **El secretario busca y lee tus documentos de la PC**, no sólo los de los
  proyectos registrados: Documentos, Descargas, Escritorio, Imágenes y
  OneDrive de tu usuario de Windows, y las carpetas que añadas en
  `secretario.yml → pc`. Lee también Word, Excel, PowerPoint y PDF (los PDF,
  con `pdftotext` instalado). Busca unos 10 segundos, sin índice, y te dice si
  no le dio tiempo a todo. Nunca entra en `AppData`, la papelera, el sistema,
  las carpetas de configuración ni de llaves, ni en un proyecto `never`.
- **Archivar un proyecto con un botón.** En la pantalla de cada proyecto,
  «Archivar» lo quita del panorama y del raíl, después de decirte cuántos
  slots activos y ventanas abiertas tiene (se quedan como están). Sólo
  cambia su línea `status:` en `projects.yml`: lo demás del archivo, con sus
  comentarios, no se toca, y su guardrail sigue valiendo. Al pie de los
  proyectos del panorama, «Archivados (N)» lleva a cada uno, y desde su
  pantalla se desarchiva.
- **Caducados, en Pendientes del secretario.** Lo que se cerró solo por viejo
  queda plegado al final de tus compromisos, y «Reabrir» lo devuelve.

### Qué cambia en lo que ya usabas

- **Puente KVM con el firmware 0.5.12 del JetKVM: la vista en directo ya no
  se congela.** Esa versión del aparato manda una imagen completa cada 10
  segundos (antes, cada medio segundo) y sólo antes si se la piden. El puente
  no la pedía, y su vista en directo se quedaba parada varios segundos
  aunque el ratón sí llegaba al Mac. Ahora la pide cuando la necesita, como
  la página del propio JetKVM. Con firmwares anteriores no cambia nada. Si
  aún la ves pararse, abre el puente con `?medir=1` y manda una captura.
- **Puente KVM con la 0.5.12: «Despertar el Mac» vuelve a mirar el USB.** Esa
  versión quitó la consulta que usaba el puente, que respondía «ya despierto»
  sin mandar nada; ahora usa el estado que el aparato avisa solo.

- **Tras reiniciar WSL, cada ventana vuelve a su proyecto.** Si el tmux
  nuevo salía con el mismo número de proceso que uno de antes, el hub no veía
  el reinicio: podía poner ventanas en el proyecto equivocado, y la × de una
  página abierta desde antes podía cerrar otra ventana. Ahora lo distingue
  también por cuándo arrancó: verás la pantalla de recuperación como en
  cualquier reinicio, y las ventanas vuelven a su sitio por su posición. Al
  actualizar no tienes que hacer nada: lo que ya tenías atado se queda como
  estaba.
- **El secretario ya no lee un proyecto con guardrail `never`.** Lo leía:
  sus herramientas de archivos no miraban el guardrail. Si le pedías algo de
  uno así, ahora te dice que no se lee; cambia el guardrail si quieres que lo
  haga.
- **Los pendientes del secretario caducan solos.** Lo que tenía fecha, una
  semana después de pasar su plazo o su aviso (o de la última vez que lo
  moviste o editaste); lo que no tenía fecha, al mes sin tocarlo. Nunca uno
  cuyo aviso no ha salido aún. No se borra ni te avisa: pasa a «Caducados».
- **Lo que el secretario saca solo de tus chats y reuniones entra
  «sugerido».** Sale en la misma lista, marcado y con «Quedármelo», y sus
  recordatorios te llegan igual; si no te lo quedas, a los 3 días se va solo.
  Lo que apuntas tú o le pides entra como siempre. Las tareas de una reunión
  marcadas «hoy» o «mañana» toman la fecha de la reunión.

- **Trabajo ofrece cerrar lo que lleva dos semanas sin uso, también un
  Claude.** El plegable de abajo de la lista ya no son «las shells sin usar
  desde el arranque», sino «N ventanas sin usar en 14 días»: shells sin
  actividad en ese tiempo y conversaciones de Claude sin un mensaje. Un
  Claude que está trabajando, preguntando, con un permiso abierto o con
  algo en marcha en segundo plano no sale nunca, ni Codex. Tras reiniciar, las shells no salen hasta que pasen las
  dos semanas. Cerrar un Claude termina el proceso: la conversación queda y
  se puede reanudar, pero lo escrito sin enviar se pierde. Ninguna va
  marcada y te pide confirmación, como antes.
- **El secretario contesta primero lo que preguntaste.** A una pregunta
  puntual («¿se puede conectar esto con esto?») te dice sí o no y, como
  mucho, una línea más; si le pides que te explique algo, te lo explica
  entero. Ya no cita de dónde sale todo lo que dice: sólo lo que sale de un
  mensaje, una reunión o una nota tuyos. Si no tiene nada tuyo anotado sobre
  algo general, te da la respuesta general en vez de devolverte la pregunta.
- **La tarjeta «Fuentes» de una investigación llega plegada.** Sólo se ve su
  título; al pulsarlo se abre, con lo que dice cada fuente recortado si es
  largo (entero, en su nota). En una investigación sobre algo puntual vienen
  menos puntos: uno o dos en vez de tres como mínimo.

## 0.26.0 — 2026-12-10

### Qué tienes que hacer

- Si usas el estudio: actualízalo desde el hub (pantalla Estudio,
  «Preparar con Claude»). El Puente KVM se actualiza con el hub.

### Nuevo

- **Gimnasio, herramienta opcional y experimental.** Una app para el teléfono
  que registra tus series en el gimnasio y lo que comes, también sin
  cobertura, con un catálogo de máquinas y ejercicios con imagen, la foto de
  la comida que estima calorías, y el seguimiento del plan de alimentación de
  tu nutriólogo (lo subes en PDF, foto o texto; nunca lo cambia). Es un
  programa aparte, del kit público `registro-gym`: se enciende en Ajustes →
  Guía, «Herramientas opcionales», y su pantalla Gimnasio la instala con
  «Preparar con Claude» y la publica para el teléfono. Lo que registras se
  queda en la app, no en el hub.
- **Los módulos siguen tus colores.** El Puente KVM, el estudio y el
  gimnasio se pintan con el mismo juego de colores que el hub, en vez del
  azul de antes. Dentro de cada uno, en sus ajustes o en su cabecera, puedes
  elegir otros sólo para ese módulo y ese aparato; de fábrica, «Los del hub».
- **«Usar para todo», en la Guía.** Con la interfaz nueva encendida, al pie
  de la Guía eliges los colores para todo el hub y sus módulos, o sólo para
  ese aparato.

### Qué cambia en lo que ya usabas

- El Puente KVM y el estudio pasan a oscuro, con los colores del hub. El
  claro del estudio sigue ahí: elige «Claro» en su cabecera.
- En la Guía, elegir Pizarra en un aparato ya no lo devuelve a lo de
  fábrica: lo fija en ese aparato. Para que vuelva a seguir a los de todo,
  «Seguir a los de todo».
- La pantalla del laboratorio de arquitecturas se pinta con la misma pieza
  que la del gimnasio: dice lo mismo que antes.

## 0.25.3 — 2026-12-10

### Qué cambia en lo que ya usabas

- **Puente KVM: la rueda del ratón vuelve a girar.** La versión 0.5.11 del
  JetKVM (4 de diciembre) cambió cómo recibe la rueda, y desde el puente
  dejó de desplazar sin dar ningún error. Ahora el puente prueba al conectar
  cuál acepta tu JetKVM y usa ésa, con cualquier versión de su firmware.

## 0.25.2 — 2026-12-10

### Qué tienes que hacer

- Si usas el estudio con un servidor: en **Estudio**, acepta su
  actualización (la 0.20).

### Qué cambia en lo que ya usabas

- **«Última actualización: falló» ya no se queda después de arreglarlo.**
  Si la actualización la terminaba «Resolver con Claude» desde su ventana,
  la pantalla seguía enseñando el fallo de antes aunque la versión ya
  estuviera instalada. Ahora un fallo que superó una instalación posterior
  deja de enseñarse.
- **Estudio 0.20:** en un servidor con el Docker de Ubuntu, publicar fallaba
  con «no pude crear su constructor». `instalar docker` ahora pone también
  `buildx`, que es con lo que se construye cada app.

## 0.25.1 — 2026-12-09

### Qué tienes que hacer

- Si la pantalla **Actualizaciones** te dice «Última actualización: falló» y
  enseña **cambios sin guardar** con sólo `M uv.lock`: pulsa **«Resolver con
  Claude»** (o, en la carpeta del hub, `git restore uv.lock`) y vuelve a
  actualizar. Ese archivo lo genera la instalación; no pierdes nada tuyo. Lo
  que trajo la versión anterior ya estaba aplicado.

### Qué cambia en lo que ya usabas

- **`uv.lock` ya no frena una actualización.** La 0.24.0 salió con ese archivo
  atrasado; al instalarla se reescribía solo, y la siguiente actualización lo
  tomaba por un cambio tuyo y se paraba. Ahora la instalación usa el archivo
  tal cual, la actualización lo descarta si hace falta, y no se publica una
  versión en la que no case.

## 0.25.0 — 2026-12-09

### Qué tienes que hacer

- Si usas el estudio: después de actualizar, en **Estudio**, acepta su actualización (la 0.19). Si tenías una tarjeta de «confirmar» sin contestar (restaurar una copia, pasar tu app vieja), Claude te la volverá a poner.
- Si ya tienes una app del estudio publicada: la próxima vez que la publiques, el servidor la revisa con reglas nuevas y puede pedir algo (lo más habitual, un `.dockerignore` que deje fuera `.env` y `datos`). Tu app sigue funcionando mientras tanto, y Claude lo arregla en el mismo chat. Si tenías abierto el permiso de tu servidor, vuelve a pulsar «Publicar».
- Para los informes de fallos, nada. Si quieres ayudar a que se arreglen antes: **Ajustes → Guía → Informes de fallos → «Activar el envío de fallos»**.

### Nuevo

- **Los informes de fallos se activan con un botón.** En la Guía, «Activar el envío de fallos» deja que el hub mande solo, cada diez minutos, los fallos que apunta (también los que ya tenía apuntados) a quien mantiene el hub. Antes de pulsarlo, «Un informe de ejemplo» te enseña todo lo que sale: qué falló y en qué paso, la versión y el sistema; nunca tus carpetas, tus proyectos ni el nombre de tu equipo. Viene apagado, y «Desactivar» lo apaga y borra la llave de tu máquina.
- **El hub ya admite los fallos del estudio** (al arrancar, en un turno, o cuando se queda callado), con la misma lista cerrada y sin texto tuyo: los apunta el estudio 0.19, y salen sólo si activaste el envío.

### Qué cambia en lo que ya usabas

- **El estudio ya no dice «No se pudo arrancar Claude (No such file or directory)» cada pocos mensajes.** Pasaba cuando Claude Code se actualizaba solo justo al empezar un turno. Ahora los turnos del estudio no actualizan Claude por su cuenta y, si no lo encuentran un momento, lo esperan («Esperando a Claude, que se está actualizando») en vez de cortar.
- **Ya no hace falta un código de alta para los informes de fallos.** El campo «Código de alta» y «Mandarlos solos» desaparecen: activar es un solo botón, que además los manda solos. «Darse de baja» pasa a llamarse «Desactivar».
- **Un informe que el servidor no admite ya no frena a los demás**: se aparta y el resto sigue saliendo.
- **Estudio 0.19: una puerta pública para un servicio, sólo con tu sí.** Si tu app necesita un servicio que contesta él mismo en internet con su propio cifrado (por ejemplo, el receptor de datos de un coche), Claude te lo pide con una tarjeta del estudio que dice qué puerto y para qué servicio. Ese servicio corre con condiciones estrictas (sin escribir en disco, sin permisos de administrador, poca memoria) y la puerta se cierra cuando quieras (pulsa «Publicar» o «Quitar del servidor» y pídele a Claude que la cierre) o al quitar la app. Los certificados que ese servicio necesite se generan en tu servidor y la llave privada no sale de allí.
- **Estudio 0.19, más seguro al publicar:** lo que tu app monta del servidor tiene que estar dentro de su código (lo de `./datos` sigue igual); un `.env` que sea un enlace, un `env_file` de fuera, `build.ssh`, un volumen con el nombre de otra app, darle a la app el control de Docker o montar en escritura la carpeta entera de la app ya no se aceptan, y el servidor dice por qué. Y lo que se levanta es exactamente lo que se revisó.

## 0.24.0 — 2026-12-08

### Qué tienes que hacer

- Nada en el hub. Para usarlo hace falta el Puente KVM con «Reuniones para Claude»: al actualizar, ponlo al día y reabre la conversación de Claude del puente para que vea sus herramientas nuevas.

### Nuevo

- **El Claude del Puente KVM puede leer una reunión del Mac, si tú se la das.** En la pantalla del puente, «Darle una reunión a Claude» (o cuando él te la pida) abre la lista de tus reuniones grabadas por el puente: marcas una y qué puede leer —transcripción, resumen o fotos de la pantalla— y «Guardar». Queda compartida hasta que la desmarques, sin volver a preguntarte. El audio no se le da nunca, y Claude sigue sin poder abrir la carpeta de las grabaciones: se la pide al hub, que sólo le da lo que marcaste.

### Qué cambia en lo que ya usabas

- **El secretario lee las reuniones largas enteras**, por páginas: antes se quedaba con las primeras 1500 frases. Mientras una reunión se está procesando, ya no lee la transcripción a medias: te dice que espere a que termine.

## 0.23.0 — 2026-12-08

### Qué tienes que hacer

- Si usas el laboratorio de arquitecturas con el hub en un servidor (o en otra PC) y quieres abrirlo desde la tuya: en su pantalla, pon el laboratorio al día a la 0.2 con «Preparar con Claude» de «Hay una versión nueva»; después, una vez, «Abrirlo desde otro aparato» → «Preparar con Claude». Desde tu PC, los dos piden la terminal remota abierta (pantalla Acceso).

### Nuevo

- **El laboratorio de arquitecturas se abre desde otro aparato.** Con el hub en un servidor, desde tu PC por la red privada: «Abrir el laboratorio» lleva a su segundo puerto, que se publica una vez en tu red privada con «Preparar con Claude» (siempre pidiéndote permiso a cada paso) y por el que sólo entra un aparato dado de alta en el hub. El puerto de esa máquina sigue sin publicarse. Hace falta el laboratorio 0.2.

### Qué cambia en lo que ya usabas

- **«Preparar con Claude» del estudio y del laboratorio también desde otro aparato**, si tienes la terminal remota abierta: la ventana se abre en la máquina del hub y la lanzas tú con Enter desde la terminal web. Con la terminal cerrada, la pantalla te dice por qué no sale y dónde abrirla. Abrir el estudio desde otro aparato sigue sin poderse.

## 0.22.0 — 2026-12-08

### Qué tienes que hacer

- Si usas el estudio: tras actualizar el hub, abre la pantalla Estudio y, en «Hay una versión nueva del estudio», pulsa «Preparar con Claude» para pasar a la 0.17.
- Si te invitaron al laboratorio de arquitecturas: acepta la invitación de GitHub y sigue los pasos de «Nuevo».

### Nuevo

- **Estudio 0.17: «Subir cambios al repo».** Un botón tuyo, en el bloque «Tu repositorio», para subir tus cambios a GitHub cuando quieras. Antes de subir te enseña qué y adónde, y pide tu sí; si algo falla (no hay repositorio, tu cuenta no está conectada, el repositorio tiene cambios que aquí no están) te lo explica y te ofrece ayuda. Claude sigue sin subir nada por su cuenta: ahora, si se lo pides, te dice dónde está el botón.

- **Laboratorio de arquitecturas (opcional, experimental y apagado).** Un simulador para practicar arquitecturas serverless, misión a misión, con un profesor que te las explica usando tu cuenta de Claude. Es para quien tenga acceso a su repositorio, que es privado: si te han invitado, enciéndelo en Ajustes → Guía, «Herramientas opcionales», ve a su pantalla y pulsa «Preparar con Claude». La primera vez te pide la dirección del repositorio que te dieron y comprueba que tu cuenta de git tiene acceso; el hub no guarda contraseñas ni tokens. Escucha en el puerto 8799 (`ARQUITECTURAS_PUERTO` lo cambia).

### Qué cambia en lo que ya usabas

- **Un kit que no se puede clonar falla al momento.** Instalar un kit de un repositorio al que no tienes acceso se quedaba esperando cinco minutos a una contraseña que nadie iba a escribir; ahora falla enseguida y dice que es por acceso.

- **Enter guarda en los cuadros de diálogo.** Al renombrar una ventana (doble clic en el árbol de Trabajo o en una pestaña), escribir el nombre y pulsar Enter cerraba el cuadro como si hubieras pulsado «Cancelar», y la ventana seguía con el título de Claude Code. Ahora Enter guarda, igual que «Guardar». Pasa lo mismo en los demás cuadros que piden un dato o un formulario; si falta un campo obligatorio, el cuadro no se cierra.

## 0.21.6 — 2026-12-04

### Qué tienes que hacer

- Si usas el estudio: tras actualizar el hub, abre la pantalla Estudio y, en «Hay una versión nueva del estudio», pulsa «Preparar con Claude» para pasar a la 0.16.

### Qué cambia en lo que ya usabas

- **Estudio 0.16: una instrucción larga ya no se corta a los 30 minutos.** Mientras Claude siga dando señales, el turno sigue; sólo se corta si lleva 20 minutos sin ninguna (parece atascado) o pasa de 8 horas, y el aviso dice cuál de las dos fue. La pantalla Estudio te ofrecerá la actualización.

## 0.21.5 — 2026-12-03

### Nuevo

- **La portada del repositorio, al día.** El README trae un recorrido animado, un vídeo de 2 minutos, capturas, un diagrama de cómo está hecho y la lista de pantallas completa (faltaban el secretario, el tablero, los talleres, el puente, el estudio y el banco de dictado). Sus imágenes viven en `docs/`.

### Qué cambia en lo que ya usabas

- **Trabajo, en el teléfono: al ocultar la nota, la terminal ocupa su sitio.** Antes la terminal se quedaba con el mismo alto y debajo quedaba un hueco en blanco; ahora baja hasta la barra de abajo y gana filas. Al volver a enseñar la nota, recupera su tamaño.

## 0.21.4 — 2026-12-01

### Qué tienes que hacer

- Si usas el Puente KVM: después de actualizar, abre una conversación nueva con Claude en el puente (o reábrela) para que lea sus reglas nuevas.

### Qué cambia en lo que ya usabas

- **Puente KVM: Claude tiene que mirar la pantalla antes de teclear, y el puente lo exige.** Si desde su último clic o atajo que puede cambiar dónde va lo tecleado (Cmd+F, Esc, cambiar de pestaña, que le des el control) no ha visto la pantalla, el puente no deja que teclee ni que pulse lo que escribe, borra o selecciona (Cmd+A, Enter, Retroceso, pegar…), y le dice que mire. Antes era sólo una regla: con prisa, un Cmd+A que debía ir al buscador cayó en el editor y lo tecleado sustituyó el archivo entero, que el editor guardó solo. Moverse, buscar, copiar y deshacer no lo piden, así que leer apenas se nota.
- Lo que el puente no puede ver: si tocas el Mac con su propio ratón o teclado mientras Claude tiene el control. Para un editor que guarda solo, lo seguro sigue siendo darle a Claude acceso de sólo lectura en ese programa.

## 0.21.3 — 2026-12-01

### Qué tienes que hacer

- Actualizar y, en el puente, **recargar la página** (F5) si la tenías abierta.

### Qué cambia en lo que ya usabas

- **Puente KVM: al usar el Mac desde la pantalla, el puntero del Mac cae donde está tu cruz.** La página apuntaba el tamaño de la pantalla del Mac al abrirse y no lo volvía a mirar; si el Mac medía otra cosa (o el aparato aún no había conectado), el puntero se quedaba por encima de la cruz, más cuanto más abajo, y lo de abajo no se podía seleccionar. Ahora la página dice en qué punto de la imagen estás y el puente lo pasa al tamaño real del Mac.

## 0.21.2 — 2026-12-01

### Qué tienes que hacer

- Nada más que actualizar: el puente se reinicia solo y la conversación de Claude sigue donde estaba.

### Qué cambia en lo que ya usabas

- **Puente KVM: Claude ya no pierde el control del Mac cuando termina un subagente.** Si Claude mandaba a transcribir lo capturado mientras seguía leyendo, al acabar esa transcripción el puente creía que habías cortado el encargo y te devolvía el Mac a mitad de la lectura. Ahora lo conserva hasta terminar el encargo, como con cualquier lectura. Si su Claude apuntó en sus notas «no lanzo subagentes mientras tenga el control», ya puede borrarlo.

## 0.21.1 — 2026-12-01

### Qué tienes que hacer

- Si usas el estudio: después de actualizar, en **Estudio**, acepta su actualización (la 0.15), aunque ya hubieras aceptado la 0.14.

### Qué cambia en lo que ya usabas

- **El estudio 0.14 seguía diciendo «versión 0.13»** y el hub te volvía a ofrecer la actualización aunque ya la tenías. La 0.15 trae lo mismo y dice bien su versión.

## 0.21.0 — 2026-12-01

### Qué tienes que hacer

- Nada. «Editar archivos» viene apagado; si lo quieres, enciéndelo en **Guía → Funciones experimentales**, desde la PC.
- Si usas el estudio: después de actualizar, en **Estudio**, acepta su actualización (la 0.14).

### Nuevo

- **Editar archivos (experimental).** Encendido, la pantalla Archivos funciona como un explorador: abre y edita texto (Ctrl+S), enseña imágenes, sube eligiendo, soltando o pegando una imagen, crea carpetas, renombra y mueve arrastrando. Nunca pisa un archivo ni borra; si el archivo cambió mientras lo editabas, te avisa. No toca llaves, `.git`, los datos del hub ni los proyectos `never`. Desde el teléfono pide además la terminal remota abierta.
- **El estudio acepta cualquier archivo en su chat** (estudio 0.14): .md, .json, PDF, .zip, vídeos… Claude los abre con su nombre, un .zip se descomprime aparte para que lo lea y de un vídeo le llega lo que se oye. Desde 100 MB te pregunta antes de adjuntarlo; el máximo es 2 GB.

### Qué cambia en lo que ya usabas

- Nada mientras no lo enciendas: Archivos sigue enseñando sólo nombres y rutas.
- En el estudio, una foto de más de 10 MB o un audio de más de 25 MB ya no se rechazan: se guardan (el audio grande, sin pasarlo a texto).
- **Modo voz del secretario**: espera 2,2 s de silencio antes de dar por terminado lo que dices (eran 1,3 s y te cortaba al pensar) y acepta hasta 3 minutos seguidos (eran 60 s). Si quieres mandarlo antes, toca el círculo.
- En el teléfono, lo que entendió mientras piensa sale en su propia fila y en pocas líneas: ya no se estira hasta tapar la pantalla.

## 0.20.0 — 2026-11-29

### Qué tienes que hacer

- Después de actualizar, en **Estudio**, acepta su actualización (la 0.13).

### Nuevo

- **El estudio te escucha.** En su chat, un micrófono para dictar y un modo
  voz para hablar con Claude sin tocar nada: te lee lo que contesta y vuelve
  a escucharte. También acepta **audios** (notas de voz, mp3, m4a…): Claude
  recibe lo que dicen, pasado a texto por el dictado del hub en tu máquina.
  Necesita el modelo del dictado descargado.

### Qué cambia en lo que ya usabas

- Nada.

## 0.19.4 — 2026-11-29

### Qué tienes que hacer

- Nada: actualiza como siempre. Después, en **Estudio**, acepta su
  actualización (la 0.12).

### Nuevo

- Nada.

### Qué cambia en lo que ya usabas

- **El estudio 0.12 se lee entero en tema oscuro.** Algunas cajas de las
  páginas que escribe Claude (listas de plantillas o de datos) salían blancas
  con el texto casi blanco. Ahora llevan su propio color de texto, y Claude
  escribe sus estilos con los colores del estudio, que cambian con el tema.

## 0.19.3 — 2026-11-29

### Qué tienes que hacer

- Nada: actualiza como siempre.

### Nuevo

- Nada nuevo.

### Qué cambia en lo que ya usabas

- **«Preparar con Claude» sin pedir permiso ya arranca en el estudio.** La
  orden que deja escrita era tan larga que la ventana la cortaba y, al
  pulsar Enter, se quedaba esperando con `>` en vez de abrir Claude. Ahora
  el encargo va aparte y la orden es corta en todas las ventanas. Si te pasó,
  cierra esa ventana y vuelve a pulsar «Preparar con Claude».

## 0.19.2 — 2026-11-29

### Qué tienes que hacer

- **Si usas el estudio**: tras actualizar el hub, en la pantalla **Estudio**
  sale ahora «Hay una versión nueva del estudio» (la 0.11) → «Preparar con
  Claude» → Enter. Con la 0.19.1 no salía: el número del estudio venía con
  un formato que el hub no sabía comparar.

### Nuevo

- Nada nuevo: la 0.11 del estudio es lo mismo que anunciaba la 0.19.1.

### Qué cambia en lo que ya usabas

- La pantalla **Estudio** vuelve a avisar de la versión nueva.

## 0.19.1 — 2026-11-29

### Qué tienes que hacer

- **Si usas el estudio**, actualízalo a su 0.11 (anunciada aquí como 0.10.1; ver la 0.19.2) como siempre: pantalla
  **Estudio** → «Preparar con Claude» → Enter. Si venías de la 0.18.x, esta
  versión ya lleva todo lo de la 0.19.0.

### Nuevo

- En el estudio, cuando Claude quiere consultar una página o un servicio
  público de internet (un mapa, una tarifa), te pide permiso con un botón
  «Permitir», que vale para ese proyecto.

### Qué cambia en lo que ya usabas

- Los avisos del chat del estudio ya no prometen un «Permitir» que no
  existe: lo que no se permite por seguridad lo dicen en llano, y Claude
  busca otra forma. El mismo aviso repetido sale una sola vez («×3»), y una
  dirección larga ya no se sale del recuadro.

## 0.19.0 — 2026-11-28

### Qué tienes que hacer

- **Si usas el estudio**, actualízalo a su 0.10: en la pantalla **Estudio**
  sale «Hay una versión nueva del estudio» → «Preparar con Claude», y en la
  ventana, Enter. Trae publicar tu app en tu servidor desde su chat, copias
  de seguridad e imágenes en el chat.
- **Si usas el Puente KVM**, después de actualizar recarga su pantalla. Lo
  nuevo del teléfono (avisos de Teams, ver el Mac) se enciende en la pantalla
  **Puente KVM** del hub y en los Ajustes del puente.
- El resto no pide nada: los servicios se reinician solos al actualizar.

### Nuevo

- **Informes de fallos.** Cuando algo falla —al instalar o actualizar, al
  preparar algo con Claude, en una pantalla, un servicio que se cae— el hub
  apunta qué falló y en qué paso, **sin nada tuyo**: ni tus carpetas, ni tus
  proyectos, ni el nombre de tu equipo. Lo ves en la Guía, en «Informes de
  fallos», con el texto exacto que se mandaría. Sólo sale de tu máquina si lo
  mandas tú con «Reportar», y para eso hace falta pegar antes el código de
  alta que te dé quien mantiene el hub. El envío automático existe, pero viene
  apagado.
- **Una página propia cuando algo falla** en vez de «Internal Server Error»,
  que dice en llano qué pasó y dónde está su informe.

- **Puente KVM: avisos de Teams en tu teléfono** (C-0512). El puente mira el
  icono de Teams del Mac y la franja de sus avisos sin tocarlo, y el
  secretario te manda «Algo nuevo en Teams» (sin lo que te escribieron) o «No
  puedo ver tu Mac». Las zonas se marcan en la web del puente (Ajustes →
  «Avisos de Teams en tu teléfono»), y los avisos se encienden en la pantalla
  Puente KVM del hub, en «Avisos al teléfono».

- **Puente KVM: ver el Mac desde el teléfono, sólo para mirar** (C-0512). En
  la pantalla Puente KVM del hub, desde un teléfono dado de alta en Acceso,
  «Ver el Mac» enseña la pantalla del Mac y lo nuevo de Teams; desde allí no
  se toca nada. La primera vez, en la PC, «Preparar con Claude» en «Ver el Mac
  desde el teléfono» publica en tu red privada el puerto del teléfono del
  puente (nunca su web). «Ver el Mac desde el teléfono» se enciende y se
  apaga desde el propio teléfono o en la web del puente (Ajustes), y se
  queda como lo dejes aunque el puente se reinicie o se actualice.

- **Puente KVM: pedirle a Claude que mire, desde el teléfono** (C-0512). En
  «Ver el Mac», «Pedirle a Claude que mire»: «entra a Teams y mira si tengo
  algo», «léeme la agenda». Claude sólo navega (cambia de vista, desplaza):
  no escribe, no pulsa Enter y sólo hace clic en el icono de Teams, así que
  no puede enviar, contestar ni unirse a nada.

- **Puente KVM: avisos antes de cada reunión de Teams** (C-0512). Claude lee
  la agenda de hoy cuando se lo pides, o solo por la mañana a la hora que
  pongas en la web del puente (Ajustes → «La agenda de la mañana»), y el
  secretario te avisa antes de cada reunión con su título (sólo por Web
  Push, nunca por Telegram). Se enciende en la
  pantalla Puente KVM, «Antes de cada reunión de Teams».

- **Puente KVM: de ciertas personas** (C-0512). En la web del puente
  (Ajustes → «De ciertas personas») escribes unos nombres e instalas el
  lector con un botón; el aviso dice «de Ana Pérez», o sólo te avisa de esa
  lista.

- **Publicar una app del estudio en tu servidor, sin salir de su chat**
  (C-0517, con el estudio 0.10). Le dices a Claude «quiero publicarla» o
  pulsas «Publicar» en el estudio, y te guía ahí mismo:
  - si aún no tienes servidor, te dice qué contratar;
  - «Agregar mi servidor» crea su llave y te la enseña con «Copiar» para
    pegarla en el panel de tu proveedor;
  - «Ya la pegué» comprueba que entra;
  - «Publicar en …» es tu sí. Ves cada paso («Instalando Docker», «Levantando
    tu app»…) hasta el enlace de la app publicada.

  Convive con lo que ya tenía tu servidor, y «Quitar del servidor» la saca
  sin borrar sus datos. Sus claves no se guardan en el hub ni en el
  proyecto, y su IP tampoco, salvo en la dirección de prueba si publicas sin
  dominio.

  Cada noche tu servidor guarda una copia de la app, y otra va a tu Google
  Drive o a tu computadora, según elijas. Lo que ya contestaste no se vuelve
  a preguntar, y sirven Ubuntu 22.04, 24.04 y Debian 12.

### Qué cambia en lo que ya usabas

- **Un disparador «antes de cada evento» ya no salta con cada mensaje que
  llega**: sólo antes de cada evento, como decía.

- **«Preparar con Claude», «Resolver con Claude» y «Aplicar a…» te dejan
  elegir cómo trabaja Claude**: «Que me pida permiso» (para cada orden) o
  «Sin pedir permiso», con un aviso de lo que eso supone. Lo que elijas se
  recuerda para la próxima vez, y se cambia también en Ajustes → Guía,
  «Ventanas de Claude». Sin elegir nada, pide permiso, como antes, aunque tu
  Claude esté configurado para aprobar solo (C-0518); ahora también al
  aplicar un kit a un proyecto, que antes no lo hacía.
- **En las dos formas, Claude tiene prohibidas unas cuantas cosas
  peligrosas**: abrir tu máquina a internet con un túnel, leer tus llaves SSH
  y los archivos `.env`, usar `sudo`, borrar con `rm -rf` fuera de la carpeta,
  borrar los datos de Docker (`down -v`), apagar el cortafuegos y `git push`.
  Si lo intenta, falla sin preguntarte. Es una red, no una garantía.
- **«Sin pedir permiso» no sale** en un proyecto con guardrail `never`, ni para preparar la red privada (Acceso) o el teléfono del Puente
  KVM, que cambian lo que tu máquina deja ver a la red: ahí se dice por qué.
- **Actualizar ya no se para por lo opcional.** Si el asistente no se pone al
  día, o el canal, los encargos o el secretario no arrancan después, se dice,
  se apunta y la versión se instala igual. Sólo la paran la web y el muestreo.
- **«Resolver con Claude»** en Actualizaciones cuando algo frena (cambios sin
  guardar, una actualización que falló o que no se puede lanzar desde la
  pantalla), en vez de pedirte que abras una terminal.
- **Un servicio parado se arranca con un botón** en Máquina, en vez de con una
  orden que había que escribir.
- Al terminar, cada encargo de «Preparar con Claude» le pide a Claude que diga
  cómo fue con una orden de cierre: si elegiste que te pida permiso, verás que
  te lo pide para ella.

## 0.18.9 — 2026-11-28

### Qué tienes que hacer

- Nada: el secretario se reinicia solo al actualizar.

### Qué cambia en lo que ya usabas

- **El secretario ve tu configuración de Acceso:** los nombres por los que
  se entra, si Tailscale está conectado y lleva al hub, y qué aparatos están
  dados de alta. Antes te pedía que le describieras la pantalla.

## 0.18.8 — 2026-11-28

### Qué tienes que hacer

- Si usas el estudio: en su pantalla del hub, «Preparar con Claude» para
  pasar a la 0.9.

### Qué cambia en lo que ya usabas

- **El estudio pasa a la 0.9.**
  - Se acabó el «ejecutando una orden» que duraba hasta el plazo de 30
    minutos.
  - Mientras Claude trabaja se ve qué está haciendo, con sus palabras, desde
    cuándo y los pasos que ya hizo.

## 0.18.7 — 2026-11-27

### Qué tienes que hacer

- Nada: tras actualizar, «Preparar con Claude» ya abre su ventana.

### Qué cambia en lo que ya usabas

- **«Preparar con Claude» ya no dice «se pegó pero no llegó a verse en el
  panel».** El encargo del estudio era más largo que la pantalla de una
  ventana recién abierta, y el hub no lo veía entero aunque estaba escrito.
  Ahora lo encuentra también en lo que sube por arriba, y espera un poco más
  a las terminales que tardan en arrancar.

## 0.18.6 — 2026-11-27

### Qué tienes que hacer

- Si usas el estudio: en su pantalla del hub, «Preparar con Claude» para
  pasar a la 0.8.

### Qué cambia en lo que ya usabas

- **El estudio pasa a la 0.8, probada con el Claude real.**
  - La app de prueba sigue abierta cuando Claude termina su turno, así que
    «↗ Abrir la app de prueba» ya funciona.
  - Si Claude perdió la conversación, por ejemplo una de hace más de un mes,
    el proyecto sigue en una nueva y no se queda roto.
  - En una WSL sin las librerías del navegador, las capturas salen con el
    Edge o el Chrome de Windows.

## 0.18.5 — 2026-11-27

### Qué tienes que hacer

- Si usas el estudio: en su pantalla del hub, «Preparar con Claude» para
  pasar a la 0.7.

### Qué cambia en lo que ya usabas

- **El estudio pasa a la 0.7, probada con el Claude real** en un proyecto
  nuevo y en uno que viene de una versión anterior. Claude lee el método
  del estudio, que antes tenía negado; se frena mucho menos al montar el
  entorno y las capturas; y no pide `sudo` ni instalar Docker. Los commits
  funcionan aunque tu máquina no tenga autor de git, y al actualizar, el
  estudio se reinicia solo.
- **Sin systemd, «Preparar con Claude» cierra la ventana del estudio viejo**
  antes de arrancar el nuevo, para que no choquen por el puerto.

## 0.18.4 — 2026-11-27

### Qué tienes que hacer

- Si usas el estudio: en su pantalla del hub, «Preparar con Claude» otra vez
  para pasar a la 0.6.

### Qué cambia en lo que ya usabas

- **El estudio pasa a la 0.6.** Tras actualizarlo, Claude ya no pierde la
  orden para dejarte tarjetas. Si falta `python3-venv`, crea el entorno con
  `uv`, sin pedirte la contraseña de administrador. Y puede instalar el
  navegador de las capturas sin frenarse.

## 0.18.3 — 2026-11-27

### Qué tienes que hacer

- Si usas el estudio, abre su pantalla en el hub. Si dice «Hay una versión
  nueva del estudio», pulsa «Preparar con Claude».

### Qué cambia en lo que ya usabas

- **El estudio pasa a la 0.4.** Claude ya no se frena al preparar un
  proyecto Python (entorno, `pip`, `manage.py`) o Node. Si pide una orden
  que no tiene permitida, el chat la enseña con un botón «Permitir», en vez
  de pedirte editar archivos de configuración.

## 0.18.2 — 2026-11-27

### Qué tienes que hacer

- Si usas el estudio, abre su pantalla en el hub: si dice «Hay una versión
  nueva del estudio», pulsa «Preparar con Claude».

### Qué cambia en lo que ya usabas

- **Crear un proyecto en el estudio ya funciona.** Daba «Origen no
  admitido». El kit pasa a la 0.3.
- **El hub avisa cuando el estudio que corre es más viejo que el publicado**,
  y «Preparar con Claude» lo actualiza y lo reinicia.

## 0.18.1 — 2026-11-27

### Qué tienes que hacer

- Nada.

### Qué cambia en lo que ya usabas

- **El estudio se instala aunque Claude Code no esté en una de sus carpetas
  de siempre.** Su kit pasa a la 0.2: el instalador no veía un Claude Code
  que sólo estaba en el PATH y decía que faltaba.

## 0.18.0 — 2026-11-27

### Qué tienes que hacer

Nada obligatorio. Lo que sí conviene:

- **Estudio:** si en su pantalla sale «No contesta», pulsa «Preparar con
  Claude».
- **Acceso:** si al entrar desde el móvil te dice que su archivo está mal
  escrito, pulsa «Arreglarlo».
- **Asistente** (no el secretario): pulsa «Limpiar» en su chat para que lea
  sus instrucciones nuevas sobre Acceso y el estudio.
- **Si quieres que el secretario clone él una lista de repos**, marca ese
  comando en tu `comandos.yml` con `ejecutable: true` y `crea: "{repo}"` (la
  carpeta que crea, relativa a donde lo corres). Sólo lo decides tú: el hub
  no escribe ese archivo. Si las credenciales de git no le llegan al
  servicio del secretario, lo verás en su informe la primera vez.

### Nuevo

- **El kit `estudio` ya está en el catálogo de kits**, así que el estudio se
  puede instalar en cualquier equipo, no sólo en uno donde ya estaba.
- **El secretario usa tus comandos preparados** (los de Archivos, como
  «Clonar repo»). Los ve antes de decirte que no hay un script, y te deja uno
  escrito sin Enter en una ventana nueva —con una lista, todas las órdenes en
  una sola línea—, con el enlace a esa ventana.
- **Clonar una lista de repos él mismo.** Le das los nombres y la carpeta, y
  en Pendientes ves cada orden exacta antes de aprobarla; si apruebas pasados
  15 minutos, no la corre. Va de uno en uno, salta los que ya estaban sin
  tocarlos, comprueba que cada uno quedó como repo de git y te deja en el
  chat cuáles salieron, cuáles ya estaban y cuáles fallaron con su error.
  Sólo con los comandos que marcaste `ejecutable`, hasta 30 de una vez y
  nunca en un proyecto con guardrail `never`.

- **Detener al secretario mientras contesta.** El botón de enviar del chat
  pasa a ser **Detener** (el cuadrado) mientras te contesta, en su pantalla,
  en el panel, en el modo monitor y en el teléfono; en el modo voz sale un
  botón **Detener** junto a «Pausar». Para entre herramientas: lo que ya hizo
  queda hecho, y lo que pidió permiso sigue en Pendientes hasta que lo
  apruebes o lo rechaces. Su respuesta queda con lo que llevaba escrito,
  «Detenido.» y qué hizo antes de parar. Si ya había terminado, te lo dice.
- **Acceso se prepara con botones.** «Preparar con Claude» abre una ventana
  con el encargo escrito para publicar el hub en tu red privada; «Usar este
  nombre» guarda el nombre de la máquina que da Tailscale; «Arreglarlo»
  reescribe bien un archivo de acceso mal escrito. Paso a paso en
  `conocimiento/10-mas-pantallas.md`.
- **El secretario lee el manual del hub** (`conocimiento/`) antes de
  explicarte cómo se hace algo en él: qué botón y en qué pantalla.
- **Descargar un modelo del dictado desde su menú.** Un modelo que no está
  en la máquina se lee «— sin descargar» y trae «↓ Descargar (≈1,6 GB)»: baja
  en segundo plano, de uno en uno, y al acabar queda elegible sin elegirse
  solo. Si falla, el menú dice por qué en una frase. El preciso (turbo) sólo
  se ofrece si hay GPU.

### Qué cambia en lo que ya usabas

- **`/estudio` sin contestar ya no da comandos que escribir.** Enseña sus
  pasos —el kit en esta máquina, si hay systemd de usuario, si contesta—
  marcados como hechos o por hacer, y «Preparar con Claude» abre una ventana
  con Claude y el encargo escrito: trae el kit del catálogo, lo instala, lo
  arranca y comprueba que contesta, pidiéndote permiso para cada paso. Lo
  lanzas tú con Enter. Si ya estaba instalado y no contesta, la misma ventana
  lo arranca y te dice por qué no contestaba. Se ofrece sólo desde la PC
  donde corre.
- El asistente también lo prepara: `hub preparar estudio`, y `hub
  componentes` cuenta sus pasos si está encendido. Para que lo sepa, en su
  chat, «Limpiar».
- **El secretario sabe guiarte en cada pantalla** con lo mismo que dice la
  Guía: qué pulsar y qué verás. En el estudio, «Guíame» te lleva paso a paso
  por «Preparar con Claude» sin darte comandos.
- «Abrir terminal aquí» y los comandos de Archivos funcionan igual.
- Con algo escrito o adjunto, el botón sigue siendo **Enviar** aunque esté
  contestando: lo que mandes espera su turno, como siempre.
- **Acceso ya no da un error 500 con su archivo mal escrito.** Un `hosts`
  escrito como texto suelto, con un comodín o un archivo que no se lee hacían
  fallar «Generar el QR». Ahora la pantalla dice qué le pasa, enseña cómo
  quedará y lo reescribe con **«Arreglarlo»**, guardando el anterior al lado.
  Mientras tanto, al hub se sigue entrando desde la propia PC.
- **Sin el nombre de la red privada, Acceso no genera un QR que no funciona.**
  Antes salía un QR a `127.0.0.1`, que ningún móvil abre. Ahora dice qué
  falta y lo resuelve con botones: **«Preparar con Claude»** deja escrito el
  encargo para publicar el hub en tu red privada (`tailscale serve`; lo lanzas
  tú con Enter) y **«Usar este nombre»** guarda el nombre que da Tailscale.
  Sin escribir comandos ni editar archivos. Una IP, un `https://` o un puerto
  en la lista de nombres se señalan y no se usan para el QR.
- Los avisos de «el hub no acepta el nombre» y «este aparato no está dado de
  alta» mandan a los botones de Acceso en vez de a editar un archivo.
- El secretario nunca te propondrá abrir el puerto, escuchar en `0.0.0.0` ni
  un enlace con la IP de Tailscale para entrar desde otro aparato.

## 0.17.0 — 2026-11-27

### Qué tienes que hacer

- Nada, si no usas el estudio. Si lo usas, enciéndelo en **Ajustes → Guía**,
  «Herramientas opcionales».

### Nuevo

- **El estudio, como herramienta opcional.** El estudio es una web aparte
  (del kit `estudio`) donde alguien que no programa habla con Claude Code y
  revisa su aplicación. Viene apagado; encendido, sale en el menú (Agentes, o
  Herramientas en la interfaz nueva) y su pantalla, `/estudio`, dice si
  contesta y con qué versión, qué proyectos tiene, cuántas cosas te espera
  cada uno y si Claude está trabajando. «Abrir el estudio» y «Abrir» en cada
  proyecto lo abren en una pestaña aparte, y sólo desde la PC donde corre. Si
  no contesta, dice cómo se instala y se arranca. El hub no le manda nada:
  sólo le pregunta. Todo, en `conocimiento/16-estudio.md`.
  El kit `estudio` todavía no está en el catálogo público: hasta que lo
  esté, la herramienta sólo sirve en un equipo donde ya esté instalado.

### Qué cambia en lo que ya usabas

- Nada. El Puente KVM le pregunta igual que antes, ahora por el mismo
  cliente que el estudio.
- Si `secretario.yml` no tiene la forma `clave: valor` (por ejemplo, una
  lista con guiones o una frase suelta), el secretario ya no se cae al leerlo:
  sigue con lo de fábrica y lo dice en su registro.
- Publicar (`scripts/publicar.sh`) corre también las pruebas de navegador y
  no publica si alguna falla o se salta.

## 0.16.0 — 2026-11-26

El Puente KVM escribe en la misma ventana en la que leyó, sin mover la región
del editor en cada trabajo, y tiene un apartado de permisos para elegir qué
hace Claude sin preguntarte.

### Qué tienes que hacer

- Actualiza. Si usas el Puente KVM, en su pantalla, «Reabrir la conversación
  de Claude» para que lea sus instrucciones nuevas.

### Nuevo

- **Puente KVM: «Permisos de Claude», en Ajustes.** Eliges qué casillas salen
  ya marcadas al dar el control (hoy, las correcciones pequeñas sin
  aprobación). En el diálogo se ven siempre y las puedes quitar para ese
  encargo, y **«Trabajo delicado: pregúntame todo»** las desmarca todas.
  Ejecutar nada en el Mac, guardar o escribir un documento nuevo sin tu
  aprobación no entran nunca.

### Qué cambia en lo que ya usabas

- **Puente KVM: el cambio se escribe en la zona que se leyó.** Antes, una
  lectura hecha en otra ventana no se podía escribir y había que mover la
  región del editor en Ajustes. Ahora cada lectura recuerda su zona, y la
  pantalla la recuadra mientras trabaja. Lo escrito fuera de la región de
  Ajustes siempre espera tu aprobación: los atajos son los del programa que
  calibraste.

## 0.15.0 — 2026-11-25

El Puente KVM puede escribir correcciones pequeñas sin una aprobación por
cada una, y guarda mediciones de uso (sin nada de lo que escribes ni lees)
que puedes mandar a quien te ayuda con él.

### Qué tienes que hacer

- Actualiza. Si usas el Puente KVM, en su pantalla, «Reabrir la conversación
  de Claude» para que lea sus instrucciones nuevas.

### Nuevo

- **Puente KVM: correcciones pequeñas sin pedirte aprobación.** Al pulsar «Dar
  el control a Claude», el diálogo trae una casilla (desmarcada siempre):
  durante ese encargo, lo que quepa en **20 líneas y 1 500 caracteres en
  total** se escribe sin tu clic. Un documento nuevo, o un cambio que quite
  más de la mitad del documento, sigue esperando tu aprobación. La pantalla dice cuánto lleva, cada cambio así
  lleva la placa «aprobado por tu permiso», y al volver el control te dice
  cuántas correcciones escribió sin pedirte. Guardar sigue siendo tuyo.
- **Puente KVM: «Mediciones de uso», en Ajustes.** Guarda cuánto tarda cada
  cosa, cuántas veces pasa y si salió bien o mal: nunca lo que escribes, lo que
  se lee, nombres de documentos ni la pantalla. Se queda en tu máquina (30
  días). «Preparar para enviar» te da un .zip que puedes abrir y mirar antes de
  mandarlo por donde quieras; «Borrar mediciones» lo vacía.

### Qué cambia en lo que ya usabas

- **Puente KVM: una escritura larga ya no se corta a los 30 minutos.** Claude
  Code corta cualquier herramienta que pase 30 minutos sin contestar, y
  escribir un documento de casi 2 000 líneas tarda más. Ahora la herramienta
  contesta «sigue en marcha» a los 10 minutos, el puente acaba la escritura
  solo y el control vuelve a ti al terminar. Si se te cortó una, el documento
  quedó a medias y sin guardar: vuelve al archivo guardado y pide repetirla.
- **Puente KVM: las mediciones vienen encendidas.** Si no las quieres, apágalas
  en Ajustes → «Mediciones de uso»; nada sale de tu máquina sin que tú lo
  mandes.

## 0.14.1 — 2026-11-25

### Qué tienes que hacer

- Actualiza. Si usas el Puente KVM, en su pantalla, «Reabrir la conversación
  de Claude».

### Qué cambia en lo que ya usabas

- **Puente KVM: terminar el turno ya no corta una escritura en marcha.** Con
  la 0.14.0, si Claude lanzaba una escritura larga, te avisaba del progreso y
  terminaba su turno, el puente le quitaba el control y el tecleo se cortaba a
  mitad del documento. Ahora el control vuelve a ti **cuando acaba la
  escritura** (o la lectura). Parar, «Retomar el Mac» y «Usar el Mac desde
  aquí» la siguen cortando en el acto. Si se te cortó una, el documento quedó
  a medias y sin guardar: vuelve al archivo guardado (Archivo → Revertir) y
  pídele a Claude que la repita.

## 0.14.0 — 2026-11-25

El Puente KVM deja que Claude termine un encargo entero sin perder el control,
espera a que el vídeo del JetKVM se ponga al día antes de leer, y «Usar el Mac
desde aquí» le quita el control a Claude.

### Qué tienes que hacer

- Actualiza. Si usas el Puente KVM, en su pantalla, «Reabrir la conversación
  de Claude» para que lea sus instrucciones nuevas.

### Nuevo

- **Puente KVM, Ajustes → «Retraso del vídeo (ms)»**, junto a «Pausa entre
  teclas» (3000 de fábrica). El vídeo del JetKVM llega 1-2 s tarde; tras cada
  tecla, el puente espera hasta ese tiempo a **ver** el cambio. Si una lectura
  avisa de que tardó cerca del tope, súbelo.

### Qué cambia en lo que ya usabas

- **Puente KVM: el control dura todo el encargo.** Antes volvía a ti al
  terminar cada lectura o escritura, y un encargo de dos párrafos se quedaba en
  el primero. Ahora vuelve cuando Claude termina su turno o te pregunta algo,
  y también con Parar, «Retomar el Mac», a los 10 minutos sin actividad o al
  cerrarse Claude Code. Si lo interrumpes con Esc, vuelve con tu mensaje
  siguiente. La pantalla dice «Claude sigue con el control hasta que termine
  el encargo»: no toques el Mac hasta que vuelva.
- **Puente KVM: «Usar el Mac desde aquí» le quita el control a Claude**, sin
  pulsar antes «Retomar el Mac». Lo que Claude estuviera haciendo se corta en
  su siguiente tecla.
- **Puente KVM: leer ya no da la primera página vieja.** Antes, con el vídeo
  retrasado, la primera página podía salir de antes de subir al principio
  (faltaban las primeras líneas) y una lectura podía cortarse antes del final.
  Leer tarda unos 3 s más al terminar.
- **Puente KVM: la calibración del teclado explica «Latinoamericano ISO»**: el
  tipo de teclado que el Mac le asigne al JetKVM da igual mientras no cambie
  después de calibrar.

## 0.13.0 — 2026-11-25

La calibración del teclado del Puente KVM ya no pide DBeaver ni ningún
programa concreto: se mide en un TextEdit y se comprueba en el programa donde
escribes tus consultas.

### Qué tienes que hacer

- Actualiza. Si usas el Puente KVM, en su pantalla, «Reabrir la conversación
  de Claude» para que lea sus instrucciones nuevas.

### Qué cambia en lo que ya usabas

- **Puente KVM: calibrar el teclado va en dos partes.** Primero, en un
  **TextEdit vacío** (texto normal, comillas inteligentes y corrección
  automática apagadas), su Claude pulsa cada tecla, una línea numerada por
  tecla, y lee lo que sale. Después, en el programa donde **escribes tus
  consultas** —el que uses, con SQL Server o PostgreSQL—, teclea una consulta
  que no lee ninguna tabla, la ejecutas tú y con sus huellas se verifica. Si el
  TextEdit tenía las comillas inteligentes encendidas o tu teclado no da
  cifras en la fila de números, te lo dice en vez de medir mal. Al final
  sigues pulsando «Usar» en Ajustes → Teclado.

## 0.12.0 — 2026-11-25

El Puente KVM teclea bien en un Mac con cualquier teclado: si el Mac usa uno
que el puente no trae (el latinoamericano, por ejemplo), su Claude lo mide en
el propio Mac y lo comprueba antes de usarlo. El dictado entiende mejor tu
voz y tus palabras, y la barra de la terminal en el teléfono cabe en una línea.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- **Si usas el Puente KVM**, la actualización lo reinicia si está libre; si
  estaba ocupado, su pantalla te lo ofrece con «Reiniciar el puente». Después,
  «Reabrir la conversación de Claude», para que su Claude tenga las
  herramientas nuevas.
- **Si en el Mac `< > { } [ ]` salen cambiados**, pídele a su Claude que
  calibre el teclado (skill `calibrar-teclado`): teclea en una pestaña de
  script vacía, te pide que ejecutes una consulta que sólo calcula huellas, y
  al final pulsas **«Usar»** en Ajustes → Teclado del Mac.

### Nuevo

- **Puente KVM: calibrar el teclado del Mac.** Hasta ahora sólo sabía teclear
  para «U.S.» y «Español - ISO»; con otra fuente de entrada, los símbolos
  salían cambiados. Ahora su Claude pulsa cada tecla del Mac en una pestaña
  vacía, lee lo que sale y arma la tabla, y una consulta que ejecutas tú
  confirma con huellas, fila a fila, que cada carácter sale exacto. Sólo una
  medida comprobada se puede elegir, y la eliges tú.

- **Eliges qué Whisper transcribe tu dictado**, en la flechita pegada al
  micrófono de la terminal y del Tablero (en el teléfono, en el «⋯» de la
  barra de la terminal, «Modelo del dictado») y en el chat del secretario:
  «Ligero» (el de siempre), «Preciso» (large-v3-turbo en la GPU: medido con una voz real, la
  mitad de errores por unas centésimas de segundo más) o «Apagado» (suelta la
  memoria de la GPU; el dictado sigue, más lento, por la CPU). Sólo se
  ofrecen los modelos ya descargados, y nada cambia tu elección.
- **El dictado conoce tus palabras**: se le da a Whisper una lista de
  términos (Claude, commit, worktree, Tailscale, SQLite… y los nombres de tus
  proyectos), y escribe bien los nombres propios y técnicos que antes
  confundía. La lista es tuya: `python -m hub.banco_dictado glosario
  --sembrar` la deja en `voz/glosario.txt` para que la edites. Sólo se usa
  con tu dictado, no con audios de otras personas.

### Qué cambia en lo que ya usabas

- **Dictar es un micrófono en todo el hub.** En Trabajo, Tablero y
  Orquestador el botón «Dictar» pasa a ser el icono del micrófono, como en el
  chat; mientras graba enseña un cuadrado de parar y los segundos. Igual en
  la interfaz de siempre y en la nueva.
- **Trabajo: la barra de encima de la terminal cabe en una línea**, también
  en la interfaz de siempre. En el teléfono quedan el selector (que ahora es
  el nombre de lo que ves y ya no ocupa una fila aparte), el micrófono y un
  «⋯»; la terminal gana alto y empieza más arriba. En el PC quedan fuera la
  letra, «Nota», el micrófono con su modelo y el «⋯». Dentro del «⋯»: la
  letra y la nota (en el teléfono), «Conversaciones anteriores», «Reabrir al
  encender» (lo que era «↻ Persistente», ahora un interruptor; un slot
  persistente lleva un icono de encendido junto a su nombre), «Pantalla
  completa», el reparto y «Ajustar a tmux». Las columnas ya no son un número
  suelto en la barra: si tmux tiene más de las que se ven, sale un aviso
  sobre la terminal con su botón «Ajustar». Ese aviso y los mensajes de la terminal
  (conectando, grabando, dictado escrito…) flotan sobre su esquina de arriba
  en vez de ocupar una fila, y se quitan tocándolos.
- **El selector de Trabajo en el teléfono ya navega desde un slot sin
  ventana.** Antes, en esa pantalla, elegir otro sitio no hacía nada.
- **Trabajo en el teléfono: cada ventana se llama igual que en el escritorio.**
  Las pestañas de un slot salían con el nombre del slot o de la sesión en
  vez de lo que hace cada una; ahora dicen lo mismo que el árbol: el nombre
  que tú le pusiste o, si no, el título de la conversación. Y lo que
  renombras se ve también en el árbol, no sólo en la pestaña. El selector
  de arriba elige ventanas («slot › ventana»), deja los slots sin ventana
  juntos al final y tiene un solo «+ Slot nuevo…» en lugar de uno por
  proyecto.
- **Puente KVM: sabe al momento si el Mac está en reposo.** El JetKVM se lo
  dice por el USB: la placa de arriba pone «Mac en reposo» y el panel lo
  avisa con «Despertar el Mac». El aviso de conexión ya no se queda en
  pantalla hasta recargar: se va solo en cuanto vuelve la imagen. Y
  **«Reconectar»** está siempre en el panel, junto a «Despertar el Mac» (antes
  sólo en Ajustes o cuando fallaba); con una reunión grabándose no reconecta,
  para no cortar su sonido.
- **Puente KVM: Opción+X no se pulsa nunca al teclear.** En DBeaver para Mac
  es «Ejecutar script», y el puente la usaba para escribir `≈` y `∑`. Ni su
  Claude ni tu «Pegar texto» la pulsan; un texto que la necesite no se
  teclea y te dice qué carácter. Puedes añadir más teclas en Ajustes →
  «Teclas que el puente nunca pulsa al teclear».
- **Puente KVM: un cambio aprobado se comprueba entero antes de la primera
  tecla** con el teclado del Mac: si un carácter no se puede escribir, no se
  escribe nada en vez de quedarse a medias.

## 0.11.0 — 2026-11-22

Más personajes para el secretario: cuatro gatos y cuatro amigos nuevos (un
ajolote, una capibara, un búho y una nutria), con sus poses.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- Si quieres uno de los nuevos, elígelo en la pantalla del secretario,
  **Ajustes → Personaje**, con «Usar este».

### Nuevo

- **Gatos y otros amigos para el secretario.** En Ajustes → Personaje, dos
  grupos nuevos: «Gatos» (el gatito naranja con cascabel, el negro de moño,
  el siamés con audífonos y el que se asoma desde su caja) y «Otros amigos»
  (el ajolote con su libretita, la capibara con su mandarina, el búho de
  lentes y la nutria con su piedrita). Cada uno con sus poses para escuchar,
  pensar, buscar, anotar, hablar, esperar tu sí, celebrar y dormir.

### Qué cambia en lo que ya usabas

Nada: el personaje que tenías elegido sigue igual.

## 0.10.0 — 2026-11-22

Usar el Mac desde el Puente KVM va como en la web del JetKVM: la pantalla es
su vídeo tal cual y el puntero responde antes. Su Claude gasta menos al leer
y al revisar lo que escribe, y el secretario avisa de un compromiso media
hora antes también cuando se lo apuntas tú.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).

- **Si usas el Puente KVM**, la actualización lo reinicia si está libre; si
  estaba ocupado, su pantalla te lo ofrece con «Reiniciar el puente». Después,
  «Reabrir la conversación de Claude» (el mismo aviso o el menú de la
  conversación), para que Claude use la forma nueva de leer. Recarga su
  pantalla (Ctrl+Shift+R) para ver el vídeo nuevo.

### Nuevo

- **Puente KVM: usar el Mac desde la pantalla del puente va como en la web
  del JetKVM.** La imagen es ahora el vídeo del aparato tal cual, a los
  fotogramas que mande (antes, unas 12 imágenes por segundo recomprimidas en
  tu PC), y el puntero responde antes; el puente, además, gasta menos CPU.
  Con el Mac simulado, o en un navegador que no sabe decodificar el vídeo,
  sigue por imágenes como antes. `/panel?medir=1` enseña cuántos fotogramas
  se pintan y el retraso del puntero.

### Qué cambia en lo que ya usabas

- **Puente KVM, el puntero** llega siempre a donde paras el ratón (antes
  podía quedarse corto si lo movías rápido), y reiniciar el puente con el
  vídeo abierto ya no espera unos segundos a que se cierre.
- **Puente KVM, menos gasto de Claude al leer y al revisar:** al transcribir
  un documento, Claude guarda una página y mira la siguiente en el mismo
  paso; al recorrer una hoja o una web larga, a partir de la segunda página
  sólo recibe lo nuevo; y al revisar un cambio ya escrito, sólo la franja que
  cambió (entera si no cambió nada, si se movió la vista o si la pide). Lo
  que ves en la pantalla del puente y lo que se teclea en el Mac no cambian.
  Para que Claude lo use, reabre su conversación después de actualizar.
- **Puente KVM, «Nueva conversación»:** si no se puede preparar la orden de
  Claude, lo dice y deja la conversación que tenías abierta, sin apuntar una
  nueva vacía en la lista.

- **Secretario, recordatorios:** un compromiso que le apuntas o le mueves con
  plazo pero sin decir cuándo avisarte te avisa **media hora antes** del plazo
  (si es sólo un día, esa mañana a las 9), como ya hacía con lo que sale de tus
  chats; antes te avisaba justo a la hora del plazo. Al moverlo, el aviso
  conserva la antelación que tenía, y un plazo que ya pasó no te suena de golpe.

## 0.9.0 — 2026-11-20

El Puente KVM despierta el Mac y lleva el jiggler con un botón, pega con los
acentos del teclado español y, al actualizar, se reinicia con botones en vez de
comandos; su Claude ya sólo carga lo del puente y gasta menos. Y desde el hub
se puede contar un fallo o una idea a quien lo mantiene.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).

- **Si usas el Puente KVM**, la actualización lo reinicia si está libre. Si
  estaba ocupado, Actualizaciones lo dice: abre su pantalla y, **esta vez**,
  reinícialo con el comando que enseña su aviso (el puente de antes de esta
  versión aún no tiene el botón); desde la siguiente ya es un botón.
  **Después de reiniciarlo**, reabre la conversación de Claude (el aviso de
  arriba → «Reabrir la conversación de Claude», o el menú de la conversación
  → «Reabrir»), para que Claude tenga las herramientas nuevas. Reábrela
  después de reiniciar el puente, no antes: si no, se abre como hasta ahora,
  con tus conectores y skills personales.

- **Si el Mac está en español de España**, en la pantalla del puente elige
  «Español - ISO» junto a «Pegar texto»: con el teclado equivocado, los
  acentos salen como símbolos raros.

### Nuevo

- **Grabar una reunión del Mac con un botón (Puente KVM).** «Estoy en reunión»
  en la pantalla del puente graba lo que suena en el Mac y su pantalla (tu voz
  no: el JetKVM no tiene micrófono), y al pararla aparece en Reuniones y se
  procesa sola en unos minutos. Hace falta el firmware 0.5.9 o posterior del
  JetKVM y elegir en el Mac su salida USB (Sonido → Salida); los pasos, en la
  ayuda del Puente KVM.
- **Despertar el Mac y el jiggler (Puente KVM).** Bajo la imagen del Mac,
  «Despertar el Mac» lo saca del reposo (como «Intentar despertar» de la web
  del JetKVM) y dice si volvió la imagen; «Jiggler» lo enciende y lo apaga con
  «Frecuente, cada 30 s», para que el Mac no se bloquee ni te ponga «ausente».
  Claude puede ponerle horario («de 9 a 18 entre semana», con tu zona horaria)
  si se lo pides, y despertar el Mac si le das el control. El jiggler lo hace
  el JetKVM: sigue aunque cierres el puente.
- **Contar un fallo o una idea desde el hub.** En Actualizaciones (y en
  Ajustes, con la interfaz nueva) está «Contar un fallo o una idea»: eliges si
  es un fallo o una idea, lo cuentas y ves entero lo que va a salir, con la
  versión del hub y lo justo del equipo (sin rutas, usuario ni nombres; los
  puedes quitar). «Abrir en GitHub» te lleva al formulario de incidencias del
  repositorio de donde instalaste el hub, ya relleno, y lo envías tú con tu
  cuenta; el hub no manda nada por su cuenta. Lo que se envía a GitHub es
  público. Sin GitHub detrás, «Copiar el texto» y lo mandas por donde quieras.
  Desde la pantalla del Puente KVM, «Avisar de un fallo del puente».
- **Cuatro pingüinos nuevos para el secretario.** En su pantalla, Ajustes →
  Personaje, un grupo nuevo «Pingüinos»: el pingüinito con bufanda, el de la
  taza caliente, el de pajarita y el que va en su trocito de hielo. Como los
  demás dibujados, con su pose para escuchar, pensar, buscar, anotar, hablar,
  esperar tu sí, celebrar y dormir.

### Qué cambia en lo que ya usabas

- **Puente KVM, usando el Mac desde su pantalla:** un clic en la imagen del Mac
  se lleva el teclado aunque estuvieras escribiendo en la terminal de Claude
  (antes seguía yendo a Claude hasta pulsar «Pantalla grande»); y la rueda del
  ratón mueve como en la web del JetKVM (con un touchpad iba lentísima).
- **Puente KVM, pegar texto en el Mac:** se elige el teclado del Mac junto a
  «Pegar texto» («U.S.» o «Español - ISO»), y tras pegar algo con acentos te
  dice con cuál se tecleó: si no es el del Mac, los acentos salían como
  símbolos raros. Con «U.S.» ya se pegan las comillas “ ”, las rayas — y el
  resto de lo que se copia de una respuesta de Claude (antes no se pegaba
  nada). Si tu Mac está en español de España, elige «Español - ISO».
- **Puente KVM, terminal de Claude:** lo que seleccionas con el ratón se copia
  al portapapeles de la PC (y de ahí, «Pegar texto» lo lleva al Mac). Ctrl+C
  justo después de seleccionar ya no interrumpe a Claude; para eso, Esc.
- **Puente KVM, tras actualizar: botones en vez de comandos.** Si la
  actualización no pudo reiniciar el puente (estaba ocupado), Actualizaciones
  lo dice con un enlace al Puente KVM, y en su pantalla el aviso de arriba
  trae dos pasos: «Reiniciar el puente» y «Reabrir la conversación de Claude».
  Si está ocupado, el botón dice por qué y no lo corta; ni el botón ni la
  actualización lo reinician mientras tienes abierto «Usar el Mac desde aquí»
  en su pantalla, aunque no estés moviendo nada. Si Claude está trabajando
  (o, recién reiniciado el puente, no se sabe si lo estaba), reabrir o abrir
  otra conversación te pregunta antes de cortarlo. Sin systemd, el aviso sigue
  diciendo el comando. La primera vez, si el puente sigue con el programa de
  antes de esta versión, el aviso también dice el comando: reinícialo así esa
  vez y desde la siguiente ya son botones.
- **Puente KVM, la terminal de Claude sólo carga lo del puente.** Ya no carga
  tus conectores, skills, agentes ni plugins personales: gasta menos en cada
  llamada (cuanto más tengas puesto en tu Claude Code, más se nota) y lo que
  lee del Mac no tiene otro camino para salir. De tus ajustes de Claude Code
  se sigue llevando el modelo, el esfuerzo, la interfaz, la barra de estado,
  los avisos al teléfono, lo que tengas prohibido y lo que te pregunta. La
  terminal del puente ya no sale en el control remoto de Claude, aunque lo
  tengas encendido: es otra forma de manejar una sesión que ve el Mac de otro.
  **Una excepción:** si tus ajustes de Claude Code dicen cómo autenticarse
  (`apiKeyHelper`, `env` u otra forma), el puente los carga para poder
  arrancar y sólo deja fuera tus servidores MCP y lo que sincronizas de
  claude.ai (skills y plugins). Con «Sin pedir permisos», Claude ya tiene las
  skills del puente (antes arrancaba sin ellas). Si Claude Code se cierra,
  vuelve con el menú de la conversación → «Reabrir»; un `claude` escrito en
  la terminal también abre con lo del puente. Vale desde la siguiente
  conversación que abras o reabras.

## 0.8.0 — 2026-11-20

El Puente KVM con la pantalla del Mac en grande y Claude recorriendo una hoja
en una sola llamada; Reuniones graba el monitor de la llamada; y el
secretario ya no se rinde con la configuración de un programa.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).

- **Si usas Reuniones, actualiza el agente de Windows** («Copiar el agente»
  en la pantalla Reuniones, y luego `instalar.cmd`). Hasta entonces graba como
  antes.

- **Si usas el Puente KVM**, después de actualizar abre su pantalla y, en la
  terminal de Claude, el menú de la conversación → **Reabrir**, para que Claude
  tenga las herramientas nuevas. Si lo arrancas sin systemd, reinícialo tú
  (`scripts/arrancar.sh`, con tu `PUENTE_TRABAJO` delante); con systemd ya lo
  hace la actualización.

### Nuevo

- **Puente KVM: «⤢ Pantalla grande».** Arriba de la imagen del Mac: la
  pantalla ocupa toda la ventana del navegador (no el monitor), sin la
  terminal, y se pide a su resolución real para que la letra pequeña se lea.
  Con − / + se acerca hasta el tamaño real y más; con las barras o arrastrando
  te mueves por ella. Se puede usar el Mac igual que en la vista de siempre.
  Esc o «Salir» vuelve.

- **Puente KVM: recorrer una hoja o una web en una sola llamada.** Claude
  tiene `recorrer_pantalla`: baja la zona que le digas con la rueda hasta el
  final y la recibe página a página, con cuánto se repite entre una y otra.
  Antes lo hacía a golpes de rueda y captura (unas 40 llamadas para una hoja).
  Y `ver_pantalla` puede devolver sólo una zona a tamaño real, que se lee
  mejor y gasta menos. Como la rueda, te pide permiso salvo con «Sin pedir
  permisos».

### Qué cambia en lo que ya usabas

- **Actualizar reinicia el Puente KVM** si su servicio es el de este hub,
  salvo que esté en medio de una lectura o una escritura o con el control
  dado a Claude: entonces no lo corta y te dice la orden para hacerlo después.
  Antes había que reiniciarlo a mano, y hasta entonces sus pantallas salían
  nuevas pero hacían lo de antes. Ahora, si corre un código que ya no es el
  del disco, también lo dice en su pantalla.

- **Reuniones graba la pantalla donde está la llamada.** Antes repetía el
  monitor de la grabación anterior (y el formulario marcaba el último de la
  lista), así que al mover la ventana de la reunión a otro monitor se grababa
  la pantalla equivocada sin que nada lo dijera. Ahora el agente busca la
  ventana de la aplicación, la sigue si la mueves y, si no la encuentra, lo
  avisa mientras graba y en la página de la reunión. Las grabaciones que
  empieza el secretario hacen lo mismo.

- **El secretario ya no dice que no puede con la configuración de un programa
  o juego de tu PC** (dónde la guarda, pasarla a otra cuenta). Averigua dónde
  está y te propone la orden exacta, con una copia de seguridad antes; la
  corre sólo si la apruebas. Empieza una conversación nueva para que lo lea.

## 0.7.1 — 2026-11-17

Un parche del Puente KVM: usar el Mac desde su pantalla va más fluido.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- **Si usas el Puente KVM, reinícialo** (`systemctl --user restart
  puente-kvm`, desde cualquier carpeta; o vuelve a lanzar
  `scripts/arrancar.sh` en su carpeta con la misma `PUENTE_TRABAJO` delante).
  Sin reiniciarlo, sus pantallas se ven nuevas pero lo que hacen sigue siendo
  lo de antes.

### Qué cambia en lo que ya usabas

- **Puente KVM: el ratón y el teclado ya no esperan a la imagen.** Preparar
  cada imagen del directo dejaba al puente sin atender lo que hacías durante
  unos 40 ms, varias veces por segundo; ahora se prepara aparte y desde el
  vídeo, y mientras usas el Mac la imagen se refresca unas 12 veces por
  segundo.

## 0.7.0 — 2026-11-17

La interfaz nueva, apagada, para quien quiera probarla y dar su opinión; y en
el Puente KVM, usar el Mac desde su pantalla, la rueda invertible y «Sin
pedir permisos» sin preguntas antes de cada clic.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- **Si usas el Puente KVM, reinícialo** (`systemctl --user restart
  puente-kvm`, o vuelve a lanzar `scripts/arrancar.sh` en su carpeta con la
  misma `PUENTE_TRABAJO` delante) y abre una conversación nueva.
- Para probar la interfaz nueva: al final de la **Guía**, «Probar la
  interfaz nueva». Si no quieres, no tienes que hacer nada.

### Nuevo

- **La interfaz nueva, para quien quiera probarla.** Viene apagada: al final
  de la **Guía**, «Probar la interfaz nueva» la enciende sólo en ese aparato
  (navegación en nueve secciones, barra abajo en el teléfono y sus colores) y
  «Volver a la de siempre» la apaga. Las pantallas por dentro son las mismas.
  Es una vista previa: lo que no se vea bien o eches en falta, cuéntalo.
  Todo, en `conocimiento/10-mas-pantallas.md`.
- **Puente KVM: usar el Mac desde la pantalla del puente.** «Usar el Mac
  desde aquí», bajo la imagen: tu teclado y tu ratón van al Mac sin abrir la
  web del JetKVM (que admite una sola sesión y desconectaba el puente). Ctrl
  hace de ⌘ (se quita con su casilla), ⌘Tab y ⌘Espacio tienen botón y
  «Pegar texto» teclea lo del portapapeles. Sólo mientras Claude no tiene el
  control, y lo que teclees no se guarda en ningún sitio.
- **Puente KVM: invertir la rueda.** En Ajustes, para cuando el Mac tiene el
  «desplazamiento natural» y la rueda va al revés; vale para Claude y para ti.

### Qué cambia en lo que ya usabas

- **Puente KVM: «Sin pedir permisos» ya no pregunta antes de cada clic o
  tecla.** Las reglas «pregúntame» del puente ganaban a ese modo; ahora, con
  la casilla marcada, no se aplican. Lo que sigue frenando a Claude es el
  control: sólo toca el Mac cuando se lo das. Vale para las conversaciones
  que se abran después de reiniciar el puente.

## 0.6.1 — 2026-11-17

Un parche del Puente KVM tras su primera prueba con un JetKVM de verdad.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- **Si usas el Puente KVM, reinícialo** (`systemctl --user restart
  puente-kvm`, o vuelve a lanzar `scripts/arrancar.sh` en su carpeta con la
  misma `PUENTE_TRABAJO` delante). Si no lo usas, no tienes que hacer nada más.

### Nuevo

- **Puente KVM: teclado «Español - ISO» de macOS.** En Ajustes → Teclado del
  puente se elige la fuente de entrada que tiene el Mac mientras Claude
  teclea: «U.S.» o «Español - ISO». La española sale de la distribución de
  Apple y supone que el Mac tomó el teclado del JetKVM como **ANSI**. La
  latinoamericana aún no está.
- **Puente KVM: «Sin pedir permisos».** En Ajustes → Claude Code, una casilla
  (apagada de fábrica) para que Claude Code use sus herramientas en tu
  equipo sin preguntarte cada vez. Tocar el Mac sigue necesitando que le
  des el control en la pantalla del puente.

### Qué cambia en lo que ya usabas

- **Puente KVM: la rueda del ratón gira donde se le dice.** Antes giraba
  donde estuviera el puntero, que el puente deja aparcado en una esquina, y
  no movía nada.

## 0.6.0 — 2026-11-17

Herramientas opcionales (la primera, el Puente KVM para quien tiene un
JetKVM), un secretario que apunta lo que no sabe hacer y lo convierte en
mejoras, e investigaciones que llegan digeridas.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- **Reinicia el secretario antes que la web, o a la vez** (lo hace
  `actualizar.sh`). Su memoria gana una tabla y, hasta que el servicio
  arranque con el código nuevo, la pantalla del secretario se ve vacía. Si
  lo tienes parado, se ve vacía hasta que lo enciendas.
- **Para que el secretario trate lo dictado como dictado, empieza una
  conversación nueva**: las que ya estaban abiertas leyeron sus instrucciones
  al empezar.
- **Para usar Fable 5.2, actualiza Claude Code** (`npm install -g
  @anthropic-ai/claude-code@latest`): hasta la 2.1.280 no lo reconoce.
- **Abre una vez la app del secretario en el teléfono** tras actualizar: así
  carga la versión nueva de sus avisos, con «Hecho» y «En 1 h» en los
  recordatorios.
- Si usas el secretario, reinicia `hub-secretario` para que lea las
  instrucciones nuevas (lo hace `actualizar.sh`).
- **Si preparas el Puente KVM**: su servicio no es del hub. Tras cada
  actualización del hub, reinícialo tú (`systemctl --user restart
  puente-kvm`, o vuelve a lanzar `scripts/arrancar.sh` en su carpeta con la
  misma `PUENTE_TRABAJO` delante), y antes de desinstalar el hub quítalo
  (`bash scripts/servicio.sh quitar` en `componentes/puente-kvm`):
  `desinstalar.sh` no lo toca.

### Nuevo

- **Herramientas opcionales, apagadas de fábrica**, en Ajustes → Guía
  («Herramientas opcionales»). Vienen con el hub, pero sólo le sirven a quien
  tiene con qué usarlas; apagadas no salen en ningún menú ni en ninguna
  búsqueda, y el hub se ve como siempre. La primera es el **Puente KVM**,
  para quien tiene un JetKVM: Claude lee y escribe en un Mac donde no se
  puede instalar nada. Viene en `componentes/puente-kvm` del clon, con su
  propio servicio, y se prepara una vez desde su pantalla («Preparar con
  Claude»). Encendido, sale en el menú (Agentes) y su pantalla dice si el
  puente está en marcha, si llega al aparato y quién tiene el teclado.
  «Abrir el puente» lo abre en una pestaña aparte, y sólo desde la PC donde
  corre. **Aún no se ha probado con un JetKVM de verdad**, sólo con el Mac
  simulado que trae. Si usas el asistente, `hub componentes` y `hub preparar
  puente` también lo conocen («Limpiar» su chat para que lea sus
  instrucciones nuevas). Todo, en `conocimiento/15-puente-kvm.md`. Si no
  tienes un JetKVM, no tienes que hacer nada.
- **«Te espera» enseña las peticiones que el navegador de Claude tiene en
  pausa** esperando tu permiso: la acción y el sitio, nunca la dirección
  entera, con un botón que lleva a Navegante, donde se contesta. No se
  pueden callar ni aprobar desde ahí, y si el guardián no está en marcha la
  fila lo avisa.
- **En Secretario → Memoria, «Filtrar» junto a la búsqueda.** Por tema
  (persona, proyecto, preferencia, decisión, dato, investigación, inglés) y
  por «Sin salir en ninguna búsqueda desde el …»: las notas que el
  secretario no ha usado al buscar desde que se cuenta. Nada se borra solo.
- **`/maquetas/` enseña prototipos HTML, sólo para mirarlos.** Los de la
  carpeta `maquetas/` del repo (u otra con `HUB_MAQUETAS`), también desde el
  teléfono por el acceso remoto. Cada página va aislada del hub: sus `.css` y
  `.js` se incrustan, y lo que cargue de un CDN o como imagen suelta no se
  ve. Sin la carpeta, la ruta responde 404.
- **El secretario conoce las skills de tus proyectos.** Puede consultar las
  skills, agentes y métodos que cada proyecto tiene escritos (lo que enseña
  Inventario) y leer cómo se hace un proceso antes de explicártelo, en vez
  de inventarlo. Depende de que el inventario esté escaneado.
- **De «no sé hacerlo» a una mejora.** Cuando le pides algo que aún no sabe,
  te pregunta si lo apunta como mejora en el tablero y, si quieres, la manda
  trabajar; nunca lo hace sin que se lo digas. Confianza enseña en qué punto
  va cada una.
- **El secretario apunta lo que no sabe hacer.** Cuando te dice que aún no
  puede con algo, lo deja anotado, y Confianza enseña «Lo que le pediste y no
  supo», agrupado y con su recuento: así se sabe qué le falta sin que tengas
  que acordarte de pedirlo.
- **Cada dictado deja medido lo que tardó.** Una línea en el registro del hub
  con el tiempo total y el de Whisper, por qué camino fue, el modelo, si usó
  GPU o CPU y cuánto duraba el audio; nunca lo que dijiste. El servidor de
  voz guarda su arranque y sus errores en `voz/servidor.log` (las últimas
  200 líneas).
- **El recorrido de pantallas avisa de más cosas** (`python -m hub.recorrido`),
  sin darlas por rotas: botones y enlaces de menos de 24 px, campos con letra
  de menos de 16 px en el móvil, pantallas sin título principal o sin `main`,
  respuestas de más de 500 ms y más de un botón de acción principal a la vez.
- **El secretario mira tu PC con PowerShell.** Pídele «revisa qué modelo son
  mis monitores» o «¿qué tengo conectado por USB?» y lo mira él, sin
  preguntarte, si la orden sólo mira (aparatos, controladores, discos, red,
  servicios, el registro). Lo comprueba el propio PowerShell antes de
  correrla y la corre recortada a esos comandos; no lee tus archivos.
  **Si hace falta cambiar algo, te pide tu sí con la orden exacta**, que ves
  entera en Pendientes: nada cambia sin él, y si tardas más de 15 minutos no
  la corre. Además, se niega a pedirte lo que toque tus proyectos, puertos,
  docker o WSL; eso es una red para lo evidente, no una garantía. Nunca lo
  usa desde un disparador. Sólo en Windows, con el hub en WSL.
- **Elige con qué modelo investiga el secretario, y páralo si te arrepientes.**
  «Investígalo con opus» o «consúltalo con Fable 5.2» lo hace con ése; si no
  dices ninguno, lo elige él según lo difícil que sea (Haiku para un dato,
  Sonnet para comparar fuentes, Opus para analizar). Fable sólo si lo nombras
  tú en tu mensaje: es el que más gasta. «Contéstame con fable» le pasa la
  respuesta a ése. Y «para la investigación» (o «páusala») la detiene a mitad
  y quita las que esperaban; para retomarla, pídela otra vez.
- **Responde a un mensaje concreto del secretario, como en WhatsApp Web.**
  Doble clic en el hueco al lado de un globo (o su ↩, que en el teléfono se
  ve siempre): encima del cuadro sale «Respondiendo a…»; × o Escape lo quita.
  Tu mensaje lleva la cita arriba y pulsarla te lleva al original. Le llega
  lo citado aunque esa conversación ya se haya cerrado, y lo trata como dato,
  no como una orden.

- **Pregúntale al secretario por un día concreto.** «¿Qué hice ayer?» le
  deja ver las sesiones de trabajo de ese día, y al buscar en tus mensajes
  «hoy» y «desde las 3» son tu hora local, igual que las horas que te cita.
- **Busca en todas tus notas.** En la pestaña Memoria del secretario, pulsa
  Intro en «Filtrar notas» para buscar en todas, no sólo en las 80 más
  recientes.
- **Respaldo y Máquina vigilan también la copia de la memoria del
  secretario**, si lo usas: dicen cuándo fue la última y avisan en pantalla
  si lleva más de dos días sin hacerse.

- **Una dirección que no existe abre una página del hub**, con el menú y el
  buscador, en vez de un error en inglés; y un proyecto que ya no existe lo
  dice al volver al panorama.
- **Cada respuesta dice en qué se le fue el tiempo**, en la cabecera
  `Server-Timing` (DevTools → Red → Timing), y la línea del registro de una
  petición lenta también. Sirve para saber por qué tarda una pantalla.

- **Banco de dictado** (`/voz/banco`, también desde la guía). Lees en voz alta
  unas frases en la PC y en el teléfono; se guardan sólo en tu máquina, y
  `uv run python -m hub.banco_dictado medir --modelos small,large-v3-turbo`
  te dice qué modelo de Whisper te entiende mejor: error por palabras, por
  categoría y por aparato. Las grabaciones no caducan ni van en la copia
  diaria. Con tu propio vocabulario: `python -m hub.banco_dictado sembrar
  --de mis-frases.yml`, antes de grabar.

- En Ajustes → Confianza, bajo «Lo que le pediste y no supo», ahora se
  cuentan también las veces que contestó que no podía sin apuntar qué le
  faltaba.
- **El secretario sabe más del hub y de cada persona.** Ideas del tablero,
  fichas, consumo, versión y dónde está cada pantalla; «¿cuándo hablé
  con…?»; y busca primero en lo que ya anotó. Sin calendario conectado ya no
  intenta leerlo.
- Máquina: «Diagnosticar ahora» enseña pantallazos, volcados y latencia de
  Windows, en sólo lectura y a petición.
- Reuniones: la pantalla dice si el agente de Windows está al día y, si no,
  ofrece copiarlo; en una reunión, sus compromisos abiertos se cierran de
  una vez («Darlos por hechos» o «Descartarlos»).
- Lo que el secretario te pide aprobar sale como tarjeta encima del cuadro
  del chat, con el texto entero: apruebas o rechazas sin ir a Pendientes.
- Puedes pedirle al secretario que detenga o reanude una tarea, arranque o
  pare un contenedor, archive un slot, descarte una idea o ponga el modo
  inglés. Salvo el modo inglés, pregunta siempre y no se aprueba desde la
  notificación.
- Por el chat puedes corregir una nota o el texto de un compromiso, y
  pedirle que olvide una nota; olvidar pide siempre tu permiso.
- El aviso de un recordatorio trae «Hecho» y «En 1 h» (Android y PC), y
  puedes preguntarle en qué está cualquier sesión de Claude Code de un slot.
- Si usas fichas de cambios, cuando la mejora que nació de algo que el
  secretario no sabía hacer está hecha y su herramienta ya está cargada, te
  lo dice una vez en el chat (nunca al teléfono).
- Trabajo reúne las shells sin usar desde que arrancó tmux y cierra las que
  marques, con confirmación. En el orquestador, una tarea terminada o
  detenida enseña lo que dejó abierto y ofrece cerrarlo y archivarlo.

- Puedes pedir más sobre una investigación («profundiza en el punto 3»): la
  siguiente sabe lo que ya se encontró y no lo repite. Cada investigación
  dice cuánto tardó y a cuánto equivale, y Memoria → Investigaciones lista
  las últimas con modelo, estado y gasto; lo que gastó una cortada sale como
  «no se sabe».
- La copia diaria se comprueba al hacerla y puede llevarse también a una
  segunda carpeta en otro disco (`HUB_RESPALDO_EXTRA` o `respaldo-extra.txt`
  dentro de la carpeta del hub); `/respaldo` dice si llegó.
- En Secretario → Ajustes → Voz eliges, en cada aparato, qué voz te lee
  (también en el modo inglés) y a qué velocidad, con «Probar».

- `scripts/medir_claude.py` comprueba, tras actualizar Claude Code, que el
  hub sigue leyéndolo bien (sin gastar cuota; `--con-modelo` para lo que sí
  gasta).

- El chat del secretario enseña las conversaciones anteriores encima de la
  de ahora, con un separador cada una; «Ver lo anterior» trae más, y cada
  conversación de la lista se abre en el chat.
- Al rechazar lo que pide el secretario puedes decirle por qué, desde el
  chat o desde Pendientes; te contesta a eso, y el chat nombra la acción por
  su nombre.

### Qué cambia en lo que ya usabas

- **Las investigaciones del secretario llegan digeridas.** Sin cabecera ni
  tu pregunta repetida: primero la respuesta, luego de 3 a 6 puntos redactados que citan
  sus fuentes por número (`[1][3]`) y, si cabe, «Lo que deduzco», rotulado
  como no dato. Las direcciones ya no van en el texto: están en la tarjeta
  «Fuentes», numeradas igual y como enlace corto (el dominio; pulsarlo abre
  la página en otra pestaña). Un punto que no cita ninguna fuente válida, o
  con una cifra que no está en las fuentes que cita, no se enseña y se
  cuenta. Si el investigador no devuelve esos puntos, sale como antes. Las
  notas que ya tenías no cambian, y las nuevas se siguen pudiendo ampliar
  («profundiza en el punto 3»).
- **Actualizar copia tus bases antes de tocarlas** (`respaldos/antes-
  hub-<fecha>.db` y `antes-secretario-<fecha>.db`, las tres últimas) y ya no
  da la versión por instalada sólo porque la web conteste: si el muestreo no
  late en un minuto, o un servicio que reinició no sigue en marcha, falla y
  te dice cómo volver a la de antes (`INSTALAR.md`, «Volver a la versión
  anterior»). Si el secretario aún no late, sólo avisa. Nada se restaura
  solo. La comprobación final puede tardar hasta un minuto más.
- **Las notas que el secretario saca solo llevan un tema de una lista corta,
  o ninguno**; las que apuntas tú, el que digas. Al cerrar una conversación
  también apunta tus preferencias. Las notas que ya tenías no cambian.
- **Lo que se pega en una sesión va sin caracteres de control.** Un mensaje
  de fuera (Encargos, el canal de consulta) que los trajera podía cerrar el
  pegado antes de tiempo y llegar al agente como teclas sueltas; ahora se
  quitan antes de pegar, y si se quitó alguno el registro lo dice.
- **Si el hub no contestaba y dictabas y luego escribías, «Reintentar» manda
  las dos cosas** (antes se perdía lo grabado), y los fallos del dictado
  salen en rojo. Un fallo antes de llamar al modelo ya no deja la respuesta
  «pensando» hasta reiniciar.
- **Sin registro de proyectos, el secretario no cambia nada en tu PC**: antes
  sólo se negaba si el registro estaba roto, no si faltaba.
- **El chat del secretario se abre mostrando la última respuesta entera**,
  aunque haya algo en «Te espera», y sigue al final al abrir el teclado del
  móvil. El panel ya no enseña un instante las sugerencias de «chat vacío»
  al cambiar de pantalla.
- **Si un mensaje al secretario no sale, lo dice en rojo bajo el cuadro, con
  «Reintentar»**, y lo escrito no se pierde; en el modo voz se pausa y lo dice
  en voz alta.
- **Si le escribes con su servicio parado, el chat lo dice a los pocos
  segundos** («lo contestará al volver»), con un enlace a su pantalla, en vez
  de quedarse «pensando».
- **Cuando no puede contestar, dice qué pasó y qué hacer en lenguaje llano**;
  el detalle técnico queda en `journalctl --user -u hub-secretario`.
- **El código de sus respuestas sale en un bloque aparte, con «Copiar»**, y
  los títulos sin almohadillas.
- **Modo voz: «déjame mirarlo» suena mientras busca**, no al terminar. Puedes
  contestar en cuanto calla o seguir hablando tras interrumpirle: lo dicho ya
  no se pierde. Una tos o un ruido no lo pausan: dice «¿Perdón?» y sigue; y
  si se pausa por un fallo, lo dice en voz alta. Ya no se queda «hablando» si
  el navegador no avisa del final de una frase.
- **Dictado: si se corta la red, se reintenta solo**; si no sale, aparece
  «Reintentar» y lo grabado no se pierde. El panel dice cuándo pasa tu voz a
  texto y enseña lo que entendió, y si el micrófono falla dice por qué (sin
  permiso, no hay micrófono, ocupado por otra aplicación).
- **El primer dictado tras un rato es más rápido**: el Whisper empieza a
  cargar al pulsar grabar. Y lo dictado sin revisar le llega al secretario
  como dictado: si algo clave no cuadra, pregunta antes de actuar.
- **«Reabrir tus slots persistentes» ya no ofrece lo que está abierto**: sólo
  sale para los slots que se quedaron sin ninguna ventana, y cuenta sólo las
  que faltan.
- **El aviso de una sesión perdida dice cuántas ventanas volvieron** y cuántas
  sin su agente; si el corte es de hace más de un día, sale plegado en una
  línea.
- **Servicios no ofrece arrancar ni parar sobre una lectura vieja.** Si Docker
  no contesta, no está instalado o no hay lectura de la última media hora,
  enseña la última con su fecha y el menú deja de contar contenedores.
- **Actualizaciones dice cuándo un clon no tiene remoto**, explica en español
  por qué falló la consulta y avisa si lleva más de dos horas sin mirar.
- **Respaldo avisa cuando la última medición no llegó a todos los repos**:
  cuántos se midieron y qué filas tienen una cifra anterior.
- **La última actividad de un slot es la última vez que su agente trabajó**;
  tener una ventana abierta ya no la actualiza.
- **Talleres cuenta como trabajando la sesión que delega en subagentes**, y
  dos talleres con el mismo nombre se distinguen por su ventana.
- **Archivos y la lista de sesiones cargan mucho más rápido** desde la segunda
  visita: lo que no cambió en el disco no se vuelve a leer. Si cambias a
  dónde apunta un enlace que declaraste como ruta, Archivos tarda hasta un
  minuto en verlo.
- **Reiniciar o actualizar el hub ya no deja «Failed» en el registro de sus
  servicios**, y el secretario termina de contestarte antes de reiniciarse
  (hasta 45 segundos). Los servicios arrancan con el Python del entorno, sin
  `uv run`. No tienes que hacer nada: `actualizar.sh` regenera los servicios.
- **Los recordatorios ya no esperan a que el secretario termine de leer tus
  mensajes**, ni el corte de la grabación de una reunión. Y lo que le
  apruebas se hace casi al momento.
- **El secretario sabe qué día y hora es en cada mensaje**: «mañana» o «el
  jueves» se entienden sin una consulta de más.
- **Si le pides cambiar algo en un proyecto, te ofrece encargarlo** en vez de
  decir que no puede.
- **Cuando pasa una pregunta al modelo mayor, la respuesta se va viendo**
  mientras se escribe.
- **Si se reinicia a mitad de una respuesta, al retomarla no repite lo que ya
  había hecho.** Y un mensaje escrito justo cuando la conversación se estaba
  cerrando ya no desaparece del chat.
- **El secretario sólo investiga cuando se lo pides tú en una conversación**:
  ni un disparador ni el modo inglés pueden encargar una investigación. Si
  una investigación falla al devolver sus resultados, te lo dice en vez de
  responder que no encontró nada.
- **Si no puede leer tu registro de proyectos, no te pide cambiar nada en tu
  PC** hasta que pueda; mirar sigue funcionando.
- **El resumen de una sesión de trabajo llega marcado como dato y con las
  llaves tapadas**, y un disparador ya no puede mandarte «…» al teléfono.
- **La sugerencia de pasar una acción a «auto» sólo aparece tras cinco
  aprobaciones seguidas**, sin un «no» ni un fallo entre medias.
- **Las pantallas viajan comprimidas**: se cargan bastante más rápido desde
  el teléfono. Reuniones abre en menos de un segundo donde tardaba siete.
- **Las pestañas del hub que no estás mirando dejan de preguntar al
  servidor**; al volver se ponen al día enseguida.
- **Menos escritura en disco**: el muestreo ya no reescribe el registro cada
  20 segundos si nada cambió, y las copias diarias quedan en un solo archivo.
- **Las notas de los slots ya no enseñan contraseñas ni llaves.** El
  secretario las ve tapadas y el buscador (Ctrl+K) las muestra como
  `[secreto oculto]`, aunque sigue encontrando la nota por sus palabras. Es
  un filtro por patrones, no una garantía: guarda las llaves en el llavero y
  deja en la nota sólo el puntero.
- **El registro del servicio web ya no apunta cada acceso correcto.** Sólo
  las respuestas con error y las peticiones de más de un segundo, con su ruta
  y su tiempo: el historial de `journalctl` pasa de unos seis días a semanas.
  Surte efecto al ejecutar `scripts/actualizar.sh`, que regenera el servicio.
  Los avisos repetidos del ciclo lento («docker no está instalado») se dicen
  una vez por racha, no cada diez minutos.
- **Una investigación ya no va siempre con Haiku**: si no nombras modelo, el
  secretario puede elegir Sonnet u Opus para una pregunta que pide comparar o
  analizar, y entonces tarda algo más y gasta más (como mucho 1 USD con Sonnet
  y 1,50 con Opus, frente a 0,50 con Haiku). Si prefieres que no, nómbrale
  «con haiku».
- **El tope de gasto de una investigación va por modelo**: el de siempre con
  Haiku, y más alto con los que gastan más. Si pusiste `investigar: tope_usd`
  en `secretario.yml`, ese número vale para todos; para uno solo,
  `tope_usd: {fable: 8}`.
- **En Trabajo, pulsar una ventana de un slot abre ésa.** Si el slot tenía
  ventanas en más de una sesión de tmux (por ejemplo, tras restaurar),
  pulsar cualquiera de la otra sesión te devolvía siempre a la primera, y no
  había forma de llegar a las demás para usarlas o cerrarlas.

- **En un disparador `pide`, el secretario ya sólo te avisa por su cuenta.**
  Cualquier otra cosa te pide permiso aunque esté en auto; la solicitud dice
  que nació en un disparador y se aprueba abriendo la app, no desde la
  notificación. Lo que pones en `haz` no cambia.
- **Lo que se escribe en un grupo y no va para ti se lee junto** (diez
  mensajes o cinco minutos) en vez de mensaje a mensaje: gasta menos. Un
  aviso «En el grupo» puede tardar hasta unos cinco minutos; lo que es para
  ti y tus disparadores no esperan.
- Mientras el secretario escribe una respuesta larga, la pantalla ya no dice
  que no está en marcha.
- Al preguntarle por un periodo («¿qué anotamos desde el lunes?»), el
  secretario ya no trae notas de otros días, y dice en tu hora cuándo fue el
  último mensaje de un chat, cuándo se encargó una tarea y desde cuándo
  espera un asunto.
- Si una investigación falla, te lo dice en llano y con qué hacer. Si el
  modelo elegido no devuelve los datos con su fuente, la repite una vez con
  el modelo de siempre y te lo dice (son dos intentos, cada uno con su
  tope).
- Dictar en la terminal (/trabajo) ahora dice por qué no puede usar el
  micrófono (sin permiso, sin micrófono u ocupado por otra aplicación),
  reintenta una vez la subida si se corta la red y empieza a cargar el
  modelo de voz al pulsar «Dictar», como ya hacían el secretario y el
  tablero.
- Si tienes `HUB_TRANSCRIPTS` puesta, ahora la siguen también las
  conversaciones de cada slot, el contexto, el orquestador, el asistente y
  Talleres; antes sólo Consumo e Inventario.
- Si el secretario se reinicia mientras investiga o resume una sesión, lo
  repite solo (como mucho dos veces) y te lo dice en el chat.
- Si Claude no está disponible, el secretario ya no aparta mensajes ni
  cierra conversaciones sin resumen: espera y reintenta solo. Antes de
  apartar hace una llamada mínima de prueba.
- Una acción que apruebas se hace una sola vez: si el secretario se reinicia
  a mitad no la repite; te dice que no sabe si se hizo y queda como «no sé
  si se hizo».
- Los mensajes programados y el orquestador ya no esperan hasta un minuto
  cada diez mientras se miden repos y consumo; Máquina → Salud gana la fila
  «Mediciones lentas». El muestreo ya no relee todo el registro de Claude
  Code en cada medición. No tienes que hacer nada.
- Lo que contesta un disparador `pide` queda entero en su chat y al teléfono
  llega la primera línea (`en_chat: false` lo deja como antes).
- En el teléfono los campos ya no amplían la página al tocarlos, botones y
  plegables son más fáciles de pulsar, el menú abre plegado y la paleta no
  parte los títulos; en todas partes los campos llevan el mismo estilo, las
  casillas dejan la versalita, los ejemplos se ven apagados y hay «Saltar al
  contenido» para el teclado.
- «Te espera» agrupa los bloqueos de cada proyecto y lo que vence en una
  línea plegada con su cuenta; lo que sólo contestas tú sale arriba, y en
  cada fila la acción propuesta va destacada y el resto en su menú (⋯). La
  cabecera dice cuántas cosas son nuevas.
- En Memoria las notas se leen y se corrigen con «Editar»; «Borrar» pasa a
  su menú, en rojo. En Canal cada persona se lee en una línea, con su
  formulario tras «Editar», y los permisos enseñan sólo los proyectos donde
  tiene algo.
- Junto a la conversación, lo vencido sale aparte («Vencidos»), con «Hecho»
  y «Mover». Pendientes junta los compromisos vencidos en «Vencidos sin
  cerrar» para cerrarlos o descartarlos de varios en varios; el parte dice
  dónde están.
- Confianza y la ficha de proyecto dicen «Lo hace solo», «Te pregunta» y
  «Nunca» (en la configuración sigue auto/ask/never).
- Máquina: «Salud del hub» enseña arriba sólo lo que pide algo; lo que está
  bien queda plegado en «Todo en pie», y cada estado lleva su glifo. «Tras
  el último arranque» dice cuánto tardaron WSL y el hub en volver tras
  encender.
- El secretario ya no te recuerda en el teléfono lo que te pide otra persona
  en un chat o una reunión: queda en Pendientes con su plazo, o como nota si
  no trae plazo (pídele «recuérdamelo» si lo quieres).
- El estado de un proyecto ya no se corta a media palabra: «Leer entero» lo
  despliega en su ficha. La búsqueda (Ctrl+K) dice cuando no encuentra nada
  y enseña cada slot con su proyecto y su ruta en vez de su nota. La Guía y
  Acceso hablan del secretario cuando es él quien te habla.
- La bandeja de la portada ya no cuenta una ventana partida que tiene un
  panel en un slot: sale sólo bajo su slot. Un slot abierto por el
  secretario, el orquestador o Encargos sale ya bajo su slot en Trabajo, sin
  pasar 20 s por «Sin organizar».
- En Trabajo, «Ocultar» y «Cerrar» de las ventanas sin organizar están en su
  menú ⋯, y el nombre ya no se parte. En el teléfono, el selector de Trabajo
  marca lo que estás viendo, y los slots con ventana van primero.
- Un doble clic en «Dictar» o en el micrófono del secretario, o salir del
  modo voz mientras se abre, ya no deja el micrófono grabando.
- Intercambio: «Elegir archivos» en castellano y varios a la vez; miniaturas
  de las imágenes; un solo selector de sesión y las acciones de cada archivo
  en su menú ⋯.
- Lienzos: un valor escrito en bloque se publica en una línea (o se rechaza
  diciendo la línea), y sus saltos se ven; marcar una decisión ya no pisa
  una versión publicada mientras lo tenías abierto.
- Encargos: un encargo descartado o publicado ya no ofrece «Abrir el
  entrevistador». Archivos: en el teléfono el filtro va debajo de la
  explicación. Inventario: CHANGELOG, PLAN, PENDIENTES y ESTADO de un kit
  dejan de contarse como «método» tras reescanear.

- La nota que guarda una investigación ya no se corta a 4000 caracteres, y
  una investigación puede tardar hasta 20 minutos (antes se cortaba a los
  10).
- Mis datos: «Confirmar» sólo confirma el valor que tenías delante; si
  cambió mientras lo mirabas, no confirma y te lo dice.
- Los avisos con emoji, texto no latino o un título largo ya llegan por la
  app (antes caían a Telegram), y un aparato con la suscripción rota ya no
  deja sin avisos a los demás.
- Mirar el hub sin usar el secretario ya no le crea su carpeta ni su base, y
  la web ya no la migra (lo hace el servicio). Lo que el secretario guarda
  —notas, compromisos y respuestas— lleva tapado lo que parece una llave.
- El secretario sólo te lee con voces de tu aparato. Las de red (las
  «Google…» de Chrome, las «Online» de Edge) mandan el texto fuera y sólo
  suenan si las eliges tú en Ajustes → Voz.
- «Leer las respuestas en voz alta» empieza a leer según escribe, y las
  respuestas habladas son más cortas y sin rutas, códigos ni símbolos. En el
  modo voz, si tarda en empezar con lo tuyo, te dice «un momento».
- Con el modo inglés puesto, una línea encima del cuadro lo recuerda, con
  «Quitar». El globo dice «Te espera: N nuevas»; en el teléfono, los botones
  pequeños del chat se tocan mejor.
- Un repo recién clonado bajo un `patron` tarda hasta un minuto en aparecer;
  si su carpeta no se deja leer un rato, sus repos conservan su última cifra
  de respaldo en vez de desaparecer.

- Las fechas salen en tu hora y con cuánto hace («13/11 14:41 (hace 3 h)»);
  una medición atrasada sale en ámbar. Las cifras llevan coma decimal en
  todas las pantallas («64,0 MB», «25,0 %»).
- La explicación de Canal, Conexiones, Servicios, Consumo y Navegante va
  plegada bajo «¿Por qué así?». En el teléfono no salen teclas y «Buscar» es
  una lupa.
- «Refrescar» sólo sale en Panorama, Trabajo y Talleres; en Servicios,
  «Reescanear» pasa a «Medir ahora», arriba. El cian marca sólo la acción
  principal; «Aprobar» o «Guardar» de cada fila van en tono de aceptar;
  «Encolar» pasa a cian.
- La terminal toma fondo, cursor y selección de los colores de la interfaz.

- El secretario dice cuántos mensajes hay cuando no los lee todos, y lo
  largo le llega recortado pero entero, no partido.

- El secretario ya no intenta lo que aún no está configurado (la tele sin su
  IP, poner cosas en el calendario sin Google): en Ajustes → Confianza sale
  «sin configurar», con dónde se configura.

- Sin systemd, `bash scripts/arrancar.sh --parar` seguido de arrancar otra
  vez (lo que pide `actualizar.sh` en esas instalaciones) ya no deja el hub
  apagado diciendo que el puerto lo usa otro programa: parar espera a que la
  web suelte el puerto.

## 0.5.2 — 2026-11-10

El secretario se pone en todas las pantallas con un botón, revisa tus
programas y quien trabaja para él lleva tu personaje.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub).
- Si usas el secretario y abajo a la derecha sigues viendo al asistente: en
  su pantalla, **Ajustes → Personaje → Ponerlo en todas las pantallas**.
- Si los ayudantes del secretario siguen saliendo como el cubo azul con otro
  personaje elegido, recarga la página con **Ctrl+Shift+R**.

### Nuevo

- **El secretario mira tus programas.** Pregúntale qué versión tienes de un
  programa («¿qué tengo de AMD?»), la del controlador de tu tarjeta gráfica,
  o si un proceso está escribiendo sin parar: te dice lo instalado con su
  versión, cada gráfica con su controlador y lo que escribe cada proceso,
  medido unos segundos. Sólo leyendo, como el resto de lo que revisa en tu
  PC. Desde la terminal: `uv run python -m hub.diagnostico programas`.

### Qué cambia en lo que ya usabas

- **El secretario en todas las pantallas, con un botón.** Si lo usas pero en
  la pestaña de abajo seguías viendo al asistente: en su pantalla, Ajustes →
  Personaje → **Ponerlo en todas las pantallas** (sale con él encendido).
  «Quitarlo de abajo» devuelve al asistente. Ya no hace falta editar
  `secretario.yml`; si lo tenías puesto ahí, sigue igual.
- **Quien trabaja para el secretario lleva tu personaje.** Si elegiste uno
  dibujado, lo que investiga en la web, la sesión que hace su encargo y sus
  subagentes salen a su lado como ese mismo personaje en pequeño, con una
  insignia de lo que hace (la lupa si investiga…). Antes salía el cubo azul
  de siempre junto a tu personaje. Con el cubo, todo sigue igual.

## 0.5.1 — 2026-11-09

El secretario se enciende desde su pantalla, sin terminal.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub). Nada más.

### Qué cambia en lo que ya usabas

- **El secretario se enciende con un botón.** Si está apagado, su pantalla
  dice «Está apagado» y ofrece **Encenderlo**: te recuerda que cada respuesta
  usa tu suscripción de Claude, lo enciende y lo deja encendido también al
  reiniciar el equipo, y no lo da por encendido hasta que da señales. Si se
  cae al arrancar, lo dice con el comando para ver por qué; sin systemd, te da
  el comando para arrancarlo a mano. Ya no hace falta la terminal.

## 0.5.0 — 2026-11-09

Llega el secretario: lee tus reuniones, tus mensajes y tu agenda, te contesta
diciendo de dónde lo sacó, te recuerda lo que quedaste en hacer y puede
acompañarte en todas las pantallas. Además, el Tablero para apuntar ideas, los
Talleres para ver trabajar a tus sesiones, y muchos arreglos para que el hub
no deje de latir, los bots no pierdan mensajes y guardar no recargue la página.

### Qué tienes que hacer

- **Actualiza** con el botón de **Actualizaciones** (o con
  `bash scripts/actualizar.sh` en la carpeta del hub). Las dependencias nuevas
  las instala él.
- **Si quieres el secretario, enciéndelo.** Viene apagado porque cada
  respuesta usa tu suscripción de Claude: la actualización deja su servicio
  instalado y parado. Para encenderlo:
  `systemctl --user enable --now hub-secretario`. Cómo conectarle Telegram, el
  correo, el calendario y lo demás está en `conocimiento/13-secretario.md`.
- **Si tu hub escuchaba en otra dirección que `127.0.0.1`** (por ejemplo
  `0.0.0.0`, para entrar desde la red de casa): desde esta versión la web no
  arranca así, y la actualización se para y lo dice. Vuelve a instalar con
  `HUB_HOST=127.0.0.1 bash scripts/instalar.sh` (con tu `HUB_PORT` y tu
  `HUB_HOME` si los cambiaste), termina con
  `bash scripts/actualizar.sh --sin-bajar` y entra desde otros aparatos por
  **Acceso**. Si lo dejaste como venía, no te afecta.
- **Si despliegas encargos o el chat web en tu servidor:**
  `desplegar-encargo.sh` y `desplegar-chat.sh` piden ahora siempre el alias de
  ssh del servidor, y `desplegar-chat.sh` recibe el token con el mismo puntero
  que pusiste en `chat_web.token_ref` (`ruta#CLAVE`, también
  `~/.secretos/…#CLAVE`), no con la ruta del archivo.
- Esta vez **no hace falta «Limpiar»** el chat del asistente: sus
  instrucciones no cambian. Si alguna pantalla se ve rara, recarga con
  Ctrl+Shift+R.

### Nuevo

- **El secretario** (Secretario, arriba en el menú). Lee tus reuniones
  grabadas y las notas de tus slots y, si los conectas, tu Telegram, tu correo
  (por IMAP, sin marcar nada como leído), los chats de WhatsApp que exportes a
  mano y tu calendario (Google Calendar, o su dirección iCal si sólo quieres
  que lo vea). Contesta lo que le preguntes y dice de dónde lo sacó. Apunta los
  compromisos que salen de lo que lee —cada conversación entera y en orden, así
  que un plan entre los dos queda como tuyo una sola vez y con su plazo; si se
  equivoca, se corrige con «Editar»— y te los recuerda en el teléfono. Se le
  habla escribiendo o con la voz, puede leerte las respuestas en voz alta y,
  con el **modo voz** (el botón de las ondas), conversas sin tocar nada hasta
  que sales. Los avisos automáticos («cada día a las 9, mándame el resumen») se
  crean con un formulario. También crea proyectos y slots, preguntándote antes.
  Usa la zona horaria del sistema, también sin `/etc/timezone` (Fedora,
  Arch…). Todo, en `conocimiento/13-secretario.md`.
- **El secretario en tu teléfono, como una app.** En Secretario → Ajustes →
  Avisos, **Instalar**: funciona como una app con **avisos propios** (Aprobar y
  Rechazar desde la notificación en Android y en la PC), y tocar un aviso te
  lleva a lo que avisa, también con la app ya abierta. Si no los activas, salen
  por el Telegram del Canal, encabezados con lo que son («⏰ Recordatorio»,
  «📣 En el grupo»…); para eso tienes que estar marcado como dueño en Canal,
  y si no pueden salir, el secretario dice «no salió» en vez de darlo por
  enviado. Si lo tienes encendido y lleva cinco minutos sin dar señales, te
  avisa por ese mismo Telegram: sus recordatorios no te llegarían. Quitar un
  aparato de «Aparatos con avisos» es definitivo: no vuelve aunque abra la app,
  hasta que pulses «Activar avisos aquí» en él.
- **El secretario en todas las pantallas**, en el sitio del asistente: pon
  `en_todo_el_hub: true` en `secretario.yml`. Sabe desde qué pantalla le
  hablas y, en Trabajo, qué ventana miras; si le preguntas por lo que tienes
  en pantalla («¿qué es este error?») mira esa ventana —sólo esa, en ese
  momento y sin guardarla— y bajo su respuesta verás «Miré tu pantalla». Hace
  lo que hacía el asistente: anota en la nota de un slot sin borrar lo que
  había, publica lienzos sin pisar lo que corregiste, te dice qué kits hay y
  qué haría aplicarlos, lista las sesiones de trabajo de un proyecto y **te
  resume una sesión larga** («¿qué se hizo ayer en el hub?»). Con ese ajuste
  el asistente queda retirado (no se arranca ni se le escribe); quitándolo,
  vuelve. En la PC, **mantén Ctrl+Espacio** para hablarle aunque estés
  escribiendo en otro sitio: al soltar se lo manda; un toque corto no manda
  nada.
- **«¿Qué tengo pendiente?»** El secretario junta lo que espera de ti:
  permisos, preguntas del orquestador, de tus sesiones y del canal, lo que tus
  proyectos declaran que los bloquea (`bloqueado_por` en su documento de
  estado) y tus compromisos que vencen hoy. Está en **Te espera**, arriba de
  Pendientes, y un globo encima de su conversación te avisa de lo nuevo; nada
  de esto llega al teléfono. Cada cosa trae sus botones: aprobar un permiso,
  contestar o confirmar al orquestador sin salir de ahí y, de lo que bloquea a
  un proyecto, **Anótalo** (pasa a tus compromisos), **Te lo delego** (se lo
  encarga al orquestador, y el botón ya es tu sí para entrar en ese proyecto)
  o **No me lo sugieras más**. Lo legal, lo que mueve dinero y lo de un proyecto donde el
  orquestador aún no tiene permisos no se delega: sale **Prepáramelo**, que lo
  deja listo sin hacerlo. Un proyecto con guardrail `never` sólo se anota. Lo
  callado se recupera en «Reabrir lo callado». Pedírselo en el chat sigue la
  misma regla: lo ya anotado o delegado no se repite, lo callado no vuelve y
  lo que vence no se delega. En la terminal:
  `uv run python -m hub.secretario asuntos` (y `asuntos reabrir CLAVE`).
- **Tus proyectos te hablan por el secretario.** Un proyecto con su propio
  operador (una tienda que recibe pedidos, por ejemplo) ya no necesita su
  propio bot: con `uv run python -m hub.secretario proyecto-dice <id> --tipo
  pendiente --vence 2026-11-10 "Envía el pedido 123"` le deja un pendiente con
  plazo, que queda en tus compromisos; con `--tipo pregunta` o `--tipo aviso`,
  algo que espera en «Te espera». Lo que le contestas ahí le vuelve, y lo lee
  con `proyecto-respuestas <id>` (con `--borrar`, lo quita al leerlo); si
  lleva uno de tus datos, le llega tapado. Sus pendientes no te avisan al
  teléfono salvo que lo enciendas para ese proyecto
  (`de_proyectos: {<id>: {recordar: true}}` en `secretario.yml`).
- **El relevo: lo que sólo puedes hacer tú en la PC te espera en la PC.** Un
  captcha, una verificación de identidad o iniciar sesión con tu cuenta: si
  una tarea del orquestador se topa con eso, o alguien lo deja con
  `uv run python -m hub.secretario relevo --origen navegador "Resuelve el
  captcha"`, queda en tus asuntos y, si el agente de Reuniones está conectado,
  te los abre en la PC una vez. Nunca suena en el teléfono, y se da por
  **Hecho** en vez de contestarse. Para que no se abra solo,
  `relevo_en_pc: false` en `secretario.yml` (no frena los del orquestador).
- **Encárgale pruebas con una captura, y te vuelve con lo que se vio.** Pásale
  al secretario una imagen y dile «haz pruebas de este proyecto»: se lo
  encarga al orquestador con la imagen (te pide permiso, y ese sí vale para el
  proyecto) y, al terminar, te cuenta en el chat lo que dice el orquestador con
  las capturas debajo. El orquestador acepta archivos del Intercambio en un
  encargo (lo que digan dentro cuenta como dato, no como una orden tuya); al
  probar, la sesión sigue la receta «Cómo se prueba» del proyecto —si no la
  tiene, la escribe primero— y sus capturas quedan en la tarea como evidencia.
- **Adjunta imágenes y archivos al secretario**: el clip junto al cuadro,
  Ctrl+V de una captura o soltar el archivo encima. Las imágenes y los PDF los
  ve él («¿qué pone en esta captura?»); de lo demás conoce la ruta, para
  pasárselo a quien le encargue algo. Quedan en Intercambio y se borran solas a
  los diez días. Una foto de más de 3,5 MB se reduce con `ffmpeg`; sin él, no
  la ve y te lo dice.
- **El secretario investiga en la web lo público** («¿qué dice la norma de
  facturación?»): lo busca y lo lee aparte y, en unos minutos, te deja cada
  dato con su página y su fecha, lo que no encontró y las fuentes. Quien
  investiga sólo puede buscar y leer, con un tope de gasto por investigación
  (0,50 USD equivalentes de la API; se cambia con
  `investigar: {tope_usd: 1.0}` en `secretario.yml`). Lo que le pides no
  puede llevar direcciones: di el tema y él busca; un sitio concreto se
  permite con `investigar: {sitios: [ejemplo.org]}`.
- **Tus datos para los trámites, una sola vez** (Secretario → Ajustes → **Mis
  datos**): nombre legal, identificador fiscal, identificación, domicilios,
  contacto y régimen fiscal. Lo que el secretario encuentra queda *propuesto*
  hasta que pulsas **Confirmar**; lo que escribes tú ya queda confirmado. Lo
  que mande uno de tus datos a otro sitio (un encargo, un lienzo, la nota de
  un slot, una idea, un aviso al teléfono) te pide permiso antes, aunque esa
  acción esté en *auto*, y nunca va a una búsqueda en la web. Viven en un
  archivo que sólo lee tu usuario y no entran en las copias diarias:
  **Olvidar** lo quita sin dejar copia. Lo que te compromete legalmente o con
  dinero lo prepara y lo haces tú.
- **El secretario tiene cara.** Un personaje pequeño en la pestaña que te
  sigue por las pantallas y en su cabecera: te escucha, piensa, lleva en la
  mano lo que está usando («Mirando tu agenda»…), te habla, levanta la mano
  cuando algo espera tu sí, y a su lado aparecen quienes trabajan para él (la
  tarea del orquestador, la sesión que la hace y sus subagentes con la ropa de
  su rol). Sólo enseña lo que de verdad pasa. En **Ajustes → Personaje** eliges
  entre doce —el cubo de siempre y once dibujados, ranitas y hongos— y lo ves
  en cada estado. En el modo voz, el círculo sigue tu voz, gira al pensar y
  late al hablar; en el chat, tres puntos mientras piensa. Con «reducir
  movimiento» se queda quieto en cada pose.
- **El secretario le pasa un encargo a la sesión que ya tienes abierta.** «Díselo
  a mi terminal de trabajo»: le escribe a la sesión de Claude Code (o Codex) de
  ese slot, con una primera línea que dice que es suyo por encargo tuyo, para
  que lo haga con su contexto y sigas tú en ella. Te pide permiso cada vez con
  el texto exacto, nunca lo hace solo, y si la sesión está trabajando no
  escribe y te dice por qué. Con Claude Code, además, no escribe si tiene un
  permiso o un menú abiertos, y después te cuenta lo que contestó; de Codex
  eso todavía no lo sabe leer.
- **Ponle nombre a tu secretario.** En Secretario → Ajustes → Personaje, arriba,
  «Cómo se llama»: sale en el menú, en su pantalla y en la app instalada, y él
  sabe que es el suyo desde la siguiente conversación. Vacío vuelve a
  «Secretario».
- **Modo monitor del secretario**, para una pantalla aparte (en Secretario,
  arriba a la derecha): a pantalla entera, un escenario con sus puestos
  —agenda, mensajes, lo que te espera, proyectos, orquestador, máquina,
  navegador— y la conversación al lado. El personaje va al puesto de lo que
  está haciendo y vuelve a su mesa con lo que fue a buscar.
- **Modo inglés** (el botón *English*, debajo del cuadro), para practicar:
  conversa en inglés sobre tu día, te corrige un error por vez con un «Tip» y
  a veces te hace una pregunta de entrevista, también por voz. Mientras está
  puesto no hace nada por su cuenta: lo que haría te llega como permiso en
  Pendientes. Lo hablado ahí no se guarda como notas.
- **La voz, más rápida.** En el modo voz empieza a leerte la respuesta en
  cuanto tiene la primera frase, contesta más corto y, si va a consultar
  algo, te lo dice antes («déjame mirarlo»). Mientras habláis deja `claude`
  abierto (se cierra a los diez minutos sin uso), así que cada turno contesta
  un segundo antes. El dictado usa la tarjeta gráfica si la hay (NVIDIA, con
  `nvidia-cublas-cu12` y `nvidia-cudnn-cu12` en el entorno de Whisper): una
  frase en medio segundo. Sin GPU, como antes.
- **Grabar sola al entrar a una llamada**: con un disparador «al entrar a una
  reunión» → «Grabar una reunión» (y esa acción en `auto`), empieza a grabar
  con los ajustes de la última vez a los ~30 s de llamada y para entre 1 y 1,5
  minutos después de colgar, cuando ya no ve la reunión en tu pantalla (las
  pausas no la cortan). Graba también las apps de llamada que añadas en
  `apps_de_llamada` (`secretario.yml`). Lo que grabas a mano no lo toca.
- **En los grupos, el secretario distingue lo que es para ti**: si te
  etiquetan, te responden o te nombran (cómo te llaman, con `alias:` en los
  ajustes de la fuente). Lo que piden a otros ya no te sale como pendiente, y
  un disparador puede saltar «sólo si es para mí». Lo que se anuncia a todo el
  grupo y te afecta —una reunión que se mueve o se cancela, una caída, un
  plazo para todos— te llega, y si mueve la hora de un pendiente tuyo, lo
  cambia y te lo dice.
- **El parte de la mañana**: el resumen del día puede contarte también las
  últimas 24 horas —primero lo que espera de ti, luego lo que pasó y al final
  lo que falló— entero en el chat del secretario, con sólo la primera línea al
  teléfono. Con un disparador de horario con `haz: resumen_del_dia`,
  `noche: true` y `en_chat: true` (ejemplo en la guía del secretario). Si no
  le contestas, esa conversación espera abierta hasta 12 horas y, al cerrarse,
  no gasta una llamada al modelo.
- **El secretario lee los archivos de tus proyectos registrados**, en sólo
  lectura: busca, lista lo último que tocaste y lee. Nunca abre llaves
  (`.env`, carpetas `secrets/`…). Cuéntale cómo organizas tu trabajo con
  `contexto:` en `secretario.yml`.
- **El secretario revisa tu PC con Windows y tu red, sólo leyendo.** Cuéntale
  un pantallazo, un apagado raro, que la PC va lenta o que tienes lag, y mira
  los pantallazos con su código y su hora, los volcados (sin abrirlos), la
  BIOS, la velocidad de tus adaptadores, la latencia y la pérdida, las
  conexiones de un programa y un traceroute. No cambia nada. Desde la
  terminal: `uv run python -m hub.diagnostico windows` o
  `… red --proceso <programa> --trazar 1.1.1.1`. Sólo con el hub en WSL.
- **El secretario maneja una tele Roku** por la red de casa: «enciende la tele
  y pon la PC», «abre YouTube en la tele», «¿está encendida?»; al principio te
  pide permiso cada vez. Necesita la IP de la tele en `secretario.yml` y dos
  ajustes en la tele (guía del secretario, «La tele»).
- **WhatsApp en vivo, provisional y apagado.** Se lee dentro del WhatsApp Web
  que ya usas (con una extensión de Chrome o en la app de escritorio de
  Windows) o con un colector aparte sin ventana. Sólo lee: no marca leído ni
  te pone «en línea», y lo leído se guarda sólo para tu usuario. 🔴 WhatsApp
  puede bloquear el número por usar un programa no oficial, aunque sólo lea:
  pruébalo con un número secundario. La forma sin riesgo es exportar los chats
  a mano. Las dos, en la guía del secretario (Fuentes).
- **Tablero** (en el menú, debajo de Secretario). Suelta ahí una mejora o una
  idea en una línea cuando se te ocurra, también desde el teléfono o
  diciéndoselo al secretario («anota en el tablero que…»), y espera a que se
  tome. Con **Dictar** la dices en voz y se transcribe en tu máquina; con
  **Adjuntar**, pegando una captura o soltando archivos, lleva fotos y
  archivos (se guardan con lo del Intercambio y, como él, no entran en la
  copia diaria). Lo descartado se queda a la vista con su motivo.
  **Trabajarla** se la encarga al orquestador, que la trabaja en una sesión
  fija «Tablero» dentro de una copia de trabajo del proyecto: la primera vez el
  botón ofrece **Crear la copia y trabajarla** (un `git worktree` junto a su
  carpeta, en una rama «tablero»; la tuya no se toca). Te enseña el plan si es
  un cambio mediano o grande, y lo hecho queda en su rama hasta que lo
  integres. Un proyecto sin git se trabaja en su carpeta, sólo si no tienes
  una sesión abierta ahí. También: «trabaja la idea 3» al secretario, que te
  pide permiso antes.
- **Los talleres** (Talleres, en Agentes). Cada sesión con Claude Code o Codex
  se ve como un taller en una casa de muñecas: la rana del yunque es la sesión
  (martilla si trabaja, se duerme si está quieta y pide permiso si espera tu
  sí), y los subagentes que lanza entran por la puerta y se ponen en la
  estación de su oficio; al terminar le llevan el resultado y se van. Sólo
  mira: no escribe en ningún panel ni manda avisos. Se pone al día sola cada
  10 s mientras la miras.
- **El hub en una máquina aparte, sin monitor.** Si lo tienes en una segunda
  máquina y lo usas desde tu PC, hay guía nueva
  (`conocimiento/14-maquina-aparte.md`): el primer aparato se da de alta por
  SSH abriendo el enlace en tu PC, sin escanear nada, y SSH queda como salida
  de emergencia. **Máquina → Salud** dice, en cuanto declaras un nombre en
  `acceso.yml`, si esa máquina volverá sola tras un apagón: si Tailscale
  conecta sin iniciar sesión en Windows, si hay una tarea que levante WSL al
  encender (la crea `scripts/arrancar-sin-sesion.ps1`), si Windows se
  suspende y si `tailscale serve` lleva al hub. Conectar Google Calendar
  desde otra PC también funciona: pegas en la terminal la dirección a la que
  vuelve el navegador.
- **Tus llaves, a la vista y a Bitwarden** (Conexiones → *Llaves de esta
  máquina*). Cada llave que usa el hub —los tokens de los bots, las del
  secretario, tus claves ssh y lo que haya suelto en `~/.secretos`— con dónde
  vive y si ya la tienes en Bitwarden. Nunca se enseña ni se abre el valor.
  Para subir las que faltan, con `bw` y tu caja abierta:
  `export BW_SESSION=$(bw unlock --raw)` y
  `uv run python -m hub.llavero subir` (van a una carpeta «hub», una nota por
  archivo). Si ya la subiste a mano, pulsa «Ya está en Bitwarden».
- **Crear un slot desde Trabajo en el móvil.** El selector de arriba trae
  «+ Slot nuevo» al final de cada proyecto y «+ Slot en otro proyecto»: el
  mismo diálogo que en el escritorio.
- **Comprobar todas las pantallas en un navegador de verdad.**
  `uv run --group navegador python -m hub.recorrido` abre cada pantalla a
  ancho de móvil y de PC y dice cuál falla: un error en la página, algo que no
  carga o algo que se sale de lado. Sólo mira. Necesita un Chromium de Linux
  (`uv run --group navegador playwright install chromium` lo baja).

### Qué cambia en lo que ya usabas

- **Refrescar te deja en la pantalla en la que estabas** (antes llevaba a
  Panorama).
- **El aviso de que una sesión te está preguntando salta también cuando espera
  que apruebes crear o editar un archivo**; antes sólo se reconocía el cuadro de
  los comandos.
- **«Ya lo revisé» en Panorama, añadir una conexión y «Encolar» en el
  Orquestador ya no recargan la página.** Como el resto de acciones, te dejan
  donde estabas y cambian sólo lo que tocan: el aviso de la sesión perdida se
  va, la conexión nueva aparece en la lista y la tarea encolada sale arriba y
  en la cola, con el formulario vacío para la siguiente. Si añadir una
  conexión falla (un alias repetido), la página se recarga para decirte por
  qué, también si vuelve a fallar igual.
- **Cerrar una ventana se ve al momento.** Antes seguía en la lista hasta el
  siguiente muestreo (20 s), y se pulsaba otra vez sin saber si había cerrado;
  ese segundo clic podía además cerrar otra ventana que hubiera tomado su número.
  Ahora se cierra por la ventana concreta, la lista se rehace antes de volver y,
  si ya estaba cerrada, lo dice. Cerrar la última ya no avisa de «una sesión
  perdida».
- **Una ventana que se cierra por dentro (con `exit`) sale sola de la lista de
  Trabajo** en unos segundos, sin recargar la página.
- **El hub sólo escucha en esta máquina, y ahora lo comprueba.** Con un
  `--host` distinto de `127.0.0.1` (o `localhost`) la web ya no arranca y
  `actualizar.sh` se para (arriba, qué hacer).
- **Seguridad: otra página de tu propia máquina ya no puede abrir la terminal
  del hub.** Antes bastaba con que estuviera servida en `127.0.0.1` o
  `localhost` en cualquier puerto (el servidor de desarrollo de otro proyecto,
  por ejemplo); ahora tiene que venir del mismo puerto que el hub.
- **Seguridad: lo que llega como nombre ya no puede colarse como opción.** Un
  contenedor que empiece por guion no llega a `docker`, el origen de un kit no
  se lee como opción de `git`, y `alta-conexion.sh` rechaza un host, usuario o
  puerto con saltos de línea o caracteres raros antes de tocar `~/.ssh/config`.
- **Seguridad: la app que construye el implementador de un encargo se prueba
  aislada.** `./encargo servir` la arranca sin acceso a tu carpeta personal,
  sin red y sin ver los demás procesos (con los «user namespaces» de Linux,
  sin instalar nada); si tu máquina no los permite, se niega en vez de
  arrancarla sin aislar. El implementador ya no tiene `curl` ni recibe una
  URL: prueba la API de su app con `./encargo api GET /api/…` y la mira con
  `./encargo mirar /ruta`.
- **Guardar, borrar o crear ya no recarga la página.** En el Tablero, la ficha
  de un proyecto, Canal, Encargos, Orquestador y sus permisos, Intercambio,
  Servicios, Conexiones, Navegante, Reuniones y la Portada, la acción cambia
  sólo la lista que toca: sigues donde estabas, lo desplegado sigue abierto y
  el aviso («Guardado») flota arriba sin empujar la página. Navegante y
  Reuniones se actualizan solos sin parpadear, y dejan de preguntar cuando no
  hay nada en marcha; tras arrancar o parar un contenedor, la cifra de
  Servicios del menú se pone al día. Al cargar, el texto ya no salta cuando
  llega la letra, y en Trabajo los proyectos del lado salen ya plegados. Sin
  JavaScript todo funciona como antes, también renombrar.
- **Reiniciar el hub ya no corta lo que estaba haciendo.** El procesado de una
  reunión, la compresión del audio, una actualización y el servidor de dictado
  siguen aunque se reinicie el servicio que los lanzó; antes, un reinicio a
  mitad de un resumen dejaba la reunión en «procesando» para siempre. Si aun
  así algo se corta (un apagón), la reunión dice «se cortó» y tiene
  **Reintentar**.
- **Una carpeta de un proyecto que no se deja leer** (OneDrive a medio
  sincronizar, un disco que no responde) ya no deja al hub sin latir: ese
  proyecto se queda sin esas rutas mientras tanto y el registro del servicio
  lo dice. Antes se caía el muestreo entero, con los mensajes programados y el
  orquestador detrás, y llegaba el aviso de «hub callado».
- **Los bots de Canal y Encargos ya no repiten ni pierden mensajes si algo
  falla a medias.** Un mensaje que no se pudo tratar se reintenta sin duplicar
  lo anterior, y uno que falla siempre se salta a los tres intentos y queda
  apuntado en el registro. Si `hub-encargos` se reinicia justo después de
  recibir un mensaje, ya no se trata dos veces (ni otro «Anotado…», ni el
  entrevistador lee dos veces): en el registro queda como «repetido». Y un
  paso que falla en cada vuelta ya no deja sordo a un bot. Las pantallas Canal
  y Encargos dicen si el token sirve según lo comprobó el propio servicio del
  bot: si acabas de cambiarlo, verás «todavía no ha leído el token» hasta que
  reinicies ese servicio.
- **`encargo deshacer` cuenta sólo lo que de verdad retiró**: si el bot ya
  había mandado alguno, lo dice. Lo que retiras mientras sale un lote ya no se
  manda igual, y si llega en el instante justo, la conversación del encargo
  dice «le llegó igual».
- **Dar de alta por el chat web ya no pierde el encargo** si el entrevistador
  no se puede abrir: queda de alta, con su encargo, y se abre luego con el
  botón, como en el alta de siempre.
- **`desplegar-encargo.sh` y `desplegar-chat.sh`** ya no traen un servidor por
  omisión, y `desplegar-chat.sh` lee el token por su puntero como el hub (antes
  buscaba siempre la clave `CHAT_WEB_TOKEN` y, con otra, subía un token vacío).
  El aviso de «construido y sin desplegar» trae la orden completa, con la
  carpeta de la app si es una.
- **El orquestador ya no te pregunta lo operativo, si tienes el secretario
  encendido: se lo pregunta a él.** A qué sesión mandar, qué hacer tras un
  fallo, una duda que no cambia lo que se entrega: lo resuelve el secretario,
  y en Orquestador ves qué contestó. A ti te llega lo que es tuyo —el plan de
  un cambio mediano o grande, la lista de «nunca sin el dueño», un choque con
  algo decidido, lo de producto— o lo que el secretario te pasa con su
  resumen; y si en 10 minutos no lo ha resuelto, o no está encendido, te llega
  igual. Lo que contesta el secretario nunca cuenta como tu sí, y las tuyas
  puedes contestarlas en su chat.
- **Firmar o aceptar términos, trámites y contratos y publicar en tu nombre**
  entran en la lista de «nunca sin el dueño» del orquestador: te las pregunta
  a ti, y una pregunta que las nombre te llega aunque la marque como
  operativa.
- **Los agentes que abre el hub arrancan con tu `claude`.** Crear un proyecto o
  un kit, sembrar la capa base o lanzar un agente desde la web abrían la
  ventana con el PATH del servicio, y con dos `claude` instalados podía
  arrancar el otro. Ahora arranca el mismo que usas en tu terminal.
- **Anexar un proyecto acepta todo lo del registro.** `/api/proyecto/anexar`
  (y las skills `anexar-proyecto`, `nuevo-proyecto` y `nuevo-kit`) aceptan
  `rutas`, `patrones`, `contenedores` y `tipo`: ya no hace falta editar
  `projects.yml` a mano para declarar repos fuera del asiento o un workspace.
- **Dictar un silencio dice «no se entendió nada en el audio»**, en vez de «el
  transcriptor salió con código 3», y un audio mudo que llega a un encargo
  queda en el momento como «no se entendió nada» en vez de reintentarse hasta
  rendirse. Eso vale para el transcriptor que trae el hub: si declaraste el
  tuyo en `encargos.yml`, «no se oyó nada» es que no escriba texto, y
  cualquier código de error sigue siendo un fallo. El audio de un dictado que
  falló se borra solo a los diez días (antes se quedaba para siempre). Y el
  dictado usa el Whisper que se queda cargado también si declaraste en
  `encargos.yml` el transcriptor del hub.
- **Reuniones ve la GPU en WSL.** Decía «sin GPU NVIDIA» aunque la hubiera,
  porque el servicio no encontraba `nvidia-smi` donde lo pone WSL.
- **La terminal del hub ya no encoge una ventana que tienes abierta en otra
  terminal** (encoger recorta para siempre lo ya escrito). Si con las dos
  abiertas ves cortado el final de las líneas en el navegador, baja el tamaño
  de la letra: eso no borra nada.
- **Si la base del hub se rompe, la pantalla propone primero la copia de cada
  día**, con su nombre y las órdenes para ponerla, y dice todo lo que se
  perdería sin ella (no sólo las notas y los slots).
- **`desinstalar.sh --datos` borra la carpeta de datos que usa tu hub**, la
  que dice su servicio, y no la que suponga la terminal desde la que lo
  lanzas. Antes de pedirte «borrar» enumera lo que se va —copias de cada día y
  memoria del secretario incluidas— y avisa de que las copias que guardes
  fuera (`HUB_RESPALDO`) no se borran.
- **Máquina → Salud, sin systemd de usuario** (un contenedor, WSL sin
  systemd), dice eso en vez de dar la web y el muestreo por parados.
- **«Comprobar ahora» en Actualizaciones, sin git**, dice que no pudo mirar y
  por qué, en vez de dar un error 500.
- **Si el registro no se puede leer, la página nombra el archivo que lee tu
  hub**, también con `HUB_HOME` o `HUB_PROJECTS_YML` movidos (antes decía
  siempre `~/.local/share/hub/projects.yml`). Lo mismo el aviso de
  `sembrar-asistente.sh` cuando no puede declararse solo.
- **El «último uso» de Inventario mira donde dice `HUB_TRANSCRIPTS`**, como ya
  hacía Consumo; antes miraba siempre en `~/.claude/projects`.
- **Navegante ya no da por hecho el paso «Hay un Chrome»** con una descarga de
  Chromium a medias en la caché de Playwright: busca el navegador como el
  resto del hub.
- **La portada ya no se sale de lado en el móvil** cuando el aviso de «se
  perdió una sesión de trabajo» lleva una ventana cuyo título es una ruta
  larga sin espacios.
- **Mover un slot a un proyecto que no existe** ya no enseña «el índice del
  hub no se puede leer»: vuelve a la ficha diciendo que ese proyecto no
  existe, y el slot se queda como estaba.
- **Si archivar un lienzo falla, el aviso dice qué pasó.** Salía un diálogo en
  blanco, sólo con «Entendido».
- **La API contesta 400, no 500, si el cuerpo no es un objeto JSON** (`[]`,
  un texto suelto o algo que no es JSON), con `{"ok": false, "error": …}`.
- **`/api/docs` y `/redoc` ya no existen.** Cargaban Swagger y Redoc de
  internet, y el hub no carga nada de fuera. La lista entera de la API sigue
  en `/openapi.json` (`curl -s localhost:8787/openapi.json | jq '.paths | keys'`).
- **Una sesión que corre una herramienta larga ya no sale como parada.** Claude
  Code deja el título en reposo mientras trabaja con una orden larga, y el
  punto de estado de Trabajo y los avisos de «sesión quieta» lo daban por
  parado. Ahora el muestreo mira también su pantalla.
- **El asistente ya no recibe `/clear` ni `/compact` con un permiso o un menú
  abiertos**: antes se pegaban sin mirar y caían dentro del diálogo.
- **Los errores de tmux en la terminal y en el panel se dicen**, en vez de
  tragarse o dar un error 500 (renombrar con tmux parado, por ejemplo).
- **Seguridad: volver tras un formulario sólo lleva a pantallas del hub.** Un
  destino de fuera (`https://…`, `//…`) se ignora.
- **Canal y Encargos explican un `user_id` que no es un número**, en vez de
  enseñar «invalid literal for int()».

## 0.4.0 — 2026-10-23

Más fácil de usar: actualizar con un botón, dictarle a Claude Code, el menú
agrupado y los kits con su catálogo y sus botones.

### Qué tienes que hacer

- **Actualiza esta vez como siempre**, con `bash scripts/actualizar.sh` en la
  carpeta del hub. Desde esta versión, las siguientes se hacen con el botón de
  **Actualizaciones**.
- **Pulsa «Limpiar» en el chat del asistente**, para que sepa de la pantalla
  Actualizaciones, del dictado y del catálogo de kits.
- **Recarga con Ctrl+Shift+R** la primera vez: el menú y la terminal cambian.

### Nuevo

- **El catálogo de kits, con botones.** En Inventario → Kits, arriba, cada kit
  publicado dice si lo tienes y en qué versión. **Instalar** lo trae a tu
  máquina y **Aplicar a…** lo pone en el proyecto que elijas, en una ventana
  donde ves los cambios antes de hacerlos. Sin terminal.
- **Actualizar con un botón.** Nueva pantalla **Actualizaciones** (en el
  menú, Ajustes): qué versión tienes, si hay otra y «Actualizar ahora». Te
  enseña lo que va pasando y vuelve sola cuando el hub se reinicia. Ya no
  hace falta copiar ningún comando.
- **Dictar en la terminal.** El botón «Dictar» graba lo que dices, lo
  transcribe en tu máquina y lo deja escrito en la terminal sin enviarlo,
  para explicarle algo largo a Claude Code sin teclearlo. Si preparaste
  Reuniones, usa su Whisper; si no, te dice cómo tener un transcriptor.
- **El menú, agrupado.** Panorama y Trabajo arriba; el resto en cinco grupos
  que se despliegan (Agentes, Proyectos, Vigilar, Comunicación y Ajustes). Un
  grupo cerrado enseña sus avisos urgentes.
- **Tres kits más en el catálogo:** *Orquestación* (el método para trabajar
  de forma semiautónoma con Claude Code: roles, delegación y techo de
  consumo), *Consulta por Telegram* (que una sesión pueda preguntarle a otra
  persona cuando tú no estás) e *Inmersión en inglés* (un kit de máquina para
  practicar inglés mientras programas).

### Qué cambia en lo que ya usabas

- **Las versiones nuevas se miran cada hora**, y otra vez al entrar en
  Actualizaciones. Antes, una vez al día: una versión recién publicada podía
  tardar un día en aparecer.
- **La versión ya no está en la Guía**: tiene su pantalla, Actualizaciones.
- **En Trabajo, los avisos de arriba miden lo que su texto.** Con dos avisos a
  la vez se estiraban hasta ocupar media pantalla.

## 0.3.1 — 2026-10-23

Corrección de errores y mejoras de uso: lo que pasaba al reiniciar WSL, crear
y retomar desde Trabajo sin salir de ahí, y dos pantallas nuevas que se
preparan solas paso a paso.

### Qué tienes que hacer

- **Actualiza** con `bash scripts/actualizar.sh` en la carpeta del hub.
- **Pulsa «Limpiar» en el chat del asistente** después de actualizar: sabe
  ayudarte a preparar Navegante y Reuniones, y eso viene en sus instrucciones
  nuevas.
- Si quieres **Navegante** o **Reuniones**, entra en su pantalla: te dice qué
  falta y cómo conseguirlo. Si no, no hace falta nada.

### Nuevo

- **Navegante.** Un navegador de verdad que maneja Claude, con un guardián
  que pausa todo lo que modifica hasta que lo permites. Se le enseña un flujo
  haciéndolo una vez y lo repite.
- **Reuniones.** Graba la reunión que tienes en otro monitor (pantalla, audio
  sólo de la aplicación y tu micro) y la procesa en tu máquina: transcripción,
  resumen, tareas y decisiones. Necesita un agente pequeño en Windows; la
  pantalla lo copia a la carpeta que elijas y lo instalas con un doble clic.
- Las dos vienen con el hub (en `componentes/`) y, mientras no están
  preparadas, su pantalla enseña los pasos que faltan, medidos en tu máquina.
  **«Preparar con Claude»** abre una ventana con el encargo escrito y sin
  lanzar; **«Guíame»** se lo pregunta al asistente. Desde el chat:
  `hub componentes` y `hub preparar <navegante|reuniones>`. Todo en
  `conocimiento/12-navegante-y-reuniones.md`.
- **Crear desde Trabajo.** En la lista de la izquierda hay «+ Proyecto» y, al
  final de cada proyecto, «+ Slot nuevo». Crear un slot desde ahí le abre su
  terminal con Claude y te lleva a ella. Si aún no tienes proyectos, la lista
  te explica qué son y te ofrece crear el primero.
- **Conversaciones anteriores de un slot.** En la cabecera del slot,
  «Conversaciones» lista las que tuviste con Claude en esa carpeta, con su
  título y cuándo fueron. «Retomar» abre una ventana con esa conversación tal
  como la dejaste: cerrar la consola ya no es perder el hilo. Un slot sin
  ninguna ventana abierta te las ofrece directamente.
- **Las ventanas, dentro de su slot.** La lista de la izquierda de Trabajo es
  ahora un árbol: proyecto → slot → ventanas. Pulsa una para verla, doble clic
  para renombrarla, × para cerrarla y «+ Ventana» para abrir otra en ese slot.
  En el escritorio sustituye a las pestañas de encima de la terminal, que
  siguen apareciendo con el raíl plegado, a pantalla completa y en el móvil.
- **Chats anteriores del asistente**, a la vista bajo su chat. «Limpiar» ya no
  pierde nada: la conversación de antes queda ahí y puedes volver a ella.

Claude Code guarda cada conversación 30 días; las más viejas las borra él.

### Qué cambia en lo que ya usabas

- **Tras reiniciar WSL, las terminales que ya no existen dejan de salir como
  abiertas.** Antes el slot seguía en verde y su «Abrir» llevaba a una sesión
  muerta. Lo que se perdió sigue en el aviso de la portada, para reabrirlo.
- **Ya no sale «se perdió una sesión · 0 paneles»** al reiniciar sin nada
  abierto: no se había perdido nada.
- **Una terminal cuya sesión ya no existe lo dice y deja de reintentar**
  («esa sesión ya no existe · ábrela desde su slot»), en vez de repetir el
  mismo error cada diez segundos. Si lo que falla es tmux un momento, sigue
  reintentando sola como antes.
- **«Vuelve tras un apagón» ahora se llama «Persistente».** Es lo mismo: un
  slot persistente se reabre cuando vuelves a encender el equipo, por apagón o
  porque apagaste tú. Lo que ya tenías marcado sigue marcado. En la portada, el
  aviso se llama «Reabrir tus slots persistentes».
- **Una ventana abierta con el «+» de las pestañas queda en su slot.** Antes
  se abría en la carpeta del slot pero salía suelta, en «Sin organizar».
- **Al entrar en Trabajo, todos los proyectos salen plegados** salvo el del
  slot que estás mirando.
- **Si tienes cambios propios en el código del hub, `actualizar.sh` te dice
  qué hacer con ellos** en vez de sólo pararse: guardar una copia y
  descartarlos (lo habitual, si eran arreglos de urgencia) o guardarlos en una
  rama. La receta, y cómo encontrar la carpeta del hub en WSL, están en
  `conocimiento/11-versiones.md`.
- **Los tests ya no dependen del nombre de tu máquina.** Uno sólo pasaba en un
  equipo llamado `DESKTOP`.

## 0.3.0 — 2026-10-22

Arreglos de lo que reportaron quienes lo usan, y lo que hace falta para que un
apagón tenga vuelta.

### Qué tienes que hacer

- **Actualiza** con `bash scripts/actualizar.sh` en la carpeta del hub.
- **Pulsa «Limpiar» en el chat del asistente** después de actualizar, para que
  lea sus instrucciones nuevas.
- **Marca los slots que quieras recuperar tras un apagón** (Trabajo → «↻ No
  vuelve tras un apagón»). Máquina → «Salud del hub» te dice si no hay
  ninguno.

### Nuevo

- **El asistente prepara la aplicación de kits.** Pídele «aplícale los kits
  lienzos y telegram a mi-proyecto»: deja en `/trabajo` una ventana en la
  carpeta del proyecto con el encargo escrito. No se lanza solo: pulsas Enter
  allí y esa sesión te enseña lo que va a cambiar antes de hacerlo.
- **Imágenes en la terminal web.** Arrastra una imagen sobre la terminal o
  pégala del portapapeles (Ctrl+V): se guarda en la carpeta de intercambio del
  hub y su ruta queda escrita en la terminal, lista para que Claude Code la
  lea. No se envía sola.
- **El intercambio va por proyecto y slot.** Lo que subes eliges de qué
  proyecto o slot es, lo que pegas en la terminal va solo al de esa ventana, y
  la pantalla lo agrupa así, lo más nuevo primero. Lo pegado o arrastrado en
  la terminal **se borra solo a los 10 días** (cada archivo dice el día); lo
  demás se queda hasta que lo borres.
- **Restaurar reanuda tu conversación.** Tras un apagón, las ventanas que
  tenían Claude Code vuelven con `claude --resume <id>` escrito (sin Enter):
  la conversación exacta que tenían. Se cambia con `HUB_RESTAURAR_CLAUDE`
  (`reanudar`, `nuevo` o `nada`).
- **Marcar qué vuelve tras un apagón, con un clic.** En Trabajo, en la
  cabecera del slot: «↻ Vuelve tras un apagón». Los marcados llevan ↻ en la
  lista.
- **Salud del hub**, en Máquina: si el muestreo late, si hay slots que
  vuelven, si los servicios arrancan solos, el *linger* y la copia de la base,
  cada uno con su arreglo. Si el muestreo se para, lo dicen todas las
  pantallas.
- **Teclas especiales en el móvil.** Debajo de la terminal, en pantallas
  táctiles: Esc, Ctrl+C, Tab, ⇧Tab, flechas, Enter y «Imagen» para adjuntar
  una foto del teléfono.

### Qué cambia en lo que ya usabas

- **Las respuestas en varias líneas se ven limpias en el chat del asistente.**
  Salían con unas etiquetas `<pasted_content>` y la línea de la pantalla
  delante. Y el asistente sabe ya que ese bloque lo escribiste tú.
- **«Lanzar» un slot abre una sola ventana.** La página tardaba hasta 20
  segundos en verlo abierto y seguía enseñando el botón; cada pulsación abría
  otra. Ahora lo ve al momento, y el botón se apaga («Abriendo…») al pulsarlo.
- **Las ventanas que abre el hub van al final de la lista.** Antes una nueva
  tomaba el número de la última que cerraste y quedaba a media lista. Los
  números ya no se reutilizan, así que pueden quedar huecos (1, 2, 5…): es a
  propósito, para que un enlace o una terminal que se reconecta no acabe en
  otra ventana.
- **El panel de la derecha de Trabajo se pliega del todo** desde el propio
  panel («»», junto a las pestañas) y se vuelve a abrir desde la pestaña
  «‹ Nota» del borde. El botón «Nota» de la cabecera sigue haciendo lo mismo.
- **La carpeta de intercambio**: lo que ya tenías ahí sale en «Sin proyecto»;
  no se mueve ni caduca nada de lo anterior.
- **Un clon sin remoto no enseña un error en «Versión»**: simplemente no busca
  versiones nuevas.

## 0.2.0 — 2026-10-20

La primera versión con número. Desde aquí, cada versión se publica con su
etiqueta (`v0.2.0`), su entrada en este archivo y, si hace falta, sus pasos
propios, y se actualiza con un solo comando.

### Qué tienes que hacer

🔴 **Si instalaste el hub antes de esta versión**, actualiza esta vez así:

```bash
git status --short --untracked-files=no     # tiene que salir vacío
git pull --ff-only && bash scripts/actualizar.sh --sin-bajar
```

Si `git status` enseña archivos, tienes cambios propios en el código del hub:
qué hacer con ellos está en `conocimiento/11-versiones.md` («Tengo
cambios míos en el clon»). Vale igual si llegas directamente a una versión
posterior.

`git pull` y reiniciar —lo que decía la documentación hasta ahora— **no basta
esta vez**: los servicios se generan distinto y el asistente trae instrucciones
nuevas. Si ya hiciste sólo el `git pull`, el hub te lo dice en todas las
pantallas hasta que corras `actualizar.sh`. Tus datos no se tocan.

Después de actualizar:

- **Revisa los guardrails de tus proyectos** (ver «Qué cambia»): si el
  orquestador trabaja en proyectos con `guardrail: ask`, ahora te pedirá
  confirmación la primera vez que toque cada uno en cada tarea.
- **Pulsa «Limpiar» en el chat del asistente** (rueda de ajustes) para que lea
  sus instrucciones nuevas.

### Nuevo

- **Versiones y aviso de versión nueva.** El hub sabe qué versión tiene, mira
  una vez al día si hay otra publicada y lo dice arriba en todas las pantallas.
  Nunca se actualiza solo. `/guia` tiene una sección «Versión». Se apaga con
  `HUB_BUSCAR_VERSIONES=0` (es la única consulta a internet que hace el hub por
  su cuenta).
- **`scripts/actualizar.sh`**: baja la versión, regenera los servicios con tu
  puerto y tus datos, pone al día el asistente, aplica los pasos de cada
  versión, reinicia lo que estaba en marcha y te dice qué cambió.
- **Copia diaria de la base.** `hub.db` guarda datos que no existen en ningún
  otro sitio —tus slots y sus notas, el canal, los mensajes programados, los
  encargos—, así que ahora se copia sola una vez al día, guardando las 14
  últimas, en `~/.local/share/hub/respaldos/` (o `HUB_RESPALDO`). `/respaldo`
  dice cuándo fue la última y avisa si tiene más de dos días. Esa carpeta está
  en el mismo disco: cópiala a otro sitio si quieres sobrevivir a un disco
  muerto.
- **El comando `hub` en `~/.local/bin`**, también fuera del chat del asistente.
  Lo crea `sembrar-asistente.sh` (y `actualizar.sh` si ya tenías asistente). Si
  ya tenías un `hub` ahí, no se pisa.
- **El orquestador pide confirmación** en los proyectos con `guardrail: ask`:
  una tarjeta en `/orquestador` con «Confirmar» o «No, sin ese proyecto».
- **Documentación**: `conocimiento/10-mas-pantallas.md` (Acceso, Canal,
  Encargos, Lienzos, Programados, Archivos, Máquina, Consumo y atajos), y el
  resto puesto al día con lo que el hub hace hoy.

### Qué cambia en lo que ya usabas

- 🔴 **`guardrail: ask` ahora significa algo.** Antes `auto` y `ask` se
  comportaban igual. Ahora, en un proyecto `ask`, el orquestador no abre
  sesiones, no manda trabajo, no ajusta ni compacta sin que confirmes —una vez
  por tarea y proyecto—. Si quieres que trabaje sin preguntar en un proyecto,
  ponlo en `auto`. `never` sigue igual.
- **`hub.db` no se borra nunca.** La documentación decía que se reconstruía
  escaneando; no es verdad para tus slots y notas. Si la base no abre, se
  aparta y se restaura desde la copia diaria (`conocimiento/06-problemas.md`).
- **Seguridad, dicha como es.** La terminal y el resto del hub siguen
  escuchando sólo en `127.0.0.1`. Para entrar desde el móvil está `/acceso`
  (red privada, aparatos dados de alta por QR y un interruptor aparte para la
  terminal). La documentación ya no dice que lo único que protege es el bind.
- **Los textos de la pantalla ya no citan números de reglas** internas.
- **Los servicios llevan `HUB_PORT`**: si instalaste el hub en otro puerto, el
  aviso de «el hub no contesta» y el pánico del canal miran ya el correcto.
- **`HUB_CONTEXTO_FICHERO`** se respeta también en el lado del hub (antes sólo
  lo leía la línea de estado del asistente).
- **El kit `lienzos`** está en el catálogo público (0.2): su skill dice dónde
  están de verdad las plantillas.

## 0.1.0 — hasta el 2026-10-17

Todo lo publicado antes de que el hub tuviera número de versión. No tiene
etiqueta: quien lo instaló entonces pasa a la 0.2.0 con el comando de arriba.
