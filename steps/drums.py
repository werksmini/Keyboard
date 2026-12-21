"""
Drum sounds, synthesized from scratch, the way analog drum machines (like the
Roland TR-808) make them. There are no recordings: every drum is a short
recipe of oscillators, noise and envelopes.

  kick   a sine wave whose pitch drops fast (160 Hz -> 48 Hz): the "boom"
  snare  a short tone for the drum body + a burst of filtered noise for the wires
  hat    very high noise plus six clashing square waves, gone in a blink
  clap   noise in three quick bursts (several hands), then a short tail

Each drum is rendered once into an array (a "one-shot"), then the sequencer
just plays the array back. `tune` and `decay` are there to grow into
sound-design controls later.
"""

from __future__ import annotations

from functools import lru_cache

import numpy as np

SR = 48000
KINDS = ["kick", "snare", "hat", "clap"]


def _t(seconds):
    return np.arange(int(seconds * SR)) / SR


def _noise(n, seed):
    return np.random.default_rng(seed).uniform(-1, 1, n)


def _highpass(x, times=1):
    """Crude high-pass: the difference between neighbouring samples removes lows."""
    for _ in range(times):
        x = np.diff(x, prepend=0.0)
    return x


def _lowpass(x, width):
    """Crude low-pass: average of `width` neighbouring samples smooths the highs."""
    return np.convolve(x, np.ones(width) / width, mode="same")


def _norm(x, peak):
    x = x / (np.max(np.abs(x)) or 1.0) * peak
    f = int(0.03 * SR)                     # fade the last 30 ms so nothing clicks
    x[-f:] *= np.linspace(1, 0, f) ** 2
    return x.astype(np.float32)


@lru_cache(maxsize=32)
def render(kind: str, tune: float = 1.0, decay: float = 1.0) -> np.ndarray:
    if kind == "kick":
        t = _t(0.7)
        freq = 48 * tune + (160 - 48) * tune * np.exp(-t / 0.035)    # pitch drop
        phase = 2 * np.pi * np.cumsum(freq) / SR
        body = np.sin(phase) * np.exp(-t / (0.3 * decay))
        click = _highpass(_noise(len(t), 1)) * np.exp(-t / 0.0015) * 0.4
        return _norm(np.tanh(1.6 * (body + click)), 0.95)

    if kind == "snare":
        t = _t(0.4)
        tone = (np.sin(2 * np.pi * 185 * tune * t) * 0.6 * np.exp(-t / 0.05)
                + np.sin(2 * np.pi * 330 * tune * t) * 0.3 * np.exp(-t / 0.035))
        wires = _highpass(_noise(len(t), 2)) * np.exp(-t / (0.11 * decay))
        return _norm(tone + 0.9 * wires, 0.8)

    if kind == "hat":
        t = _t(0.18)
        # six square waves at clashing frequencies: the 808's metallic shimmer
        metal = sum(np.sign(np.sin(2 * np.pi * f * tune * t))
                    for f in (205.3, 304.4, 369.6, 522.7, 540.0, 800.0))
        noise = _noise(len(t), 3)
        x = _highpass(0.4 * metal + noise, times=3) * np.exp(-t / (0.022 * decay))
        return _norm(x, 0.55)

    if kind == "clap":
        t = _t(0.45)
        noise = _lowpass(_highpass(_noise(len(t), 4), 2), 3)
        env = np.zeros_like(t)
        for start in (0.0, 0.011, 0.023):            # three hands, slightly apart
            dt = t - start
            env += np.where(dt >= 0, np.exp(-np.clip(dt, 0, None) / 0.004), 0)
        dt = t - 0.035
        env += np.where(dt >= 0, 0.7 * np.exp(-np.clip(dt, 0, None) / (0.11 * decay)), 0)
        return _norm(noise * env, 0.75)

    raise ValueError(kind)


class OneShot:
    """Plays a pre-rendered drum. Ignores note length; can be choked (cut) quickly."""

    def __init__(self, data: np.ndarray, velocity: float = 1.0):
        self.data = data
        self.vel = velocity
        self.pos = 0
        self.done = False
        self.fade = None          # samples left of a fast fade-out

    def release(self):
        pass                       # drums ring out whatever the note length

    def fast_release(self):
        if self.fade is None:
            self.fade = 96         # ~2 ms, avoids a click when a drum is cut off

    def render(self, frames: int) -> np.ndarray:
        seg = self.data[self.pos:self.pos + frames]
        self.pos += frames
        out = np.zeros(frames, np.float32)
        out[:len(seg)] = seg * self.vel
        if self.fade is not None:
            n = min(frames, self.fade)
            ramp = np.linspace(self.fade / 96, max(0.0, (self.fade - n) / 96), n, dtype=np.float32)
            out[:n] *= ramp
            out[n:] = 0
            self.fade -= n
            if self.fade <= 0:
                self.done = True
        if self.pos >= len(self.data):
            self.done = True
        return out
