# CLAUDE.md — el hub

Este repositorio es el **hub**: un índice de proyectos, sesiones de trabajo y
capacidades, que corre en la máquina del usuario. `README.md` explica qué hace.

## Si te piden instalarlo

Usa la skill **`instalar-hub`**. Trae el procedimiento entero: qué comprobar, qué
pedir permiso antes de tocar, y cómo verificar que quedó funcionando.

🔴 **No instales nada del sistema sin permiso explícito, una cosa cada vez.**
Estás en la máquina de alguien.

## Si te piden actualizarlo

Sigue `conocimiento/11-versiones.md`. Lo más fácil para la persona es el botón
de la pantalla **Actualizaciones** (`/actualizaciones`), que hace lo mismo que
`actualizar.sh`. Si lo haces tú desde la terminal, antes de correr nada:

- **Localiza el clon que usan los servicios**
  (`systemctl --user show hub-web -p WorkingDirectory`). Puede no ser la carpeta
  en la que estás. En Windows el hub vive dentro de WSL: desde PowerShell o una
  copia en el disco de Windows no se actualiza.
- **Si hay cambios sin commitear en el clon, son del usuario.** No fuerces el
  pull ni hagas `stash` por tu cuenta. Lee el `git diff`, explícale en una
  frase para qué era cada cambio y si la versión nueva lo trae resuelto. Lo
  habitual son arreglos de urgencia, y lo que se recomienda es guardar copia
  (`git diff > ~/cambios-hub-<fecha>.patch`) y descartarlos con
  `git restore .`. Si algo es suyo y quiere conservarlo, va a una rama. La
  receta está en ese documento. **Descarta sólo con su sí.**
- **Lo que hace `actualizar.sh` es parte de actualizar: córrelo entero.**
  Apunta la versión en `~/.local/share/hub/version.json`, el código nuevo
  añade a la base las tablas o columnas que le falten (no borra ni cambia lo
  que hay), y refresca los archivos del asistente dejando al lado un
  `.antes-<fecha>` de cada uno. El asistente lo sembró el hub, no es un
  proyecto del usuario. Correr los pasos a mano para saltarse alguno deja la
  instalación a medias.
- **Si `actualizar.sh` falla, no vuelvas atrás ni restaures nada por tu
  cuenta.** Mira primero cómo acabó: si la web nueva no contestaba, ya volvió
  solo a la de antes y lo dice; no hay nada que deshacer, y no se reintenta
  hasta que salga otra versión. Si no, al final dice «Para volver a como estaba»: el commit de antes y
  dónde quedaron las copias de las bases (`antes-hub-<fecha>.db`,
  `antes-secretario-<fecha>.db`). Explícale qué falló y qué haría cada
  opción —arreglar y reintentar, o volver con esos comandos—, y lo decide.
  Poner una copia en su sitio pisa lo escrito desde entonces: sólo con su sí,
  y como dice `INSTALAR.md`, «Volver a la versión anterior».
- **Lo que no haces tú por tu cuenta:** editar el registro (`projects.yml`),
  cambiar guardrails o tocar los repos de sus proyectos. Si una versión
  recomienda cambiar algo ahí, se lo dices y lo decide el usuario.
- **Lee el «Qué tienes que hacer» de todas las versiones que cruza**, no sólo
  de la última: cada una puede pedir un paso.
- **Si el encargo acaba con «cierra este encargo con una sola orden»**
  (`scripts/informe.sh cerrar …`), córrela al terminar, haya salido bien o
  no, con valores de las listas que da. Apunta un informe de fallo sin datos
  de la persona. **No mandes informes ni actives el envío tú**: eso lo decide
  ella desde la Guía.

## Si te piden usarlo

| Piden… | Skill |
|---|---|
| «anexa mi proyecto», «registra este repo» | `anexar-proyecto` |
| «crea un proyecto» | `nuevo-proyecto` |
| «aplica el kit X» | `aplicar-kit` |
| «quiero un kit para X» | `nuevo-kit` |
| «mantén el kit X» | `mantener-kit` |
| «¿cómo hago X en el hub?» | `sobre-el-hub` |
| «hazme un diagrama», «ponlo en el hub» | `lienzos` |

## Las tres reglas del hub

1. **El hub indexa; nunca mueve ni copia contenido de otros proyectos.** Si algo
   necesita escribir dentro de un proyecto ajeno, lo hace un agente corriendo
   ahí, con el usuario mirando — no el servidor. La única excepción es
   estrecha: el secretario puede correr, sobre una lista, un comando preparado
   que el usuario marcó `ejecutable: true` en su `comandos.yml` (clonar
   repos), con su sí en Pendientes a cada orden; sólo crea carpetas nuevas y
   nunca entra en una que ya exista. No marques un comando como ejecutable
   por tu cuenta: ese archivo es suyo. La otra es el gestor de archivos de la web
   (experimental, apagado de fábrica): es la mano del usuario, sólo desde la
   web y nunca para un agente; no lo enciendas tú.
2. **Nunca se almacena un secreto.** Sólo datos de conexión y un puntero a dónde
   vive la credencial. El hub comprueba si el puntero existe; jamás lo abre.
3. **Nada automático.** No archiva, no expira y no hace push. Mide y muestra;
   la acción es del usuario. La única excepción son unos pocos avisos por
   Telegram de una lista cerrada, y sólo si el usuario activa el canal.
   Y una más: si el usuario enciende «Cerrar» en Equipos, el hub cierra lo que
   abrió una sesión de Claude que se pasa de memoria. Viene en «Avisarle».
   Lo que sugiere el secretario no es un aviso: espera en su pantalla hasta que
   el usuario lo abre. Y lo que lleva 14 días sin uso sólo se ofrece cerrar en
   un plegable de Trabajo, con su botón y su confirmación: nunca un aviso, una
   cifra en el raíl ni un cierre solo.

## Si te piden cambiar el código

- **Los tests se corren antes de cerrar nada:** `uv run pytest`.
- **Un test que levanta un tmux propio lo nombra con el pid de pytest y lo
  apaga** —servidor y socket— en un finalizador registrado al crearlo
  (`tests/arnes_tmux.py`: `nombre()` y `apagar`). La suite barre al empezar los
  de pasadas muertas y falla al acabar si deja uno suyo.
- **El registro del usuario es `~/.local/share/hub/projects.yml`**, fuera del
  repo. No lo edites para «probar»: son sus datos.
- **La base de datos es sobre todo un índice**: lo que se mide se reconstruye
  escaneando. Pero los slots, sus notas, el canal, los programados y los
  encargos **sólo viven ahí**; y fuera de ella, en `voz/`, el glosario del
  dictado y su vocabulario (`vocabulario.db` y su clave: palabras contadas y qué día y hora se dictó, nunca lo dictado). 🔴 Nunca la borres «para empezar limpio»; si
  hace falta, se aparta (`conocimiento/06-problemas.md`). Y no metas en ella
  nada nuevo que no se pueda reconstruir sin dejarlo dicho.
- **Sin dependencias nuevas en el navegador.** Nada de CDN ni de bundler: Jinja,
  formularios normales y JavaScript en `static/`.
- **Español** en nombres, comentarios, tests y en la interfaz.
- **El sistema visual manda: la fuente es el `:root` de `templates/base.html`.**
  Colores, radios (`--r-*`) y escala de letra (`--letra-1…6`) salen de sus
  tokens, nunca de valores escritos a mano; sin sombras (salvo lo que flota) ni
  degradados, y una sola acción principal (`.cta`) por región. Un radio
  literal con el valor de un token, un color fuera de `:root` y cada tamaño de
  letra o `style=""` escrito a mano de más los para
  `tests/test_css_componentes.py`, que lleva un tope por archivo que sólo baja.

### Las reglas de seguridad del código

El código las cita por número («regla dura N», «decisión N»); esos números
vienen del repositorio de desarrollo, que no se publica. Lo que dicen:

- **No se escribe en un panel de tmux cuyo contenido no se conoce.** Pegar en
  una shell ejecuta comandos reales. La excepción es acotada: sólo donde el hub
  comprueba, en el instante de escribir, que dentro corre un agente (Claude
  Code o Codex), o en una ventana que acaba de crear y sin pulsar Enter. Texto
  por `load-buffer` + `paste-buffer -p`; teclas sueltas sólo de una lista
  cerrada.
- **Todo destino de tmux se valida contra `NOMBRE_VALIDO`** antes de llegar a la
  línea de comandos. Un nombre que venga de la URL sin validar es inyección.
- **Todo lo que se pasa a una shell va con `shlex.quote`.** Un prompt o una
  plantilla son texto libre.
- **El token de Telegram sólo lo leen los servicios del canal** (`hub-canal`,
  `hub-encargos`), nunca `hub-web`, que es el que expone el puerto. Lo mismo
  con las llaves del secretario (su sesión de Telegram, su acceso a Google
  Calendar): sólo las abre `hub-secretario`; la web sólo deja y lee cosas en su
  base.
- **`api.py` es la única costura de lectura.** Una plantilla o una ruta que
  consulta SQL o lee archivos por su cuenta es un defecto.
- **El JavaScript se prueba ejecutándolo**, no sólo pidiendo la página: un 200
  no detecta un script que revienta al arrancar.

## Lo que no debes hacer

- **No expongas el puerto a la red.** La terminal del hub da acceso de shell,
  así que escucha sólo en `127.0.0.1`: nunca `0.0.0.0` ni internet, ni «un
  momento para probar». Para entrar desde otro aparato existe la pantalla
  Acceso (red privada, nombres exactos, aparatos dados de alta y la terminal
  tras su interruptor); ver `conocimiento/10-mas-pantallas.md`. No la debilites:
  nada de comodines en los nombres, nada de saltarse el alta. El Puente KVM
  tiene lo mismo: desde fuera, sólo su puerto para otros aparatos, nunca el de
  su web en la PC (`conocimiento/15-puente-kvm.md`).
- **No pares contenedores en lote.** Docker se acciona de uno en uno y por nombre
  exacto: en el Docker de alguien conviven contenedores de varios proyectos.
- **No inventes cifras.** Si una medición no se puede defender, no se muestra.
