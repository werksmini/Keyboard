"""
Tiny polyphonic synthesizer written with NumPy.

Everything here is deliberately readable: each instrument is a recipe made
from three ingredients you'll find in almost every synth ever built:

  1. an OSCILLATOR  - something that makes a repeating wave (the pitch)
  2. an ENVELOPE    - how loud the note is over time (ADSR)
  3. a bit of COLOR - how the tone (harmonics) changes while the note plays

Three oscillator styles are used, each a classic synthesis technique:

  * wavetable  - one cycle of a wave stored in a table, read back at any speed.
                 Tables are built per-note with only the harmonics that fit
                 below the Nyquist limit, so high notes don't alias.
  * FM         - one sine wave wiggles the phase of another (Yamaha DX7 style).
                 Great for bells.
  * Karplus-Strong - a burst of noise fed through a short delay line with a
                 gentle low-pass filter. Sounds like a plucked string.

The same Voice class is used two ways:
  - live:   rendered block-by-block inside the audio callback (engines.LiveEngine)
  - offline: rendered once into a sample, then played back (engines.SampledEngine)
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import lru_cache

import numpy as np

SR = 48000
TABLE_SIZE = 2048


def midi_to_freq(m: float) -> float:
    """MIDI note number -> Hz. A4 (MIDI 69) = 440 Hz, 12 notes per doubling."""
    return 440.0 * 2.0 ** ((m - 69) / 12.0)


# ---------------------------------------------------------------- wavetables

def _harmonics(shape: str, k: np.ndarray, param=None) -> np.ndarray:
    """Amplitude of harmonic k (1 = fundamental) for each named wave shape."""
    odd = (k % 2 == 1).astype(float)
    if shape == "sine":
        return (k == 1).astype(float)
    if shape == "triangle":
        sign = np.where(((k - 1) // 2) % 2 == 0, 1.0, -1.0)
        return odd * sign / k**2
    if shape == "square":
        return odd / k
    if shape == "pulse":
        # A pulse wave that is "on" for a fraction `duty` of each cycle.
        # duty 0.5 is a square; thinner pulses add the even harmonics back
        # and sound more nasal and buzzy.
        duty = 0.5 if param is None else float(param)
        return np.abs(np.sin(np.pi * k * duty)) / k
    if shape == "saw":
        return 1.0 / k
    if shape == "piano_bright":
        return 1.0 / k**1.15 * np.exp(-0.06 * k)
    if shape == "piano_mellow":
        table = np.array([1.0, 0.32, 0.1, 0.04, 0.015] + [0.0] * 200)
        return table[k - 1]
    if shape == "organ":
        # Hammond-ish drawbars on harmonics 1, 2, 3, 4, 6, 8
        bars = {1: 1.0, 2: 0.75, 3: 0.55, 4: 0.45, 6: 0.28, 8: 0.2}
        deep, mid, top = param if param is not None else (1.0, 1.0, 1.0)
        group = {1: deep, 2: deep, 3: mid, 4: mid, 6: top, 8: top}
        return np.array([bars.get(int(x), 0.0) * group.get(int(x), 0.0) for x in k])
    if shape == "flute":
        return np.array([{1: 1.0, 2: 0.22, 3: 0.07, 4: 0.02}.get(int(x), 0.0) for x in k])
    raise ValueError(shape)


@lru_cache(maxsize=2048)
def wavetable(shape: str, freq_bucket: int, sr: int = SR, tone: float = 0.0,
              param=None) -> np.ndarray:
    """
    One cycle of `shape`, containing only harmonics below ~Nyquist for notes
    around `freq_bucket` Hz. (This is the "band-limited wavetable" trick.)
    Returned with one extra sample at the end to make interpolation easy.

    `tone` tilts the harmonics like a tone control: above 0 the high
    harmonics are turned down (darker), below 0 they are turned up (brighter).
    """
    nyquist = sr / 2
    max_k = max(1, int(nyquist * 0.92 / max(freq_bucket, 1)))
    max_k = min(max_k, 200)
    k = np.arange(1, max_k + 1)
    amps = _harmonics(shape, k, param) * k.astype(float) ** (-tone)
    if not amps.any():
        amps = (k == 1).astype(float)          # every drawbar pulled out: keep a sine
    x = np.arange(TABLE_SIZE) / TABLE_SIZE
    table = (amps[:, None] * np.sin(2 * np.pi * k[:, None] * x[None, :])).sum(axis=0)
    peak = np.max(np.abs(table)) or 1.0
    table = (table / peak).astype(np.float32)
    return np.append(table, table[0])


def read_table(table: np.ndarray, phase: np.ndarray) -> np.ndarray:
    """Linear-interpolated lookup. `phase` is in cycles (0..1 wraps)."""
    pos = (phase % 1.0) * TABLE_SIZE
    i = pos.astype(np.int32)
    frac = pos - i
    return table[i] * (1.0 - frac) + table[i + 1] * frac


# ------------------------------------------------------------ Karplus-Strong

@lru_cache(maxsize=256)
def karplus_strong(freq: float, seconds: float = 3.0, sr: int = SR,
                   seed: int = 7, soft: int = 1, t60_scale: float = 1.0) -> np.ndarray:
    """
    Plucked string. A delay line of length P is filled with noise; each pass
    through the loop averages neighbouring samples (a tiny low-pass filter),
    so the high frequencies die first, just like a real string.

    Vectorised trick: sample n only depends on samples n-P and n-P-1, so a
    whole period (P samples) can be computed at once from the previous one.

    The averaging filter adds half a sample of delay, so the natural pitch is
    sr / (P + 0.5). We then resample by a tiny amount to land exactly in tune.
    """
    P = max(2, int(sr / freq - 0.5))
    # Loss per trip round the loop, chosen so the note rings for about
    # `t60` seconds (time to fall 60 dB). Low strings ring longer.
    t60 = float(np.interp(freq, [100, 2000], [3.0, 1.3])) * t60_scale
    # The averaging filter also shaves a little off the fundamental each
    # pass (gain cos(pi*f/sr)), which matters a lot for high notes - undo it.
    damping = min(0.99995, 10 ** (-3 / (freq * t60)) / np.cos(np.pi * freq / sr))
    n_total = int(seconds * sr * (freq * (P + 0.5) / sr)) + P + 2
    rng = np.random.default_rng(seed)
    y = np.zeros(n_total + P, dtype=np.float64)
    burst = rng.uniform(-1, 1, P)
    burst -= burst.mean()
    y[:P] = burst
    # pre-soften the burst a little for a rounder "kid friendly" tone
    for _ in range(soft):          # each pass is a gentle low-pass: a softer pick
        y[1:P] = 0.5 * (y[1:P] + y[: P - 1])
    y[P] = damping * 0.5 * (y[0] + y[P - 1])
    i = P + 1
    while i < n_total:
        j = min(i + P, n_total)
        y[i:j] = damping * 0.5 * (y[i - P:j - P] + y[i - P - 1:j - P - 1])
        i = j
    y = y[:n_total]
    natural = sr / (P + 0.5)
    ratio = freq / natural  # >1 means we need to play it back slightly faster
    n_out = int(seconds * sr)
    src = np.arange(n_out) * ratio
    src = src[src < len(y) - 1]
    out = np.interp(src, np.arange(len(y)), y)
    # Normalise on the body of the note (after the first 20 ms) rather than
    # the noisy attack spike, then soft-clip the spike - louder, rounder pluck.
    body = np.max(np.abs(out[int(0.02 * sr):int(0.3 * sr)])) or 1.0
    out = np.tanh(out / body)
    return out.astype(np.float32)


# ---------------------------------------------------------------- instruments

@dataclass(frozen=True)
class Instrument:
    key: str
    name: str
    osc: str                      # "table" | "fm" | "ks"
    attack: float = 0.005         # seconds, linear ramp up
    decay: float = 0.3            # seconds, time-constant of fall to sustain
    sustain: float = 0.7          # 0..1 level while held
    release: float = 0.12         # seconds, time-constant after key-up
    shape: str = "sine"
    shape2: str | None = None     # table to crossfade into (timbre change)
    morph: float = 0.5            # seconds for the crossfade
    vibrato: float = 0.0          # depth as a fraction of pitch
    vibrato_rate: float = 5.5
    fm_ratio: float = 3.5
    fm_index: float = 3.0
    fm_index_decay: float = 0.6
    gain: float = 1.0
    tone: float = 0.0             # harmonic tilt: >0 darker, <0 brighter (the "bright" knobs)
    param: object = None          # shape parameter: pulse width, organ drawbars
    ks_soft: int = 1              # plucked string: low-pass passes on the pick
    ks_t60: float = 1.0           # plucked string: ring time multiplier
    extra: dict = field(default_factory=dict, compare=False, hash=False)


INSTRUMENTS: dict[str, Instrument] = {
    i.key: i for i in [
        Instrument("piano", "Piano", "table", attack=0.003, decay=1.1, sustain=0.0,
                   release=0.18, shape="piano_bright", shape2="piano_mellow",
                   morph=0.35, gain=1.0),
        Instrument("organ", "Organ", "table", attack=0.012, decay=0.08, sustain=0.85,
                   release=0.05, shape="organ", gain=0.7),
        Instrument("bell", "Bell", "fm", attack=0.002, decay=1.4, sustain=0.0,
                   release=0.6, fm_ratio=3.5, fm_index=3.2, fm_index_decay=0.5,
                   gain=0.9),
        Instrument("robot", "Robot", "table", attack=0.004, decay=0.15, sustain=0.6,
                   release=0.04, shape="pulse", param=0.5, gain=0.45),
        Instrument("flute", "Flute", "table", attack=0.06, decay=0.2, sustain=0.85,
                   release=0.09, shape="flute", vibrato=0.006, gain=0.9),
        Instrument("pluck", "Pluck", "ks", attack=0.001, decay=10.0, sustain=1.0,
                   release=0.12, gain=1.0),
    ]
}


# ----------------------------------------------------------------- the voice

class Voice:
    """One sounding note. Call render(n) repeatedly to get the next n samples."""

    __slots__ = ("inst", "midi", "freq", "vel", "sr", "n", "phase", "phase_m",
                 "released_at", "release_level", "done", "_t1", "_t2", "_ks", "rel_tau")

    def __init__(self, inst: Instrument, midi: int, velocity: float = 0.9, sr: int = SR):
        self.inst = inst
        self.midi = midi
        self.freq = midi_to_freq(midi)
        self.vel = velocity
        self.sr = sr
        self.n = 0                    # samples rendered so far
        self.phase = 0.0              # carrier / main oscillator phase (cycles)
        self.phase_m = 0.0            # FM modulator phase
        self.released_at: float | None = None
        self.release_level = 0.0
        self.done = False
        self.rel_tau = inst.release
        bucket = int(round(self.freq))
        self._t1 = (wavetable(inst.shape, bucket, sr, inst.tone, inst.param)
                    if inst.osc == "table" else None)
        self._t2 = (wavetable(inst.shape2, bucket, sr, inst.tone)
                    if inst.osc == "table" and inst.shape2 else None)
        self._ks = (karplus_strong(round(self.freq, 3), sr=sr, soft=inst.ks_soft,
                                   t60_scale=inst.ks_t60) if inst.osc == "ks" else None)

    # --- envelope ---------------------------------------------------------
    def _held_env(self, t: np.ndarray | float):
        a, d, s = self.inst.attack, self.inst.decay, self.inst.sustain
        t = np.asarray(t, dtype=np.float64)
        rise = t / a
        fall = s + (1.0 - s) * np.exp(-(t - a) / d)
        return np.where(t < a, rise, fall)

    def envelope(self, t: np.ndarray) -> np.ndarray:
        env = self._held_env(t)
        if self.released_at is not None:
            after = t >= self.released_at
            rel = self.release_level * np.exp(-(t - self.released_at) / self.rel_tau)
            env = np.where(after, rel, env)
        return env

    def fast_release(self):
        """Used by voice stealing: fade out in about 30 ms instead of cutting off."""
        self.rel_tau = 0.01
        self.release()

    def release(self):
        if self.released_at is None:
            t = self.n / self.sr
            self.released_at = t
            self.release_level = float(self._held_env(t))

    # --- audio --------------------------------------------------------------
    def render(self, frames: int) -> np.ndarray:
        if frames <= 0:
            return np.zeros(0, np.float32)
        inst, sr = self.inst, self.sr
        idx = np.arange(frames)
        t = (self.n + idx) / sr

        if inst.osc == "table":
            inc = self.freq / sr
            if inst.vibrato:
                # delayed vibrato fades in over the first 0.3 s
                depth = inst.vibrato * np.clip(t / 0.3, 0, 1)
                inc = inc * (1.0 + depth * np.sin(2 * np.pi * inst.vibrato_rate * t))
                ph = self.phase + np.cumsum(inc) - inc[0]
                self.phase = float(ph[-1] + inc[-1]) % 1.0
            else:
                ph = self.phase + idx * inc
                self.phase = float(self.phase + frames * inc) % 1.0
            sig = read_table(self._t1, ph)
            if self._t2 is not None:
                mix = np.exp(-t / inst.morph)            # 1 = bright, 0 = mellow
                sig = sig * mix + read_table(self._t2, ph) * (1.0 - mix)

        elif inst.osc == "fm":
            fc, fm = self.freq, self.freq * inst.fm_ratio
            pc = self.phase + idx * fc / sr
            pm = self.phase_m + idx * fm / sr
            self.phase = float(self.phase + frames * fc / sr) % 1.0
            self.phase_m = float(self.phase_m + frames * fm / sr) % 1.0
            # Keep sidebands under Nyquist for high notes by reducing the index.
            index = inst.fm_index * min(1.0, 600.0 / fc) ** 0.5
            index_t = index * np.exp(-t / inst.fm_index_decay)
            sig = np.sin(2 * np.pi * pc + index_t * np.sin(2 * np.pi * pm))

        else:  # "ks"
            buf = self._ks
            start = self.n
            seg = buf[start:start + frames]
            if len(seg) < frames:
                seg = np.pad(seg, (0, frames - len(seg)))
                self.done = True
            sig = seg

        env = self.envelope(t)
        self.n += frames
        if env[-1] < 1e-3 and (self.released_at is not None or inst.sustain == 0.0):
            if self.n / sr > inst.attack + 0.01:
                self.done = True
        return (sig * env * self.vel * inst.gain).astype(np.float32)


def render_note(inst: Instrument, midi: int, hold: float, tail: float | None = None,
                velocity: float = 0.9, sr: int = SR) -> np.ndarray:
    """Render a whole note offline: held for `hold` seconds, then released."""
    v = Voice(inst, midi, velocity, sr)
    tail = tail if tail is not None else min(4.0, inst.release * 7)
    out = [v.render(int(hold * sr))]
    v.release()
    out.append(v.render(int(tail * sr)))
    return np.concatenate(out)


def soft_clip(x: np.ndarray) -> np.ndarray:
    """Gentle saturation so many fingers at once never hard-clip."""
    return np.tanh(x)


def prewarm(low: int = 36, high: int = 96) -> None:
    """
    Build every wavetable and plucked-string buffer up front.

    Doing this lazily (the first time a note is played) is fine on a laptop,
    but on a Pi the work can take tens of milliseconds, and while Python is
    busy with it the audio callback can't run, so the sound drops out.
    """
    for inst in INSTRUMENTS.values():
        for m in range(low, high + 1):
            Voice(inst, m)
