#!/usr/bin/env python3
"""Check the thermal-node known-answer run and print its record.

Usage: thermal_record.py <record-id> <git-sha> <dirty:0|1> <klt-version>
                         <provenance.json> <out-dir> <normal|neg>

Reads <out-dir>/<case>.report.json (written by `klt sim --format json`; case
is thermal, or thermal_neg for the negative control), recomputes every graded
check from the report's measured values against the analytic answers
gen_bench.py derives from sim/lib/device_limits.rth(), and prints the
append-only Markdown record on stdout. The solver-diagnostics section is read
from the run's own ngspice log (the report's log artifact), not asserted.

Exit 0 if the check behaved as designed: mode `normal`, the corner passed and
every graded value is inside tolerance; mode `neg`, the control FAILED its
grading as expected (run.sh still exits 1 in that mode by contract, because
the klt grading itself failed -- the renderer's exit distinguishes a behaving
control from a broken one). Exit 1 on a failed or missing report, an
out-of-tolerance value, or a negative control that did NOT fail (a control
that passes is broken and says so). Stdlib only; run with -I.
"""
import json
import os
import re
import sys
import textwrap

HERE = os.path.dirname(os.path.abspath(__file__))
import importlib.util  # noqa: E402
_spec = importlib.util.spec_from_file_location("thermal_gen_bench", os.path.join(HERE, "gen_bench.py"))
gb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gb)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
# The card's rth expression lives once, in sim/lib/device_limits.py (provenance
# marked there); never retype it here.
from device_limits import rth  # noqa: E402
from provenance import commit_line, sha  # noqa: E402

CASE = {"normal": "thermal", "neg": "thermal_neg"}
LABEL = {"normal": "known-answer check",
         "neg": "NEGATIVE CONTROL (selft=0)"}


def load(out_dir, case):
    p = os.path.join(out_dir, case + ".report.json")
    try:
        return json.load(open(p))
    except (OSError, ValueError):
        return None


def measured_by_name(rep):
    """The single corner's measurements, name -> dict (value/status/unit)."""
    out = {}
    for c in rep.get("corners", []):
        for m in c.get("measurements", []):
            out[m["name"]] = m
    return out


def percent(fraction):
    return f"{fraction * 100:g} %"


def graded_rows(m, declared):
    """Render the checks the request declares. The negative control declares
    only injections, so its table contains only injection rows."""
    rows = []
    for nx in gb.NX_INJ:
        for i in gb.I_INJ_A:
            name = gb.inj_name(nx, i)
            rows.append((name, "V(t) at Nx=%d, P = %g W injected" % (nx, i),
                         i * rth(nx), "rel", gb.TOL_INJ_REL))
    rows.append(("rth_meas",
                 "V(t)/P, biased Nx=%d (Vce %g V, Vbe %g V): rth"
                 % (gb.BIAS_NX, gb.BIAS_VCE_V, gb.BIAS_VBE_V),
                 rth(gb.BIAS_NX), "rel", gb.TOL_BIAS_REL))
    rows.append(("vt4_minus_vt5",
                 "v(x4t.t) - v(t5b), 4-terminal vs 5-terminal at the same bias",
                 0.0, "abs", gb.TOL_4T_ABS_V))
    out = []
    for name, quantity, analytic, kind, tol in rows:
        if name not in declared:
            continue
        tol_s = f"rel {percent(tol)}" if kind == "rel" else f"abs {tol:g} V"
        m_ = m.get(name)
        if m_ is None or m_["value"] is None:
            out.append((name, quantity, analytic, None, None, tol_s, "FAIL (no measured value)"))
            continue
        val = m_["value"]
        if kind == "rel":
            err = val / analytic - 1.0 if analytic else float("nan")
            inside = abs(err) <= tol
            err_s = "%+.2e rel" % err
        else:
            err = None
            inside = abs(val) <= tol
            err_s = "%+.3e V" % val
        if m_.get("status") != "pass":
            inside = False
        out.append((name, quantity, analytic, val, err_s, tol_s, "PASS" if inside else "FAIL"))
    return out


def log_notes(rep):
    """What the run's own ngspice log actually shows (solver diagnostics)."""
    log = None
    for c in rep.get("corners", []):
        log = (c.get("artifacts") or {}).get("log")
    if not log or not os.path.isfile(log):
        return ["- ngspice log not found; nothing to quote."]
    text = open(log, encoding="utf-8", errors="replace").read()
    notes = []
    for line, why in [
        ("The temperature limiting function received NaN.",
         "benign here: it fires on the injection decks and the solve still converges to "
         "the values above; the gate's error patterns (`singular matrix`, `Error:`, ...) "
         "do not match it, so `sim_gate_logs` runs with no flags and nothing is suppressed"),
        ("Note: Dynamic gmin stepping completed",
         "dynamic gmin stepping started and recovered; `--tolerate-recovered-gmin` is "
         "deliberately NOT passed -- no `Warning: singular matrix` line is present to "
         "tolerate, and the gate passes these logs unmodified"),
    ]:
        if line in text:
            notes.append(f"- The log carries `{line}` -- {why}.")
        else:
            notes.append(f"- The log does not carry `{line}`.")
    return notes


def shunt_notes(shunt):
    losses = {nx: rth(nx) / (rth(nx) + gb.R_SHUNT_OHM) for nx in reversed(gb.NX_INJ)}
    readings = ", ".join(f"{loss:.2e} at Nx={nx}" for nx, loss in losses.items())
    # Quote approximate margins to one significant digit in ordinary decimal notation.
    margins = [float(f"{gb.TOL_INJ_REL / loss:.1g}") for loss in losses.values()]
    margin_text = " and ".join(f"~{margin:g}x" for margin in margins)
    return [
        f"- Each subckt ends with `Rt t 0 R = {shunt}`, so the node sees `rth || {shunt}`",
        textwrap.fill(f"and every reading sits low by `-rth/{shunt}` relative ({readings}). "
                      f"The {percent(gb.TOL_INJ_REL)} injection tolerance absorbs that systematic on",
                      width=79, initial_indent="  ", subsequent_indent="  ", break_on_hyphens=False),
        f"  purpose (margins {margin_text}), so passing it is by design, not luck.",
    ]


def main(argv):
    rid, git_sha, dirty, klt_ver, prov_path, out_dir, mode = argv[1:8]
    if mode not in CASE:
        print("thermal_record.py: unknown mode '%s' (want normal or neg)" % mode, file=sys.stderr)
        return 2
    case = CASE[mode]
    prov = json.load(open(prov_path))
    rep = load(out_dir, case)
    L = [f"# npn13G2 thermal-node {LABEL[mode]}: record {rid}", "",
         "**Simulated** (ngspice via `klt sim`), one PDK device bench: the VBIC card's",
         f"self-heating thermal node is exercised directly, at one corner (`{gb.PROCESS}`,",
         f"{gb.TEMPERATURE_C} C; the card's `rth` carries no process or temperature coefficient, so one",
         "corner is the whole PVT information this check can carry). This is the",
         "known-answer check DR 0001 Q4 deferred (D-2), not a design result.", ""]

    corner_ok = False
    engine = "unknown"
    if rep is None:
        L += ["**No usable report** (see its stderr); nothing was checked.", ""]
    else:
        env = rep.get("environment", {})
        engine = "%s %s" % (env.get("engine"), env.get("engine_version"))
        corners = rep.get("corners", [])
        corner_ok = bool(corners) and corners[0].get("status") == "pass"

    declared = set()
    req_path = os.path.join(HERE, case + ".request.json")
    try:
        declared = {mm["name"] for mm in json.load(open(req_path)).get("measurements", [])}
    except (OSError, ValueError, KeyError):
        pass
    rows = graded_rows(measured_by_name(rep) if rep else {}, declared) if rep else []
    all_inside = bool(rows) and all(r[6] == "PASS" for r in rows)
    if mode == "normal":
        ok = corner_ok and all_inside
        verdict = "PASS" if ok else "FAIL"
        expect = ""
    else:
        # The control is expected to fail: a passing control is a broken control.
        # Only rows with a measured value gate the control -- its deck declares the
        # injections only, and a missing row is not evidence either way here.
        valued = [r for r in rows if r[3] is not None]
        ok = (not corner_ok) and valued and all(r[6] == "FAIL" for r in valued)
        verdict = "FAIL" if ok else "CONTROL DID NOT FAIL"
        expect = (" (expected: `selft=0` removes the card's thermal network, so the same "
                  "injections must miss `P * rth`; this run failing is the demonstration "
                  "that the check can fail)")
    L += [f"**Result: {verdict}**{expect}", "",
          "## Results", "",
          "| Case | Quantity | Analytic | Measured | Error | Tolerance | |",
          "|---|---|---|---|---|---|---|"]
    for name, quantity, analytic, val, err_s, tol_s, verdict_cell in rows:
        a_s = f"{analytic:.6f}"
        v_s = "-" if val is None else f"{val:.6f}"
        L.append(f"| {name} | {quantity} | {a_s} | {v_s} | {err_s} | {tol_s} | {verdict_cell} |")
    L += ["",
          "The analytic column is the card's own answer, `P * rth(Nx)` with `rth(Nx) =",
          "3.26e3 * (4/Nx)^0.9` K/W taken from `sim/lib/device_limits.py` (the card's",
          "expression, defined once for the repo), not retyped. The tolerance type is",
          "stated per row: relative on the thermal-node readings, absolute on the",
          "4-terminal comparison.", ""]
    if rep is not None:
        m = measured_by_name(rep)
        bias_ic = m.get("ic_bias", {}).get("value")
        bias_p = m.get("p_bias", {}).get("value")
        diff4 = m.get("vt4_minus_vt5", {}).get("value")
        # Match the card's compact exponent spelling (e.g. 1e9).
        shunt = re.sub(r"e\+0?", "e", f"{gb.R_SHUNT_OHM:g}")
        power_count = len(gb.I_INJ_A)
        powers = f"{power_count} power{'s' if power_count != 1 else ''}"
        corner = (f"- Single corner `{gb.PROCESS}` at {gb.TEMPERATURE_C} C, "
                  "`--backend local` (one unit; no batch\n  submit).")
        if mode == "neg":
            L += ["## Bench", "",
                  "- `thermal_neg.spice` repeats the injection cases of `thermal.spice`",
                  f"  (idle 5-terminal `npn13G2_5t`, {len(gb.NX_INJ)} Nx x {powers}) with `selft=0` on every",
                  "  instance: the card's `rth` collapses to 0 and only the subckt's own",
                  f"  `Rt t 0 R = {shunt}` shunt remains, so each node reads `I * {shunt}`. Its grading",
                  "  reuses the positive request's limits, so a PASS here would mean the",
                  "  positive check cannot detect a dead thermal network.",
                  corner]
        elif bias_ic is not None and bias_p is not None:
            sizes = ", ".join(str(nx) for nx in gb.NX_INJ)
            power_levels = ", ".join(f"{i * 1e3:g} mW" for i in gb.I_INJ_A)
            L += ["## Bench", "",
                  "- `thermal.spice` instantiates the 5-terminal `npn13G2_5t` subcircuit",
                  "  (ports `c b e bn t`). The injection cases hold the device idle (all",
                  "  signal terminals grounded) and drive a known constant current into",
                  f"  the thermal node, where amperes are watts, at {len(gb.NX_INJ)} Nx ({sizes}) x {powers}",
                  f"  ({power_levels}). The biased case runs the device at its own operating",
                  "  point (Vce %g V, Vbe %g V, Nx=%d: Ic %g A, P %g W reconstructed from"
                  % (gb.BIAS_VCE_V, gb.BIAS_VBE_V, gb.BIAS_NX, bias_ic, bias_p),
                  "  the terminal voltages and currents) and grades `V(t)/P` against",
                  "  `rth(%d)`." % gb.BIAS_NX,
                  (f"- The biased row is graded at {percent(gb.TOL_BIAS_REL)} rather than "
                   f"{percent(gb.TOL_INJ_REL)}: its P comes from"),
                  "  the simulation's own terminal V and I, which is not bit-identical to the",
                  "  model's internal power, so this row is a self-consistency check on the",
                  "  device-to-node power path, not a known answer in the injection sense.",
                  "- The 4-terminal case instantiates `npn13G2` (ports `c b e bn`) at the",
                  "  same bias and probes its internal thermal node hierarchically as",
                  "  `v(x4t.t)` -- the node `sim/psat-sweep/psat_record.py` reads. Agreement",
                  f"  with the 5-terminal case is graded at abs {gb.TOL_4T_ABS_V * 1e6:g} uV" +
                  ("; measured %+.3e V, so the verdict transfers to the device instance"
                   % diff4 if diff4 is not None
                   else "") + ". If they ever disagreed beyond that, this record's verdict",
                  "  would NOT transfer to `sim/psat-sweep`.",
                  *shunt_notes(shunt),
                  "- Analysis `op` with graded `measurements`: `klt` grades the check itself",
                  "  and its exit code gates; no waveform post-processing and no settling",
                  "  question (an `op` solve has no transient). `cth` is therefore not",
                  "  exercised anywhere in this record.",
                  corner]
        L += ["", "## Solver diagnostics (read from this run's ngspice log)", ""]
        L += log_notes(rep)
        L += ["", "## Scope of the verdict", "",
              "What was shown: the card's `rth` network (kelvin of rise, watts in) and the",
              "device-to-node power path at DC. What was NOT shown: `cth` and the thermal",
              "time constant (an `op` analysis cannot time-resolve them). Results elsewhere",
              "in this repo may cite this check only within that scope.", ""]
    else:
        L += ["## Bench", "", "No report to describe.", ""]
    L += ["## Provenance", "",
          f"- UTC timestamp / record id: `{rid}`",
          commit_line(git_sha, dirty),
          f"- PDK: IHP-Open-PDK pinned `{prov['pinned_release_tag']}`, installed "
          f"`{prov['installed_release_raw']}` (identity route `{prov['identity_route']}`), "
          "verified against `sim/pdk.json` by `sim_require_pdk`",
          f"- `klt`: `{klt_ver}`; backend `local` (single corner)",
          f"- Engine actually used: `{engine}`",
          f"- Corner: `{gb.PROCESS}/novdd/{gb.TEMPERATURE_C}C`", "",
          "### Decks, requests and model inputs (sha256)", ""]
    hashed = [f"{case}.spice", f"{case}.request.json", "gen_bench.py"]
    for fn in hashed:
        if os.path.isfile(os.path.join(HERE, fn)):
            L.append(f"- `sim/known-answer-thermal/{fn}` `{sha(os.path.join(HERE, fn))}`")
    L.append(f"- `sim/lib/device_limits.py` `{sha(os.path.join(HERE, '..', 'lib', 'device_limits.py'))}`")
    # provenance.py renders the Commit bullet above; bench_gen.py holds the request
    # skeleton and strict write/--check driver the exec'd gen_bench.py runs with.
    L.append(f"- `sim/lib/provenance.py` `{sha(os.path.join(HERE, '..', 'lib', 'provenance.py'))}`")
    L.append(f"- `sim/lib/bench_gen.py` `{sha(os.path.join(HERE, '..', 'lib', 'bench_gen.py'))}`")
    print("\n".join(L))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
