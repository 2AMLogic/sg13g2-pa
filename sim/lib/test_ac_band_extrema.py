import hashlib
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = Path(HERE).resolve().parents[1]
sys.path.insert(0, HERE)
import ac_band_extrema as abe
import complex_vectors as cv
import gen_dut_benches as gdb
import pvt_cells as pc
import sparams as sp


def _write_sidecar(path, freqs_hz, s11_vals, s21_vals, s12_vals=None, s22_vals=None):
    path.parent.mkdir(parents=True, exist_ok=True)
    n = len(freqs_hz)
    if s12_vals is None:
        s12_vals = [0.0] * n
    if s22_vals is None:
        s22_vals = list(s11_vals)
    data = {
        "v(s1)": {"real": [1.0] * n, "imag": [0.0] * n},
        "v(s2)": {"real": [1.0] * n, "imag": [0.0] * n},
        "v(in1)": {
            "real": [float(np.real((1 + v) / 2)) for v in s11_vals],
            "imag": [float(np.imag((1 + v) / 2)) for v in s11_vals],
        },
        "v(out1)": {
            "real": [float(np.real(v / 2)) for v in s21_vals],
            "imag": [float(np.imag(v / 2)) for v in s21_vals],
        },
        "v(in2)": {
            "real": [float(np.real(v / 2)) for v in s12_vals],
            "imag": [float(np.imag(v / 2)) for v in s12_vals],
        },
        "v(out2)": {
            "real": [float(np.real((1 + v) / 2)) for v in s22_vals],
            "imag": [float(np.imag((1 + v) / 2)) for v in s22_vals],
        },
    }
    path.write_text(
        json.dumps(
            {
                "frequency_hz": list(freqs_hz),
                "points": n,
                "vectors": list(data),
                "data": data,
            }
        ),
        encoding="utf-8",
    )
    return path


def _write_matrix(path, processes=("hbt_typ",), temps=(27.0,), vccs=(0.8,)):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(
            {
                "process": list(processes),
                "supply_v": {"vcc": list(vccs)},
                "temperature_c": list(temps),
            }
        ),
        encoding="utf-8",
    )
    return path


def _make_synthetic_bench(
    tmp_path,
    bench_dir_name,
    stem,
    run_id,
    corners_spec,
    *,
    dirty=False,
    revision="abc12345",
):
    bench_dir = tmp_path / "sim" / bench_dir_name
    run_dir = bench_dir / "corners" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    rec_dir = bench_dir / "records"
    rec_dir.mkdir(parents=True, exist_ok=True)

    deck_path = bench_dir / f"{stem}.spice"
    deck_text = (
        "* DUT: design/netlist/sg13g2-pa.spice, sha256 deadbeef, inlined verbatim below.\n"
        ".subckt sg13g2-pa RFIN RFOUT VCC GND\n"
        ".ends\n"
    )
    deck_path.write_text(deck_text, encoding="utf-8")
    deck_sha = hashlib.sha256(deck_text.encode("utf-8")).hexdigest()

    corners = []
    for idx, spec in enumerate(corners_spec):
        proc = spec["process"]
        temp = spec["temperature_c"]
        vcc = spec["vcc"]
        status = spec.get("status", "pass")
        cid = gdb.klt_corner_id(proc, {"vcc": vcc}, temp)
        artifacts = {}
        if spec.get("write_vector", status == "pass"):
            side_path = (
                run_dir / stem / "klt-sim-testjob" / f"c{idx}" / "complex_vectors.json"
            )
            _write_sidecar(
                side_path,
                spec["freqs_hz"],
                spec["s11"],
                spec["s21"],
                spec.get("s12"),
                spec.get("s22"),
            )
            artifacts["complex_vectors"] = str(side_path)
        elif "missing_vector_path" in spec:
            side_path = (
                run_dir / stem / "klt-sim-testjob" / f"c{idx}" / "complex_vectors.json"
            )
            artifacts["complex_vectors"] = str(side_path)
        corners.append(
            {
                "corner_id": cid,
                "process": proc,
                "temperature_c": temp,
                "supply_v": {"vcc": vcc},
                "status": status,
                "artifacts": artifacts,
            }
        )

    report = {
        "schema_version": 3,
        "netlist": {"path": f"sim/{bench_dir_name}/{stem}.spice", "scope": "repo"},
        "status": "pass" if all(c["status"] == "pass" for c in corners) else "fail",
        "corner_count": len(corners),
        "environment": {
            "engine": "ngspice",
            "engine_version": "47",
            "netlist_sha256": deck_sha,
            "netlist_identity": "sha256:test-identity",
            "corner_section_libs": [
                {"name": "cornerHBT.lib", "scope": "external", "sha256": "1111aaaa"}
            ],
        },
        "provenance": {
            "klt_version": "0.9.0",
            "pdk": {"name": "ihp-sg13g2", "version": "fetched:0.3.0"},
        },
        "corners": corners,
    }
    report_path = run_dir / f"{stem}.report.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")

    dirty_suffix = " (**working tree dirty** when run)" if dirty else ""
    record_path = rec_dir / f"{run_id}.md"
    record_path.write_text(
        f"# {bench_dir_name} record {run_id}\n\n"
        f"- {'Commit'}: `{revision}`{dirty_suffix}\n",
        encoding="utf-8",
    )
    pdk_path = rec_dir / f"{run_id}.pdk-provenance.json"
    pdk_path.write_text(
        json.dumps(
            {
                "pinned_release_tag": "v0.3.0",
                "pinned_variant": "ihp-sg13g2",
                "verified": True,
                "installed_release_raw": "0.3.0",
                "model_inputs": [
                    {"path": "/opt/pdk/cornerHBT.lib", "sha256": "1111aaaa"},
                    {"path": "/opt/pdk/sg13g2_hbt_mod.lib", "sha256": "2222bbbb"},
                ],
            }
        ),
        encoding="utf-8",
    )
    return report_path, record_path, pdk_path


def test_archived_extrema_match_raw_vectors_for_all_27_cells():
    evidence = abe.build_evidence(repo_root=REPO)
    matrix = json.loads((REPO / gdb.PVT_MATRIX_REL).read_text(encoding="utf-8"))
    expected_count = (
        len(matrix["process"])
        * len(matrix["temperature_c"])
        * len(matrix["supply_v"]["vcc"])
    )
    assert expected_count == 27

    gain_report = REPO / abe.DEFAULT_GAIN_REPORT_REL
    stab_report = REPO / abe.DEFAULT_STABILITY_REPORT_REL

    for kind, report_path in (("gain", gain_report), ("stability", stab_report)):
        bench = evidence["benches"][kind]
        assert not bench["report_missing"]
        assert bench["declared_count"] == 27
        assert bench["usable_count"] == 27
        assert bench["gap_count"] == 0
        assert bench["provenance"]["revision"] == "1e34f506"
        assert bench["provenance"]["dirty"] is (kind == "stability")
        assert bench["provenance"]["bench_netlist_verified"] is True
        assert (
            bench["provenance"]["dut_netlist_path"] == "design/netlist/sg13g2-pa.spice"
        )
        assert bench["provenance"]["dut_subckt"] == "sg13g2-pa"
        assert bench["provenance"]["pdk_release"] == "v0.3.0"
        assert bench["provenance"]["pdk_variant"] == "ihp-sg13g2"

        raw_report = json.loads(report_path.read_text(encoding="utf-8"))
        by_key = {
            (
                c["process"],
                float(c["temperature_c"]),
                float((c.get("supply_v") or {})["vcc"]),
            ): c
            for c in raw_report["corners"]
        }
        for entry in bench["cells"]:
            assert entry["status"] == "usable"
            cell = entry["cell"]
            raw_corner = by_key[(cell["process"], cell["temperature_c"], cell["vcc"])]
            freq, data = cv.load_complex_vectors(
                raw_corner["artifacts"]["complex_vectors"], report_path
            )
            s = sp.s_from_nodes(data)
            in_band = (freq >= gdb.BAND_LO_HZ - 1.0) & (freq <= gdb.BAND_HI_HZ + 1.0)
            ib_freq = freq[in_band]
            if kind == "gain":
                vals = sp.db20(s["s21"])[in_band]
                assert entry["in_band_count"] == 11
                assert entry["has_lo_edge"] is True
                assert entry["has_hi_edge"] is True
                assert entry["missing_edges_hz"] == []
                assert entry["coverage_status"] == "complete"
                assert entry["has_center"] is True
            else:
                vals = sp.stability(s)["mu"][in_band]
                assert entry["in_band_count"] == 1
                assert entry["has_lo_edge"] is False
                assert entry["has_hi_edge"] is False
                assert entry["missing_edges_hz"] == [gdb.BAND_LO_HZ, gdb.BAND_HI_HZ]
                assert entry["has_center"] is False
                assert entry["sweep_brackets_band"] is True
                assert entry["coverage_status"] == "incomplete_in_band_coverage"
                assert entry["provisional_rung"] == "missed"
            idx = int(np.argmin(vals))
            assert math.isclose(
                entry["value"], float(vals[idx]), rel_tol=1e-12, abs_tol=1e-12
            )
            assert math.isclose(
                entry["freq_hz"], float(ib_freq[idx]), rel_tol=1e-12, abs_tol=1e-6
            )
            assert entry["vector_path"].startswith(
                f"sim/{bench['bench_name']}/corners/"
            )
            assert (REPO / entry["vector_path"]).is_file()

    assert evidence["benches"]["gain"]["worst_cell"]["cell"] == {
        "process": "hbt_wcs",
        "temperature_c": 125.0,
        "vcc": 0.72,
    }
    assert math.isclose(
        evidence["benches"]["gain"]["worst_cell"]["freq_hz"], 2483.5e6, abs_tol=1.0
    )
    assert evidence["benches"]["stability"]["worst_cell"]["cell"] == {
        "process": "hbt_bcs",
        "temperature_c": -40.0,
        "vcc": 0.88,
    }
    assert math.isclose(
        evidence["benches"]["stability"]["worst_cell"]["freq_hz"],
        2464773681.75387,
        abs_tol=1.0,
    )


def test_committed_markdown_matches_fresh_replay_and_includes_required_sections():
    committed = REPO / abe.DEFAULT_OUT_REL
    assert committed.is_file()
    rc = abe.main(["--check"])
    assert rc == 0

    text = committed.read_text(encoding="utf-8")
    assert "sim/ac-stability/records/20261124-112453-1e34f506.md" in text
    assert "working tree dirty" in text
    assert "sampled minimum; incomplete in-band coverage" in text
    assert "bias extremes" in text
    assert "Supply" in text and "DRAFT" in text
    assert "provisional" in text.lower()
    assert "python3 -I sim/lib/ac_band_extrema.py --check" in text
    assert "manifests/sg13g2-pa.json" in text


def test_interior_minimum_is_detected_for_both_gain_and_stability(tmp_path):
    matrix_path = _write_matrix(tmp_path / "sim" / "pvt-matrix.json")
    freqs = np.linspace(gdb.BAND_LO_HZ, gdb.BAND_HI_HZ, 11).tolist()

    gain_s21 = [10 ** (18 / 20)] * len(freqs)
    gain_s21[5] = 10 ** (14.5 / 20)
    gain_s11 = [0.2] * len(freqs)
    gain_rep, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-gain",
        "ac_gain",
        "20261213-000000-11111111",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": freqs,
                "s11": gain_s11,
                "s21": gain_s21,
            }
        ],
        revision="11111111",
    )

    stab_s11 = [0.3] * len(freqs)
    stab_s11[5] = 0.8
    stab_s22 = list(stab_s11)
    stab_s12 = [0.05] * len(freqs)
    stab_s21 = [2.0] * len(freqs)
    stab_rep, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-stability",
        "ac_stability",
        "20261213-000001-11111111",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": freqs,
                "s11": stab_s11,
                "s21": stab_s21,
                "s12": stab_s12,
                "s22": stab_s22,
            }
        ],
        revision="11111111",
    )

    ev = abe.build_evidence(
        repo_root=tmp_path,
        matrix_path=matrix_path,
        gain_report=gain_rep,
        stability_report=stab_rep,
    )
    gcell = ev["benches"]["gain"]["cells"][0]
    assert gcell["status"] == "usable"
    assert gcell["coverage_status"] == "complete"
    assert gcell["missing_edges_hz"] == []
    assert math.isclose(gcell["value"], 14.5, abs_tol=1e-9)
    assert math.isclose(gcell["freq_hz"], 2.44175e9, abs_tol=1.0)
    assert gcell["provisional_rung"] == pc.rung(False, True)

    scell = ev["benches"]["stability"]["cells"][0]
    assert scell["status"] == "usable"
    assert scell["coverage_status"] == "complete"
    assert math.isclose(scell["freq_hz"], 2.44175e9, abs_tol=1.0)
    md = abe.render_markdown(ev)
    assert "2441.75 MHz" in md
    assert "14.50 dB" in md


def test_unsampled_band_edges_and_zero_in_band_coverage_are_explicitly_labeled(
    tmp_path,
):
    matrix_path = _write_matrix(
        tmp_path / "sim" / "pvt-matrix.json", processes=("hbt_typ", "hbt_bcs")
    )

    gain_rep, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-gain",
        "ac_gain",
        "20261213-000000-22222222",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": [2.42e9, 2.44175e9, 2.4835e9],
                "s11": [0.2, 0.2, 0.2],
                "s21": [6.0, 5.5, 6.2],
            },
            {
                "process": "hbt_bcs",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": [1.0e9, 2.0e9, 3.0e9],
                "s11": [0.2, 0.2, 0.2],
                "s21": [6.0, 5.5, 6.2],
            },
        ],
        revision="22222222",
    )

    stab_rep, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-stability",
        "ac_stability",
        "20261213-000001-22222222",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": [1.0e7, 2.35e9, 2.45e9, 2.6e9, 3.0e10],
                "s11": [0.5] * 5,
                "s21": [2.0] * 5,
                "s12": [0.05] * 5,
                "s22": [0.5] * 5,
            },
            {
                "process": "hbt_bcs",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": [2.4e9, 2.44175e9],
                "s11": [0.5, 0.5],
                "s21": [2.0, 2.0],
                "s12": [0.05, 0.05],
                "s22": [0.5, 0.5],
            },
        ],
        revision="22222222",
    )

    ev = abe.build_evidence(
        repo_root=tmp_path,
        matrix_path=matrix_path,
        gain_report=gain_rep,
        stability_report=stab_rep,
    )
    g_typ, g_bcs = ev["benches"]["gain"]["cells"]
    assert g_typ["status"] == "usable"
    assert g_typ["coverage_status"] == "incomplete_in_band_coverage"
    assert g_typ["missing_edges_hz"] == [gdb.BAND_LO_HZ]
    assert g_bcs["status"] == "gap"
    assert g_bcs["gap_kind"] == "no_in_band_samples"
    assert g_bcs["value"] is None
    assert g_bcs["freq_hz"] is None

    s_typ, s_bcs = ev["benches"]["stability"]["cells"]
    assert s_typ["status"] == "usable"
    assert s_typ["coverage_status"] == "incomplete_in_band_coverage"
    assert s_typ["missing_edges_hz"] == [gdb.BAND_LO_HZ, gdb.BAND_HI_HZ]
    assert s_typ["sweep_brackets_band"] is True
    assert s_bcs["status"] == "usable"
    assert s_bcs["missing_edges_hz"] == [gdb.BAND_HI_HZ]

    md = abe.render_markdown(ev)
    assert "sampled minimum; incomplete in-band coverage" in md
    assert "2400 MHz" in md
    assert "2483.5 MHz" in md
    assert "no in-band samples" in md


def test_removed_and_failed_inputs_are_preserved_as_explicit_gaps_without_numbers(
    tmp_path,
):
    matrix_path = _write_matrix(
        tmp_path / "sim" / "pvt-matrix.json",
        processes=("hbt_typ", "hbt_bcs", "hbt_wcs"),
        temps=(27.0,),
        vccs=(0.8,),
    )
    freqs = [2.4e9, 2.44175e9, 2.4835e9]
    gain_rep, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-gain",
        "ac_gain",
        "20261213-000000-33333333",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "status": "pass",
                "freqs_hz": freqs,
                "s11": [0.2] * 3,
                "s21": [6.0, 5.0, 5.5],
            },
            {
                "process": "hbt_bcs",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "status": "error",
                "write_vector": False,
            },
        ],
        revision="33333333",
    )

    stab_rep, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-stability",
        "ac_stability",
        "20261213-000001-33333333",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "status": "pass",
                "freqs_hz": freqs,
                "s11": [0.4] * 3,
                "s21": [2.0] * 3,
            }
        ],
        revision="33333333",
    )
    # Remove the stability report entirely to test removed-input handling.
    stab_rep.unlink()

    # Also unlink one vector in a separate gain check to test unavailable vector handling.
    ev = abe.build_evidence(
        repo_root=tmp_path,
        matrix_path=matrix_path,
        gain_report=gain_rep,
        stability_report=stab_rep,
    )
    gain_cells = {c["cell"]["process"]: c for c in ev["benches"]["gain"]["cells"]}
    assert gain_cells["hbt_typ"]["status"] == "usable"
    assert gain_cells["hbt_bcs"]["status"] == "gap"
    assert gain_cells["hbt_bcs"]["gap_kind"] == "failed_cell"
    assert gain_cells["hbt_bcs"]["value"] is None
    assert gain_cells["hbt_bcs"]["freq_hz"] is None
    assert gain_cells["hbt_wcs"]["status"] == "gap"
    assert gain_cells["hbt_wcs"]["gap_kind"] == "absent_cell"
    assert gain_cells["hbt_wcs"]["value"] is None

    stab = ev["benches"]["stability"]
    assert stab["report_missing"] is True
    assert stab["usable_count"] == 0
    assert stab["gap_count"] == 3
    for c in stab["cells"]:
        assert c["status"] == "gap"
        assert c["gap_kind"] == "missing_report"
        assert c["value"] is None
        assert c["freq_hz"] is None

    # Remove the vector file for hbt_typ in gain and verify it becomes unavailable_vector.
    vec_file = tmp_path / gain_cells["hbt_typ"]["vector_path"]
    vec_file.unlink()
    ev2 = abe.build_evidence(
        repo_root=tmp_path,
        matrix_path=matrix_path,
        gain_report=gain_rep,
        stability_report=stab_rep,
    )
    g_typ2 = ev2["benches"]["gain"]["cells"][0]
    assert g_typ2["status"] == "gap"
    assert g_typ2["gap_kind"] == "unavailable_vector"
    assert g_typ2["value"] is None
    assert g_typ2["freq_hz"] is None

    md = abe.render_markdown(ev2)
    assert "missing report" in md.lower()
    assert "failed cell" in md.lower()
    assert "absent cell" in md.lower()
    assert "unavailable vector" in md.lower()
    for line in md.splitlines():
        if "| GAP (" in line:
            cols = [c.strip() for c in line.strip("|").split("|")]
            assert cols[1] == "—"
            assert cols[2] == "—"
            assert cols[3] == "—"


def test_substituted_input_changes_output_and_fails_check_against_original(tmp_path):
    matrix_path = _write_matrix(tmp_path / "sim" / "pvt-matrix.json")
    freqs = [2.4e9, 2.44175e9, 2.4835e9]
    gain_a, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-gain",
        "ac_gain",
        "20261213-000000-aaaaaaaa",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": freqs,
                "s11": [0.2] * 3,
                "s21": [10 ** (16.0 / 20)] * 3,
            }
        ],
        revision="aaaaaaaa",
    )
    gain_b, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-gain",
        "ac_gain",
        "20261213-000002-bbbbbbbb",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": freqs,
                "s11": [0.2] * 3,
                "s21": [10 ** (12.0 / 20), 10 ** (11.25 / 20), 10 ** (12.5 / 20)],
            }
        ],
        revision="bbbbbbbb",
    )
    stab_a, _, _ = _make_synthetic_bench(
        tmp_path,
        "ac-stability",
        "ac_stability",
        "20261213-000001-aaaaaaaa",
        [
            {
                "process": "hbt_typ",
                "temperature_c": 27.0,
                "vcc": 0.8,
                "freqs_hz": freqs,
                "s11": [0.5] * 3,
                "s21": [2.0] * 3,
            }
        ],
        revision="aaaaaaaa",
    )

    out_path = tmp_path / "ac-band-extrema.md"
    assert (
        abe.main(
            [
                "--repo-root",
                str(tmp_path),
                "--matrix",
                str(matrix_path),
                "--gain-report",
                str(gain_a),
                "--stability-report",
                str(stab_a),
                "--out",
                str(out_path),
                "--write",
            ]
        )
        == 0
    )
    assert "16.00 dB" in out_path.read_text(encoding="utf-8")

    # Substituting gain_b fails --check against the table generated from gain_a.
    assert (
        abe.main(
            [
                "--repo-root",
                str(tmp_path),
                "--matrix",
                str(matrix_path),
                "--gain-report",
                str(gain_b),
                "--stability-report",
                str(stab_a),
                "--out",
                str(out_path),
                "--check",
            ]
        )
        == 1
    )

    # Regenerating with gain_b reflects the substituted minimum and revision.
    ev_b = abe.build_evidence(
        repo_root=tmp_path,
        matrix_path=matrix_path,
        gain_report=gain_b,
        stability_report=stab_a,
    )
    md_b = abe.render_markdown(ev_b)
    assert "11.25 dB" in md_b
    assert "bbbbbbbb" in md_b


@pytest.fixture(params=["gain", "stability"])
def two_corner_sweep(tmp_path, request):
    kind = request.param
    freqs = np.linspace(gdb.BAND_LO_HZ, gdb.BAND_HI_HZ, 11).tolist()
    corners = [
        {
            "process": "hbt_typ",
            "temperature_c": temp,
            "vcc": vcc,
            "freqs_hz": freqs,
            "s11": [0.2] * len(freqs),
            "s21": [s21] * len(freqs),
        }
        for temp, vcc, s21 in [(-40, 0.72, 10.0), (27, 0.8, 8.0)]
    ]
    report, _, _ = _make_synthetic_bench(
        tmp_path, f"ac-{kind}", f"ac_{kind}", "20261213-000000-11111111", corners
    )
    cells = [
        {key: corner[key] for key in ("process", "temperature_c", "vcc")}
        for corner in corners
    ]
    return kind, report, cells


def test_historical_deck_is_verified_by_content_after_the_active_deck_changes(tmp_path, two_corner_sweep):
    kind, report, _ = two_corner_sweep
    doc = json.loads(report.read_text())
    active = tmp_path / doc["netlist"]["path"]
    digest = doc["environment"]["netlist_sha256"]
    archived = active.parent / "decks" / f"{digest}.spice"
    archived.parent.mkdir()
    active.rename(archived)
    active.write_text("* regenerated deck\n")
    matrix = _write_matrix(tmp_path / "sim" / "pvt-matrix.json")
    inputs = {"repo_root": tmp_path, "matrix_path": matrix, f"{kind}_report": report}
    prov = abe.build_evidence(**inputs)["benches"][kind]["provenance"]
    assert prov["bench_netlist_verified"] and prov["verified_path"] == str(archived.relative_to(tmp_path))
    archived.write_text("* mismatched bytes\n")
    assert not abe.build_evidence(**inputs)["benches"][kind]["provenance"]["bench_netlist_verified"]


@pytest.mark.parametrize("archived_hash", ["missing", "mismatched"])
def test_substituted_checkout_deck_cannot_identify_the_measured_dut(
    tmp_path, two_corner_sweep, archived_hash
):
    kind, report, _ = two_corner_sweep
    matrix = _write_matrix(tmp_path / "sim" / "pvt-matrix.json")
    inputs = {"repo_root": tmp_path, "matrix_path": matrix, f"{kind}_report": report}
    original = abe.build_evidence(**inputs)["benches"][kind]
    assert original["provenance"]["bench_netlist_verified"]
    assert original["usable_count"] == 1

    doc = json.loads(report.read_text())
    if archived_hash == "missing":
        del doc["environment"]["netlist_sha256"]
        report.write_text(json.dumps(doc))
    (tmp_path / doc["netlist"]["path"]).write_text(
        "* DUT: design/unrelated.spice, sha256 badcafe\n.subckt unrelated in out\n.ends\n"
    )

    evidence = abe.build_evidence(**inputs)
    bench = evidence["benches"][kind]
    assert bench["cells"] == original["cells"]
    prov = bench["provenance"]
    assert prov["bench_netlist_verified"] is False
    assert prov["dut_netlist_path"] is None
    assert prov["dut_netlist_sha256"] is None
    assert prov["dut_subckt"] is None
    markdown = abe.render_markdown(evidence)
    assert "unrelated" not in markdown
    provenance_line = next(
        line for line in markdown.splitlines() if doc["netlist"]["path"] in line
    )
    assert "DUT unverified" in provenance_line
    measured_row = next(
        line
        for line in markdown.splitlines()
        if bench["cells"][0]["vector_path"] in line
    )
    assert "DUT unverified" in measured_row


@pytest.mark.parametrize("mutation", ["missing", "conflicting_id", "duplicate"])
def test_ambiguous_report_rows_leave_nominal_evidence_intact(
    two_corner_sweep, mutation
):
    kind, report, cells = two_corner_sweep
    baseline = abe.analyze_bench(kind, cells, report)
    doc = json.loads(report.read_text())
    affected = doc["corners"][0]
    if mutation == "missing":
        del affected["temperature_c"]
        del affected["supply_v"]
    elif mutation == "conflicting_id":
        affected["temperature_c"] = 27
        affected["supply_v"] = {"vcc": 0.8}
    else:
        doc["corners"].append(dict(affected))
    report.write_text(json.dumps(doc))

    matrix_path = _write_matrix(
        report.parent / "pvt-matrix.json", temps=(-40, 27), vccs=(0.72, 0.8)
    )
    evidence = abe.build_evidence(matrix_path=matrix_path, **{f"{kind}_report": report})
    bench = evidence["benches"][kind]
    # The crossed matrix includes two more cells absent from this report.
    gap, _, _, nominal = bench["cells"]
    assert nominal == baseline["cells"][1]
    assert gap["status"] == "gap" and gap["value"] is None
    if mutation == "duplicate":
        assert gap["gap_kind"] == "conflicting_cell"
        assert affected["corner_id"] in gap["gap_reason"]
    else:
        assert gap["gap_kind"] == "absent_cell"
        assert affected["corner_id"] in bench["unresolved_corners"][0]
        assert "**unresolved report corner**" in abe.render_markdown(evidence)


@pytest.mark.parametrize("damage", ["missing", "directory", "malformed", "read_error"])
def test_unavailable_report_preserves_every_declared_cell_as_a_gap(
    tmp_path, two_corner_sweep, monkeypatch, damage
):
    kind, report, _ = two_corner_sweep
    rel = report.relative_to(tmp_path)
    exc = None
    if damage == "malformed":
        report.write_text("{not json", encoding="utf-8")
        with pytest.raises(json.JSONDecodeError) as excinfo:
            json.loads("{not json")
        exc = excinfo.value
    elif damage == "read_error":
        exc = PermissionError(13, "Permission denied")
        read_text = Path.read_text

        def denied(self, *args, **kwargs):
            if self == report:
                raise exc
            return read_text(self, *args, **kwargs)

        monkeypatch.setattr(Path, "read_text", denied)
    else:
        report.unlink()
        if damage == "directory":
            report.mkdir()
    if exc is None:
        report_error = f"report file not found: {rel}"
        cell_reason = f"report file missing: {rel}"
    else:
        report_error = f"report unreadable: {exc}"
        cell_reason = f"report unreadable ({type(exc).__name__}): {exc}"

    matrix_path = _write_matrix(
        report.parent / "pvt-matrix.json", temps=(-40, 27), vccs=(0.72, 0.8)
    )
    evidence = abe.build_evidence(
        repo_root=tmp_path, matrix_path=matrix_path, **{f"{kind}_report": report}
    )
    bench = evidence["benches"][kind]
    assert bench["report_missing"] is True and bench["report_error"] == report_error
    assert bench["declared_count"] == bench["gap_count"] == 4
    assert bench["usable_count"] == 0
    assert [c["cell"] for c in bench["cells"]] == abe.load_pvt_matrix(matrix_path)
    assert [(c["status"], c["gap_kind"], c["gap_reason"]) for c in bench["cells"]] == [
        ("gap", "missing_report", cell_reason)
    ] * 4
    assert all(c["value"] is c["freq_hz"] is None for c in bench["cells"])
    assert bench["worst_cell"] is bench["full_sweep_worst_cell"] is None
    assert bench["undeclared_corners"] == bench["unresolved_corners"] == []
    assert bench["record_present"] is True and bench["pdk_present"] is True
    prov = bench["provenance"]
    assert prov["revision"] == "abc12345" and prov["dirty"] is False
    assert prov["pdk_release"] == "v0.3.0" and prov["pdk_verified"] is True
    assert prov["klt_version"] is prov["engine"] is prov["bench_netlist_path"] is None
    assert prov["bench_netlist_verified"] is False

    markdown = abe.render_markdown(evidence)
    assert f"(MISSING ({report_error}))" in markdown
    assert (
        f"**missing report** (`{rel}` — {report_error}); all 4 declared cells preserved"
        in markdown
    )
    assert markdown.count(f"GAP (missing report): {cell_reason}") == 4
    for line in markdown.splitlines():
        if "| GAP (" in line:
            cols = [c.strip() for c in line.strip("|").split("|")]
            assert cols[1:4] == ["—", "—", "—"]


@pytest.mark.parametrize(
    "mutation", ["short_axis", "null_sample", "broadcast", "zero_source", "nested_axis"]
)
def test_broken_vectors_are_isolated_to_their_cell(two_corner_sweep, mutation):
    kind, report, cells = two_corner_sweep
    corner = json.loads(report.read_text())["corners"][0]
    path = cv.sidecar_path(corner["artifacts"]["complex_vectors"], report)
    side = json.loads(path.read_text())
    if mutation == "short_axis":
        side["frequency_hz"].pop()
    elif mutation == "null_sample":
        side["data"]["v(out1)"]["real"][5] = None
    elif mutation == "broadcast":
        side["data"]["v(out1)"]["imag"] = [0]
    elif mutation == "zero_source":
        side["data"]["v(s1)"]["real"][5] = 0
    else:
        side["frequency_hz"] = [side["frequency_hz"]]
    path.write_text(json.dumps(side))

    bench = abe.analyze_bench(kind, cells, report)
    gap, valid = bench["cells"]
    assert gap["gap_kind"] == "unavailable_vector"
    assert gap["value"] is gap["freq_hz"] is gap["provisional_rung"] is None
    assert gap["full_sweep_value"] is gap["full_sweep_freq_hz"] is None
    assert gap["vector_path"].endswith("c0/complex_vectors.json")
    assert valid["status"] == "usable"
    assert bench["worst_cell"] == valid
    assert bench["full_sweep_worst_cell"] == valid


@pytest.mark.parametrize(
    "mutation", ["remove_center", "remove_other", "replace_center", "duplicate_sample"]
)
def test_complete_coverage_requires_center_and_11_distinct_points(
    two_corner_sweep, mutation
):
    kind, report, cells = two_corner_sweep
    corner = json.loads(report.read_text())["corners"][0]
    path = cv.sidecar_path(corner["artifacts"]["complex_vectors"], report)
    side = json.loads(path.read_text())
    if mutation == "replace_center":
        side["frequency_hz"][5] += 1000
    elif mutation == "duplicate_sample":
        side["frequency_hz"][1] = side["frequency_hz"][2]
    else:
        idx = 5 if mutation == "remove_center" else 1
        side["frequency_hz"].pop(idx)
        for node in side["data"].values():
            node["real"].pop(idx)
            node["imag"].pop(idx)
        side["points"] -= 1
    path.write_text(json.dumps(side))

    bench = abe.analyze_bench(kind, cells, report)
    sampled, complete = bench["cells"]
    assert sampled["status"] == "usable"
    assert sampled["has_lo_edge"] and sampled["has_hi_edge"]
    assert sampled["has_center"] is (mutation in ("remove_other", "duplicate_sample"))
    assert sampled["in_band_count"] == (11 if mutation == "replace_center" else 10)
    assert sampled["value"] == pytest.approx(
        20.0 if kind == "gain" else (1 - 0.2**2) / (0.2 - 0.2**3)
    )
    assert sampled["coverage_status"] == "incomplete_in_band_coverage"
    assert sampled["provisional_rung"] is None
    assert complete["coverage_status"] == "complete"
    assert complete["provisional_rung"] == "met"

    lines = []
    abe._render_bench_table(lines.append, bench)
    markdown = "\n".join(lines)
    assert ("missing center (2441.75 MHz)" in markdown) is (not sampled["has_center"])
    assert ("fewer than 11 distinct" in markdown) is (sampled["in_band_count"] < 11)


def test_cli_runs_isolated_with_python_dash_I():
    proc = subprocess.run(
        [
            sys.executable,
            "-I",
            str(REPO / "sim" / "lib" / "ac_band_extrema.py"),
            "--check",
        ],
        cwd=str(REPO),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr
