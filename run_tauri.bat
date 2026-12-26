@echo off
setlocal
rem Development start of the Tauri window: the engine runs from this folder's .venv (python -m local_ocr).
rem Prepares .venv and app\node_modules on first use. Needs Rust (cargo in %USERPROFILE%\.cargo\bin) and Node/npm.
rem For a normal install use the installer made by scripts\build_tauri.bat instead.
set "PYTHONUTF8=1"
cd /d "%~dp0"
set "PATH=%USERPROFILE%\.cargo\bin;%PATH%"
call "%~dp0setup_venv.bat"
if errorlevel 1 (
  pause
  exit /b 1
)
cd /d "%~dp0app"
if not exist node_modules (
  call npm ci
  if errorlevel 1 (
    pause
    exit /b 1
  )
)
call npx tauri dev
