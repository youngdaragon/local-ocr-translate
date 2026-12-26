@echo off
setlocal
rem pip older than 25.3 (Python 3.11 ships 24.0) reads requirements*.txt with the system code page (cp949 on Korean Windows) unless UTF-8 mode is on.
set "PYTHONUTF8=1"
rem Builds the old window as a single executable: dist\LocalOCR.exe (not committed). Models are not bundled (see README).
cd /d "%~dp0.."
call "%~dp0..\setup_venv.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check pyinstaller==6.22.3
if errorlevel 1 (
  pause
  exit /b 1
)
call "%~dp0paddle_args.bat"
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --onefile --windowed --name LocalOCR ^
  --paths "%CD%" %PADDLE_ARGS% ^
  scripts\gui_main.py
if errorlevel 1 (
  echo [error] Build failed.
  pause
  exit /b 1
)
echo Done: dist\LocalOCR.exe
