#!/usr/bin/env bash
# Installs hey-claude for the current user on Linux or macOS: venv + deps, small English Vosk model,
# and a `hey-claude` command. Turn it on afterwards with `hey-claude on`.
set -euo pipefail
cd "$(dirname "$0")"

MODEL_URL="https://alphacephei.com/vosk/models/vosk-model-small-en-us-0.15.zip"
case "$(uname -s)" in
  Linux)
    DATA="${XDG_DATA_HOME:-$HOME/.local/share}/hey-claude"
    CONF="${XDG_CONFIG_HOME:-$HOME/.config}/hey-claude"
    DEPS="vosk"
    NEED="python3 arecord xdotool unzip curl"
    HINT="sudo apt install alsa-utils xdotool unzip curl python3-venv"
    ;;
  Darwin)
    DATA="$HOME/Library/Application Support/hey-claude"
    CONF="$DATA"
    DEPS="vosk sounddevice pynput"
    NEED="python3 unzip curl"
    HINT="brew install python"
    ;;
  *) echo "Use install.ps1 on Windows."; exit 1 ;;
esac

for tool in $NEED; do
  command -v "$tool" >/dev/null || { echo "missing: $tool  ($HINT)"; exit 1; }
done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "Python 3.11+ required"; exit 1; }
[ "${XDG_SESSION_TYPE:-}" = "wayland" ] && echo "warning: Wayland detected; key injection uses xdotool (X11/XWayland only)."

mkdir -p "$DATA" "$CONF" "$HOME/.local/bin"
[ -x "$DATA/venv/bin/python" ] || python3 -m venv "$DATA/venv"
"$DATA/venv/bin/pip" install -q --upgrade $DEPS

if [ ! -d "$DATA/model" ]; then
  echo "downloading Vosk model (~40 MB)…"
  tmp="$(mktemp -d)"
  curl -fL --progress-bar -o "$tmp/model.zip" "$MODEL_URL"
  unzip -q "$tmp/model.zip" -d "$tmp"
  mv "$tmp"/vosk-model-* "$DATA/model"
  rm -rf "$tmp"
fi

install -m 755 heyclaude.py "$DATA/heyclaude.py"
install -m 644 heyclaude_settings.py "$DATA/heyclaude_settings.py"
[ -f "$CONF/config.toml" ] || cp config.example.toml "$CONF/config.toml"
cat > "$HOME/.local/bin/hey-claude" <<SH
#!/bin/sh
exec "$DATA/venv/bin/python" "$DATA/heyclaude.py" "\$@"
SH
chmod +x "$HOME/.local/bin/hey-claude"

if [ "$(uname -s)" = Linux ]; then
  mkdir -p "$HOME/.config/systemd/user"
  install -m 644 hey-claude.service "$HOME/.config/systemd/user/hey-claude.service"
  systemctl --user daemon-reload
  APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$APPS"
  cat > "$APPS/hey-claude-settings.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Hey Claude Settings
Comment=Wake phrase, microphone and shortcut settings
Exec="$HOME/.local/bin/hey-claude" settings
Icon=audio-input-microphone
Categories=Utility;Settings;
DESKTOP
fi

echo
echo "Installed. Next:"
echo "  1. Claude Desktop → Settings → set the Quick Entry dictation shortcut to Ctrl+Alt+Space"
echo "     (or change 'keys' in \"$CONF/config.toml\")."
if [ "$(uname -s)" = Darwin ]; then
  echo "  2. System Settings → Privacy & Security: allow Microphone and Accessibility for"
  echo "     \"$DATA/venv/bin/python\" (macOS asks on first run)."
fi
echo "  • Change settings:            hey-claude settings"
echo "  • Try it in the foreground:   hey-claude --dry-run"
echo "  • Turn it on (and at login):  hey-claude on        Turn off:  hey-claude off"
