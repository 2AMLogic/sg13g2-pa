#!/usr/bin/env python3
"""Publish the two DRAFT rows from a committed matched Psat matrix record.

    backoff_record.py <git-sha> <dirty> <source-record.json> <out.json>

Writes ``<out.json>`` and the ``.md`` beside it, and creates both exclusively:
if either path already exists (a published record, the source, a link to
either) nothing is written.

A derived, append-only record: no simulation runs here. The spec reports
"PAE at back-off" at Psat - 6 dB and the "Harmonics (2nd, 3rd)" at Psat and at
Psat - 6 dB, and the committed matched matrix records carry `p_out_w`, `pae`,
`h2_dbc` and `h3_dbc` for every drive point but reduced none of them (issue
#386). This reducer reads such a record's JSON sidecar, reduces each cell's
points again with `rf_extract.reduce_sweep` -- which reports those figures
since the same change -- and writes the per-cell figures beside the source
record, naming it by file name and SHA-256. The source record is not edited.

The load and harmonic terminations are stated from the ``output_network`` the
source record stores, not from today's netlist.

What it checks on the way: every source cell must hold exactly one outcome (a
reduction or a refusal); a cell the source record reduced must reduce to
the same Psat, P1dB and peak PAE again (exactly; the same arithmetic on the
same points), and a cell it refused must be refused with the same code.
Either mismatch means this record would disagree with its source and is an
error, not a finding. Nothing here is a verdict: both rows are DRAFT, the
spec sets them no threshold, and the Supply row the matrix hangs off is DRAFT
too, so every figure is provisional exactly as the source record's are.
"""
import hashlib
import json
import math
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import gen_dut_benches as gdb  # noqa: E402
import rf_extract as rx  # noqa: E402
from finding_trackers import plural  # noqa: E402
from provenance import commit_line  # noqa: E402
from pvt_cells import cell_md  # noqa: E402
from psat_record import BACKOFF_KEYS, PSAT_HARMONIC_KEYS, draft_rows_md, range_md  # noqa: E402

# What a re-reduction owes the source record: every figure the stored
# reduction carries must come out of `reduce_sweep` again, unchanged.
STORED_KEYS = ("psat_dbm", "psat_index", "psat_at_sweep_end", "pae_at_psat", "peak_pae",
               "gain_linear_db", "p1db_status", "p1db_in_dbm", "p1db_out_dbm")
INTERPOLATION = ("linear in P_out (dB) between the two bracketing drive points of the "
                 "sweep: PAE as a fraction, the harmonics in dBc")


def _num(v, scale=1.0):
    """A table cell: the figure to 0.1, or `None` where the sweep has no value."""
    return "None" if v is None else f"{scale * v:.1f}"


def _dbc(v):
    return "None" if v is None else f"{v:.1f} dBc"


def derive_cell(cell_entry):
    """Reduce one source cell again; returns ``(reduction, error, bracket_p_in_dbm)``.

    ``reduction`` is None and ``error`` the refusal when `reduce_sweep` raises.
    A result the source record does not agree with raises ``ValueError``.
    ``bracket_p_in_dbm`` is the drive pair the back-off figures were
    interpolated between, None where there is none.
    """
    if (cell_entry["reduction"] is None) == (cell_entry["reduction_error"] is None):
        raise ValueError(f"{cell_md(cell_entry['cell'])}: the source record must hold "
                         "exactly one of a reduction and a refusal")
    points = sorted(cell_entry["points"], key=lambda p: p["p_in_w"])
    try:
        red = rx.reduce_sweep(points)
    except rx.ExtractError as e:
        return None, {"code": e.code, "message": str(e)}, None
    if cell_entry["reduction"] is None:
        raise ValueError(f"{cell_md(cell_entry['cell'])}: reduced here, refused in the "
                         f"source record ({cell_entry['reduction_error']})")
    drifted = [k for k in STORED_KEYS if red[k] != cell_entry["reduction"].get(k)]
    if drifted:
        raise ValueError(f"{cell_md(cell_entry['cell'])}: {', '.join(drifted)} differ from "
                         "the source record on the same points")
    bracket = None
    if red["backoff_bracket"] is not None:
        lo, hi = red["backoff_bracket"]
        bracket = [rx.dbm(points[lo]["p_in_w"]), rx.dbm(points[hi]["p_in_w"])]
    return red, None, bracket


def derive(source):
    """The derived figures of one matrix record: ``(cells, ranges)``.

    A cell the source record refused keeps that refusal -- the source's own
    error, verbatim -- unless reducing its points again does not refuse it the
    same way. ``ranges`` is the [min, max] over the cells with a figure, for
    every back-off and harmonic key.
    """
    cells = []
    for entry in source["cells"]:
        red, err, bracket = derive_cell(entry)
        if err is not None:
            stored = entry["reduction_error"]
            if stored is None:
                raise ValueError(f"{cell_md(entry['cell'])}: refused here with {err['code']}, "
                                 "reduced in the source record")
            if stored.get("code") != err["code"]:
                raise ValueError(f"{cell_md(entry['cell'])}: refused here with {err['code']}, "
                                 f"not with the source record's {stored.get('code')}")
            err = dict(stored)
        cells.append({"cell": entry["cell"], "n_points": len(entry["points"]),
                      "reduction": red, "reduction_error": err, "bracket_p_in_dbm": bracket})
    ranges = {}
    for key in BACKOFF_KEYS + PSAT_HARMONIC_KEYS:
        vals = [c["reduction"][key] for c in cells
                if c["reduction"] is not None and c["reduction"][key] is not None]
        ranges[key] = [min(vals), max(vals)] if vals else None
    return cells, ranges


def recorded_bench(source):
    """The load-side facts of the run that made ``source``, from its own network.

    The stored L-section must still be the one its stored load line and
    ``Cblock`` give at this code's f0 and load resistance; otherwise the
    terminations computed from it would not be the run's, and this raises.
    """
    net = source.get("output_network")
    try:
        w0 = 2.0 * math.pi * gdb.F0_HZ
        q = math.sqrt(gdb.RL_OHM / net["ropt_ohm"] - 1.0)
        pairs = ((net["q"], q), (net["cp_f"], q / (w0 * gdb.RL_OHM)),
                 (net["ls_h"], (q * net["ropt_ohm"] + 1.0 / (w0 * net["cblock_f"])) / w0))
        consistent = all(math.isclose(a, b, rel_tol=1e-9) for a, b in pairs)
    except (KeyError, TypeError, ZeroDivisionError) as exc:
        raise ValueError(f"source record has no usable output_network: {exc!r}") from exc
    if not consistent:
        raise ValueError("source record's output_network does not match this code's "
                         f"f0 ({gdb.F0_HZ:g} Hz) and load ({gdb.RL_OHM:g} ohm)")
    return gdb.match_load_facts(net)


def render(rid, git_sha, dirty, source, source_name, source_sha256, cells, ranges, bench):
    """The markdown record, as one string."""
    reduced = [c for c in cells if c["reduction"] is not None]
    reached = [c for c in reduced if c["reduction"]["backoff_status"] == "reached"]
    refused = [c for c in cells if c["reduction"] is None]
    bo = f"Psat - {rx.BACKOFF_DB:g} dB"
    o = []
    w = o.append
    w(f"# psat-sweep record {rid} -- PAE at back-off and the harmonics, derived from "
      f"`{source.get('record_id')}`")
    w("")
    w("**Derived record, no simulation.** Every figure here is **simulated** data "
      "already committed: the per-point `p_out_w`, `pae`, `h2_dbc` and `h3_dbc` of the "
      f"matched PVT matrix record `sim/psat-sweep/records/{source_name}` (SHA-256 "
      f"`{source_sha256}`), reduced again with `rf_extract.reduce_sweep` as it stands at "
      "the commit below, which reports the two rows the source record could not. "
      "Nothing was re-simulated, the source record's files are byte-unchanged, and this "
      "record adds to them rather than replacing anything they say. The conditions of "
      "the run itself -- models, backend, provenance -- are the source record's own "
      f"(`{source_name}` and its `.md`).")
    w("")
    w("**Provisional, like everything it is derived from.** The figures are through "
      "**ideal passives, off-chip match**: the DUT's own `Lchoke`, `Cblock`, `Cin` and "
      "every element of the off-chip L-section are lossless with no self-resonance, no "
      "inductor model is used (DR 0001 D-1 still deferred), and the Supply row is DRAFT "
      "(DR 0003 PROPOSED). No figure here is a result for an on-chip output network or "
      "a pass claim for any row.")
    w("")
    w("## Conditions")
    w("")
    w(f"- Source record: `sim/psat-sweep/records/{source_name}`, SHA-256 "
      f"`{source_sha256}` ({len(cells)} cells; `{source.get('record_id')}`).")
    w(f"- {bench['load_md']} {bench['terminations_md']}")
    w(f"- Interpolation: {INTERPOLATION}; the back-off drive is interpolated by the "
      "same fraction along the drive axis.")
    w(f"- Re-reduction check: {len(reduced)} cells reduced again, each to exactly the "
      "Psat, P1dB and peak PAE the source record stores; "
      + (f"{len(refused)} refused again "
         f"({', '.join(sorted({c['reduction_error']['code'] for c in refused}))}); "
         if refused else "0 refused; ")
      + f"back-off reached in {len(reached)} of the {len(reduced)} reducing cells.")
    w(commit_line(git_sha, dirty))
    w("")
    w("## Per-cell figures")
    w("")
    w("| Cell | Psat dBm | P_out at back-off dBm | P_in at back-off dBm | PAE at back-off % | "
      "H2 at Psat dBc | H3 at Psat dBc | H2 at back-off dBc | H3 at back-off dBc |")
    w("|---|---|---|---|---|---|---|---|---|")
    for c in cells:
        red = c["reduction"]
        if red is None:
            w(f"| {cell_md(c['cell'])} | -- | -- | -- | -- | -- | -- | -- | -- |")
            continue
        if red["backoff_status"] == "reached":
            front = (f"{red['backoff_p_out_dbm']:.2f} | {red['backoff_p_in_dbm']:.2f} | "
                     f"{_num(red['pae_at_backoff'], 100.0)}")
            back = f"{_num(red['h2_dbc_at_backoff'])} | {_num(red['h3_dbc_at_backoff'])}"
        else:
            front = "not reached | not reached | not reached"
            back = "not reached | not reached"
        w(f"| {cell_md(c['cell'])} | {red['psat_dbm']:.2f} | {front} | "
          f"{_num(red['h2_dbc_at_psat'])} | {_num(red['h3_dbc_at_psat'])} | {back} |")
    w("")
    for ln in draft_rows_md(bench):
        w(ln)
    w("")
    if not reached:
        w(f"**No cell reaches {bo} within its sweep**: nothing to report at back-off.")
    parts = [p for p in (
        range_md(f"PAE at {bo}", ranges["pae_at_backoff"], 100.0, " %"),
        range_md("H2 at Psat", ranges["h2_dbc_at_psat"], 1.0, " dBc"),
        range_md("H3 at Psat", ranges["h3_dbc_at_psat"], 1.0, " dBc"),
        range_md(f"H2 at {bo}", ranges["h2_dbc_at_backoff"], 1.0, " dBc"),
        range_md(f"H3 at {bo}", ranges["h3_dbc_at_backoff"], 1.0, " dBc"),
    ) if p]
    if parts:
        over = (f"Range over the {plural(len(reached), 'cell')} that "
                f"{'reaches' if len(reached) == 1 else 'reach'} back-off" if reached
                else "Range over the reducing cells")
        tail = (" The at-Psat ranges take every reducing cell; the back-off ranges, only "
                "those that reach it." if reached else "")
        w(f"**{over}** (DRAFT rows, no threshold, no verdict): " + "; ".join(parts)
          + "." + tail)
    w("")
    w("## Per-cell detail")
    w("")
    for c in cells:
        red, err, bracket = c["reduction"], c["reduction_error"], c["bracket_p_in_dbm"]
        w(f"### {cell_md(c['cell'])}")
        w("")
        if red is None:
            w(f"- Reduction refused, as in the source record: `{err['code']}` -- "
              f"{err['message']} ({c['n_points']} points). No back-off or harmonic figure.")
        else:
            w(f"- Harmonics at Psat ({red['psat_dbm']:.2f} dBm): H2 "
              f"{_dbc(red['h2_dbc_at_psat'])}, H3 {_dbc(red['h3_dbc_at_psat'])}.")
            if red["backoff_status"] == "reached":
                lo, hi = red["backoff_bracket"]
                how = ("the lowest-drive point itself, which sits on that level" if lo == hi else
                       f"interpolated between P_in {bracket[0]:.2f} and {bracket[1]:.2f} dBm, a "
                       f"{bracket[1] - bracket[0]:.2f} dB drive step")
                w(f"- At {bo} (P_out {red['backoff_p_out_dbm']:.2f} dBm, P_in "
                  f"{red['backoff_p_in_dbm']:.2f} dBm): PAE {_num(red['pae_at_backoff'], 100.0)} %, H2 "
                  f"{_dbc(red['h2_dbc_at_backoff'])}, H3 {_dbc(red['h3_dbc_at_backoff'])}; "
                  f"{how}.")
            else:
                w(f"- Back-off not reached: the lowest drive of this cell's sweep already "
                  f"sits above {bo} (no extrapolation).")
        w("")
    return "\n".join(o) + "\n"


def publish(files):
    """Create every ``(path, text)``, or none: an existing path is never opened."""
    made = []
    try:
        for path, text in files:
            with open(path, "x", encoding="utf-8") as fh:
                made.append(path)
                fh.write(text)
    except OSError:
        for path in made:
            os.unlink(path)
        raise


def main(argv):
    if len(argv) != 5:
        print("usage: backoff_record.py <git-sha> <dirty> <source-record.json> <out.json>",
              file=sys.stderr)
        return 2
    git_sha, dirty, source_path, out_json = argv[1:5]
    try:
        data = Path(source_path).read_bytes()
        source = json.loads(data)
        if (not isinstance(source, dict) or source.get("bench") != "psat_sweep_match"
                or source.get("pvt_matrix") is not True):
            raise ValueError(f"{source_path}: expected a matched PVT matrix record")
        bench = recorded_bench(source)
        cells, ranges = derive(source)
        out = Path(out_json)
        if out.suffix != ".json":
            raise ValueError(f"{out_json}: the output path must end in .json")
    except (OSError, ValueError) as exc:
        print(f"backoff_record: {exc}", file=sys.stderr)
        return 2
    name = os.path.basename(source_path)
    sha256 = hashlib.sha256(data).hexdigest()
    rid = Path(out_json).stem
    doc = {"record_id": rid, "derived": True, "bench": source["bench"],
           "source_record": {"file": name, "sha256": sha256,
                             "record_id": source.get("record_id")},
           "backoff_db": rx.BACKOFF_DB, "interpolation": INTERPOLATION,
           "cells": cells, "ranges": ranges}
    md = render(rid, git_sha, dirty, source, name, sha256, cells, ranges, bench)
    try:
        publish([(out, json.dumps(doc, indent=1)), (out.with_suffix(".md"), md)])
    except OSError as exc:
        print(f"backoff_record: nothing written: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
