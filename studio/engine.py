"""
The studio's audio: keyboard voices -> pedalboard -> looper -> out (and to a WAV).

    voices ──► pedal chain ──► live ──┬──────────────► + ──► speakers
                                      └──► looper ──► loops ┘   └──► recorder

Like the piano and Steps, it runs in its own process so the screen can
never hold up the sound. The app sends small messages; the audio process
writes a few numbers back into shared memory (levels, loop position, ...).
"""

from __future__ import annotations

import threading
import time
import traceback

import numpy as np

from . import sources as S
from .fx import Chain
from .looper import LAYERS, Looper, WavRecorder

SR = 48000
MAX_VOICES = 12          # notes sounding at once (the oldest fade out quickly)
MASTER = 0.5

# shared memory layout (float64)
BLOCKS, XRUNS, LOAD, PEAK_L, PEAK_R, LOOP_LEN, LOOP_POS, FIRST_LEN, REC_FRAMES, ERRORS = range(10)
LAYER0 = 12        # per layer: has data, recording, level, muted
SCOPE0 = 32
SCOPE_N = 1024
SHARED_N = SCOPE0 + SCOPE_N


class Studio:
    """Everything that makes sound. No audio device here, so it can be tested directly."""

    def __init__(self, shared=None):
        self.key = "pad"
        self.inst = S.build("pad", None)
        self.voices: dict[int, object] = {}
        self.fading: list = []
        self.chain = Chain()
        self.looper = Looper()
        self.recorder = WavRecorder()
        self.gain = 0.9
        self.shared = shared if shared is not None else np.zeros(SHARED_N)

    # ------------------------------------------------------------ commands
    def apply(self, msg):
        cmd = msg[0]
        if cmd == "on":
            _, midi, vel = msg
            old = self.voices.pop(midi, None)
            if old:
                old.release()
                self.fading.append(old)
            self.voices[midi] = S.voice(self.key, self.inst, midi, vel)
            total = len(self.voices) + len(self.fading)
            for v in self.fading[: max(0, total - MAX_VOICES)]:
                v.fast_release()
        elif cmd == "off":
            v = self.voices.pop(msg[1], None)
            if v:
                v.release()
                self.fading.append(v)
        elif cmd == "panic":
            for v in list(self.voices.values()) + self.fading:
                v.fast_release()
            self.fading += list(self.voices.values())
            self.voices.clear()
        elif cmd == "inst":
            _, key, values = msg
            self.key = key
            self.inst = S.build(key, values)
        elif cmd == "pedal":
            _, key, params, chips, on = msg
            self.chain.pedals[key].set(params, chips, on)
        elif cmd == "order":
            self.chain.set_order(msg[1])
        elif cmd == "loop":
            _, what, i, val = msg
            lp = self.looper
            if what == "rec":
                lp.rec(i)
            elif what == "clear":
                lp.clear(i)
            elif what == "clear_all":
                lp.clear_all()
            elif what in ("mute", "reverse", "half"):
                setattr(lp.layers[i], what, bool(val))
            elif what == "volume":
                lp.layers[i].volume = float(val)
            elif what == "fade":
                lp.layers[i].fade = float(val)
        elif cmd == "record":
            if msg[1]:
                self.recorder.start(msg[1])
            else:
                self.recorder.stop()
        elif cmd == "vol":
            self.gain = float(msg[1])

    # ------------------------------------------------------------ audio
    def render(self, n: int) -> np.ndarray:
        dry = np.zeros((2, n), np.float32)
        for v in self.voices.values():
            dry += v.render(n)
        keep = []
        for v in self.fading:
            dry += v.render(n)
            if not v.done:
                keep.append(v)
        self.fading = keep
        live = self.chain.process(dry * MASTER)
        loops = self.looper.process(live)
        out = np.tanh((live + loops) * self.gain).astype(np.float32)
        self.recorder.push(out)
        self._report(out)
        return out

    def _report(self, out):
        sh, lp = self.shared, self.looper
        sh[PEAK_L] = max(sh[PEAK_L] * 0.9, float(np.abs(out[0]).max()))
        sh[PEAK_R] = max(sh[PEAK_R] * 0.9, float(np.abs(out[1]).max()))
        sh[LOOP_LEN] = lp.length or 0
        sh[LOOP_POS] = lp.position()
        sh[FIRST_LEN] = sum(c.shape[1] for c in lp.first) if lp.first is not None else -1
        sh[REC_FRAMES] = self.recorder.frames if self.recorder.active else -1
        for i, layer in enumerate(lp.layers):
            b = LAYER0 + 4 * i
            sh[b] = 1.0 if layer.data is not None else 0.0
            sh[b + 1] = 1.0 if (layer.rec or lp.first_layer == i) else 0.0
            sh[b + 2] = layer.level
            sh[b + 3] = 1.0 if layer.mute else 0.0
        m = out.mean(axis=0)
        k = min(len(m), SCOPE_N)
        sc = sh[SCOPE0:SCOPE0 + SCOPE_N]
        sc[:-k] = sc[k:]
        sc[-k:] = m[-k:]


def _audio_process(conn, shared_buf, blocksize, device, latency):
    import sys

    import sounddevice as sd

    from piano.synth import prewarm

    sys.setswitchinterval(0.001)
    shared = np.frombuffer(shared_buf, dtype=np.float64)
    prewarm(36, 96)
    studio = Studio(shared)
    lock = threading.Lock()

    def callback(outdata, frames, time_info, status):
        t0 = time.perf_counter()
        if status.output_underflow:
            shared[XRUNS] += 1
        try:
            with lock:
                out = studio.render(frames)
        except Exception:
            traceback.print_exc()
            shared[ERRORS] += 1
            out = np.zeros((2, frames), np.float32)
        outdata[:] = out.T
        shared[BLOCKS] += 1
        shared[LOAD] = 0.9 * shared[LOAD] + 0.1 * ((time.perf_counter() - t0) / (frames / SR))

    try:
        stream = sd.OutputStream(samplerate=SR, channels=2, dtype="float32", blocksize=blocksize,
                                 latency=latency, callback=callback, device=device)
        stream.start()
        name = sd.query_devices(stream.device)["name"]
    except Exception as e:
        conn.send(("error", f"{type(e).__name__}: {e}"))
        return
    conn.send(("ready", name, stream.latency))
    while True:
        try:
            if conn.poll(0.25):
                msg = conn.recv()
                if msg[0] == "quit":
                    break
                with lock:
                    studio.apply(msg)
        except (EOFError, OSError):
            break
        studio.recorder.flush()           # slow disk writing happens here, not in the callback
    with lock:
        studio.recorder.stop()
    stream.stop()
    stream.close()


class StudioEngine:
    name = "live"

    def __init__(self, blocksize=1024, device=None, latency="high"):
        import multiprocessing as mp

        ctx = mp.get_context("spawn")
        self._buf = ctx.RawArray("d", SHARED_N)
        self.shared = np.frombuffer(self._buf, dtype=np.float64)
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=_audio_process, daemon=True, name="studio-audio",
                                args=(child, self._buf, blocksize, device, latency))
        self.proc.start()
        child.close()
        if not self.conn.poll(40):
            self.proc.terminate()
            raise RuntimeError("audio process did not start within 40 s")
        try:
            msg = self.conn.recv()
        except EOFError:
            raise RuntimeError("audio process exited during start-up") from None
        if msg[0] == "error":
            raise RuntimeError(msg[1])
        _, self.device_name, self.latency = msg

    def send(self, *msg):
        try:
            self.conn.send(msg)
        except (BrokenPipeError, OSError):
            pass

    def poll(self):
        pass

    def close(self):
        self.send("quit")
        self.proc.join(3)
        if self.proc.is_alive():
            self.proc.terminate()


class SilentEngine:
    """The same studio without a sound card (screenshots, tests, no device)."""
    name = "silent"

    def __init__(self):
        self.shared = np.zeros(SHARED_N)
        self.studio = Studio(self.shared)
        self._last = time.perf_counter()

    def send(self, *msg):
        self.studio.apply(msg)

    def poll(self):
        now = time.perf_counter()
        n = int(min(0.1, now - self._last) * SR)
        if n > 0:
            self._last += n / SR
            self.studio.render(n)
            self.studio.recorder.flush()

    def close(self):
        self.studio.recorder.stop()


def make_engine(kind="auto", **kw):
    if kind in ("auto", "live"):
        try:
            e = StudioEngine(**{k: v for k, v in kw.items() if v is not None})
            print(f"[audio] studio engine on '{e.device_name}' (latency {e.latency * 1000:.0f} ms)",
                  flush=True)
            return e
        except Exception as e:
            if kind == "live":
                raise
            print(f"[audio] no sound ({e}); running silent", flush=True)
    return SilentEngine()
