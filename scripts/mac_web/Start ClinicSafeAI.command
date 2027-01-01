#!/bin/bash
# ClinicSafeAI on a Mac, in the browser on this Mac (the local website). Double-click to start.
#
# The first start sets ClinicSafeAI up in this folder: Python 3.12 (through uv, no administrator
# password), the pinned packages, and the pinned models, checked against the copy the release was
# tested with (models-reference.json). Later starts take about a minute. Nothing leaves this Mac:
# the review screen is served to this Mac only (127.0.0.1, a new key at every start), and the
# models run offline once they are here (CLAUDE.md invariants 1, 2 and 10).

cd "$(dirname "$0")" || exit 1
HERE=$(pwd)
PY="$HERE/.venv/bin/python"
UV_VERSION="0.11.32"
# SHA-256 of https://astral.sh/uv/$UV_VERSION/install.sh: change both together.
UV_INSTALLER_SHA256="43aff33a967fe40e8c17949d8c85c65bc43f3b5c94742393c957f56ab5ba80f4"
UV="${CLINICSAFEAI_UV:-$HOME/.local/bin/uv}"

say() { printf '\n%s\n' "$*"; }
stop() {
  say "$*"
  say "Press Return to close this window."
  read -r _
  exit 1
}

say "ClinicSafeAI"

# This Mac: Apple silicon, macOS 14 or later, FileVault on (spec R1.6: patient details only on an
# encrypted drive). Checked first, so nothing is downloaded on a Mac that cannot run it.
[ "$(uname -m)" = "arm64" ] || stop "This Mac has an Intel processor. ClinicSafeAI needs a Mac with Apple silicon (M1 or newer)."
major=$(sw_vers -productVersion | cut -d. -f1)
[ "${major:-0}" -ge 14 ] || stop "ClinicSafeAI needs macOS 14 (Sonoma) or newer. This Mac has macOS $(sw_vers -productVersion). Update it in System Settings > General > Software Update, then open ClinicSafeAI again."
fdesetup status 2>/dev/null | grep -q "FileVault is On" || stop "FileVault is off or still working on this Mac. Patient information must only be kept on an encrypted drive. Turn on FileVault in System Settings > Privacy & Security > FileVault and let it finish, then open ClinicSafeAI again."

if [ ! -f "$HERE/.venv/.clinicsafeai-ready" ] || [ ! -f "$HERE/models/MANIFEST.json" ]; then
  say "First start: setting ClinicSafeAI up on this Mac. This takes 10 to 20 minutes and downloads about 3 GB. Keep this window open."
fi

if [ ! -f "$HERE/.venv/.clinicsafeai-ready" ]; then
  if [ ! -x "$UV" ]; then
    say "Getting the Python installer (uv $UV_VERSION)..."
    installer="$HERE/.uv-install.sh"
    curl -LsSf -o "$installer" "https://astral.sh/uv/$UV_VERSION/install.sh" \
      || stop "The setup could not download what it needs. Check the internet connection, then open ClinicSafeAI again."
    echo "$UV_INSTALLER_SHA256  $installer" | shasum -a 256 -c - >/dev/null 2>&1 \
      || { rm -f "$installer"; stop "The downloaded installer is not the one ClinicSafeAI was tested with, so it was not run. Please tell your IT contact."; }
    env UV_NO_MODIFY_PATH=1 sh "$installer" >/dev/null \
      || stop "The setup could not download what it needs. Check the internet connection, then open ClinicSafeAI again."
    rm -f "$installer"
  fi
  say "Getting Python 3.12 and the packages ClinicSafeAI uses..."
  "$UV" venv --quiet --allow-existing --python 3.12 "$HERE/.venv" \
    || stop "Python 3.12 could not be set up. Check the internet connection, then open ClinicSafeAI again."
  "$UV" pip install --quiet --python "$PY" --require-hashes -r "$HERE/requirements.lock" \
    || stop "The packages could not be installed. Check the internet connection, then open ClinicSafeAI again."
  touch "$HERE/.venv/.clinicsafeai-ready"
fi

verify_models() {
  "$PY" - "$HERE/models/MANIFEST.json" "$HERE/models-reference.json" <<'EOF'
import json, sys
got = {e["repo"]: e for e in json.load(open(sys.argv[1]))}
for want in json.load(open(sys.argv[2])):
    have = got.get(want["repo"])
    if have is None or have["revision"] != want["revision"] or have["files"] != want["files"]:
        sys.exit(f"{want['repo']} differs from the tested copy")
EOF
}

if [ ! -f "$HERE/models/MANIFEST.json" ] || ! verify_models 2>/dev/null; then
  say "Getting the detection models (about 1.8 GB)..."
  rm -rf "$HERE/models"
  "$PY" "$HERE/scripts/fetch_models.py" --out "$HERE/models" >/dev/null \
    || stop "The models could not be downloaded. Check the internet connection, then open ClinicSafeAI again."
  verify_models || { rm -rf "$HERE/models"; stop "The downloaded models are not the ones ClinicSafeAI was tested with, so they were removed. Please tell your IT contact."; }
fi

if [ ! -x /opt/homebrew/bin/tesseract ] && [ ! -x /usr/local/bin/tesseract ]; then
  say "Note: pictures and scanned pages need the free Tesseract program, which is not on this Mac. Text, Word, Excel, CSV and typed PDF files work without it."
fi

say "Starting ClinicSafeAI. Your browser opens in about a minute."
say "Keep this window open while you use ClinicSafeAI. Close it to stop ClinicSafeAI."
export DEID_MODELS_DIR="$HERE/models" HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OPENMED_OFFLINE=1
"$PY" -m app.engine --ui
stop "ClinicSafeAI has stopped."
