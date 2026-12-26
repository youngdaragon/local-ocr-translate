@echo off
setlocal
rem pip older than 25.3 (Python 3.11 ships 24.0) reads requirements*.txt with the system code page (cp949 on Korean Windows) unless UTF-8 mode is on.
set "PYTHONUTF8=1"
rem Builds the Tauri window and its Windows installer:
rem   1) the Python engine as a PyInstaller folder (console exe, run hidden by the window): build\engine\local-ocr-engine\
rem   2) the window + installer: app\src-tauri\target\release\bundle\nsis\LocalOCR_*_x64-setup.exe (engine bundled as resources\engine)
rem Needs Rust (cargo in %USERPROFILE%\.cargo\bin), Node/npm, and the MSVC build tools. Models are not bundled (see README).
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"
call "%~dp0setup_venv.bat"
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check pyinstaller==6.22.3
if errorlevel 1 goto :fail
rem paddlex checks its dependencies through package metadata, so the metadata is copied too (same list as build_exe.bat).
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onedir --console --name local-ocr-engine ^
  --distpath build\engine --workpath build\engine-work --specpath build ^
  --exclude-module PySide6 --exclude-module shiboken6 ^
  --collect-all paddle --collect-all paddlex --collect-all paddleocr ^
  --copy-metadata paddlex --copy-metadata paddleocr --copy-metadata paddlepaddle --copy-metadata opencv-contrib-python ^
  --copy-metadata pyclipper --copy-metadata shapely --copy-metadata imagesize --copy-metadata pypdfium2 ^
  --copy-metadata python-bidi --copy-metadata numpy --copy-metadata pillow --copy-metadata pyyaml ^
  --copy-metadata pydantic --copy-metadata requests --copy-metadata ujson --copy-metadata prettytable ^
  --copy-metadata py-cpuinfo --copy-metadata ruamel.yaml --copy-metadata pandas --copy-metadata filelock ^
  --copy-metadata colorlog --copy-metadata modelscope --copy-metadata huggingface_hub --copy-metadata aistudio_sdk ^
  --copy-metadata chardet --copy-metadata packaging --copy-metadata typing_extensions --copy-metadata psutil ^
  engine_main.py
if errorlevel 1 goto :fail
cd /d "%~dp0app"
if not exist node_modules (
  call npm ci
  if errorlevel 1 goto :fail
)
call npx tauri build --config src-tauri\tauri.bundle.json
if errorlevel 1 goto :fail
echo Done: app\src-tauri\target\release\bundle\nsis\
exit /b 0
:fail
echo [error] Build failed.
pause
exit /b 1
