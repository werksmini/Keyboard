"""Render Studio headlessly:  python3 scripts/studio_screenshots.py docs/"""
import os
import sys
import time

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pygame  # noqa: E402

import studio.app as A  # noqa: E402

A.STATE_PATH = A.Path("/tmp/keyboard-screenshots/studio.json")
out = sys.argv[1] if len(sys.argv) > 1 else "docs"
app = A.StudioApp(engine="silent", fullscreen=False, headless=True)


def run(seconds):
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.engine.poll()
        time.sleep(0.004)


tap = lambda p: (app.pointer_down("f", p), app.pointer_up("f", p))
# turn every pedal on, latch a chord with hold, record two loop layers
for slot, key in enumerate(app.state["order"]):
    if not app.state["pedals"][key]["on"]:
        app.set_pedal(key, on=True)
app.set_pedal("cloud", chips={"pitch": 1})
app.state["hold"] = True
for m in (48, 55, 64):
    tap(next(r.center for mm, r, b, h in app.keys() if mm == m))
rec0 = app.layer_parts(0)[0].center
tap(rec0); run(1.6); tap(rec0)
rec1 = app.layer_parts(1)[0].center
tap(rec1); run(0.5)
app.state["layers"][2]["reverse"] = True
app.draw()
pygame.image.save(app.screen, f"{out}/studio.png")
app.menu = True; app.draw()
pygame.image.save(app.screen, f"{out}/studio-sources.png")
print("saved")
