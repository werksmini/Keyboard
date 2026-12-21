"""Step sequencer: pattern format, drum sounds, and sample-accurate timing."""
from pathlib import Path

import numpy as np
import pytest

from steps import drums
from steps.audio import SR, Sequencer
from steps.pattern import LENGTH, Pattern, note_name, parse_note

PATTERNS = sorted((Path(__file__).parent.parent / "steps" / "patterns").glob("*.txt"))


@pytest.mark.parametrize("path", PATTERNS, ids=lambda p: p.stem)
def test_presets_parse_and_round_trip(path):
    p = Pattern.from_text(path.read_text())
    assert all(len(t.steps) == LENGTH for t in p.tracks)
    assert Pattern.from_text(p.to_text()).to_dict() == p.to_dict()


def test_note_names():
    assert parse_note("C4") == 60 and parse_note("A#2") == 46 and parse_note("Bb2") == 46
    assert note_name(36) == "C2"


def test_text_is_forgiving():
    p = Pattern.from_text("kick x . x .\nhat x...\nbass C2 - E2\nnonsense line\n")
    assert p.track("kick").steps[:4] == [1, None, 1, None]
    assert p.track("hat").steps[:4] == [1, None, None, None]
    assert p.track("bass").steps[:3] == [36, None, 40]


@pytest.mark.parametrize("kind", drums.KINDS)
def test_drums_are_sane(kind):
    x = drums.render(kind)
    assert np.isfinite(x).all() and 0.3 < np.abs(x).max() <= 1.0
    assert np.abs(x[-200:]).max() < 0.05        # fades out by the end


def run(seq, blocks, frames=512):
    hits, audio = [], []
    for b in range(blocks):
        out, played = seq.render(frames)
        audio.append(out)
        hits += [(b * frames + off, step) for off, step in played]
    return hits, np.concatenate(audio)


@pytest.mark.parametrize("frames", [64, 512, 1000])
def test_steps_land_on_exact_samples(frames):
    """Whatever the block size, every step starts exactly where the maths says."""
    p = Pattern.from_text(Path(PATTERNS[1]).read_text())    # rock, 100 bpm
    seq = Sequencer()
    seq.set_pattern(p.to_dict())
    seq.play()
    hits, _ = run(seq, 20 * 7200 // frames + 2, frames)
    step = SR * 60 / 100 / 4                       # 7200 samples
    starts = [f for f, _ in hits]
    expected = [round(i * step) for i in range(len(starts))]
    assert max(abs(a - b) for a, b in zip(starts, expected)) <= 1
    assert [s for _, s in hits][:18] == list(range(16)) + [0, 1]


def test_swing_makes_long_short_pairs():
    p = Pattern()
    p.bpm, p.swing = 120, 0.25
    seq = Sequencer()
    seq.set_pattern(p.to_dict())
    seq.play()
    hits, _ = run(seq, 100)
    gaps = np.diff([f for f, _ in hits])
    base = SR * 60 / 120 / 4
    assert abs(gaps[0] - base * 1.25) <= 1 and abs(gaps[1] - base * 0.75) <= 1
    assert abs(gaps[0] + gaps[1] - 2 * base) <= 1   # pairs still keep the tempo


def test_kick_sound_starts_on_its_step():
    p = Pattern.from_text("bpm 120\nkick x...x...x...x...\n")
    seq = Sequencer()
    seq.set_pattern(p.to_dict())
    seq.play()
    _, audio = run(seq, 200)
    beat = int(SR * 60 / 120)                      # 4 steps
    for b in range(1, 4):
        before = np.abs(audio[b * beat - 300:b * beat - 20]).max()
        after = np.abs(audio[b * beat:b * beat + 600]).max()
        assert after > 4 * before                  # the boom begins right on the beat


def test_notes_and_mute():
    p = Pattern.from_text("bass C2 . . . E2\nlead C4\n")
    p.track("lead").mute = True
    seq = Sequencer()
    seq.set_pattern(p.to_dict())
    seq.play()
    _, audio = run(seq, 40)
    assert np.isfinite(audio).all() and np.abs(audio).max() > 0.05
    assert all(v[3] != 5 for v in seq.voices)    # the muted lead never started


@pytest.mark.parametrize("block", [64, 256, 512, 1000, 1024])
def test_no_crash_at_any_tempo_or_sound(block):
    """Notes ending exactly on a block boundary used to crash the audio callback."""
    base = Pattern.from_text(PATTERNS[-1].read_text())          # robot melody: lots of notes
    for bpm in range(60, 181, 11):
        for sound in ("pluck", "bell", "flute", "piano", "robot"):
            p = base.copy()
            p.bpm, p.swing = bpm, (bpm % 4) * 0.1
            p.track("lead").sound = sound
            seq = Sequencer()
            seq.set_pattern(p.to_dict())
            seq.play()
            for _ in range(int(SR * 60 / bpm * 4 / block) + 4):      # one bar
                out, _ = seq.render(block)
                assert np.isfinite(out).all()


def test_voice_zero_frames():
    from piano.synth import INSTRUMENTS, Voice
    for inst in INSTRUMENTS.values():
        assert len(Voice(inst, 60).render(0)) == 0
