"""
The sequencer's clock and sound, running inside the audio callback.

Where should a sequencer keep time? Not in the screen-drawing loop: that
runs about 60 times a second and wobbles by milliseconds, and rhythm needs
better than that. Here the clock is the sound card itself. Audio goes out at
exactly 48,000 samples a second, so we count samples:

    one step = 48000 * 60 / bpm / 4 samples     (a step is a 16th note)
    at 120 bpm that is 6000 samples = 125 ms

Every time the sound card asks for the next block of audio, the sequencer
checks whether a step starts inside that block, and if so starts the sounds
at exactly that sample. Every hit lands on the right sample, whatever the
screen is doing. This is how hardware sequencers and DAWs do it.

Swing delays every second step a little (long-short, long-short), which
turns a stiff beat into a shuffle.

The screen still needs to know which step you're *hearing*. The sound card
plays each block a few tens of milliseconds after we compute it (the output
latency), so each step is stamped with the moment it will actually come out
of the speaker, and the screen lights it up at that moment.

Sequencer      the clock, voices and mixer; no audio device, so it can be tested
SeqEngine      runs a Sequencer in its own process with a sound card (like the piano)
SilentEngine   runs a Sequencer in-process with no sound (screenshots, tests, no device)
"""

from __future__ import annotations

import threading
import time
import traceback

import numpy as np

from piano.synth import INSTRUMENTS, Instrument, Voice
from . import drums

SR = 48000
GATE = {"bass": 0.6, "lead": 0.8}             # how long a note is held, in steps
GAIN = {"kick": 0.9, "snare": 0.7, "hat": 0.45, "clap": 0.6, "bass": 0.8, "lead": 0.55}
MASTER = 0.55

# extra synth sounds for the sequencer (the rest come from the piano app)
SEQ_INSTRUMENTS = {
    "bass": Instrument("bass", "Bass", "table", attack=0.003, decay=0.2, sustain=0.35,
                       release=0.04, shape="saw", shape2="triangle", morph=0.09, gain=1.0),
}


def instrument(key: str):
    return SEQ_INSTRUMENTS.get(key) or INSTRUMENTS.get(key) or INSTRUMENTS["pluck"]


def prewarm():
    """Build drums and wavetables before playing (doing it mid-song could cause a dropout)."""
    for k in drums.KINDS:
        drums.render(k)
    for key in ("bass", "robot", "organ"):
        for m in range(30, 58):
            Voice(instrument(key), m)
    for key in ("pluck", "bell", "flute", "piano", "robot"):
        for m in range(55, 86):
            Voice(instrument(key), m)


class Sequencer:
    RING = 16      # how many recent (heard-at time, step) stamps are kept for the screen

    def __init__(self):
        self.pattern = None
        self.playing = False
        self.frame = 0                 # samples rendered since start
        self.step = 0                  # the next step to play
        self.next_frame = 0            # when that step starts
        self.voices: list[list] = []   # [voice, offset in block, gate samples left, track]
        self.choke: dict[int, object] = {}   # track -> its sounding voice (one at a time)
        self.gain = 1.0

    # ------------------------------------------------------------ control
    def set_pattern(self, d: dict):
        self.pattern = d

    def play(self):
        self.playing = True
        self.step = 0
        self.next_frame = self.frame

    def stop(self):
        self.playing = False
        for v in self.voices:
            v[0].fast_release()

    def step_frames(self, i: int) -> float:
        base = SR * 60.0 / self.pattern["bpm"] / 4
        sw = self.pattern.get("swing", 0.0)
        return base * (1 + sw) if i % 2 == 0 else base * (1 - sw)

    def hit(self, track: int, midi, offset: int = 0, gate_steps: float | None = None):
        """Start a sound on `track` at `offset` samples into the current block."""
        t = self.pattern["tracks"][track]
        if t["kind"] == "drum":
            v = drums.OneShot(drums.render(t["name"]), GAIN[t["name"]])
            gate = None
        else:
            v = Voice(instrument(t["sound"]), int(midi), GAIN[t["name"]])
            g = gate_steps if gate_steps is not None else GATE[t["name"]]
            gate = int(g * self.step_frames(0))
        old = self.choke.get(track)
        if old is not None:
            old.fast_release()       # one sound per track at a time, like a real drum machine
        self.choke[track] = v
        self.voices.append([v, offset, gate, track])

    # ------------------------------------------------------------ audio
    def render(self, frames: int):
        """Next `frames` samples. Returns (mono audio, [(offset, step), ...])."""
        played = []
        if self.playing and self.pattern:
            end = self.frame + frames
            while self.next_frame < end:
                off = max(0, int(round(self.next_frame - self.frame)))
                for ti, t in enumerate(self.pattern["tracks"]):
                    s = t["steps"][self.step]
                    if s and not t["mute"]:
                        self.hit(ti, s, off)
                played.append((off, self.step))
                self.next_frame += self.step_frames(self.step)
                self.step = (self.step + 1) % self.pattern["length"]
        mix = np.zeros(frames, np.float32)
        keep = []
        for entry in self.voices:
            v, off, gate, _ = entry
            n = frames - off
            if gate is not None and gate < n:        # the note ends inside this block
                held = v.render(gate) if gate > 0 else np.zeros(0, np.float32)
                v.release()
                sig = np.concatenate([held, v.render(n - gate)])
                entry[2] = None
            else:
                sig = v.render(n)
                if gate is not None:
                    entry[2] = gate - n
            mix[off:] += sig
            entry[1] = 0
            if not v.done:
                keep.append(entry)
        self.voices = keep
        self.frame += frames
        return np.tanh(mix * MASTER) * self.gain, played


# ------------------------------------------------------------------ process engine

def _audio_process(conn, shared_buf, blocksize, device, latency):
    import sys

    import sounddevice as sd

    sys.setswitchinterval(0.001)
    shared = np.frombuffer(shared_buf, dtype=np.float64)
    prewarm()
    seq = Sequencer()
    lock = threading.Lock()

    out_latency = [0.05]                      # replaced by the stream's real latency below

    def callback(outdata, frames, time_info, status):
        t0 = time.perf_counter()
        if status.output_underflow:
            shared[1] += 1
        try:
            with lock:
                out, played = seq.render(frames)
        except Exception:
            # Never let one bad block kill the stream (that freezes everything):
            # play silence for this block, log what happened, carry on.
            traceback.print_exc()
            shared[5] += 1
            out, played = np.zeros(frames, np.float32), []
            with lock:
                seq.voices.clear()
                seq.choke.clear()
        outdata[:, 0] = out
        outdata[:, 1] = out
        # When will this block actually come out of the speaker? Some audio
        # systems report these times as 0 or in another clock, so only trust
        # an answer that looks sensible; otherwise use the stream's latency.
        try:
            ahead = time_info.outputBufferDacTime - time_info.currentTime
        except AttributeError:
            ahead = -1
        if not (0.0 <= ahead <= 0.5) or time_info.currentTime <= 0:
            ahead = out_latency[0]
        heard = t0 + ahead
        for off, step in played:
            _stamp(shared, heard + off / SR, step)
        shared[0] += 1
        shared[3] = 1.0 if seq.playing else 0.0
        shared[2] = 0.9 * shared[2] + 0.1 * ((time.perf_counter() - t0) / (frames / SR))

    try:
        stream = sd.OutputStream(samplerate=SR, channels=2, dtype="float32", blocksize=blocksize,
                                 latency=latency, callback=callback, device=device)
        stream.start()
        out_latency[0] = float(stream.latency)
        name = sd.query_devices(stream.device)["name"]
    except Exception as e:
        conn.send(("error", f"{type(e).__name__}: {e}"))
        return
    conn.send(("ready", name, stream.latency))
    while True:
        try:
            msg = conn.recv()
        except (EOFError, OSError):
            break
        cmd = msg[0]
        if cmd == "quit":
            break
        with lock:
            _apply(seq, msg)
    stream.stop()
    stream.close()


def _apply(seq: Sequencer, msg):
    cmd = msg[0]
    if cmd == "pattern":
        seq.set_pattern(msg[1])
    elif cmd == "play":
        seq.play()
    elif cmd == "stop":
        seq.stop()
    elif cmd == "hit":
        if seq.pattern:
            seq.hit(msg[1], msg[2], 0, gate_steps=1.5)
    elif cmd == "vol":
        seq.gain = float(msg[1])


def _stamp(shared, heard_at, step):
    i = int(shared[4]) % Sequencer.RING
    shared[8 + 2 * i] = heard_at
    shared[9 + 2 * i] = step
    shared[4] = i + 1


class _Base:
    """What the screen needs: send commands, and ask which step is sounding now."""

    def __init__(self):
        self.shared = np.zeros(8 + 2 * Sequencer.RING, np.float64)

    def heard_step(self, now: float | None = None):
        """(step, seconds since it started) for the step coming out of the speaker now."""
        now = time.perf_counter() if now is None else now
        ring = self.shared[8:8 + 2 * Sequencer.RING].reshape(-1, 2)
        stamped = ring[ring[:, 0] > 0]
        if len(stamped) and stamped[:, 0].min() > now + 1.0:
            now = stamped[:, 0].max()        # clock mismatch: show the newest step
        past = stamped[stamped[:, 0] <= now]
        if not len(past):
            return None, 0.0
        i = int(np.argmax(past[:, 0]))
        return int(past[i, 1]), now - float(past[i, 0])

    @property
    def errors(self):
        return int(self.shared[5])

    @property
    def xruns(self):
        return int(self.shared[1])

    @property
    def cpu(self):
        return float(self.shared[2])


class SeqEngine(_Base):
    name = "live"

    def __init__(self, blocksize=512, device=None, latency="high"):
        import multiprocessing as mp

        ctx = mp.get_context("spawn")
        self._buf = ctx.RawArray("d", 8 + 2 * Sequencer.RING)
        self.shared = np.frombuffer(self._buf, dtype=np.float64)
        self.conn, child = ctx.Pipe()
        self.proc = ctx.Process(target=_audio_process, daemon=True, name="steps-audio",
                                args=(child, self._buf, blocksize, device, latency))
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
            raise RuntimeError(msg[1])
        _, self.device_name, self.latency = msg

    def send(self, *msg):
        try:
            self.conn.send(msg)
        except (BrokenPipeError, OSError):
            pass

    def close(self):
        self.send("quit")
        self.proc.join(2)
        if self.proc.is_alive():
            self.proc.terminate()


class SilentEngine(_Base):
    """Same sequencer, no sound card: the screen's own clock drives it."""
    name = "silent"

    def __init__(self):
        super().__init__()
        prewarm_drums_only()
        self.seq = Sequencer()
        self._last = time.perf_counter()

    def send(self, *msg):
        _apply(self.seq, msg)

    def poll(self):
        now = time.perf_counter()
        frames = int(min(0.1, now - self._last) * SR)
        if frames <= 0:
            return
        self._last += frames / SR
        _, played = self.seq.render(frames)
        for off, step in played:
            _stamp(self.shared, now + off / SR - frames / SR, step)
        self.shared[3] = 1.0 if self.seq.playing else 0.0

    def close(self):
        pass


def prewarm_drums_only():
    for k in drums.KINDS:
        drums.render(k)


def make_engine(kind="auto", **kw):
    if kind in ("auto", "live"):
        try:
            e = SeqEngine(**{k: v for k, v in kw.items() if v is not None})
            print(f"[audio] sequencer engine on '{e.device_name}' "
                  f"(latency {e.latency * 1000:.0f} ms)", flush=True)
            return e
        except Exception as e:
            if kind == "live":
                raise
            print(f"[audio] no sound ({e}); running silent", flush=True)
    return SilentEngine()
