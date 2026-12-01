#!/bin/bash
# ClinicSafeAI: get the latest main from GitHub, build the screen and open the app window.
# Local edits are saved to _local_build/ and set aside first, as RUN-APP.cmd does on Windows.
# git can update this file while it runs: the braces make bash read all of it first.
{
set -uo pipefail
cd "$(dirname "$0")/../../.."
for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)" && break; done   # Finder starts scripts without the shell profile
[ -x .venv/bin/python ] || { echo "This Mac is not set up yet. Run setup.command in this folder first."; read -r -p "Press Return to close."; exit 1; }
mkdir -p _local_build
echo "Getting the latest fixes..."
git fetch origin "+refs/heads/main:refs/remotes/origin/main"
if ! git diff --quiet; then
  echo "Local edits found. Saving a copy in _local_build and setting them aside..."
  git diff > "_local_build/local-edits-set-aside-$RANDOM.patch"
  git stash push -m "set aside by run-app.command"
fi
git checkout -B main origin/main || { echo "Could not update this folder. Send Claude a screenshot of this window."; read -r -p "Press Return to close."; exit 1; }
git log -1 --oneline
echo "Building the screen..."
(cd app/ui && { [ -d node_modules ] || npm ci; } && npm run build) || { echo "The screen did not build. Send Claude a screenshot of this window."; read -r -p "Press Return to close."; exit 1; }
echo "Opening ClinicSafeAI. The first start takes about a minute while the checks load."
.venv/bin/python -m app.launcher
echo "ClinicSafeAI closed with code $?."
read -r -p "Press Return to close."
exit
}
