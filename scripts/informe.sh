#!/usr/bin/env bash
# Apunta un informe de fallo, o cierra un encargo de «Preparar con Claude»
# (C-0510, decisión 475). Es `python -m hub.informes` para los guiones y para
# Claude, que no saben dónde está el Python del hub:
#
#   bash scripts/informe.sh apuntar --clase actualizar --paso bajar --orden "git pull --ff-only" --codigo 1
#   bash scripts/informe.sh cerrar <id> --resultado bien --esquivo ninguno
#
# Lo llaman el `trap` de actualizar.sh y de instalar.sh cuando algo ya ha
# fallado, así que 🔴 nunca empeora nada: sin `uv` ni `python3` no hace nada y
# sale con 0, y lo que apunta sale de una lista blanca (sin rutas ni nombres:
# `src/hub/informes_esquema.py`). No manda nada: eso lo decide la persona en
# el hub, en Guía → Informes de fallos.
set -uo pipefail
RAIZ=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export HUB_HOME=${HUB_HOME:-$HOME/.local/share/hub}

# Con el Python del entorno del hub si ya existe; si no —instalando, antes de
# `uv sync`—, con el python3 del sistema: el módulo sólo usa la biblioteca
# estándar. Nunca `uv run`: a mitad de una actualización el entorno puede no
# estar al día, y `uv run` lo sincronizaría (con red) para apuntar un fallo.
export PYTHONPATH="$RAIZ/src${PYTHONPATH:+:$PYTHONPATH}"
if [ -x "$RAIZ/.venv/bin/python" ]; then
  exec "$RAIZ/.venv/bin/python" -m hub.informes "$@"
elif command -v python3 >/dev/null 2>&1 && python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
  exec python3 -m hub.informes "$@"
fi
exit 0
