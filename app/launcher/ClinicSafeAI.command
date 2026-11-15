#!/bin/bash
# Double-click launcher for a source checkout on macOS (the built app needs no Python).
# Uses the project's .venv and the models folder at the repository root (or DEID_MODELS_DIR).
cd "$(dirname "$0")/../.." || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "ClinicSafeAI is not installed in this folder yet. See app/launcher/README.md."
  read -r -p "Press Return to close."
  exit 1
fi
exec .venv/bin/python -m app.launcher
