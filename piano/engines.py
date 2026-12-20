"""
Two ways to get sound out of the Pi, plus a silent one for testing.

LiveEngine     Real-time synthesis. A PortAudio callback (via `sounddevice`)
               asks for the next block of samples every few milliseconds, and
               we mix every active Voice right then. Most flexible, most
               educational, and the most demanding on timing.

SampledEngine  Pre-renders every note of the current instrument once (takes
               about a second), then plays those samples with pygame.mixer.
               Rock solid on any Pi; key-up becomes a short fade-out.

NullEngine     No audio device needed (screenshots, tests, CI).

All engines share the same tiny API: note_on, note_off, set_instrument,
scope(n) for the oscilloscope, and close().
"""

from __future__ import annotations

import dataclasses
import threading
import time
from collections import deque

import numpy as np

from .synth import INSTRUMENTS, SR, Voice, render_note, soft_clip

MASTER = 0.32       # headroom: several voices summed, then soft-clipped
MAX_VOICES = 14


class BaseEngine:
    name = "base"

    def __init__(self, instrument: str = "piano"):
        self.instrument = INSTRUMENTS[instrument]
        self._scope = np.zeros(4096, dtype=np.float32)

    def set_instrument(self, key: str):
        self.instrument = INSTRUMENTS[key]

    def note_on(self, midi: int, velocity: float = 0.9): ...
    def note_off(self, midi: int): ...

    def scope(self, n: int = 1024) -> np.ndarray:
        return self._scope[-n:]

    def close(self): ...


class NullEngine(BaseEngine):
    """Silent, but still renders voices so the oscilloscope moves."""
    name = "null"

    def __init__(self, instrument="piano"):
        super().__init__(instrument)
        self.voices: dict[int, Voice] = {}
        self.fading: list[Voice] = []
        self._last = time.perf_counter()

    def note_on(self, midi, velocity=0.9):
        if midi in self.voices:
            self.fading.append(self.voices.pop(midi))
        self.voices[midi] = Voice(self.instrument, midi, velocity)

    def note_off(self, midi):
        v = self.voices.pop(midi, None)
        if v:
            v.release()
            self.fading.append(v)

    def scope(self, n=1024):
        now = time.perf_counter()
        frames = int(min(0.1, now - self._last) * SR)
        self._last = now
        if frames > 0:
            vs = list(self.voices.values()) + self.fading
            mix = np.zeros(frames, np.float32)
            for v in vs:
                mix += v.render(frames)
            self.fading = [v for v in self.fading if not v.done]
            self._scope = np.concatenate([self._scope, soft_clip(mix * MASTER * 2)])[-4096:]
        return self._scope[-n:]


class LiveEngine(BaseEngine):
    name = "live"

    def __init__(self, instrument="piano", blocksize: int = 1024, device=None, latency="high"):
        super().__init__(instrument)
        import sys

        import sounddevice as sd  # imported here so other engines don't need it

        from .synth import prewarm

        prewarm()
        # Python lets one thread run at a time and swaps every 5 ms by default.
        # Swapping more often lets the audio callback get in sooner.
        sys.setswitchinterval(0.001)

        self.lock = threading.Lock()
        self.held: dict[int, Voice] = {}
        self.voices: deque[Voice] = deque()
        self.xruns = 0
        self.cpu = 0.0
        self.callbacks = 0          # how many blocks the sound card has asked for
        self.peak = 0.0             # loudest sample since last report
        self.stream = sd.OutputStream(
            samplerate=SR, channels=2, dtype="float32", blocksize=blocksize,
            latency=latency, callback=self._callback, device=device,
        )
        self.stream.start()

    def note_on(self, midi, velocity=0.9):
        v = Voice(self.instrument, midi, velocity)
        with self.lock:
            old = self.held.pop(midi, None)
            if old:
                old.release()
            self.held[midi] = v
            self.voices.append(v)
            # Voice stealing: if too many notes are sounding, quickly fade the
            # oldest ones (cutting them dead would click).
            sounding = [x for x in self.voices if not x.done]
            for old_v in sounding[: max(0, len(sounding) - MAX_VOICES)]:
                old_v.inst = dataclasses.replace(old_v.inst, release=0.01)
                old_v.release()

    def note_off(self, midi):
        with self.lock:
            v = self.held.pop(midi, None)
            if v:
                v.release()

    def _callback(self, outdata, frames, time_info, status):
        t0 = time.perf_counter()
        if status.output_underflow:
            self.xruns += 1
        with self.lock:
            active = [v for v in self.voices if not v.done]
            self.voices = deque(active)
        mix = np.zeros(frames, np.float32)
        for v in active:
            mix += v.render(frames)
        out = soft_clip(mix * MASTER)
        outdata[:, 0] = out
        outdata[:, 1] = out
        self.callbacks += 1
        self.peak = max(self.peak, float(np.abs(out).max()))
        self._scope = np.concatenate([self._scope[frames:], out])
        # fraction of the block's time budget we used - shown in the debug HUD
        self.cpu = 0.9 * self.cpu + 0.1 * ((time.perf_counter() - t0) / (frames / SR))

    def close(self):
        self.stream.stop()
        self.stream.close()


class SampledEngine(BaseEngine):
    name = "sampled"
    HOLD = 4.0      # seconds of sound rendered per note

    def __init__(self, instrument="piano", low=48, high=96, buffer=256):
        super().__init__(instrument)
        import pygame

        self.pg = pygame
        # pygame.init() may already have opened the mixer at 44.1 kHz stereo,
        # which would play our 48 kHz mono samples at the wrong pitch. Reopen it.
        if pygame.mixer.get_init() != (SR, -16, 1):
            pygame.mixer.quit()
            pygame.mixer.init(SR, -16, 1, buffer)
        pygame.mixer.set_num_channels(32)
        self.low, self.high = low, high
        self.cache: dict[str, dict[int, tuple]] = {}
        self.playing: dict[int, tuple] = {}     # midi -> (channel, array, start)
        self.fading: list[tuple] = []           # (array, start, fade_start, fade_len)
        self._render_lock = threading.Lock()
        self._ensure(self.instrument.key)
        # Render the other instruments in the background so switching is instant.
        # ~20 MB of 16-bit audio per instrument, ~120 MB for all six.
        threading.Thread(target=self._prerender_all, daemon=True).start()

    def _prerender_all(self):
        for key in INSTRUMENTS:
            self._ensure(key)

    def _ensure(self, key):
        with self._render_lock:
            if key in self.cache:
                return
            inst = INSTRUMENTS[key]
            bank = {}
            for m in range(self.low, self.high + 1):
                # piano/bell/pluck ring out naturally; organ/flute/robot hold steady
                arr = render_note(inst, m, hold=self.HOLD, tail=0.25, velocity=0.9)
                arr = arr * 0.33      # headroom: pygame sums channels and clamps
                pcm = (arr * 32767).astype(np.int16)
                bank[m] = (self.pg.mixer.Sound(buffer=pcm.tobytes()), pcm)
            self.cache[key] = bank

    def set_instrument(self, key):
        super().set_instrument(key)
        self._ensure(key)

    def note_on(self, midi, velocity=0.9):
        midi = max(self.low, min(self.high, midi))
        self.note_off(midi)
        snd, arr = self.cache[self.instrument.key][midi]
        ch = snd.play()
        if ch is not None:
            ch.set_volume(velocity / 0.9 if velocity < 0.9 else 1.0)
        self.playing[midi] = (ch, arr, time.perf_counter())

    def note_off(self, midi):
        item = self.playing.pop(midi, None)
        if not item:
            return
        ch, arr, start = item
        fade_ms = int(max(40, self.instrument.release * 1000 * 3))
        if ch is not None:
            ch.fadeout(fade_ms)
        self.fading.append((arr, start, time.perf_counter(), fade_ms / 1000))

    def scope(self, n=1024):
        now = time.perf_counter()
        mix = np.zeros(n, np.float32)
        k16 = 1 / 32767
        for arr, start in [(a, s) for (_, a, s) in self.playing.values()]:
            off = int((now - start) * SR)
            seg = arr[off:off + n]
            mix[: len(seg)] += seg * k16
        keep = []
        for arr, start, fstart, flen in self.fading:
            k = 1.0 - (now - fstart) / flen
            if k <= 0:
                continue
            keep.append((arr, start, fstart, flen))
            off = int((now - start) * SR)
            seg = arr[off:off + n]
            mix[: len(seg)] += seg * (k * k16)
        self.fading = keep
        return mix

    def close(self):
        self.pg.mixer.quit()


def make_engine(kind: str = "auto", instrument: str = "piano", **kw) -> BaseEngine:
    if kind in ("live", "auto"):
        try:
            eng = LiveEngine(instrument, **{k: v for k, v in kw.items()
                                            if k in ("blocksize", "device", "latency") and v is not None})
            import sounddevice as sd
            dev = sd.query_devices(eng.stream.device)
            print(f"[audio] live engine on '{dev['name']}' "
                  f"(latency {eng.stream.latency * 1000:.0f} ms)", flush=True)
            return eng
        except Exception as e:  # no PortAudio, no device, etc.
            if kind == "live":
                raise
            print(f"[audio] live engine unavailable ({e}); trying sampled engine", flush=True)
    if kind in ("sampled", "auto"):
        try:
            eng = SampledEngine(instrument)
            print(f"[audio] sampled engine, mixer {eng.pg.mixer.get_init()}", flush=True)
            return eng
        except Exception as e:
            if kind == "sampled":
                raise
            print(f"[audio] sampled engine unavailable ({e}); running SILENT", flush=True)
    return NullEngine(instrument)
