@echo off
rem Double-click launcher for a source checkout on Windows (the built app needs no Python).
rem Uses the project's .venv and the models folder at the repository root (or DEID_MODELS_DIR).
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\pythonw.exe" (
  echo ClinicSafeAI is not installed in this folder yet. See app\launcher\README.md.
  pause
  exit /b 1
)
start "" ".venv\Scripts\pythonw.exe" -m app.launcher
