#!/usr/bin/env bash
# Puts the small English Vosk model into app assets (not committed). Run once before building.
set -euo pipefail
cd "$(dirname "$0")"
dest=app/src/main/assets/model-en-us
[ -f "$dest/uuid" ] && { echo "model already present"; exit 0; }
tmp="$(mktemp -d)"
curl -fL --progress-bar -o "$tmp/m.zip" https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip
unzip -q "$tmp/m.zip" -d "$tmp"
mkdir -p "$(dirname "$dest")" && rm -rf "$dest" && mv "$tmp"/vosk-model-* "$dest"
echo "vosk-model-small-en-us-0.15" > "$dest/uuid"   # StorageService re-unpacks when this changes
rm -rf "$tmp"
echo "model ready in $dest"
