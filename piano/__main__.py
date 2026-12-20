"""Run with:  python3 -m piano   (add --help for options)"""

import argparse
import os


def main():
    p = argparse.ArgumentParser(prog="piano", description="A kids' piano for Raspberry Pi")
    p.add_argument("--engine", choices=["auto", "live", "sampled", "null"], default="auto",
                   help="live = real-time synthesis, sampled = pre-rendered notes (default: try live)")
    p.add_argument("--windowed", action="store_true", help="run in a window instead of fullscreen")
    p.add_argument("--instrument", default=None, help="start with this instrument")
    p.add_argument("--device", help="audio output: a number or part of a name from --list-devices")
    p.add_argument("--blocksize", type=int, help="samples per audio block (default 1024)")
    p.add_argument("--latency", help="'low', 'high' (default), or seconds such as 0.05")
    p.add_argument("--list-devices", action="store_true", help="list audio outputs and exit")
    p.add_argument("--audio-debug", action="store_true", help="print audio stats every 2 seconds")
    args = p.parse_args()
    if args.list_devices:
        import sounddevice as sd
        print(sd.query_devices())
        print("default:", sd.default.device)
        return
    latency = args.latency
    if latency and latency not in ("low", "high"):
        latency = float(latency)
    device = int(args.device) if args.device and args.device.isdigit() else args.device
    os.environ.setdefault("SDL_MOUSE_TOUCH_EVENTS", "0")
    from .app import App
    App(engine=args.engine, fullscreen=not args.windowed, instrument=args.instrument,
        audio=dict(device=device, blocksize=args.blocksize, latency=latency),
        audio_debug=args.audio_debug).run()


if __name__ == "__main__":
    main()
