#!/usr/bin/env bash
# El servicio de usuario del puente (systemd). La unidad se genera aquí, con la
# carpeta real de este clon y el uv que se encuentre: el repositorio no lleva
# ninguna ruta fija y no se reescribe al instalar. Funciona igual desde
# ~/projects/puente-kvm que desde <otro-repo>/componentes/puente-kvm.
#
#   bash scripts/servicio.sh unidad      # enseña la unidad que instalaría, sin tocar nada
#   bash scripts/servicio.sh instalar    # la escribe en ~/.config/systemd/user y arranca el puente
#   bash scripts/servicio.sh reiniciar | estado | registro | quitar
#                                      # (reiniciar pone al día una unidad de una versión anterior)
#   bash scripts/servicio.sh reiniciar --si-libre   # no lo corta a mitad de una tarea (sale con 3)
#
# Sin systemd (WSL sin systemd, macOS): bash scripts/arrancar.sh
set -euo pipefail
codigo="$(cd "$(dirname "$0")/.." && pwd -P)"
nombre="${PUENTE_SERVICIO:-puente-kvm}"
unidad="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$nombre.service"
entorno="${PUENTE_ENTORNO:-$HOME/.config/puente-kvm/entorno}"

generar() {
  local uv
  uv="$(command -v uv || true)"
  if [ -z "$uv" ]; then
    echo "No encuentro uv en el PATH: instálalo (https://docs.astral.sh/uv/) y repite." >&2
    exit 1
  fi
  cat <<UNIDAD
# Generada por scripts/servicio.sh desde $codigo: no la edites, vuelve a instalar.
[Unit]
Description=Puente KVM (Claude Code y un Mac por JetKVM)
# Sin tope de intentos: quien lo usa puede estar lejos de esta PC, y con el tope
# de systemd se quedaría parado hasta que alguien lo arrancara a mano.
StartLimitIntervalSec=0

[Service]
WorkingDirectory=$codigo
# La contraseña del JetKVM no va aquí: va en este archivo, fuera del repositorio y con permisos 600.
EnvironmentFile=-$entorno
# El PATH de quien instaló: bajo systemd no está ~/.local/bin, y sin él no se
# encuentran claude ni uv al abrir la terminal de Claude.
Environment="PATH=$PATH"
UNIDAD
  # PUENTE_SERVICIO también: el botón «Reiniciar el puente» mira por ese nombre
  # si el proceso es el de su unidad. HUB_HOME, si el hub no está en su sitio
  # de siempre: de ahí lee el puente los colores del hub (decisión 498 del hub).
  for v in PUENTE_PUERTO PUENTE_PUERTO_MOVIL PUENTE_HUB_PUERTO PUENTE_HOME PUENTE_TRABAJO PUENTE_ENTORNO PUENTE_SERVICIO HUB_HOME; do
    if [ -n "${!v:-}" ]; then echo "Environment=\"$v=${!v}\""; fi
  done
  cat <<UNIDAD
ExecStart=$uv run --frozen puente-kvm web
Restart=always
RestartSec=10
# Al pararlo (stop, restart) sale con 143 por SIGTERM: es un final normal, no un fallo.
SuccessExitStatus=143

[Install]
WantedBy=default.target
UNIDAD
}

# Una unidad instalada antes de que el puente se levantara siempre solo: se le
# cambian esas líneas y nada más. No se genera otra vez, porque llevaría el PATH y
# las variables de quien actualiza, no las de quien instaló (con otra
# PUENTE_TRABAJO, su carpeta de trabajo). No corta nada: vale desde el
# `daemon-reload`, sin reiniciar, así que se hace aunque el puente esté ocupado.
poner_al_dia() {
  if ! grep -q '^# Generada por scripts/servicio.sh' "$unidad" 2>/dev/null \
     || ! grep -qx 'Restart=on-failure' "$unidad"; then return 0; fi
  sed -e 's/^Restart=on-failure$/Restart=always\nRestartSec=10/' \
      -e 's/^\[Unit\]$/[Unit]\nStartLimitIntervalSec=0/' "$unidad" > "$unidad.tmp" && mv "$unidad.tmp" "$unidad"
  systemctl --user daemon-reload
}

case "${1:-}" in
  unidad) generar ;;
  instalar)
    contenido="$(generar)"
    mkdir -p "$(dirname "$unidad")" "$(dirname "$entorno")"
    printf '%s\n' "$contenido" > "$unidad.tmp" && mv "$unidad.tmp" "$unidad"
    [ -f "$entorno" ] || install -m 600 /dev/null "$entorno"
    systemctl --user daemon-reload
    systemctl --user enable --now "$nombre"
    echo "Puente en http://127.0.0.1:${PUENTE_PUERTO:-8794} (unidad: $unidad)"
    ;;
  reiniciar)
    poner_al_dia
    if [ "${2:-}" = "--si-libre" ]; then
      # Lo pide quien actualiza el repositorio que contiene al puente: un reinicio a
      # mitad de una lectura o una escritura la corta. Si está ocupado, sale con 3 y
      # dice por qué; si no se le puede preguntar, tampoco se reinicia a ciegas (4).
      # Entre la pregunta y el reinicio queda un instante en que podría empezar una
      # tarea: se acepta, porque quien actualiza no la está lanzando a la vez.
      puerto="$(systemctl --user show -p Environment --value "$nombre" 2>/dev/null | tr ' ' '\n' \
                | sed -n 's/^PUENTE_PUERTO=//p' | head -1 || true)"
      rc=0
      motivo="$(cd "$codigo" && PUENTE_PUERTO="${puerto:-${PUENTE_PUERTO:-8794}}" \
                uv run --frozen --quiet puente-kvm ocupado 2>&1)" || rc=$?
      if [ "$rc" -eq 3 ]; then
        echo "$motivo"
        exit 3
      elif [ "$rc" -ne 0 ]; then
        echo "no pude preguntarle al puente si está ocupado: $motivo" >&2
        exit 4
      fi
    fi
    systemctl --user restart "$nombre"
    # La conversación de Claude vive en tmux, fuera del servicio, a propósito: sigue
    # abierta, y con ella su servidor MCP con el código de antes.
    echo "Si has actualizado el puente: en su pantalla, «Reabrir la conversación de Claude», para que Claude cargue el código nuevo."
    ;;
  estado) systemctl --user status "$nombre" --no-pager ;;
  registro) journalctl --user -u "$nombre" -n 100 --no-pager ;;
  quitar)
    systemctl --user disable --now "$nombre" || true
    rm -f "$unidad"
    systemctl --user daemon-reload
    systemctl --user reset-failed "$nombre" 2>/dev/null || true
    # La conversación de Claude abierta (nace fuera del servicio y le sobreviviría):
    # sólo la del puente, por su nombre exacto, en el servidor de tmux del usuario.
    # Claude Code ya la tiene guardada.
    sesion="${PUENTE_SESION_CLAUDE:-puente-claude}"
    tmux_orden=(tmux)
    if [ -n "${PUENTE_TMUX_SOCKET:-}" ]; then tmux_orden=(tmux -L "$PUENTE_TMUX_SOCKET"); fi
    if "${tmux_orden[@]}" has-session -t "=$sesion" 2>/dev/null; then
      "${tmux_orden[@]}" kill-session -t "=$sesion" || true
    fi
    echo "Quitado. La carpeta de trabajo, con lo leído del Mac, y los datos del puente se quedan: bórralos tú si quieres."
    ;;
  *) echo "uso: $0 unidad|instalar|reiniciar|estado|registro|quitar"; exit 1 ;;
esac
