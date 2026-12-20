"""Run with:  python3 -m piano   (add --help for options)"""

import argparse
import os


def main():
    p = argparse.ArgumentParser(prog="piano", description="A kids' piano for Raspberry Pi")
    p.add_argument("--engine", choices=["auto", "live", "sampled", "null"], default="auto",
                   help="live = real-time synthesis, sampled = pre-rendered notes (default: try live)")
    p.add_argument("--windowed", action="store_true", help="run in a window instead of fullscreen")
    p.add_argument("--instrument", default="piano")
    args = p.parse_args()
    os.environ.setdefault("SDL_MOUSE_TOUCH_EVENTS", "0")
    from .app import App
    App(engine=args.engine, fullscreen=not args.windowed, instrument=args.instrument).run()


if __name__ == "__main__":
    main()
