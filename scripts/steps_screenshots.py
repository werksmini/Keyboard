"""Render the Steps app headlessly:  python3 scripts/steps_screenshots.py docs/"""
import os
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("KEYBOARD_SETTINGS", "/tmp/keyboard-screenshots/settings.json")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pygame  # noqa: E402

import steps.app as A  # noqa: E402

A.SAVE_PATH = A.Path("/tmp/keyboard-screenshots/steps-pattern.txt")
out = sys.argv[1] if len(sys.argv) > 1 else "docs"
app = A.StepsApp(engine="silent", fullscreen=False, headless=True)
app.load_preset(app.presets[5][1])      # robot melody
app.do(("play", None))
end = time.perf_counter() + 1.32
while time.perf_counter() < end:
    app.update()
    time.sleep(0.005)
app.draw()
pygame.image.save(app.screen, f"{out}/steps.png")
app.do(("play", None)); app.update()
app.menu = True; app.draw()
pygame.image.save(app.screen, f"{out}/steps-beats-menu.png")
print("saved")
