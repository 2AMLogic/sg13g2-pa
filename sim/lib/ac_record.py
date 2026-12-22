#!/usr/bin/env python3
"""Render the append-only record for the ac-gain / ac-stability benches.

    ac_record.py {gain|stability} <record-id> <git-sha> <dirty> <klt-version> <ngspice-version> <klt-report.json> > record.md
"""
from collections import Counter
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import finding_trackers as ft
import gen_dut_benches as gdb  # noqa: E402
import sparams as sp  # noqa: E402
import spec_rows as sr
from complex_vectors import load_complex_vectors  # noqa: E402
from finding_trackers import line_md, units_md
from provenance import commit_line  # noqa: E402
from pvt_cells import cell_md, cell_of, rung  # noqa: E402

# Every bench fact this record restates -- the nominal cell, the port impedances and the
# S-parameter reference -- lives once in gen_dut_benches.py, which generates both AC
# decks; the swept band is read back from the data. Nothing below is a retyped bench
# number, so a record cannot fall behind the deck that produced it (same rule as
# sim/psat-sweep/psat_record.py; see gen_dut_benches.py's module docstring).
# The same rule covers the record's own provenance bullet: its commit half is
# provenance.commit_line, the one place every sim/ renderer gets it from -- never
# retyped here, so every record states its provenance identically.
# And its sidecar: the complex_vectors.json lookup and decoding is
# complex_vectors.load_complex_vectors, shared with the Monte Carlo pilot's AC
# draw loop, so an archived report replays from a checkout through both.

SPEC = "spec/target-spec.md (RATIFIED rows: Power gain, Input match, Stability small-signal)"

NETLIST_REL = "design/netlist/sg13g2-pa.spice"


def _fmt(x, n=2):
    return f"{x:.{n}f}"


def _band_summary(freq):
    return f"{len(freq)} points, {freq[0] / 1e6:g}-{freq[-1] / 1e6:g} MHz"


def _port_z():
    """The port impedances as the record states them, from the deck generator.

    `sparams.s_from_nodes` normalizes to the source resistance, so the "both ports"
    phrasing is only honest while the two are equal -- it is tested, not typed.
    """
    if gdb.RS_OHM == gdb.RL_OHM:
        return f"{gdb.RS_OHM:g} ohm both ports"
    return f"{gdb.RS_OHM:g} ohm source, {gdb.RL_OHM:g} ohm load"


def _render_matrix(kind, rid, git_sha, dirty, klt_v, ng_v, rep, report_path):
    """The PVT-matrix record (issue #173): one row per declared cell, graded
    against the RATIFIED rows, labelled provisional while the Supply row is
    DRAFT. Full per-frequency sweeps stay in the klt artifacts."""
    rows, failures = [], []
    for c in rep["corners"]:
        cell = cell_of(c)
        if c.get("status") != "pass":
            failures.append((cell, c.get("corner_id", "?"), c.get("status")))
            continue
        freq, d = load_complex_vectors(c["artifacts"]["complex_vectors"], report_path)
        s = sp.s_from_nodes(d)
        row = {"cell": cell, "freq": freq, "corner_id": c.get("corner_id", "?")}
        if kind == "gain":
            row["band"] = sp.band_extrema(s)
        else:
            row["st"] = sp.stability(s)
        rows.append(row)
    out = []
    w = out.append
    # The rungs this record grades, kept for the findings section below: every
    # verdict below `met` names the design iteration that tracks it (issue
    # #194) -- computed in the same loop, so the table and the summary cannot
    # disagree.
    gain_rungs, s11_rungs, mu_rungs = [], [], []
    bench_dir = "ac-gain" if kind == "gain" else "ac-stability"
    w(f"# {bench_dir} record {rid} -- PVT matrix, {len(rep['corners'])} cells")
    w("")
    w(f"**PROVISIONAL: Supply row DRAFT.** The {gdb.VCC_NOM_V:g} V nominal the "
      f"{gdb.PVT_VCC_V[0]:g}/{gdb.VCC_NOM_V:g}/{gdb.PVT_VCC_V[2]:g} V supply points hang "
      "off is DR 0003, PROPOSED -- the spec's Supply row is not ratified, so no verdict "
      "below is a pass claim; each is a per-cell finding.")
    w("")
    w("**Simulated** (ngspice). The DUT's `Lchoke` is **ideal** (lossless, no "
      "self-resonance, no inductor model); `Cblock`, `Cin` and `Rb` are PDK devices "
      "(`cap_cmim`, `rppd`; decision record 0008) at the cell's R/C corner. The network "
      "is not matched (placeholder passives), so a poor S11 is the honest bench output.")
    w("")
    w("## Conditions")
    w("")
    w(f"- Bench: `sim/{bench_dir}/` (spec rows: {SPEC})")
    w(f"- **Declared matrix**: `sim/pvt-matrix.json` -- {len(gdb.PVT_PROCESS_SECTIONS)} HBT "
      f"sections ({', '.join(gdb.PVT_PROCESS_SECTIONS)}) x {len(gdb.PVT_TEMP_C)} ambient "
      f"temperatures ({'/'.join(f'{t:g}' for t in gdb.PVT_TEMP_C)} C) x supply "
      f"{gdb.PVT_VCC_V[0]:g}/{gdb.VCC_NOM_V:g}/{gdb.PVT_VCC_V[2]:g} V (nominal +/-10 %) "
      f"= **{gdb.pvt_cell_count()} cells**; this report grades {len(rows)} of "
      f"{gdb.pvt_cell_count()} declared cells (`klt corner-matrix` verdicts committed under "
      f"`corners/{rid}/`). Quiescent point: the DUT's own mirror bias at the cell's "
      "Vcc. Self-heating on (card default).")
    w("- **R/C process sections**: the spec pairs `res_*`/`cap_*` with the HBT corner of "
      "the same name, and the DUT's `Cblock`/`Cin`/`Rb` are PDK devices (decision record "
      "0008), so every cell loads `cap_<corner>` and `res_<corner>` beside its HBT section.")
    w(f"- DC solve: `.options gmin={gdb.AC_GMIN:g}` -- convergence aid (issue #188); "
      "keeps the 125 C cells' stepping clean without moving the OP or the sweep.")
    w(f"- Source and load: {_port_z()}, S-parameter reference {gdb.RS_OHM:g} ohm; "
      "two independent DUT copies (forward and reverse excitation) per cell.")
    w(commit_line(git_sha, dirty))
    w(f"- klt {klt_v}; {ng_v}; PDK per `sim/pdk.json`.")
    w("")
    if kind == "gain":
        band = f" ({_band_summary(rows[0]['freq'])})" if rows else ""
        w(f"## Per-cell band results{band}")
        w("")
        w("| Cell | min S21 dB | worst S11 dB | Power gain | S11 |")
        w("|---|---|---|---|---|")
        for r in rows:
            mn, wx = r["band"]
            rg = rung(mn > sr.GAIN_TARGET_DB, mn > sr.GAIN_FALLBACK_DB)
            rs = rung(wx < sr.S11_TARGET_DB, wx < sr.S11_FALLBACK_DB)
            gain_rungs.append(rg)
            s11_rungs.append(rs)
            w(f"| {cell_md(r['cell'])} | {mn:.2f} | {wx:.2f} "
              f"| {rg} "
              f"| {rs} |")
        w("")
        w(f"Rungs against the RATIFIED rows (Target / Fallback): power gain > "
          f"{sr.GAIN_TARGET_DB:g} / > {sr.GAIN_FALLBACK_DB:g} dB (min in-band S21); "
          f"S11 < {sr.S11_TARGET_DB:g} / < {sr.S11_FALLBACK_DB:g} dB (worst in-band). "
          "The spec binds the worst cell as the figure.")
        if rows:
            w("")
            w(f"**Worst cell over the matrix**: min S21 "
              f"{min(r['band'][0] for r in rows):.2f} dB, worst "
              f"S11 {max(r['band'][1] for r in rows):.2f} dB.")
    else:
        w(f"## Per-cell stability, {rows[0]['freq'][0] / 1e6:.0f} MHz - "
          f"{rows[0]['freq'][-1] / 1e9:.0f} GHz" if rows else "## Per-cell stability")
        w("")
        mu_rule = f"mu > {sr.MU_MIN:g}"
        w(f"| Cell | min mu | at GHz | min k | max \\|delta\\| | max \\|S11\\| | max \\|S22\\| | {mu_rule} |")
        w("|---|---|---|---|---|---|---|---|")
        for r in rows:
            st, freq = r["st"], r["freq"]
            imin = int(np.argmin(st["mu"]))
            mn = float(st["mu"][imin])
            rg = rung(mn > sr.MU_MIN, mn > sr.MU_MIN)
            mu_rungs.append(rg)
            w(f"| {cell_md(r['cell'])} | {mn:.4f} | {freq[imin] / 1e9:.4g} "
              f"| {float(np.min(st['k'])):.3g} | {float(np.max(st['abs_delta'])):.3g} "
              f"| {st['max_abs_s11']:.4f} | {st['max_abs_s22']:.4f} "
              f"| {rg} |")
        w("")
        w(f"{mu_rule} (Edwards-Sinsky) is the pass metric at every point; k and |delta| are "
          "reported, not graded (k is ill-conditioned on low-S12 topologies). The spec's "
          "Fallback column for this row is \"same\" -- there is no relaxed rung. The "
          "spec binds the worst cell as the figure.")
        if rows:
            w("")
            w("**Worst cell over the matrix**: min mu "
              f"{min(float(np.min(r['st']['mu'])) for r in rows):.4f}.")
    w("")
    if failures:
        w("## Cells with figures withheld")
        w("")
        for cell, cid, status in failures:
            w(f"- {cell_md(cell)} (`{cid}`): klt status `{status}`, grade withheld.")
        w("")
    w("## Findings and their trackers")
    w("")
    w("Each finding this run records, with the design iteration that tracks it "
      "(named only where one exists):")
    w("")
    if kind == "gain":
        fl = [line_md("Input match (S11)", s11_rungs, ft.STABILITY_AND_MATCH),
              line_md("Power gain", gain_rungs, None)]
    else:
        fl = [line_md(f"Stability ({mu_rule})", mu_rungs, ft.STABILITY_AND_MATCH,
                      rung="the rung")]
    error_counts = Counter(status for _cell, _cid, status in failures)
    for status, count in error_counts.items():
        fl.append(units_md(count, "cell", f"with grade withheld (klt status `{status}`)", None))
    fl = [ln for ln in fl if ln]
    if not fl:
        fl = ["- No verdict falls below its rung and every cell was graded."]
    for ln in fl:
        w(ln)
    w("")
    w("Full per-frequency sweeps: klt artifacts under `corners/<id>/`. Points per decade "
      "and the negative-resistance check are unchanged from the nominal-cell bench "
      "(spec: >= 40 pts/decade).")
    w("")
    print("\n".join(out))
    return 0 if rows else 1


def main(argv):
    kind, rid, git_sha, dirty, klt_v, ng_v, report_path = argv[1:8]
    rep = json.load(open(report_path))
    if len(rep.get("corners", [])) != 1:
        return _render_matrix(kind, rid, git_sha, dirty, klt_v, ng_v, rep, report_path)
    corner = rep["corners"][0]
    if corner.get("status") != "pass":
        print(f"ac_record.py: corner status {corner.get('status')!r}", file=sys.stderr)
        return 1
    freq, d = load_complex_vectors(corner["artifacts"]["complex_vectors"], report_path)
    s = sp.s_from_nodes(d)
    out = []
    w = out.append
    w(f"# {'ac-gain' if kind == 'gain' else 'ac-stability'} record {rid}")
    w("")
    w("**Simulated** (ngspice), nominal cell only. The DUT's `Lchoke` is **ideal** "
      "(lossless, no self-resonance, no inductor model); `Cblock`, `Cin` and `Rb` are "
      "PDK devices (decision record 0008). "
      "Not a pass/fail claim: this record shows the bench runs cold. The topology "
      "(DR 0003) is PROPOSED and the Supply row is DRAFT.")
    w("")
    w("## Conditions")
    w("")
    w(f"- Bench: `sim/{'ac-gain' if kind == 'gain' else 'ac-stability'}/` (spec rows: {SPEC})")
    w(f"- Cell: process `{gdb.PROCESS_NOM}`, {gdb.TEMP_NOM_C:g} C ambient, "
      f"Vcc {gdb.VCC_NOM_V:g} V (nominal of DR 0003, PROPOSED); "
      f"corner id `{corner.get('corner_id', '?')}`. Not a PVT matrix (item 5).")
    w("- Quiescent point: DC operating point of the DUT's own mirror bias "
      f"(`Iref`/`Rb` of `{NETLIST_REL}`).")
    w(f"- DC solve: `.options gmin={gdb.AC_GMIN:g}` -- convergence aid (issue #188); "
      "keeps the 125 C cells' stepping clean without moving the OP or the sweep.")
    w(f"- Source and load: {_port_z()}, S-parameter reference {gdb.RS_OHM:g} ohm; "
      "two independent DUT copies (forward and reverse excitation) in one analysis.")
    w(commit_line(git_sha, dirty))
    w(f"- klt {klt_v}; {ng_v}; PDK per `sim/pdk.json`.")
    w("")
    if kind == "gain":
        mn, wx = sp.band_extrema(s)
        w(f"## Band results ({_band_summary(freq)})")
        w("")
        w("| f (MHz) | S21 (dB) | S11 (dB) | S22 (dB) |")
        w("|---|---|---|---|")
        for i, f in enumerate(freq):
            w(f"| {_fmt(f / 1e6, 2)} | {_fmt(sp.db20(s['s21'][i]))} | {_fmt(sp.db20(s['s11'][i]))} | "
              f"{_fmt(sp.db20(s['s22'][i]))} |")
        w("")
        w(f"Transducer gain = |S21|^2 with {gdb.RS_OHM:g} ohm source and {gdb.RL_OHM:g} ohm "
          f"load. Spec targets (power gain > {sr.GAIN_TARGET_DB:g} dB, S11 < {sr.S11_TARGET_DB:g} dB) "
          "are reported against, not asserted: "
          f"min S21 over band {_fmt(mn)} dB, "
          f"worst S11 {_fmt(wx)} dB.")
        w("The network is not matched -- the DUT's `Cin`/`Cblock`/`Lchoke` are placeholder parts "
          f"(values in `{NETLIST_REL}`) -- so a poor S11 is expected and is the honest bench "
          "output.")
    else:
        st = sp.stability(s)
        w(f"## Stability, {_fmt(freq[0] / 1e6, 1)} MHz - {_fmt(freq[-1] / 1e9, 2)} GHz ({len(freq)} points)")
        w("")
        imin = int(np.argmin(st["mu"]))
        w(f"- min mu = {st['mu'][imin]:.4f} at {freq[imin] / 1e9:.4g} GHz "
          f"(Edwards-Sinsky; the pass metric is mu > {sr.MU_MIN:g})")
        w(f"- min mu' = {float(np.min(st['mu_prime'])):.4f}")
        w(f"- min k = {float(np.min(st['k'])):.4g} (reported, not graded), "
          f"max |delta| = {float(np.max(st['abs_delta'])):.4g}")
        w(f"- negative-resistance check: max |S11| = {st['max_abs_s11']:.4f}, "
          f"max |S22| = {st['max_abs_s22']:.4f} (both must be < 1)")
        w(f"- points per decade: {len(freq) / np.log10(freq[-1] / freq[0]):.1f} (spec: >= 40)")
        if st["mu"][imin] > sr.MU_MIN:
            verdict = f"mu > {sr.MU_MIN:g} at every point"
        else:
            verdict = f"mu <= {sr.MU_MIN:g} at one or more points"
        w(f"- observation (this cell only): {verdict}.")
        w("")
        w("| f (GHz) | mu | k | abs(delta) | S21 (dB) |")
        w("|---|---|---|---|---|")
        step = max(1, len(freq) // 30)
        for i in range(0, len(freq), step):
            w(f"| {freq[i] / 1e9:.4g} | {st['mu'][i]:.4g} | {st['k'][i]:.4g} | {st['abs_delta'][i]:.4g} | "
              f"{_fmt(sp.db20(s['s21'][i]))} |")
        w("")
        w("(Every ~Nth point shown; the full sweep is in the klt artifacts under `corners/<id>/`.)")
    w("")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
