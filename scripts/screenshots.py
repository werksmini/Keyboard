"""Render the app headlessly to PNGs (used for the README and to check layout).

    python3 scripts/screenshots.py docs/
"""
import os
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("KEYBOARD_SETTINGS", "/tmp/keyboard-screenshots/settings.json")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pygame  # noqa: E402

from piano.app import App  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "docs"
os.makedirs(out, exist_ok=True)
app = App(engine="null", fullscreen=False, headless=True)


def tick(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.update(1 / 60)
        app.engine.scope(2048)
        time.sleep(1 / 120)


def shot(name):
    app.draw()
    pygame.image.save(app.screen, f"{out}/{name}.png")


for theme in ("bauhaus", "night", "synth"):
    app.apply_setting("theme", theme)
    sfx = "" if theme == "bauhaus" else f"-{theme}"
    app.set_mode("play")
    app.press(60); app.press(64); app.press(67)
    tick(0.25)
    shot(f"play{sfx}")
    for m in (60, 64, 67):
        app.release(m)
    app.do(("mode", "learn")); app.do(("song", 2))
    for m in (60, 60, 67, 67):
        app.press(m); app.release(m)
    tick(0.2)
    shot(f"learn{sfx}")
    app.do(("mode", "echo")); app.do(("echo_go", 0))
    tick(2.4)
    shot(f"echo{sfx}")          # the taught notes still glowing as they fade
    app.press(app.echo_phrase[0]); tick(0.05); app.release(app.echo_phrase[0])
app.apply_setting("theme", "bauhaus")
app.set_mode("play")
for tab in ("look", "sound", "knobs", "samples", "about"):
    app.panel.show(tab)
    shot(f"settings-{tab}")
app.panel.open = False

# octave sweep, half way
app.headless = False
app.do(("oct", 1)); app.slide["t0"] = app.now - 0.12
shot("octave-sweep")
app.slide = None
app.headless = True
print("saved to", out)
