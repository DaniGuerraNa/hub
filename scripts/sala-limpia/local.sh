#!/usr/bin/env bash
# La sala limpia SIN Docker y SIN un Claude que instale (C-0509 #3, decisión
# 478): corre los guiones tal cual —como quien sigue INSTALAR.md a mano— en
# una máquina sin systemd, con bash y un PATH mínimo: el instalador, el doctor
# y el `install.sh --sin-servicio` de cada kit del catálogo. Para cuando no hay
# Docker; con él, `sala.sh` lo hace en un contenedor de verdad y con un Claude
# sin contexto haciendo la instalación.
#
#   bash scripts/sala-limpia/local.sh [--sin-kits]
#
# Qué es «limpio» aquí, y qué no:
#   - `HOME` y `HUB_HOME` en una carpeta temporal nueva; los kits, también.
#   - PATH mínimo: lo de /usr/bin y /bin (enlazado en una carpeta propia), más
#     `uv`. Nada de ~/.local/bin. `claude` sólo si está en /usr/bin: el doctor
#     lo pide. Y aparte, sin él, que el instalador pare y deje su informe.
#   - Sin systemd: un `systemctl` de mentira delante que siempre falla, así que
#     el instalador cae al arranque a mano, como en un contenedor o en WSL sin
#     systemd. 🔴 Y nunca toca los servicios de quien lo corre.
#   - tmux en un servidor aparte (`HUB_TMUX_SOCKET`): no ve tus sesiones.
#   - NO es limpio: los paquetes del sistema (git, python3, tmux, curl) son los
#     de esta máquina, y la caché de `uv` se comparte para no bajar todo otra vez.
#
# El clon sale del commit actual de este repo (lo sin commit no entra), y todo
# se borra al terminar salvo que falle algo: entonces dice dónde quedó.
set -uo pipefail
AQUI=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$AQUI/../.." && pwd)
CON_KITS=1
[ "${1:-}" = "--sin-kits" ] && CON_KITS=0

SALA=$(mktemp -d "${TMPDIR:-/tmp}/sala-local.XXXXXX")
CASA="$SALA/casa"
BIN="$SALA/bin"
mkdir -p "$CASA" "$BIN"
PUERTO=$(python3 -c 'import socket; s=socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1]); s.close()')
fallos=0
bien() { printf '  ✓ %s\n' "$*"; }
mal()  { printf '  ✗ %s\n' "$*"; fallos=$((fallos + 1)); }
paso() { printf '\n\033[1m%s\033[0m\n' "$*"; }

# Lo del sistema, enlazado uno a uno salvo lo que la sala no debe tener: así
# `claude` no aparece aunque esté en /usr/bin.
for dir in /usr/bin /bin; do
  for programa in "$dir"/*; do
    nombre=$(basename "$programa")
    case "$nombre" in systemctl|loginctl|systemd-run) continue ;; esac
    [ -e "$BIN/$nombre" ] || ln -s "$programa" "$BIN/$nombre"
  done
done
# Sin systemd: el de mentira contesta que no hay bus.
printf '#!/bin/sh\necho "Failed to connect to bus: No medium found" >&2\nexit 1\n' > "$BIN/systemctl"
printf '#!/bin/sh\nexit 1\n' > "$BIN/loginctl"
chmod +x "$BIN/systemctl" "$BIN/loginctl"
ln -sf "$(command -v uv)" "$BIN/uv"
CACHE_UV=$(uv cache dir 2>/dev/null || true)
entorno=(env -i "HOME=$CASA" "PATH=$BIN" "SHELL=/bin/bash" "LANG=C.UTF-8"
         "HUB_HOME=$CASA/.local/share/hub" "HUB_PORT=$PUERTO" "HUB_TMUX_SOCKET=sala-local-$$"
         "HUB_BUSCAR_VERSIONES=0" ${CACHE_UV:+"UV_CACHE_DIR=$CACHE_UV"} "TERM=dumb")
en_sala() { "${entorno[@]}" bash -c "$1"; }

paso "La sala"
bien "HOME=$CASA, puerto $PUERTO, sin systemd"
en_sala 'command -v systemctl' | grep -q "$BIN/systemctl" && bien "el systemctl de la sala es el de mentira" \
  || { mal "el systemctl de la sala no es el de mentira: no sigo"; exit 1; }

paso "0 · Sin claude, el instalador para y deja su informe"
git clone -q "$REPO" "$SALA/sin-claude"
SIN_CLAUDE="$SALA/bin-sin-claude"
mkdir -p "$SIN_CLAUDE"
for programa in "$BIN"/*; do [ "$(basename "$programa")" = claude ] || ln -s "$programa" "$SIN_CLAUDE/"; done
if "${entorno[@]}" "PATH=$SIN_CLAUDE" "HUB_HOME=$SALA/casa-sin-claude" bash -c "cd '$SALA/sin-claude' && bash scripts/instalar.sh" \
     > "$SALA/sin-claude.log" 2>&1; then
  mal "sin claude, instalar.sh siguió"
else
  grep -q "Apuntado un informe" "$SALA/sin-claude.log" && bien "paró y apuntó su informe (falta_programa)" \
    || mal "paró pero no apuntó informe (registro: $SALA/sin-claude.log)"
fi

paso "1 · Clonar"
git clone -q "$REPO" "$CASA/hub" && bien "clon de $(git -C "$CASA/hub" log --oneline -1 | cut -c1-60)" || { mal "no se pudo clonar"; exit 1; }

paso "2 · Instalar (instalar.sh, sin systemd)"
if en_sala "cd '$CASA/hub' && bash scripts/instalar.sh" > "$SALA/instalar.log" 2>&1; then
  bien "instalar.sh terminó"
  grep -q "systemd --user no responde: se omiten los servicios" "$SALA/instalar.log" && bien "cayó al arranque a mano" \
    || mal "no dijo que no hay systemd"
else
  mal "instalar.sh falló (registro: $SALA/instalar.log)"; tail -15 "$SALA/instalar.log"
fi

paso "3 · El doctor"
if en_sala "cd '$CASA/hub' && bash scripts/doctor.sh" > "$SALA/doctor.log" 2>&1; then
  bien "doctor.sh sin faltas imprescindibles"
else
  mal "doctor.sh dice que falta algo (registro: $SALA/doctor.log)"; tail -8 "$SALA/doctor.log"
fi

paso "4 · Arrancar a mano y mirar las pantallas"
if en_sala "cd '$CASA/hub' && bash scripts/arrancar.sh" > "$SALA/arrancar.log" 2>&1; then
  bien "arrancar.sh: web y muestreo"
  for ruta in / /guia /maquina /actualizaciones /trabajo; do
    codigo=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$PUERTO$ruta" || true)
    [ "$codigo" = "200" ] && bien "$ruta → 200" || mal "$ruta → ${codigo:-sin respuesta}"
  done
  guia=$(curl -s "http://127.0.0.1:$PUERTO/guia" || true)   # guardada antes, sin tubería (C-0638)
  grep -q 'id="informes-fallos"' <<<"$guia" && bien "la Guía enseña «Informes de fallos»" \
    || mal "la Guía no enseña «Informes de fallos»"
  en_sala "cd '$CASA/hub' && bash scripts/arrancar.sh --parar" >/dev/null 2>&1 && bien "parado"
else
  mal "arrancar.sh falló (registro: $SALA/arrancar.log)"; tail -15 "$SALA/arrancar.log"
fi

paso "5 · Un fallo de verdad deja su informe"
if en_sala "cd '$CASA/hub' && printf 'tocado\n' >> README.md && bash scripts/actualizar.sh --sin-bajar" > "$SALA/actualizar.log" 2>&1; then
  mal "actualizar.sh no paró con cambios sin guardar"
else
  ls "$CASA/.local/share/hub/informes/pendientes/"*.json >/dev/null 2>&1 && bien "informe apuntado: $(cat "$CASA/.local/share/hub/informes/pendientes/"*.json | python3 -c 'import json,sys; d=json.load(sys.stdin); print(d["clase"], d.get("paso"), d.get("causa"))')" \
    || mal "no quedó ningún informe"
  if grep -rqs -e "$CASA" -e "$REPO" "$CASA/.local/share/hub/informes/pendientes/"; then mal "el informe lleva una ruta"; else bien "el informe no lleva rutas"; fi
fi
git -C "$CASA/hub" checkout -q README.md

if [ "$CON_KITS" -eq 1 ]; then
  paso "6 · Los kits del catálogo (install.sh --sin-servicio)"
  ids=$(sed -n 's/^[[:space:]]*-[[:space:]]*id:[[:space:]]*\([a-z][a-z0-9-]*\).*/\1/p' "$CASA/hub/kits.yml")
  for id in $ids; do
    origen=$(en_sala "cd '$CASA/hub' && uv run --quiet python -c \"from hub import kits; print(kits.catalogo()['$id'].get('origen') or '')\"" 2>/dev/null)
    [ "$origen" = "interno" ] && { bien "$id viene con el hub"; continue; }
    if ! en_sala "cd '$CASA/hub' && bash scripts/kit.sh instalar $id" > "$SALA/kit-$id.log" 2>&1; then
      mal "$id: no se pudo traer (registro: $SALA/kit-$id.log)"; continue
    fi
    ruta=$(en_sala "cd '$CASA/hub' && bash scripts/kit.sh ruta $id" 2>/dev/null | tail -1)
    if en_sala "cd '$CASA/hub' && uv run --quiet python -m hub.guiones revisar '$ruta'" > "$SALA/guiones-$id.log" 2>&1; then
      bien "$id: sus guiones no usan nada de zsh ni bashismos bajo sh"
    else
      mal "$id: guiones que fallarían en otra máquina"; head -5 "$SALA/guiones-$id.log"
    fi
    if [ -f "$ruta/install.sh" ]; then
      if en_sala "cd '$ruta' && bash install.sh --sin-servicio" > "$SALA/install-$id.log" 2>&1; then
        bien "$id: install.sh --sin-servicio terminó"
      else
        mal "$id: install.sh --sin-servicio falló (registro: $SALA/install-$id.log)"; tail -8 "$SALA/install-$id.log"
      fi
    else
      bien "$id: no trae instalador"
    fi
  done
fi

paso "Resultado"
if [ "$fallos" -eq 0 ]; then
  bien "todo en pie"
  rm -rf "$SALA"
  exit 0
fi
printf '  ✗ %s fallos. La sala queda en %s para mirarla.\n' "$fallos" "$SALA"
exit 1
