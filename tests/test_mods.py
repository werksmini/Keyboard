"""Knobs: defaults sound like the original, every position plays and stays in tune."""
import numpy as np
import pytest

from piano import mods
from piano.synth import INSTRUMENTS, SR, Voice, midi_to_freq, render_note
from test_synth import fundamental_cents


@pytest.mark.parametrize("key", list(mods.KNOBS))
def test_defaults_reproduce_the_original_sound(key):
    inst = mods.apply(INSTRUMENTS[key], mods.defaults(key))
    a = render_note(INSTRUMENTS[key], 60, 0.5)
    b = render_note(inst, 60, 0.5)
    assert np.abs(a - b).max() < 0.02


@pytest.mark.parametrize("key", list(mods.KNOBS))
@pytest.mark.parametrize("pos", [0.0, 0.5, 1.0])
def test_every_knob_extreme_plays_in_tune(key, pos):
    for knob in mods.KNOBS[key]:
        values = mods.defaults(key)
        values[knob.id] = pos
        inst = mods.apply(INSTRUMENTS[key], values)
        sig = render_note(inst, 60, 1.0)
        assert np.isfinite(sig).all() and np.abs(sig).max() <= 1.0, knob.id
        # (with the organ's deep drawbars at 0 there is no fundamental to measure;
        #  your ear still hears the pitch: the "missing fundamental" effect)
        missing_fundamental = key == "organ" and knob.id == "deep" and pos == 0.0
        if np.abs(sig[4800:4800 + 32768]).max() > 0.01 and not missing_fundamental:
            # FM "metal" ratios change which partial is loudest: check only that
            # the fundamental is where it should be
            assert abs(fundamental_cents(sig, 60)) < 8, (knob.id, pos)


def test_knobs_change_the_sound():
    base = render_note(INSTRUMENTS["robot"], 60, 0.4)
    v = mods.defaults("robot"); v["width"] = 1.0
    thin = render_note(mods.apply(INSTRUMENTS["robot"], v), 60, 0.4)
    assert np.abs(base - thin).max() > 0.1


def test_positions_round_trip():
    for key, knobs in mods.KNOBS.items():
        for k in knobs:
            for v in (0.0, 0.3, 0.7, 1.0):
                if not k.step:
                    assert abs(k.position(k.value(v)) - v) < 1e-6
