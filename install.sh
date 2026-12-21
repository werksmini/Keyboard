#!/usr/bin/env bash
# Install Keyboard on Raspberry Pi OS (desktop). Run from the repo folder:
#   ./install.sh                 install + start Keyboard automatically at login
#   ./install.sh --no-autostart  install, and turn start-at-login off
#   ./install.sh --desktop       also put Keyboard, Steps and Studio icons on the desktop
set -euo pipefail
APP_DIR="$(cd "$(dirname "$0")" && pwd)"
AUTOSTART_ON=1; DESKTOP_ICONS=0
for arg in "$@"; do
  case $arg in
    --no-autostart) AUTOSTART_ON=0 ;;      # also removes an existing start-at-login entry
    --desktop) DESKTOP_ICONS=1 ;;          # put Keyboard, Steps and Studio icons on the desktop
    *) echo "unknown option: $arg"; exit 1 ;;
  esac
done

echo "==> System packages"
sudo apt-get update
sudo apt-get install -y python3-pygame python3-numpy python3-scipy python3-venv libportaudio2

echo "==> Python environment (uses the system pygame/numpy, adds sounddevice)"
python3 -m venv --system-site-packages "$APP_DIR/.venv"
"$APP_DIR/.venv/bin/pip" install --upgrade sounddevice

chmod +x "$APP_DIR/run.sh"

echo "==> Menu entries (Menu > Sound & Video)"
mkdir -p "$HOME/.local/share/applications"
for app in keyboard steps studio; do
  case $app in
    keyboard) name="Keyboard"; cmd="$APP_DIR/run.sh"; comment="Kids' piano" ;;
    steps)    name="Steps";    cmd="$APP_DIR/run-steps.sh"; comment="Step sequencer" ;;
    studio)   name="Studio";   cmd="$APP_DIR/run-studio.sh"; comment="Ambient studio" ;;
  esac
  cat > "$HOME/.local/share/applications/$app.desktop" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$name
Comment=$comment
Exec=$cmd
Icon=$APP_DIR/assets/icons/$app.png
Terminal=false
Categories=AudioVideo;Audio;
DESKTOP
  chmod +x "$HOME/.local/share/applications/$app.desktop"
  if [[ $DESKTOP_ICONS == 1 ]]; then
    mkdir -p "$HOME/Desktop"
    cp "$HOME/.local/share/applications/$app.desktop" "$HOME/Desktop/$app.desktop"
    chmod +x "$HOME/Desktop/$app.desktop"
  fi
done
chmod +x "$APP_DIR/run-steps.sh" "$APP_DIR/run-studio.sh"

AUTOSTART="$HOME/.config/autostart/keyboard.desktop"
if [[ $AUTOSTART_ON == 1 ]]; then
  echo "==> Start Keyboard automatically at login"
  mkdir -p "$HOME/.config/autostart"
  cp "$HOME/.local/share/applications/keyboard.desktop" "$AUTOSTART"
elif [[ -f $AUTOSTART ]]; then
  echo "==> Turning off start-at-login"
  rm -f "$AUTOSTART"
fi

echo
echo "Done. Start the piano with:      $APP_DIR/run.sh"
echo "Start the sequencer with:        $APP_DIR/run-steps.sh"
echo "Start the studio with:           $APP_DIR/run-studio.sh"
echo "Quit: hold the logo for 3 seconds (or press Esc on a keyboard)."
