# Audio synthesis on a Raspberry Pi 4

These notes explain how this project makes sound, and what a Pi 4 is (and isn't) good at.

## 1. The basic idea: numbers in, voltage out

Digital audio is a list of numbers. At **48,000 samples per second**, each number gives the speaker cone's position for 1/48000 of a second. Synthesis means calculating those numbers instead of recording them.

Two limits follow from this:

- **Nyquist:** the highest frequency you can represent is half the sample rate, which is 24 kHz here. If you try to make anything higher, it "folds back" as an out-of-tune whine. This is called **aliasing**, and avoiding it is half of synth design.
- **Real time:** the sound card asks for a new block of samples every few milliseconds. If you're late, you get a click. This is called an **xrun** or underrun. The other half of synth design is never being late.

## 2. The real-time loop

```
 touch → app → note_on() ─┐
                          ▼
  audio callback, every 256 samples (5.3 ms at 48 kHz):
     for each voice: oscillator × envelope → add to mix
     soft-clip mix → hand block to PortAudio → ALSA/PipeWire → HDMI → speaker
```

**Latency budget.** Each 256-frame block is 5.3 ms. (The app now defaults to 1024-frame blocks, about 21 ms each; see §6 for why.) of audio. PortAudio and PipeWire usually keep two or three blocks queued, and the touch panel adds its own USB delay. The total from finger to sound is roughly 15–30 ms. That feels instant for a kids' piano. Professional players start to notice delays above about 10 ms.

**CPU budget.** We have 5.3 ms to calculate 5.3 ms of sound. `pytest` checks that 12 voices together take well under that. On a cloud x86 core it's about 0.2 ms. A Pi 4's Cortex-A72 is several times slower but still has plenty of headroom. Press **F3** in the app to see the real number on your Pi.

**Why NumPy and blocks?** Python is too slow to loop over 48,000 samples a second per voice. NumPy does each block's maths in C, all at once: `sin(phase + arange(256) * inc)`. Rendering in blocks is how every software synth works.

**The Python catch, and the fix.** Inside one process, Python runs only one thread at a time (the GIL). The first version ran the synth in a thread next to the drawing code. The synth makes hundreds of small NumPy calls per block, and after each one it had to wait for the drawing thread to hand Python back. On a real Pi 4, playing fast pushed the callback's time from about 3 ms to over 40 ms, past its 21 ms deadline. The result was 20–50 dropouts in a few seconds. A test on a PC reproduced it: with a busy main thread, the old engine delivered only 5 of 187 blocks.

The fix is to run the synth in **its own process** (`engines.LiveEngine` → `_audio_process`). A second process has its own Python, so drawing can't block it. The app sends tiny `("on", 60, 0.85)` messages through a pipe. The audio process writes the last 4096 samples into shared memory, which the app reads to draw the oscilloscope. In the same stress test the new engine missed no blocks at all.

| | LiveEngine (own process) | SampledEngine |
|---|---|---|
| When sound is calculated | every block, live | once at startup |
| Can change while playing | yes (vibrato, filters, knobs) | no |
| Risk of dropouts | very low | very low |
| Memory | small | about 20 MB per instrument |

Two things in this app keep the callback from being starved:

- **Everything is computed ahead of time.** All wavetables and plucked-string buffers for every note are built at startup (`synth.prewarm()`, a couple of seconds on a Pi). Building them the first time a key was pressed took tens of milliseconds on a Pi and caused dropouts when kids played fast. Now `note_on` takes about a millisecond.
- **The audio process stays idle** except for the callback, and it sleeps on the pipe between messages, so the callback always gets Python straight away.

Commercial instruments go one step further and write the audio path in C/C++ (or Rust) on its own high-priority thread, with no memory allocation and no locks inside the callback. Porting `Voice.render()` to C is a great next learning step.

## 3. Ingredient one: oscillators

### Wavetable (piano, organ, robot, flute)

Store one cycle of a waveform in a 2048-sample table. To play a pitch *f*, step through the table *f* times a second, interpolating between entries. This is cheap and works for any shape.

Wavetables still have to avoid aliasing. A square wave has odd harmonics at f, 3f, 5f, 7f, … and these go on forever. On a high C (1046 Hz), harmonic 23 is already above 24 kHz. The code builds a separate table for each note, containing only the harmonics that fit below Nyquist. This is a **band-limited wavetable**. Synths like Serum and the Waldorf Wave work this way.

The piano voice crossfades between a bright table and a mellow table as the note decays. Real strings lose their high harmonics first, so this simple trick sounds surprisingly "piano-ish".

### Additive (organ)

Add sine waves at whole-number multiples of the pitch. The organ uses harmonics 1, 2, 3, 4, 6 and 8, which are the main drawbars on a Hammond organ. Because a stack of sines is itself one repeating cycle, we pre-add them into a wavetable instead of computing six sines per sample.

### FM, frequency modulation (bell)

`out = sin(2π·fc·t + I(t) · sin(2π·fm·t))`

One sine wave pushes the phase of another back and forth. With a ratio of fm/fc = 3.5, the sidebands land at inharmonic frequencies, and that sounds like metal. The modulation index *I* decays over time, so the strike is bright and the ring is pure. This was the Yamaha DX7's trick in 1983, and it's still the cheapest way to get complex tones.

### Physical modelling: Karplus-Strong (pluck)

1. Fill a delay line exactly one period long with random noise. This is the "pluck".
2. Over and over: output the oldest sample, then feed back the average of two neighbouring samples, multiplied by slightly less than 1.

The averaging is a tiny low-pass filter. On every trip around the loop, the high frequencies fade a little faster than the low ones, which is exactly how a real string behaves. Two subtleties are handled in `synth.py`:

- The averaging filter adds half a sample of delay, which makes high notes noticeably flat. We compute the exact pitch error and resample to correct it.
- The filter also slowly drains the fundamental of high notes. We compensate so they ring for about the right time.

### Sampling (your own libraries)

Instead of calculating a wave, play back a recording. A sample library is a set of recordings ("zones"), each with a **root note** it was recorded at and a range of keys it covers. To play another key, the recording is read faster or slower:

`speed = 2^((key − root) / 12) × (file rate / 48000)`

One semitone up is 2^(1/12), about 5.9% faster, and an octave up is twice as fast. Stretch a recording too far and it sounds like chipmunks or slow motion, because the body's resonances (formants) move with the pitch. That's why good libraries record every few notes. `samples.py` reads Decent Samples presets (XML that maps WAV files to key and velocity ranges), keeps one zone per key, and reads the recording with linear interpolation between samples. Recordings with loop points loop while the key is held, which works well for organs and pads.

### Subtractive (not used yet)

Start with a harmonically rich wave (saw or square) and remove harmonics with a resonant low-pass filter. This is the classic Moog/analog sound. Adding a state-variable filter to `Voice` would be a good exercise.

### Knobs: changing the recipe while you play

Each knob (`piano/mods.py`) is a number from 0 to 1 mapped onto one setting of an instrument's recipe. Times and ratios use an exponential curve, so equal turns feel like equal changes. Some knobs only change numbers the voice reads while it plays (decay, vibrato, FM index), and those are free. Others need a new waveform: **tone** tilts the harmonics in the band-limited table (turning high harmonics up or down, like a tone control), **squeeze** changes the robot's pulse width (a thin pulse brings back the even harmonics, which sounds nasal), the organ knobs are **drawbars** (harmonics 1+2, 3+4, 6+8), and the pluck knobs change the **string model** itself. Those settings snap to a few positions so each new waveform is built once and reused.

## 4. Ingredient two: envelopes (ADSR)

- **A**ttack: how fast the note rises. Piano is 3 ms; flute is 60 ms, so it "breathes in".
- **D**ecay: how fast it falls to the sustain level.
- **S**ustain: the level while the key is held. A piano is 0 (it always fades); an organ is 0.85.
- **R**elease: the fade after you let go.

These are exponential curves rather than straight lines, because our ears hear loudness on a log scale. A real piano string never stops abruptly either.

## 5. Mixing and safety

Ten fingers at once means ten voices added together, which can overflow ±1.0 and distort harshly. The mix is scaled down and then passed through `tanh()`, a **soft clipper**: quiet sounds pass unchanged and loud peaks round off gently. A voice limit of 14 with **voice stealing** (the oldest voice gives way) keeps the CPU load bounded.

## 6. Getting sound out of a Pi 4

| Output | Quality | Notes |
|---|---|---|
| 3.5 mm jack on the Pi | ok | PWM output, with audible hiss in quiet passages |
| **HDMI → Waveshare's jack** | good | digital all the way to the display; nothing extra to buy |
| USB audio adapter | good–great | $10 dongles work; often the lowest latency |
| I²S DAC HAT (HiFiBerry etc.) | great | uses GPIO pins; needs a `dtoverlay=` line in `config.txt` |

Tips for low latency on the Pi:

- Set the CPU governor to performance: `echo performance | sudo tee /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor`
- The block size defaults to 1024 with PortAudio's "high" latency, about 40 ms in total. On a real Pi 4 with PipeWire, 256 and 512 samples at "low" latency starved the audio: the sound card got roughly 25 gaps a second and played near silence. The synth itself used only about 10% of each block's time budget, so the Pi had plenty of power. The buffer was simply too small for the PipeWire path. Use `--audio-debug` to experiment.
- For really low latency on a Pi, the usual route is a USB or I²S audio device opened directly through ALSA (`--device hw:...`), skipping the PipeWire layer.
- PipeWire already gives the audio thread real-time priority.

## 7. Other synth tools that run on a Pi 4

- **FluidSynth**: plays SoundFonts (sampled instruments). Easiest route to a realistic grand piano.
- **Pure Data**: visual patching. Great for kids to see signal flow.
- **SuperCollider / Sonic Pi**: code-based music. Sonic Pi was built for teaching on the Pi.
- **Surge XT, ZynAddSubFX**: full professional synths with Linux ARM builds.
- **Bare-metal / microcontroller**: an RP2040 or ESP32 with an I²S DAC can run simple synths with under 1 ms of latency, because there's no operating system in the way.
