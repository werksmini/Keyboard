"""Run with:  python3 -m pytest -q"""
import numpy as np
import pytest

from piano.songs import SONGS, parse
from piano.synth import INSTRUMENTS, SR, Voice, midi_to_freq, render_note


def fundamental_cents(sig, midi):
    seg = sig[4800:4800 + 32768].astype(float)
    spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 8 * len(seg)))
    f = np.fft.rfftfreq(8 * len(seg), 1 / SR)
    f0 = midi_to_freq(midi)
    w = (f > f0 * 0.94) & (f < f0 * 1.06)
    return 1200 * np.log2(f[w][np.argmax(spec[w])] / f0)


@pytest.mark.parametrize("inst", list(INSTRUMENTS))
@pytest.mark.parametrize("midi", [48, 60, 69, 84, 96])
def test_in_tune_and_sane(inst, midi):
    sig = render_note(INSTRUMENTS[inst], midi, hold=1.0)
    assert np.isfinite(sig).all()
    assert np.abs(sig).max() <= 1.0
    assert abs(fundamental_cents(sig, midi)) < 5


def test_voice_finishes_after_release():
    v = Voice(INSTRUMENTS["organ"], 60)
    v.render(SR // 2)
    v.release()
    for _ in range(200):
        v.render(256)
        if v.done:
            break
    assert v.done


def test_live_render_is_fast_enough():
    import time
    voices = [Voice(INSTRUMENTS[k], 60 + i) for i, k in enumerate(list(INSTRUMENTS) * 2)]
    t = time.perf_counter()
    for _ in range(50):
        for v in voices:
            v.render(256)
    per_block = (time.perf_counter() - t) / 50
    assert per_block < 256 / SR   # must beat real time, with room to spare on a Pi


def test_songs_parse():
    assert parse("C4 D#4:2 Bb3:0.5") == [(60, 1.0), (63, 2.0), (58, 0.5)]
    for s in SONGS:
        assert all(48 <= m <= 84 for m, _ in s["notes"])
