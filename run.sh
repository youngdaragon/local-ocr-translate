#!/usr/bin/env bash
# Linux: prepares .venv on first use, then opens the old window (reading only): ./run.sh [images or folders ...]
set -euo pipefail
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
"$here/setup_venv.sh"
exec "$here/.venv/bin/python" "$here/scripts/gui_main.py" "$@"
