"""`backoff_record.py` publishes the two DRAFT rows from a committed matrix record.

Issue #386: the spec reports PAE at Psat - 6 dB and the harmonics at Psat and at
Psat - 6 dB, the committed matched matrix record holds the per-point data, and
no record reduced it. The derived record must name its source by file and
SHA-256, re-reduce the source's cells to exactly the figures the source stores
(or refuse them the same way), keep the DRAFT status with no threshold and no
verdict, state the bench's harmonic terminations beside the figures, and sit in
`sim/psat-sweep/records/` without being picked up as a matrix reference. No
simulator or PDK is needed.
"""
import contextlib
import hashlib
import io
import json
import os
import sys
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gen_dut_benches as gdb  # noqa: E402
import pvt_cells  # noqa: E402
import rf_extract as rx  # noqa: E402
from provenance import sha  # noqa: E402
from script_loader import load_script  # noqa: E402
from test_psat_record import (NOT_REACHED_POINTS, _draft_rows_render, _limiter_points,
                              _point)  # noqa: E402

BO = load_script("_backoff_record", "sim/psat-sweep/backoff_record.py")
PR = load_script("_p1dbref_record_for_backoff", "sim/psat-sweep/p1dbref_record.py")
RECORDS = Path(REPO) / "sim" / "psat-sweep" / "records"
SOURCE = RECORDS / "20261121-003533-b2746d0-match.json"
DERIVED = RECORDS / "20261121-003533-b2746d0-match-backoff.json"


def _cell(proc, temp, vcc, points, refused=None):
    """One source-record cell as `psat_record.render_matrix` writes it."""
    error = None
    red = None
    try:
        red = rx.reduce_sweep(sorted(points, key=lambda p: p["p_in_w"]))
    except rx.ExtractError as e:
        error = refused or {"code": e.code, "message": str(e)}
    return {"cell": {"process": proc, "temperature_c": temp, "vcc": vcc},
            "points": points, "failures": [], "reduction": red, "reduction_error": error,
            "s11_large_worst_db": -10.0, "worst_stress": points[0]["stress"]}


def _source(**overrides):
    """A matched matrix record: one cell that reaches back-off, one that does not,
    and one the source refused (`SWEEP_STEP_TOO_COARSE`: 2 dB drive steps)."""
    coarse = [_point(p, p + 20, 0.3, -20.0, -30.0) for p in (-20.0, -18.0, -16.0, -14.0, -12.0)]
    return {"record_id": "synthetic-matrix", "bench": "psat_sweep_match", "pvt_matrix": True,
            "dut": {"netlist_sha256": gdb.netlist_sha256()},
            "output_network": json.loads(SOURCE.read_bytes())["output_network"],
            "cells": [_cell("hbt_typ", 27.0, 0.8, _limiter_points()),
                      _cell("hbt_wcs", 27.0, 0.72, NOT_REACHED_POINTS),
                      _cell("hbt_bcs", -40.0, 0.8, coarse,
                            refused={"code": "SWEEP_STEP_TOO_COARSE", "message": "synthetic refusal"})],
            **overrides}


def _run(tmp_path, source, name="29991231-000000-ffffff-match.json"):
    src = tmp_path / name
    src.write_text(json.dumps(source))
    out = tmp_path / (src.stem + "-backoff.json")
    rc = BO.main(["backoff_record.py", "deadbee", "0", str(src), str(out)])
    md = out.with_suffix(".md")
    return rc, md.read_text() if md.exists() else "", out


# --- the published record, against the source it was derived from -------------


def test_the_published_derived_record_names_its_source_by_hash_and_leaves_it_unchanged():
    doc = json.loads(DERIVED.read_text())
    src = doc["source_record"]
    assert src["file"] == SOURCE.name and src["record_id"] == SOURCE.stem
    assert src["sha256"] == hashlib.sha256(SOURCE.read_bytes()).hexdigest() == sha(SOURCE)
    assert doc["derived"] is True and "pvt_matrix" not in doc   # never a matrix reference
    assert doc["backoff_db"] == rx.BACKOFF_DB == 6.0
    assert "linear in P_out (dB)" in doc["interpolation"]
    cells = doc["cells"]
    assert len(cells) == 27                                  # every source cell, refused ones too
    refused = [c for c in cells if c["reduction"] is None]
    assert [(c["cell"]["process"], c["cell"]["temperature_c"], c["cell"]["vcc"]) for c in refused] == [
        ("hbt_bcs", -40.0, 0.8), ("hbt_bcs", -40.0, 0.88)]
    assert {c["reduction_error"]["code"] for c in refused} == {"SWEEP_STEP_TOO_COARSE"}
    reached = [c for c in cells if c["reduction"] is not None]
    assert len(reached) == 25
    assert all(c["reduction"]["backoff_status"] == "reached" for c in reached)
    for c in reached:
        red = c["reduction"]
        assert red["backoff_p_out_dbm"] == pytest.approx(red["psat_dbm"] - 6.0, abs=1e-12)
        assert red["pae_at_backoff"] is not None and red["h2_dbc_at_backoff"] is not None
    # DRAFT, no threshold, no verdict -- and the bench's harmonic terminations stated
    # beside the figures, as published in the historical source record.
    md = DERIVED.with_suffix(".md").read_text()
    assert "DRAFT rows, no threshold, no verdict" in md
    assert "no simulation" in md.lower() and "Nothing was re-simulated" in md
    source_md = SOURCE.with_suffix(".md").read_text()
    published_load = next(line for line in source_md.splitlines() if line.startswith("- Load:"))
    assert published_load in md.splitlines()
    assert "0.49 +15.19j ohm at 2 f0 and 0.22 +27.15j ohm at 3 f0" in md
    assert ("**after the ideal off-chip L-section, not at the collector**" in md)
    assert src["sha256"] in md and SOURCE.name in md
    assert BO.INTERPOLATION in md
    assert "rung" not in md.lower()
    for rung in ("`met`", "`fallback`", "`missed`"):
        assert rung not in md
    for c in cells:
        assert pvt_cells.cell_md(c["cell"]) in md
    detail = md.split("## Per-cell detail", 1)[1]
    for c in refused:
        block = detail.split("### " + pvt_cells.cell_md(c["cell"]), 1)[1].split("### ", 1)[0]
        assert "Reduction refused, as in the source record: `SWEEP_STEP_TOO_COARSE`" in block
        assert "No back-off or harmonic figure" in block
    table = md.split("## Per-cell figures", 1)[1].split("## Per-cell detail", 1)[0]
    rows = [ln for ln in table.splitlines() if ln.startswith("| `hbt_")]
    assert len(rows) == 27 and all(ln.count("|") == 10 for ln in rows)


def test_reducing_the_committed_source_again_reproduces_the_published_record():
    """The published record is what today's `reduce_sweep` derives from today's
    source bytes: every stored Psat, P1dB and peak PAE figure is reproduced
    exactly, every refusal kept, and every back-off / harmonic figure the same."""
    source = json.loads(SOURCE.read_bytes())
    cells, ranges = BO.derive(source)
    assert [(c["reduction_error"] or {}).get("code") for c in cells
            if c["reduction"] is None] == ["SWEEP_STEP_TOO_COARSE"] * 2
    for c, entry in zip(cells, source["cells"]):
        assert c["cell"] == entry["cell"]
        if entry["reduction"] is None:
            assert c["reduction"] is None and c["reduction_error"] == entry["reduction_error"]
            continue
        for key in BO.STORED_KEYS:
            assert c["reduction"][key] == entry["reduction"][key], (c["cell"], key)
    doc = json.loads(DERIVED.read_bytes())
    assert doc["cells"] == cells and doc["ranges"] == ranges


# --- synthetic sources --------------------------------------------------------


def test_derived_conditions_agree_with_the_current_matched_matrix(tmp_path):
    matrix_md, matrix = _draft_rows_render(tmp_path, [
        (("hbt_typ", 27.0, 0.8), _limiter_points()),
        (("hbt_wcs", 27.0, 0.72), NOT_REACHED_POINTS),
    ])
    assert "The DUT uses PDK devices (`cap_cmim`, `rppd`) for `Cin`, `Cblock` and `Rb`" in matrix_md

    out = tmp_path / "rec-draft-backoff.json"
    assert BO.main(["backoff_record.py", "deadbee", "0", str(tmp_path / "rec-draft.json"),
                    str(out)]) == 0
    derived_md = out.with_suffix(".md").read_text()
    load = next(line for line in matrix_md.splitlines() if line.startswith("- Load:"))
    assert load in derived_md.splitlines()
    net = matrix["output_network"]
    for md in (matrix_md, derived_md):
        conditions = next(line for line in md.splitlines() if line.startswith("H2 and H3 are"))
        assert "nominal on-chip blocking capacitance" in conditions
        assert "ideal-element calculation" in conditions
        for harmonic in ("2 f0", "3 f0"):
            assert f"{gdb.z_md(net, harmonic)} at {harmonic}" in conditions
    assert "DUT passive models" in derived_md and "`rec-draft.md`" in derived_md
    assert "ideal passives" not in derived_md
    assert "`Cin`" not in derived_md and "`Cblock`" not in derived_md


@pytest.mark.parametrize("offset", [0.0, -1e-12, 1e-12])
def test_both_records_report_the_measured_interior_backoff_point(tmp_path, offset):
    # Psat is 6 dBm. Drive point 2 lands on 0 dBm within conversion roundoff.
    points = [_point(-20 + k / 2, -1 + k / 2, 0.3, None, -40.0) for k in range(15)]
    points[2] = _point(-19, offset, 0.21, -35.0, None)
    matrix_md, matrix = _draft_rows_render(tmp_path, [(("hbt_typ", 27.0, 0.8), points)])
    rc, derived_md, out = _run(tmp_path, matrix)
    assert rc == 0
    for md, record in ((matrix_md, matrix), (derived_md, json.loads(out.read_text()))):
        red = record["cells"][0]["reduction"]
        assert red["h2_dbc_at_backoff"] == -35.0
        assert red["h3_dbc_at_backoff"] is None
        assert red["pae_at_backoff"] == 0.21
        assert red["backoff_bracket"] == [2, 2]
        assert red["backoff_p_in_dbm"] == pytest.approx(-19.0)
        detail = md.split("## Per-cell detail", 1)[1]
        assert "PAE 21.0 %, H2 -35.0 dBc, H3 None" in detail
        assert "measured at P_in -19.00 dBm" in detail


def test_derive_reports_each_cell_and_keeps_the_sources_refusal(tmp_path):
    rc, md, out = _run(tmp_path, _source())
    assert rc == 0
    doc = json.loads(out.read_text())
    a, b, c = doc["cells"]
    assert a["reduction"]["backoff_status"] == "reached"
    assert b["reduction"]["backoff_status"] == "not_reached"
    assert c["reduction"] is None and c["reduction_error"] == {
        "code": "SWEEP_STEP_TOO_COARSE", "message": "synthetic refusal"}
    assert c["bracket_p_in_dbm"] is None and b["bracket_p_in_dbm"] is None
    assert a["bracket_p_in_dbm"] == pytest.approx([-15.5, -15.0])
    assert doc["ranges"]["pae_at_backoff"] == [a["reduction"]["pae_at_backoff"]] * 2
    assert doc["ranges"]["h3_dbc_at_psat"] == [-31.0, -30.0]     # the not-reached cell too
    assert doc["source_record"] == {
        "file": "29991231-000000-ffffff-match.json", "record_id": "synthetic-matrix",
        "sha256": hashlib.sha256((tmp_path / "29991231-000000-ffffff-match.json").read_bytes()).hexdigest()}
    assert doc["record_id"] == out.stem == "29991231-000000-ffffff-match-backoff"
    assert md.startswith("# psat-sweep record 29991231-000000-ffffff-match-backoff -- "
                         "PAE at back-off and the harmonics, derived from `synthetic-matrix`")
    table = md.split("## Per-cell figures", 1)[1].split("## Per-cell detail", 1)[0]
    rows = [ln.split("|")[1:-1] for ln in table.splitlines() if ln.startswith("| `hbt_")]
    ra = a["reduction"]
    assert [c.strip() for c in rows[0]] == [
        "`hbt_typ` / 27 C / 0.8 V", f"{ra['psat_dbm']:.2f}", f"{ra['backoff_p_out_dbm']:.2f}",
        f"{ra['backoff_p_in_dbm']:.2f}", f"{100 * ra['pae_at_backoff']:.1f}",
        f"{ra['h2_dbc_at_psat']:.1f}", f"{ra['h3_dbc_at_psat']:.1f}",
        f"{ra['h2_dbc_at_backoff']:.1f}", f"{ra['h3_dbc_at_backoff']:.1f}"]
    assert [c.strip() for c in rows[1]][2:] == [
        "not reached", "not reached", "not reached", "-20.0", "-30.0", "not reached", "not reached"]
    assert [c.strip() for c in rows[2]][1:] == ["--"] * 8
    assert ("**Range over the 1 cell that reaches back-off** (DRAFT rows, no threshold, no "
            "verdict): PAE at Psat - 6 dB ") in table
    assert ("Re-reduction check: 2 cells reduced again, each to exactly the Psat, P1dB and "
            "peak PAE the source record stores; 1 refused again (SWEEP_STEP_TOO_COARSE); "
            "back-off reached in 1 of the 2 reducing cells.") in md
    assert "- Commit: `deadbee`" in md.splitlines()
    detail = md.split("## Per-cell detail", 1)[1]
    assert ("- At Psat - 6 dB (P_out 3.59 dBm, P_in -15.29 dBm): PAE 10.3 %, H2 -22.6 dBc, "
            "H3 -35.6 dBc; interpolated between P_in -15.50 and -15.00 dBm, a 0.50 dB "
            "drive step.") in detail
    assert "Back-off not reached: the lowest drive of this cell's sweep already sits above" in detail
    assert "- Reduction refused, as in the source record: `SWEEP_STEP_TOO_COARSE` -- synthetic refusal" in detail


@pytest.mark.parametrize("change", ["drifted figure", "reduced here, refused there",
                                    "refused here, reduced there", "both outcomes, refused",
                                    "both outcomes, reduced", "no outcome", "no network",
                                    "inconsistent network",
                                    "refused with another code", "bare bench", "no matrix flag"])
def test_a_source_the_reduction_cannot_reproduce_is_refused(tmp_path, change):
    source = _source()
    if change == "drifted figure":
        source["cells"][0]["reduction"]["psat_dbm"] += 0.01
    elif change == "reduced here, refused there":
        source["cells"][0]["reduction"] = None
        source["cells"][0]["reduction_error"] = {"code": "SWEEP_TOO_SHORT", "message": "x"}
    elif change == "refused here, reduced there":
        source["cells"][2]["reduction"] = dict(source["cells"][0]["reduction"])
        source["cells"][2]["reduction_error"] = None
    elif change == "both outcomes, refused":
        source["cells"][2]["reduction"] = {**source["cells"][0]["reduction"], "psat_dbm": 123.0}
    elif change == "both outcomes, reduced":
        source["cells"][0]["reduction_error"] = {"code": "SWEEP_TOO_SHORT", "message": "x"}
    elif change == "no outcome":
        source["cells"][2]["reduction_error"] = None
    elif change == "no network":
        del source["output_network"]
    elif change == "inconsistent network":
        source["output_network"]["ls_h"] *= 1.01
    elif change == "refused with another code":
        source["cells"][2]["reduction_error"]["code"] = "SWEEP_TOO_SHORT"
    elif change == "bare bench":
        source["bench"] = "psat_sweep"
    else:
        del source["pvt_matrix"]
    rc, md, out = _run(tmp_path, source)
    assert rc == 2 and md == "" and not out.exists()


@pytest.mark.parametrize("taken", ["json", "md", "source", "source symlink",
                                   "source hard link", "dangling md link", "not .json"])
def test_an_existing_path_is_never_overwritten(tmp_path, taken):
    src = tmp_path / "29991231-000000-ffffff-match.json"
    src.write_text(json.dumps(_source()))
    before = src.read_bytes()
    out = tmp_path / "out.json"
    kept = None
    if taken in ("json", "md"):
        kept = out.with_suffix("." + taken)
        kept.write_text("published")
    elif taken == "source":
        out = src
    elif taken == "source symlink":
        out.symlink_to(src)
    elif taken == "source hard link":
        os.link(src, out)
    elif taken == "dangling md link":
        out.with_suffix(".md").symlink_to(tmp_path / "elsewhere")
    else:
        out = tmp_path / "out.md"
    listing = sorted(os.listdir(tmp_path))
    assert BO.main(["backoff_record.py", "deadbee", "0", str(src), str(out)]) == 2
    assert src.read_bytes() == before and sorted(os.listdir(tmp_path)) == listing
    if kept is not None:
        assert kept.read_text() == "published"


def test_a_repeated_destination_keeps_the_first_record(tmp_path):
    rc, md, out = _run(tmp_path, _source())
    first = out.read_bytes()
    assert rc == 0
    assert _run(tmp_path, _source(record_id="another"))[:2] == (2, md)
    assert out.read_bytes() == first


def test_conditions_are_the_recorded_ones_across_a_live_dut_change(tmp_path, monkeypatch):
    for name in ("before", "after"):
        (tmp_path / name).mkdir()
    rc, md, _ = _run(tmp_path / "before", _source())
    source = _source()
    netlist = tmp_path / "changed.spice"
    text = gdb.NETLIST.read_text()
    assert "Nx=10" in text
    netlist.write_text(text.replace("Nx=10", "Nx=8"))
    monkeypatch.setattr(gdb, "NETLIST", netlist)
    assert gdb.psat_bench("match")["network"]["nx"] == 8
    # Same source content but for the netlist hash taken after the change.
    source["dut"]["netlist_sha256"] = json.loads(
        (tmp_path / "before" / "29991231-000000-ffffff-match.json").read_text())["dut"]["netlist_sha256"]
    rc2, md2, _ = _run(tmp_path / "after", source)
    assert rc == rc2 == 0 and md2 == md
    # The source network predates the #172 shunts, so the replay states the load
    # that run had, with no `Rsho`/`Rdchoke` borrowed from the live netlist.
    assert "0.49 +15.19j ohm at 2 f0" in md2
    assert "0.22 +27.15j ohm at 3 f0" in md2
    assert "excludes the on-chip `Lchoke`" in md2


def test_at_psat_ranges_are_rendered_when_no_cell_reaches_back_off(tmp_path):
    source = _source()
    source["cells"] = source["cells"][1:2]
    rc, md, out = _run(tmp_path, source)
    assert rc == 0
    assert json.loads(out.read_text())["ranges"]["pae_at_backoff"] is None
    assert "No cell reaches Psat - 6 dB" in md
    assert "H2 at Psat -20.0..-20.0 dBc; H3 at Psat -30.0..-30.0 dBc." in md
    assert "PAE at Psat - 6 dB " not in md.split("## Per-cell detail")[0].split("**Range over")[1]


def test_the_derived_record_is_never_selected_as_a_matrix_reference(tmp_path, monkeypatch):
    """`select_reference` scans `records/*.json` newest first for a matrix with the
    current DUT; a derived record there must be skipped, not selected or crashed on."""
    records = tmp_path / "records"
    records.mkdir()
    baseline_hash = json.loads(SOURCE.with_suffix(".dut.json").read_text())["netlist_sha256"]
    monkeypatch.setattr(gdb, "netlist_sha256", lambda: baseline_hash)
    derived = records / DERIVED.name
    derived.symlink_to(DERIVED)
    derived.with_suffix(".md").symlink_to(DERIVED.with_suffix(".md"))
    with contextlib.redirect_stdout(io.StringIO()):
        assert PR.main(["p1dbref_record.py", "--select-matrix", str(records)]) == 2
        (records / SOURCE.name).symlink_to(SOURCE)
        (records / SOURCE.with_suffix(".dut.json").name).symlink_to(SOURCE.with_suffix(".dut.json"))
        assert PR.main(["p1dbref_record.py", "--select-matrix", str(records)]) == 0
    # `records/*.json` also sorts the derived stem AFTER its source, so a newest-first
    # scan meets the source first even if both were references.
    assert sorted((SOURCE.name, DERIVED.name), reverse=True)[0] == SOURCE.name
