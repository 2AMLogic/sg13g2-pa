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
from test_psat_record import NOT_REACHED_POINTS, _limiter_points, _point  # noqa: E402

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
            "cells": [_cell("hbt_typ", 27.0, 0.8, _limiter_points()),
                      _cell("hbt_wcs", 27.0, 0.72, NOT_REACHED_POINTS),
                      _cell("hbt_bcs", -40.0, 0.8, coarse,
                            refused={"code": "SWEEP_STEP_TOO_COARSE", "message": "synthetic refusal"})],
            **overrides}


def _run(tmp_path, source, name="29991231-000000-ffffff-match.json"):
    src = tmp_path / name
    src.write_text(json.dumps(source))
    out = tmp_path / (src.stem + "-backoff.json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = BO.main(["backoff_record.py", "deadbee", "0", str(src), str(out)])
    return rc, buf.getvalue(), out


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
    # beside the figures, from the bench rather than retyped.
    md = DERIVED.with_suffix(".md").read_text()
    assert "DRAFT rows, no threshold, no verdict" in md
    assert "no simulation" in md.lower() and "Nothing was re-simulated" in md
    assert gdb.psat_bench("match")["terminations_md"] in md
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
                                    "refused with another code", "bare bench", "no matrix flag"])
def test_a_source_the_reduction_cannot_reproduce_is_refused(tmp_path, change):
    source = _source()
    if change == "drifted figure":
        source["cells"][0]["reduction"]["psat_dbm"] += 0.01
    elif change == "reduced here, refused there":
        source["cells"][2]["reduction_error"] = {"code": "SWEEP_TOO_COARSE", "message": "x"}
        source["cells"][2]["reduction"] = dict(source["cells"][0]["reduction"])
    elif change == "refused with another code":
        source["cells"][2]["reduction_error"]["code"] = "SWEEP_TOO_SHORT"
    elif change == "bare bench":
        source["bench"] = "psat_sweep"
    else:
        del source["pvt_matrix"]
    rc, md, out = _run(tmp_path, source)
    assert rc == 2 and md == "" and not out.exists()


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
