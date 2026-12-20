#!/usr/bin/env bash
# Install Keyboard on Raspberry Pi OS (desktop). Run from the repo folder:
#   ./install.sh            install + start automatically at login
#   ./install.sh --no-autostart
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"

echo "==> System packages"
sudo apt-get update
sudo apt-get install -y python3-pygame python3-numpy python3-venv libportaudio2

echo "==> Python environment (uses the system pygame/numpy, adds sounddevice)"
python3 -m venv --system-site-packages "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade sounddevice

chmod +x "$APP_DIR/run.sh"

if [[ "${1:-}" != "--no-autostart" ]]; then
  echo "==> Autostart at login"
  mkdir -p "$HOME/.config/autostart"
  cat > "$HOME/.config/autostart/keyboard.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Keyboard
Comment=Kids' piano
Exec=$APP_DIR/run.sh
X-GNOME-Autostart-enabled=true
DESKTOP
fi

echo
echo "Done. Start it now with:  $APP_DIR/run.sh"
echo "Quit: hold the logo for 3 seconds (or press Esc on a keyboard)."
