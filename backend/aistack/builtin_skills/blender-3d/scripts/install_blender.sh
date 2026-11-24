#!/usr/bin/env bash
# Install Blender (official portable build) into ~/.local if it isn't on PATH already.
# usage: install_blender.sh [version]   e.g. 5.3  (default: newest release)
set -euo pipefail
if command -v blender >/dev/null 2>&1; then echo "blender already available: $(command -v blender)"; blender --version | head -1; exit 0; fi
if [ -x "$HOME/.local/bin/blender" ]; then echo "blender already installed: $HOME/.local/bin/blender"; "$HOME/.local/bin/blender" --version | head -1; exit 0; fi
BASE=https://download.blender.org/release
SERIES="${1:-}"
if [ -z "$SERIES" ]; then
  SERIES=$(curl -fsSL "$BASE/" | grep -oE 'Blender[0-9]+\.[0-9]+' | sed 's/Blender//' | sort -uV | tail -1)
fi
FILE=$(curl -fsSL "$BASE/Blender$SERIES/" | grep -oE "blender-$SERIES\.[0-9]+-linux-x64\.tar\.xz" | sort -uV | tail -1)
[ -n "$FILE" ] || { echo "no Linux build found for Blender $SERIES"; exit 1; }
mkdir -p "$HOME/.local/opt" "$HOME/.local/bin"
echo "Downloading $FILE (~400 MB)…"
PART="$HOME/.local/opt/$FILE.part"
MIRRORS="$BASE https://mirrors.ocf.berkeley.edu/blender/release https://ftp.nluug.nl/pub/graphics/blender/release https://mirror.clarkson.edu/blender/release"
ok=""
for round in 1 2 3; do
  for m in $MIRRORS; do
    # -C - resumes a partial download; a stalled mirror (<50 KB/s for 60 s) is abandoned for the next one
    if curl -fL -C - --retry 2 --speed-limit 50000 --speed-time 60 -sS -o "$PART" "$m/Blender$SERIES/$FILE"; then ok=1; break 2; fi
    echo "  $m failed or stalled; trying the next mirror (download resumes)"
  done
done
[ -n "$ok" ] || { echo "download failed on every mirror; run this again to resume"; exit 1; }
tar -xJf "$PART" -C "$HOME/.local/opt"
rm -f "$PART"
ln -sf "$HOME/.local/opt/${FILE%.tar.xz}/blender" "$HOME/.local/bin/blender"
"$HOME/.local/bin/blender" --version | head -1
echo "Installed to $HOME/.local/bin/blender"
