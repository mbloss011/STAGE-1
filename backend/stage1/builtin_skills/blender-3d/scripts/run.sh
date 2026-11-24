#!/usr/bin/env bash
# Run a Blender Python script headless with the bundled helpers importable:
#   run.sh <script.py> [args passed to the script after --]
set -euo pipefail
SCRIPT="${1:?usage: run.sh <script.py> [args]}"; shift || true
HERE="${SKILL_DIR:-$(cd "$(dirname "$0")/.." && pwd)}/scripts"
BLENDER=$(command -v blender || echo "$HOME/.local/bin/blender")
[ -x "$BLENDER" ] || { echo "Blender is not installed: run install_blender.sh first"; exit 1; }
export PYTHONPATH="$HERE${PYTHONPATH:+:$PYTHONPATH}"
exec "$BLENDER" --background --factory-startup --python-exit-code 1 --python "$SCRIPT" -- "$@"
