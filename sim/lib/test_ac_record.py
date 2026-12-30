"""`ac_record.py` renders a PVT-matrix report per cell (issue #173).

A multi-corner report must not read `corners[0]` and call it the bench's
result: every declared cell is a row, graded against the RATIFIED rows
(`spec_rows.py`), labelled provisional while the Supply row is DRAFT. The
synthetic sidecars below are two flat networks -- S-parameters constant over
frequency -- so the per-cell numbers are closed-form and the assertions pin
the grading, not the numerics of `sparams.py`. No simulator or PDK.
"""
import contextlib
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import ac_record as AC  # noqa: E402
import gen_dut_benches as gdb  # noqa: E402
import spec_rows as sr  # noqa: E402
from provenance import sha


def _sidecar(path, s21_lin, s11_lin):
    """A flat network's complex_vectors sidecar: S21/S11 constant over the sweep.

    ``v(s1) = 1`` (the AC EMF), ``v(in1) = (1 + s11)/2``,
    ``v(out1) = s21/2`` -- the voltage-ratio forms s_from_nodes reads. Port 2
    is the mirror image.
    """
    freq = [2.41e9, 2.45e9, 2.49e9]
    n = len(freq)
    data = {}
    for name, re, im in (("v(s1)", 1.0, 0.0), ("v(s2)", 1.0, 0.0),
                         ("v(in1)", (1 + s11_lin) / 2, 0.0),
                         ("v(out1)", s21_lin / 2, 0.0),
                         ("v(in2)", s21_lin / 2, 0.0),
                         ("v(out2)", (1 + s11_lin) / 2, 0.0)):
        data[name] = {"real": [re] * n, "imag": [im] * n}
    with open(path, "w") as fh:
        json.dump({"frequency_hz": freq, "data": data}, fh)


def _render(tmp_path, kind, corners, model_env=None):
    report = {"environment": {"backend": "test", "remote": "n/a", **(model_env or {})},
              "corners": corners}
    rep_path = os.path.join(str(tmp_path), "report.json")
    with open(rep_path, "w") as fh:
        json.dump(report, fh)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = AC.main(["ac_record.py", kind, "rid", "deadbee", "0",
                      "klt 0.9.1", "ngspice-47", rep_path])
    return rc, buf.getvalue()


def _corners(tmp_path, cells):
    """corners for [(process, temp, vcc, s21_lin, s11_lin), ...]"""
    corners = []
    for i, (proc, temp, vcc, s21, s11) in enumerate(cells):
        side = os.path.join(str(tmp_path), f"cv{i}.json")
        _sidecar(side, s21, s11)
        corners.append({"corner_id": gdb.klt_corner_id(proc, {"vcc": vcc}, temp),
                        "process": proc, "temperature_c": temp, "status": "pass",
                        "supply_v": {"vcc": vcc},
                        "artifacts": {"complex_vectors": side}})
    return corners


@pytest.mark.parametrize("verified", [True, False])
def test_gain_identifies_pdk_passives_only_from_the_measured_deck(tmp_path, verified):
    path = gdb.REPO / "sim/ac-gain/ac_gain.spice"
    env = {"netlist_sha256": sha(path) if verified else "0" * 64,
           "corner_section_libs": [{"name": "cornerCAP.lib"}, {"name": "cornerRES.lib"}]}
    corners = _corners(tmp_path, [("hbt_typ", 27, 0.8, 1.0, 0.1)])
    rc, md = _render(tmp_path, "gain", corners, env)
    assert rc == 0
    assert ("PDK devices (`cap_cmim`, `rppd`)" in md) == verified
    assert ("could not be verified" in md) != verified
    assert "`cornerCAP.lib`, `cornerRES.lib`" in md


def _spy(monkeypatch, name):
    """Wrap ``sparams.<name>`` to record each call; -> the list of calls."""
    calls = []
    real = getattr(AC.sp, name)

    def wrapped(s):
        calls.append(s)
        return real(s)

    monkeypatch.setattr(AC.sp, name, wrapped)
    return calls


def test_a_matrix_gain_report_grades_each_cell(tmp_path):
    # S21 0.5 (-6 dB): below Fallback (missed); S11 0.3 (-10.5 dB): met.
    # Second cell S21 1.0 (0 dB) missed too, S11 0.7 (-3.1 dB): missed.
    cells = [("hbt_typ", 27.0, 0.8, 0.5, 0.3), ("hbt_wcs", -40.0, 0.72, 1.0, 0.7)]
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, cells))
    assert rc == 0
    assert "PROVISIONAL: Supply row DRAFT" in md
    assert "2 of 27 declared cells" in md
    assert "`hbt_typ` / 27 C / 0.8 V" in md and "`hbt_wcs` / -40 C / 0.72 V" in md
    assert "## Per-cell band results (3 points, 2410-2490 MHz)" in md.splitlines()
    table = md.split("## Per-cell band results", 1)[1]
    # gain column: both below 10 dB -> missed; S11: -10.5 dB met, -3.1 dB missed
    assert "| missed | missed |" in table
    assert "| missed | met |" in table
    assert "-6.02" in table and "-10.46" in table and "-3.10" in table


def test_matrix_gain_heading_omits_band_when_all_grades_are_withheld(tmp_path):
    rc, md = _render(tmp_path, "gain", [{"status": "error"}, {"status": "error"}])
    assert rc == 1
    assert "## Per-cell band results" in md.splitlines()


def test_nominal_gain_reports_spec_targets(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "GAIN_TARGET_DB", 17.5)
    monkeypatch.setattr(sr, "S11_TARGET_DB", -12.5)
    corners = _corners(tmp_path, [("hbt_typ", 27.0, 0.8, 0.5, 0.3)])
    rc, md = _render(tmp_path, "gain", corners)
    assert rc == 0
    assert "(power gain > 17.5 dB, S11 < -12.5 dB)" in md


@pytest.mark.parametrize(
    ("threshold", "observation"),
    [
        (3.5, "mu > 3.5 at every point"),
        (4.0, "mu <= 4 at one or more points"),
    ],
)
def test_nominal_stability_observation_uses_spec_threshold(
    tmp_path, monkeypatch, threshold, observation
):
    monkeypatch.setattr(sr, "MU_MIN", threshold)
    # With zero reflections and S12 = S21 = 0.5, mu is exactly 4 at every point.
    corners = _corners(tmp_path, [("hbt_typ", 27.0, 0.8, 0.5, 0.0)])
    rc, md = _render(tmp_path, "stability", corners)
    assert rc == 0
    assert f"the pass metric is mu > {threshold:g})" in md
    assert f"- observation (this cell only): {observation}." in md


def test_a_matrix_stability_report_grades_each_cell(tmp_path):
    # mu needs |S11| < 1 and small S12*S21; the flat network gives closed-form
    # values -- just pin that the mu column exists, grades against 1, and the
    # worst-cell line is the minimum.
    cells = [("hbt_typ", 27.0, 0.8, 0.5, 0.3), ("hbt_bcs", 125.0, 0.88, 0.5, 0.3)]
    rc, md = _render(tmp_path, "stability", _corners(tmp_path, cells))
    assert rc == 0
    assert "| mu > 1 |" in md
    assert "**Worst cell over the matrix**" in md and "min mu " in md
    assert "`hbt_bcs` / 125 C / 0.88 V" in md


def test_a_matrix_report_states_the_dc_solve_option(tmp_path):
    """The gmin convergence aid is a bench condition, restated from the
    generator's constant so the record cannot fall behind the deck (issue #188)."""
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, [("hbt_typ", 27.0, 0.8, 0.5, 0.3)]))
    assert rc == 0
    assert f"`.options gmin={gdb.AC_GMIN:g}`" in md


def test_a_matrix_report_lists_cells_with_grades_withheld(tmp_path):
    corners = _corners(tmp_path, [("hbt_typ", 27.0, 0.8, 0.5, 0.3)])
    corners.append({"corner_id": "hbt_wcs/0.720V/125C", "process": "hbt_wcs",
                    "temperature_c": 125.0, "status": "error",
                    "supply_v": {"vcc": 0.72}})
    rc, md = _render(tmp_path, "gain", corners)
    assert rc == 0
    assert "Cells with figures withheld" in md
    assert "`hbt_wcs` / 125 C / 0.72 V" in md
    assert "klt status `error`, grade withheld" in md


# --- findings point at the design iteration that tracks them (issue #194) ----


def test_a_matrix_gain_report_links_each_finding_to_its_tracker(tmp_path):
    # S21 0.5 (-6 dB): gain missed, no tracker for it; S11 0.7 (-3.1 dB): #172.
    # Second cell: gain met, S11 met -- a passing row acquires no link.
    cells = [("hbt_typ", 27.0, 0.8, 0.5, 0.7), ("hbt_wcs", -40.0, 0.72, 6.32, 0.0032)]
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, cells))
    assert rc == 0
    sec = md.split("## Findings and their trackers", 1)[1]
    assert ("Input match (S11): 1 cell below the Fallback rung (`missed`) "
            "-- design iteration #172." in sec)
    gain_line = [ln for ln in sec.splitlines() if ln.startswith("- Power gain:")][0]
    assert "1 cell below the Fallback rung (`missed`)" in gain_line
    assert "#1" not in gain_line          # a row with no tracker is linked to nothing


def test_a_matrix_stability_report_links_mu_to_its_tracker(tmp_path, monkeypatch):
    # Both cells have mu = 1 / 0.9**2, above 1 but below the revised threshold.
    monkeypatch.setattr(sr, "MU_MIN", 1.25)
    cells = [("hbt_typ", 27.0, 0.8, 0.9, 0.0), ("hbt_bcs", 125.0, 0.88, 0.9, 0.0)]
    rc, md = _render(tmp_path, "stability", _corners(tmp_path, cells))
    assert rc == 0
    assert "| mu > 1.25 |" in md
    assert "mu > 1.25 (Edwards-Sinsky) is the pass metric" in md
    sec = md.split("## Findings and their trackers", 1)[1]
    assert ("Stability (mu > 1.25): 2 cells below the rung (`missed`) "
            "-- design iteration #172." in sec)


def test_a_matrix_report_links_no_tracker_for_errored_cells(tmp_path):
    # Both flagged cells have vectors from a completed analysis; no issue tracks
    # an error class now (#188 closed), so both render UNLINKED.
    cells = [("hbt_typ", 27.0, 0.8, 6.32, 0.0032),
             ("hbt_wcs", 125.0, 0.72, 0.5, 0.7),
             ("hbt_bcs", 125.0, 0.80, 0.5, 0.7)]
    corners = _corners(tmp_path, cells)
    corners[1].update(status="error", diagnostics=[{"code": "singular_matrix"}])
    corners[2].update(status="error", diagnostics=[{"code": "vector_error"}])
    rc, md = _render(tmp_path, "gain", corners)
    assert rc == 0
    assert "3 cells" in md and "grades 1 of 27" in md
    assert "did not simulate" not in md
    sec = md.split("## Findings and their trackers", 1)[1]
    assert "2 cells with grade withheld (klt status `error`) -- no design-iteration tracker." in sec
    assert "#188" not in sec


def test_fallback_only_is_counted_at_the_fallback_rung(tmp_path):
    cells = [("hbt_typ", 27.0, 0.8, 4.0, 0.35), ("hbt_wcs", -40.0, 0.72, 4.0, 0.35)]
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, cells))
    assert rc == 0
    sec = md.split("## Findings and their trackers", 1)[1]
    assert "Power gain: 2 cells at the Fallback rung (`fallback`)" in sec
    assert "Input match (S11): 2 cells at the Fallback rung (`fallback`)" in sec
    assert "below the Fallback rung" not in sec and "`missed`" not in sec


def test_an_all_met_matrix_report_links_nothing(tmp_path):
    # S21 6.32 (16 dB) met; S11 0.0032 (-49.9 dB) met; nothing errored.
    cells = [("hbt_typ", 27.0, 0.8, 6.32, 0.0032),
             ("hbt_wcs", -40.0, 0.72, 6.32, 0.0032)]
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, cells))
    assert rc == 0
    sec = md.split("## Findings and their trackers", 1)[1]
    assert "No verdict falls below its rung" in sec
    assert "#172" not in sec and "#188" not in sec


# --- the cell label and the rung are the shared ones (issue #221) ------------


def test_the_cell_helpers_are_the_shared_ones():
    """Not a private copy: the same three function objects every record uses."""
    import pvt_cells
    assert AC.cell_of is pvt_cells.cell_of
    assert AC.cell_md is pvt_cells.cell_md
    assert AC.rung is pvt_cells.rung


def test_an_errored_corner_with_a_null_supply_is_named_not_crashed(tmp_path):
    """The one input the two copies disagreed on.

    The AC copy indexed `supply_v` straight away, so a corner whose supply is
    an explicit null -- not an absent key -- crashed the renderer before it
    wrote a record; the Psat copy fell back to the nominal supply. The shared
    helper keeps the Psat behavior: the corner is listed, its grade withheld.
    """
    corners = _corners(tmp_path, [("hbt_typ", 27.0, 0.8, 0.5, 0.3)])
    corners.append({"corner_id": "hbt_wcs/0.720V/125C", "process": "hbt_wcs",
                    "temperature_c": 125.0, "status": "error", "supply_v": None})
    rc, md = _render(tmp_path, "gain", corners)
    assert rc == 0
    withheld = md.split("## Cells with figures withheld", 1)[1]
    assert f"`hbt_wcs` / 125 C / {gdb.VCC_NOM_V:g} V" in withheld
    assert "klt status `error`, grade withheld" in withheld


# --- the band figures are reduced once, by the shared sparams function (issue #301)

TWO_PASSING_CELLS = [("hbt_typ", 27.0, 0.8, 0.5, 0.3), ("hbt_wcs", -40.0, 0.72, 1.0, 0.7)]


@pytest.mark.parametrize(
    ("n_cells", "rc"),
    [(2, 0), (1, 0), (0, 1)],
    ids=["matrix", "nominal", "all_withheld"],
)
def test_a_gain_record_computes_no_stability_metric(tmp_path, monkeypatch, n_cells, rc):
    """Only the stability report consumes stability metrics (issue #301): the gain
    record never calls `stability` -- matrix, nominal and with every grade
    withheld alike -- while the stability record still calls it once per passing
    cell and withholds every grade, rc 1, when none passes."""
    cells = TWO_PASSING_CELLS[:n_cells]
    corners = _corners(tmp_path, cells) if cells else [{"status": "error"}, {"status": "error"}]
    calls = _spy(monkeypatch, "stability")
    rc_gain, _md = _render(tmp_path, "gain", corners)
    assert rc_gain == rc and calls == []
    rc_st, _md = _render(tmp_path, "stability", corners)
    assert rc_st == rc and len(calls) == n_cells


@pytest.mark.parametrize("n_cells", [2, 1], ids=["matrix", "nominal"])
def test_a_gain_record_reduces_each_cell_once_through_the_shared_band_extrema(
        tmp_path, monkeypatch, n_cells):
    """One `sparams.band_extrema` call per passing cell (issue #301): the table
    row and the worst-cell summary read the same reduction, and the stability
    record reduces no band figures."""
    corners = _corners(tmp_path, TWO_PASSING_CELLS[:n_cells])
    calls = _spy(monkeypatch, "band_extrema")
    rc, _md = _render(tmp_path, "gain", corners)
    assert rc == 0 and len(calls) == n_cells
    rc, _md = _render(tmp_path, "stability", corners)
    assert rc == 0 and len(calls) == n_cells


def test_matrix_grades_and_the_worst_cell_compare_unrounded_figures(tmp_path):
    """Display rounding is applied after the reduction (issue #301): both cells
    print the same 10.00 / -8.00 dB, and only the cell truly above the S21
    Fallback and truly below the S11 Fallback grades `fallback`."""
    cells = [("hbt_typ", 27.0, 0.8, 10 ** (10.0004 / 20), 10 ** (-8.0004 / 20)),
             ("hbt_wcs", -40.0, 0.72, 10 ** (9.9996 / 20), 10 ** (-7.9996 / 20))]
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, cells))
    assert rc == 0
    assert [ln for ln in md.splitlines() if ln.startswith("| `")] == [
        "| `hbt_typ` / 27 C / 0.8 V | 10.00 | -8.00 | fallback | fallback |",
        "| `hbt_wcs` / -40 C / 0.72 V | 10.00 | -8.00 | missed | missed |"]
    assert "**Worst cell over the matrix**: min S21 10.00 dB, worst S11 -8.00 dB." in md


def test_a_nominal_gain_report_keeps_the_per_frequency_s22_column(tmp_path):
    """The reduction replaces the band summary line only: the per-frequency table
    keeps its S22 column (issue #301)."""
    rc, md = _render(tmp_path, "gain", _corners(tmp_path, TWO_PASSING_CELLS[:1]))
    assert rc == 0
    assert "| f (MHz) | S21 (dB) | S11 (dB) | S22 (dB) |" in md.splitlines()
    rows = [ln for ln in md.splitlines() if ln.startswith("| 24")]
    assert [ln.split("|")[4].strip() for ln in rows] == ["-10.46"] * 3


# --- archived reports replay from a checkout (issue #265) ---------------------

RID = "20261202-000000-deadbee"


def _archived_run(run, cells):
    """A run as `sim_run_one` writes it and the archive keeps it: the report
    `<run>/ac_<kind>.report.json` beside the subtree named after it, the shard
    job and corner directories inside, each sidecar named by its submit-host
    path. -> the report path."""
    corners = []
    for i, (proc, temp, vcc, s21, s11) in enumerate(cells):
        corner = gdb.klt_corner_id(proc, {"vcc": vcc}, temp)
        side = run / "ac_gain" / f"klt-sim-{i:012x}" / corner / "complex_vectors.json"
        side.parent.mkdir(parents=True)
        _sidecar(str(side), s21, s11)
        corners.append({"corner_id": corner, "process": proc, "temperature_c": temp,
                        "status": "pass", "supply_v": {"vcc": vcc},
                        "artifacts": {"complex_vectors": str(side)}})
    run.mkdir(parents=True, exist_ok=True)
    report = run / "ac_gain.report.json"
    report.write_text(json.dumps(
        {"environment": {"backend": "test", "remote": "n/a"}, "corners": corners}))
    return report


def _render_report(kind, report_path):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = AC.main(["ac_record.py", kind, "rid", "deadbee", "0",
                      "klt 0.9.1", "ngspice-47", str(report_path)])
    return rc, buf.getvalue()


def _relocated(tmp_path, kind, cells):
    """A run recorded on the submit host, then the whole tree moved to a fresh
    checkout (what `git clone` gives a reader). -> (the relocated report, the
    same report with every sidecar named by its path in the checkout)."""
    submit_host = tmp_path / "submit-host"
    report = _archived_run(submit_host / "sim" / f"ac-{kind}" / "corners" / RID, cells)
    checkout = tmp_path / "fresh-checkout"
    shutil.move(str(submit_host), checkout)
    moved = checkout / report.relative_to(submit_host)
    rep = json.loads(moved.read_text())
    for c in rep["corners"]:
        side = Path(c["artifacts"]["complex_vectors"])
        c["artifacts"]["complex_vectors"] = str(checkout / side.relative_to(submit_host))
    direct = moved.parent / "direct.json"
    direct.write_text(json.dumps(rep))
    return moved, direct


def test_a_relocated_matrix_gain_report_replays_from_the_checkout(tmp_path):
    cells = [("hbt_typ", 27.0, 0.8, 0.5, 0.3), ("hbt_wcs", -40.0, 0.72, 1.0, 0.7)]
    rc, md = _render_report("gain", _relocated(tmp_path, "gain", cells)[0])
    assert rc == 0
    assert "grades 2 of 27 declared cells" in md
    table = md.split("## Per-cell band results", 1)[1]
    assert "| missed | met |" in table
    assert "-6.02" in table and "-10.46" in table and "-3.10" in table
    assert "**Worst cell over the matrix**: min S21 -6.02 dB, worst S11 -3.10 dB." in md


def test_a_relocated_matrix_stability_report_replays_from_the_checkout(tmp_path):
    cells = [("hbt_typ", 27.0, 0.8, 0.8, 0.3), ("hbt_bcs", 125.0, 0.88, 0.8, 0.3)]
    rc, md = _render_report("stability", _relocated(tmp_path, "stability", cells)[0])
    assert rc == 0
    assert "| mu > 1 |" in md and "**Worst cell over the matrix**" in md
    assert "`hbt_bcs` / 125 C / 0.88 V" in md


def test_a_relocated_nominal_report_replays_from_the_checkout(tmp_path):
    cells = [("hbt_typ", 27.0, 0.8, 6.32, 0.0032)]
    rc, md = _render_report("gain", _relocated(tmp_path / "gain", "gain", cells)[0])
    assert rc == 0
    assert "## Band results (3 points, 2410-2490 MHz)" in md.splitlines()
    assert (f"min S21 over band {20 * math.log10(6.32):.2f} dB, "
            f"worst S11 {20 * math.log10(0.0032):.2f} dB.") in md
    rc, md = _render_report("stability", _relocated(tmp_path / "stability", "stability", cells)[0])
    assert rc == 0
    assert "- min mu = " in md and "| f (GHz) | mu | k | abs(delta) | S21 (dB) |" in md


@pytest.mark.parametrize("kind", ["gain", "stability"])
def test_the_archive_lookup_and_a_direct_path_render_the_same_record(tmp_path, kind):
    """The numerical agreement the lookup must not touch: the relocated report,
    read through the archive lookup, renders byte-identically to the same
    report with every sidecar named by its path in the checkout."""
    cells = [("hbt_typ", 27.0, 0.8, 6.32, 0.0032), ("hbt_wcs", -40.0, 0.72, 0.5, 0.3)]
    moved, direct = _relocated(tmp_path, kind, cells)
    rc_lookup, md_lookup = _render_report(kind, moved)
    rc_direct, md_direct = _render_report(kind, direct)
    assert (rc_lookup, rc_direct) == (0, 0)
    assert md_lookup == md_direct
    for proc, temp, vcc, _s21, _s11 in cells:   # both cells graded from the archive's copies
        assert f"`{proc}` / {temp:g} C / {vcc:g} V" in md_lookup


def test_the_sidecar_reader_is_the_shared_one():
    """Not a private copy: the reader the pilot's AC draw loop uses as well."""
    import complex_vectors
    assert AC.load_complex_vectors is complex_vectors.load_complex_vectors


def _names_sidecars(report):
    """A committed report that names complex-vector sidecars on a passing corner
    (the two earliest reports of each bench predate the artifact and do not)."""
    with open(report) as fh:
        rep = json.load(fh)
    return any(c["status"] == "pass" and (c.get("artifacts") or {}).get("complex_vectors")
               for c in rep["corners"])


def _figures(md):
    """The per-cell grades and figures of a record: its table rows and the band /
    worst-cell lines that restate them."""
    return [ln for ln in md.splitlines()
            if ln.startswith(("|", "**Worst cell", "- min mu =")) or "min S21 over band" in ln]


def _committed_ac_reports():
    paths = subprocess.check_output(
        ["git", "ls-tree", "-r", "--name-only", "-z", "HEAD", "--",
         "sim/ac-gain/corners", "sim/ac-stability/corners"], cwd=REPO, text=True)
    return [Path(REPO) / p for p in paths.split("\0")
            if Path(p).match("corners/*/*.report.json")]


@pytest.mark.parametrize("report", _committed_ac_reports(), ids=lambda p: "/".join(p.parts[-3:]))
def test_every_committed_ac_report_replays_from_the_checkout(report):
    """The issue's reproduction over the whole archive: every sidecar is recorded
    at its submit host's path, which no checkout has, and every report renders
    from the committed copies beside it -- reproducing the per-cell grades and
    figures of the committed record, nominal and PVT-matrix runs alike."""
    if not _names_sidecars(report):
        pytest.skip("Report has no complex-vector sidecars on passing corners")
    kind = report.parents[2].name.removeprefix("ac-")
    rc, md = _render_report(kind, report)
    assert rc == 0, md
    assert md.startswith(f"# ac-{kind} record rid")
    # Which passives the run used is the report's own fact: reports from before
    # decision record 0008 name no cornerRES.lib, later ones do.
    pdk_passives = "cornerRES.lib" in report.read_text()
    assert ("PDK devices (`cap_cmim`, `rppd`)" in md) == pdk_passives
    assert ("ideal capacitor and resistor cards" in md) != pdk_passives
    assert "`cornerHBT.lib`" in md and ("cornerRES.lib" in md) == pdk_passives
    record = report.parents[2] / "records" / (report.parent.name + ".md")
    figures = _figures(md)
    assert figures
    with open(record) as fh:
        assert figures == _figures(fh.read())


def test_a_matrix_report_describes_the_stabilised_input_it_measured():
    stabilised, placeholder = AC._network_md(True), AC._network_md(False)
    assert "Rin`/`Rshm`/`Rsho`/`Rdchoke" in stabilised
    assert "not matched" not in stabilised
    assert "not matched" in placeholder and "Rin" not in placeholder
