"""
A pattern: the thing a step sequencer plays.

    tracks (rows)  x  steps (columns)

Each track is one sound. Each step is a slot in time: 16 steps = 1 bar
= 4 beats, so every beat is 4 steps long. A step is either empty (None) or
holds what to play: drums just play (1), note tracks hold a MIDI note number.

Patterns are saved as small text files that are easy to read and write by
hand. The browser companion uses the same format, so beats move between them
by copy and paste:

    # Rock beat
    bpm 100
    swing 0
    kick   x.......x.x.....
    snare  ....x.......x...
    hat    x.x.x.x.x.x.x.x.
    bass   C2 . . . . . . . C2 . C2 . . . . .
    lead   . . . . . . . . . . . . . . . .
    sound  lead bell

This module has no dependencies so it can be tested and reused anywhere.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LENGTH = 16
# (name, kind): drums play one sound, synth tracks play notes
TRACKS = [("kick", "drum"), ("snare", "drum"), ("hat", "drum"), ("clap", "drum"),
          ("bass", "synth"), ("lead", "synth")]
# The note palette: the C major pentatonic scale (C D E G A) plus the top C.
# No two of these notes clash, so any combination sounds musical.
SCALE = [0, 2, 4, 7, 9, 12]
OCTAVE_BASE = {"bass": 36, "lead": 60}         # C2 for bass, C4 (middle C) for lead
SOUNDS = {"bass": ["bass", "robot", "organ"],
          "lead": ["pluck", "bell", "flute", "piano", "robot"]}

NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
_NOTE = re.compile(r"^([A-Ga-g])([#b]?)(-?\d)$")
_PC = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def note_name(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


def parse_note(tok: str) -> int | None:
    m = _NOTE.match(tok)
    if not m:
        return None
    letter, acc, octave = m.groups()
    return 12 * (int(octave) + 1) + _PC[letter.upper()] + (acc == "#") - (acc == "b")


@dataclass
class Track:
    name: str
    kind: str
    steps: list = field(default_factory=lambda: [None] * LENGTH)
    mute: bool = False
    sound: str | None = None

    def __post_init__(self):
        if self.sound is None and self.kind == "synth":
            self.sound = SOUNDS[self.name][0]


@dataclass
class Pattern:
    title: str = "my beat"
    bpm: int = 110
    swing: float = 0.0          # 0 = straight, 0.33 = triplet-ish shuffle
    tracks: list = field(default_factory=lambda: [Track(n, k) for n, k in TRACKS])

    @property
    def length(self) -> int:
        return LENGTH

    def track(self, name: str) -> Track:
        return next(t for t in self.tracks if t.name == name)

    def clear(self):
        for t in self.tracks:
            t.steps = [None] * LENGTH

    def copy(self) -> "Pattern":
        return Pattern.from_text(self.to_text())

    # ---------------------------------------------------------------- engine
    def to_dict(self) -> dict:
        """What the audio engine needs (plain data, cheap to send to another process)."""
        return {"bpm": self.bpm, "swing": self.swing, "length": LENGTH,
                "tracks": [{"name": t.name, "kind": t.kind, "steps": list(t.steps),
                            "mute": t.mute, "sound": t.sound} for t in self.tracks]}

    # ---------------------------------------------------------------- text
    def to_text(self) -> str:
        lines = [f"# {self.title}", f"bpm {self.bpm}", f"swing {self.swing:g}"]
        for t in self.tracks:
            if t.kind == "drum":
                row = "".join("x" if s else "." for s in t.steps)
            else:
                row = " ".join(note_name(s) if s else "." for s in t.steps)
            lines.append(f"{t.name:<6} {row}")
        for t in self.tracks:
            if t.kind == "synth" and t.sound != SOUNDS[t.name][0]:
                lines.append(f"sound  {t.name} {t.sound}")
            if t.mute:
                lines.append(f"mute   {t.name}")
        return "\n".join(lines) + "\n"

    @classmethod
    def from_text(cls, text: str) -> "Pattern":
        p = cls()
        for raw in text.splitlines():
            line = raw.strip()
            if not line:
                continue
            if line.startswith("#"):
                p.title = line.lstrip("#").strip() or p.title
                continue
            word, _, rest = line.partition(" ")
            word, rest = word.lower(), rest.strip()
            if word == "bpm":
                p.bpm = max(40, min(240, int(float(rest))))
            elif word == "swing":
                p.swing = max(0.0, min(0.5, float(rest)))
            elif word == "sound":
                name, _, snd = rest.partition(" ")
                if name in SOUNDS and snd.strip() in SOUNDS[name]:
                    p.track(name).sound = snd.strip()
            elif word == "mute":
                if rest in dict(TRACKS):
                    p.track(rest).mute = True
            elif word in dict(TRACKS):
                p.track(word).steps = _parse_row(rest, dict(TRACKS)[word])
        return p


def _parse_row(rest: str, kind: str) -> list:
    toks = rest.split()
    if kind == "drum" and len(toks) == 1:          # compact form: x...x...
        toks = list(toks[0])
    steps = []
    for tok in toks[:LENGTH]:
        if tok in (".", "-", "_"):
            steps.append(None)
        elif kind == "drum":
            steps.append(1 if tok.lower() in ("x", "o", "1", "*") else None)
        else:
            steps.append(parse_note(tok))
    return steps + [None] * (LENGTH - len(steps))
