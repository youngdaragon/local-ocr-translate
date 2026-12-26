@echo off
setlocal
rem pip older than 25.3 (Python 3.11 ships 24.0) reads requirements*.txt with the system code page (cp949 on Korean Windows) unless UTF-8 mode is on.
set "PYTHONUTF8=1"
rem One-click start: prepares .venv on first use, then opens the old window (reading only).
rem You can also drop image files or folders onto this file.
cd /d "%~dp0"
call "%~dp0setup_venv.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0scripts\gui_main.py" %*
