#!/usr/bin/env bash
# Scaffold a HyperFrames project with a pinned local CLI: new_project.sh <dir>
set -euo pipefail
DIR="${1:?usage: new_project.sh <dir>}"
VERSION="0.9.70"
export HYPERFRAMES_NO_TELEMETRY=1 DO_NOT_TRACK=1 HYPERFRAMES_NO_UPDATE_CHECK=1
if [ -e "$DIR/index.html" ]; then echo "$DIR already has an index.html; not overwriting"; exit 1; fi
mkdir -p "$(dirname "$DIR")"
npx -y "hyperframes@$VERSION" init "$DIR" --skip-skills < /dev/null
cd "$DIR"
[ -f package.json ] || npm init -y >/dev/null
npm install --no-audit --no-fund --save-dev "hyperframes@$VERSION" >/dev/null
mkdir -p assets out
echo
echo "HyperFrames project ready in $DIR (CLI $VERSION installed locally)."
echo "Reference docs: $DIR/node_modules/hyperframes/dist/skills/hyperframes/references/"
ls node_modules/hyperframes/dist/skills/hyperframes/references/ 2>/dev/null | sed 's/^/  /'
echo "Next: edit index.html, then: npx hyperframes check --json && npx hyperframes snapshot"
