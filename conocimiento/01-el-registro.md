# El registro — `projects.yml`

Vive en `~/.local/share/hub/projects.yml`. De él sale todo lo que ves, y no hace
falta reiniciar nada: el siguiente ciclo lo recoge.

Es texto plano a propósito: si algo se rompe, se arregla con un editor.

**Editarlo a mano no es la única forma de dar de alta algo.** «Proyecto nuevo» en
la portada y «Kit nuevo» en `/inventario` escriben aquí por ti — el alta la hace
siempre el hub, porque este archivo es suyo. Lo que no hace ninguno de los dos es
tocar el contenido de tus proyectos.

## Un proyecto

```yaml
proyectos:
  - id: tienda
    nombre: Tienda online
    dominio: personal          # personal | laboral
    asiento: ~/dev/tienda
    estado_ref: docs/ESTADO.md
    guardrail: ask             # auto | ask | never
    status: activo             # activo | pausado | archivado
    contenedores: [tienda-]
    nota: lo que haga falta recordar
```

| Campo | Qué es |
|---|---|
| `id` | La identidad. **No cambia nunca**: los slots y las notas cuelgan de él |
| `nombre` | La etiqueta que se pinta. Cámbiala cuando quieras |
| `dominio` | Un atributo con filtro, no un muro |
| `asiento` | Desde dónde trabajas |
| `rutas` | Repos y otras ubicaciones (ver abajo) |
| `estado_ref` | Puntero al documento que dice cómo va el proyecto |
| `guardrail` | `never`: el hub no lanza agentes ahí (ni los botones que abren `claude` ni el orquestador). `ask`: lo que el hub haría solo —hoy, el orquestador— te pide confirmación antes. `auto`: no pregunta. No hace falta escribirlo a mano: al pie de la ficha del proyecto hay un botón por cada nivel (aflojarlo sólo desde la PC del hub; pasar a `auto` pregunta dos veces). Detalle en `05-el-asistente.md` |
| `status` | `archivado` lo saca de las listas sin borrarlo. No hace falta escribirlo a mano: **«Archivar»**, al pie de la ficha del proyecto, lo cambia (te dice antes cuántos slots activos y ventanas abiertas tiene: se quedan como están), y **«Desarchivar»** lo devuelve. Los archivados se ven al pie del panorama, en «Archivados (N)». Sólo cambia esa línea del archivo, y el guardrail sigue valiendo |
| `tipo` | `kit` o `asistente`. Un proyecto normal no lo lleva; un kit sin él se mide, pero no sale en la vista de kits |
| `contenedores` | **Prefijos** de nombres de contenedores Docker |

## Cuando el código no está en el asiento

Muy habitual: orquestas desde una carpeta y los repos están en otra. Declara
todas las rutas — **lo que no se declara, no se mide**, y un repo sin medir puede
parecer respaldado sin estarlo.

```yaml
  - id: tienda
    asiento: ~/trabajo/tienda-main
    rutas:
      - ruta: ~/dev/tienda-api
      - ruta: ~/dev/tienda-web
```

El asiento no hace falta repetirlo: ya cuenta como ruta.

No hace falta escribirlo a mano: el alta del hub lo acepta igual, y comprueba que
cada ruta existe —`"rutas": [...]`, `"patrones": [...]` y `"contenedores": [...]`
en `/api/proyecto/anexar`, que es lo que usa la skill `anexar-proyecto`—.

### Un workspace que contiene repos

El caso inverso: el asiento es una carpeta de trabajo **sin git propio** que
tiene dentro los repos, cada uno con el suyo — `{ambiente}/repos/{repo}`. Listarlos
uno a uno es una lista que caduca en cuanto clonas el siguiente. Se declara un
patrón, relativo al asiento, y el hub lo resuelve al leer:

```yaml
  - id: trabajo
    asiento: ~/workspace
    rutas:
      - patron: "*/repos/*"
```

Entra cada carpeta que encaje **y tenga `.git`**; lo demás no se mide. Un patrón
sin coincidencias no es un error: un workspace recién instalado está vacío. Ese
asiento no necesita `git init` ni documento de estado: deja `estado_ref` vacío.

Lo que encuentra el patrón se recuerda un minuto, porque recorrer el disco en cada
lectura costaba medio segundo: un repo que acabas de clonar ahí dentro tarda hasta
un minuto en aparecer. Lo demás de `projects.yml` —un guardrail, una ruta, quitar
el patrón— vale desde la lectura siguiente.

Si la carpeta no se deja leer un rato (una carpeta de nube a medio sincronizar da
error de lectura), el hub sigue con lo último que encontró y lo dice en su
registro; en **Respaldo**, esos repos conservan su última cifra con la hora de
entonces, en vez de desaparecer como si no hubiera nada.

### Repos que no puedes modificar

Es el mismo patrón, y resuelve un caso concreto: repos de otro equipo, o sin una
estructura común, o que simplemente no te toca reorganizar. En vez de meter la
estructura del hub dentro de cada uno, **creas una carpeta nueva como asiento** y
declaras los repos como rutas.

Desde la interfaz: **«Proyecto nuevo»** en la portada, y en «Repos que ya
existen» pones uno por línea. El hub crea el asiento vacío y declara los demás.

Lo que queda entonces:

| Dónde | Qué pasa ahí |
|---|---|
| **El asiento** | La capa base, los kits y el documento de estado. Es lo único que se escribe |
| **Los repos declarados** | Se **miden** —ramas, commits sin respaldar, worktrees, cambios sin commitear— y no se toca nada |

🔴 Lo que hace que esto sea una garantía y no una promesa: el permiso del agente
se acota **a la carpeta del asiento**, así que los repos declarados quedan fuera
de lo que puede escribir. No es que se le pida que no los toque; es que no puede.

Y al revés: **lo que se declara se mide, así que tiene que existir**. Una ruta
mal escrita no da error, da un cero — y un cero en «commits sin respaldo» se lee
como «todo a salvo». Por eso el hub rechaza declarar una carpeta que no está.

## `estado_ref` — el puntero al estado

Apunta al documento que **ya tienes** y que dice en qué punto está el proyecto.
No crees uno nuevo para el hub: si tienes un `ESTADO.md`, un checkpoint o unas
notas, apunta ahí.

El hub saca de él tres cosas, buscándolas por su encabezado o en el frontmatter:

- en qué **estado** está
- qué hacer al volver — **próxima acción**
- qué está **bloqueado**

Reconoce las variantes normales («situación», «siguientes pasos», «qué espera
decisión»…). Si no encuentra nada, lo dice en vez de inventárselo.

La ficha del proyecto enseña un resumen de cada una. Si es largo, termina en
una palabra entera con «…», y **Leer entero** lo despliega ahí mismo.

Ejemplo de documento que el hub lee bien:

```markdown
---
estado: API en producción, falta el panel de administración.
proxima_accion: Terminar el listado de pedidos y desplegar.
bloqueado_por: Nada.
---

# Tienda — estado vigente
...
```

## Contenedores de Docker

Se atribuyen por **prefijo**, no por nombre exacto: `contenedores: [tienda-]`
cubre `tienda-db`, `tienda-redis` y `tienda-worker`.

Lo que no declara nadie sale como **sin dueño**. No se le inventa un propietario:
un contenedor sin dueño es justo el que lleva meses parado y nadie sabe si se
puede borrar.

## Conexiones

Dónde despliega cada cosa y dónde vive su credencial.

```yaml
conexiones:
  - alias: vps-pruebas
    host: 203.0.113.10
    usuario: deploy
    proposito: pruebas antes de producción
    proyectos: [tienda]
    referencia_secreto: ~/.ssh/config#vps-pruebas
```

> 🔴 **`referencia_secreto` es un PUNTERO, nunca la credencial.** El hub sólo
> comprueba si eso existe; jamás lo abre. Si escribes ahí una contraseña, quedará
> en un archivo de texto plano — para eso no es.

También puedes añadirlas desde la pantalla de Conexiones: el formulario escribe
en este mismo archivo, y sólo admite esos siete campos: los seis del ejemplo
más una `nota`.

### Las llaves de esta máquina

Debajo de los destinos, la pantalla enseña cada llave que usa el hub —los
tokens de los bots, las del secretario, las claves ssh y lo que haya suelto
en `~/.secretos`— con dónde vive y si ya la tienes en Bitwarden. El valor no
se abre nunca: sólo se mira si el archivo existe y con qué permisos.

«Sólo en esta máquina» quiere decir que, si el disco muere, se pierde. Para
subirlas, en tu terminal y con la caja de Bitwarden abierta:

```bash
export BW_SESSION=$(bw unlock --raw)
uv run python -m hub.llavero subir
```

Cada archivo va como nota segura a una carpeta «hub» de tu caja; lo que ya
esté con el mismo nombre no se pisa. Las sesiones (la de tu Telegram, la de
WhatsApp) no se suben: se vuelven a vincular. La orden sólo funciona en una
terminal de verdad: un agente no puede lanzarla. Si subiste una a mano,
«Ya está en Bitwarden» la marca. La marca es lo que tú dices, no una
comprobación: el hub no abre tu caja.

## Tipos especiales

```yaml
    tipo: kit          # es un kit, no un proyecto normal
    tipo: asistente    # es el proyecto del chat (sólo puede haber uno)
```

Sin ningún proyecto `tipo: asistente`, la pestaña del chat ni se pinta.
