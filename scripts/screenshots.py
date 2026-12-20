"""Render the app headlessly to PNGs (used for the README and to check layout).

    SDL_VIDEODRIVER=dummy python3 scripts/screenshots.py docs/
"""
import os
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pygame  # noqa: E402

from piano.app import App  # noqa: E402

out = sys.argv[1] if len(sys.argv) > 1 else "docs"
os.makedirs(out, exist_ok=True)
app = App(engine="null", fullscreen=False, headless=True)


def frames(n):
    for _ in range(n):
        app.update(1 / 60)
        app.engine.scope(2048)
    app.draw()


def tick(seconds):
    import time
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        app.update(1 / 60)
        app.engine.scope(2048)
        time.sleep(1 / 120)


# PLAY: hold a chord (C E G) and capture with the scope moving
app.press(60); app.press(64); app.press(67)
tick(0.25)
app.draw(); pygame.image.save(app.screen, f"{out}/play.png")
for m in (60, 64, 67):
    app.release(m)

# PLAY with the bell
app.do(("inst", "bell")); app.press(72); tick(0.12); app.draw()
pygame.image.save(app.screen, f"{out}/play-bell.png"); app.release(72)
app.do(("inst", "piano"))

# LEARN: Twinkle, a few notes in
app.do(("mode", "learn")); app.do(("song", 2))
for m in (60, 60, 67, 67):
    app.press(m); app.release(m)
tick(0.2); app.draw(); pygame.image.save(app.screen, f"{out}/learn.png")

# ECHO: mid-turn
app.do(("mode", "echo")); app.do(("echo_go", 0))
tick(2.4)
app.press(app.echo_phrase[0]); tick(0.05); app.draw()
pygame.image.save(app.screen, f"{out}/echo.png")
app.release(app.echo_phrase[0])
print("saved to", out)

# ECHO speed control + header hidden
app.do(("echo_speed", 2)); app.toggle_header(); app.draw()
pygame.image.save(app.screen, f"{out}/echo-hidden-header.png")
app.do(("mode", "play")) if False else None
app.toggle_header(); app.set_mode("play"); app.toggle_header()
app.press(64); tick(0.2); app.draw(); pygame.image.save(app.screen, f"{out}/play-hidden-header.png")
app.release(64); app.toggle_header()
