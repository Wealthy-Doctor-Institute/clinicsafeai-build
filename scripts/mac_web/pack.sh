#!/bin/bash
# Pack the Mac local-website zip (dist/ClinicSafeAI-<version>-Mac-browser.zip) from the main
# branch: the source, the built review screen, the reference model manifest, the start file and
# the guide. No models and no Python packages: the start file gets them on the Mac (first start).
set -euo pipefail
cd "$(dirname "$0")/../.."
ROOT=$(pwd)
REF=${1:-origin/main}
VERSION=$(git show "$REF:deid/__init__.py" | sed -n 's/^__version__ = "\(.*\)"/\1/p')
WORK=$(mktemp -d)
PKG="$WORK/ClinicSafeAI"
mkdir -p "$PKG"
git archive "$REF" | tar -x -C "$PKG"
(cd "$PKG/app/ui" && ln -s "$ROOT/app/ui/node_modules" node_modules && npm run build >/dev/null && rm node_modules)
python3 - "$ROOT/models/MANIFEST.json" "$PKG/models-reference.json" <<'PY'
import json, sys
entries = json.load(open(sys.argv[1]))
json.dump([{k: e[k] for k in ("repo", "revision", "files")} for e in entries], open(sys.argv[2], "w"), indent=2)
PY
cp "scripts/mac_web/Start ClinicSafeAI.command" "$PKG/"
cp scripts/mac_web/HOW-TO-START.txt "$PKG/"
chmod +x "$PKG/Start ClinicSafeAI.command"
mkdir -p dist
OUT="$ROOT/dist/ClinicSafeAI-$VERSION-Mac-browser.zip"
rm -f "$OUT"
(cd "$WORK" && zip -qry "$OUT" ClinicSafeAI)
rm -rf "$WORK"
echo "$OUT"
