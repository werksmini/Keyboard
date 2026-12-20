"""Sample-library import: Decent Samples presets, WAV folders, pitch accuracy."""
import io
import struct
import zipfile

import numpy as np
import pytest

from piano import samples
from piano.synth import SR, midi_to_freq


def wav_bytes(freq, sr=44100, seconds=1.5, bits=24, channels=2, amp=0.5):
    t = np.arange(int(sr * seconds)) / sr
    x = amp * np.sin(2 * np.pi * freq * t) * np.exp(-t * 1.5)
    x = np.repeat(x[:, None], channels, axis=1).ravel()
    if bits == 24:
        v = np.round(x * (2 ** 23 - 1)).astype(np.int32)
        raw = np.stack([v & 255, (v >> 8) & 255, (v >> 16) & 255], 1).astype(np.uint8).tobytes()
    else:
        raw = np.round(x * 32767).astype("<i2").tobytes()
    fmt = struct.pack("<HHIIHH", 1, channels, sr, sr * channels * bits // 8, channels * bits // 8, bits)
    body = b"WAVE" + b"fmt " + struct.pack("<I", len(fmt)) + fmt + b"data" + struct.pack("<I", len(raw)) + raw
    return b"RIFF" + struct.pack("<I", len(body)) + body


def pitch_of(sig):
    seg = sig[2000:2000 + 16384].astype(float)
    sp = np.abs(np.fft.rfft(seg * np.hanning(len(seg)), 8 * len(seg)))
    f = np.fft.rfftfreq(8 * len(seg), 1 / SR)
    return f[np.argmax(sp)]


@pytest.fixture
def libdir(tmp_path, monkeypatch):
    monkeypatch.setattr(samples, "LIB_DIR", tmp_path / "libs")
    samples.list_libraries.cache_clear()
    samples._load.cache_clear()
    return tmp_path


def make_dslibrary(path):
    preset = """<DecentSampler>
  <groups attack="0.001" release="0.5">
    <group volume="-3dB">
      <sample path="Samples\\C3_soft.wav" rootNote="48" loNote="36" hiNote="53" loVel="0" hiVel="63"/>
      <sample path="Samples/C3_loud.wav" rootNote="48" loNote="36" hiNote="53" loVel="64" hiVel="127" seqPosition="1"/>
      <sample path="Samples/C3_loud_rr2.wav" rootNote="48" loNote="36" hiNote="53" loVel="64" hiVel="127" seqPosition="2"/>
      <sample path="Samples/F#4.wav" rootNote="F#4" loNote="54" hiNote="68"/>
      <sample path="Samples/C6.wav" rootNote="84" loNote="69" hiNote="108"/>
    </group>
    <group trigger="release"><sample path="Samples/noise.wav" rootNote="60"/></group>
  </groups>
</DecentSampler>"""
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("Test Piano/Test Piano.dspreset", preset)
        z.writestr("Test Piano/Samples/C3_soft.wav", wav_bytes(midi_to_freq(48), amp=0.1))
        z.writestr("Test Piano/Samples/C3_loud.wav", wav_bytes(midi_to_freq(48)))
        z.writestr("Test Piano/Samples/C3_loud_rr2.wav", wav_bytes(midi_to_freq(48)))
        z.writestr("Test Piano/Samples/F#4.wav", wav_bytes(midi_to_freq(66), bits=16, channels=1))
        z.writestr("Test Piano/Samples/C6.wav", wav_bytes(midi_to_freq(84)))
        z.writestr("Test Piano/Samples/noise.wav", wav_bytes(1000))
        z.writestr("__MACOSX/._junk", b"x")


def test_decent_sampler_library(libdir):
    src = libdir / "Test Piano.dslibrary"
    make_dslibrary(src)
    keys = samples.import_source(src)
    assert keys == ["lib:test-piano"]
    libs = samples.list_libraries()
    assert libs[0]["name"] == "Test Piano"
    assert libs[0]["zones"] == 3          # loud C3 (rr1 only), F#4, C6; soft/rr2/release skipped
    inst = samples.resolve("lib:test-piano")
    for midi in (36, 48, 53, 60, 66, 72, 84, 96):
        v = inst.voice(midi)
        sig = np.concatenate([v.render(1024) for _ in range(24)])
        cents = 1200 * np.log2(pitch_of(sig) / midi_to_freq(midi))
        assert abs(cents) < 8, (midi, cents)


def test_release_finishes(libdir):
    src = libdir / "lib.dslibrary"
    make_dslibrary(src)
    inst = samples.resolve(samples.import_source(src)[0])
    v = inst.voice(60)
    v.render(4800)
    v.release()
    for _ in range(200):
        v.render(1024)
        if v.done:
            break
    assert v.done


def test_folder_of_named_wavs(libdir):
    d = libdir / "Marimba"
    d.mkdir()
    for name, m in (("Marimba_C3.wav", 48), ("Marimba_C4.wav", 60), ("Marimba_C5.wav", 72)):
        (d / name).write_bytes(wav_bytes(midi_to_freq(m), bits=16))
    key = samples.import_source(d)[0]
    inst = samples.resolve(key)
    v = inst.voice(67)
    sig = np.concatenate([v.render(1024) for _ in range(20)])
    assert abs(1200 * np.log2(pitch_of(sig) / midi_to_freq(67))) < 8


def test_unpitched_wavs_become_one_shots(libdir):
    d = libdir / "Animal sounds"
    d.mkdir()
    for name in ("cow.wav", "duck.wav", "frog.wav"):
        (d / name).write_bytes(wav_bytes(440, bits=16))
    inst = samples.resolve(samples.import_source(d)[0])
    # each sound sits on its own key from middle C and is not re-pitched
    v = inst.voice(61)
    sig = np.concatenate([v.render(1024) for _ in range(20)])
    assert abs(pitch_of(sig) - 440) < 5


def test_note_names():
    assert samples.note_number("C4") == 60
    assert samples.note_number("F#4") == 66
    assert samples.note_number("Bb2") == 46
    assert samples.note_number("72") == 72
    assert samples.note_in_filename("Grand_A#3_mf.wav") == 58
    assert samples.note_in_filename("piano-060.wav") == 60


def test_delete(libdir):
    src = libdir / "x.dslibrary"
    make_dslibrary(src)
    key = samples.import_source(src)[0]
    samples.delete_library(key)
    assert samples.list_libraries() == []
    assert samples.resolve(key).name == "Piano"     # falls back to the built-in piano


def test_reimport_replaces(libdir):
    src = libdir / "x.dslibrary"
    make_dslibrary(src)
    samples.import_source(src)
    samples.import_source(src)
    assert len(samples.list_libraries()) == 1
