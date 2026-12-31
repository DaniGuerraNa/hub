#!/usr/bin/env bash
# Pone al día una instalación del hub. Un solo comando, en la carpeta del clon:
#
#   bash scripts/actualizar.sh
#
# Lo que hace, en orden, y por qué cada paso (decisión 286):
#   1. comprueba que el clon puede avanzar sin perder nada tuyo
#   2. baja la versión publicada (sólo si avanza en línea recta)
#   3. resuelve dependencias y pasa el doctor
#   4. copia las bases tal como están y aplica los pasos propios de cada
#      versión que cruces (scripts/migraciones)
#   5. regenera los servicios —con TU puerto y TUS datos— y reinicia los que
#      estaban en marcha (también el Puente KVM, si es de este clon y está libre)
#   6. pone al día los archivos del asistente, si lo tienes
#   7. comprueba que el hub contesta y que lo reiniciado funciona, apunta la
#      versión y te dice qué cambió
#
# `git pull` y reiniciar —lo que se documentaba antes de la 0.2.0— hace el 2 y
# medio 5: deja el código nuevo corriendo con los servicios y el asistente de
# la versión anterior. El hub lo detecta y lo dice en todas las pantallas.
#
#   --sin-bajar    no hace `git pull`: para quien ya bajó el código a mano, o
#                  desarrolla el hub en este clon
#
# Tus datos (`HUB_HOME`) no se tocan salvo lo que diga una migración. Antes de
# los pasos de versión se copian `hub.db` y la memoria del secretario
# (`antes-hub-<fecha>.db`, `antes-secretario-<fecha>.db`, C-0448), además de
# la copia diaria (decisión 277). Si algo falla, para ahí y lo dice: la
# versión no se apunta como instalada hasta el final, así que volver a correrlo
# retoma. Desde el paso 4, además, dice cómo volver a como estaba
# (INSTALAR.md, «Volver a la versión anterior»).
#
# 🔴 Y hay dos cosas que deshace solo, una vez y sin tocar ninguna base
# (decisión 543): si falla antes de reiniciar nada, el código recién bajado
# vuelve a donde estaba, y el hub sigue como si nada; y si la web nueva no
# contesta, vuelven el código, el entorno y la web de antes. Quien actualiza
# puede estar lejos de esta máquina, con sólo un teléfono que entra por esa web.
# Con un paso de versión ya corrido no: el código de antes podría no entender
# lo que dejó, y entonces sólo dice cómo volver.
#
#   HUB_ESPERA_SENAL    segundos que se espera a que el muestreo y el
#                       secretario den señales tras reiniciarlos (60)
#   HUB_ESPERA_WEB      segundos que se espera a que la web conteste tras
#                       reiniciarla, antes de volver a la de antes (90)
set -euo pipefail
# `--frozen` en cada `uv` (decisión 497): el lock tal cual, nunca reescrito.
# Como opción y no como `UV_FROZEN` exportado, que heredarían el hub, su tmux
# y las sesiones de quien lo usa, y rompería `uv` en sus otros proyectos.

RAIZ=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
UNIDADES=${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user
BAJAR=1
for arg in "$@"; do
  case "$arg" in
    --sin-bajar) BAJAR=0 ;;
    *) printf 'opción desconocida: %s\n' "$arg" >&2; exit 2 ;;
  esac
done

paso() { printf '\n\033[1m%s\033[0m\n' "$*"; }
bien() { printf '  ✓ %s\n' "$*"; }
ojo()  { printf '  ⚠ %s\n' "$*"; }
mal()  { printf '  ✗ %s\n' "$*" >&2; }
version() { (cd "$RAIZ" && HUB_HOME="$HUB_HOME" uv run --frozen --quiet python -m hub.version "$@"); }
ESPERA_SENAL=${HUB_ESPERA_SENAL:-60}
ESPERA_WEB=${HUB_ESPERA_WEB:-90}

# Lo que hace falta para decir cómo volver si algo falla desde el paso 4
# (C-0448): el commit en el que estaba el clon antes de bajar y dónde quedaron
# las copias de antes.
DESDE=""
COPIAS=""
VOLVER=0
# Para volver solo (decisión 543): si ya corrió algún paso de versión, si se
# regeneraron los servicios y si ya se le pidió a la web que se reinicie.
MIGRADO=0
UNIDADES_TOCADAS=0
WEB_TOCADA=0

# La versión que declara el código de un commit (la de `[project]`).
version_de() {
  git -C "$RAIZ" show "$1:pyproject.toml" 2>/dev/null \
    | sed -n '/^\[project\]/,/^\[/s/^version *= *"\([^"]*\)".*/\1/p' | head -1 || true
}

# 🔴 Cómo volver, impreso y nada más. No se restaura nada solo ni se imprime
# un `cp` encima de una base: restaurar pisa lo escrito desde la copia, y eso
# lo decide quien lo lee (INSTALAR.md, «Volver a la versión anterior»).
#
# «Como estaba» es la versión apuntada como instalada, que al fallar no
# cambia. El commit de antes de bajar lo es si su código declara esa versión;
# si no —un reintento que bajó otro arreglo después de fallar—, es el de un
# intento que tampoco se instaló, y volver ahí repetiría sus pasos de
# versión: entonces manda la etiqueta de la versión apuntada.
como_volver() {
  local cabeza a="" t=""
  cabeza=$(git -C "$RAIZ" rev-parse HEAD 2>/dev/null || true)
  if [ -n "$DESDE" ] && [ "$DESDE" != "$cabeza" ] \
     && { [ -z "${antes:-}" ] || [ "$(version_de "$DESDE")" = "$antes" ]; }; then
    a=$DESDE
  elif [ -n "${antes:-}" ] && t=$(git -C "$RAIZ" rev-parse -q --verify "refs/tags/v$antes^{commit}" 2>/dev/null) \
       && [ "$t" != "$cabeza" ]; then
    a=v$antes
  fi
  {
    printf '\n\033[1mPara volver a como estaba\033[0m\n'
    if [ -n "$a" ]; then
      printf '  git checkout %s\n  bash scripts/actualizar.sh --sin-bajar\n' "$a"
    elif [ -n "${antes:-}" ] && [ "${t:-}" = "$cabeza" ]; then
      printf '  El código ya es el de la versión que tenías (la %s): no hay otra a la que\n' "$antes"
      printf '  volver. Arregla lo que diga arriba y vuelve a correr: bash scripts/actualizar.sh --sin-bajar\n'
    else
      printf '  No encuentro el commit de la versión que tenías%s: no tiene etiqueta en\n' "${antes:+ (la $antes)}"
      printf '  este clon. Búscalo con «git reflog» y después:\n'
      printf '    git checkout <ese commit>\n    bash scripts/actualizar.sh --sin-bajar\n'
    fi
    if [ -n "$COPIAS" ]; then
      printf 'Tus bases de antes de este intento:\n'
      while IFS= read -r copia; do printf '  %s\n' "$copia"; done <<< "$COPIAS"
      printf 'Sólo hacen falta si el hub de antes no arranca:\n'
    else
      printf 'Si el hub de antes no arranca:\n'
    fi
    printf '  INSTALAR.md, «Volver a la versión anterior».\n'
    if [ -n "${rama:-}" ] && [ "$rama" != "HEAD" ]; then
      printf 'Para intentarlo otra vez más adelante: git switch %s && bash scripts/actualizar.sh\n' "$rama"
    fi
  } >&2
}

# ── volver solo (decisión 543) ──────────────────────────────────────────────

# Si se puede devolver el código a donde estaba: sólo al commit del que esta
# misma vuelta bajó (con `--sin-bajar` a secas no hay ninguno: ahí puede haber
# commits de quien desarrolla), que tiene que ser anterior al de ahora.
puede_volver() {
  [ -n "$DESDE" ] && [ "$MIGRADO" -eq 0 ] \
    && [ "$DESDE" != "$(git -C "$RAIZ" rev-parse HEAD 2>/dev/null || true)" ] \
    && git -C "$RAIZ" merge-base --is-ancestor "$DESDE" HEAD 2>/dev/null
}

# El código y el entorno de antes. `--keep` se niega si pisara algo sin guardar,
# y deja la rama puesta: la actualización siguiente avanza como siempre.
# Varios intentos: si justo ahora otro git tiene el índice cogido (el muestreo
# mira el estado de los repos), rendirse a la primera dejaba la web caída.
codigo_de_antes() {
  local n=0
  until git -C "$RAIZ" reset -q --keep "$DESDE"; do
    n=$((n + 1))
    [ "$n" -lt 20 ] || return 1
    sleep 1
  done
  (cd "$RAIZ" && if command -v timeout >/dev/null 2>&1; then timeout 180 uv sync --frozen --quiet; else uv sync --frozen --quiet; fi) \
    || ojo "no se pudo rehacer el entorno de antes: sigo con el que hay"
}

# Si la web contesta antes de <segundos>. Con tope por intento: una que acepta
# la conexión y no dice nada también es una que no contesta.
contesta_web() {
  local fin=$((SECONDS + $1)) codigo
  while :; do
    codigo=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://$HUB_HOST:$HUB_PORT/guia" 2>/dev/null || true)
    [ "$codigo" = "200" ] && return 0
    [ "$SECONDS" -ge "$fin" ] && return 1
    sleep 1
  done
}

servicios_de_antes() {
  [ "$UNIDADES_TOCADAS" -eq 1 ] || return 0
  cp -p "$UNIDADES_ANTES"/*.service "$UNIDADES"/ || ojo "no se pudieron devolver los servicios de antes"
  systemctl --user daemon-reload || true
}

# La web nueva no arranca: vuelve la de antes. Una sola vez, y sólo la web: es
# la primera que se reinicia, así que lo demás sigue en marcha con lo suyo.
volver_sola() {
  local de=$nueva a
  puede_volver || return 1
  a=$(version_de "$DESDE")
  # El informe, antes de devolver el código: lee del disco de qué versión es.
  informar "$CLASE_FALLO" "$PASO_FALLO" "$CAUSA_FALLO" "$DE_FALLO" "$ORDEN_FALLO" 1
  PASO_FALLO=""
  ojo "vuelvo solo a la versión de antes${a:+ (la $a)}"
  codigo_de_antes || { mal "no se pudo devolver el código"; return 1; }
  servicios_de_antes
  systemctl --user reset-failed hub-web 2>/dev/null || true
  systemctl --user restart hub-web || true
  if ! contesta_web "$ESPERA_WEB"; then
    mal "la de antes tampoco contesta"
    return 1
  fi
  VOLVER=0
  printf '\n\033[1mLa %s no arrancó. El hub ha vuelto solo a la %s y contesta: puedes seguir usándolo.\033[0m\n' "$de" "${a:-de antes}"
  printf 'No hace falta que hagas nada. No pulses «Actualizar» ni «Resolver con Claude» hasta que salga otra versión.\n'
}

# Falló antes de reiniciar nada: el hub sigue en marcha con el código de antes en
# memoria, pero sus pantallas se leen del disco, donde ya está el nuevo.
deshacer_bajada() {
  [ "$WEB_TOCADA" -eq 0 ] && puede_volver && codigo_de_antes >&2 || return 0
  servicios_de_antes >&2
  VOLVER=0
  printf '\n  · El código ha vuelto a la versión de antes: el hub no se ha tocado y sigue funcionando.\n' >&2
  printf '    Arregla lo que diga arriba y vuelve a actualizar.\n' >&2
}

# 🔴 Un informe de cada fallo (C-0510, decisión 475): en qué paso iba, qué
# orden falló —sólo su nombre y opciones conocidas— y, si se sabe, por qué. Lo
# arma `scripts/informe.sh` desde una lista blanca: sin rutas, sin nombres, sin
# lo que dijo la orden. Se queda en esta máquina hasta que la persona lo mande
# desde el hub. Y nunca empeora nada: con tope, sin salida y `|| true`.
PASO_FALLO=""; CAUSA_FALLO=""; CLASE_FALLO=actualizar; DE_FALLO=""; ORDEN_FALLO=""
fase() { PASO_FALLO=$1; CAUSA_FALLO=""; CLASE_FALLO=actualizar; DE_FALLO=""; ORDEN_FALLO=""; }
con_tope() { if command -v timeout >/dev/null 2>&1; then timeout 30 "$@"; else "$@"; fi; }
# informar <clase> <paso> <causa> <de> <orden> <código>: apunta y lo dice.
informar() {
  local salida
  salida=$(HUB_HOME="${HUB_HOME:-$HOME/.local/share/hub}" con_tope bash "$RAIZ/scripts/informe.sh" apuntar \
             --clase "$1" --paso "$2" ${3:+--causa "$3"} ${4:+--de "$4"} --orden "$5" --codigo "$6" 2>/dev/null) || return 0
  case "$salida" in
    apuntado*) printf '  · Apuntado un informe de esto, sin datos tuyos. Lo ves, y lo mandas si quieres, en el hub: Guía → Informes de fallos.\n' >&2 ;;
  esac
}
trap '[ -n "$ORDEN_FALLO" ] || ORDEN_FALLO=$BASH_COMMAND' ERR
# 130 y 143 son Ctrl+C y una parada pedida: lo paró alguien, no es un fallo.
trap 'rc=$?; if [ "$rc" -ne 0 ] && [ "$rc" -ne 130 ] && [ "$rc" -ne 143 ] && [ -n "$PASO_FALLO" ]; then informar "$CLASE_FALLO" "$PASO_FALLO" "$CAUSA_FALLO" "$DE_FALLO" "$ORDEN_FALLO" "$rc"; fi; if [ "$rc" -ne 0 ]; then deshacer_bajada; fi; if [ "$rc" -ne 0 ] && [ "$VOLVER" -eq 1 ]; then como_volver; fi; exit $rc' EXIT

# shellcheck source=lib/unidades.sh
. "$RAIZ/scripts/lib/unidades.sh"
# shellcheck source=lib/puente.sh
. "$RAIZ/scripts/lib/puente.sh"

# Con servicios, lo instalado manda: el puerto y la carpeta de datos se leen de
# los units, no se suponen. Sin ellos, de las variables de siempre.
CON_SERVICIOS=0
if systemctl --user show-environment >/dev/null 2>&1 && leer_unidad_instalada; then
  CON_SERVICIOS=1
else
  HUB_HOME=${HUB_HOME:-$HOME/.local/share/hub}
  HUB_HOST=${HUB_HOST:-127.0.0.1}
  HUB_PORT=${HUB_PORT:-8787}
fi
export HUB_HOME
# Un unit con otro `--host` no se conserva: se para aquí y se dice (C-0112).
# shellcheck source=lib/loopback.sh
. "$RAIZ/scripts/lib/loopback.sh"
exigir_loopback "$HUB_HOST"
UNIDADES_ANTES=$HUB_HOME/actualizacion/unidades-antes

paso "1/7 · El clon"
fase clon
cd "$RAIZ"
# `uv.lock` lo genera la instalación, no la persona (decisión 497): no cuenta
# como cambio y, si es lo único, se descarta. La misma lista que
# `actualizacion.REGENERABLES`, que es lo que enseña la pantalla.
if [ -n "$(git status --porcelain --untracked-files=no -- . ':!uv.lock')" ]; then
  CAUSA_FALLO=cambios_locales
  mal "hay cambios sin guardar en archivos del hub:"
  git status --short --untracked-files=no -- . ':!uv.lock' >&2
  # Quien llega aquí casi nunca sabe git, y «guárdalos» sin decir cómo lo
  # deja en manos de un stash que luego no sabe reaplicar. Lo habitual es un
  # parche de urgencia que la versión nueva ya trae: se mira, se guarda copia
  # y se descarta. La rama queda para lo que de verdad sea suyo.
  rama_actual=$(git rev-parse --abbrev-ref HEAD)
  dia=$(date +%Y%m%d)
  cat >&2 <<EOF
    actualizar encima los mezclaría con los nuevos. Casi siempre son arreglos
    de urgencia que la versión nueva ya trae. Mira para qué eran (git diff),
    guarda una copia y descártalos:

      git diff > ~/cambios-hub-$dia.patch
      git restore .
      bash scripts/actualizar.sh

    Si son algo tuyo que quieres conservar, guárdalos en una rama:

      git switch -c mis-cambios-$dia
      git commit -am "Mis cambios antes de actualizar"
      git switch $rama_actual
      bash scripts/actualizar.sh
EOF
  exit 1
fi
if [ -n "$(git status --porcelain --untracked-files=no -- uv.lock)" ]; then
  git checkout -q HEAD -- uv.lock
  bien "uv.lock lo había reescrito la instalación: se descarta (lo genera ella, no es tuyo)"
fi
rama=$(git rev-parse --abbrev-ref HEAD)
bien "rama $rama, sin cambios locales"
[ "$rama" = "main" ] || printf '    · no es main: se actualiza lo que haya en «%s»\n' "$rama"

paso "2/7 · Bajar la versión"
fase bajar
if [ "$BAJAR" -eq 1 ]; then
  # Dónde estaba el clon: es adonde se vuelve si algo falla (C-0448). Vale
  # también sin etiqueta, para quien sigue una rama.
  DESDE=$(git rev-parse HEAD)
  antes_guion=$(sha256sum "$RAIZ/scripts/actualizar.sh" | cut -d' ' -f1)
  if ! git pull --ff-only --tags; then
    ORDEN_FALLO="git pull --ff-only --tags"
    # Sin red también falla aquí: se distingue preguntando al remoto.
    if git ls-remote --exit-code origin HEAD >/dev/null 2>&1; then
      CAUSA_FALLO=no_avanza
      mal "no avanza en línea recta: tu clon tiene commits que el publicado no"
      printf '    mira «git log origin/%s..HEAD»; no se mezcla nada automáticamente\n' "$rama" >&2
    else
      CAUSA_FALLO=sin_red
      mal "no se llega al repositorio publicado: sin red, o el remoto ya no está donde estaba"
      printf '    vuelve a intentarlo cuando haya red\n' >&2
    fi
    exit 1
  fi
  # 🔴 Si lo que bajó trae otro actualizar.sh, sigue el nuevo: el que está
  # corriendo es el de la versión anterior y no conoce sus pasos. Le pasa de
  # dónde venía, que él ya no puede saber.
  if [ "$(sha256sum "$RAIZ/scripts/actualizar.sh" | cut -d' ' -f1)" != "$antes_guion" ]; then
    bien "el actualizador también cambió: sigue el de la versión nueva"
    export HUB_ACTUALIZA_DESDE=$DESDE
    exec bash "$RAIZ/scripts/actualizar.sh" --sin-bajar
  fi
  bien "código al día"
else
  # Lo que deja aquí el guion de la versión anterior al relanzarse: un commit,
  # y sólo eso (lo que no es un hash se ignora).
  if [[ "${HUB_ACTUALIZA_DESDE:-}" =~ ^[0-9a-f]{7,64}$ ]]; then
    DESDE=$(git rev-parse -q --verify "$HUB_ACTUALIZA_DESDE^{commit}" || true)
  fi
  bien "omitido (--sin-bajar)"
fi

paso "3/7 · Dependencias y entorno"
fase dependencias
uv sync --frozen --quiet
bien "entorno de Python listo"
fase doctor
if ! bash "$RAIZ/scripts/doctor.sh" >/dev/null 2>&1; then
  CAUSA_FALLO=falta_programa; ORDEN_FALLO="bash doctor.sh"
  bash "$RAIZ/scripts/doctor.sh" || true
  mal "al entorno le falta algo imprescindible; no sigo"
  exit 1
fi
bien "doctor sin faltas"

nueva=$(version codigo)
antes=$(version instalada)
if [ -z "$antes" ]; then
  bien "instalación anterior al protocolo de versiones: se pone al día hasta la $nueva"
else
  bien "de la $antes a la $nueva"
fi

paso "4/7 · Copia de las bases y pasos de versión"
fase copias
# Desde aquí se toca algo, y un fallo dice cómo volver (C-0448).
VOLVER=1
# Las bases tal como están, antes de que los pasos de versión o el código
# nuevo al arrancar les cambien el esquema: con la API de copia de SQLite y en
# sólo lectura (`copia_base.antes_de_actualizar`), nunca con `cp`, que en
# modo WAL da una copia a medias. Sin copia no se sigue.
if ! COPIAS=$(cd "$RAIZ" && HUB_HOME="$HUB_HOME" uv run --frozen --quiet python -m hub.copia_base antes); then
  CAUSA_FALLO=copia_fallo; ORDEN_FALLO="python -m hub.copia_base antes"
  mal "no se pudieron copiar las bases antes de tocarlas: no se ha tocado ninguna y la versión NO se apunta"
  exit 1
fi
if [ -z "$COPIAS" ]; then
  bien "todavía no hay bases que copiar"
else
  while IFS= read -r copia; do bien "copia de antes: $copia"; done <<< "$COPIAS"
fi
fase versiones
pasos=$(version migraciones "$antes" "$nueva" "$RAIZ/scripts/migraciones")
if [ -z "$pasos" ]; then
  bien "ninguno que aplicar"
else
  MIGRADO=1
  while IFS= read -r guion; do
    printf '  → %s\n' "$(basename "$guion" .sh)"
    if ! RAIZ="$RAIZ" HUB_HOME="$HUB_HOME" bash "$guion"; then
      # El paso de versión que falló es una migración: su versión dice cuál.
      CLASE_FALLO=migracion; DE_FALLO=$(basename "$guion" .sh)
      mal "falló el paso de la $(basename "$guion" .sh); la versión NO se apunta"
      printf '    arregla lo que diga arriba y vuelve a correr: bash scripts/actualizar.sh --sin-bajar\n' >&2
      exit 1
    fi
  done <<< "$pasos"
fi

paso "5/7 · Servicios"
fase servicios
if [ "$CON_SERVICIOS" -eq 1 ]; then
  # Los servicios de antes, aparte y enteros, por si la web nueva no contesta.
  # No vale el `.antes` de al lado: guarda lo que alguien retocó a mano.
  rm -rf "$UNIDADES_ANTES"
  mkdir -p "$UNIDADES_ANTES"
  cp -p "$UNIDADES"/hub-*.service "$UNIDADES_ANTES"/
  UNIDADES_TOCADAS=1
  generar_unidades
  systemctl --user daemon-reload
  # Sólo los que estaban en marcha: actualizar no enciende el canal ni los
  # encargos de quien no los configuró, ni apaga los de quien sí.
  reiniciados=""
  for servicio in $SERVICIOS_HUB; do
    if systemctl --user is-active --quiet "$servicio"; then
      [ "$servicio" != "hub-web" ] || WEB_TOCADA=1
      if ! systemctl --user restart "$servicio"; then
        # 🔴 Sólo la web y el muestreo impiden la versión (C-0509, decisión
        # 479; enmienda la C-0448): sin ellos no hay hub, ni vuelve nada tras
        # un apagón. Uno opcional que no arranca se dice y se apunta, y la
        # actualización sigue: se levanta luego con su botón en Máquina.
        if [ "$servicio" = "hub-web" ] || [ "$servicio" = "hub-snapshotter" ]; then
          CAUSA_FALLO=servicio_no_arranca; ORDEN_FALLO="systemctl --user restart"
          mal "$servicio no se pudo reiniciar; la versión NO se apunta"
          printf '    journalctl --user -u %s -n 40 --no-pager\n' "$servicio" >&2
          [ "$servicio" != "hub-web" ] || volver_sola || true
          exit 1
        fi
        ojo "$servicio no se pudo reiniciar: la actualización sigue, y en el hub (Máquina) tienes un botón para arrancarlo"
        informar servicio no_arranca servicio_no_arranca "$servicio" "systemctl --user restart" 1
        continue
      fi
      # 🔴 La web, antes de tocar nada más (decisión 543): `restart` sale bien
      # aunque el proceso muera después, y es por donde entra quien está lejos.
      if [ "$servicio" = "hub-web" ] && ! contesta_web "$ESPERA_WEB"; then
        CAUSA_FALLO=no_contesta; ORDEN_FALLO="systemctl --user restart"
        mal "hub-web se reinició y no contesta en $ESPERA_WEB s; la versión NO se apunta"
        printf '    journalctl --user -u hub-web -n 40 --no-pager\n' >&2
        volver_sola || true
        exit 1
      fi
      reiniciados="$reiniciados $servicio"
      bien "$servicio reiniciado"
    fi
  done
  # Desde cuándo una señal es ya del proceso nuevo: un segundo después de que
  # vuelva el último `restart`, que no vuelve hasta que el viejo ha salido. El
  # latido va al segundo, y uno del viejo en este mismo segundo se daría por
  # bueno (C-0448).
  reinicio=$(date -u -d '+1 second' '+%Y-%m-%dT%H:%M:%S+00:00')
else
  bien "sin servicios de systemd: reinicia tú el hub (bash scripts/arrancar.sh --parar y otra vez)"
fi
# El Puente KVM, si viaja en este clon (C-0459): por su propia puerta, nunca a
# mitad de una tarea, y lo que falle ahí es un aviso.
fase puente
puente_encendido=no
if [ -d "$RAIZ/componentes/puente-kvm" ] && (cd "$RAIZ" && HUB_HOME="$HUB_HOME" uv run --frozen --quiet python -c \
     'import sys; from hub import opcionales; sys.exit(0 if opcionales.encendida("puente-kvm") else 1)') 2>/dev/null; then
  puente_encendido=si
fi
reiniciar_puente "$puente_encendido"

paso "6/7 · Asistente"
fase asistente
asiento=$(uv run --frozen --quiet python -c "
from hub import registry
print(next((p.asiento for p in registry.cargar() if p.tipo == 'asistente' and p.asiento), ''))
" 2>/dev/null || true)
if [ -n "$asiento" ] && [ -d "$asiento" ]; then
  # El asistente es opcional: si no se pone al día, se dice y se apunta, y la
  # versión se instala igual (C-0509, decisión 479). Se refresca otra vez con
  # la siguiente actualización, o «Limpiando» su chat.
  if bash "$RAIZ/scripts/sembrar-asistente.sh" --refrescar "$asiento"; then
    :
  else
    rc_asistente=$?
    ojo "el asistente no se pudo poner al día: el hub se actualiza igual, y el asistente sigue con sus instrucciones de antes"
    informar actualizar asistente "" "" "bash sembrar-asistente.sh --refrescar" "$rc_asistente"
  fi
else
  bien "no hay asistente declarado: nada que poner al día"
fi

# Lo que cada sesión de Claude sabe de serie (decisión 535). Una vez: si lo
# quitó, no vuelve. Y es una ayuda: si no se puede, el hub se actualiza igual.
if puesto=$(cd "$RAIZ" && HUB_HOME="$HUB_HOME" uv run --frozen --quiet python -m hub.ajustes_claude estrenar 2>&1); then
  [ -z "$puesto" ] || bien "$puesto"
else
  ojo "no se añadió a tu Claude Code lo de la semana, los subagentes y la memoria: ${puesto:-sin motivo}"
fi

paso "7/7 · Comprobación"
fase comprobacion
if [ "$CON_SERVICIOS" -eq 1 ]; then
  url="http://$HUB_HOST:$HUB_PORT"
  codigo=""
  for _ in $(seq 1 40); do
    codigo=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "$url/guia" || true)
    [ "$codigo" = "200" ] && break
    sleep 0.5
  done
  fallaron=""
  if [ "$codigo" != "200" ]; then
    mal "el hub no contesta en $url (código ${codigo:-sin respuesta})"
    CAUSA_FALLO=no_contesta
    fallaron="hub-web"
  else
    bien "el hub contesta en $url"
  fi
  # Contestar la web no dice que el resto funcione: arrancado no es funcionar
  # (decisión 151). Cada servicio reiniciado tiene que seguir en marcha, y el
  # muestreo, latir (C-0448). La web ya se miró contestando.
  for servicio in $reiniciados; do
    [ "$servicio" = "hub-web" ] && continue
    senal=$(cd "$RAIZ" && HUB_HOME="$HUB_HOME" uv run --frozen --quiet python -m hub.salud senal "$servicio" \
              --desde "$reinicio" --espera "$ESPERA_SENAL") || senal="error"
    case "$senal" in
      ok) bien "$servicio da señales de vida" ;;
      sin-medir) bien "$servicio en marcha (no tiene señal propia: sólo se mira que siga en marcha)" ;;
      # 🔴 Sólo el muestreo impide aquí la versión (la web ya se miró): sin
      # él no se guarda qué ventanas había y tras un apagón no vuelve nada.
      # Los opcionales —canal, encargos, secretario— se dicen y se apuntan, y
      # se levantan luego con su botón en Máquina (C-0509, decisión 479;
      # enmienda la C-0448). El primer latido del secretario, además, puede
      # tardar un minuto.
      sin-senal)
        if [ "$servicio" = "hub-snapshotter" ]; then
          mal "$servicio está en marcha pero no ha latido en $ESPERA_SENAL s"
          CAUSA_FALLO=sin_senal
          fallaron="$fallaron $servicio"
        elif [ "$servicio" = "hub-secretario" ]; then
          ojo "hub-secretario está en marcha pero aún no late (el primer latido puede tardar un minuto): míralo en Máquina dentro de un rato"
        else
          ojo "$servicio está en marcha pero aún no da señales: míralo en Máquina dentro de un rato"
          informar servicio sin_senal sin_senal "$servicio" "" 1
        fi ;;
      caido)
        if [ "$servicio" = "hub-snapshotter" ]; then
          mal "$servicio no quedó en marcha"
          CAUSA_FALLO=servicio_no_arranca
          fallaron="$fallaron $servicio"
        else
          ojo "$servicio no quedó en marcha: la actualización sigue, y en el hub (Máquina) tienes un botón para arrancarlo"
          informar servicio no_arranca servicio_no_arranca "$servicio" "" 1
        fi ;;
      *)
        if [ "$servicio" = "hub-snapshotter" ]; then
          mal "no se pudo comprobar $servicio"
          fallaron="$fallaron $servicio"
        else
          ojo "no se pudo comprobar $servicio: míralo en Máquina"
        fi ;;
    esac
  done
  if [ -n "$fallaron" ]; then
    mal "la versión NO se apunta. Lo que dicen al fallar:"
    for servicio in $fallaron; do
      printf '    journalctl --user -u %s -n 40 --no-pager\n' "$servicio" >&2
    done
    exit 1
  fi
fi
fase registrar
version registrar "$nueva"
# Instalada: lo que falle de aquí en adelante (enseñar las novedades) no es
# motivo para volver a ninguna parte.
VOLVER=0
DESDE=""
PASO_FALLO=""
bien "instalada la $nueva"

novedades=$(version novedades "$antes" "$nueva" "$RAIZ/CHANGELOG.md")
if [ -n "$novedades" ]; then
  printf '\n\033[1mQué cambió\033[0m\n\n%s\n' "$novedades"
fi
printf '\nListo. Si alguna pantalla se ve rara, recarga con Ctrl+Shift+R.\n'
