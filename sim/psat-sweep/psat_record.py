#!/usr/bin/env python3
"""Reduce a psat-sweep `klt sim` report to the append-only record (markdown + JSON).

    psat_record.py <variant> <record-id> <git-sha> <dirty> <klt-version> <ngspice-version> <report.json> <out.json> > record.md

``<variant>`` is a `gen_dut_benches.psat_bench` variant: `bare` (the default deck, a
flat 50 ohm from RFOUT) or `match` (the same sweep through an ideal, lossless off-chip
output match). It is not a cosmetic switch -- the two decks put the load power and the
chip-boundary current on different nodes, and both the load prose and the
harmonic-termination sentence below are read from the bench rather than assumed, so a
record cannot quote the flat-resistor default while reducing the matched deck.

Per drive point (one klt corner each): rf_extract.extract for P_out, P_in, P_DC, PAE,
H2/H3; large-signal S11 from the measured P_in against the available power;
per-device stress (peak V_CE, V_CB, V_BE, I_C, junction temperature) against the
(P) breakdown minima and the (M) model window, over the same integer-period window.
rf_extract.reduce_sweep then gives Psat, P1dB, peak PAE, and the two DRAFT rows'
figures -- PAE at Psat - 6 dB and H2/H3 at Psat and at back-off -- which are
reported, never graded. A point that cannot be extracted (e.g. UNSETTLED) is
listed with its ExtractError code and left out of the reduction; it is never
dropped silently.

Every limit this grades against comes from `sim/lib/device_limits.py` and every bench
fact it restates comes from `sim/lib/gen_dut_benches.py` (which generates this bench's
deck), including the array size read from the DUT netlist, the deck name, the extraction
node names and the harmonic-termination sentence. The record prose is formatted from
them, so it cannot fall behind the constants that produced its labels.
"""
import hashlib
import json
import re
import math
import os
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
import gen_dut_benches as gdb  # noqa: E402
import rf_extract as rx  # noqa: E402
import spec_rows as sr  # noqa: E402
from batch_provenance import remote_md, sharded_run_md  # noqa: E402
from deck_provenance import measured_deck, model_summary, reported_digest
from finding_trackers import POWER_ROWS, STABILITY_AND_MATCH, line_md, units_md  # noqa: E402
from provenance import commit_line  # noqa: E402
from pvt_cells import cell_md, cell_of, rung  # noqa: E402
# The (P) breakdown minima and the (M) model window live once, in sim/lib/device_limits.py
# (provenance marked there); the bench facts live once in gen_dut_benches.py, which
# generates this bench's deck. Nothing below is a retyped number, and the record prose
# is formatted from these names. The same rule covers the two things this record used to
# retype: the watts-to-dBm conversion is rf_extract.dbm -- the same one reduce_sweep uses,
# so the table columns and the headline Psat/P1dB cannot diverge -- and the commit half of
# the provenance bullet is provenance.commit_line, shared by every sim/ renderer.
from device_limits import (BVCEO_MIN, BVCBO_MIN, IC_WIN_PER_NX,  # noqa: E402
                           TJ_MAX, VBE_WIN, VCE_WIN)

F0 = gdb.F0_HZ
RS = gdb.RS_OHM
N_UNITS, NX = gdb.output_array()   # output-array devices sharing COLL/VB, and their Nx
IC_MAX_PER_DEVICE = IC_WIN_PER_NX * NX


def stress(t, s, ex, ambient_c, bench):
    """Peaks and window fractions over the extraction's integer-period window.

    ``bench`` is the variant's own ``psat_bench()`` fact dict. Per-device ``I_C`` is a
    KCL balance at COLL and RFOUT:
    ``(i(Lchoke) + (v(VCC)-v(COLL))/Rdchoke - <boundary> - v(RFOUT)/Rsho) / N``.
    The bias-feed damping resistor ``Rdchoke`` (issue #172) is a fourth branch on
    COLL alongside Lchoke, Cblock and the devices; its current is derived from the
    already-saved node pair ``v(xdut.coll)``/``v(vcc)`` rather than an extra saved
    vector, so its value is read from the netlist (``bench['rdchoke_ohm']``), never
    hand-copied. ``ic_sense_i`` names the trace carrying the current leaving RFOUT
    into the external load or matching network. At RFOUT this current and the
    RFOUT shunt current together account for the current arriving through Cblock.

    ``tj_rise_v`` names the trace carrying the representative array device's
    self-heating temperature rise -- derived from the first name
    `output_array_devices()` returns and the same key the deck's `.save` line is
    built from (issue #305). Keeping a literal instance name here would ask the
    waveform for a device a renamed DUT no longer has.
    """
    t0 = ex["window_start_s"]
    t1 = t0 + ex["window_periods"] / F0
    m = (t >= t0 * (1 - 1e-9)) & (t <= t1 * (1 + 1e-9))
    vc = s["v(xdut.coll)"][m]
    vb = s["v(xdut.vb)"][m]
    i_rdchoke = 0.0 if bench["rdchoke_ohm"] is None else (
        s["v(vcc)"][m] - s["v(xdut.coll)"][m]) / bench["rdchoke_ohm"]
    i_rsho = 0.0 if bench["rsho_ohm"] is None else s["v(out)"][m] / bench["rsho_ohm"]
    ic = (s["i(l.xdut.lchoke)"][m] + i_rdchoke - s[bench["ic_sense_i"]][m] - i_rsho) / N_UNITS
    tj_rise = s[bench["tj_rise_v"]][m]
    vcb = vc - vb
    tj = ambient_c + tj_rise
    frac = lambda mask: float(np.mean(mask))   # noqa: E731  (uniform-ish step; reported as sample fraction)
    out = {
        "vce_pk_v": float(vc.max()), "vce_min_v": float(vc.min()),
        "vcb_pk_v": float(vcb.max()), "vbe_pk_v": float(vb.max()), "vbe_min_v": float(vb.min()),
        "ic_pk_a": float(ic.max()), "tj_max_c": float(tj.max()),
        "frac_vce_outside": frac((vc < VCE_WIN[0]) | (vc > VCE_WIN[1])),
        "frac_vbe_outside": frac((vb < VBE_WIN[0]) | (vb > VBE_WIN[1])),
        "frac_ic_outside": frac(ic > IC_MAX_PER_DEVICE),
        "frac_tj_outside": frac(tj > TJ_MAX),
    }
    out["breakdown_violation"] = bool(out["vce_pk_v"] > BVCEO_MIN or out["vcb_pk_v"] > BVCBO_MIN)
    out["outside_window"] = bool(any(out[k] > 0 for k in
                                     ("frac_vce_outside", "frac_vbe_outside", "frac_ic_outside", "frac_tj_outside")))
    return out


def _rung_psat(red):
    if red is None or red.get("psat_dbm") is None:
        return None
    return rung(red["psat_dbm"] > sr.PSAT_TARGET_DBM, red["psat_dbm"] > sr.PSAT_FALLBACK_DBM)


def _rung_p1db(red):
    if red is None or red.get("p1db_out_dbm") is None:
        return None
    return rung(red["p1db_out_dbm"] > sr.P1DB_TARGET_DBM, red["p1db_out_dbm"] > sr.P1DB_FALLBACK_DBM)


def _rung_pae(red):
    if red is None or red.get("peak_pae") is None:
        return None
    return rung(red["peak_pae"] > sr.PAE_TARGET, red["peak_pae"] > sr.PAE_FALLBACK)


def _rung_s11(s11_db):
    if s11_db is None:
        return None
    return rung(s11_db < sr.S11_TARGET_DB, s11_db < sr.S11_FALLBACK_DB)


def _findings_md(cells):
    """The findings/tracker section: every rung below `met` names the design
    iteration that tracks it, and findings no issue tracks say so (issue #194).

    Rungs are recomputed with the same `_rung_*` the verdict table uses, so a
    count here can never disagree with the table above it. A cell that refused
    its reduction or yielded no extracted points grades nothing -- it is a finding of its
    own class, never folded into a row's shortfall count.
    """
    lines = []
    rows = (
        ("Input match (large-signal S11, worst drive)",
         [_rung_s11(c["s11_large_worst_db"]) for c in cells], STABILITY_AND_MATCH),
        ("Psat", [_rung_psat(c["reduction"]) for c in cells], POWER_ROWS),
        ("Output P1dB", [_rung_p1db(c["reduction"]) for c in cells], POWER_ROWS),
        ("Peak PAE", [_rung_pae(c["reduction"]) for c in cells], POWER_ROWS),
    )
    for name, rungs, tracker in rows:
        ln = line_md(name, rungs, tracker)
        if ln:
            lines.append(ln)
    n_status = sum(1 for c in cells for f in c["failures"]
                   if f["code"].startswith("KLT_STATUS_"))
    if n_status:
        codes = sorted({f["code"] for c in cells for f in c["failures"]
                        if f["code"].startswith("KLT_STATUS_")})
        lines.append(units_md(n_status, "sweep unit",
                              f"excluded by klt status ({', '.join(f'`{c}`' for c in codes)})",
                              None))
    refused = [c for c in cells
               if c["reduction"] is None and c["reduction_error"] and c["points"]]
    if refused:
        codes = sorted({c["reduction_error"]["code"] for c in refused})
        lines.append(units_md(len(refused), "cell",
                              f"refused a reduction ({', '.join(f'`{c}`' for c in codes)})",
                              None))
    unextracted = [f for c in cells for f in c["failures"]
                   if not f["code"].startswith("KLT_STATUS_")]
    if unextracted:
        codes = sorted({f["code"] for f in unextracted})
        lines.append(units_md(len(unextracted), "sweep unit",
                              f"could not be extracted "
                              f"({', '.join(f'`{c}`' for c in codes)}); excluded from "
                              f"their cells' reductions", None))
    if not lines:
        lines.append("- No verdict falls below its rung; every cell reduced and "
                     "every unit simulated.")
    return ["## Findings and their trackers", "",
            "Each finding this run records, with the design iteration that tracks "
            "it (named only where one exists):", ""] + lines


def label(st):
    tags = []
    if st["breakdown_violation"]:
        tags.append("BREAKDOWN VIOLATION")
    if st["outside_window"]:
        tags.append("OUTSIDE MODEL WINDOW")
    return "; ".join(tags) if tags else "inside window, within breakdown minima"


def _match_table(net):
    rows = [
        "| Frequency | External termination | Design target (external + `Cblock`) "
        "| Into the network at `RFOUT` | Seen by `COLL` through `Cblock` |",
        "|---|---|---|---|---|",
    ]
    for r in gdb.match_impedances(net):
        impedances = (r.z_external, r.z_coll_target, r.z_rfout, r.z_coll)
        values = " | ".join(f"{z.real:.3f} {z.imag:+.3f}j ohm" for z in impedances)
        rows.append(f"| {r.label} ({r.f_hz / 1e9:.5f} GHz) | {values} |")
    return rows


def _worst_stress(pts):
    """The worst per-device stress over a cell's whole sweep, and where it sits."""
    worst_pt = max(pts, key=lambda p: p["stress"]["vce_pk_v"])
    out = dict(worst_pt["stress"])
    for k in ("vce_pk_v", "vcb_pk_v", "vbe_pk_v", "ic_pk_a", "tj_max_c"):
        out[k] = max(p["stress"][k] for p in pts)
    for k in ("frac_vce_outside", "frac_vbe_outside", "frac_ic_outside", "frac_tj_outside"):
        out[k] = max(p["stress"][k] for p in pts)
    out["breakdown_violation"] = any(p["stress"]["breakdown_violation"] for p in pts)
    out["outside_window"] = any(p["stress"]["outside_window"] for p in pts)
    out["at_p_avail_dbm"] = worst_pt["p_avail_dbm"]
    return out


def _stress_table(points):
    yield "| Pavail dBm | Vce pk V | Vce min V | Vcb pk V | Vbe pk V | Ic pk mA | Tj max C | outside window (Vce / Vbe / Ic / Tj) | label |"
    yield "|---|---|---|---|---|---|---|---|---|"
    for p in points:
        st = p["stress"]
        yield (f"| {p['p_avail_dbm']:.1f} | {st['vce_pk_v']:.3f} | {st['vce_min_v']:.3f} | {st['vcb_pk_v']:.3f} | "
               f"{st['vbe_pk_v']:.3f} | {1e3 * st['ic_pk_a']:.2f} | {st['tj_max_c']:.1f} | "
               f"{100 * st['frac_vce_outside']:.0f} % / {100 * st['frac_vbe_outside']:.0f} % / "
               f"{100 * st['frac_ic_outside']:.0f} % / {100 * st['frac_tj_outside']:.0f} % | {label(st)} |")


# --- the two DRAFT rows: PAE at back-off and the harmonics (issue #386) ----
#
# `reduce_sweep` reports them per cell (rf_extract._backoff_figures); the
# figures are reported and never graded -- the spec sets no threshold for
# either row -- and the Harmonics row binds the record to state the bench's
# harmonic terminations beside the figures. Only the `_at_backoff` keys can be
# `not reached`; the harmonics at Psat are the Psat point's own, or `None`.

BACKOFF_KEYS = ("pae_at_backoff", "h2_dbc_at_backoff", "h3_dbc_at_backoff")
PSAT_HARMONIC_KEYS = ("h2_dbc_at_psat", "h3_dbc_at_psat")


def harmonics_md(bench):
    """Where H2/H3 are measured and what terminates them, from the bench.

    Both facts are the bench's (`gen_dut_benches.psat_bench`): the load's own
    voltage and current, which through the matched deck sit after the
    off-chip L-section, not at the collector.
    """
    where = (f"the {gdb.RL_OHM:g} ohm load's own voltage and current "
             f"(`{bench['p_out_v']}`, `{bench['p_out_i']}`)")
    if bench["network"] is not None:
        where += ", **after the ideal off-chip L-section, not at the collector**"
    return f"H2 and H3 are dBc relative to the fundamental power at the load -- {where}. " \
           f"{bench['terminations_md']}"


def draft_rows_md(bench):
    """The paragraph that goes beside the back-off and harmonic figures.

    One source for the matrix and the nominal-cell records, so neither can
    word the DRAFT status, the interpolation or the terminations differently.
    """
    return [
        (f"**Reported only (DRAFT rows, no threshold, no verdict).** \"PAE at back-off\" "
         f"and \"Harmonics (2nd, 3rd)\" are reported at Psat - {rx.BACKOFF_DB:g} dB, the "
         "harmonics also at Psat (`spec/target-spec.md`; thresholds deferred, record "
         "0001, D-2). The back-off point is the first crossing of Psat - "
         f"{rx.BACKOFF_DB:g} dB on the rising side of the sweep. A sample on that "
         "level supplies its own PAE and harmonics. Between samples, each figure "
         "is interpolated linearly in P_out (dB) and is `None` when either "
         "bracketing point has no value. `not reached` "
         "means the sweep's lowest drive already sits above that level: nothing is "
         "extrapolated."),
        "",
        harmonics_md(bench),
    ]


def _backoff_cell(red, key, scale=1.0):
    """One back-off / harmonic cell of the per-cell table: ``scale`` x figure, one decimal.

    `--` where the reduction was refused (as every other column), `not
    reached` where the sweep never drops to Psat - 6 dB, `None` where a
    bracketing point carries no value, the figure otherwise.
    """
    if red is None:
        return "--"
    if key in BACKOFF_KEYS and red["backoff_status"] != "reached":
        return "not reached"
    return "None" if red[key] is None else f"{scale * red[key]:.1f}"


def backoff_bracket_md(indices, drives):
    """Describe where the back-off figures came from, using the measured drives."""
    if indices[0] == indices[1]:
        return f"measured at P_in {drives[0]:.2f} dBm"
    return f"interpolated between P_in {drives[0]:.2f} and {drives[1]:.2f} dBm"


def _backoff_detail_md(red, points):
    """The per-cell bullet: the back-off PAE and the harmonics, with their bracket."""
    def dbc(v):
        return "None" if v is None else f"{v:.1f} dBc"

    def pct(v):
        return "None" if v is None else f"{100 * v:.1f} %"
    head = (f"- Harmonics at Psat: H2 {dbc(red['h2_dbc_at_psat'])}, "
            f"H3 {dbc(red['h3_dbc_at_psat'])}; ")
    if red["backoff_status"] != "reached":
        return head + (f"PAE and harmonics at Psat - {rx.BACKOFF_DB:g} dB: not reached "
                       "(lowest drive already above it; no extrapolation).")
    bracket = red["backoff_bracket"]
    pin = [rx.dbm(points[k]["p_in_w"]) for k in bracket]
    return head + (f"at Psat - {rx.BACKOFF_DB:g} dB ({red['backoff_p_out_dbm']:.2f} dBm, "
                   f"P_in {red['backoff_p_in_dbm']:.2f} dBm): PAE "
                   f"{pct(red['pae_at_backoff'])}, "
                   f"H2 {dbc(red['h2_dbc_at_backoff'])}, H3 {dbc(red['h3_dbc_at_backoff'])} "
                   f"({backoff_bracket_md(bracket, pin)}).")


def range_md(name, rng, scale=1.0, unit=""):
    """``name lo..hi unit`` over a ``[min, max]`` pair, or None when there is no pair."""
    if rng is None:
        return None
    return f"{name} {scale * rng[0]:.1f}..{scale * rng[1]:.1f}{unit}"


def _reported_summary_md(row_summary):
    """The matrix-wide range of each reported figure, or None if there is none.

    A range, not a worst cell: the spec binds the worst cell as a RATIFIED
    row's figure, and these two rows have no threshold to be worst against.
    """
    bo = f"Psat - {rx.BACKOFF_DB:g} dB"
    parts = [p for p in (
        range_md(f"PAE at {bo}", row_summary.get("backoff_pae_range"), 100.0, " %"),
        range_md("H2 at Psat", row_summary.get("h2_psat_range_dbc"), 1.0, " dBc"),
        range_md("H3 at Psat", row_summary.get("h3_psat_range_dbc"), 1.0, " dBc"),
        range_md(f"H2 at {bo}", row_summary.get("h2_backoff_range_dbc"), 1.0, " dBc"),
        range_md(f"H3 at {bo}", row_summary.get("h3_backoff_range_dbc"), 1.0, " dBc"),
    ) if p]
    if not parts:
        return None
    return ("**Reported only, over the cells with a figure** (DRAFT rows, no "
            "threshold, no verdict): " + "; ".join(parts) + ".")


def _tj_scope_md(what):
    """DR 0004's scope statement for the `Tj` figures ``what`` names.

    Every `Tj` this record quotes is a transient peak (`stress()` takes the max of
    `ambient + v(x<inst>.t)` over the extraction window), and DR 0004 rules that
    such a figure stays labelled **self-heating unverified (transient peak and
    settling)** until a time-domain known-answer check exists: the
    known-answer-thermal check runs an `op` analysis, which sets `cth` to zero and
    so cannot see the peak's value or its settling. One function, so the
    nominal-cell and PVT-matrix records cannot word it differently (issues #203,
    #234).
    """
    return [
        (f"{what}: **self-heating unverified (transient peak and settling)** per "
         "DR 0004 (`spec/decision-records/0004-discharge-q4-thermal-node-check.md`). "
         "What is checked: the self-heating thermal node every `Tj` figure here comes "
         "from is **known-answer checked at DC** in `sim/known-answer-thermal/` "
         "(issue #115; record `20261114-205927-00b692a`) -- the DC `rth` network, the "
         "device-to-node power path, and that the 4-terminal node probed as "
         "`v(x<inst>.t)` is the node the check drove -- DR 0004's **thermal-node "
         "verified (DC)**."),
        "",
        ("What is **not** checked: `cth` or a thermal time constant, and with them "
         "the figures' own values and their settling -- `Tj max C` is the peak of a "
         "transient waveform, and through `cth·dΔT/dt + ΔT/rth = P(t)` both depend "
         "on `cth`, which the check's `op` analysis sets to zero, so a wrong `cth` "
         "would pass every check in the record."),
    ]


def verified_dut(rep, deck, netlist):
    """Tie the DUT bytes to the generated deck klt actually simulated."""
    content = deck.read_bytes()
    deck_hash = "sha256:" + hashlib.sha256(content).hexdigest()
    reported = rep.get("provenance", {}).get("input", {}).get("content_hash")
    if reported != deck_hash or reported_digest(rep) != deck_hash.removeprefix("sha256:"):
        raise ValueError(f"{deck}: deck hash {deck_hash} differs from klt input {reported!r}")
    net_bytes = netlist.read_bytes()
    net_hash = hashlib.sha256(net_bytes).hexdigest()
    header = f"* DUT: design/netlist/sg13g2-pa.spice, sha256 {net_hash}, inlined verbatim below."
    if header.encode() not in content.splitlines() or net_bytes.rstrip(b"\n") not in content:
        raise ValueError(f"{deck}: cannot verify the inlined DUT against {netlist}")
    return {"netlist_sha256": net_hash, "deck_content_hash": deck_hash}


def render_matrix(variant, rid, git_sha, dirty, klt_v, ng_v, bench, net, rep,
                  by_cell, out_json, run_dir=None):
    """The PVT-matrix record (issue #173): one reduction per cell, per-cell
    ratified-row verdicts, per-cell breakdown/window labels -- all provisional
    while the Supply row is DRAFT. ``run_dir`` (issue #194)
    locates the run's committed artifacts for the whole-run provenance bullet."""
    # A run snapshot also survives a candidate revert or an unreachable commit.
    inputs = Path(run_dir) / "inputs" if run_dir else None
    deck = Path(__file__).with_name(bench["name"] + ".spice")
    netlist = gdb.NETLIST
    candidate = None
    if inputs is not None and inputs.is_dir():
        deck = inputs / deck.name
        netlist = inputs / netlist.name
        note = inputs / "candidate.txt"
        if note.is_file():
            candidate = note.read_text().strip()
    try:
        dut = verified_dut(rep, deck, netlist)
    except (OSError, ValueError) as exc:
        print(f"psat_record: {exc}", file=sys.stderr)
        return 2
    dut["role"] = "candidate" if candidate is not None else "as-run"
    if candidate is not None:
        dut["description"] = candidate
    record_dir = Path(out_json).parent
    deck_link = os.path.relpath(deck, record_dir)
    netlist_link = os.path.relpath(netlist, record_dir)
    n_cells_declared = gdb.pvt_cell_count()
    cells = []
    for grp in by_cell.values():
        grp["points"].sort(key=lambda p: p["p_in_w"])
        red, red_err = None, None
        try:
            red = rx.reduce_sweep(grp["points"])
        except rx.ExtractError as e:
            red_err = {"code": e.code, "message": str(e)}
        cells.append({"cell": grp["cell"], "points": grp["points"],
                      "failures": grp["failures"], "reduction": red,
                      "reduction_error": red_err,
                      "s11_large_worst_db": (max(p["s11_large_db"] for p in grp["points"])
                                             if grp["points"] else None),
                      "worst_stress": _worst_stress(grp["points"]) if grp["points"] else None})

    # The row summary the README's failing-row list is drawn from: every row's
    # worst cell (the spec binds the worst cell as the figure). Each row names
    # its own worst-case direction: the `>` rows (Psat, output P1dB, peak PAE)
    # are worst at the minimum, the `<` row (S11, in dB) at the maximum; a row
    # no cell has a figure for stays null.
    def _fig(cell, key):
        return cell["reduction"] and cell["reduction"].get(key)

    def _worst(agg, pick):
        vals = [agg(c) for c in cells if agg(c) is not None]
        return pick(vals) if vals else None

    def _range(agg):
        vals = [agg(c) for c in cells if agg(c) is not None]
        return [min(vals), max(vals)] if vals else None

    row_summary = {}
    if cells:
        # The ratified rows bind the worst cell; the two DRAFT rows (issue #386)
        # have no threshold, so each of their figures is summarised as a range.
        row_summary = {
            "psat_worst_dbm": _worst(lambda c: _fig(c, "psat_dbm"), min),
            "p1db_worst_dbm": _worst(lambda c: _fig(c, "p1db_out_dbm"), min),
            "pae_worst": _worst(lambda c: _fig(c, "peak_pae"), min),
            "s11_large_worst_db": _worst(lambda c: c["s11_large_worst_db"], max),
            "backoff_pae_range": _range(lambda c: _fig(c, "pae_at_backoff")),
            "h2_psat_range_dbc": _range(lambda c: _fig(c, "h2_dbc_at_psat")),
            "h3_psat_range_dbc": _range(lambda c: _fig(c, "h3_dbc_at_psat")),
            "h2_backoff_range_dbc": _range(lambda c: _fig(c, "h2_dbc_at_backoff")),
            "h3_backoff_range_dbc": _range(lambda c: _fig(c, "h3_dbc_at_backoff")),
        }

    json.dump({"record_id": rid, "variant": variant, "bench": bench["name"],
               "pvt_matrix": True, "dut": dut, "output_network": net, "cells": cells,
               "row_summary": row_summary},
              open(out_json, "w"), indent=1, default=float)

    n_units = len(rep.get("corners", []))
    n_failed = sum(len(c["failures"]) for c in cells)
    o = []
    w = o.append
    w(f"# psat-sweep record {rid} -- PVT matrix, {len(cells)} cells")
    w("")
    if candidate is not None:
        w(f"**Candidate DUT.** {candidate}")
        w("")
    w(f"[DUT netlist]({netlist_link}) (SHA-256 `{dut['netlist_sha256']}`) · "
      f"[Simulated deck]({deck_link}) (`{dut['deck_content_hash']}`).")
    w("")
    w(f"**PROVISIONAL: Supply row DRAFT.** The {gdb.VCC_NOM_V:g} V nominal the "
      f"{gdb.PVT_VCC_V[0]:g}/{gdb.VCC_NOM_V:g}/{gdb.PVT_VCC_V[2]:g} V supply points hang "
      "off is DR 0003, PROPOSED -- the spec's Supply row is not ratified, so **no "
      "verdict below is a pass claim for any ratified row**; each is a per-cell "
      "finding about where the design stands.")
    w("")
    if net is not None:
        w("**Simulated** (ngspice transient), **ideal choke, off-chip match**: the DUT's "
          "own `Lchoke` and every element of the off-chip L-section are lossless with no "
          "self-resonance; **no inductor model is used** (DR 0001 D-1 still deferred), so "
          "P_Out/PAE are not quotable as an on-chip output-network result. "
          "The bench evidences the spec's **Fallback** "
          "Output-port cell's boundary convention only; the Target (on-chip match) cell "
          "stays unevidenced. Its harmonic terminations are set by the network, so its "
          "figures are **not compared** with the bare-50-ohm bench's.")
        w("")
    w("## Conditions")
    w("")
    w(f"- Bench [{deck.name}]({deck_link}); spec rows: Psat, P1dB, Peak PAE, "
      "Input match (large-signal), Device stress (RATIFIED); back-off PAE, harmonics, "
      "large-signal stability, thermal (DRAFT, reported only).")
    w(f"- **Declared matrix**: `sim/pvt-matrix.json` -- {len(gdb.PVT_PROCESS_SECTIONS)} HBT "
      f"sections ({', '.join(gdb.PVT_PROCESS_SECTIONS)}) x {len(gdb.PVT_TEMP_C)} ambient "
      f"temperatures ({'/'.join(f'{t:g}' for t in gdb.PVT_TEMP_C)} C) x supply "
      f"{gdb.PVT_VCC_V[0]:g}/{gdb.VCC_NOM_V:g}/{gdb.PVT_VCC_V[2]:g} V "
      f"(nominal +/-10 %) = **{n_cells_declared} cells**, each a full drive sweep "
      f"({len(gdb.drive_grid_match_dbm())} points; {n_units} units in this report). "
      "Drive-crossed declaration: `sim/psat-sweep/psat_sweep_match.pvt-matrix.json`. "
      "`klt corner-matrix` checked the request before submit and the report after "
      f"(committed verdicts: `corners/{rid}/{bench['name']}.corner-matrix-{{request,report}}.json`); "
      f"this report covers {len(cells)} of {n_cells_declared} declared cells.")
    w("- " + model_summary(rep, deck))
    w("- **The bare deck stays nominal-only** (`psat_sweep.request.json`, one cell): the "
      "ratified rows are judged on this matched bench, and the bare deck's flat-50-ohm "
      "harmonic terminations make its P_Out/PAE not comparable with it, so a 27-cell "
      "bare run would evidence no judged row.")
    w(f"- Source: sine EMF behind {RS:g} ohm at {F0 / 1e9:g} GHz; drive = **available** "
      "power A^2/(8 Rs); P_in computed from the measured input V and I (mismatch "
      "counted). Self-heating on (card default `selft=1`); the ambient is the cell's.")
    w(f"- {bench['load_md']} {bench['terminations_md']}")
    if net is not None:
        w("")
        w("Calculated from ideal elements. The actual collector load includes whichever "
          "of the `Rsho` shunt at RFOUT and the `Rdchoke` and `Lchoke` branches at COLL "
          "the measured DUT has.")
        w("")
        o.extend(_match_table(net))
        w("")
    w(f"- Per-device collector current = {bench['ic_formula_md']} / {N_UNITS}.")
    w("- PAE = (P_out,f0 - P_in,f0) / P_DC; P_DC = total Vcc supply power, bias "
      "reference included; integrated over an integer number of RF periods "
      "(rectangular-window coherent DFT, step T/400), same extractor as the "
      "nominal-cell records (`sim/known-answer/` checked).")
    w(commit_line(git_sha, dirty))
    w(f"- klt {klt_v}; {ng_v}; PDK per `sim/pdk.json`.")
    w(f"- Backend: `{rep.get('environment', {}).get('backend', 'see report')}`; "
      f"remote: `{remote_md(rep.get('environment', {}).get('remote', 'n/a'))}`.")
    _remote = rep.get("environment", {}).get("remote")
    if (run_dir and isinstance(_remote, dict)
            and isinstance(_remote.get("fleet"), list)):
        w(f"- {sharded_run_md(rid, run_dir, bench['name'], _remote)}")
    w("")
    w("## Per-cell figures and ratified-row verdicts")
    w("")
    w("Worst stress over the cell's whole sweep. A cell whose reduction was refused "
      "has no figure and no verdict rung -- `--` -- which is a finding, not a pass; "
      "the refusal code is in the cell's detail block below. A cell with no "
      "extracted units carries `--` throughout: also a finding, never a pass.")
    w("")
    w("| Cell | Psat dBm | P1dB out dBm | Peak PAE % | PAE at Psat-6 dB % | "
      "H2 at Psat dBc | H3 at Psat dBc | H2 at Psat-6 dB dBc | H3 at Psat-6 dB dBc | "
      "S11 large worst dB | Vce pk V | Vcb pk V | Tj max C | Stress label | Psat | P1dB | PAE | S11 |")
    w("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    for c in cells:
        red, st = c["reduction"], c["worst_stress"]

        def fig(key, fmt, _red=red):
            if _red is None or _red.get(key) is None:
                return "--"
            return fmt.format(_red[key])

        pae_pct = "--" if red is None or red.get("peak_pae") is None else f"{100 * red['peak_pae']:.1f}"
        s11 = "--" if c["s11_large_worst_db"] is None else f"{c['s11_large_worst_db']:.2f}"
        stress_md = "-- | -- | -- | --" if st is None else (
            f"{st['vce_pk_v']:.3f} | {st['vcb_pk_v']:.3f} | {st['tj_max_c']:.1f} "
            f"| {label(st)}")
        w(f"| {cell_md(c['cell'])} "
          f"| {fig('psat_dbm', '{:.2f}')} | {fig('p1db_out_dbm', '{:.2f}')} "
          f"| {pae_pct} "
          f"| {_backoff_cell(red, 'pae_at_backoff', 100.0)} "
          f"| {_backoff_cell(red, 'h2_dbc_at_psat')} "
          f"| {_backoff_cell(red, 'h3_dbc_at_psat')} "
          f"| {_backoff_cell(red, 'h2_dbc_at_backoff')} "
          f"| {_backoff_cell(red, 'h3_dbc_at_backoff')} "
          f"| {s11} "
          f"| {stress_md} | {_rung_psat(red) or '--'} | {_rung_p1db(red) or '--'} "
          f"| {_rung_pae(red) or '--'} | {_rung_s11(c['s11_large_worst_db']) or '--'} |")
    w("")
    for ln in draft_rows_md(bench):
        w(ln)
    w("")
    for ln in _tj_scope_md("The `Tj max C` column above and each cell's \"Worst stress\" "
                           "bullet under Per-cell detail"):
        w(ln)
    w("")
    w(f"Rungs are against the RATIFIED rows (Target / Fallback): Psat > "
      f"{sr.PSAT_TARGET_DBM:g} / > {sr.PSAT_FALLBACK_DBM:g} dBm; output P1dB > "
      f"{sr.P1DB_TARGET_DBM:g} / > {sr.P1DB_FALLBACK_DBM:g} dBm; peak PAE > "
      f"{100 * sr.PAE_TARGET:g} / > {100 * sr.PAE_FALLBACK:g} %; S11 (large-signal, "
      f"worst drive) < {sr.S11_TARGET_DB:g} / < {sr.S11_FALLBACK_DB:g} dB. The spec "
      "binds the **worst cell** as each row's figure, and a cell outside the model "
      "window is labelled, never passed.")
    if row_summary:
        parts = []
        if row_summary.get("psat_worst_dbm") is not None:
            parts.append(f"Psat {row_summary['psat_worst_dbm']:.2f} dBm")
        if row_summary.get("p1db_worst_dbm") is not None:
            parts.append(f"output P1dB {row_summary['p1db_worst_dbm']:.2f} dBm")
        if row_summary.get("pae_worst") is not None:
            parts.append(f"peak PAE {100 * row_summary['pae_worst']:.1f} %")
        if row_summary.get("s11_large_worst_db") is not None:
            parts.append(f"S11 large {row_summary['s11_large_worst_db']:.2f} dB")
        if parts:
            w("")
            w("**Worst cell over the matrix**: " + " | ".join(parts) + ".")
    reported = _reported_summary_md(row_summary)
    if reported:
        w("")
        w(reported)
    w("")
    for ln in _findings_md(cells):
        w(ln)
    w("")
    w("## Per-cell detail")
    w("")
    for c in cells:
        red, st, fl = c["reduction"], c["worst_stress"], c["failures"]
        head = cell_md(c["cell"])
        w(f"### {head}")
        w("")
        if red:
            w(f"- Psat {red['psat_dbm']:.2f} dBm (sweep end reached: "
              f"{red['psat_at_sweep_end']}); PAE at Psat {100 * (red['pae_at_psat'] or 0):.1f} %; "
              + (f"P1dB out {red['p1db_out_dbm']:.2f} dBm at P_in {red['p1db_in_dbm']:.2f} dBm; "
                 if red.get("p1db_out_dbm") is not None else
                 "P1dB not reached within the sweep (no extrapolation); ")
              + f"linear gain {red['gain_linear_db']:.2f} dB.")
            w(f"- Large-signal S11 at Psat = {c['points'][red['psat_index']]['s11_large_db']:.2f} dB.")
            w(_backoff_detail_md(red, c["points"]))
        else:
            e = c["reduction_error"]
            w(f"- Reduction refused: `{e['code']}` -- {e['message']}")
        if st:
            w(f"- Worst stress at Pavail {st['at_p_avail_dbm']:.1f} dBm: Vce pk "
              f"{st['vce_pk_v']:.3f} V, Vcb pk {st['vcb_pk_v']:.3f} V, Vbe pk "
              f"{st['vbe_pk_v']:.3f} V, Ic pk {1e3 * st['ic_pk_a']:.2f} mA/device, Tj max "
              f"{st['tj_max_c']:.1f} C -> **{label(st)}** (outside-window fractions "
              f"Vce/Vbe/Ic/Tj {100 * st['frac_vce_outside']:.0f}/"
              f"{100 * st['frac_vbe_outside']:.0f}/{100 * st['frac_ic_outside']:.0f}/"
              f"{100 * st['frac_tj_outside']:.0f} %).")
        w(f"- {len(c['points'])} of {len(c['points']) + len(fl)} units extracted"
          + (f"; {len(fl)} could not be: " + ", ".join(sorted({f_['code'] for f_ in fl})) + "."
             if fl else "."))
        w("")
        if c["points"] and c["cell"] == {"process": gdb.PROCESS_NOM,
                                         "temperature_c": gdb.TEMP_NOM_C,
                                         "vcc": gdb.VCC_NOM_V}:
            w("Device stress at each drive of the nominal cell:")
            w("")
            o.extend(_stress_table(c["points"]))
            w("")
    w(f"Device stress limits and labels per `sim/lib/device_limits.py`: BVCEO(min) "
      f"{BVCEO_MIN:.1f} V, BVCBO(min) {BVCBO_MIN:.1f} V (process spec); window V_CE "
      f"{VCE_WIN[0]:.1f}-{VCE_WIN[1]:.1f} V, V_BE {VBE_WIN[0]:.2f}-{VBE_WIN[1]:.2f} V, "
      f"I_C < {1e3 * IC_MAX_PER_DEVICE:g} mA/device, Tj <= {TJ_MAX:g} C (model card). "
      "The 125 C cells exceed the card's temperature window by construction "
      "(ambient alone is at the window top, before self-heating) and are labelled "
      "**OUTSIDE MODEL WINDOW**, never passed. Per-point stress lives in this "
      f"record's JSON sidecar (`records/{rid}.json`) and the raw corners under "
      f"`corners/{rid}/`.")
    w("")
    if n_failed:
        w(f"{n_failed} of {n_units} units could not be extracted (listed per cell above); "
          "they are excluded from that cell's reduction and never dropped silently.")
        w("")
    print("\n".join(o))
    return 0 if any(c["points"] for c in cells) else 1


def extract_corners(rep, bench):
    """Per-corner extraction shared by the Psat matrix and P1dB-probe reducers.

    Returns (points, failures). The cell is carried on every failure (the report
    names process/temperature/supply even for an errored corner), so a cell none of
    whose units produced figures still appears -- as a finding, never as a silent
    absence.
    """
    points, failures = [], []
    for c in rep.get("corners", []):
        cid = c.get("corner_id", "?")
        cell = cell_of(c)
        if c.get("status") != "pass":
            failures.append({"corner_id": cid, "code": f"KLT_STATUS_{c.get('status')}",
                             "cell": cell})
            continue
        amp = c["supply_v"]["vamp"]
        pav = amp * amp / (8 * RS)
        try:
            t, s = rx.load_klt_waveform(c["artifacts"]["waveform"])
            # P_out and the harmonics from the LOAD's own V and I (spec: "DFT of the
            # load voltage/current"), whichever nodes this bench puts them on.
            ex = rx.extract(t, F0, s[bench["p_out_v"]], s[bench["p_out_i"]],
                            supplies=[(s["v(vcc)"], -s["i(vcc)"])],
                            v_in=s["v(in)"], i_in=-s["i(bs)"])
            ex = {k: (float(v) if isinstance(v, (np.floating,)) else v) for k, v in ex.items()}
            ex["p_avail_dbm"] = rx.dbm(pav)
            ex["s11_large_db"] = 10 * math.log10(max(1 - ex["p_in_w"] / pav, 1e-12))
            ex["stress"] = stress(t, s, ex, c.get("temperature_c", 27), bench)
            ex["corner_id"] = cid
            ex["cell"] = cell
            points.append(ex)
        except rx.ExtractError as e:
            failures.append({"corner_id": cid, "p_avail_dbm": rx.dbm(pav),
                             "code": e.code, "message": str(e), "cell": cell})
    return points, failures


def main(argv):
    variant, rid, git_sha, dirty, klt_v, ng_v, report_path, out_json = argv[1:9]
    path = Path(__file__).with_name(gdb.psat_bench_name(variant) + ".spice")
    rep = json.load(open(report_path))
    run_dir = Path(report_path).resolve().parent
    deck = measured_deck(path, reported_digest(rep), run_dir)
    # The KCL branches, the array size and the load prose all come from the DUT,
    # so an unverified deck must never fall back to the current checkout.
    if deck is None:
        print(f"psat_record: cannot verify the deck this report measured (its hashes are "
              f"missing, disagree, or match no {path.name} snapshot or archive)", file=sys.stderr)
        return 2
    deck_text = deck.read_text()
    if gdb.output_array(deck_text) != (N_UNITS, NX):
        print(f"psat_record: {deck}: output array {gdb.output_array(deck_text)} differs from "
              f"the current netlist's {(N_UNITS, NX)}", file=sys.stderr)
        return 2
    bench = gdb.psat_bench(variant, text=deck_text)
    stab = [n for n in ("Rin", "Rshm", "Rsho", "Rdchoke")
            if re.search(rf"^{n}\s", deck_text, re.I | re.M)]
    stab_md = ("" if not stab else
               "The issue-#172 stabilisation resistors " + "/".join(f"`{n}`" for n in stab)
               + " are ideal and lossy by design. ")
    net = bench["network"]
    points, failures = extract_corners(rep, bench)
    # Group by PVT cell. One cell -> the nominal-cell record this bench has
    # always written; several -> the matrix record (issue #173): one reduction
    # per cell, never one reduction over the whole report (points from
    # different cells are not one drive sweep).
    by_cell = {}
    for p in points:
        key = (p["cell"]["process"], p["cell"]["temperature_c"], p["cell"]["vcc"])
        if key not in by_cell:
            by_cell[key] = {"cell": p["cell"], "points": [], "failures": []}
        by_cell[key]["points"].append(p)
    for f in failures:
        key = (f["cell"]["process"], f["cell"]["temperature_c"], f["cell"]["vcc"])
        if key not in by_cell:
            by_cell[key] = {"cell": f["cell"], "points": [], "failures": []}
        by_cell[key]["failures"].append(f)

    if len(by_cell) > 1:
        return render_matrix(variant, rid, git_sha, dirty, klt_v, ng_v, bench, net, rep,
                             by_cell, out_json,
                             run_dir=run_dir)

    points.sort(key=lambda p: p["p_in_w"])
    red, red_err = None, None
    try:
        red = rx.reduce_sweep(points)
    except rx.ExtractError as e:
        red_err = {"code": e.code, "message": str(e)}

    json.dump({"record_id": rid, "variant": variant, "bench": bench["name"],
               "output_network": net, "points": points, "failures": failures,
               "reduction": red, "reduction_error": red_err},
              open(out_json, "w"), indent=1, default=float)

    o = []
    w = o.append
    models = model_summary(rep, deck)
    w(f"# psat-sweep record {rid}")
    w("")
    if net is None:
        w("**Simulated** (ngspice transient), nominal cell only. `Lchoke` of the DUT is **ideal** "
          f"(lossless, no self-resonance; no inductor model is used). {models} "
          f"{stab_md}P_out, PAE and the harmonics below are not quotable as an on-chip output-network "
          "result (spec: Output port / match, Inductor / passive models). Not a pass/fail claim; this "
          "record shows the bench runs cold. Topology DR 0003 is PROPOSED, Supply is DRAFT.")
    else:
        w("**Simulated** (ngspice transient), nominal cell only, **ideal choke, "
          "off-chip match**. The DUT's own `Lchoke` is lossless with no self-resonance, and "
          "so is every element of the off-chip matching network below: it is an **ideal, "
          "lossless** L-section with no Q and no self-resonance, and **no inductor model is "
          f"used** (DR 0001 D-1, the inductor-model source, is still deferred). {models} "
          "P_out, PAE and the harmonics below are therefore **not** quotable as an on-chip "
          "output-network result (spec: Output port / match, Inductor / passive models).")
        w("")
        w("**What this record does and does not evidence.** It evidences the spec's "
          "**Fallback** Output-port cell -- \"50 ohm, **off-chip** output match (stated "
          "boundary)\" -- and only its boundary convention: the chip boundary is stated below, "
          "and by that same spec row a real off-chip network's loss is **not counted as the "
          "chip's**. Load power includes the effect of any modelled board resistors. The **Target** cell (50 ohm, *on-chip* output "
          "match) stays **unevidenced** while DR 0001 D-1 is open. **This is not a pass/fail "
          f"claim** for any row: it is one cell (`{gdb.PROCESS_NOM}`, {gdb.TEMP_NOM_C:g} C, "
          f"Vcc {gdb.VCC_NOM_V:g} V), and Psat, P1dB and "
          "Peak PAE bind every PVT cell with the worst cell as the figure (T1 item 5). "
          "Topology DR 0003 is PROPOSED, Supply is DRAFT.")
    w("")
    w("## Conditions (restated per the spec's extraction section)")
    w("")
    w(f"- Bench `sim/psat-sweep/{bench['name']}.spice`; spec rows: Psat, P1dB, Peak PAE, Input match (large-signal), "
      "Device stress (RATIFIED); back-off PAE, harmonics, large-signal stability, thermal (DRAFT, reported only).")
    w(f"- Cell: process `{gdb.PROCESS_NOM}`, {gdb.TEMP_NOM_C:g} C ambient, Vcc {gdb.VCC_NOM_V:g} V, "
      "self-heating on (card default `selft=1`). One cell; the PVT matrix is item 5.")
    w(f"- Source: sine EMF behind {RS:g} ohm at {F0 / 1e9:g} GHz; drive = **available** power "
      "A^2/(8 Rs); P_in is computed from the measured input V and I (mismatch counted).")
    w(f"- {bench['load_md']} {bench['terminations_md']}")
    w("- PAE = (P_out,f0 - P_in,f0) / P_DC; P_DC = total supply power drawn from Vcc, including the bias "
      "reference current (the 1 mA reference is an ideal source from Vcc, so it is inside P_DC); no separate "
      "driver. Integrated by `rf_extract.extract` over an integer number of RF periods "
      "(window "
      + (f"{points[0]['window_periods']} periods" if points else "n/a")
      + ") after the settling test, rectangular-window coherent DFT, step T/400.")
    w(commit_line(git_sha, dirty))
    w(f"- klt {klt_v}; {ng_v}; PDK per `sim/pdk.json`; "
      "known-answer check of the extractor: `sim/known-answer/` (run before DUT records).")
    w(f"- Backend: `{rep.get('environment', {}).get('backend', 'see report')}`; "
      f"remote job: `{remote_md(rep.get('environment', {}).get('remote', 'n/a'))}`.")
    w("")
    if net is not None:
        ll = net["loadline_cell"]
        w("## Output network and the chip boundary")
        w("")
        w("**The chip boundary is `RFOUT`**. The HBTs, `Rb`, `Cblock` and `Cin` are on the die. "
          "The board supplies `Lchoke` (ideal) and `Iref` (DR 0007). "
          f"The load branch contains `Vbsense`, `Lmatch`, `Cmatch`, `Vlsense` and the "
          f"{gdb.RL_OHM:g} ohm load. The L-section is ideal and lossless.")
        if len(stab) == 4:
            w("In the DR 0009 assembly the four stabilisation resistors are on the board. "
              "The source sees `Rin` before the die pad, and load power excludes dissipation in `Rsho`.")
        w("")
        w("```")
        w(f"COLL --[Cblock {1e12 * net['cblock_f']:g}p, ON CHIP]-- RFOUT |boundary| "
          f"--[Lmatch]--+--[Rl {gdb.RL_OHM:g}]")
        w("                                                              |")
        w("                                                           [Cmatch]")
        w("                                                              |")
        w("                                                             GND")
        w("```")
        w("")
        w("**Element values are derived, not tuned to a result.** The resistance is the "
          f"load-line record's own array-independent quantity for the nominal row -- "
          f"`vswing_v / iq_per_nx_a` = {ll['vswing_v']:g} / {ll['iq_per_nx_a']:g} = "
          f"{net['r_per_nx_ohm']:.4f} ohm per Nx -- over the array **this netlist has** "
          f"({net['n_units']} devices x Nx={net['nx']} = {net['nx_total']} Nx), giving "
          f"**collector design target Ropt = {net['ropt_ohm']:.4f} ohm**. Source: "
          f"`{net['loadline_record']}`, cell `supply_nominal_v "
          f"{ll['supply_nominal_v']:g}` / `tolerance {ll['tolerance']}` / `swing_mode "
          f"{ll['swing_mode']}`. That record's own `nx_needed.load_ohm_ideal` "
          "(2.5157 ohm) is **not** used: it is the load for the 106-Nx array the study "
          "*recommends*, not the array benched here.")
        w("")
        w(f"- `Q = sqrt({gdb.RL_OHM:g}/Ropt - 1)` = {net['q']:.4f}; "
          f"`Cmatch = Q/(w0 Rl)` = {1e12 * net['cp_f']:.4f} pF; "
          f"`Lmatch = (Q Ropt + 1/(w0 Cblock))/w0` = {1e9 * net['ls_h']:.4f} nH.")
        w(f"- `Cblock` is **{net['cblock_x_ohm']:.4f} ohm** reactive at f0, "
          f"{100 * abs(net['cblock_x_ohm']) / net['ropt_ohm']:.0f} % of Ropt, so it is "
          f"**absorbed in closed form** into `Lmatch` "
          f"({1e9 * net['ls_plain_h']:.4f} nH L-section + "
          f"{1e9 * (net['ls_h'] - net['ls_plain_h']):.4f} nH for `Cblock`). The external "
          "network in series with `Cblock` gives the real design target at f0. The "
          "actual collector load includes the DUT shunts tabulated below. Issue #116 "
          "documents the choice of `Lchoke` at the original design point. The impedance "
          "calculation uses nominal reactances.")
        w(f"- Analytic ceiling for this load line: {net['nx_total']} Nx x "
          f"{ll['pout_per_nx_w']:g} W = {net['pout_ceiling_w']:g} W = "
          f"**{rx.dbm(net['pout_ceiling_w']):.2f} dBm**. Hand arithmetic over the load-line "
          "record (tier 5), **not** a simulated result and not a claim.")
        w("")
        w("**Impedance presented, at the two nodes that differ** (arithmetic over ideal "
          "elements, not simulated):")
        w("")
        w("`External termination` is the off-chip network alone; `Design target` is that "
          "network in series with `Cblock` (the Ropt the L-section is derived for); "
          "`Into the network at RFOUT` adds the `Rsho` shunt, if present; and `Seen by COLL` is "
          "the **actual load** -- that, through `Cblock`, in parallel with whichever of "
          "`Rdchoke` and `Lchoke` the measured DUT has at `COLL`.")
        w("")
        o.extend(_match_table(net))
        w("")
        w("**The harmonic terminations are therefore no longer the labelled ideal-50-ohm "
          "default**. "
          "`spec/target-spec.md` (\"Harmonic terminations\") permits a bench to change them "
          "provided it says so, and then binds the record: **P_out and PAE under different "
          "terminations are not compared.** So the Psat, P1dB, PAE, H2 and H3 below are "
          "**not** presented as an improvement on, or otherwise compared with, "
          "`20261107-125209-93cf5ae` (the bare-50-ohm record): that run drove a flat "
          "resistor from `RFOUT` and its harmonic terminations were the ideal-50-ohm "
          "default. The two records evidence different benches, not two measurements of "
          "one quantity.")
        w("")
    w("## Reduction (extracted points only)")
    w("")
    if red:
        w(f"- Linear gain (median of the 3 lowest-drive points): {red['gain_linear_db']:.2f} dB")
        w(f"- **Psat = {red['psat_dbm']:.2f} dBm** (fundamental; sweep end reached: {red['psat_at_sweep_end']}), "
          f"PAE at Psat {100 * (red['pae_at_psat'] or 0):.1f} %")
        w(f"- Large-signal S11 at Psat = {points[red['psat_index']]['s11_large_db']:.2f} dB.")
        if red["p1db_status"] == "reached":
            w(f"- **P1dB (output) = {red['p1db_out_dbm']:.2f} dBm** at P_in = {red['p1db_in_dbm']:.2f} dBm")
        else:
            w("- P1dB: not reached within the sweep (no extrapolation)")
        w(f"- **Peak PAE = {100 * red['peak_pae']:.1f} %**")
        w(_backoff_detail_md(red, points))
    else:
        w(f"- Reduction refused: `{red_err['code']}` -- {red_err['message']}")
    w("")
    for ln in draft_rows_md(bench):
        w(ln)
    w("")
    w("## Per-point results")
    w("")
    w("| Pavail dBm | Pin dBm | Pout dBm | Gain dB | PAE % | S11 large dB | H2 dBc | H3 dBc |")
    w("|---|---|---|---|---|---|---|---|")
    for p in points:
        g = rx.dbm(p["p_out_w"]) - rx.dbm(p["p_in_w"]) if p["p_out_w"] > 0 and p["p_in_w"] > 0 else float("nan")
        w(f"| {p['p_avail_dbm']:.1f} | {rx.dbm(p['p_in_w']):.2f} | {rx.dbm(p['p_out_w']):.2f} | {g:.2f} | "
          f"{100 * (p['pae'] or 0):.1f} | {p['s11_large_db']:.2f} | "
          f"{p['h2_dbc'] if p['h2_dbc'] is None else round(p['h2_dbc'], 1)} | "
          f"{p['h3_dbc'] if p['h3_dbc'] is None else round(p['h3_dbc'], 1)} |")
    w("")
    w("## Device stress (peaks over the extraction window)")
    w("")
    w(f"The {N_UNITS} array devices share the collector and base nodes and are identical, so one device's "
      "terminals are quoted for each. `V_CE`/`V_CB`/`V_BE` are the **external terminal** voltages (emitter "
      "at ground; the internal collector/base nodes sit inside the card's series resistances). `I_C` per "
      f"device = {bench['ic_formula_md']} / {N_UNITS}. Junction temperature = ambient + the card's thermal "
      f"node. Limits: BVCEO(min) {BVCEO_MIN:.1f} V, BVCBO(min) {BVCBO_MIN:.1f} V (process spec Rev. 1.2); "
      f"window V_CE {VCE_WIN[0]:.1f}-{VCE_WIN[1]:.1f} V, V_BE {VBE_WIN[0]:.2f}-{VBE_WIN[1]:.2f} V, "
      f"I_C < {1e3 * IC_MAX_PER_DEVICE:g} mA/device, T_j <= {TJ_MAX:g} C (model card). Fractions are of "
      "the samples in the window.")
    w("")
    if net is not None:
        w(f"The boundary sense `{bench['ic_sense_i']}` measures the current entering the "
          "off-chip L-section. Adding any `Rsho` shunt current at RFOUT gives the current leaving "
          "the collector through `Cblock`. Off chip, the boundary current splits again "
          "between `Cmatch` and the load.")
        w("")
    for ln in _tj_scope_md("The `Tj max C` column below"):
        w(ln)
    w("")
    o.extend(_stress_table(points))
    w("")
    if points:
        worst = max(points, key=lambda p: p["stress"]["vce_pk_v"])
        w(f"Worst Vce peak over the sweep: {worst['stress']['vce_pk_v']:.3f} V at "
          f"Pavail {worst['p_avail_dbm']:.1f} dBm ({label(worst['stress'])}).")
        w("")
    if failures:
        w("## Points that could not be extracted (not in the reduction)")
        w("")
        for f in failures:
            w(f"- `{f['corner_id']}`: `{f['code']}`" + (f" ({f['p_avail_dbm']:.1f} dBm)" if "p_avail_dbm" in f else ""))
        w("")
    print("\n".join(o))
    return 0 if points else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
