"""Unit tests for rf_extract on synthetic waveforms (no simulator needed)."""
import math
import os
import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rf_extract as rx  # noqa: E402
from script_loader import load_script

F0 = 1e9
T = 1 / F0


def grid(n_periods=150, per=400):
    return np.arange(n_periods * per + 1) * (T / per)


def sine_into_50(t, v0=1.0, rs=50.0, rl=50.0, h3=0.0):
    """Source behind rs into rl; returns (v_load, i_load, v_src, i_src)."""
    vs = v0 * np.sin(2 * np.pi * F0 * t) + h3 * np.sin(2 * np.pi * 3 * F0 * t)
    vl = vs * rl / (rs + rl)
    il = vl / rl
    return vl, il, vs, vs / (rs + rl)


def test_sine_power_matches_analytic():
    t = grid()
    vl, il, vs, isrc = sine_into_50(t)
    r = rx.extract(t, F0, vl, il, supplies=[], v_in=vs, i_in=isrc)
    assert 10 * math.log10(r["p_out_w"] / 1e-3) == pytest.approx(3.979, abs=0.001)
    assert r["pae"] is None  # no supply: PAE undefined, not 0
    assert r["h3_dbc"] is None  # no third harmonic energy


def test_third_harmonic_dbc():
    t = grid()
    vl, il, vs, isrc = sine_into_50(t, h3=0.1)
    r = rx.extract(t, F0, vl, il, supplies=[])
    assert r["h3_dbc"] == pytest.approx(-20.0, abs=0.001)
    assert r["h2_dbc"] is None


def test_dc_into_resistor_pdc_and_zero_pae():
    t = grid()
    v = np.full_like(t, 3.3)
    i = v / 100.0
    r = rx.extract(t, F0, v, i, supplies=[(v, i)], v_in=np.zeros_like(t), i_in=np.zeros_like(t))
    assert r["p_dc_w"] == pytest.approx(3.3 ** 2 / 100.0, rel=1e-9)
    assert abs(r["pae"]) < 1e-9
    assert r["p_out_w"] == pytest.approx(0.0, abs=1e-15)


def test_pae_with_gain():
    t = grid()
    vl, il, vs, isrc = sine_into_50(t)
    i_dc = np.full_like(t, 0.02)
    v_dc = np.full_like(t, 1.0)
    r = rx.extract(t, F0, vl, il, supplies=[(v_dc, i_dc)], v_in=vs * 0.1, i_in=isrc * 0.1)
    assert r["pae"] == pytest.approx((r["p_out_w"] - r["p_in_w"]) / 0.02, rel=1e-9)


def test_wrong_load_is_visible():
    t = grid()
    vl, il, *_ = sine_into_50(t, rl=75.0)
    r = rx.extract(t, F0, vl, il, supplies=[])
    delta = 10 * math.log10(r["p_out_w"] / 1e-3) - 3.979
    assert delta == pytest.approx(-0.18, abs=0.01)


def test_resampling_from_nonuniform_trace():
    rng = np.random.default_rng(1)
    base = grid(per=800)
    jitter = rng.uniform(-0.3, 0.3, len(base)) * (T / 800)
    jitter[0] = jitter[-1] = 0.0
    t = base + jitter  # non-uniform, max step < T/200
    vl, il, *_ = sine_into_50(t)
    r = rx.extract(t, F0, vl, il, supplies=[])
    assert 10 * math.log10(r["p_out_w"] / 1e-3) == pytest.approx(3.979, abs=0.01)


# --- negative controls -----------------------------------------------------

@pytest.mark.parametrize("n", [20.5, 0, -3, 2.0000001])
def test_non_integer_window_rejected(n):
    t = grid()
    vl, il, *_ = sine_into_50(t)
    with pytest.raises(rx.ExtractError) as e:
        rx.extract(t, F0, vl, il, supplies=[], n_periods=n)
    assert e.value.code == "NON_INTEGER_WINDOW"


def test_unsettled_trace_rejected():
    t = grid()
    vl, il, *_ = sine_into_50(t)
    env = 1 - np.exp(-t / (60 * T))  # envelope still moving after 150 periods
    with pytest.raises(rx.ExtractError) as e:
        rx.extract(t, F0, vl * env, il * env, supplies=[])
    assert e.value.code == "UNSETTLED"


def test_unsettled_supply_current_rejected(monkeypatch):
    monkeypatch.setattr(rx, "SETTLE_CURRENT_REL", 0.0005)
    t = grid()
    vl, il, *_ = sine_into_50(t)
    i_dc = 0.02 * (1 + 2e-3 * t / T)  # P_out flat, current drifting 0.2 %/period
    with pytest.raises(rx.ExtractError) as e:
        rx.extract(t, F0, vl, il, supplies=[(np.ones_like(t), i_dc)])
    assert e.value.code == "UNSETTLED"
    assert "more than 0.05 %" in str(e.value)


def test_fewer_than_100_periods_rejected():
    t = grid(n_periods=99)
    vl, il, *_ = sine_into_50(t)
    with pytest.raises(rx.ExtractError) as e:
        rx.extract(t, F0, vl, il, supplies=[])
    assert e.value.code == "TOO_FEW_PERIODS"


def test_window_needs_room_for_settling_run():
    t = grid(n_periods=rx.MIN_PERIODS)
    vl, il, *_ = sine_into_50(t)
    largest_window = rx.MIN_PERIODS - rx.SETTLE_RUN
    r = rx.extract(t, F0, vl, il, supplies=[], n_periods=largest_window)
    assert r["window_start_period"] == rx.SETTLE_RUN
    with pytest.raises(rx.ExtractError) as e:
        rx.extract(t, F0, vl, il, supplies=[], n_periods=largest_window + 1)
    assert e.value.code == "TOO_FEW_PERIODS"


@pytest.mark.parametrize(
    ("step_fraction", "limit"),
    [(1 / 250, "T/250 = 4e-12 s"), (0.0048, "0.0048 T = 4.8e-12 s")],
)
def test_coarse_time_step_rejected(monkeypatch, step_fraction, limit):
    monkeypatch.setattr(rx, "MAX_STEP_FRAC", step_fraction)
    t = grid()
    t[1] = 4.803e-12  # Below T/208 but above both configured limits.
    vl, il, *_ = sine_into_50(t)
    with pytest.raises(rx.ExtractError) as e:
        rx.extract(t, F0, vl, il, supplies=[])
    assert e.value.code == "STEP_TOO_COARSE"
    assert f"exceeds {limit}" in str(e.value)


def test_zero_valued_trace_is_settled():
    # 0 vs 0 cycle-to-cycle change is defined as settled (not 0/0).
    assert rx._power_change_ok(0.0, 0.0)
    assert rx._rel_change_ok(0.0, 0.0, 1e-3)
    assert not rx._power_change_ok(0.0, 1e-3)
    assert not rx._rel_change_ok(1e-3, 0.0, 1e-3)
    t = grid()
    z = np.zeros_like(t)
    r = rx.extract(t, F0, z, z, supplies=[(z, z)])
    assert r["p_out_w"] == 0.0 and r["pae"] is None and r["h3_dbc"] is None


def test_mismatched_input_port_args_rejected():
    t = grid()
    vl, il, vs, _ = sine_into_50(t)
    with pytest.raises(rx.ExtractError):
        rx.extract(t, F0, vl, il, supplies=[], v_in=vs)


def test_known_answer_settings_track_constants(monkeypatch, tmp_path, capsys):
    bench = load_script("_known_answer", "sim/known-answer/check_known_answer.py")

    def render(mode="normal"):
        # With no reports in tmp_path, main prints the defaults without a run-specific row.
        bench.main(
            ["check_known_answer.py", "test", "abc123", "0", "test", tmp_path, mode]
        )
        return capsys.readouterr().out

    record = Path(bench.HERE, "records", "20261124-112842-1e34f506.md").read_text(
        encoding="utf-8"
    )
    defaults = record[
        record.index("## Extraction settings") : record.index("- This run:")
    ]
    assert defaults + "\n## Provenance" in render()

    monkeypatch.setitem(bench.CASES["sine_50"], "rl", 51.5)
    assert "51.5 ohm resistor (sine_50), 50 ohm (sine_h3)" in render()

    monkeypatch.setitem(bench.CASES["sine_h3"], "rl", 51.5)
    monkeypatch.setattr(bench, "F0", 2.5e9)
    monkeypatch.setitem(bench.CASES["dc_load"], "rl", 101.0)
    monkeypatch.setitem(bench.CASES["sine_75"], "rl", 76.0)
    monkeypatch.setattr(rx, "MAX_STEP_FRAC", 0.0048)
    monkeypatch.setattr(rx, "MIN_PERIODS", 120)
    monkeypatch.setattr(rx, "GRID_PER_PERIOD", 500)
    monkeypatch.setattr(rx, "SETTLE_POWER_DB", 0.02)
    monkeypatch.setattr(rx, "SETTLE_CURRENT_REL", 0.0025)
    monkeypatch.setattr(rx, "SETTLE_RUN", 12)
    monkeypatch.setattr(rx, "DEFAULT_WINDOW", 24)
    report = render("wrong-load")
    assert (
        "51.5 ohm resistor (sine_50, sine_h3), 101 ohm (dc_load), 76 ohm (sine_75"
        in report
    )
    assert "this run compares a 76 ohm load with the 50 ohm analytic value" in report
    assert "source 50 ohm behind a 1 V sine at f0 = 2.5 GHz" in report
    assert (
        "<= 0.0048 T and\n  >= 120 periods); uniform-grid resample at 500 points per period"
        in report
    )
    assert "0.02 dB (P_out) / 0.25 % (supply current), 12 consecutive periods" in report
    assert "24 integer RF periods (the last 24 of the trace)" in report


# --- sweep reducer -----------------------------------------------------------

def compressing_sweep(pin_dbm, g=10.0, psat_dbm=15.0, pae=None):
    """Soft-limiter: Pout = -10log10(10^(-(Pin+g)/10) + 10^(-psat/10))."""
    out = []
    for p in pin_dbm:
        po = -10 * math.log10(10 ** (-(p + g) / 10) + 10 ** (-psat_dbm / 10))
        out.append({"p_in_w": 1e-3 * 10 ** (p / 10), "p_out_w": 1e-3 * 10 ** (po / 10), "pae": pae})
    return out


def test_sweep_psat_and_p1db():
    pin = np.arange(-20, 30.01, 0.5)
    r = rx.reduce_sweep(compressing_sweep(pin))
    assert r["p1db_status"] == "reached"
    # soft limiter: 1 dB compression where 10^(c/10) = 1 + x, x = Pout_lin/Psat
    assert r["gain_linear_db"] == pytest.approx(10.0, abs=0.05)
    comp_at_p1 = r["gain_linear_db"] - (r["p1db_out_dbm"] - r["p1db_in_dbm"])
    assert comp_at_p1 == pytest.approx(1.0, abs=1e-9)
    assert r["psat_dbm"] == pytest.approx(15.0, abs=0.1)
    assert r["psat_at_sweep_end"]


@pytest.mark.parametrize("comp, upper", [
    ([0.0, 0.5, 1.0, 1.5], 2),             # exactly 1 dB belongs to the upper point
    ([0.0, 0.9, 1.1, 0.8, 1.2], 2),        # the first of two crossings
    ([1.2, 0.9, 1.3], 2),                  # starting above 1 dB is not a crossing
    ([0.0, 0.5, 0.999], None),
    ([1.0, 1.5], None),
    ([0.0], None),
    ([], None),
])
def test_first_p1db_crossing(comp, upper):
    assert rx.first_p1db_crossing(comp) == upper
    assert rx.first_p1db_crossing(np.array(comp)) == upper


def test_sweep_p1db_not_reached_is_not_extrapolated():
    pin = np.arange(-20, -5, 0.5)
    r = rx.reduce_sweep(compressing_sweep(pin))
    assert r["p1db_status"] == "not_reached"
    assert r["p1db_in_dbm"] is None and r["p1db_out_dbm"] is None


def test_sweep_coarse_step_rejected():
    pin = np.concatenate((np.arange(-20, -8, 0.5), np.arange(-8, 12, 2.0)))
    with pytest.raises(rx.ExtractError) as e:
        rx.reduce_sweep(compressing_sweep(pin))
    assert e.value.code == "SWEEP_STEP_TOO_COARSE"


def test_sweep_psat_not_at_end_when_output_falls():
    pin = np.arange(-20, 12.01, 0.5)
    pts = compressing_sweep(pin)
    pts[-3]["p_out_w"] *= 1.5  # clear maximum before the end
    r = rx.reduce_sweep(pts)
    assert r["psat_index"] == len(pts) - 3 and not r["psat_at_sweep_end"]


def test_sweep_nonlinear_start_rejected():
    pts = compressing_sweep(np.arange(-5, 12, 0.5))  # already compressed at low end
    with pytest.raises(rx.ExtractError) as e:
        rx.reduce_sweep(pts)
    assert e.value.code == "LINEAR_REGION_NOT_FOUND"


# --- back-off PAE and harmonics (issue #386) --------------------------------
#
# The spec reports PAE and both harmonics at Psat - 6 dB. The synthetic sweep
# below drives the soft limiter with a PAE and two harmonic levels that are
# smooth, saturating functions of the drive (none of them affine in the
# interpolation variable, so the interpolated value is an approximation whose
# error the tolerances below state). The known answer is the function value at
# the drive where the limiter's P_out is exactly Psat - 6 dB.

BOFF_PIN = np.arange(-20, 30.01, 0.5)
BOFF_U = lambda p: 10 ** ((p - 5.0) / 10)  # noqa: E731  drive relative to the knee
BOFF_FUNCS = {
    "pae": lambda p: 0.45 * BOFF_U(p) / (1 + BOFF_U(p)),
    "h2_dbc": lambda p: -30.0 + 18.0 * BOFF_U(p) / (1 + BOFF_U(p)),
    "h3_dbc": lambda p: -45.0 + 25.0 * BOFF_U(p) / (1 + BOFF_U(p)),
}


def driven_sweep(pin_dbm=BOFF_PIN, funcs=BOFF_FUNCS):
    pts = compressing_sweep(pin_dbm)
    for p, pi in zip(pts, pin_dbm):
        for key, fn in funcs.items():
            p[key] = fn(pi)
    return pts


def test_sweep_backoff_pae_and_harmonics_recovered():
    r = rx.reduce_sweep(driven_sweep())
    assert r["backoff_db"] == 6.0 and r["backoff_status"] == "reached"
    # Psat is the sweep's last point (14.986 dBm), so back-off is 8.986 dBm;
    # the limiter puts that out at P_in = 0.238 dBm, between the 0.0 and
    # 0.5 dBm drive points. There the drive functions read PAE 11.268 %,
    # H2 -25.493 dBc and H3 -38.740 dBc.
    assert r["psat_dbm"] == pytest.approx(14.986, abs=0.001)
    assert r["backoff_bracket"] == [40, 41]
    assert r["backoff_p_out_dbm"] == pytest.approx(r["psat_dbm"] - 6.0, abs=1e-12)
    assert r["backoff_p_in_dbm"] == pytest.approx(0.238, abs=0.005)
    assert r["pae_at_backoff"] == pytest.approx(0.1127, abs=5e-4)
    assert r["h2_dbc_at_backoff"] == pytest.approx(-25.493, abs=0.02)
    assert r["h3_dbc_at_backoff"] == pytest.approx(-38.740, abs=0.02)
    # the harmonics at Psat are the Psat point's own values, not interpolated
    sat = driven_sweep()[r["psat_index"]]
    assert r["h2_dbc_at_psat"] == sat["h2_dbc"] and r["h3_dbc_at_psat"] == sat["h3_dbc"]
    assert r["h2_dbc_at_psat"] == pytest.approx(-12.057, abs=0.001)
    assert r["h3_dbc_at_psat"] == pytest.approx(-20.079, abs=0.001)


def test_sweep_backoff_not_reached_is_not_extrapolated():
    # Linear gain of 36 dB from -20 dBm: the lowest drive point already puts
    # out 16 dBm, 10 dB above Psat - 6 dB (Psat 19 dBm). Nothing is
    # interpolated below the sweep, and the Psat point's own harmonics are
    # still reported.
    pts = [{"p_in_w": 1e-3 * 10 ** (p / 10), "p_out_w": 1e-3 * 10 ** ((p + 36) / 10),
            "pae": 0.30, "h2_dbc": -20.0, "h3_dbc": -30.0}
           for p in (-20.0, -19.0, -18.0, -17.0)]
    r = rx.reduce_sweep(pts)
    assert r["backoff_status"] == "not_reached"
    assert r["backoff_bracket"] is None
    for key in ("backoff_p_in_dbm", "backoff_p_out_dbm", "pae_at_backoff",
                "h2_dbc_at_backoff", "h3_dbc_at_backoff"):
        assert r[key] is None, key
    assert r["h2_dbc_at_psat"] == -20.0 and r["h3_dbc_at_psat"] == -30.0


def test_sweep_backoff_is_none_when_a_bracketing_point_is_none():
    pts = driven_sweep()
    lo, hi = rx.reduce_sweep(pts)["backoff_bracket"]
    pts[lo]["h2_dbc"] = None                      # no 2nd-harmonic energy on one side
    r = rx.reduce_sweep(pts)
    assert r["backoff_status"] == "reached"
    assert r["h2_dbc_at_backoff"] is None         # not read off the other side
    assert r["h3_dbc_at_backoff"] is not None
    assert r["pae_at_backoff"] is not None
    pts[hi]["pae"] = None
    r = rx.reduce_sweep(pts)
    assert r["pae_at_backoff"] is None and r["h3_dbc_at_backoff"] is not None


def test_sweep_backoff_reads_none_from_points_without_the_figures():
    # Points that carry neither `pae` nor a harmonic key still reduce.
    r = rx.reduce_sweep(compressing_sweep(BOFF_PIN))
    assert r["backoff_status"] == "reached"
    assert r["pae_at_backoff"] is None
    assert r["h2_dbc_at_backoff"] is None and r["h3_dbc_at_backoff"] is None
    assert r["h2_dbc_at_psat"] is None and r["h3_dbc_at_psat"] is None


def _gain_points(p_out_dbm):
    """A sweep at 0.5 dB drive steps with the given outputs; PAE 0.20, 0.21, ..."""
    return [{"p_in_w": 1e-3 * 10 ** ((-20 + 0.5 * k) / 10), "p_out_w": 1e-3 * 10 ** (p / 10),
             "pae": 0.20 + 0.01 * k, "h2_dbc": -20.0 - k, "h3_dbc": -30.0 - k}
            for k, p in enumerate(p_out_dbm)]


@pytest.mark.parametrize("offset", [0.0, 1e-12, -1e-12])
def test_a_lowest_drive_on_the_back_off_level_is_that_measured_point(offset):
    outputs = [0.5 * k for k in range(13)]
    outputs[0] = offset
    res = rx.reduce_sweep(_gain_points(outputs))
    assert res["backoff_status"] == "reached" and res["backoff_bracket"] == [0, 0]
    assert res["backoff_p_in_dbm"] == pytest.approx(-20.0)
    assert res["pae_at_backoff"] == 0.20
    assert (res["h2_dbc_at_backoff"], res["h3_dbc_at_backoff"]) == (-20.0, -30.0)


def test_a_lowest_drive_above_the_level_is_not_reached_even_if_the_sweep_dips():
    # Linear over the lowest three points, then one dip below Psat - 6 dB (3.5 dBm).
    outputs = [4.0, 4.5, 5.0, 5.5, 3.0, 6.5, 7.0, 7.5, 8.0, 8.5, 9.0, 9.5]
    res = rx.reduce_sweep(_gain_points(outputs))
    assert res["psat_dbm"] == pytest.approx(9.5)
    assert res["backoff_status"] == "not_reached" and res["backoff_bracket"] is None
    assert res["pae_at_backoff"] is None
