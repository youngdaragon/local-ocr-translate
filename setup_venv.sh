#!/usr/bin/env bash
# Linux: creates .venv and installs requirements.txt on first use. Called by run.sh, run_tauri.sh and scripts/build_tauri.sh.
# This only installs Python packages. OCR models are NOT downloaded here: see README (install).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
if [ -f .venv/.ready ] && [ -x .venv/bin/python ]; then exit 0; fi
if [ -e .venv ] && [ ! -x .venv/bin/python ]; then
  echo "[error] The .venv folder is incomplete or was made on Windows. Delete it and run again." >&2
  exit 1
fi
echo "[setup] First run: creating .venv and downloading packages. This takes a few minutes..."
if [ ! -e .venv ]; then
  python=$(command -v python3.11 || command -v python3 || true)
  if [ -z "$python" ] || ! "$python" -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
    echo "[error] Python 3.11 is required (python3.11 on the PATH)." >&2
    exit 1
  fi
  "$python" -m venv .venv
fi
if ! .venv/bin/python -c 'import sys; sys.exit(sys.version_info[:2] != (3, 11))'; then
  echo "[error] .venv must use Python 3.11. Install Python 3.11, delete the .venv folder, and run again." >&2
  exit 1
fi
.venv/bin/python -m pip install --disable-pip-version-check -r requirements.txt
echo ok > .venv/.ready
