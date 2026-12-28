#!/usr/bin/env bash
# Linux (Debian or Ubuntu, x86_64): builds the Tauri window and its packages:
#   1) the Python engine as a PyInstaller folder: build/engine/local-ocr-engine/
#   2) app/src-tauri/target/release/bundle/deb/LocalOCR_*_amd64.deb
#   3) app/src-tauri/target/release/bundle/appimage/LocalOCR_*_amd64.AppImage
# Needs Rust, Node/npm and the system packages named in docs/usage.md. Models are not bundled (see README).
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
root=$PWD
export PATH="$HOME/.cargo/bin:$PATH"
./setup_venv.sh
python=$root/.venv/bin/python
"$python" -m pip install --disable-pip-version-check pyinstaller==6.22.3

# The same options as scripts/paddle_args.bat.
paddle_args=(--collect-all paddle --collect-all paddlex --collect-all paddleocr)
for package in paddlex paddleocr paddlepaddle opencv-contrib-python pyclipper shapely imagesize pypdfium2 python-bidi numpy \
  pillow pyyaml pydantic requests ujson prettytable py-cpuinfo ruamel.yaml pandas filelock colorlog modelscope \
  huggingface_hub aistudio_sdk chardet packaging typing_extensions psutil; do
  paddle_args+=(--copy-metadata "$package")
done
"$python" -m PyInstaller --noconfirm --clean --onedir --console --name local-ocr-engine \
  --distpath build/engine --workpath build/engine-work --specpath build \
  --exclude-module PySide6 --exclude-module shiboken6 \
  --exclude-module readline --exclude-module dbm --exclude-module _dbm --exclude-module _gdbm \
  --paths "$root" "${paddle_args[@]}" scripts/engine_main.py
# (readline and dbm would bring GNU Readline and GDBM, which are GPL. The engine does not use them.)

cd app
[ -d node_modules ] || npm ci
# The license notices of everything bundled go into both packages as THIRD_PARTY_NOTICES.txt.
notices() { "$python" "$root/scripts/third_party_notices.py" "$root/build/engine-work/local-ocr-engine" "$@"; }
notices "$root/build/THIRD_PARTY_NOTICES.txt"
npx tauri build --no-bundle
npx tauri bundle --bundles deb --config src-tauri/tauri.bundle.json

# linuxdeploy rewrites every library it finds in the AppDir, which would change the engine's. So the AppImage is made
# without the engine first, then packed again with the engine and with the notices of the libraries linuxdeploy added.
npx tauri bundle --bundles appimage
cd src-tauri/target/release/bundle/appimage
# GTK's TIFF loader is left out: it needs libtiff, which needs JBIG-KIT, which is GPL. Nothing else there uses them, and
# the app reads TIFF images without GTK.
lib=LocalOCR.AppDir/usr/lib
loaders=$lib/gdk-pixbuf-2.0/2.10.0
rm "$loaders/loaders/libpixbufloader-tiff.so" "$lib/libtiff.so.6" "$lib/libjbig.so.0"
rm -r LocalOCR.AppDir/usr/share/doc/{libtiff6,libjbig0} # their copyright files
awk 'BEGIN { RS = ""; ORS = "\n\n" } !/libpixbufloader-tiff/' "$loaders/loaders.cache" > "$root/build/loaders.cache"
cp "$root/build/loaders.cache" "$loaders/loaders.cache"
resources=LocalOCR.AppDir/usr/lib/LocalOCR
mkdir -p "$resources"
cp -a "$root/build/engine/local-ocr-engine" "$resources/engine"
notices "$resources/THIRD_PARTY_NOTICES.txt" LocalOCR.AppDir
image=$(ls LocalOCR_*.AppImage)
rm "$image"
ARCH=x86_64 LDAI_OUTPUT=$image OUTPUT=$image APPIMAGE_EXTRACT_AND_RUN=1 \
  ./tools/linuxdeploy-plugin-appimage.AppImage --appdir LocalOCR.AppDir
chmod +x "$image"
echo "Done: app/src-tauri/target/release/bundle/deb/ and app/src-tauri/target/release/bundle/appimage/"
