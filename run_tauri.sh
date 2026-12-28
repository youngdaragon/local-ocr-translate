#!/usr/bin/env bash
# Linux: development start of the Tauri window; the engine runs from this folder's .venv (python -m local_ocr).
# Needs Rust, Node/npm and the system packages named in docs/usage.md. For a normal install use the .deb or .AppImage
# made by scripts/build_tauri.sh: only those have the network lock of app/src-tauri/src/offline.rs.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"
export PATH="$HOME/.cargo/bin:$PATH"
./setup_venv.sh
cd app
[ -d node_modules ] || npm ci
exec npx tauri dev
