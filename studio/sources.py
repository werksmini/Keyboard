"""
Sound sources for the studio: what the keyboard plays.

  Pad    two detuned saw waves, one per side, slow to swell, slow to fade
  Glass  a soft FM tone that rings for a long time
  ...plus the piano app's synths (with their knobs) and your sample libraries.

Every studio voice returns stereo (2, frames). Plain synth voices sit in the
middle. The pad's two detuned halves are spread left and right, which is
what makes it sound wide.
"""

from __future__ import annotations

import numpy as np

from piano import mods as M
from piano.samples import SampleInstrument, list_libraries, make_voice, resolve
from piano.synth import INSTRUMENTS, Instrument

STUDIO_INSTRUMENTS = {
    "pad": Instrument("pad", "Pad", "table", attack=0.9, decay=2.0, sustain=0.8, release=0.9,
                      shape="saw", tone=0.75, vibrato=0.0015, vibrato_rate=0.35, gain=0.55),
    "glass": Instrument("glass", "Glass", "fm", attack=0.04, decay=2.6, sustain=0.25, release=0.8,
                        fm_ratio=2.0, fm_index=1.4, fm_index_decay=1.2, gain=0.8),
}
UNISON_CENTS = {"pad": 9.0}       # detune between the two halves

STUDIO_KNOBS = {
    "pad": [
        M.Knob("swell", "swell", "attack", "attack", 0.01, 4.0, "exp"),
        M.Knob("fade", "fade", "release", "release", 0.1, 3.0, "exp"),
        M.Knob("dark", "bright", "tone", "tone", 1.4, -0.2, step=0.15),
        M.Knob("drift", "drift", "vibrato depth", "vibrato", 0.0, 0.01),
    ],
    "glass": [
        M.Knob("metal", "metal", "FM ratio", "fm_ratio", 1.0, 5.0, step=0.5),
        M.Knob("shimmer", "shimmer", "FM index", "fm_index", 0.2, 5.0, "exp"),
        M.Knob("ring", "ring", "decay time", "decay", 0.4, 6.0, "exp"),
        M.Knob("fade", "fade", "release", "release", 0.1, 3.0, "exp"),
    ],
}
ORDER = ["pad", "glass", "piano", "organ", "bell", "flute", "pluck", "robot"]


def all_sources() -> list[tuple[str, str]]:
    """(key, name) for everything the keyboard can play."""
    out = [(k, (STUDIO_INSTRUMENTS.get(k) or INSTRUMENTS[k]).name) for k in ORDER]
    out += [(lib["key"], lib["name"]) for lib in list_libraries()]
    return out


def knobs_for(key: str) -> list:
    return STUDIO_KNOBS.get(key) or M.KNOBS.get(key, [])


def base_instrument(key: str):
    return STUDIO_INSTRUMENTS.get(key) or resolve(key)


def default_knobs(key: str) -> dict:
    inst = base_instrument(key)
    knobs = knobs_for(key)
    return M.defaults_for(inst, knobs) if knobs and isinstance(inst, Instrument) else {}


def build(key: str, values: dict | None):
    """The instrument for `key` with its knobs applied."""
    inst = base_instrument(key)
    knobs = knobs_for(key)
    if knobs and isinstance(inst, Instrument):
        return M.apply(inst, {**default_knobs(key), **(values or {})}, knobs)
    return inst


class StereoVoice:
    """A mono voice placed in the middle of the stereo picture."""

    def __init__(self, inst, midi, vel):
        self.v = make_voice(inst, midi, vel)

    @property
    def done(self):
        return self.v.done

    def release(self):
        self.v.release()

    def fast_release(self):
        self.v.fast_release()

    def render(self, n):
        s = self.v.render(n) * 0.75
        return np.stack([s, s])


class UnisonVoice:
    """Two copies a few cents apart, one on each side: a wide, slowly beating sound."""

    def __init__(self, inst, midi, vel, cents):
        d = cents / 200.0
        self.a = make_voice(inst, midi - d, vel)
        self.b = make_voice(inst, midi + d, vel)

    @property
    def done(self):
        return self.a.done and self.b.done

    def release(self):
        self.a.release()
        self.b.release()

    def fast_release(self):
        self.a.fast_release()
        self.b.fast_release()

    def render(self, n):
        a, b = self.a.render(n), self.b.render(n)
        return np.stack([a * 0.85 + b * 0.25, b * 0.85 + a * 0.25])


def voice(key: str, inst, midi: int, vel: float = 0.85):
    if key in UNISON_CENTS and not isinstance(inst, SampleInstrument):
        return UnisonVoice(inst, midi, vel, UNISON_CENTS[key])
    return StereoVoice(inst, midi, vel)
