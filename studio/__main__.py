"""Run with:  python3 -m studio   (add --help for options)"""

import argparse


def main():
    p = argparse.ArgumentParser(prog="studio", description="Ambient studio for the Raspberry Pi")
    p.add_argument("--engine", choices=["auto", "live", "silent"], default="auto")
    p.add_argument("--windowed", action="store_true", help="run in a window instead of fullscreen")
    p.add_argument("--device", help="audio output device (number or name)")
    p.add_argument("--blocksize", type=int, help="samples per audio block (default 1024)")
    args = p.parse_args()
    device = int(args.device) if args.device and args.device.isdigit() else args.device
    from .app import StudioApp
    StudioApp(engine=args.engine, fullscreen=not args.windowed,
              audio=dict(device=device, blocksize=args.blocksize)).run()


if __name__ == "__main__":
    main()
