"""Looper: lengths, overdub alignment, reverse/half, clearing; WAV recorder."""
import wave

import numpy as np

from studio.looper import SR, Looper, WavRecorder


def feed(lp, live, block=512):
    out = []
    for i in range(0, live.shape[1], block):
        out.append(lp.process(live[:, i:i + block]))
    return np.concatenate(out, axis=1)


def clicks(n, every):
    x = np.zeros((2, n), np.float32)
    x[:, ::every] = 1.0
    return x


def test_first_recording_sets_length_and_plays_back():
    lp = Looper()
    lp.rec(0)
    feed(lp, clicks(SR, SR // 4))              # one second, 4 clicks
    lp.rec(0)
    assert lp.length == SR
    out = feed(lp, np.zeros((2, 2 * SR), np.float32))
    hits = np.flatnonzero(out[0] > 0.5)
    assert len(hits) == 8                      # 4 clicks, twice round
    assert set(np.diff(hits)) == {SR // 4}


def test_overdub_lines_up_with_the_loop():
    lp = Looper()
    lp.rec(0)
    feed(lp, np.zeros((2, SR), np.float32))
    lp.rec(0)
    feed(lp, np.zeros((2, 1000), np.float32))  # loop is now 1000 samples in
    lp.rec(1)
    x = np.zeros((2, SR), np.float32)
    x[:, 500] = 1.0                            # a click 1500 samples into the loop
    feed(lp, x)
    lp.rec(1)
    assert lp.layers[1].data[0, 1500] == 1.0


def test_reverse_and_half_speed():
    lp = Looper()
    lp.rec(0)
    ramp = np.tile(np.linspace(0, 1, SR, dtype=np.float32), (2, 1))
    feed(lp, ramp)
    lp.rec(0)
    lp.layers[0].volume = 1.0
    lp.layers[0].reverse = True
    out = feed(lp, np.zeros((2, SR), np.float32))
    assert out[0, 10] > 0.99 and out[0, -10] < 0.01     # plays the ramp backwards
    lp.layers[0].reverse = False
    lp.layers[0].half = True
    lp.t = 0
    out = feed(lp, np.zeros((2, 2 * SR), np.float32))
    assert abs(out[0, SR] - 0.5) < 0.01                 # halfway through after 1 s: half speed


def test_too_short_is_ignored_and_clear_resets():
    lp = Looper()
    lp.rec(2)
    feed(lp, np.zeros((2, 1000), np.float32))
    lp.rec(2)
    assert lp.length is None and lp.layers[2].data is None
    lp.rec(0); feed(lp, np.zeros((2, SR), np.float32)); lp.rec(0)
    lp.rec(1)
    lp.clear(0); lp.clear(1)
    assert lp.length is None


def test_wav_recorder(tmp_path):
    r = WavRecorder()
    path = tmp_path / "take.wav"
    r.start(path)
    for _ in range(10):
        r.push(np.full((2, 480), 0.5, np.float32))
    r.flush()
    r.stop()
    with wave.open(str(path)) as w:
        assert w.getnchannels() == 2 and w.getframerate() == SR and w.getnframes() == 4800
