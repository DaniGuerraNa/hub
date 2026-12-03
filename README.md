<p align="center">
  <img src="docs/portada.png" alt="hub: un centro de mando local donde agentes de IA trabajan con permisos, memoria y supervisión humana" width="100%">
</p>

<p align="center">
  <a href="https://github.com/DaniGuerraNa/hub/releases"><img src="https://img.shields.io/github/v/tag/DaniGuerraNa/hub?label=versi%C3%B3n&sort=semver&color=5fb3ff" alt="versión"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/licencia-MIT-8fe3b0" alt="licencia MIT"></a>
  <img src="https://img.shields.io/badge/python-3.12-3776ab" alt="Python 3.12">
  <img src="https://img.shields.io/badge/tests-6.800%2B-2ea043" alt="más de 6.800 tests">
  <img src="https://img.shields.io/badge/escucha-s%C3%B3lo%20127.0.0.1-b48cff" alt="escucha sólo en 127.0.0.1">
</p>

<p align="center">
  <b>Indexa tus proyectos, guarda tus sesiones de terminal y pone agentes de IA a trabajar en ellos sin perder el control.</b><br>
  Corre en tu máquina. No manda nada fuera salvo lo que actives tú.
</p>

<p align="center">
  <a href="docs/presentacion.mp4">▶ Vídeo de 2 minutos (mp4)</a> ·
  <a href="#empezar">Empezar</a> ·
  <a href="#qué-hace">Qué hace</a> ·
  <a href="#cómo-está-hecho">Cómo está hecho</a> ·
  <a href="conocimiento/INDICE.md">Documentación</a>
</p>

<p align="center">
  <img src="docs/recorrido.webp" alt="Recorrido: el panorama, la terminal en el navegador, el teléfono y el secretario" width="900">
</p>

---

## Por qué existe

Unas veinte ubicaciones activas —repos, servidores, sesiones de terminal,
chats— no caben en la cabeza de una persona. El hub nace para dos cosas:

- **No perder el rastro** cuando se cierra WSL o se apaga la PC. Un demonio va
  fotografiando tus sesiones de tmux, así que al volver sabes exactamente qué
  tenías abierto y en qué estabas.
- **No olvidar lo que ya construiste.** Agentes, skills, scripts y kits que
  hiciste, funcionan, y dejas de usar porque se te olvida que existen.

Y de paso mide lo que nadie mide: **cuántos commits tuyos no están en ningún
remoto**. Nació de descubrir 473 que se habían dado por perdidos.

## Qué hace

| | |
|---|---|
| 🧭 **Panorama** | Lo que pide atención hoy: sesiones abiertas con su proyecto y su rama, commits sin respaldo, sesiones perdidas tras un corte |
| 🖥️ **Trabajo** | Una **terminal de verdad** en el navegador (tus ventanas de tmux, por WebSocket), con tus líneas de trabajo a la izquierda y la nota de cada una a la derecha |
| 📱 **Desde el teléfono** | La misma vista apilada, con barra de teclas y dictado. Entra por una red privada y desde aparatos dados de alta con un QR |
| ✦ **Secretario** | Un asistente con memoria que lee las fuentes que le das (reuniones, notas, Telegram, correo, calendario), te contesta diciendo de dónde lo sacó y te recuerda lo que quedaste en hacer. Viene apagado |
| ⇄ **Orquestador** | Le das una tarea y él se la pide a la sesión de Claude Code de cada proyecto, paso a paso, con el alcance que le concedas por proyecto |
| 💡 **Tablero y talleres** | Las ideas se apuntan en una línea (escritas o dictadas) y esperan sin interrumpir; en Talleres ves trabajar a cada sesión y a sus subagentes |
| ⌨️ **Puente KVM** | Para quien tiene un JetKVM: Claude lee y escribe en un Mac donde no se puede instalar nada, viendo su pantalla y tecleando como un teclado USB. Lo que escribe lo apruebas tú |
| 🎙️ **Reuniones y Navegante** | Graba una reunión y la transcribe en tu máquina; Claude saca el resumen y las tareas del texto. Y un navegador que maneja Claude, con un guardián que pausa lo que modifica |
| ✎ **Estudio** | Una web aparte donde alguien que no programa hace su propia aplicación hablando con Claude Code |
| 🛡️ **Respaldo, máquina y servicios** | Cuánto trabajo tuyo no está en ningún otro sitio, cómo está el equipo cuando no hay nadie delante y de quién es cada contenedor antes de pararlo |

## En imágenes

<table>
  <tr>
    <td width="50%"><img src="docs/panorama.jpg" alt="Panorama"><br><sub><b>Panorama</b>: cada sesión, con su proyecto y su rama</sub></td>
    <td width="50%"><img src="docs/trabajo.jpg" alt="Trabajo"><br><sub><b>Trabajo</b>: la terminal, los proyectos y la nota del slot</sub></td>
  </tr>
  <tr>
    <td width="50%"><img src="docs/secretario.jpg" alt="Secretario"><br><sub><b>Secretario</b>: pregúntale por lo pendiente</sub></td>
    <td width="50%" align="center"><img src="docs/telefono.jpg" alt="Trabajo en el teléfono" width="210"><br><sub><b>En el teléfono</b>: la misma terminal, apilada</sub></td>
  </tr>
</table>

<sub>Capturas de una instalación de demostración, con datos de ejemplo y la interfaz nueva (vista previa: se enciende por aparato, al pie de la Guía).</sub>

## Empezar

```bash
git clone https://github.com/DaniGuerraNa/hub.git
cd hub
```

Abre Claude Code en esa carpeta y dile **«instala este repo»**. Comprobará qué
te falta, te lo dirá con su consecuencia, y no instalará nada sin preguntarte.

A mano: `bash scripts/doctor.sh` y luego `bash scripts/instalar.sh`. El detalle
está en [`INSTALAR.md`](INSTALAR.md).

Cuando termine, el hub está en <http://127.0.0.1:8787> y la portada te guía
hasta declarar tu primer proyecto.

### Qué necesitas

WSL o Linux con `git`, `tmux`, [`uv`](https://astral.sh/uv) y
[Claude Code](https://claude.com/claude-code). Python 3.12 no hace falta
tenerlo: uv lo descarga solo. `systemd --user` es lo normal para que arranque
solo, pero sin él también funciona (`--sin-servicios`). Opcionalmente `docker`
y `rg`. Navegante y Reuniones traen su propio componente y se preparan
desde su pantalla ([`conocimiento/12`](conocimiento/12-navegante-y-reuniones.md)).
El Puente KVM viene apagado y se enciende en la Guía
([`conocimiento/15`](conocimiento/15-puente-kvm.md)); lo mismo el estudio, del
kit `estudio` ([`conocimiento/16`](conocimiento/16-estudio.md)). El
diagnóstico te lo dice todo:

```bash
bash scripts/doctor.sh
```

### Actualizar

Con el botón de la pantalla **Actualizaciones**, o:

```bash
bash scripts/actualizar.sh
```

Baja la versión, regenera los servicios, pone al día el asistente, aplica los
pasos propios de cada versión, reinicia lo que estaba en marcha y te enseña qué
cambió ([`CHANGELOG.md`](CHANGELOG.md)). Tus datos viven en
`~/.local/share/hub/`, fuera del repo, y no se tocan; antes de los pasos de
versión se copian tus bases, y si algo falla te dice cómo volver a la versión
de antes. Si algo se ve raro después, recarga con **Ctrl+Shift+R**.

El hub te avisa arriba, en todas las pantallas, cuando hay una versión nueva
publicada; nunca se actualiza solo. Y si hiciste sólo `git pull`, te avisa de
que falta terminar.

🔴 **Si lo instalaste antes de la 0.2.0**, esta vez: `git pull && bash
scripts/actualizar.sh --sin-bajar`.

### Las ramas

| Rama | Qué hay |
|---|---|
| `main` | **La que quieres.** Es lo que se ha usado, no sólo lo que compila |
| `qa` | En pruebas, camino de `main` |
| `dev` | Todo lo que se va haciendo. Se rompe |

`git clone` te deja en `main` sin que hagas nada. Cada versión que llega a
`main` lleva su etiqueta (`vX.Y.Z`) y su entrada en `CHANGELOG.md`.

## Cómo está hecho

```mermaid
flowchart LR
    tu(["Tú<br/>navegador o teléfono"]) -->|"HTTP y WebSocket<br/>127.0.0.1 o red privada"| web["hub-web<br/>FastAPI + Jinja"]
    web -->|"terminal (pty)"| tmux[["tmux<br/>Claude Code en cada proyecto"]]
    snap["hub-snapshotter<br/>cada 20 s"] --> tmux
    snap --> db[("hub.db<br/>SQLite")]
    web --> db
    sec["hub-secretario<br/>memoria y fuentes"] --> mem[("memoria del<br/>secretario")]
    web --> mem
    reles["hub-canal · hub-encargos<br/>bots de Telegram"] --> db
    web -.-> puente["Puente KVM<br/>componente aparte"] -.-> mac["otro equipo<br/>vía JetKVM"]
```

Cinco servicios de usuario, separados por **las llaves que abre cada uno**: la
web, que es la que expone el puerto, nunca ve el token de un bot; sólo el
secretario abre las de sus fuentes. Python 3.12, FastAPI, Jinja sin build de
frontend, SQLite, tmux, xterm.js vendorizado y `systemd --user`.

**Tú declaras tus proyectos en un archivo de texto** —
`~/.local/share/hub/projects.yml`— y todo lo demás sale de ahí. La base de
datos es sobre todo un índice que se reconstruye escaneando, pero tus slots,
sus notas, el canal, los programados y los encargos **sólo viven en ella**: no
la borres; si da problemas, apártala (ver `conocimiento/06`).

**El hub no toca tus proyectos.** Los lee, los mide y te dice lo que ve.
Cuando algo hay que escribir dentro de uno, lo propone y lo escribe Claude
contigo mirando. La única mano que escribe directamente es la tuya: el gestor
de archivos de la web, experimental y apagado de fábrica.

**No hay nada automático.** No archiva, no expira y no hace push por ti. Mide
y muestra; la acción es tuya. Las excepciones son una lista cerrada de avisos
(una sesión que te espera, el hub sin latido, la salud del equipo) y los
recordatorios del secretario, y sólo si los activas.

**Los agentes, con correa.** Cada proyecto lleva su `guardrail`: `never`
bloquea todo lo que actúa sobre él, aunque lo pidas desde la interfaz; `ask`
hace que el orquestador te pida confirmación en cada tarea; `auto` no
pregunta. El alcance lo concedes tú en una pantalla y lo comprueba el código,
nunca el prompt.

**Probado de verdad.** Más de 6.800 tests: unidad, extremo a extremo con tmux
real, el JavaScript ejecutado y cada pantalla abierta en un Chromium a 390 y a
1200 px. Un test impide que en lo publicado salgan nombres, rutas o clientes.

<details>
<summary><b>Los botones que lanzan un agente</b></summary>

Casi todo el hub sólo mide y muestra. Estas acciones son la excepción y conviene
saber cuáles son, porque abren una ventana de tmux con `claude` dentro de una
carpeta:

| Botón | Dónde | Sobre qué |
|---|---|---|
| **Proyecto nuevo** | Panorama | Una carpeta **vacía** que crea el hub |
| **Kit nuevo** | Inventario → Kits | Una carpeta **vacía**, desde la plantilla |
| **Crear capa base** | Pantalla del proyecto | Un repo tuyo que ya existe |
| **Lanzar mantenedor** | Inventario, sobre un kit | El repo de ese kit |
| **Una tarea** al orquestador | Orquestador | Las sesiones de los proyectos a los que le diste alcance en Orquestador → Permisos |
| **Entrevistar** e **Implementar** | La ficha de un encargo | La carpeta de ese encargo, dentro de los datos del hub |
| **Preparar con Claude** | Donde algo falta por configurar | Una ventana con el encargo escrito; lo lanzas tú con Enter |

Aparte, **Archivos → «Abrir terminal aquí»** y **Restaurar** abren ventanas y
dejan un comando escrito, pero **sin pulsar Enter**: lo lanzas tú.

Los dos primeros pueden ser botones justamente porque la carpeta está vacía: no
hay nada de nadie que sobrescribir. Aplicar un kit a un proyecto que **ya
existe** no tiene botón por eso mismo, y se pide a Claude Code. Registrar uno
que ya existe se le pide al asistente: mira la carpeta, te pregunta lo que
necesita y sólo da el alta en el registro, sin escribir nada dentro.
</details>

<details>
<summary><b>Todas las pantallas</b></summary>

En el menú, **Panorama** y **Trabajo** van arriba; el resto, en grupos que se
despliegan.

| | |
|---|---|
| **Panorama** | Qué pide atención hoy: commits sin respaldo, sesiones perdidas tras un corte, proyectos parados |
| **Trabajo** | Donde vas a pasar el día: slots a la izquierda, una **terminal de verdad** en medio y, a la derecha, la nota del slot, sus lienzos, sus consultas y sus mensajes programados |
| **Secretario** | Conversación, pendientes («te espera»), memoria y ajustes del asistente. Viene apagado: cada respuesta usa tu suscripción de Claude ([`conocimiento/13`](conocimiento/13-secretario.md)) |
| **Tablero** | Ideas para después, con fotos o dictadas; se toman cuando quieras, en una copia de trabajo del proyecto |
| **Talleres** | Cada sesión con un agente, como un taller con sus subagentes trabajando |
| **Inventario** | Todo lo que has construido, quién lo usa y qué lleva meses sin tocarse |
| **Respaldo** | Cuánto trabajo tuyo no está en ningún otro sitio |
| **Servicios** | De quién es cada contenedor de Docker, **antes** de parar ninguno |
| **Conexiones** | Dónde despliega cada cosa y **dónde vive** su credencial — nunca la credencial |
| **Contexto** | Todo el estado en un texto, listo para pegar al principio de una sesión de Claude |
| **Archivos** | Qué hay y dónde, por proyecto. Con «Editar archivos» encendido (experimental, apagado de fábrica) también abres, subes, mueves y editas desde la web |
| **Intercambio** | La carpeta por la que pasan archivos entre el teléfono y tus sesiones |
| **Máquina** | Cómo está el equipo cuando no hay nadie delante: disco, memoria, GPU y, si hay un SAI por USB, si se fue la luz |
| **Consumo** | Cuántos tokens ha costado cada proyecto en los últimos días, leído del registro de Claude Code (que borra lo de más de 30 días) |
| **Orquestador** | Le das una tarea y él se la pide a la sesión de cada proyecto, paso a paso. Ver [`conocimiento/09`](conocimiento/09-orquestador-e-intercambio.md) antes de darle permisos |
| **Navegante** | Un navegador de verdad que maneja Claude, con un guardián que pausa lo que modifica hasta que lo permites. Se le enseña un flujo haciéndolo una vez |
| **Reuniones** | Graba la reunión de otro monitor (pantalla, audio de la aplicación y tu micro) y la transcribe en tu máquina; el resumen y las tareas los saca Claude del texto. Necesita un agente pequeño en Windows |
| **Puente KVM** | Cómo está el puente y entrar a su web. Opcional, apagado de fábrica ([`conocimiento/15`](conocimiento/15-puente-kvm.md)) |
| **Estudio** | Cómo está el estudio y sus proyectos. Opcional, apagado de fábrica ([`conocimiento/16`](conocimiento/16-estudio.md)) |
| **Canal** y **Encargos** | Preguntar y recibir encargos por Telegram. Opcionales: sus servicios se instalan parados |
| **Acceso** | Usar el hub desde el móvil u otro aparato: por qué nombres se entra, qué aparatos pueden, y si la terminal está abierta desde fuera. Ver [`conocimiento/10`](conocimiento/10-mas-pantallas.md) |
| **Actualizaciones** | Qué versión tienes, si hay otra publicada y ponerla con un botón |
| **Banco de dictado** | Leer frases en voz alta para medir y mejorar el dictado local |
| **Guía** | Por dónde empezar: los primeros pasos, que se marcan solos al hacerlos, y qué hay en cada pantalla. Con «Guíame», el asistente te acompaña |
| **Contar un fallo o una idea** | Avisar a quien mantiene el hub, con la versión y lo justo del equipo ya puestos (sin rutas ni nombres). Lo ves entero antes y lo envías tú desde GitHub, o lo copias. Ver [`conocimiento/06`](conocimiento/06-problemas.md) |

Y una más que no sale en el menú porque depende de dónde estés: **la del
proyecto** (`/proyecto/<id>`, pinchando cualquiera), donde se crean, editan,
mueven, archivan y borran sus slots.

**Atajos:** `Ctrl+K` o `/` busca desde cualquier sitio; `g` y una letra va a
una pantalla (`p`anorama, `t`rabajo, `i`nventario, `r`espaldo, `s`ervicios,
`c`onexiones, conte`x`to); `?` enseña todos; `Alt+0..9` cambia de ventana en
la terminal; `Esc` cierra lo abierto.
</details>

## Kits — darle capacidades a un proyecto

Un kit es una capa que aporta una funcionalidad a un proyecto al aplicarse: un
método de trabajo, unas skills, unas herramientas. El hub los resuelve por su
`id` y los instala como un gestor de dependencias.

```bash
bash scripts/kit.sh listar
bash scripts/kit.sh instalar <id>
```

Y desde Claude Code, en el proyecto: **«aplica el kit X aquí»**. Crear uno,
aplicarlo y mantenerlo está en [`FLUJOS.md`](FLUJOS.md).

## Dónde están tus cosas

| | |
|---|---|
| `~/.local/share/hub/projects.yml` | **Tu registro.** El único archivo que editas a mano |
| `~/.local/share/hub/hub.db` | El índice, y también tus slots, notas, canal, programados y encargos: no lo borres (ver `conocimiento/06`) |
| `~/.local/share/hub/kits/` | Los kits instalados, por `id` y versión |

Nada de eso vive dentro del repo, así que puedes actualizar el hub sin que
choque con lo tuyo.

## Documentación

- [`INSTALAR.md`](INSTALAR.md) — instalar, comprobar, desinstalar
- [`FLUJOS.md`](FLUJOS.md) — crear proyectos, anexarlos, aplicar y crear kits
- [`conocimiento/`](conocimiento/INDICE.md) — cómo se usa cada parte, con los
  formatos de los archivos que vas a editar
- [`CHANGELOG.md`](CHANGELOG.md) — qué trae cada versión y qué tienes que hacer

> [!WARNING]
> **La terminal del hub da acceso de shell.** Por eso el hub escucha sólo en
> `127.0.0.1`: no lo pongas en `0.0.0.0` ni lo expongas a internet. Para usarlo
> desde otro aparato está la pantalla **Acceso** —red privada, nombres exactos,
> aparatos dados de alta con un QR y la terminal tras su propio interruptor,
> apagado de fábrica y en cada reinicio—. Ver
> [`conocimiento/10`](conocimiento/10-mas-pantallas.md).

## Licencia

MIT — ver [`LICENSE`](LICENSE). Úsalo, cámbialo y redistribúyelo; sólo conserva
el aviso de copyright.
