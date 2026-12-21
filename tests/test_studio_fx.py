"""Studio pedals: stable, finite, tails decay, freeze holds, fast enough."""
import time

import numpy as np
import pytest

from studio.fx import CHUNK, PEDALS, SR, Chain, Cloud, Reverb, Tape


def burst(n=SR // 4):
    t = np.arange(n) / SR
    x = (np.sin(2 * np.pi * 330 * t) * np.exp(-t * 8)).astype(np.float32)
    return np.stack([x, x])


def run(pedal, seconds, first=None, block=512):
    outs = []
    total = int(seconds * SR)
    src = first if first is not None else np.zeros((2, 0), np.float32)
    for i in range(0, total, block):
        chunk = np.zeros((2, block), np.float32)
        seg = src[:, i:i + block]
        chunk[:, :seg.shape[1]] = seg
        outs.append(pedal.process(chunk))
    return np.concatenate(outs, axis=1)


@pytest.mark.parametrize("key", list(PEDALS))
@pytest.mark.parametrize("block", [256, 1024, 2048])
def test_pedals_are_finite_and_bounded(key, block):
    p = PEDALS[key]()
    for k in p.p:
        p.p[k] = 1.0                 # every knob all the way up
    out = run(p, 4, burst(), block)
    assert np.isfinite(out).all()
    assert np.abs(out).max() < 4.0


@pytest.mark.parametrize("key", ["tape", "reverb"])
def test_tails_die_away(key):
    p = PEDALS[key]()
    out = run(p, 14, burst())
    early = np.abs(out[:, SR // 2:SR]).max()
    late = np.abs(out[:, -SR // 2:]).max()
    assert early > 0.01 and late < early * 0.05


def test_reverb_freeze_holds_the_tail():
    r = Reverb()
    r.p["mix"] = 1.0
    run(r, 0.5, burst())
    r.c["freeze"] = 1
    out = run(r, 6)
    a, b = np.abs(out[:, :SR]).mean(), np.abs(out[:, -SR:]).mean()
    assert b > a * 0.7           # still ringing after 6 seconds


def test_cloud_freeze_keeps_playing_old_audio():
    c = Cloud()
    c.p["mix"] = 1.0
    t = np.arange(SR * 3) / SR
    tone = np.sin(2 * np.pi * 220 * t).astype(np.float32)
    run(c, 3, np.stack([tone, tone]))
    c.c["freeze"] = 1
    out = run(c, 3)              # silence in, but the frozen grains keep sounding
    assert np.abs(out[:, SR:]).mean() > 0.05


def test_tape_delay_time():
    d = Tape()
    d.p.update(time=0.5, feedback=0.0, wow=0.0, mix=1.0)
    x = np.zeros((2, SR * 2), np.float32)
    x[:, 0] = 1.0
    out = run(d, 2, x)
    expected = 0.06 * (1.6 / 0.06) ** 0.5 * SR
    peak = np.argmax(np.abs(out[0, 10:])) + 10
    assert abs(peak - expected) < 0.01 * SR


def test_whole_chain_is_fast():
    ch = Chain()
    for p in ch.pedals.values():
        p.on = True
    x = np.random.default_rng(0).uniform(-0.3, 0.3, (2, CHUNK)).astype(np.float32)
    for _ in range(5):
        ch.process(x)
    t = time.perf_counter()
    for _ in range(50):
        ch.process(x)
    per = (time.perf_counter() - t) / 50
    assert per < 0.25 * CHUNK / SR         # well under a quarter of the time budget here
