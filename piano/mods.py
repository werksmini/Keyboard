"""
Knobs: the modifiers for each synth instrument.

Every knob runs from 0 to 1 and is mapped onto one setting of the
instrument's recipe (see synth.Instrument). Knob positions are stored, not
the raw settings, so the stored values stay meaningful if a range changes.

A knob's default position is worked out backwards from the instrument's own
setting, so with every knob at its default the instrument sounds exactly
as it did before knobs existed.

Settings that make the synth rebuild a waveform (tone, pulse width,
drawbars, the plucked string) snap to a few positions, so the rebuilt
sounds can be reused instead of recalculated for every tiny turn.
"""

from __future__ import annotations

import dataclasses
import math
from dataclasses import dataclass

from .synth import INSTRUMENTS, Instrument


@dataclass(frozen=True)
class Knob:
    id: str
    label: str          # what a kid sees
    what: str           # what it really does (shown small underneath)
    field: str          # Instrument field, or "param.N" for one part of a tuple
    lo: float
    hi: float
    curve: str = "lin"  # "lin" or "exp" (exp for times and ratios: even turns feel even)
    step: float | None = None

    def value(self, v: float) -> float:
        v = min(1.0, max(0.0, v))
        if self.curve == "exp":
            x = self.lo * (self.hi / self.lo) ** v
        else:
            x = self.lo + (self.hi - self.lo) * v
        if self.step:                     # snap to steps counted from the knob's start
            x = self.lo + round((x - self.lo) / self.step) * self.step
        return x

    def position(self, x: float) -> float:
        """Inverse of value(): where the knob sits for setting x."""
        if self.curve == "exp":
            v = math.log(x / self.lo) / math.log(self.hi / self.lo)
        else:
            v = (x - self.lo) / (self.hi - self.lo)
        return min(1.0, max(0.0, v))


TONE = dict(field="tone", lo=1.2, hi=-0.6, step=0.15)       # dark ... bright

KNOBS: dict[str, list[Knob]] = {
    "piano": [
        Knob("bright", "bright", "tone", **TONE),
        Knob("ring", "ring", "decay time", "decay", 0.25, 3.0, "exp"),
        Knob("soft", "soft start", "attack", "attack", 0.002, 0.2, "exp"),
        Knob("sparkle", "sparkle", "fade to mellow", "morph", 0.05, 1.5, "exp"),
    ],
    "organ": [
        Knob("deep", "deep", "drawbars 1 + 2", "param.0", 0.0, 1.5, step=0.125),
        Knob("middle", "middle", "drawbars 3 + 4", "param.1", 0.0, 1.5, step=0.125),
        Knob("top", "top", "drawbars 6 + 8", "param.2", 0.0, 1.5, step=0.125),
        Knob("wobble", "wobble", "vibrato depth", "vibrato", 0.0, 0.012),
    ],
    "bell": [
        Knob("metal", "metal", "FM ratio", "fm_ratio", 1.0, 7.0, step=0.5),
        Knob("shimmer", "shimmer", "FM index", "fm_index", 0.5, 8.0, "exp"),
        Knob("ring", "ring", "decay time", "decay", 0.3, 4.0, "exp"),
        Knob("strike", "strike", "index decay", "fm_index_decay", 0.08, 2.0, "exp"),
    ],
    "robot": [
        Knob("width", "squeeze", "pulse width", "param", 0.5, 0.06, step=0.04),
        Knob("bright", "bright", "tone", **TONE),
        Knob("warble", "warble", "vibrato depth", "vibrato", 0.0, 0.03),
        Knob("hold", "hold", "sustain level", "sustain", 0.0, 1.0),
    ],
    "flute": [
        Knob("breath", "breath", "attack", "attack", 0.01, 0.4, "exp"),
        Knob("vibrato", "wobble", "vibrato depth", "vibrato", 0.0, 0.02),
        Knob("speed", "wobble speed", "vibrato rate", "vibrato_rate", 2.0, 9.0),
        Knob("bright", "bright", "tone", **TONE),
    ],
    "pluck": [
        Knob("bright", "bright", "pick softness", "ks_soft", 4.0, 0.0, step=1.0),
        Knob("ring", "ring", "string damping", "ks_t60", 0.25, 2.0, "exp", step=0.125),
        Knob("release", "let go", "release time", "release", 0.02, 0.8, "exp"),
    ],
}

# Instruments whose shape needs a parameter even at default settings
_DEFAULT_PARAM = {"organ": (1.0, 1.0, 1.0)}


def _current(inst: Instrument, knob: Knob) -> float:
    if knob.field.startswith("param."):
        p = inst.param if inst.param is not None else _DEFAULT_PARAM.get(inst.key, (1.0, 1.0, 1.0))
        return p[int(knob.field.split(".")[1])]
    return getattr(inst, knob.field)


def defaults(key: str) -> dict[str, float]:
    """Knob positions that reproduce the instrument exactly as designed."""
    return defaults_for(INSTRUMENTS[key], KNOBS.get(key, []))


def defaults_for(inst: Instrument, knobs: list[Knob]) -> dict[str, float]:
    return {k.id: k.position(_current(inst, k)) for k in knobs}


def apply(inst, values: dict | None, knobs: list[Knob] | None = None):
    """A copy of `inst` with the knob positions applied (other sounds pass through)."""
    if knobs is None:
        knobs = KNOBS.get(getattr(inst, "key", ""), [])
    if not values or not knobs or not isinstance(inst, Instrument):
        return inst
    changes: dict = {}
    base = inst.param if inst.param is not None else _DEFAULT_PARAM.get(inst.key)
    param = list(base) if isinstance(base, tuple) else []
    for k in knobs:
        if k.id not in values:
            continue
        x = k.value(values[k.id])
        if k.field.startswith("param."):
            param[int(k.field.split(".")[1])] = x
            changes["param"] = tuple(param)
        elif k.field == "ks_soft":
            changes["ks_soft"] = int(round(x))
        else:
            changes[k.field] = round(x, 4)
    return dataclasses.replace(inst, **changes)
