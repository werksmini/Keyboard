"""
Pedals: effects that process stereo audio one block at a time.

Every pedal takes a (2, frames) array and returns one. Knobs are positions
from 0 to 1, mapped inside each pedal onto real values (Hz, seconds, ...).

Ambient effects are long and slow, which suits block processing. A delay
line longer than one block only reads audio from earlier blocks, so a whole
block can be computed at once with NumPy, feedback included. That's why the
delays and reverb lines here are all longer than the largest block
(CHUNK samples). Longer callback blocks are split into chunks of that size.

  Filter   resonant low-pass with a slow drift (a sweeping wah, very slowly)
  Cloud    granular: chops the last few seconds into overlapping grains and
           scatters them in time and space. FREEZE stops listening and keeps
           playing the grains it has, like Chase Bliss MOOD's micro-looper
  Tape     delay with wow (pitch wobble), darkening repeats, optional ping-pong
  Reverb   an 8-line feedback delay network with input diffusion; FREEZE holds
           the tail forever
"""

from __future__ import annotations

import math

import numpy as np
from scipy.signal import lfilter

SR = 48000
CHUNK = 1024          # largest piece processed at once (delay lines are longer than this)


def lin(v, lo, hi):
    return lo + (hi - lo) * v


def expo(v, lo, hi):
    return lo * (hi / lo) ** v


class Pedal:
    key = "pedal"
    name = "Pedal"
    color = "orange"
    knobs: list[tuple[str, str, float]] = []      # (id, label, default position)
    chips: list[tuple[str, list[str]]] = []       # (id, option labels) little switches

    def __init__(self):
        self.on = True
        self.p = {k: d for k, _, d in self.knobs}
        self.c = {k: 0 for k, _ in self.chips}

    def set(self, params=None, chips=None, on=None):
        if params:
            self.p.update({k: float(v) for k, v in params.items() if k in self.p})
        if chips:
            self.c.update({k: int(v) for k, v in chips.items() if k in self.c})
        if on is not None:
            self.on = bool(on)

    def process(self, x: np.ndarray) -> np.ndarray:
        if not self.on:
            self.idle(x.shape[1])
            return x
        n = x.shape[1]
        if n <= CHUNK:
            return self.block(x)
        return np.concatenate([self.block(x[:, i:i + CHUNK]) for i in range(0, n, CHUNK)], axis=1)

    def idle(self, n):
        """Called instead of block() while bypassed (lets tails keep their state)."""

    def block(self, x):
        return x

    def state(self) -> dict:
        return {"on": self.on, "p": dict(self.p), "c": dict(self.c)}


# ------------------------------------------------------------------ filter

class Filter(Pedal):
    key, name, color = "filter", "Filter", "orange"
    knobs = [("cutoff", "cutoff", 0.75), ("res", "resonance", 0.25),
             ("drift", "drift", 0.0), ("speed", "drift speed", 0.3)]

    def __init__(self):
        super().__init__()
        self.zi = np.zeros((2, 2))
        self.phase = 0.0

    def block(self, x):
        n = x.shape[1]
        speed = expo(self.p["speed"], 0.02, 2.0)
        self.phase = (self.phase + speed * n / SR) % 1.0
        wobble = self.p["drift"] * 2.5 * math.sin(2 * math.pi * self.phase)    # octaves
        fc = min(18000.0, expo(self.p["cutoff"], 80, 16000) * 2 ** wobble)
        q = expo(self.p["res"], 0.5, 9.0)
        # RBJ cookbook low-pass biquad
        w = 2 * math.pi * fc / SR
        alpha = math.sin(w) / (2 * q)
        cw = math.cos(w)
        b = np.array([(1 - cw) / 2, 1 - cw, (1 - cw) / 2])
        a = np.array([1 + alpha, -2 * cw, 1 - alpha])
        out = np.empty_like(x)
        for ch in range(2):
            out[ch], self.zi[ch] = lfilter(b / a[0], a / a[0], x[ch], zi=self.zi[ch])
        return out


# ------------------------------------------------------------------ cloud (granular)

class Cloud(Pedal):
    key, name, color = "cloud", "Cloud", "violet"
    knobs = [("size", "grain size", 0.5), ("density", "density", 0.45),
             ("scatter", "scatter", 0.4), ("mix", "mix", 0.45)]
    chips = [("freeze", ["listen", "freeze"]), ("pitch", ["0", "+oct", "−oct", "±oct"])]
    SECONDS = 8

    def __init__(self, seed=3):
        super().__init__()
        self.ring = np.zeros(SR * self.SECONDS, np.float32)
        self.w = 0                       # write position
        self.filled = 0
        self.grains: list[list] = []     # [pos, rate, length, age, gain_l, gain_r]
        self.debt = 0.0
        self.rng = np.random.default_rng(seed)

    def _write(self, mono):
        n, R = len(mono), len(self.ring)
        idx = (self.w + np.arange(n)) % R
        self.ring[idx] = mono
        self.w = (self.w + n) % R
        self.filled = min(R, self.filled + n)

    def idle(self, n):
        self.grains.clear()

    def block(self, x):
        n = x.shape[1]
        frozen = self.c["freeze"] == 1
        if not frozen:
            self._write(x.mean(axis=0))
        size = int(expo(self.p["size"], 0.04, 0.8) * SR)
        density = expo(self.p["density"], 2.0, 40.0)             # grains per second
        reach = int(lin(self.p["scatter"], 0.05, self.SECONDS - 1.0) * SR)
        avail = self.filled - 2 * size
        if avail > SR // 20:
            self.debt += density * n / SR
            while self.debt >= 1 and len(self.grains) < 48:
                self.debt -= 1
                rate = self._rate()
                lo = size * max(1.0, rate)          # far enough back to read a whole grain
                hi = min(self.filled - 2, reach + size * 2)
                if hi <= lo:
                    break                           # not enough audio heard yet for grains this long
                back = int(self.rng.uniform(lo, hi))
                start = (self.w - back) % len(self.ring)
                pan = self.rng.uniform(-0.9, 0.9)
                gl, gr = math.cos((pan + 1) * math.pi / 4), math.sin((pan + 1) * math.pi / 4)
                delay = int(self.rng.uniform(0, n))
                self.grains.append([float(start), rate, size, -delay, gl, gr])
        wet = np.zeros((2, n), np.float32)
        R = len(self.ring)
        keep = []
        for g in self.grains:
            pos, rate, length, age, gl, gr = g
            off = max(0, -age)                         # grain starts part-way into the block
            m = min(n - off, length - max(age, 0))
            if m > 0:
                a0 = max(age, 0)
                t = np.arange(m)
                idx = pos + (a0 + t) * rate
                i0 = np.floor(idx).astype(np.int64)
                f = (idx - i0).astype(np.float32)
                s = self.ring[i0 % R] * (1 - f) + self.ring[(i0 + 1) % R] * f
                env = np.sin(np.pi * (a0 + t) / length) ** 2      # smooth Hann window
                s = s * env
                wet[0, off:off + m] += s * gl
                wet[1, off:off + m] += s * gr
            g[3] = age + n
            if g[3] < length:
                keep.append(g)
        self.grains = keep
        overlap = max(1.0, density * size / SR)
        wet *= 1.6 / math.sqrt(overlap)
        mix = self.p["mix"]
        return x * (1 - mix) + wet * mix

    def _rate(self):
        mode = self.c["pitch"]
        if mode == 1:
            return 2.0
        if mode == 2:
            return 0.5
        if mode == 3:
            return float(self.rng.choice([0.5, 1.0, 1.0, 2.0]))
        return 1.0


# ------------------------------------------------------------------ tape delay

class Tape(Pedal):
    key, name, color = "tape", "Tape delay", "green"
    knobs = [("time", "time", 0.55), ("feedback", "repeats", 0.5),
             ("wow", "wobble", 0.3), ("mix", "mix", 0.4)]
    chips = [("wide", ["mono", "ping-pong"])]
    MAX = 2.2        # seconds of delay line

    def __init__(self):
        super().__init__()
        self.buf = np.zeros((2, int(SR * self.MAX)), np.float32)
        self.w = 0
        self.phase = 0.0
        self.zi = np.zeros((2, 1))
        self.time_now = None             # smoothed delay time (no zipper noise)

    def idle(self, n):
        # keep the tape running with silence so repeats fade naturally when turned back on
        self.block(np.zeros((2, n), np.float32), wet_only=True)

    def block(self, x, wet_only=False):
        n = x.shape[1]
        L = self.buf.shape[1]
        target = expo(self.p["time"], 0.06, 1.6) * SR
        if self.time_now is None:
            self.time_now = target
        t0, t1 = self.time_now, self.time_now + (target - self.time_now) * min(1.0, n / (0.3 * SR))
        self.time_now = t1
        depth = self.p["wow"] * 0.004 * SR                   # up to 4 ms of wobble
        ph = self.phase + np.arange(n) * 0.6 / SR
        self.phase = (self.phase + n * 0.6 / SR) % 1.0
        d = np.linspace(t0, t1, n) + depth * (np.sin(2 * np.pi * ph) + 0.3 * np.sin(2 * np.pi * 2.7 * ph))
        d = np.maximum(d, n + 4)
        idx = self.w + np.arange(n) - d
        i0 = np.floor(idx).astype(np.int64)
        f = (idx - i0).astype(np.float32)
        read = self.buf[:, i0 % L] * (1 - f) + self.buf[:, (i0 + 1) % L] * f
        # repeats get darker, like tape: a gentle one-pole low-pass in the loop
        a = math.exp(-2 * math.pi * 3500 / SR)
        for ch in range(2):
            read[ch], self.zi[ch] = lfilter([1 - a], [1, -a], read[ch], zi=self.zi[ch])
        fb = self.p["feedback"] * 0.95
        widx = (self.w + np.arange(n)) % L
        if self.c["wide"]:          # ping-pong: each side feeds the other
            self.buf[0, widx] = x.mean(axis=0) + fb * read[1]
            self.buf[1, widx] = fb * read[0]
        else:
            self.buf[:, widx] = x + fb * read
        self.w = (self.w + n) % L
        return x + read * self.p["mix"] * 1.2


# ------------------------------------------------------------------ reverb

class Reverb(Pedal):
    key, name, color = "reverb", "Reverb", "blue"
    knobs = [("decay", "decay", 0.55), ("tone", "tone", 0.5), ("mix", "mix", 0.35)]
    chips = [("freeze", ["flow", "freeze"])]
    LENGTHS = [1531, 1777, 2053, 2381, 2713, 3089, 3491, 3989]     # all longer than CHUNK

    def __init__(self, seed=11):
        super().__init__()
        self.L = np.array(self.LENGTHS)
        self.size = 4096
        self.bufs = np.zeros((8, self.size), np.float32)
        self.w = 0
        self.zi = np.zeros((8, 1))
        # Householder feedback matrix: every line feeds every other, energy is kept
        self.H = np.eye(8) - 2.0 / 8 * np.ones((8, 8))
        rng = np.random.default_rng(seed)
        # input diffusion: a sparse "velvet noise" smear over the first 45 ms
        self.taps = np.sort(rng.choice(int(0.045 * SR), 28, replace=False))
        self.tap_gain = rng.choice([-1.0, 1.0], 28) * np.exp(-self.taps / (0.02 * SR)) / 3.0
        self.hist = np.zeros(int(0.045 * SR) + CHUNK, np.float32)
        self.in_sign = rng.choice([-1.0, 1.0], 8)

    def idle(self, n):
        self.block(np.zeros((2, n), np.float32))

    def block(self, x):
        n = x.shape[1]
        frozen = self.c["freeze"] == 1
        mono = x.mean(axis=0) if not frozen else np.zeros(n, np.float32)
        # diffuse the input
        h = self.hist
        h[:-n] = h[n:]
        h[-n:] = mono
        diff = np.zeros(n, np.float32)
        base = len(h) - n
        for d, g in zip(self.taps, self.tap_gain):
            diff += g * h[base - d:base - d + n]
        # read every line
        S = self.size
        ridx = (self.w - self.L[:, None] + np.arange(n)[None, :]) % S
        out = np.take_along_axis(self.bufs, ridx, axis=1)
        # damping (high frequencies die first) and decay
        t60 = expo(self.p["decay"], 0.8, 30.0)
        g = 10 ** (-3 * self.L / (t60 * SR))
        if frozen:
            g = np.full(8, 0.99995)
        cutoff = expo(self.p["tone"], 1200, 14000) if not frozen else 16000
        a = math.exp(-2 * math.pi * cutoff / SR)
        damped = np.empty_like(out)
        for i in range(8):
            damped[i], self.zi[i] = lfilter([1 - a], [1, -a], out[i], zi=self.zi[i])
        fb = (self.H @ damped) * g[:, None]
        widx = (self.w + np.arange(n)) % S
        self.bufs[:, widx] = fb + self.in_sign[:, None] * diff[None, :] * 0.6
        self.w = (self.w + n) % S
        wet = np.stack([out[0::2].sum(axis=0), out[1::2].sum(axis=0)]) * 0.35
        mix = self.p["mix"]
        return x * (1 - 0.5 * mix) + wet * mix * 1.4


PEDALS = {cls.key: cls for cls in (Filter, Cloud, Tape, Reverb)}
DEFAULT_ORDER = ["filter", "cloud", "tape", "reverb"]


class Chain:
    """The pedalboard: pedals in a row, in an order you can change."""

    def __init__(self, order=None):
        self.pedals = {k: cls() for k, cls in PEDALS.items()}
        self.order = list(order or DEFAULT_ORDER)
        self.pedals["filter"].on = False          # start with a clean-ish chain
        self.pedals["cloud"].on = False

    def process(self, x):
        for k in self.order:
            x = self.pedals[k].process(x)
        return x

    def set_order(self, order):
        if sorted(order) == sorted(self.pedals):
            self.order = list(order)
