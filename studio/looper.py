"""
The looper: four layers that play in a circle and stack on top of each other.

How it's used:
  1. Tap REC on any layer and play. Tap again: that length becomes THE loop,
     and the layer starts playing it back.
  2. Tap REC on another layer: it records (overdubs) in time with the loop,
     going round and round, until you tap again. Tap REC on a layer that
     already has sound to add more to it.
  3. Each layer can be muted, reversed, played at half speed (an octave
     lower and twice as long), faded, and cleared.

What gets recorded is what you play, after the pedals, but not the loops
themselves, so layers never record copies of each other.

All layers share one clock (`self.t`, samples since the loop began), which
is what keeps them lined up.
"""

from __future__ import annotations

import numpy as np

SR = 48000
LAYERS = 4
MAX_SECONDS = 60


class Layer:
    def __init__(self):
        self.data: np.ndarray | None = None      # (2, loop length)
        self.rec = False
        self.mute = False
        self.reverse = False
        self.half = False
        self.volume = 0.85
        self.fade = 1.0           # how much of the old sound survives each overdub pass
        self.level = 0.0          # for the meter

    def clear(self):
        self.data = None
        self.rec = False
        self.level = 0.0


class Looper:
    def __init__(self):
        self.layers = [Layer() for _ in range(LAYERS)]
        self.length: int | None = None            # loop length in samples, set by the first recording
        self.t = 0                                # samples since the loop began
        self.first: list[np.ndarray] | None = None
        self.first_layer: int | None = None

    # ------------------------------------------------------------ control
    def rec(self, i: int):
        """The REC button of layer i."""
        layer = self.layers[i]
        if self.length is None:
            if self.first is None:                # start the very first recording
                self.first, self.first_layer = [], i
                layer.rec = True
            elif self.first_layer == i:           # finish it: this sets the loop length
                take = np.concatenate(self.first, axis=1) if self.first else np.zeros((2, 0))
                self.first, self.first_layer = None, None
                layer.rec = False
                if take.shape[1] < SR // 4:       # too short to be a loop: forget it
                    return
                self.length = take.shape[1]
                layer.data = take.astype(np.float32)
                self.t = 0
            return
        if layer.rec:
            layer.rec = False
        else:
            if layer.data is None:
                layer.data = np.zeros((2, self.length), np.float32)
            layer.rec = True

    def clear(self, i: int):
        self.layers[i].clear()
        if self.first_layer == i:
            self.first, self.first_layer = None, None
        if all(l.data is None for l in self.layers) and self.first is None:
            self.length, self.t = None, 0      # everything gone: the next recording sets a new length

    def clear_all(self):
        for i in range(LAYERS):
            self.layers[i].clear()
        self.first, self.first_layer, self.length, self.t = None, None, None, 0

    # ------------------------------------------------------------ audio
    def process(self, live: np.ndarray) -> np.ndarray:
        """`live` is what you're playing now (2, n). Returns the loops' sound (2, n)."""
        n = live.shape[1]
        out = np.zeros((2, n), np.float32)
        if self.first is not None:
            self.first.append(live.copy())
            if sum(c.shape[1] for c in self.first) >= MAX_SECONDS * SR:
                self.rec(self.first_layer)       # hit the limit: close the loop
            return out
        if self.length is None:
            return out
        L = self.length
        clock = self.t + np.arange(n)
        for layer in self.layers:
            if layer.data is None:
                continue
            if layer.rec:                         # overdub, lined up with the loop clock
                w = clock % L
                layer.data[:, w] = layer.data[:, w] * layer.fade + live
            if layer.mute:
                layer.level *= 0.8
                continue
            pos = (clock * (0.5 if layer.half else 1.0)) % L
            if layer.reverse:
                pos = (L - 1) - pos
            i0 = np.floor(pos).astype(np.int64)
            f = (pos - i0).astype(np.float32)
            s = layer.data[:, i0] * (1 - f) + layer.data[:, (i0 + 1) % L] * f
            s *= layer.volume
            out += s
            layer.level = max(layer.level * 0.85, float(np.abs(s).max()))
        self.t += n
        return out

    def position(self) -> float:
        """Where the loop is, 0..1 (for drawing)."""
        return (self.t % self.length) / self.length if self.length else 0.0


class WavRecorder:
    """Collects the output in the audio callback; the slow file writing happens elsewhere."""

    def __init__(self):
        self.path = None
        self.pending: list[np.ndarray] = []
        self.frames = 0
        self._file = None

    def start(self, path):
        import wave
        self.stop()
        self.path = path
        self._file = wave.open(str(path), "wb")
        self._file.setnchannels(2)
        self._file.setsampwidth(2)
        self._file.setframerate(SR)
        self.frames = 0

    @property
    def active(self):
        return self._file is not None

    def push(self, block: np.ndarray):          # called from the audio callback: cheap
        if self._file is not None:
            self.pending.append(block.copy())
            self.frames += block.shape[1]

    def flush(self):                             # called from the audio process main loop
        if self._file is None or not self.pending:
            return
        chunks, self.pending = self.pending, []
        data = np.concatenate(chunks, axis=1)
        pcm = (np.clip(data, -1, 1) * 32767).astype("<i2").T.copy()
        self._file.writeframes(pcm.tobytes())

    def stop(self):
        if self._file is not None:
            self.flush()
            self._file.close()
            self._file = None
