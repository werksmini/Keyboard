# keyboard

A kids' learning piano for the **Raspberry Pi 4** and the **Waveshare 10.4" QLED touch display** (1600×720, 10-point touch). The style is Bauhaus for kids: flat primary colours, simple geometric shapes, and one geometric typeface. Every sound is synthesized live on the Pi; there are no audio samples to download.

![Play mode](docs/play.png)

## What it does

| Mode | For | How it works |
|---|---|---|
| **play** | Free play | Two octaves of big keys. Each note has its own colour and shape (C = red circle, D = orange square, E = yellow triangle…), so kids who can't read yet can still match notes. The top panel shows the live waveform and the note's frequency. |
| **learn** | Following a song | Pick a song. The next key glows and an arrow bounces above it. Tap ▶ to hear the song first. Includes Hot Cross Buns, Mary's Lamb, Twinkle, Ode to Joy, Frère Jacques and Row Your Boat. |
| **echo** | Ear training | The piano plays a short tune and the child copies it. A correct answer adds one note. Two misses in a row starts over. Tunes use only the pentatonic notes C D E G A, so every phrase sounds nice. Three playback speeds. |

![Learn mode](docs/learn.png)
![Echo mode](docs/echo.png)

There are six instruments, and each one uses a different synthesis technique:

| Icon | Instrument | Technique |
|---|---|---|
| 🔴 | Piano | Wavetable, crossfading from a bright table to a mellow one as the note decays |
| 🔵 | Organ | Additive: drawbar-style sine harmonics 1, 2, 3, 4, 6 and 8 |
| 🟡 | Bell | 2-operator FM with ratio 3.5 and a decaying modulation index (DX7 style) |
| ⚫ | Robot | Band-limited square wave (odd harmonics only) |
| 🟢 | Flute | Soft wavetable with delayed vibrato |
| 🟠 | Pluck | Karplus-Strong plucked string (a physical model) |

See [docs/SYNTHESIS.md](docs/SYNTHESIS.md) for how each technique works and what the Pi can handle.

## Hardware

- Raspberry Pi 4 (any RAM size; the sampled engine uses about 120 MB)
- Waveshare 10.4" QLED capacitive touch display: HDMI for video, **USB-C for touch**
- Sound, one of:
  - **HDMI audio → the display's 3.5 mm jack** (simplest, clean, recommended)
  - a USB audio dongle or an I²S DAC HAT (e.g. HiFiBerry DAC+ Light)
  - the Pi's own headphone jack (works, but it's PWM and a bit hissy)

## Install

On Raspberry Pi OS (desktop):

```bash
git clone https://github.com/werksmini/Keyboard.git
cd Keyboard
./install.sh          # apt packages, venv, and autostart at login
./run.sh              # start it now
```

Choose the audio output from the speaker icon in the taskbar (right-click it), or with `sudo raspi-config` → System Options → Audio.

**Make it kiosk-like:** turn off screen blanking (`sudo raspi-config` → Display Options → Screen Blanking → No), and set the system volume to a level that's safe for small ears. The app's own output stays below full scale, but the system volume sets the actual loudness.

## Controls

| Action | How |
|---|---|
| Play notes | Touch the keys, with up to 10 fingers at once |
| Swipe | Drag a finger across the keys (a glissando). Every key it crosses plays, even on a fast swipe |
| Hide / show the top bar | Tap the small tab at the top centre (or press **Tab**). Hiding it makes the keys taller and keeps little hands away from the settings |
| Echo speed | In **echo**, the ▶ / ▶▶ / ▶▶▶ buttons set how fast the tune is played |
| Change label | Tap the logo: letters → do re mi → shapes only |
| Change octave | − / + (C3, C4 or C5) |
| Quit (grown-ups) | Hold the logo for 3 seconds (show the top bar first), or press **Esc** |
| Debug overlay | **F3** shows fps, audio CPU load and buffer underruns |
| Computer keyboard | `a w s e d f t g y h u j k` play like a piano; `z` / `x` change octave |

Command line options:

```
./run.sh --engine live      # real-time synthesis (default when sounddevice works)
./run.sh --audio-debug      # print blocks / xruns / load every 2 s
./run.sh --engine sampled   # pre-render every note once, then play samples (most robust)
./run.sh --windowed         # run in a window on a desktop for development
./run.sh --instrument bell
```

## Code tour

```
piano/
  synth.py     oscillators, envelopes, the Voice class: all the DSP, about 300 readable lines
  engines.py   LiveEngine (synth in its own process + PortAudio callback), SampledEngine (pygame.mixer), NullEngine
  app.py       layout, multi-touch input, play / learn / echo modes, drawing
  theme.py     colours, note shapes, rounded shapes, instrument icons, fonts
  songs.py     songs in a one-line text format: "E4 D4 C4:2 ..."
  assets/fonts Jost (SIL Open Font License)
scripts/screenshots.py   renders the UI headlessly into docs/
tests/                   tuning, levels, timing: python3 -m pytest -q
```

It also runs on a Mac or Linux PC: `pip install -r requirements.txt && python3 -m piano --windowed`.

## Ideas for next steps

- **Real piano sound:** add a FluidSynth engine that plays a SoundFont (for example the Salamander Grand Piano)
- **Hardware keys:** read a USB MIDI keyboard with `mido` and send its notes to `App.press()` / `App.release()`
- **Record and loop:** let kids record a phrase and play along with it
- **Port the DSP to C** and call it from Python, to compare speed and learn how real synths are built
- **Visualizer link-up:** send the scope buffer over the network to an LED visualizer

## Troubleshooting

- **No sound:** run `./run.sh --windowed` from a terminal and read the `[audio]` lines. Then try `--engine sampled`. Check the output device in the taskbar.
- **Crackles or silence in live mode:** run `./run.sh --audio-debug` and tap some keys. About 94 blocks every 2 seconds with a steady xrun count is healthy. If xruns keep rising, try `--blocksize 2048`, or switch to `--engine sampled`. The defaults (1024 samples, `--latency high`) were tuned on a Pi 4 with PipeWire. Smaller buffers starved the audio and played silence. To trade safety for less delay, try `--blocksize 512 --latency high`.
- **Touch doesn't work:** the touch signal goes over the display's **USB-C** cable, so check that it's plugged into one of the Pi's USB ports.
- **Doesn't start at login:** check `~/.config/autostart/keyboard.desktop`. If your session ignores XDG autostart, add the `run.sh` path to `~/.config/labwc/autostart`.
