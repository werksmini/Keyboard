"""Studio: every source plays in stereo, the whole graph stays sane, state persists."""
import numpy as np
import pytest

from studio import sources as S
from studio.engine import LAYER0, LOOP_LEN, Studio


@pytest.mark.parametrize("key", [k for k, _ in S.all_sources() if not k.startswith("lib:")])
def test_every_source_plays(key):
    st = Studio()
    st.apply(("inst", key, None))
    st.apply(("on", 60, 0.85))
    out = np.concatenate([st.render(1024) for _ in range(60)], axis=1)
    assert np.isfinite(out).all() and 0.01 < np.abs(out).max() <= 1.0


@pytest.mark.parametrize("key", ["pad", "glass"])
def test_studio_knob_extremes(key):
    st = Studio()
    for knob in S.knobs_for(key):
        for v in (0.0, 1.0):
            vals = S.default_knobs(key)
            vals[knob.id] = v
            st.apply(("inst", key, vals))
            st.apply(("on", 57, 0.8))
            out = np.concatenate([st.render(1024) for _ in range(20)], axis=1)
            st.apply(("panic",))
            assert np.isfinite(out).all(), (knob.id, v)


def test_full_graph_with_loops_and_every_pedal():
    st = Studio()
    for p in st.chain.pedals.values():
        p.on = True
        for k in p.p:
            p.p[k] = 1.0
    st.apply(("loop", "rec", 0, None))
    for m in (48, 55, 60, 64, 67, 71, 74, 79, 84, 86, 88, 91, 93, 96):     # more than the voice limit
        st.apply(("on", m, 0.9))
    for _ in range(60):
        st.render(1024)
    st.apply(("loop", "rec", 0, None))
    st.apply(("loop", "reverse", 0, True))
    st.apply(("loop", "rec", 1, None))
    out = np.concatenate([st.render(1024) for _ in range(120)], axis=1)
    assert np.isfinite(out).all() and np.abs(out).max() <= 1.0
    assert st.shared[LOOP_LEN] > 0 and st.shared[LAYER0] == 1
    assert len(st.voices) + len(st.fading) <= 16
