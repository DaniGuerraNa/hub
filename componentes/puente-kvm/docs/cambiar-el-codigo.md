# Cambiar el código del puente

Para quien toca `src/`, `tests/` o `.claude/` (Claude incluido). Está aquí y no
en `CLAUDE.md` porque `CLAUDE.md` va entero en cada llamada de la sesión del
puente, y casi ninguna cambia el código.

- `uv run --directory "${PUENTE_CODIGO:-.}" --frozen pytest` en verde antes de
  cerrar nada, mirando el código de salida.
  El flujo completo se prueba contra el Mac simulado (`simulador.py`) y el
  cliente del JetKVM contra un JetKVM falso por WebRTC real
  (`tests/jetkvm_falso.py`). Las pruebas usan su propia carpeta de datos, su
  propio archivo de contraseña y un puerto libre: nunca los de verdad.
- Una prueba que levanta un tmux propio lo nombra con el pid de pytest y lo
  apaga —servidor y socket— en un finalizador registrado al crearlo
  (`tests/tmux_pruebas.py`: `propio(request)`). La pasada barre al empezar los
  de pasadas muertas y falla al acabar si deja uno suyo (C-0564 del hub).
- Lo que se ve se comprueba en un navegador (Playwright), no se razona.
- El protocolo del JetKVM, sacado de su firmware, está en
  `docs/protocolo-jetkvm.md`. Lo que no se ha visto con el aparato delante
  está marcado como no verificado: no lo des por bueno. Si el cliente no
  conecta, la última sección de ese documento dice cómo buscarlo.
- Lo versionado no nombra a nadie: ni nombres, ni correos, ni rutas de la
  carpeta personal de nadie.
- Español en el código, comentarios que explican el porqué.
- 🔴 **Lo del teléfono va en `movil.py` y en nada más.** El servidor escucha
  en dos puertos de `127.0.0.1`: la web (8794), que no se publica nunca, y el
  del teléfono (8797), que la persona publica en su red privada.
  `movil.por_puerto` decide por el socket, no por el `Host`, y por el del
  teléfono sólo se llega a `crear_app_movil`: mirar, y pedirle a Claude que
  mire (`pedidos.py`), cada petición con su interruptor, el nombre y el
  aparato que confirma el hub (`/api/acceso/aparato`), y los POST con el
  Origin exacto. Una ruta nueva para el teléfono se añade ahí, y nunca una
  que teclee, haga clic, cambie ajustes o abra la terminal.
- 🔴 **Lo que pide el teléfono va con el alcance «sólo navegar»**
  (`navegar.py`), y se impone en `Motor._pulsar` y `Motor.clic`: si añades
  otro camino al teclado o al ratón para Claude, pasa por esos dos o
  comprueba `control.alcance`. La lista de teclas y el clic sólo en el icono
  de Teams no se amplían con una tecla que escriba, envíe o confirme (Enter,
  espacio, letras, Tab).
- La vigilancia de Teams (`vigilancia.py`) no guarda imágenes: sólo la huella
  reducida de la zona del icono en `ajustes.json`. Nunca escribas fotogramas
  ni recortes a disco. El lector de nombres (`ocr.py`) recibe el recorte por
  la entrada estándar y sólo devuelve un nombre de la lista de la persona.

- 🔴 **Las reuniones grabadas no se leen desde el puente** (decisión 494 del
  hub, `compartir.py`). Lo que Claude puede leer de una lo elige la persona en
  el panel «Reuniones para Claude», que escribe `compartida.json` (sólo desde
  su petición, con `Origin`); el texto y las fotos los sirve el hub, que es
  quien comprueba lo compartido, por `movil.al_hub` —el único cliente hacia el
  hub—. Ninguna ruta ni herramienta nueva abre la carpeta de una reunión, ni da
  el audio, ni apunta en la bitácora lo que se dijo: sólo qué reunión y qué partes.

- **Las mediciones de uso (`mediciones.py`) son una lista cerrada.** Nunca
  añadas a `mediciones.ESQUEMA` una clave de texto libre (un nombre, una ruta,
  un motivo escrito, lo tecleado, una coordenada): si hace falta distinguir
  casos, una lista cerrada de palabras. Sólo `mediciones.py` lee y escribe
  `PUENTE_HOME/mediciones/`; lo que pasa muchas veces por segundo suma en
  `mediciones.SUMAS`, nunca escribe una línea. Una herramienta nueva del
  MCP va también en `mediciones.HERRAMIENTAS` (lo comprueba una prueba), y la
  prueba canario de `tests/test_mediciones.py` tiene que seguir pasando.

## Los permisos de la sesión de Claude

- `.claude/settings.json`: lo que se permite y lo que se niega, los hooks y el
  servidor. **Sin reglas «ask»**: lo cargan los dos modos, y en «Sin pedir
  permisos» una «ask» seguiría preguntando antes de cada clic.
- `.claude/preguntar.json`: las reglas «ask». `terminal.ajustes_de_sesion` las
  suma por `--settings` sólo en el modo normal. Una herramienta nueva del
  servidor MCP lleva su regla en uno de los dos (lo comprueba una prueba).
- La sesión no carga los ajustes de usuario de Claude Code de quien la abre
  (`--setting-sources project,local --strict-mcp-config`): de ellos sólo se
  lleva la lista cerrada `terminal.DE_LA_PERSONA` y sus «deny» (y, en el modo
  normal, sus «ask»), y lleva siempre `terminal.SIEMPRE` (sin control remoto
  ni lo sincronizado de claude.ai). Si una función necesita algo más de ahí,
  se añade a esa lista a propósito, no se abre la fuente entera.
- Lo que lanza Claude Code va con esas mismas banderas también en la shell que
  queda al cerrarse (`terminal._shell_de_despues`): un `claude` sin ellas
  cargaría lo personal y ninguna «ask».
- Los «deny» que protegen los datos del puente (`ajustes.json`, que guarda el
  teclado en uso y las teclas reservadas; `teclados/**`, las medidas; las
  reuniones) van con la ruta por omisión, `~/.local/share/puente-kvm`. Claude
  Code no lee variables en sus reglas: con otro `PUENTE_HOME`, **no cubren
  nada**, y hay que añadir a mano las mismas reglas con esa ruta.

## Límites conocidos

- **Las huellas de la calibración del teclado (C-0481) y las de
  `comprobar_huella` se fían de Claude.** Puede leer `ronda.filas` de la medida
  (los datos del puente se leen sin preguntar) y calcular las huellas con Bash
  en vez de leerlas de la rejilla: la verificación probaría la tabla contra sí
  misma. Es el mismo modelo de confianza que la huella de una lectura, y no se
  cambia: la barrera es que la persona ejecuta la consulta y ve el resultado.
