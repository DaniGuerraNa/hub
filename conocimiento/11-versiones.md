# Versiones y actualizar

## Qué versión tengo

En [Actualizaciones](/actualizaciones) (en el menú, **Ajustes**). Ahí salen:

- **la tuya**: la del código de tu carpeta del hub;
- **si la actualización está terminada**: `actualizar.sh` la apunta al acabar;
- **la última publicada**: el hub la mira cada hora, y otra vez al entrar en
  esa pantalla. «Comprobar ahora» la mira en el momento.

## Cómo me entero de que hay una nueva

Arriba, en todas las pantallas, sale «Hay una versión nueva del hub» con un
enlace a Actualizaciones, y en el menú, **Ajustes** lleva un aviso. El hub lo
sabe porque pregunta al repo publicado qué etiquetas tiene (`git ls-remote`, no
baja nada) cada hora y al entrar en Actualizaciones. Es la única
consulta a internet que hace por su cuenta; si no la quieres, arranca el hub
con `HUB_BUSCAR_VERSIONES=0`. Un clon sin remoto (`origin`) no tiene a quién
preguntar, y la pantalla lo dice así. Si la consulta falla, dice que no se
pudo consultar y deja lo que contestó git plegado debajo; si lleva más de dos
horas sin mirarse, lo marca «atrasado» en vez de prometer que mira cada hora.

🔴 **El hub nunca se actualiza solo.** Avisar es información; actualizar lo
decides tú.

## Cómo actualizo

**Con el botón:** en [Actualizaciones](/actualizaciones), «Actualizar ahora».
Te pide confirmación, y la pantalla va enseñando lo que pasa. A mitad, el hub
se reinicia y la página se queda unos segundos sin contestar: es normal, y
vuelve sola con la versión nueva.

**O en la terminal**, en la carpeta del hub:

```bash
bash scripts/actualizar.sh
```

Las dos formas hacen lo mismo, todo lo que una versión necesita:

- baja el código, y sólo si avanza en línea recta;
- copia tus bases tal como están, antes de tocarlas;
- aplica los pasos propios de esa versión;
- regenera los servicios con tu puerto y tus datos;
- reinicia lo que estaba en marcha;
- pone al día el asistente;
- comprueba que el hub contesta, que lo que reinició sigue en marcha y que el
  muestreo late;
- al final te enseña qué cambió.

Si usas el **Puente KVM**, también lo reinicia, salvo que esté ocupado: en la
pantalla de la actualización se cuenta cómo quedó, y lo que falte (reiniciarlo
o reabrir la conversación de Claude) son botones de la pantalla del puente,
sin comandos ([Puente KVM](/puente)).

Tus datos (`~/.local/share/hub/`) no se borran ni se editan. Lo único que
cambia ahí es lo que la versión necesita: se apunta la versión instalada
(`version.json`), y la base recibe las tablas o columnas nuevas, sin perder
lo que tenía. Del asistente se refrescan sus archivos, y cada uno que cambia
queda al lado con `.antes-<fecha>`. Y en `respaldos/` queda la copia de
`hub.db` y de la memoria del secretario de justo antes de actualizar
(`antes-hub-<fecha>.db`, `antes-secretario-<fecha>.db`; las tres últimas de
cada una).

Si algo falla, para ahí y lo dice, y la versión no se da por instalada.
Arregla lo que diga y vuelve a correrlo: retoma desde el principio sin
problema. Si ya bajaste el código a mano, usa `--sin-bajar`.

Falla también si, después de reiniciar, el muestreo no late en un minuto o no
sigue en marcha: el hub contestaría, pero sin muestreo no se guarda qué
ventanas tenías. **Lo opcional no la para:** si el asistente no se pone al
día, o el canal, los encargos o el secretario no arrancan, te lo dice, lo
apunta como informe de fallo y la versión se instala igual; un servicio
parado se arranca luego con su botón en [Máquina](/maquina).

Si algo la para, en [Actualizaciones](/actualizaciones) sale **Resolver con
Claude**: abre una ventana con Claude en la carpeta del hub y el encargo
escrito —actualizar, y si para, averiguar por qué y arreglarlo—, pidiéndote
permiso para cada paso o sin pedirlo, como elijas junto al botón (ver
«Ventanas de Claude» en `10-mas-pantallas.md`). Lo lanzas tú con Enter. Cada fallo queda además
apuntado, sin datos tuyos, en la Guía → [Informes de
fallos](/guia#informes-fallos).

## Qué modelos de Claude usa el hub

En [Actualizaciones](/actualizaciones#modelos), en **Modelos de Claude**, sale
qué modelo hace cada cosa: Opus, el orquestador y las sesiones que abre;
Sonnet, hablar con el secretario, el asistente y las ventanas de «Preparar con
Claude»; Haiku, lo rápido del secretario; Fable, sólo si lo pides por su nombre.

**Suben solos.** El hub le pregunta a tu Claude Code cuál es el más nuevo de
cada tipo, y usa ése. Así que cuando actualizas Claude Code (`claude update`),
en unos diez minutos lo que se abra ya va con los modelos nuevos; lo que
estaba abierto sigue con el suyo. Preguntarlo no gasta ni sale a internet. El
hub no actualiza Claude Code: eso lo haces tú.

**Si un modelo nuevo va peor**, gasta demasiado o tu cuenta todavía no lo
tiene (una ventana que se cierra nada más abrirse), pulsa **Usar los que trae
el hub**: se queda con ésos, que sólo cambian al actualizar el hub. **Usar
siempre el más nuevo** lo devuelve a como venía.

**«Claude Code atrasado»** quiere decir que el tuyo no conoce modelos que el
hub ya trae: se usan los del hub, pero conviene actualizarlo.

Si en el `modelos.yml` del secretario pusiste un modelo por su nombre completo
(`claude-sonnet-5`), el secretario usa ése y no sube solo; con el nombre corto
(`sonnet`), sí.

## Volver a la versión de antes

Si falla después de haber empezado a tocar algo, al final te dice **cómo
volver a como estaba**: el commit exacto en el que estaba tu carpeta antes de
bajar, y dónde quedaron las copias de tus bases. Son dos comandos:

```bash
git checkout <commit de antes>
bash scripts/actualizar.sh --sin-bajar
```

**Si el hub nuevo no arranca, vuelve solo al de antes**, y la pantalla
Actualizaciones lo dice: puedes seguir usándolo, también desde el teléfono, sin
hacer nada. No la vuelvas a intentar hasta que salga una versión arreglada. (Si
la versión ya había cambiado algo tuyo con un paso propio, no vuelve solo: te
dice cómo.)

🔴 **Las copias de tus bases no las pone en su sitio nunca**: hacerlo
pisaría lo que hayas escrito desde entonces. Casi nunca hacen falta; si el hub
de antes no arranca con la base como quedó, cómo usarlas está en `INSTALAR.md`,
«Volver a la versión anterior». Si vas a la 0.31.0 o a una anterior, hay ahí un paso
previo: quitar el tope de tus sesiones y lo que el hub añadió a tu Claude Code.

## Dónde está «la carpeta del hub»

Es el clon desde el que corren los servicios, y no tiene por qué ser la
carpeta en la que estés. En Windows el hub vive **dentro de WSL**: el comando
se corre en la terminal de Ubuntu, no en PowerShell ni en una copia del repo
en el disco de Windows. Para saber cuál es:

```bash
systemctl --user show hub-web -p WorkingDirectory
```

Sin servicios, es la carpeta desde la que lanzas `bash scripts/arrancar.sh`.

## Tengo cambios míos en el clon

Si tocaste el código del hub —o se lo pediste a una sesión de Claude—,
`actualizar.sh` (y `git pull`) paran antes de pisarlo y lo dicen.

**Lo habitual es que sean arreglos de urgencia**: algo no funcionaba y se
parcheó ahí mismo. La versión nueva casi siempre los trae resueltos, así que
lo que conviene es mirar para qué eran, guardar una copia y descartarlos:

```bash
git diff                                 # para qué eran
git diff > ~/cambios-hub-$(date +%Y%m%d).patch   # la copia, por si acaso
git restore .                            # descarta sólo cambios del código del hub
bash scripts/actualizar.sh
```

`git restore .` sólo deshace cambios en archivos del repo del hub. Tus datos
(`~/.local/share/hub/`: el registro, la base, los respaldos) y tus proyectos
están fuera y no se tocan.

Si después de actualizar vuelve a fallar lo que parcheaste, **cuéntalo** con
esa copia: es la forma de que el arreglo llegue a la versión publicada.

Si en cambio son algo tuyo que quieres conservar, guárdalos en una rama:

```bash
git switch -c mis-cambios-$(date +%Y%m%d)
git commit -am "Mis cambios antes de actualizar"
git switch main
bash scripts/actualizar.sh
```

El hub queda **sin** ellos; siguen en esa rama. `git stash` también sirve,
pero reaplicarlo encima de la versión nueva suele dar conflictos, y un stash
olvidado no se ve en ningún sitio.

## «Falta terminar de actualizar»

Ese aviso rojo arriba significa que el código de tu carpeta es más nuevo que lo
que se instaló del todo. Normalmente es porque hiciste `git pull` y reiniciaste,
sin `actualizar.sh`. El hub funciona, pero le faltan pasos: los servicios o el
asistente pueden ser los de la versión anterior. Se arregla con el botón
«Terminar ahora» del propio aviso, o con `bash scripts/actualizar.sh --sin-bajar`.

**Si instalaste el hub antes de la 0.2.0**, es lo que verás la primera vez: esa
versión es la primera con número, y antes no existía `actualizar.sh`. Esa vez,
en la carpeta del hub:

```bash
git status --short --untracked-files=no     # si sale algo, mira «Tengo cambios míos en el clon»
git pull --ff-only && bash scripts/actualizar.sh --sin-bajar
```

Da igual a qué versión llegues: el comando es el mismo, y al final te enseña
lo que cambió en todas las que cruzaste.

## Qué cambió en cada versión

En [`CHANGELOG.md`](../CHANGELOG.md), en la carpeta del hub. Cada versión dice qué
tienes que hacer tú, qué hay nuevo y qué cambia en lo que ya usabas. Lo que
cambia de comportamiento va ahí siempre: si algo empezó a funcionar distinto
después de actualizar, ahí está el porqué.

## Si después de actualizar algo va mal

- **Una pantalla rara:** recarga con **Ctrl+Shift+R**. Parte de la interfaz son
  archivos que el navegador guarda.
- **El chat del asistente sigue con las instrucciones de antes:** pulsa
  «Limpiar» en su rueda. Lo anterior de sus archivos queda al lado, con
  `.antes-<fecha>`.
- **Un servicio que tú habías retocado a mano:** el de antes queda al lado, con
  `.antes`, en `~/.config/systemd/user/`.
- **La base:** hay una copia por día en `~/.local/share/hub/respaldos/`. Cómo
  restaurarla está en [`06-problemas.md`](06-problemas.md).
- **Nada de eso:** en Actualizaciones, «Contar un fallo o una idea» lo deja
  escrito para quien mantiene el hub, con tu versión ya puesta
  ([`06-problemas.md`](06-problemas.md), «Contárselo a quien mantiene el hub»).
