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

import threading
import time
from collections import deque

import numpy as np

from . import mods as M
from .samples import make_voice, resolve
from .synth import SR, soft_clip

MASTER = 0.32       # headroom: several voices summed, then soft-clipped
MAX_VOICES = 14


class BaseEngine:
    name = "base"

    def __init__(self, instrument: str = "piano"):
        self._scope = np.zeros(4096, dtype=np.float32)
        self.gain = 1.0
        self.set_instrument(instrument)

    def set_instrument(self, key: str, mods: dict | None = None):
        """Choose an instrument; `mods` are its knob positions (see mods.py)."""
        self.key = key
        self.mods = mods
        self.instrument = M.apply(resolve(key), mods)

    def set_volume(self, gain: float):
        self.gain = gain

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
        self.voices: dict = {}
        self.fading: list = []
        self._last = time.perf_counter()

    def note_on(self, midi, velocity=0.9):
        if midi in self.voices:
            self.fading.append(self.voices.pop(midi))
        self.voices[midi] = make_voice(self.instrument, midi, velocity)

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


class _Synth:
    """
    The real-time synth: a set of voices mixed inside the sound card callback.
    Runs inside the audio process (see LiveEngine below).
    """

    def __init__(self, instrument, scope, stats):
        self.instrument = resolve(instrument)
        self.gain = 1.0
        self.lock = threading.Lock()
        self.held: dict = {}
        self.voices: deque = deque()
        self.scope = scope          # shared with the app: last 4096 samples
        self.stats = stats          # shared with the app: [blocks, xruns, load, peak]

    def note_on(self, midi, velocity):
        v = make_voice(self.instrument, midi, velocity)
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
                old_v.fast_release()

    def note_off(self, midi):
        with self.lock:
            v = self.held.pop(midi, None)
            if v:
                v.release()

    def callback(self, outdata, frames, time_info, status):
        t0 = time.perf_counter()
        st = self.stats
        if status.output_underflow:
            st[1] += 1
        with self.lock:
            active = [v for v in self.voices if not v.done]
            self.voices = deque(active)
        mix = np.zeros(frames, np.float32)
        for v in active:
            mix += v.render(frames)
        out = soft_clip(mix * MASTER) * self.gain
        outdata[:, 0] = out
        outdata[:, 1] = out
        sc = self.scope
        if frames >= len(sc):
            sc[:] = out[-len(sc):]
        else:
            sc[:-frames] = sc[frames:]
            sc[-frames:] = out
        st[0] += 1
        st[3] = max(st[3], float(np.abs(out).max()))
        # fraction of the block's time budget we used - shown with --audio-debug
        st[2] = 0.9 * st[2] + 0.1 * ((time.perf_counter() - t0) / (frames / SR))


def _audio_process(conn, scope_buf, stats_buf, instrument, blocksize, device, latency):
    """
    Entry point of the separate audio process.

    Why a separate process? Python runs one thread at a time per process. With
    the synth in a thread next to the drawing code, every small NumPy step in
    the audio callback had to wait for the drawing thread to hand Python back.
    On a Pi those waits added up to more than a whole audio block, so the sound
    dropped out. A second process has its own Python, so drawing never blocks it.
    """
    import sys

    import sounddevice as sd

    from .synth import prewarm

    sys.setswitchinterval(0.001)
    scope = np.frombuffer(scope_buf, dtype=np.float32)
    stats = np.frombuffer(stats_buf, dtype=np.float64)
    prewarm()
    synth = _Synth(instrument, scope, stats)
    try:
        stream = sd.OutputStream(samplerate=SR, channels=2, dtype="float32",
                                 blocksize=blocksize, latency=latency,
                                 callback=synth.callback, device=device)
        stream.start()
        name = sd.query_devices(stream.device)["name"]
    except Exception as e:
        conn.send(("error", f"{type(e).__name__}: {e}"))
        return
    conn.send(("ready", name, stream.latency))
    while True:
        try:
            msg = conn.recv()        # sleeps (without holding Python) until a message
        except (EOFError, OSError):  # the app went away
            break
        cmd = msg[0]
        if cmd == "on":
            synth.note_on(msg[1], msg[2])
        elif cmd == "off":
            synth.note_off(msg[1])
        elif cmd == "inst":
            # loads a sample library if needed, then applies the knobs
            synth.instrument = M.apply(resolve(msg[1]), msg[2] if len(msg) > 2 else None)
        elif cmd == "vol":
            synth.gain = float(msg[1])
        elif cmd == "quit":
            break
    stream.stop()
    stream.close()


class LiveEngine(BaseEngine):
    """Real-time synthesis in a separate process; the app sends it note messages."""
    name = "live"

    def __init__(self, instrument="piano", blocksize: int = 1024, device=None, latency="high"):
        self.key = instrument
        self.gain = 1.0
        import multiprocessing as mp

        ctx = mp.get_context("spawn")       # a clean new Python, not a copy of this one
        self._scope_buf = ctx.RawArray("f", 4096)
        self._stats_buf = ctx.RawArray("d", 4)
        self._scope_view = np.frombuffer(self._scope_buf, dtype=np.float32)
        self._stats = np.frombuffer(self._stats_buf, dtype=np.float64)
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=_audio_process, daemon=True, name="keyboard-audio",
                                args=(child, self._scope_buf, self._stats_buf, instrument,
                                      blocksize, device, latency))
        self.proc.start()
        child.close()
        if not self.conn.poll(30):
            self.proc.terminate()
            raise RuntimeError("audio process did not start within 30 s")
        try:
            msg = self.conn.recv()
        except EOFError:
            raise RuntimeError("audio process exited during start-up") from None
        if msg[0] == "error":
            self.proc.join(1)
            raise RuntimeError(msg[1])
        _, self.device_name, self.latency = msg

    def _send(self, *msg):
        try:
            self.conn.send(msg)
        except (BrokenPipeError, OSError):
            pass

    def note_on(self, midi, velocity=0.9):
        self._send("on", midi, velocity)

    def note_off(self, midi):
        self._send("off", midi)

    def set_instrument(self, key, mods=None):
        # the audio process loads the sound and applies the knobs; the app only needs the name
        self.key = key
        self.mods = mods
        self._send("inst", key, mods)

    def set_volume(self, gain):
        self.gain = gain
        self._send("vol", gain)

    def scope(self, n=1024):
        return self._scope_view[-n:].copy()

    # stats for --audio-debug and the F3 overlay
    callbacks = property(lambda self: int(self._stats[0]))
    xruns = property(lambda self: int(self._stats[1]))
    cpu = property(lambda self: float(self._stats[2]))

    @property
    def peak(self):
        return float(self._stats[3])

    @peak.setter
    def peak(self, value):
        self._stats[3] = value

    def close(self):
        self._send("quit")
        self.proc.join(2)
        if self.proc.is_alive():
            self.proc.terminate()


class SampledEngine(BaseEngine):
    name = "sampled"
    HOLD = 4.0      # seconds of sound rendered per note

    def __init__(self, instrument="piano", low=36, high=96, buffer=256):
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
        super().__init__(instrument)        # renders the first instrument
        # Render the other instruments in the background so switching is instant.
        # ~20 MB of 16-bit audio per instrument, ~120 MB for all six.
        threading.Thread(target=self._prerender_all, daemon=True).start()

    def _prerender_all(self):
        from .synth import INSTRUMENTS
        for key in INSTRUMENTS:
            self._ensure(key)

    @staticmethod
    def _cache_key(key, mods):
        return (key, tuple(sorted((mods or {}).items())))

    def _ensure(self, key, mods=None):
        ck = self._cache_key(key, mods)
        with self._render_lock:
            if ck in self.cache:
                return
            inst = M.apply(resolve(key), mods)
            bank = {}
            for m in range(self.low, self.high + 1):
                # piano/bell/pluck ring out naturally; organ/flute/robot hold steady
                v = make_voice(inst, m, 0.9)
                arr = np.concatenate([v.render(int(self.HOLD * SR)),
                                      (v.release(), v.render(int(0.25 * SR)))[1]])
                arr = arr * 0.33      # headroom: pygame sums channels and clamps
                pcm = (arr * 32767).astype(np.int16)
                bank[m] = (self.pg.mixer.Sound(buffer=pcm.tobytes()), pcm)
            self.cache[ck] = bank
            # keep memory bounded: drop old knob variations, keep the defaults
            extra = [k for k in self.cache if k[1] and k != ck]
            for k in extra[:-2]:
                del self.cache[k]

    def set_instrument(self, key, mods=None):
        ck = self._cache_key(key, mods)
        if ck not in self.cache and self._cache_key(key, None) in self.cache:
            # Re-rendering every note takes a moment: keep playing the current
            # sound and switch when the new one is ready (latest request wins).
            self._wanted = ck

            def work():
                time.sleep(0.25)                # wait for the knob to stop moving
                if self._wanted != ck:
                    return
                self._ensure(key, mods)
                if self._wanted == ck:
                    self.key, self.mods, self._active = key, mods, ck
            threading.Thread(target=work, daemon=True).start()
            return
        self._ensure(key, mods)
        self._wanted = ck
        self._active = ck
        super().set_instrument(key, mods)

    def note_on(self, midi, velocity=0.9):
        midi = max(self.low, min(self.high, midi))
        self.note_off(midi)
        snd, arr = self.cache[getattr(self, "_active", self._cache_key(self.key, None))][midi]
        ch = snd.play()
        if ch is not None:
            ch.set_volume(min(1.0, velocity / 0.9) * self.gain)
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
            print(f"[audio] live engine (own process) on '{eng.device_name}' "
                  f"(latency {eng.latency * 1000:.0f} ms)", flush=True)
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
