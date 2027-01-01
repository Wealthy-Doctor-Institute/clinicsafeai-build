#!/bin/bash
# Build and test the ClinicSafeAI Mac installer on this Mac, the way the build workflow does
# (.github/workflows/installers.yml) when GitHub Actions cannot run (D-34, D-39, D-40).
#
#   cd clinicsafeai && bash scripts/build_mac_local.sh
#
# Needs: macOS 14 or later on Apple silicon (the pinned torch has no wheel for an Intel Mac or an earlier macOS),
# Homebrew (https://brew.sh), about 15 GB free, the internet once (Python packages, the pinned
# models, Homebrew). Takes 30 to 60 minutes. Synthetic data only: no patient file is opened.
# Result: dist/installer/ClinicSafeAI-<version>.dmg and logs in dist/mac-build/, with a summary
# at the end. This Mac's ClinicSafeAI records are not touched: the self-tests use temporary
# folders; one self-test uses the real Keychain and the real FileVault check, as a doctor's Mac would.

set -u
cd "$(dirname "$0")/.." || exit 1
ROOT=$(pwd)
OUT="$ROOT/dist/mac-build"
LOGS="$OUT/logs"
TMPD="$OUT/tmp"
mkdir -p "$LOGS"
rm -rf "$TMPD"
mkdir -p "$TMPD"
SUMMARY="$OUT/summary.txt"
: > "$SUMMARY"
FAILED=0
PY="$ROOT/.venv/bin/python"

note() { echo "$*" | tee -a "$SUMMARY"; }

# step NAME must|check COMMAND...: a "must" step stops the build when it fails; a "check" step is
# recorded and the build goes on.
step() {
  local name="$1" kind="$2"
  shift 2
  local log="$LOGS/$(echo "$name" | tr -c 'A-Za-z0-9' '-' | tr -s '-').log"
  echo
  echo "==> $name"
  local started=$SECONDS
  if "$@" >"$log" 2>&1; then
    note "PASS  $name ($((SECONDS - started)) s)"
  else
    note "FAIL  $name ($((SECONDS - started)) s), log: $log"
    tail -n 25 "$log"
    FAILED=1
    if [ "$kind" = must ]; then
      note "Stopped: the steps after this one need it."
      exit 1
    fi
  fi
}

prerequisites() {
  sw_vers
  uname -m
  xcode-select -p || { echo "Install the command line tools first: xcode-select --install"; return 1; }
  command -v brew || { echo "Install Homebrew first from https://brew.sh, then run this again."; return 1; }
  for formula in python@3.12 node; do
    brew list --formula "$formula" >/dev/null 2>&1 || brew install "$formula" || return 1
  done
}

python_env() {
  local base
  base="$(brew --prefix python@3.12)/bin/python3.12"
  [ -x "$PY" ] || "$base" -m venv "$ROOT/.venv" || return 1
  "$PY" -m pip install --upgrade pip
  "$PY" -m pip install --require-hashes -r requirements.lock
}

screen() { (cd app/ui && npm ci && npm test && npm run build); }

models() { [ -f models/MANIFEST.json ] || "$PY" scripts/fetch_models.py --out models; }

OFFLINE=(HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OPENMED_OFFLINE=1)
TEST_ENV=(CI=true DEID_DEV_MEMORY_KEYSTORE=1 DEID_DEV_ALLOW_UNENCRYPTED_DISK=1)

open_dmg() {
  local dmg
  dmg=$(ls dist/installer/ClinicSafeAI-*.dmg | grep -v -- '-whole' | head -n 1)
  [ -n "$dmg" ] || return 1
  mkdir -p "$TMPD/mnt" "$TMPD/Applications"
  hdiutil attach -nobrowse -readonly -mountpoint "$TMPD/mnt" "$dmg" || return 1
  ditto "$TMPD/mnt/ClinicSafeAI.app" "$TMPD/Applications/ClinicSafeAI.app"
  local copied=$?
  hdiutil detach "$TMPD/mnt"
  [ $copied -eq 0 ] || return 1
  codesign --verify --deep --verbose=2 "$TMPD/Applications/ClinicSafeAI.app"
}

APP="$TMPD/Applications/ClinicSafeAI.app/Contents/MacOS/ClinicSafeAI"
run_app() { "$PY" .github/scripts/run_built_app.py --home "$TMPD/$1" --app "$APP" -- "${@:2}"; }

keychain_and_filevault() {
  "$PY" -c "from deid.vault.keys import KeyringKeyStore; s = KeyringKeyStore(); s.set('local-build-probe', 'synthetic'); assert s.get('local-build-probe') == 'synthetic'; s.delete('local-build-probe'); print('Keychain: ok')"
  "$PY" -c "from pathlib import Path; from app.engine import disk; r = disk.check(Path.home() / 'Library' / 'Application Support'); print('FileVault where ClinicSafeAI keeps its records:', r.state); raise SystemExit(0 if r.state == 'on' else 1)"
}

PW="$OUT/playwright"
playwright() {
  mkdir -p "$PW"
  [ -d "$PW/node_modules/playwright" ] || npm install --no-save --no-audit --no-fund --prefix "$PW" playwright@1.63.0 || return 1
  "$PW/node_modules/.bin/playwright" install chromium
}

note "ClinicSafeAI Mac build, $(date '+%Y-%m-%d %H:%M'), $(uname -m)"
step "prerequisites (command line tools, Homebrew, Python 3.12, Node)" must prerequisites
step "Python environment" must python_env
step "review screen: install, unit tests and build" must screen
step "models (pinned, checked against MANIFEST.json)" must models
step "text recognition for the app (pinned packages built for macOS 11, D-57)" must "$PY" scripts/mac_tesseract.py build/tesseract-macos
step "build the app (PyInstaller, models, text recognition inside)" must \
  "$PY" scripts/build_launcher.py --models models --tesseract build/tesseract-macos
export DEID_BUILD_KEY="$(cat build/dev-switch.key 2>/dev/null)"   # the development switches, for the checks below (F-29)
step "build the disk image (.dmg), signed again after the models go in" must "$PY" scripts/build_installer.py
step "open the disk image and copy the app out, signature intact" must open_dmg

step "installed app: self-test with this Mac's real checks (FileVault, Keychain)" check \
  run_app home-real --self-test --require-text-recognition
step "installed app: vault, models, text recognition (temporary folder, in-memory key store)" check \
  env "${TEST_ENV[@]}" "$PY" .github/scripts/run_built_app.py --home "$TMPD/home-vault" --app "$APP" -- --self-test-vault --require-text-recognition
step "installed app in its own window (WKWebView): set-up, approve, download saved on disk" check \
  env "${TEST_ENV[@]}" "$PY" .github/scripts/run_built_app.py --home "$TMPD/home-window" --app "$APP" -- --self-test-window
step "this Mac: Keychain probe and FileVault" check keychain_and_filevault
step "lint" check "$PY" -m ruff check .
step "Python tests (rules only)" check env "${OFFLINE[@]}" DEID_TESSERACT="$ROOT/build/tesseract-macos/tesseract" "$PY" -m pytest -q -p no:cacheprovider
step "accuracy release gate (verified models, 1,380 synthetic identifiers)" check \
  env "${OFFLINE[@]}" DEID_DEV_UNVERIFIED_MODELS=0 DEID_MODELS_DIR=models "$PY" -m pytest -q -m models tests/test_release_gate.py -p no:cacheprovider
step "browser test driver (Playwright 1.63.0, Chromium)" check playwright
step "every screen feature (from source, rules only)" check \
  bash -c "cd app/ui && NODE_PATH='$PW/node_modules' PYTHON='$PY' DEID_TESSERACT='$ROOT/build/tesseract-macos/tesseract' node e2e/flow.mjs"
step "every file type through the installed app with the verified models" check \
  bash -c "cd app/ui && NODE_PATH='$PW/node_modules' PYTHON='$PY' E2E_APP='$APP' E2E_MODELS=1 CI=true node e2e/formats.mjs"

echo
note "Installer files:"
for f in dist/installer/ClinicSafeAI-*; do
  [ -f "$f" ] && note "  $f  $(du -h "$f" | cut -f1)  sha256 $(shasum -a 256 "$f" | cut -d' ' -f1)"
done
if [ $FAILED -eq 0 ]; then note "RESULT: every step passed."; else note "RESULT: some checks failed; see the FAIL lines above."; fi
note "Summary: $SUMMARY"
exit $FAILED
