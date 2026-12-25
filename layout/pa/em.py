#!/usr/bin/env python3
"""Electromigration record for the routed layout, against the DRAFT EM row.

    em.py --provenance layout/pa/provenance.json --record <psat-sweep record.json> \
          --netlist design/netlist/sg13g2-pa.spice --out <report.json> [--date YYYY-MM-DD] [--markdown]

The row is DRAFT (`spec/target-spec.md`, "Electromigration"): this reports the
width or via count of every conductor on the collector, emitter and base
paths, the current each carries at the worst PVT cell of a psat-sweep record,
and flags every conductor above the (P) 2.15 limit. It never grades a pass.
Router-drawn conductors and the PDK cell's own are listed apart when over the
DC limit; a conductor with no assessed current states why.
`--out` is append-only evidence: an existing file is never overwritten.
"""
import datetime
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nets  # noqa: E402

SCHEMA_VERSION = 1
SPEC_FILE = "spec/target-spec.md"
SPEC_ROW = "Electromigration"
LIMITS_SOURCE = ("(P) SG13G2_os_process_spec.pdf, SG13G2 Process Specification Rev. 1.2, "
                 "section 2.15 'Maximum Current Densities (11 years @ 105 C)', p. 16")

WIRE = {
    "Metal1": {"density_ma_per_um": 1.0, "wide_above_um": 0.36,
               "narrow_band_um": (0.16, 0.36), "narrow_ma": 0.36},
    "Metal2": {"density_ma_per_um": 2.0, "wide_above_um": 0.30,
               "narrow_band_um": (0.20, 0.30), "narrow_ma": 0.6},
    "Metal3": {"density_ma_per_um": 2.0, "wide_above_um": 0.30,
               "narrow_band_um": (0.20, 0.30), "narrow_ma": 0.6},
    "Metal4": {"density_ma_per_um": 2.0, "wide_above_um": 0.30,
               "narrow_band_um": (0.20, 0.30), "narrow_ma": 0.6},
    "Metal5": {"density_ma_per_um": 2.0, "wide_above_um": 0.30,
               "narrow_band_um": (0.20, 0.30), "narrow_ma": 0.6},
    "TopMetal1": {"density_ma_per_um": 15.0, "wide_above_um": 0.0},
    "TopMetal2": {"density_ma_per_um": 16.0, "wide_above_um": 0.0},
}
VIA = {"Via1": 0.4, "Via2": 0.4, "Via3": 0.4, "Via4": 0.4, "TopVia1": 1.4, "TopVia2": 10.0}
ASSESSED_CURRENTS = ("collector", "emitter")
# The bias branch (XQref) carries the netlist's reference current, DC only: no peak is simulated.
BIAS_CURRENTS = ("bias-collector", "bias-emitter")
NOT_ASSESSED = {
    "base": "base path: the bench extracts no base current",
    "none": "RF only or no DC path (capacitor path, DC-blocked or unconnected pin, substrate tap)",
}
_SCALE = {"t": 1e12, "g": 1e9, "k": 1e3, "m": 1e-3, "u": 1e-6, "n": 1e-9, "p": 1e-12, "f": 1e-15}
_VALUE = re.compile(r"^([0-9.]+(?:e[+-]?[0-9]+)?)([a-z]*)$", re.IGNORECASE)


def amps(value):
    """A SPICE card value ('1m', '100n', '2.2') in amps."""
    m = _VALUE.match(value.strip())
    if not m:
        raise ValueError(f"not a SPICE value: {value!r}")
    suffix = m.group(2).lower()
    if suffix.startswith("meg"):
        return float(m.group(1)) * 1e6
    return float(m.group(1)) * _SCALE.get(suffix[:1], 1.0)


def capacity_ma(conductor):
    """(P) 2.15 current limit of one conductor, in mA; None where the table
    gives no reading (a bar contact is priced per square contact only)."""
    layer = conductor["layer"]
    if conductor["kind"] == "unpriced":
        return None
    if conductor["kind"] == "via":
        if layer not in VIA:
            raise ValueError(f"(P) 2.15 gives no per-via limit for {layer}")
        return conductor["via_count"] * VIA[layer]
    if conductor["kind"] != "wire" or layer not in WIRE:
        raise ValueError(f"(P) 2.15 gives no wire limit for {conductor['kind']} on {layer}")
    row = WIRE[layer]
    width = float(conductor["width_um"])
    band = row.get("narrow_band_um")
    if band and band[0] <= width <= band[1]:
        return row["narrow_ma"]
    if width > row["wide_above_um"]:
        return width * row["density_ma_per_um"]
    raise ValueError(f"{layer} width {width} um is outside the (P) 2.15 table")


def assess(conductor, i_dc_ma, i_pk_ma, i_ref_ma=0.0, units=1):
    """One conductor with its capacity, its current and its flags.

    `i_dc_ma`/`i_pk_ma` are the current of one unit cell; a conductor's
    `devices_served` counts the unit cells it serves (route.py draws `Nx` of
    them per netlist device), so a device's current is `Nx` times a unit's.
    `current_share` is the fraction of it a layer of a stacked bus carries,
    `plus_bias` adds the reference current `i_ref_ma` to the DC figure, and a
    bias conductor carries `devices_served / units` of the reference current.
    """
    row = dict(conductor)
    row["capacity_ma"] = capacity_ma(conductor)
    bias = conductor["carries"] in BIAS_CURRENTS
    assessed = (bias or conductor["carries"] in ASSESSED_CURRENTS) and row["capacity_ma"] is not None
    row["assessed"] = assessed
    row["i_dc_ma"] = row["i_pk_ma"] = row["ratio_dc"] = row["ratio_pk"] = None
    row["not_assessed_reason"] = None
    if assessed:
        share = conductor.get("current_share", 1.0)
        if bias:
            row["i_dc_ma"] = i_ref_ma * conductor["devices_served"] / units * share
        else:
            extra = i_ref_ma if conductor.get("plus_bias") else 0.0
            row["i_dc_ma"] = (conductor["devices_served"] * i_dc_ma + extra) * share
            row["i_pk_ma"] = conductor["devices_served"] * i_pk_ma * share
            row["ratio_pk"] = row["i_pk_ma"] / row["capacity_ma"]
        row["ratio_dc"] = row["i_dc_ma"] / row["capacity_ma"]
    else:
        row["not_assessed_reason"] = NOT_ASSESSED.get(
            conductor["carries"], "(P) gives a limit per square contact only")
    row["flagged_dc"] = assessed and row["ratio_dc"] > 1.0
    row["flagged_pk"] = row["ratio_pk"] is not None and row["ratio_pk"] > 1.0
    return row


def currents(record, n_devices, i_ref_a):
    """Per-device collector current of a psat-sweep record: its worst cell and
    its worst point inside the model window.

    `ic_dc_ma` is an upper bound on the collector DC current per device:
    (P_DC / V_CC - the reference current) / devices. The base branch through
    `Rb` also draws from V_CC and is not subtracted.
    """
    groups = record.get("cells") or [{"cell": record.get("cell"), "points": record.get("points") or []}]
    found = []
    for group in groups:
        for point in group.get("points") or []:
            stress = point.get("stress") or {}
            if stress.get("ic_pk_a") is None:
                continue
            found.append((group.get("cell") or {}, point, stress))
    if not found:
        raise ValueError("the record has no point with a collector current")

    def entry(cell, point, stress):
        dc = None
        if point.get("p_dc_w") is not None and cell.get("vcc"):
            dc = (point["p_dc_w"] / cell["vcc"] - i_ref_a) / n_devices * 1e3
        return {"cell": cell, "corner_id": point.get("corner_id"),
                "p_out_w": point.get("p_out_w"), "ic_pk_ma": stress["ic_pk_a"] * 1e3,
                "ic_dc_ma": dc, "outside_window": bool(stress.get("outside_window"))}

    worst = max(found, key=lambda f: f[2]["ic_pk_a"])
    in_window = [f for f in found if not f[2].get("outside_window")]
    return {"record_id": record.get("record_id"), "n_devices": n_devices,
            "i_ref_ma": i_ref_a * 1e3, "worst_cell": entry(*worst),
            "worst_in_window": entry(*max(in_window, key=lambda f: f[2]["ic_pk_a"])) if in_window else None}


def _over(row):
    return {"conductor": f"{row['net']} {row['segment']}", "ratio_dc": row["ratio_dc"],
            "ratio_pk": row["ratio_pk"]}


def report(conductors, record, netlist_text):
    doc = nets.parse(netlist_text)
    array = [d for d in doc["devices"].values() if d["nodes"][:2] == ["COLL", "VB"]]
    n_devices = len(array)
    if not n_devices:
        raise ValueError("no output npn13G2 device on COLL and VB in the netlist")
    units = {d["nx"] for d in array}
    if len(units) != 1:
        raise ValueError(f"the output HBTs mix Nx values {sorted(units)}; one unit current serves all")
    units = units.pop()
    i_ref_a = sum(amps(c["value"]) for name, c in doc["cards"].items() if name[0] in "Ii")
    cur = currents(record, n_devices, i_ref_a)

    def assess_at(cell):
        """Every conductor against one cell's current per unit cell."""
        return [assess(c, cell["ic_dc_ma"] / units, cell["ic_pk_ma"] / units, i_ref_a * 1e3, units)
                for c in conductors]

    worst = cur["worst_cell"]
    rows = assess_at(worst)
    flagged = [f"{r['net']} {r['segment']}" for r in rows if r["flagged_dc"] or r["flagged_pk"]]
    in_window = cur["worst_in_window"]
    flagged_in_window = None
    if in_window and in_window["ic_dc_ma"] is not None:
        flagged_in_window = [f"{r['net']} {r['segment']}" for r in assess_at(in_window)
                             if r["flagged_dc"] or r["flagged_pk"]]
    return {"schema_version": SCHEMA_VERSION,
            "kind": "layout-em-record",
            "spec_row": {"file": SPEC_FILE, "row": SPEC_ROW, "status": "DRAFT",
                         "limit_source": LIMITS_SOURCE,
                         "reading": ("reported against the worst PVT cell's per-device collector "
                                     "current, DC and peak, divided by Nx per unit cell; the row's "
                                     "DC-vs-RMS reading is undecided (DR 0001, D-2), so both are "
                                     "carried and neither is graded")},
            "limits": {"wire": WIRE, "via_ma_each": VIA},
            "n_devices": n_devices,
            "units_per_device": units,
            "currents": cur,
            "conductors": rows,
            "flagged": flagged,
            "flagged_in_window": flagged_in_window,
            "router_over_dc_limit": [_over(r) for r in rows if r["flagged_dc"] and r["origin"] != "pdk-cell"],
            "router_over_at_peak": [_over(r) for r in rows if r["flagged_pk"] and r["origin"] != "pdk-cell"],
            "pdk_cell_over_limit": [_over(r) for r in rows
                                    if (r["flagged_dc"] or r["flagged_pk"]) and r["origin"] == "pdk-cell"],
            "not_assessed": [f"{r['net']} {r['segment']}" for r in rows if not r["assessed"]],
            "em_pass_claimed": False}


def _rel(path):
    rel = os.path.relpath(path)
    return path if rel.startswith(os.pardir) else rel


def _num(value, digits=2):
    return "-" if value is None else f"{value:.{digits}f}"


def markdown(rep):
    """The conductor table of a report as Markdown."""
    worst = rep["currents"]["worst_cell"]
    cell = worst["cell"]
    lines = [f"Electromigration against the DRAFT row `{SPEC_ROW}` of `{SPEC_FILE}`: no pass is "
             f"claimed. Currents are per device at the record's worst cell "
             f"({cell.get('process')}, {cell.get('temperature_c')} C, VCC {cell.get('vcc')} V): "
             f"DC {_num(worst['ic_dc_ma'])} mA, peak {_num(worst['ic_pk_ma'])} mA, "
             f"divided by Nx = {rep['units_per_device']} per unit cell. "
             f"{'That cell is outside the model window: a sizing bound, not a pass. ' if worst['outside_window'] else ''}"
             f"{len(rep['flagged'])} of {len(rep['conductors'])} conductors are above the limit.",
             "",
             "| Net | Conductor | Drawn by | Layer | Width / vias | Limit (mA) | I DC (mA) | I pk (mA) | Flag |",
             "|---|---|---|---|---|---|---|---|---|"]
    for r in rep["conductors"]:
        size = (f"{r['via_count']} vias" if r["kind"] == "via" else f"{r['width_um']:.2f} um")
        limit = "-" if r["capacity_ma"] is None else f"{r['capacity_ma']:.2f}"
        if not r["assessed"]:
            flag = f"not assessed: {r['not_assessed_reason']}"
        elif r["ratio_pk"] is None:
            flag = f"{'above limit' if r['flagged_dc'] else 'within'}: DC x{r['ratio_dc']:.2f}, no peak"
        elif r["flagged_dc"] and r["flagged_pk"]:
            flag = f"above limit: DC x{r['ratio_dc']:.1f}, peak x{r['ratio_pk']:.1f}"
        elif r["flagged_pk"]:
            flag = f"above limit at peak: x{r['ratio_pk']:.1f}"
        elif r["flagged_dc"]:
            flag = f"above limit at DC: x{r['ratio_dc']:.1f}"
        else:
            flag = f"within: DC x{r['ratio_dc']:.2f}, peak x{r['ratio_pk']:.2f}"
        lines.append(f"| {r['net']} | {r['segment']} | {r['origin']} | {r['layer']} | {size} | "
                     f"{limit} | {_num(r['i_dc_ma'])} | {_num(r['i_pk_ma'])} | {flag} |")
    return "\n".join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    opts, flag = {}, set()
    it = iter(argv)
    for arg in it:
        if arg == "--markdown":
            flag.add(arg)
        elif arg in ("--provenance", "--record", "--netlist", "--out", "--date"):
            opts[arg[2:]] = next(it, None)
        else:
            sys.stderr.write(__doc__)
            return 2
    if any(k not in opts for k in ("provenance", "record", "netlist", "out")):
        sys.stderr.write(__doc__)
        return 2
    if os.path.exists(opts["out"]):
        sys.stderr.write(f"em.py: {opts['out']} exists; evidence is append-only, choose a new path\n")
        return 2
    with open(opts["provenance"]) as fh:
        prov = json.load(fh)
    with open(opts["record"]) as fh:
        record = json.load(fh)
    with open(opts["netlist"]) as fh:
        netlist = fh.read()
    rep = report(prov["routing"]["conductors"], record, netlist)
    rep["date"] = opts.get("date") or datetime.datetime.now(datetime.timezone.utc).date().isoformat()
    rep["block"] = "sg13g2-pa"
    rep["gds"] = {"path": prov["gds"]["path"], "content_hash": prov["gds"]["content_hash"]}
    rep["record"] = {"path": _rel(opts["record"])}
    try:
        with open(opts["out"], "x") as fh:
            json.dump(rep, fh, indent=2)
            fh.write("\n")
    except FileExistsError:
        sys.stderr.write(f"em.py: {opts['out']} exists; evidence is append-only, choose a new path\n")
        return 2
    if "--markdown" in flag:
        sys.stdout.write(markdown(rep) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
