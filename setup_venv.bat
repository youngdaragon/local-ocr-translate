@echo off
setlocal
rem pip older than 25.3 (Python 3.11 ships 24.0) reads requirements*.txt with the system code page (cp949 on Korean Windows) unless UTF-8 mode is on.
set "PYTHONUTF8=1"
rem Creates .venv and installs requirements.txt on first use. Called by run.bat, run_tauri.bat and scripts\build_*.bat.
rem This only installs Python packages. OCR models are NOT downloaded here: see README (install).
cd /d "%~dp0" || exit /b 1
if exist ".venv\.ready" if exist ".venv\Scripts\python.exe" if exist ".venv\Scripts\pythonw.exe" exit /b 0
if exist ".venv" if not exist ".venv\Scripts\pythonw.exe" (
  echo [error] The .venv folder next to run.bat is incomplete. Delete that .venv folder and run again.
  exit /b 1
)
echo [setup] First run: creating .venv and downloading packages. This takes a few minutes...
if exist ".venv\.ready" del ".venv\.ready"
if not exist ".venv\Scripts\python.exe" (
  py -3.11 -m venv .venv 2>nul || python -m venv .venv
)
if not exist ".venv\Scripts\pythonw.exe" (
  echo [error] Python 3.11 is required. Install it from https://www.python.org and run again.
  exit /b 1
)
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info[:2] != (3, 11))"
if errorlevel 1 (
  echo [error] .venv must use Python 3.11. Install Python 3.11, delete the .venv folder, and run again.
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo [error] Package install failed. Check the internet connection and run again.
  exit /b 1
)
echo ok> ".venv\.ready"
exit /b 0
