#!/usr/bin/env bash
# El gestor de kits, sin necesidad de que el hub esté corriendo.
#
#   bash scripts/kit.sh listar
#   bash scripts/kit.sh instalar <id> [version]
#   bash scripts/kit.sh ruta <id> [version]     ← lo que resuelve un apuntador
#   bash scripts/kit.sh estado [proyecto]
#   bash scripts/kit.sh arbol                   ← quién provee qué, y qué falta
#   bash scripts/kit.sh verificar <ruta|id>
#   bash scripts/kit.sh declarar <id> <dirección> [version]   ← un kit propio (privado)
set -euo pipefail
# `--frozen` en cada `uv` (decisión 497): el lock tal cual, nunca reescrito.
# Como opción y no como `UV_FROZEN` exportado, que heredarían el hub, su tmux
# y las sesiones de quien lo usa, y rompería `uv` en sus otros proyectos.
RAIZ=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
cd "$RAIZ"
exec uv run --frozen python -m hub.kits_cli "$@"
