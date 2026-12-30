#!/usr/bin/env python3
"""Render the npn13G2 device record (Markdown).

Usage: summarize.py <record-id> <git-sha> <dirty:0|1> <klt-version> <ngspice-banner>
                    <provenance.json> <out-dir>

Reads <out-dir>/{dc_family,ft}.report.json. Prints the record on stdout.
Each bench's verified archived request defines its corner grid and current source.
Pre-snapshot runs used a fixed grid and retain their measurement inventory in the klt report.
Exit 1 for a missing report, an unresolved corner, or unavailable input provenance.
Stdlib only; run with -I.
"""
import hashlib
import json
import os
import re
import sys
from collections import defaultdict
from itertools import product
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
import importlib.util
_spec = importlib.util.spec_from_file_location("gen_bench", os.path.join(HERE, "gen_bench.py"))
gb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gb)
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from artifact_paths import sidecar_path  # noqa: E402
from deck_provenance import reported_digest  # noqa: E402
# Model-window constants and the Rth model live once, in sim/lib/device_limits.py
# (provenance marked there); never retype them here.
from device_limits import IC_WIN_PER_NX, TJ_MAX, VBE_WIN, VCE_WIN, rth  # noqa: E402
from provenance import commit_line, sha  # noqa: E402


# Device runs made before request snapshots all used this grid.
LEGACY_GRID = tuple(product(("hbt_typ", "hbt_bcs", "hbt_wcs"), (-40, 27, 125)))


def load(path):
    try:
        with path.open() as report:
            return json.load(report)
    except (OSError, ValueError):
        return None


def _finite_number(value):
    return type(value) in (int, float) and abs(value) <= sys.float_info.max


def _col(cols, name, path, indices=None):
    if name not in cols:
        raise ValueError(f"{path}: column {name} missing from the captured sweep")
    column = cols[name]
    rows = range(len(column)) if indices is None else indices
    samples = []
    for k in rows:
        value = column[k]
        if not _finite_number(value):
            raise ValueError(f"{path}: column {name}, row {k + 1} must contain a finite number")
        samples.append(value)
    return samples


def _at(axis, target, path, what):
    """Return the only row within the sweep tolerance of the requested coordinate."""
    tolerance = 1e-9 * max(1.0, abs(target))
    matches = [k for k, x in enumerate(axis) if abs(x - target) <= tolerance]
    if not matches:
        raise ValueError(f"{path}: {what} not on the captured grid")
    if len(matches) > 1:
        raise ValueError(f"{path}: multiple rows match {what} on the captured grid")
    return matches[0]


def request_grid(corners):
    """Expand the process × temperature grid used by a device bench."""
    if not isinstance(corners, dict) or corners.keys() != {"process", "temperature_c"}:
        raise ValueError("device request requires exactly the process and temperature_c corner axes")
    processes, temps = corners["process"], corners["temperature_c"]
    if not isinstance(processes, list) or not processes:
        raise ValueError("corners.process must be a nonempty list")
    names = [p.get("name") if isinstance(p, dict) else p for p in processes]
    if any(not isinstance(name, str) or not name for name in names):
        raise ValueError("corners.process contains an invalid process name")
    if not isinstance(temps, list) or not temps or not all(map(_finite_number, temps)):
        raise ValueError("corners.temperature_c must be a nonempty list of finite temperatures")
    if len(set(names)) != len(names) or len(set(temps)) != len(temps):
        raise ValueError("duplicate process or temperature in the requested corner grid")
    # Match klt's corner labels: 27 and 27.0 are the same temperature, while
    # distinct fractional temperatures must keep their full precision.
    temps = [int(t) if isinstance(t, float) and t.is_integer() else t for t in temps]
    return tuple(product(names, temps))


def receipt_request_digest(request):
    """Reproduce the pinned klt 0.10.0 single-job receipt's request identity."""
    canonical = dict(request)
    batch = canonical.get("batch")
    if isinstance(batch, dict):
        batch = {key: value for key, value in batch.items()
                 if key not in ("capacity_wait_s", "max_concurrent_jobs")}
        if batch:
            canonical["batch"] = batch
        else:
            del canonical["batch"]
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def verify_request(request, request_path, report, report_path):
    """Bind the snapshot to the netlist and batch job reported by klt."""
    bench = report_path.name.removesuffix(".report.json")
    deck = f"{bench}.spice"
    if request.get("netlist") != deck:
        raise ValueError(f"{request_path.name} names {request.get('netlist')}, expected {deck}")
    netlist = report.get("netlist")
    reported = netlist.get("path") if isinstance(netlist, dict) else None
    # klt omits the path for external decks but still reports their digest.
    if reported is not None and (not isinstance(reported, str) or Path(reported).name != deck):
        raise ValueError(f"report does not identify {deck} as its netlist")
    netlist_hash = reported_digest(report)
    if not netlist_hash or sha(request_path.with_name(deck)) != netlist_hash:
        raise ValueError(f"{deck} differs from the reported netlist")

    remote = (report.get("environment") or {}).get("remote") or {}
    receipt_path = report_path.parent / bench / "batch-receipt.json"
    if remote.get("provider") != "aws-batch-fleet" and not receipt_path.exists():
        return
    with receipt_path.open() as source:
        receipt = json.load(source)
    job = remote.get("job_id")
    if not isinstance(receipt, dict) or not job or receipt.get("job_id") != job:
        raise ValueError("batch receipt does not identify the reported job")
    if receipt.get("netlist_sha256", netlist_hash) != netlist_hash:
        raise ValueError("batch receipt does not identify the reported netlist")
    if receipt_request_digest(request) != receipt.get("request_sha256"):
        raise ValueError("archived request does not match the batch receipt")


def is_legacy_report(bench, report):
    """Pre-snapshot reports name the original deck beside the runner."""
    netlist = (report or {}).get("netlist")
    return (isinstance(netlist, dict)
            and netlist.get("path") == f"sim/device-npn13g2/{bench}.spice"
            and bool(report.get("measurements")))


def bench_request(request_path, report, report_path, *, legacy):
    """Read the current source and grid only after verifying the archived request."""
    if legacy:
        return "measurements", LEGACY_GRID, None
    if not request_path.parent.is_dir():
        raise ValueError(f"missing inputs/ directory for {request_path.name}")
    raw = request_path.read_bytes()
    request = json.loads(raw)
    if not isinstance(request, dict) or not isinstance(request.get("options", {}), dict):
        raise ValueError(f"{request_path.name}: invalid request or options")
    verify_request(request, request_path, report, report_path)
    options = request.get("options", {})
    grid = request_grid(request.get("corners"))
    if options.get("capture_only") is True:
        method = "waveform"
    elif request.get("measurements"):
        method = "measurements"
    elif options.get("waveforms") is True:
        method = "waveform"
    else:
        raise ValueError(f"{request_path.name}: no waveform capture or measurements requested")
    return method, grid, hashlib.sha256(raw).hexdigest()


def _measurements(corner):
    values = corner.get("measurements")
    if not isinstance(values, list) or not values:
        raise ValueError("corner has no requested measurements")
    return {m["name"]: m["value"] for m in values}


def _sweep(corner, report_path):
    artifacts = corner.get("artifacts")
    artifact = artifacts.get("waveform") if isinstance(artifacts, dict) else None
    if not isinstance(artifact, str) or not artifact:
        raise ValueError("corner has no captured waveform")
    path = sidecar_path(artifact, report_path)
    with path.open() as waveform:
        doc = json.load(waveform)
    try:
        names = [v["name"] for v in doc["variables"]]
        points = doc["points"]
    except (KeyError, TypeError) as e:
        raise ValueError(f"{path}: invalid captured sweep header") from e
    if (not names or any(not isinstance(name, str) or not name for name in names)
            or len(names) != len(set(names))):
        raise ValueError(f"{path}: expected distinct column names in the captured sweep")
    if not isinstance(points, list) or not points:
        raise ValueError(f"{path}: expected a nonempty list of captured sweep points")
    for k, row in enumerate(points, start=1):
        if not isinstance(row, list) or len(row) != len(names):
            raise ValueError(f"{path}: row {k} must contain {len(names)} samples")
    cols = dict(zip(names, zip(*points)))
    # The first variable of an ngspice raw plot is the sweep axis.
    return path, _col(cols, names[0], path), cols


def read_dc(corner, report_path, method="waveform"):
    """{(nx, vbe, vce): Ic} from the dc sweep waveform: Ic = +i(Vs_*) (current into the + terminal)."""
    if method == "measurements":
        out = {}
        for name, value in _measurements(corner).items():
            g = re.fullmatch(r"ic_n(\d+)_v(\d+)_vce(\d+)", name)
            if g and value is not None:
                out[(int(g[1]), int(g[2]) / 100.0, int(g[3]) / 100.0)] = value
        return out
    path, axis, cols = _sweep(corner, report_path)
    indices = [_at(axis, vce, path, f"Vce={vce:g}") for vce in gb.VCE]
    out = {}
    for nx in gb.NX:
        for vbe in gb.VBE:
            samples = _col(cols, f"i(vs_{gb.tag(nx, vbe)})", path, indices)
            for vce, value in zip(gb.VCE, samples):
                out[(nx, vbe, vce)] = value
    return out


def read_ft(corner, report_path, method="waveform"):
    """klt's AC waveform stores magnitudes, so h21 needs only the two branch-current columns."""
    if method == "measurements":
        m = _measurements(corner)
        return {(nx, vbe): [(m.get(f"icac_{gb.tag(nx, vbe)}_f{f}"), m.get(f"ibac_{gb.tag(nx, vbe)}_f{f}"))
                            for f in gb.FT_FREQS]
                for nx in gb.NX for vbe in gb.VBE}
    path, freq, cols = _sweep(corner, report_path)
    indices = [_at(freq, float(f), path, "f=%s Hz" % f) for f in gb.FT_FREQS]
    out = {}
    for nx in gb.NX:
        for vbe in gb.VBE:
            tg = gb.tag(nx, vbe)
            ic = _col(cols, f"i(vs_{tg})", path, indices)
            ib = _col(cols, f"i(vb_{tg})", path, indices)
            out[(nx, vbe)] = list(zip(ic, ib))
    return out


def gain_cells(pairs):
    """Render h21 and its fT estimate at each frequency for one bias point."""
    if pairs is None:
        return ["unresolved"] * (2 * len(gb.FT_FREQS))
    cells = []
    for frequency, (collector, base) in zip(gb.FT_FREQS, pairs):
        if collector is None or not base:
            cells.extend(["n/a", "n/a"])
        else:
            gain = collector / base
            cells.extend(["%.4g" % gain, "%.4g" % (gain * float(frequency) / 1e9)])
    return cells


def read_bench(report, path, request_path, read, *, legacy):
    """Keep one entry per requested corner, with None for unresolved data."""
    if report is None:
        return None, {}, [], None
    try:
        method, grid, request_hash = bench_request(request_path, report, path, legacy=legacy)
    except (OSError, ValueError) as error:
        return None, {}, [("request provenance", str(error))], None

    data = dict.fromkeys(grid)
    by_corner = defaultdict(list)
    problems = []
    for corner in report.get("corners", []):
        process, temp = corner.get("process"), corner.get("temperature_c")
        if (not isinstance(process, str) or not _finite_number(temp)
                or (process, temp) not in data or corner.get("supply_v")):
            problems.append((corner.get("corner_id") or "unknown corner", "unexpected corner"))
            continue
        by_corner[process, temp].append(corner)

    for process, temp in grid:
        key = process, temp
        corner_id = f"{process}/novdd/{temp}C"
        matches = by_corner[key]
        if not matches:
            problems.append((corner_id, "missing corner"))
            continue
        if len(matches) > 1:
            problems.append((corner_id, f"duplicate corner ({len(matches)} entries)"))
            continue
        corner = matches[0]
        try:
            if corner["status"] != "pass":
                raise ValueError(f"status {corner['status']}")
            data[key] = read(corner, path, method)
        except (OSError, ValueError, KeyError) as error:
            problems.append((corner_id, f"unresolved ({error})"))
    return method, data, problems, request_hash


def legacy_request_digest(name, original_record):
    """Pre-snapshot runs recorded the raw request hash only in Markdown."""
    filename = f"{name}.request.json"
    path = re.escape(f"sim/device-npn13g2/{filename}")
    matches = re.findall(rf"^- `{path}` `([0-9a-f]{{64}})`$", original_record.read_text(), re.MULTILINE)
    if len(matches) != 1:
        raise ValueError(f"expected one recorded digest for {filename}")
    return matches[0]


def main(argv):
    rid, git_sha, dirty, klt_ver, ng, prov_path, out_dir = argv[1:8]
    prov = json.load(open(prov_path))
    ok = True
    report_paths = {n: Path(out_dir) / f"{n}.report.json" for n in ("dc_family", "ft")}
    reports = {n: load(path) for n, path in report_paths.items()}
    inputs = Path(out_dir) / "inputs"
    legacy_benches = {name for name, report in reports.items()
                      if not inputs.exists() and is_legacy_report(name, report)}
    methods, data, problems, request_hashes = {}, {}, {}, {}
    for name, read in (("dc_family", read_dc), ("ft", read_ft)):
        methods[name], data[name], problems[name], request_hashes[name] = read_bench(
            reports[name], report_paths[name], inputs / f"{name}.request.json", read,
            legacy=name in legacy_benches)
    ic, ft = data["dc_family"], data["ft"]
    L = [f"# npn13G2 single-device load-line study, record {rid}", "",
         "**Simulated** (ngspice via `klt sim`) device data plus an analytic load-line; not a PA",
         "result. All spec rows (Supply, Device flavour, Thermal) stay **DRAFT**: this record",
         "recommends, it does not ratify. Every table names its corner and temperature.", "",
         "## Provenance", "",
         f"- UTC timestamp / record id: `{rid}`",
         commit_line(git_sha, dirty),
         f"- PDK: IHP-Open-PDK pinned `{prov['pinned_release_tag']}`, installed `{prov['installed_release_raw']}` "
         f"(identity route `{prov['identity_route']}`), verified against `sim/pdk.json`",
         f"- `klt`: `{klt_ver}`",
         f"- Local ngspice (preflight only): `{ng}`", ""]
    for n, r in reports.items():
        if r is None:
            L.append(f"- **{n}: no usable report** (see its stderr)")
            ok = False
            continue
        env, rem = r.get("environment", {}), r.get("environment", {}).get("remote") or {}
        where = "batch fleet worker" if rem else "local host"
        L.append(f"- {n}: status **{r.get('status')}** ({r.get('passed')} pass / {r.get('failed')} fail / "
                 f"{r.get('errored')} error of {r.get('corner_count')}); ran on {where}, ngspice major "
                 f"`{env.get('engine_version')}`" + (f", batch job `{rem.get('job_id')}`" if rem else ""))
        if problems[n]:
            if data[n]:
                usable = sum(values is not None for values in data[n].values())
                L.append(f"  - Record data: {usable} of {len(data[n])} requested corners usable.")
            else:
                L.append("  - Record data unavailable. See Record diagnostics.")
    L += ["", "### Decks, requests and model inputs (sha256)", ""]
    if legacy_benches:
        L += ["Request file hashes for pre-snapshot benches come from the original record inventory.", ""]
    for name, report in reports.items():
        request_hash = request_hashes[name]
        if name in legacy_benches:
            try:
                request_hash = legacy_request_digest(name, Path(prov_path).with_name(f"{rid}.md"))
            except (OSError, ValueError) as error:
                print(f"summarize.py: {name} request provenance: {error}", file=sys.stderr)
        deck_hash = reported_digest(report or {})
        for filename, digest in ((f"{name}.request.json", request_hash), (f"{name}.spice", deck_hash)):
            if isinstance(digest, str) and re.fullmatch(r"[0-9a-f]{64}", digest):
                L.append(f"- `sim/device-npn13g2/{filename}` `{digest}`")
            else:
                L.append(f"- `sim/device-npn13g2/{filename}` (run digest unavailable)")
                ok = False
    for f in prov["model_inputs"]:
        L.append(f"- `{f['path']}` `{f['sha256']}`")
    L += ["", "### Code used for this render (sha256)", ""]
    L.append(f"- `sim/device-npn13g2/summarize.py` `{sha(__file__)}`")
    L.append(f"- `sim/device-npn13g2/gen_bench.py` `{sha(os.path.join(HERE, 'gen_bench.py'))}`")
    L.append(f"- `sim/lib/artifact_paths.py` `{sha(os.path.join(HERE, '..', 'lib', 'artifact_paths.py'))}`")
    L.append(f"- `sim/lib/deck_provenance.py` `{sha(os.path.join(HERE, '..', 'lib', 'deck_provenance.py'))}`")
    L.append(f"- `sim/lib/device_limits.py` `{sha(os.path.join(HERE, '..', 'lib', 'device_limits.py'))}`")
    L.append(f"- `sim/lib/provenance.py` `{sha(os.path.join(HERE, '..', 'lib', 'provenance.py'))}`")
    L.append(f"- `sim/lib/bench_gen.py` `{sha(os.path.join(HERE, '..', 'lib', 'bench_gen.py'))}`")

    ac_grid = {
        "measurements": "`.ac dec` 10-100 GHz, h21 read at 20 and 50 GHz; ",
        "waveform": "`.ac lin 3` 20-50 GHz, h21 read at the 20 and 50 GHz grid points; ",
        None: "AC sweep unavailable; ",
    }[methods["ft"]]

    L += ["", "## Ic-Vce family (simulated, mA)", "",
          "Bench `dc_family.spice`: 4-terminal `npn13G2`, self-heating on (card default `selft=1`), "
          f"Vbe fixed per row, Vce swept. `†` = ic above the card window `{IC_WIN_PER_NX:g}*Nx` A "
          f"(OUTSIDE MODEL WINDOW for ic). Vce columns span the window {VCE_WIN[0]:.1f}-{VCE_WIN[1]:.1f} V; "
          f"Vbe rows are inside the {VBE_WIN[0]:.2f}-{VBE_WIN[1]:.2f} V window. At {TJ_MAX:g} C ambient "
          "the card's temperature window is already at its top, so any self-heating puts Tj outside "
          "it (labelled below).", ""]
    vces = gb.VCE
    for proc, t in ic:
        dc = ic[proc, t] or {}
        for nx in gb.NX:
            L += [f"**{proc}, {t:+} C, Nx={nx}** (simulated)", "",
                  "| Vbe (V) | " + " | ".join(f"Vce {v:g} V" for v in vces) + " |",
                  "|---|" + "---|" * len(vces)]
            for vbe in gb.VBE:
                row = []
                for v in vces:
                    x = dc.get((nx, vbe, v))
                    row.append("unresolved" if x is None else "%.4g%s" % (x * 1e3, " †" if x >= IC_WIN_PER_NX * nx else ""))
                L.append(f"| {vbe:.2f} | " + " | ".join(row) + " |")
            L.append("")

    L += ["## fT vs Ic at Vce = %.1f V (simulated)" % gb.FT_VCE, "",
          "Bench `ft.spice`: small-signal h21 = |Ic_ac / Ib_ac| from a 1 V ac base drive with the "
          f"collector ac-shorted; {ac_grid}"
          "fT = |h21| * f0 (single-pole extrapolation, valid while |h21| >> 1 and the -20 dB/dec "
          "slope holds, so the two f0 should agree; where |h21| is near or below 1 the "
          "two estimates disagree and fT is **not** established). Ic is the dc family value at the same Vbe, "
          "Vce = 1.0 V. dT = Rth*Ic*Vce with Rth = 3.26e3*(4/Nx)^0.9 K/W (card), Tj = ambient + dT "
          f"(estimate; the simulated device self-heats internally). `†` = Tj above the +{TJ_MAX:g} C "
          "window ceiling; `‡` = ic above the window.", ""]
    for proc, t in ft:
        dc = ic.get((proc, t)) or {}
        ac = ft[proc, t] or {}
        L += [f"**{proc}, {t:+} C** (simulated)", "",
              "| Nx | Vbe (V) | Ic (mA) | h21 @20 GHz | fT @20 GHz (GHz) | h21 @50 GHz | fT @50 GHz (GHz) | dT (K) | Tj (C) |",
              "|---|---|---|---|---|---|---|---|---|"]
        for nx in gb.NX:
            for vbe in gb.VBE:
                i = dc.get((nx, vbe, gb.FT_VCE))
                dt = rth(nx) * i * gb.FT_VCE if i is not None else None
                tj = t + dt if dt is not None else None
                L.append("| %d | %.2f | %s | %s | %s | %s | %s | %s | %s |" % (
                    nx, vbe, "unresolved" if i is None else "%.4g%s" % (i * 1e3, " ‡" if i >= IC_WIN_PER_NX * nx else ""),
                    *gain_cells(ac.get((nx, vbe))), "unresolved" if dt is None else "%.2f" % dt,
                    "unresolved" if tj is None else "%.1f%s" % (tj, " †" if tj > TJ_MAX else "")))
        L.append("")
    L += ["## Solver diagnostics", ""]
    diags = []
    for n, r in reports.items():
        for c in (r or {}).get("corners", []):
            for d in c.get("diagnostics", []):
                diags.append(f"- {n} `{c['corner_id']}`: status {c['status']}, {d['severity']} `{d['code']}`")
    L += sorted(set(diags)) or ["- none"]
    if any("`singular_matrix`" in d for d in diags):
        L += ["", "Only corners graded `pass` contribute currents to the tables. "
              "A failed corner remains unresolved even when ngspice retained a waveform."]
    if any(problems.values()):
        L += ["", "## Record diagnostics", ""]
        for n, issues in problems.items():
            for corner_id, reason in issues:
                L.append(f"- {n} `{corner_id}`: {reason}")
                print(f"summarize.py: {report_paths[n].name}: {corner_id}: {reason}", file=sys.stderr)
        ok = False
    L += ["", "## Capture method", ""]
    sources = {"waveform": "reads currents from the captured sweep",
               "measurements": "reads currents from per-point `.meas` results",
               None: "has no verified current data source"}
    for name, method in methods.items():
        L.append(f"- `{name}` {sources[method]}.")
    L.append("")
    print("\n".join(L))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
