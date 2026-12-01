#!/bin/bash
# ClinicSafeAI: set up this Mac for development. Double-click it in Finder, or run it in Terminal.
# Needs Homebrew (https://brew.sh) and the internet; takes 10 to 30 minutes, most of it downloads.
set -euo pipefail
cd "$(dirname "$0")/../../.."
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)" && break; done   # Finder starts scripts without the shell profile
echo "Setting up ClinicSafeAI in $PWD"
fail() { echo; echo "A step failed: $1. Send Claude a screenshot of this window."; read -r -p "Press Return to close."; exit 1; }
trap 'fail "line $LINENO"' ERR
command -v brew >/dev/null || fail "Homebrew is missing. Install it from https://brew.sh, then run this again"
command -v git >/dev/null || brew install git
command -v node >/dev/null || brew install node
command -v tesseract >/dev/null || brew install tesseract
PY="$(command -v python3.12 || true)"
if [ -z "$PY" ]; then brew install python@3.12; PY="$(brew --prefix python@3.12)/bin/python3.12"; fi

echo "[1/3] Python environment and packages"
[ -x .venv/bin/python ] || "$PY" -m venv .venv
.venv/bin/python -m pip install --disable-pip-version-check -r requirements-dev.txt -r requirements-build.txt
echo "[2/3] The screen"
(cd app/ui && npm ci && npm run build)
echo "[3/3] The checked models, about 1.7 GB"
[ -f models/MANIFEST.json ] && echo "Already here." || .venv/bin/python scripts/fetch_models.py --out models

echo
echo "Done. Open the app with run-app.command in this folder."
read -r -p "Press Return to close."
