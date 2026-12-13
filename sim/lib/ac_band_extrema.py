#!/usr/bin/env python3
"""Offline in-band AC gain and stability extrema table over the declared PVT matrix.

python3 -I sim/lib/ac_band_extrema.py            # print Markdown table to stdout
python3 -I sim/lib/ac_band_extrema.py --write    # write sim/ac-band-extrema.md
python3 -I sim/lib/ac_band_extrema.py --check    # verify committed sim/ac-band-extrema.md
"""

import argparse
import hashlib
import json
import math
import os
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gen_dut_benches as gdb
import sparams as sp
import spec_rows as sr
from complex_vectors import load_complex_vectors, sidecar_path
from pvt_cells import cell_md, cell_of, rung

REPO = Path(__file__).resolve().parents[2]
DEFAULT_MATRIX_REL = gdb.PVT_MATRIX_REL
DEFAULT_GAIN_REPORT_REL = (
    "sim/ac-gain/corners/20261124-112319-1e34f506/ac_gain.report.json"
)
DEFAULT_STABILITY_REPORT_REL = (
    "sim/ac-stability/corners/20261124-112453-1e34f506/ac_stability.report.json"
)
DEFAULT_OUT_REL = "sim/ac-band-extrema.md"

BAND_LO_HZ = gdb.BAND_LO_HZ
BAND_HI_HZ = gdb.BAND_HI_HZ
SAMPLE_TOL_HZ = 1.0
MIN_BAND_POINTS = 11  # Ratified Band row in spec/target-spec.md.

_COMMIT_BULLET_RE = re.compile(r"^-\s+Commit:\s+`([^`]+)`(.*)$", re.MULTILINE)
_DUT_HEADER_RE = re.compile(
    r"^\*\s+DUT:\s+([^,\s]+),\s+sha256\s+([0-9a-fA-F]+)", re.MULTILINE
)
_SUBCKT_RE = re.compile(r"^\.subckt\s+(\S+)", re.MULTILINE)
_RUN_ID_REV_RE = re.compile(r"^\d{8}-\d{6}-([0-9a-fA-F]+)")

GAP_LABELS = {
    "missing_report": "missing report",
    "absent_cell": "absent cell",
    "conflicting_cell": "conflicting cell",
    "failed_cell": "failed cell",
    "unavailable_vector": "unavailable vector",
    "no_in_band_samples": "no in-band samples",
}


def _rel_posix(path, repo_root):
    p = Path(path)
    try:
        return p.resolve().relative_to(Path(repo_root).resolve()).as_posix()
    except ValueError:
        return p.as_posix()


def _cell_key(cell):
    return (
        str(cell["process"]),
        round(float(cell["temperature_c"]), 6),
        round(float(cell["vcc"]), 6),
    )


def _report_cell(corner):
    """Check attribution before using the shared cell reader's defaults."""
    process = corner.get("process")
    supply = corner.get("supply_v")
    if (
        not isinstance(process, str)
        or not process.strip()
        or type(corner.get("temperature_c")) not in (int, float)
        or not isinstance(supply, dict)
        or type(supply.get("vcc")) not in (int, float)
    ):
        raise ValueError("missing or invalid process, temperature_c or supply_v.vcc")
    cell = cell_of(corner)
    if not all(math.isfinite(cell[k]) for k in ("temperature_c", "vcc")):
        raise ValueError("non-finite temperature_c or supply_v.vcc")
    cid = corner.get("corner_id")
    if cid is not None:
        expected = gdb.klt_corner_id(process, supply, cell["temperature_c"])
        if cid != expected:
            raise ValueError(f"corner ID conflicts with coordinates for `{expected}`")
    return cell


def _metric_sweep(kind, artifact, report_path):
    freq, data = load_complex_vectors(artifact, report_path, validate_samples=True)
    if not freq.size:
        raise ValueError("zero frequency samples")
    with np.errstate(divide="ignore", invalid="ignore", over="ignore"):
        s = sp.s_from_nodes(data)
        if not all(np.all(np.isfinite(values)) for values in s.values()):
            raise ValueError("non-finite S-parameters")
        metric = sp.db20(s["s21"]) if kind == "gain" else sp.stability(s)["mu"]
    if not np.all(np.isfinite(metric)):
        raise ValueError("non-finite metric samples")
    return freq, metric


def _fmt_mhz(freq_hz):
    return f"{freq_hz / 1e6:.6g} MHz"


def _fmt_metric(kind, value):
    if kind == "gain":
        return f"{value:.2f} dB"
    return f"{value:.4f} (dimensionless)"


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_pvt_matrix(matrix_path):
    doc = json.loads(Path(matrix_path).read_text(encoding="utf-8"))
    processes = doc["process"]
    vccs = doc["supply_v"]["vcc"]
    temps = doc["temperature_c"]
    cells = []
    for proc in processes:
        for vcc in vccs:
            for temp in temps:
                cells.append(
                    {
                        "process": str(proc),
                        "temperature_c": float(temp),
                        "vcc": float(vcc),
                    }
                )
    return cells


def _discover_companions(report_path, record_path=None, pdk_path=None):
    rp = Path(report_path)
    run_id = rp.parent.name
    rec_dir = None
    if rp.parent.parent.name == "corners":
        rec_dir = rp.parent.parent.parent / "records"
    if record_path is None and rec_dir is not None:
        record_path = rec_dir / f"{run_id}.md"
    if pdk_path is None and rec_dir is not None:
        pdk_path = rec_dir / f"{run_id}.pdk-provenance.json"
    return (
        run_id,
        (Path(record_path) if record_path else None),
        (Path(pdk_path) if pdk_path else None),
    )


def _read_revision_from_record(record_path, run_id):
    if record_path is not None and record_path.is_file():
        text = record_path.read_text(encoding="utf-8")
        m = _COMMIT_BULLET_RE.search(text)
        if m:
            rev = m.group(1).strip()
            tail = m.group(2)
            dirty = "working tree dirty" in tail.lower()
            return rev, dirty, True
        return None, None, True
    m = _RUN_ID_REV_RE.match(run_id)
    return (m.group(1) if m else None), None, False


def _read_pdk_provenance(pdk_path):
    if pdk_path is None or not pdk_path.is_file():
        return None, False
    try:
        doc = json.loads(pdk_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None, False
    return doc, True


def _inspect_dut_deck(repo_root, bench_netlist_path, recorded_sha256):
    if not bench_netlist_path:
        return False, None, None, None
    deck_file = Path(repo_root) / bench_netlist_path
    if not deck_file.is_file():
        return False, None, None, None
    actual_sha = _sha256_file(deck_file)
    if recorded_sha256 and actual_sha != recorded_sha256:
        return False, None, None, None
    text = deck_file.read_text(encoding="utf-8")
    dut_match = _DUT_HEADER_RE.search(text)
    subckt_match = _SUBCKT_RE.search(text)
    dut_path = dut_match.group(1) if dut_match else None
    dut_sha = dut_match.group(2) if dut_match else None
    subckt = subckt_match.group(1) if subckt_match else None
    return True, dut_path, dut_sha, subckt


def _gap_entry(
    cell, gap_kind, gap_reason, *, corner_id=None, vector_path=None, extra=None
):
    entry = {
        "cell": dict(cell),
        "cell_label": cell_md(cell),
        "corner_id": corner_id,
        "status": "gap",
        "gap_kind": gap_kind,
        "gap_reason": gap_reason,
        "value": None,
        "freq_hz": None,
        "full_sweep_value": None,
        "full_sweep_freq_hz": None,
        "provisional_rung": None,
        "vector_path": vector_path,
        "in_band_count": None,
        "total_points": None,
        "sweep_min_hz": None,
        "sweep_max_hz": None,
        "sweep_brackets_band": None,
        "bracket_lo_hz": None,
        "bracket_hi_hz": None,
        "has_lo_edge": None,
        "has_hi_edge": None,
        "has_center": None,
        "missing_edges_hz": [],
        "coverage_status": None,
    }
    if extra:
        entry.update(extra)
    return entry


def analyze_bench(
    kind,
    matrix_cells,
    report_path,
    *,
    repo_root=REPO,
    record_path=None,
    pdk_path=None,
    band_lo_hz=BAND_LO_HZ,
    band_hi_hz=BAND_HI_HZ,
):
    if kind not in ("gain", "stability"):
        raise ValueError(f"unsupported bench kind: {kind}")

    rp = Path(report_path)
    repo_root = Path(repo_root)
    run_id, rec_p, pdk_p = _discover_companions(
        rp, record_path=record_path, pdk_path=pdk_path
    )
    revision, dirty, rec_present = _read_revision_from_record(rec_p, run_id)
    pdk_doc, pdk_present = _read_pdk_provenance(pdk_p)

    bench_name = "ac-gain" if kind == "gain" else "ac-stability"
    metric_name = "min S21" if kind == "gain" else "min mu"
    metric_units = "dB" if kind == "gain" else "dimensionless"

    provenance = {
        "run_id": run_id,
        "revision": revision,
        "dirty": dirty,
        "klt_version": None,
        "engine": None,
        "engine_version": None,
        "bench_netlist_path": None,
        "bench_netlist_sha256": None,
        "bench_netlist_identity": None,
        "bench_netlist_verified": False,
        "dut_netlist_path": None,
        "dut_netlist_sha256": None,
        "dut_subckt": None,
        "pdk_variant": pdk_doc.get("pinned_variant") if pdk_doc else None,
        "pdk_release": pdk_doc.get("pinned_release_tag") if pdk_doc else None,
        "pdk_verified": pdk_doc.get("verified") if pdk_doc else None,
        "model_inputs": [
            {"name": Path(m["path"]).name, "sha256": m["sha256"]}
            for m in (pdk_doc.get("model_inputs") or [])
        ]
        if pdk_doc
        else [],
        "corner_section_libs": [],
    }

    report_rel = _rel_posix(rp, repo_root)
    record_rel = _rel_posix(rec_p, repo_root) if rec_p is not None else None
    pdk_rel = _rel_posix(pdk_p, repo_root) if pdk_p is not None else None

    if not rp.is_file():
        cells = [
            _gap_entry(cell, "missing_report", f"report file missing: {report_rel}")
            for cell in matrix_cells
        ]
        return {
            "kind": kind,
            "bench_name": bench_name,
            "metric_name": metric_name,
            "metric_units": metric_units,
            "band_lo_hz": float(band_lo_hz),
            "band_hi_hz": float(band_hi_hz),
            "report_path": report_rel,
            "report_missing": True,
            "report_error": f"report file not found: {report_rel}",
            "record_path": record_rel,
            "record_present": rec_present,
            "pdk_path": pdk_rel,
            "pdk_present": pdk_present,
            "provenance": provenance,
            "cells": cells,
            "declared_count": len(matrix_cells),
            "usable_count": 0,
            "gap_count": len(cells),
            "worst_cell": None,
            "full_sweep_worst_cell": None,
            "undeclared_corners": [],
            "unresolved_corners": [],
        }

    try:
        rep = json.loads(rp.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        cells = [
            _gap_entry(
                cell,
                "missing_report",
                f"report unreadable ({type(exc).__name__}): {exc}",
            )
            for cell in matrix_cells
        ]
        return {
            "kind": kind,
            "bench_name": bench_name,
            "metric_name": metric_name,
            "metric_units": metric_units,
            "band_lo_hz": float(band_lo_hz),
            "band_hi_hz": float(band_hi_hz),
            "report_path": report_rel,
            "report_missing": True,
            "report_error": f"report unreadable: {exc}",
            "record_path": record_rel,
            "record_present": rec_present,
            "pdk_path": pdk_rel,
            "pdk_present": pdk_present,
            "provenance": provenance,
            "cells": cells,
            "declared_count": len(matrix_cells),
            "usable_count": 0,
            "gap_count": len(cells),
            "worst_cell": None,
            "full_sweep_worst_cell": None,
            "undeclared_corners": [],
            "unresolved_corners": [],
        }

    env = rep.get("environment") or {}
    rep_prov = rep.get("provenance") or {}
    netlist_info = rep.get("netlist") or {}
    bench_nl_path = netlist_info.get("path") if isinstance(netlist_info, dict) else None
    bench_nl_sha = env.get("netlist_sha256")
    if not bench_nl_sha:
        inp = rep_prov.get("input") or {}
        ch = inp.get("content_hash")
        if isinstance(ch, str) and ch.startswith("sha256:"):
            bench_nl_sha = ch.split(":", 1)[1]

    verified_deck, dut_path, dut_sha, dut_subckt = _inspect_dut_deck(
        repo_root, bench_nl_path, bench_nl_sha
    )
    rep_pdk = rep_prov.get("pdk") or {}
    provenance.update(
        {
            "klt_version": rep_prov.get("klt_version"),
            "engine": env.get("engine"),
            "engine_version": env.get("engine_version"),
            "bench_netlist_path": bench_nl_path,
            "bench_netlist_sha256": bench_nl_sha,
            "bench_netlist_identity": env.get("netlist_identity"),
            "bench_netlist_verified": verified_deck,
            "dut_netlist_path": dut_path,
            "dut_netlist_sha256": dut_sha,
            "dut_subckt": dut_subckt,
            "pdk_variant": provenance["pdk_variant"] or rep_pdk.get("name"),
            "pdk_release": provenance["pdk_release"] or rep_pdk.get("version"),
            "corner_section_libs": [
                {"name": lib.get("name"), "sha256": lib.get("sha256")}
                for lib in (env.get("corner_section_libs") or [])
            ],
        }
    )

    declared_keys = {_cell_key(c) for c in matrix_cells}
    corners_by_key = {}
    undeclared = []
    unresolved = []
    for row, corner in enumerate(rep.get("corners") or [], start=1):
        label = f"row {row}"
        if not isinstance(corner, dict):
            unresolved.append(f"{label} has no corner fields")
            continue
        if corner.get("corner_id") is not None:
            label += f" (`{corner['corner_id']}`)"
        try:
            c_cell = _report_cell(corner)
        except (ValueError, TypeError, OverflowError) as exc:
            unresolved.append(f"{label}: {exc}")
            continue
        k = _cell_key(c_cell)
        if k not in declared_keys:
            undeclared.append(corner.get("corner_id") or cell_md(c_cell))
            continue
        corners_by_key.setdefault(k, []).append((label, corner))

    entries = []
    for cell in matrix_cells:
        key = _cell_key(cell)
        matched = corners_by_key.get(key)
        if not matched:
            entries.append(
                _gap_entry(cell, "absent_cell", "declared PVT cell absent from report")
            )
            continue
        if len(matched) > 1:
            labels = ", ".join(label for label, _ in matched)
            entries.append(
                _gap_entry(
                    cell,
                    "conflicting_cell",
                    f"multiple report rows claim this PVT cell: {labels}",
                )
            )
            continue
        _, corner = matched[0]
        cid = corner.get("corner_id")
        c_status = corner.get("status")
        if c_status != "pass":
            entries.append(
                _gap_entry(
                    cell,
                    "failed_cell",
                    f"klt corner status `{c_status}`",
                    corner_id=cid,
                )
            )
            continue

        artifacts = corner.get("artifacts")
        artifact = (
            artifacts.get("complex_vectors") if isinstance(artifacts, dict) else None
        )
        if not isinstance(artifact, str) or not artifact:
            entries.append(
                _gap_entry(
                    cell,
                    "unavailable_vector",
                    "no complex_vectors artifact recorded",
                    corner_id=cid,
                )
            )
            continue

        try:
            resolved_sidecar = sidecar_path(artifact, rp)
            vec_rel = _rel_posix(resolved_sidecar, repo_root)
        except ValueError as exc:
            entries.append(
                _gap_entry(
                    cell,
                    "unavailable_vector",
                    f"invalid vector path: {exc}",
                    corner_id=cid,
                )
            )
            continue

        try:
            freq, full_arr = _metric_sweep(kind, artifact, rp)
        except (
            OSError,
            ValueError,
            KeyError,
            TypeError,
            AttributeError,
            OverflowError,
        ) as exc:
            reason = exc.strerror if isinstance(exc, OSError) else str(exc)
            entries.append(
                _gap_entry(
                    cell,
                    "unavailable_vector",
                    f"vector unusable ({type(exc).__name__}): {reason}",
                    corner_id=cid,
                    vector_path=vec_rel,
                )
            )
            continue

        sweep_min_hz = float(np.min(freq))
        sweep_max_hz = float(np.max(freq))
        sweep_brackets = bool(
            sweep_min_hz <= band_lo_hz + SAMPLE_TOL_HZ
            and sweep_max_hz >= band_hi_hz - SAMPLE_TOL_HZ
        )
        below = freq[freq < band_lo_hz - SAMPLE_TOL_HZ]
        above = freq[freq > band_hi_hz + SAMPLE_TOL_HZ]
        bracket_lo_hz = float(np.max(below)) if below.size else None
        bracket_hi_hz = float(np.min(above)) if above.size else None
        center_hz = (band_lo_hz + band_hi_hz) / 2
        has_lo = bool(np.any(np.abs(freq - band_lo_hz) <= SAMPLE_TOL_HZ))
        has_hi = bool(np.any(np.abs(freq - band_hi_hz) <= SAMPLE_TOL_HZ))
        has_center = bool(np.any(np.abs(freq - center_hz) <= SAMPLE_TOL_HZ))
        missing_edges = []
        if not has_lo:
            missing_edges.append(float(band_lo_hz))
        if not has_hi:
            missing_edges.append(float(band_hi_hz))

        in_band_mask = (freq >= band_lo_hz - SAMPLE_TOL_HZ) & (
            freq <= band_hi_hz + SAMPLE_TOL_HZ
        )
        ib_freq = freq[in_band_mask]
        in_band_count = np.unique(ib_freq).size

        if in_band_count == 0:
            entries.append(
                _gap_entry(
                    cell,
                    "no_in_band_samples",
                    f"0 samples in {_fmt_mhz(band_lo_hz)}-{_fmt_mhz(band_hi_hz)} "
                    f"(sweep {_fmt_mhz(sweep_min_hz)}-{_fmt_mhz(sweep_max_hz)})",
                    corner_id=cid,
                    vector_path=vec_rel,
                    extra={
                        "in_band_count": 0,
                        "total_points": int(freq.size),
                        "sweep_min_hz": sweep_min_hz,
                        "sweep_max_hz": sweep_max_hz,
                        "sweep_brackets_band": sweep_brackets,
                        "bracket_lo_hz": bracket_lo_hz,
                        "bracket_hi_hz": bracket_hi_hz,
                        "has_lo_edge": False,
                        "has_hi_edge": False,
                        "has_center": False,
                        "missing_edges_hz": [float(band_lo_hz), float(band_hi_hz)],
                        "coverage_status": "no_in_band_samples",
                    },
                )
            )
            continue

        metric_arr = full_arr[in_band_mask]
        idx = int(np.argmin(metric_arr))
        full_idx = int(np.argmin(full_arr))
        val = float(metric_arr[idx])
        full_val = float(full_arr[full_idx])
        full_freq = float(freq[full_idx])
        if kind == "gain":
            prov_rung = rung(val > sr.GAIN_TARGET_DB, val > sr.GAIN_FALLBACK_DB)
        else:
            prov_rung = rung(val > sr.MU_MIN, val > sr.MU_MIN)

        complete = has_lo and has_hi and has_center and in_band_count >= MIN_BAND_POINTS
        # A sample can establish a miss even if the rest of the band is undersampled.
        if not complete and prov_rung != "missed":
            prov_rung = None
        entries.append(
            {
                "cell": dict(cell),
                "cell_label": cell_md(cell),
                "corner_id": cid,
                "status": "usable",
                "gap_kind": None,
                "gap_reason": None,
                "value": val,
                "freq_hz": float(ib_freq[idx]),
                "full_sweep_value": full_val,
                "full_sweep_freq_hz": full_freq,
                "provisional_rung": prov_rung,
                "vector_path": vec_rel,
                "in_band_count": in_band_count,
                "total_points": int(freq.size),
                "sweep_min_hz": sweep_min_hz,
                "sweep_max_hz": sweep_max_hz,
                "sweep_brackets_band": sweep_brackets,
                "bracket_lo_hz": bracket_lo_hz,
                "bracket_hi_hz": bracket_hi_hz,
                "has_lo_edge": has_lo,
                "has_hi_edge": has_hi,
                "has_center": has_center,
                "missing_edges_hz": missing_edges,
                "coverage_status": "complete"
                if complete
                else "incomplete_in_band_coverage",
            }
        )

    usable = [e for e in entries if e["status"] == "usable"]
    worst = min(usable, key=lambda e: e["value"]) if usable else None
    full_worst = min(usable, key=lambda e: e["full_sweep_value"]) if usable else None
    return {
        "kind": kind,
        "bench_name": bench_name,
        "metric_name": metric_name,
        "metric_units": metric_units,
        "band_lo_hz": float(band_lo_hz),
        "band_hi_hz": float(band_hi_hz),
        "report_path": report_rel,
        "report_missing": False,
        "report_error": None,
        "record_path": record_rel,
        "record_present": rec_present,
        "pdk_path": pdk_rel,
        "pdk_present": pdk_present,
        "provenance": provenance,
        "cells": entries,
        "declared_count": len(matrix_cells),
        "usable_count": len(usable),
        "gap_count": len(entries) - len(usable),
        "worst_cell": worst,
        "full_sweep_worst_cell": full_worst,
        "undeclared_corners": undeclared,
        "unresolved_corners": unresolved,
    }


def build_evidence(
    *,
    repo_root=REPO,
    matrix_path=None,
    gain_report=None,
    stability_report=None,
    gain_record=None,
    stability_record=None,
    gain_pdk=None,
    stability_pdk=None,
    band_lo_hz=BAND_LO_HZ,
    band_hi_hz=BAND_HI_HZ,
):
    root = Path(repo_root)
    mp = Path(matrix_path) if matrix_path is not None else root / DEFAULT_MATRIX_REL
    gp = (
        Path(gain_report) if gain_report is not None else root / DEFAULT_GAIN_REPORT_REL
    )
    sp_rep = (
        Path(stability_report)
        if stability_report is not None
        else root / DEFAULT_STABILITY_REPORT_REL
    )
    matrix_cells = load_pvt_matrix(mp)
    gain = analyze_bench(
        "gain",
        matrix_cells,
        gp,
        repo_root=root,
        record_path=gain_record,
        pdk_path=gain_pdk,
        band_lo_hz=band_lo_hz,
        band_hi_hz=band_hi_hz,
    )
    stability = analyze_bench(
        "stability",
        matrix_cells,
        sp_rep,
        repo_root=root,
        record_path=stability_record,
        pdk_path=stability_pdk,
        band_lo_hz=band_lo_hz,
        band_hi_hz=band_hi_hz,
    )
    return {
        "matrix_path": _rel_posix(mp, root),
        "declared_count": len(matrix_cells),
        "band_lo_hz": float(band_lo_hz),
        "band_hi_hz": float(band_hi_hz),
        "benches": {"gain": gain, "stability": stability},
    }


def _rev_tag(prov):
    rev = prov.get("revision") or "unknown"
    if prov.get("dirty") is True:
        return f"`{rev}` (working tree dirty)"
    if prov.get("dirty") is False:
        return f"`{rev}` (clean)"
    return f"`{rev}` (clean/dirty unknown)"


def _gap_label(gap_kind):
    return GAP_LABELS.get(gap_kind, gap_kind.replace("_", " "))


def _coverage_gaps(entries, bench):
    details = []
    missing_edges = sorted({f for entry in entries for f in entry["missing_edges_hz"]})
    if missing_edges:
        details.append("missing edges " + ", ".join(_fmt_mhz(f) for f in missing_edges))
    if any(not entry["has_center"] for entry in entries):
        center_hz = (bench["band_lo_hz"] + bench["band_hi_hz"]) / 2
        details.append(f"missing center ({_fmt_mhz(center_hz)})")
    if any(entry["in_band_count"] < MIN_BAND_POINTS for entry in entries):
        details.append(f"fewer than {MIN_BAND_POINTS} distinct in-band points")
    return "; ".join(details)


def _coverage_cell_text(entry, bench):
    if entry["status"] == "gap":
        return f"GAP ({_gap_label(entry['gap_kind'])}): {entry['gap_reason']}"
    if entry["coverage_status"] == "complete":
        return f"complete ({entry['in_band_count']} in-band points; both edges and center sampled)"
    count = entry["in_band_count"]
    gaps = _coverage_gaps([entry], bench)
    bracket_note = "; full sweep brackets band" if entry["sweep_brackets_band"] else ""
    return (
        f"sampled minimum; incomplete in-band coverage "
        f"({count} in-band {'point' if count == 1 else 'points'}; {gaps}{bracket_note})"
    )


def _model_dut_short(prov, cell):
    dut = prov.get("dut_subckt") or prov.get("bench_netlist_path") or "unknown DUT"
    pdk = prov.get("pdk_release") or "unknown PDK"
    return f"`{dut}` / `cornerHBT.lib:{cell['process']}` ({pdk})"


def _sim_md_link(rel_path):
    target = rel_path.removeprefix("sim/")
    return f"[`{rel_path}`]({target})"


def _render_bench_provenance(w, bench):
    prov = bench["provenance"]
    w(f"### `{bench['bench_name']}` ({bench['metric_name']}, {bench['metric_units']})")
    w("")
    rep_status = (
        "present"
        if not bench["report_missing"]
        else f"MISSING ({bench['report_error']})"
    )
    w(f"- Originating report: `{bench['report_path']}` ({rep_status})")
    if bench["record_path"]:
        if bench["record_present"]:
            link = _sim_md_link(bench["record_path"])
            if bench["kind"] == "stability":
                w(
                    f"- Companion full-sweep record (10 MHz-30 GHz): {link} "
                    "(full-sweep stability results, k, |delta| and negative-resistance checks live here)"
                )
            else:
                w(f"- Companion bench record: {link}")
        else:
            w(f"- Companion bench record: `{bench['record_path']}` (missing)")
    if bench["pdk_path"]:
        pdk_state = "present" if bench["pdk_present"] else "missing"
        w(f"- Companion PDK provenance: `{bench['pdk_path']}` ({pdk_state})")
    w(f"- Design revision: {_rev_tag(prov)} (run ID `{prov['run_id']}`)")
    if prov.get("bench_netlist_path"):
        nl_sha = prov.get("bench_netlist_sha256") or "unrecorded"
        nl_id = prov.get("bench_netlist_identity") or "unrecorded"
        if prov.get("bench_netlist_verified"):
            w(
                f"- Bench and DUT identity: `{prov['bench_netlist_path']}` "
                f"(sha256 `{nl_sha}`, netlist identity `{nl_id}`), verified against checkout -> "
                f"DUT `{prov['dut_netlist_path']}` (sha256 `{prov['dut_netlist_sha256']}`, "
                f"`.subckt {prov['dut_subckt']}`)"
            )
        else:
            w(
                f"- Bench and DUT identity: `{prov['bench_netlist_path']}` "
                f"(sha256 `{nl_sha}`, netlist identity `{nl_id}`; checkout deck unverified or absent)"
            )
    pdk_parts = [
        f"variant `{prov.get('pdk_variant') or 'unknown'}`",
        f"release `{prov.get('pdk_release') or 'unknown'}`",
    ]
    if prov.get("pdk_verified") is True:
        pdk_parts.append("verified")
    model_hashes = []
    if prov.get("model_inputs"):
        model_hashes = [f"`{m['name']}` `{m['sha256']}`" for m in prov["model_inputs"]]
    elif prov.get("corner_section_libs"):
        model_hashes = [
            f"`{m['name']}` `{m['sha256'] or 'unrecorded'}`"
            for m in prov["corner_section_libs"]
        ]
    model_str = f"; models: {', '.join(model_hashes)}" if model_hashes else ""
    w(f"- PDK and model identity: {', '.join(pdk_parts)}{model_str}")
    if prov.get("engine") or prov.get("klt_version"):
        w(
            f"- Simulator and runner recorded in report: "
            f"`{prov.get('engine') or 'unknown'}` {prov.get('engine_version') or '?'}, "
            f"`klt` {prov.get('klt_version') or '?'}; quiescent mirror bias, "
            f"ideal lossless passives (`Lchoke`/`Cblock`/`Cin`), "
            f"{gdb.RS_OHM:g} ohm source / {gdb.RL_OHM:g} ohm load"
        )
    w("")


def _render_bench_table(w, bench):
    prov = bench["provenance"]
    band_str = f"{_fmt_mhz(bench['band_lo_hz'])}-{_fmt_mhz(bench['band_hi_hz'])}"
    if bench["kind"] == "gain":
        heading = f"## In-band gain extrema (`ac-gain`, {band_str})"
        metric_col = "min in-band S21 (dB)"
        thresh_note = (
            f"Provisional rungs against RATIFIED Power gain thresholds "
            f"(Target > {sr.GAIN_TARGET_DB:g} dB / Fallback > {sr.GAIN_FALLBACK_DB:g} dB)."
        )
    else:
        heading = f"## In-band stability extrema (`ac-stability`, {band_str})"
        metric_col = "min in-band mu (dimensionless)"
        thresh_note = (
            f"Provisional rung against RATIFIED Stability small-signal threshold "
            f"(mu > {sr.MU_MIN:g}, dimensionless; Fallback is same)."
        )

    w(heading)
    w("")
    w(
        f"Declared PVT cells: **{bench['declared_count']}**; usable: **{bench['usable_count']}**; "
        f"explicit gaps: **{bench['gap_count']}**. Originating report: `{bench['report_path']}`."
    )
    if (
        bench["kind"] == "stability"
        and bench["record_path"]
        and bench["record_present"]
    ):
        full_w = bench.get("full_sweep_worst_cell")
        if full_w is not None:
            full_note = (
                f" (full-sweep worst usable cell: `min mu = {full_w['full_sweep_value']:.4f}` "
                f"at `{_fmt_mhz(full_w['full_sweep_freq_hz'])}`)"
            )
        else:
            full_note = ""
        w(
            f"For full 10 MHz-30 GHz stability sweeps{full_note}, see the existing companion record "
            f"{_sim_md_link(bench['record_path'])}."
        )
    if prov.get("dirty") is True:
        w(
            f"**Qualification:** revision `{prov.get('revision')}` was recorded with a "
            "**working tree dirty**; every stability figure below carries that qualification."
        )
    w("")

    usable = [e for e in bench["cells"] if e["status"] == "usable"]
    incomplete = [
        e for e in usable if e["coverage_status"] == "incomplete_in_band_coverage"
    ]
    if incomplete:
        gaps = _coverage_gaps(incomplete, bench)
        bracket_extra = ""
        br_lo = {
            e["bracket_lo_hz"] for e in incomplete if e["bracket_lo_hz"] is not None
        }
        br_hi = {
            e["bracket_hi_hz"] for e in incomplete if e["bracket_hi_hz"] is not None
        }
        if len(br_lo) == 1 and len(br_hi) == 1:
            bracket_extra = (
                f"; nearest bracketing samples outside the band are "
                f"{_fmt_mhz(next(iter(br_lo)))} and {_fmt_mhz(next(iter(br_hi)))}"
            )
        w(
            f"**In-band coverage check:** {len(incomplete)} of {len(usable)} usable cells have "
            f"**sampled minimum; incomplete in-band coverage** "
            f"({gaps}{bracket_extra})."
        )
        w("")
    elif usable:
        sample_counts = sorted({e["in_band_count"] for e in usable})
        counts_txt = "/".join(str(c) for c in sample_counts)
        w(
            f"**In-band coverage check:** all {len(usable)} usable cells sample both band edges "
            f"({_fmt_mhz(bench['band_lo_hz'])} and {_fmt_mhz(bench['band_hi_hz'])}) "
            f"and the center with {counts_txt} distinct in-band points."
        )
        w("")

    w(
        f"| Corner | {metric_col} | Worst sampled frequency | Provisional rung | "
        "In-band coverage / gap status | Revision and model/DUT provenance | Originating vector |"
    )
    w("|---|---|---|---|---|---|---|")
    rev_txt = _rev_tag(prov)
    for entry in bench["cells"]:
        if entry["status"] == "usable":
            m_txt = _fmt_metric(bench["kind"], entry["value"])
            f_txt = _fmt_mhz(entry["freq_hz"])
            r_txt = (
                f"provisional: `{entry['provisional_rung']}`"
                if entry["provisional_rung"]
                else "—"
            )
        else:
            m_txt = "—"
            f_txt = "—"
            r_txt = "—"
        cov_txt = _coverage_cell_text(entry, bench)
        prov_txt = f"{rev_txt}; {_model_dut_short(prov, entry['cell'])}"
        vec_txt = f"`{entry['vector_path']}`" if entry["vector_path"] else "—"
        w(
            f"| {entry['cell_label']} | {m_txt} | {f_txt} | {r_txt} | "
            f"{cov_txt} | {prov_txt} | {vec_txt} |"
        )
    w("")
    w(
        f"{thresh_note} With incomplete coverage, a sampled minimum can establish a miss. "
        "Target and fallback rungs require complete coverage."
    )
    w("")

    worst = bench["worst_cell"]
    if worst is not None:
        qual = []
        if bench["gap_count"] > 0:
            qual.append(f"incomplete matrix: {bench['gap_count']} gap(s) excluded")
        if incomplete:
            qual.append("sampled minimum; incomplete in-band coverage")
        if prov.get("dirty") is True:
            qual.append("working tree dirty")
        qual_txt = f" ({'; '.join(qual)})" if qual else ""
        w(
            f"**Worst usable cell over matrix**: {worst['cell_label']} -> "
            f"**{_fmt_metric(bench['kind'], worst['value'])}** at **{_fmt_mhz(worst['freq_hz'])}**"
            f"{qual_txt}."
        )
    else:
        w(
            "**Worst usable cell over matrix**: none (no usable cells; all declared cells are gaps)."
        )
    w("")


def render_markdown(evidence):
    out = []
    w = out.append
    band_str = f"{_fmt_mhz(evidence['band_lo_hz'])}-{_fmt_mhz(evidence['band_hi_hz'])}"
    gain = evidence["benches"]["gain"]
    stab = evidence["benches"]["stability"]

    w("# T1 item 8 offline AC band extrema table (provisional)")
    w("")
    w(
        "**PROVISIONAL — NOT A SIGNOFF PASS CLAIM.** This table is generated offline from "
        "committed `klt sim` archives (`ngspice` simulations) at each cell's quiescent operating "
        "point through **ideal, lossless passives** (`Lchoke`, `Cblock`, `Cin`). The `Band`, "
        "`Power gain` and `Stability, small-signal` rows of `spec/target-spec.md` are **RATIFIED** "
        "(DR 0001), while `Supply` remains **DRAFT** (the 0.8 V nominal for 0.72/0.8/0.88 V is "
        "DR 0003, PROPOSED). All threshold rungs below are provisional."
    )
    w("")
    w(
        "**Scope discipline:** Do not infer saturated output power (`Psat`) from small-signal gain "
        "(`S21`). Device-level gain (`sim/device-npn13g2/`) and full-amplifier performance "
        "(`sg13g2-pa`) have different scopes. T1 item 8 manifest citation "
        "(`manifests/sg13g2-pa.json`) and tier grading remain deferred to final characterization."
    )
    w("")
    w("## Clean-checkout Python replay")
    w("")
    w(
        "Runs offline from a clean checkout using the repository's existing Python 3 + NumPy "
        "environment (no simulator or PDK install required):"
    )
    w("")
    w("```sh")
    w(
        "python3 -I sim/lib/ac_band_extrema.py --check   # verify committed table matches raw vectors"
    )
    w(
        "python3 -I sim/lib/ac_band_extrema.py           # print regenerated Markdown to stdout"
    )
    w("python3 -m pytest -q sim/lib/test_ac_band_extrema.py")
    w("```")
    w("")
    w("## Provenance and source inputs")
    w("")
    w(
        f"- Declared PVT matrix: `{evidence['matrix_path']}` "
        f"(**{evidence['declared_count']} declared cells**)"
    )
    w(
        f"- RF evaluation interval: **{band_str}** "
        f"(from `sim/lib/gen_dut_benches.py`: `BAND_LO_HZ`, `BAND_HI_HZ`; center "
        f"`{_fmt_mhz((evidence['band_lo_hz'] + evidence['band_hi_hz']) / 2)}`). "
        f"Complete coverage requires both edges, the center and at least {MIN_BAND_POINTS} "
        "distinct in-band samples under the ratified Band row."
    )
    w("")
    _render_bench_provenance(w, gain)
    _render_bench_provenance(w, stab)

    _render_bench_table(w, gain)
    _render_bench_table(w, stab)

    w("## Missing inputs, failed cells and coverage gaps")
    w("")
    gap_lines = []
    for bench in (gain, stab):
        if bench["report_missing"]:
            gap_lines.append(
                f"- `{bench['bench_name']}`: **missing report** (`{bench['report_path']}` — "
                f"{bench['report_error']}); all {bench['declared_count']} declared cells preserved "
                "as explicit gaps without numeric results."
            )
            continue
        for entry in bench["cells"]:
            if entry["status"] == "gap":
                gap_lines.append(
                    f"- `{bench['bench_name']}` {entry['cell_label']}: "
                    f"**{_gap_label(entry['gap_kind'])}** ({entry['gap_reason']}); "
                    "no numeric result emitted."
                )
        incomplete = [
            e
            for e in bench["cells"]
            if e["status"] == "usable"
            and e["coverage_status"] == "incomplete_in_band_coverage"
        ]
        if incomplete:
            gaps = _coverage_gaps(incomplete, bench)
            gap_lines.append(
                f"- `{bench['bench_name']}`: **{len(incomplete)}/{bench['declared_count']} cells "
                f"have incomplete in-band frequency coverage** ({gaps}; "
                "reported figures are sampled minima only)."
            )
        for row in bench["unresolved_corners"]:
            gap_lines.append(
                f"- `{bench['bench_name']}` **unresolved report corner** in {row}."
            )
        if bench["undeclared_corners"]:
            gap_lines.append(
                f"- `{bench['bench_name']}`: {len(bench['undeclared_corners'])} undeclared "
                f"corner(s) in report outside `{evidence['matrix_path']}`: "
                + ", ".join(f"`{c}`" for c in bench["undeclared_corners"])
            )
    if not gap_lines:
        w("- None.")
    else:
        for ln in gap_lines:
            w(ln)
    w("")

    w("## Remaining T1 item 8 evidence gaps")
    w("")
    w(
        f"This offline table covers only quiescent, ideal-passive in-band `S21` and sampled "
        f"in-band `mu` across the {evidence['declared_count']} declared PVT cells. The following "
        "gaps remain before characterization evidence can support a T1 item 8 citation in "
        "`manifests/sg13g2-pa.json`:"
    )
    w("")
    stab_notes = []
    if stab["report_missing"]:
        stab_notes.append("the stability report input is currently missing")
    else:
        stab_usable = [e for e in stab["cells"] if e["status"] == "usable"]
        stab_inc = [
            e
            for e in stab_usable
            if e["coverage_status"] == "incomplete_in_band_coverage"
        ]
        if stab_inc:
            counts = sorted({e["in_band_count"] for e in stab_inc})
            c_txt = "/".join(str(c) for c in counts)
            stab_notes.append(
                f"{len(stab_inc)}/{stab['declared_count']} cells have incomplete in-band "
                f"sampling ({c_txt} sample(s) inside {band_str}; {_coverage_gaps(stab_inc, stab)})"
            )
        if stab["provenance"].get("dirty") is True:
            stab_notes.append(
                f"the run was recorded from a dirty working tree (`{stab['provenance'].get('revision')}`)"
            )
        if stab["worst_cell"] is not None:
            missed_in = sum(1 for e in stab_usable if e["value"] <= sr.MU_MIN)
            full_w = stab.get("full_sweep_worst_cell")
            full_part = (
                f" and full-sweep `min mu = {full_w['full_sweep_value']:.4f}` at "
                f"`{_fmt_mhz(full_w['full_sweep_freq_hz'])}`"
                if full_w is not None
                else ""
            )
            stab_notes.append(
                f"{missed_in}/{len(stab_usable)} usable cells miss `mu > {sr.MU_MIN:g}` in-band "
                f"(worst usable in-band `min mu = {stab['worst_cell']['value']:.4f}`{full_part}; "
                "tracked by #172)"
            )
    stab_detail = (
        f" In the current archive: {'; '.join(stab_notes)}." if stab_notes else ""
    )
    w(
        "1. **Small-signal stability in-band sampling and bias extremes:** The RATIFIED "
        "`Stability, small-signal` row (`spec/target-spec.md`) requires `mu > 1` across "
        "10 MHz-30 GHz at every PVT cell, both at the quiescent point **and at the bias extremes "
        "the cell produces**. The archived `ac-stability` sweep evaluates only the quiescent "
        f"mirror bias point (not bias extremes).{stab_detail}"
    )
    w(
        "2. **RATIFIED spec rows outside this AC table:** "
        "`Saturated output power (Psat)` (> +15 dBm target / > +10 dBm fallback), "
        "`Output P1dB` (> +12 dBm target / > +7 dBm fallback), "
        "`Peak PAE` (> 25 % target / > 15 % fallback), "
        "`Input match (S11)` (< -10 dB target / < -8 dB fallback, small-signal and large-signal at "
        "Psat; small-signal S11 currently misses fallback in all 27 cells, #172), "
        "`Output port / match` (50 ohm on-chip target vs stated off-chip fallback), "
        "`Device stress (breakdown / window)` (per-device peak `V_CE`/`V_CB` against BVCEO/BVCBO "
        "minima and the VBIC validity window; matched Psat cells currently flag breakdown and "
        "window violations), and `Signoff` (DRC + LVS clean + post-layout PEX re-verification of "
        "every ratified row)."
    )
    w(
        "3. **DRAFT spec rows and provisional conditions:** `Supply` remains DRAFT (0.8 V nominal "
        "is PROPOSED DR 0003), so all matrix results are provisional. Also DRAFT/outside "
        "this table: `PAE at back-off`, `Inductor / passive models` (DR 0001 D-1 deferred; current "
        "benches use ideal passives), `Stability, large-signal`, `Device flavour and stacking`, "
        "`Thermal`, `Electromigration`, `Harmonics (2nd, 3rd)`, and `Area`."
    )
    w(
        "4. **Statistical / Monte Carlo characterization (T1 item 6):** Analog statistical rows "
        "(DR 0005 PROPOSED) and `klt yield` evidence are outside this deterministic corner table."
    )
    w(
        "5. **Manifest citation and tier decision deferred:** `manifests/sg13g2-pa.json` and "
        "`manifests/sg13g2-pa.signoff.json` are intentionally left untouched until final "
        "characterization closes the gaps above."
    )
    w("")
    return "\n".join(out)


def _parse_args(argv):
    parser = argparse.ArgumentParser(
        description="Generate or verify the offline AC in-band extrema table over sim/pvt-matrix.json."
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--check",
        action="store_true",
        help="Verify that --out matches freshly generated output (exit 0 on match, 1 on drift).",
    )
    mode.add_argument(
        "--write",
        action="store_true",
        help="Write freshly generated output to --out.",
    )
    parser.add_argument(
        "--repo-root", default=str(REPO), help="Repository checkout root."
    )
    parser.add_argument("--matrix", default=None, help="Path to PVT matrix JSON.")
    parser.add_argument(
        "--gain-report", default=None, help="Path to ac_gain.report.json."
    )
    parser.add_argument(
        "--stability-report", default=None, help="Path to ac_stability.report.json."
    )
    parser.add_argument(
        "--gain-record", default=None, help="Path to companion ac-gain record .md."
    )
    parser.add_argument(
        "--stability-record",
        default=None,
        help="Path to companion ac-stability record .md.",
    )
    parser.add_argument(
        "--gain-pdk",
        default=None,
        help="Path to companion ac-gain .pdk-provenance.json.",
    )
    parser.add_argument(
        "--stability-pdk",
        default=None,
        help="Path to companion ac-stability .pdk-provenance.json.",
    )
    parser.add_argument(
        "--out",
        default=None,
        help=f"Output Markdown path for --write/--check (default: <repo-root>/{DEFAULT_OUT_REL}).",
    )
    return parser.parse_args(argv)


def main(argv=None):
    args = _parse_args(argv)
    repo_root = Path(args.repo_root)
    out_path = Path(args.out) if args.out is not None else repo_root / DEFAULT_OUT_REL

    evidence = build_evidence(
        repo_root=repo_root,
        matrix_path=args.matrix,
        gain_report=args.gain_report,
        stability_report=args.stability_report,
        gain_record=args.gain_record,
        stability_record=args.stability_record,
        gain_pdk=args.gain_pdk,
        stability_pdk=args.stability_pdk,
    )
    rendered = render_markdown(evidence)

    if args.check:
        if not out_path.is_file():
            print(
                f"ac_band_extrema: missing committed table: {out_path}", file=sys.stderr
            )
            return 1
        committed = out_path.read_text(encoding="utf-8")
        if committed != rendered:
            print(
                f"ac_band_extrema: {out_path} is stale; regenerate with "
                "`python3 -I sim/lib/ac_band_extrema.py --write`.",
                file=sys.stderr,
            )
            return 1
        print(f"ac_band_extrema: {out_path} matches archived vectors.")
        return 0

    if args.write:
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(rendered, encoding="utf-8")
        return 0

    sys.stdout.write(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
