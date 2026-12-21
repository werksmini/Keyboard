# Studio: an ambient workspace

**Studio** is the third app in this repo, and the grown-up one: a touchscreen keyboard playing synths and sample libraries, run through a chain of pedals and into a 4-layer looper. It's dark and quiet, with no kids' features.

![Studio](studio.png)

```bash
./run-studio.sh                  # on the Pi (re-run ./install.sh to add it to the menu)
python3 -m studio --windowed     # on a laptop
```

## The signal path

```
 keyboard ──► source ──► filter → cloud → tape → reverb ──► live ──┬─────────────► out ──► WAV
 (hold)       (knobs)    (any order: drag a pedal by its header)    └──► looper ──┘
```

- **Source:** tap its name to choose **Pad** (two detuned saws spread left and right, slow to swell), **Glass** (soft, long FM), any of the piano's synths, or a sample library. Its knobs sit under the name. The line at the bottom is the live output.
- **Hold:** latches notes. Tap a key to start it and tap it again to stop it, so you can build drones and chords that keep going while you work the pedals. Turning hold off releases everything.
- **Pedals:** each has an on/off footswitch (top right), knobs, and switches. Drag a pedal's header to change the order. *Cloud before reverb* smears the dry sound; *reverb before cloud* turns the reverb tail itself into grains.

| Pedal | Knobs | Switches | What it is |
|---|---|---|---|
| Filter | cutoff · resonance · drift · drift speed | | resonant low-pass that slowly sweeps itself |
| Cloud | grain size · density · scatter · mix | listen/freeze · pitch (0, +oct, −oct, ±oct) | granular: replays tiny overlapping slices of the last 8 seconds, scattered in time and across the stereo field. **Freeze** stops listening and keeps playing what it has, like the micro-looper in Chase Bliss MOOD |
| Tape delay | time · repeats · wobble · mix | mono/ping-pong | echoes that get darker each time, with tape wow |
| Reverb | decay (up to 30 s) · tone · mix | flow/freeze | 8-line feedback delay network; **freeze** holds the tail forever |

- **Loops:** four layers.
  1. Tap ● on any layer and play, then tap again. That length becomes the loop.
  2. Tap ● on another layer to add to the loop as it goes round, and tap again to stop. Tap ● on a layer that already has sound to keep adding to it.
  3. Each layer has **mute**, **reverse**, **½ speed** (an octave lower and twice as long), a **level** knob, and **clear** (tap twice).

  What you play is recorded after the pedals; the loops themselves are never re-recorded, so layers don't pile up copies of each other.
- **Record:** writes everything you hear to `~/Music/Studio/studio-<date>-<time>.wav`.
- **Knobs:** drag up or right, and double-tap to reset. Everything (source, knobs, pedals, order, loop settings) is saved to `~/.config/keyboard/studio.json`.
- **Quit:** ✕ twice, or Esc.

## How it works

```
studio/
  sources.py   Pad, Glass, + the piano's synths and sample libraries; stereo voices
  fx.py        the pedals (Filter, Cloud, Tape, Reverb) and the Chain that orders them
  looper.py    the 4-layer looper and the WAV recorder
  engine.py    voices → chain → looper → out, in its own audio process
  app.py       the touchscreen UI;  look.py  colours and type (Inter)
```

- **Block processing.** Every pedal handles a whole block of samples at once with NumPy and SciPy. Delays and reverbs can do that, feedback included, because every delay line is longer than a block: they only ever read audio from earlier blocks.
- **The same safety habits as the other apps.** Sound runs in its own process. If the callback ever hits an error, it plays silence for that block and carries on instead of stopping. Slow work, like writing the WAV file, happens outside the callback.
- **Cost:** on a desktop, all four pedals take about 0.7 ms per 21 ms block, and each synth note about 0.1 ms. The **cpu** figure in the top bar shows the real load on your Pi.

## Next

- Steps as a source: its patterns playing Studio's instruments, with the loop length locked to the beat
- More pedals: tremolo / auto-pan, chorus, bit-crush, a "shimmer" reverb (pitch-shifted feedback)
- Per-layer pedal sends, and printing the loops back through the pedals
- Scenes: save and recall a whole setup
