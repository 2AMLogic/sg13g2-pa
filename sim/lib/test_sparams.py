"""Known-answer tests for sparams.py (no simulator needed)."""
import math
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(__file__))
import sparams as sp  # noqa: E402


def test_matched_through_line():
    # Ideal 50 ohm through: v(in)=vs/2, v(out)=vs/2 -> S11=0, S21=1.
    one = np.ones(3, complex)
    d = {"v(s1)": one, "v(s2)": one, "v(in1)": 0.5 * one, "v(out1)": 0.5 * one,
         "v(out2)": 0.5 * one, "v(in2)": 0.5 * one}
    s = sp.s_from_nodes(d)
    assert np.allclose(s["s11"], 0) and np.allclose(s["s21"], 1)
    assert np.allclose(s["s22"], 0) and np.allclose(s["s12"], 1)


def test_band_extrema_are_each_figures_own_point_unrounded():
    # S21 dips at the middle point and S11 peaks at the last: each figure is its
    # own point's -- neither the first point's nor the other figure's.
    s = {"s21": np.array([1.0, 0.5, 0.8], complex), "s11": np.array([0.1, 0.2, 0.3], complex)}
    mn, wx = sp.band_extrema(s)
    assert abs(mn - 20 * math.log10(0.5)) < 1e-12
    assert abs(wx - 20 * math.log10(0.3)) < 1e-12
    # Unrounded: display rounding happens after the cross-cell pick, in the renderer.
    assert mn != round(mn, 2) and wx != round(wx, 2)
    # The same floating-point path the renderers spelled out inline.
    assert (mn, wx) == (float(np.min(sp.db20(s["s21"]))), float(np.max(sp.db20(s["s11"]))))


def test_stability_unilateral_known():
    s = {k: np.array([v], complex) for k, v in
         dict(s11=0.5, s12=0.0, s21=2.0, s22=0.5).items()}
    st = sp.stability(s)
    # mu = (1-|S11|^2)/(|S22 - D S11*| + |S12 S21|); D = 0.25 -> 0.75/(0.5-0.125)=2
    assert abs(st["mu"][0] - 2.0) < 1e-12
    assert st["max_abs_s11"] == 0.5


def test_unstable_has_mu_below_one():
    s = {k: np.array([v], complex) for k, v in
         dict(s11=1.2, s12=0.1, s21=3.0, s22=0.4).items()}
    assert sp.stability(s)["mu"][0] < 1
