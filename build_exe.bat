@echo off
setlocal
rem pip older than 25.3 (Python 3.11 ships 24.0) reads requirements*.txt with the system code page (cp949 on Korean Windows) unless UTF-8 mode is on.
set "PYTHONUTF8=1"
rem Builds a single executable: dist\LocalOCR.exe (not committed). Models are not bundled (see README).
cd /d "%~dp0"
call "%~dp0setup_venv.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check pyinstaller==6.22.3
if errorlevel 1 (
  pause
  exit /b 1
)
rem paddlex checks its dependencies through package metadata, so the metadata is copied too.
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name LocalOCR ^
  --collect-all paddle --collect-all paddlex --collect-all paddleocr ^
  --copy-metadata paddlex --copy-metadata paddleocr --copy-metadata paddlepaddle --copy-metadata opencv-contrib-python ^
  --copy-metadata pyclipper --copy-metadata shapely --copy-metadata imagesize --copy-metadata pypdfium2 ^
  --copy-metadata python-bidi --copy-metadata numpy --copy-metadata pillow --copy-metadata pyyaml ^
  --copy-metadata pydantic --copy-metadata requests --copy-metadata ujson --copy-metadata prettytable ^
  --copy-metadata py-cpuinfo --copy-metadata ruamel.yaml --copy-metadata pandas --copy-metadata filelock ^
  --copy-metadata colorlog --copy-metadata modelscope --copy-metadata huggingface_hub --copy-metadata aistudio_sdk ^
  --copy-metadata chardet --copy-metadata packaging --copy-metadata typing_extensions --copy-metadata psutil ^
  app.py
if errorlevel 1 (
  echo [error] Build failed.
  pause
  exit /b 1
)
echo Done: dist\LocalOCR.exe
