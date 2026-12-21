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

echo "==> Menu entries (Menu > Sound & Video)"
mkdir -p "$HOME/.local/share/applications"
for app in keyboard steps; do
  if [[ $app == keyboard ]]; then name="Keyboard"; cmd="$APP_DIR/run.sh"; comment="Kids' piano";
  else name="Steps"; cmd="$APP_DIR/run-steps.sh"; comment="Step sequencer"; fi
  cat > "$HOME/.local/share/applications/$app.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec=$cmd
Terminal=false
Categories=AudioVideo;Audio;Education;
DESKTOP
done
chmod +x "$APP_DIR/run-steps.sh"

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
echo "Done. Start the piano with:      $APP_DIR/run.sh"
echo "Start the sequencer with:        $APP_DIR/run-steps.sh"
echo "Quit: hold the logo for 3 seconds (or press Esc on a keyboard)."
