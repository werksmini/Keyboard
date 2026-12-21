# Steps: a step sequencer to learn on

**Steps** is the second app in this repo: a 16-step drum machine and synth for the Pi's touchscreen, in the spirit of a Teenage Engineering Pocket Operator but much simpler. It comes with **sequencer school**, a browser companion that teaches the ideas one at a time.

![Steps on the Pi](steps.png)

## Run it

```bash
./run-steps.sh               # on the Pi (install.sh also adds it to the menu)
python3 -m steps --windowed  # on a laptop, for development
```

| Do this | How |
|---|---|
| Light a drum box | Tap it (tap again to clear). Drag along a row to light many |
| Paint a note | Pick a note at the bottom (C D E G A C'), then tap bass or lead boxes. Tap a box with the same note to clear it |
| Play / stop | ▶ (or the space bar) |
| Tempo | − / + by 1; hold to keep going (after a moment it jumps in 5s). 60–180 BPM |
| Swing | straight → swing → swing lots |
| Mute a track | Tap its name. The notes stay in the pattern but don't play |
| Change a synth sound | Tap the small sound name under bass or lead |
| Load a beat | **starter beats** ▾ (or *clear everything*) |
| Quit | ✕ twice, or Esc |

Your pattern saves itself to `~/.config/keyboard/steps-pattern.txt` and comes back next time.

## Sequencer school (the browser companion)

Open `companion/index.html` in any browser. It's a single file with no install, and it works offline apart from the font.

![Sequencer school](companion.png)

| # | Lesson | You learn | Goal it checks |
|---|---|---|---|
| 1 | A loop of boxes | steps, playhead, loop | light 3 boxes and play |
| 2 | Tempo | BPM, beats per second | play under 80 and over 140 BPM |
| 3 | 16 steps make one bar | beats, bars, "1 e & a" counting | four on the floor |
| 4 | The backbeat | snare on 2 and 4 | exactly that |
| 5 | Hi-hats | 8th notes, offbeats | hats on every other step |
| 6 | Notes: the bass line | pitch, the pentatonic scale | 4+ notes, 2+ different |
| 7 | A melody on top | question and answer, "coming home" | 6+ notes, 3+ different |
| 8 | Groove | swing, mutes as arrangement | swing > 15% while playing, mute and unmute |
| 9 | Under the hood | how drums are synthesized, how the clock stays steady | play all 4 drums in the lab |
| 10 | Free play | everything, plus moving beats to the Pi | none |

Progress is remembered in the browser. The starter beats are copied from `steps/patterns/`; after adding a pattern there, run `python3 scripts/sync_companion.py`.

## One format for both: pattern text

```
# Rock
bpm 100
swing 0
kick   x.......x.x.....
snare  ....x.......x...
hat    x.x.x.x.x.x.x.x.
clap   ................
bass   C2 . . . . . . . C2 . C2 . . . G2 .
lead   . . . . . . . . . . . . . . . .
sound  lead bell
mute   clap
```

`x` is a hit, a note name (`C2`, `F#4`, `Bb3`) is a note, and `.` is silence. In the companion, **copy as text** or **download .txt**, then put the file in `~/Keyboard/steps/patterns/` on the Pi. It will appear under **starter beats**. You can also write beats by hand.

## How it works

```
steps/
  pattern.py   the pattern (6 tracks × 16 steps) and the text format. No dependencies
  drums.py     kick / snare / hat / clap synthesized from scratch (808-style recipes)
  audio.py     the clock + mixer (Sequencer) and the audio process that runs it
  app.py       the touchscreen UI
  patterns/    starter beats (.txt)
companion/index.html   sequencer school: the same ideas in Web Audio
```

**The clock lives in the sound card, not the screen.** The screen loop wobbles by milliseconds, so it can't keep time. The sequencer runs inside the audio callback and counts samples: one step = `48000 × 60 ÷ BPM ÷ 4` samples (6000 at 120 BPM). When a step falls inside a block of audio, its sounds start at that exact sample. `tests/test_steps.py` checks that every step lands within one sample of where the maths says, for any block size, with and without swing.

**It runs in its own process,** like the piano's synth, so drawing the screen can never delay the sound.

**The playhead shows what you hear.** Each step is stamped with the moment it will leave the speaker (the time now plus the sound card's output latency), and the screen lights it up at that moment.

**The browser does the same thing another way.** Web pages can't run code inside the sound card, so the companion uses the "look-ahead" pattern: every 25 ms it books every step due in the next 120 ms on the audio clock. Lesson 9 explains both.

## Room to grow

The code is laid out so each of these is a contained change:

- **Pattern banks and chaining** (A B C D, play A A B A). Add a `patterns` list to the app and a `chain` to the `Sequencer`; switch patterns at the end of a bar.
- **Per-step details**: velocity (loud/soft), probability (plays 50% of the time), ratchets (2–4 quick repeats). Make each step a small dict instead of `1` or a note, and teach the text format a suffix (`x!` loud, `x?` sometimes).
- **Pattern length** other than 16 (odd lengths make polyrhythms). `LENGTH` is already one constant; give each track its own length.
- **Sound design knobs**: `drums.render(kind, tune, decay)` already takes tune and decay; add sliders.
- **More tracks or samples**: a track kind that plays a recording, using `piano/samples.py`.
- **Live recording**: play the piano keys while the sequencer runs and write notes into the current step.
- **MIDI clock and USB MIDI** to sync with other gear (`mido`), so the Pi can drive a real synth or follow a DAW.
- **Lessons on the Pi**: the companion's goal checks are small functions over the pattern, and could run inside the Pi app too.
