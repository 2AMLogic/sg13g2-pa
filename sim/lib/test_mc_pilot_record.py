"""`mc_pilot_record.py` reduces the runs it is given, not the runs it wishes for.

The pilot record's whole point (issue #174) is separating two mechanisms:

* **per-instance mismatch** -- the 14 identically biased output devices differ
  *within* one draw (`hbt_typ_mismatch`), and the same-draw pair difference
  `ic1-ic2` moves across draws;
* **common process movement** -- every device moves together across draws
  (`hbt_typ_stat`), the within-draw spread is exactly zero, and the mirror
  reference moves too (so a reference-to-output difference alone proves
  nothing about independent draws).

The tests feed synthetic reports where every candidate quantity has a
DIFFERENT value, so a reducer that averaged the array before differencing
(warning in the issue: "the nominal stress reducer divides array current by
14, which would erase the mismatch being measured"), that read the wrong
device's vector, or that swapped the two sections' roles produces a different
number rather than the same one. No simulator or PDK is needed.
"""
import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from script_loader import load_script  # noqa: E402

mpr = load_script("mc_pilot_record", "sim/mc-pilot/mc_pilot_record.py")


def _dc_report(section, per_draw_offsets, pair_delta):
    """A synthetic op report with as many output devices as each offset list
    has, each draw moving each device by its own offset (mismatch) or by one
    shared offset (process); `pair_delta` is an extra systematic difference
    between ic1 and ic2 so a swapped or averaged reduction is detectable."""
    corners = []
    for k, offs in enumerate(per_draw_offsets):
        vals = {}
        for i, offset in enumerate(offs, start=1):
            vals[f"ic{i}"] = 1.0e-3 + offset + (pair_delta if i == 1 else 0.0)
        vals["ic_total"] = sum(v for key, v in vals.items() if key.startswith("ic"))
        vals["ic_diff_12"] = vals["ic1"] - vals["ic2"]
        vals["ic_ref"] = 0.5e-3 + 0.01e-3 * k
        vals["icc_vcc"] = -(vals["ic_total"] + vals["ic_ref"])
        corners.append({
            "corner_id": f"{section}/novdd/27C/mc{k}",
            "status": "pass",
            "measurements": [{"name": n, "value": v, "unit": "A", "status": "pass"}
                             for n, v in vals.items()],
        })
    return {
        "status": "pass",
        "environment": {
            "backend": "batch",
            "engine_version": "ngspice-47 (synthetic)",
            "models_lib_sha256_scope": "client",
            "monte_carlo": {"n": len(per_draw_offsets), "seed": 174, "vary": "mismatch",
                            "family_mismatch": [{"family": "bipolar", "active": None,
                                                 "note": "synthetic"}]},
        },
        "corners": corners,
    }


def _ac_report(root, section, s21_by_draw, s11_by_draw):
    """A synthetic AC report: the complex_vectors sidecar has the six port
    vectors of the two-copy deck; S21/S11 magnitudes encode the per-draw dB
    values being fed (a flat S21 of s21 dB across the 11 points, and an S11
    whose |S11| equals the target dB)."""
    corners = []
    for k, (s21, s11) in enumerate(zip(s21_by_draw, s11_by_draw)):
        # The reducer reads S21 = 2 v(out1)/v(s1) and S11 = 2 v(in1)/v(s1) - 1
        # with v(s1) = 1, so v(out1) = S21/2 and v(in1) = (S11 + 1)/2; a flat
        # magnitude per draw makes the per-draw min/worst trivially that draw's
        # target dB value.
        side = root / "job" / f"mc{k}" / "complex_vectors.json"
        side.parent.mkdir(parents=True)
        mag21 = 10 ** (s21 / 20.0)
        mag11 = 10 ** (s11 / 20.0)
        with open(side, "w") as fh:
            json.dump({"frequency_hz": [1.0] * 11,
                       "data": {
                           "v(s1)": {"real": [1.0] * 11, "imag": [0.0] * 11},
                           "v(in1)": {"real": [(mag11 + 1) / 2] * 11, "imag": [0.0] * 11},
                           "v(out1)": {"real": [mag21 / 2] * 11, "imag": [0.0] * 11},
                           "v(in2)": {"real": [0.0] * 11, "imag": [0.0] * 11},
                           "v(out2)": {"real": [0.0] * 11, "imag": [0.0] * 11},
                           "v(s2)": {"real": [1.0] * 11, "imag": [0.0] * 11},
                       }}, fh)
        corners.append({"corner_id": f"{section}/novdd/27C/mc{k}", "status": "pass",
                        "artifacts": {"complex_vectors": str(side)}})
    return {"status": "pass",
            "environment": {"backend": "batch", "monte_carlo": {"n": len(corners)},
                            "remote": {"fleet": [{"runner_klt_version": "0.9.3"}]}},
            "corners": corners}


def _write(path, doc):
    with open(path, "w") as fh:
        json.dump(doc, fh)
    return str(path)


def test_dc_draws_keeps_one_draws_devices_apart():
    # mismatch: device 1 sits 1e-4 above device 2 in EVERY draw; an averaging
    # reducer would report ic_diff_12 == 0.
    draws_offs = [[0.0] * 14 for _ in range(3)]
    for offs in draws_offs:
        offs[1] = -1.0e-4
    rep = _dc_report("hbt_typ_mismatch", draws_offs, pair_delta=2.0e-4)
    draws = mpr.dc_draws(rep)
    assert len(draws) == 3
    for d in draws:
        assert abs(d["ic_diff_12"] - 3.0e-4) < 1e-12  # pair_delta, not 0
        spread = max(d[f"ic{i}"] for i in range(1, 15)) - min(d[f"ic{i}"] for i in range(1, 15))
        assert abs(spread - 3.0e-4) < 1e-12


def test_stats_reports_sample_stddev_and_range():
    st = mpr.stats([1.0, 2.0, 3.0])
    assert st["n"] == 3
    assert abs(st["mean"] - 2.0) < 1e-12
    assert abs(st["stddev_sample"] - 1.0) < 1e-12  # sample sigma, ddof=1
    assert st["min"] == 1.0 and st["max"] == 3.0
    assert mpr.stats([]) is None


def test_ac_draws_reads_forward_copy_s21_s11_after_relocation(tmp_path):
    original = tmp_path / "submit-host"
    rep = _ac_report(original / "mc_ac_mismatch", "hbt_typ_mismatch", [17., 16.], [-1.5, -2.])
    report_name = "mc_ac_mismatch.report.json"
    _write(original / report_name, rep)
    relocated = tmp_path / "fresh-checkout"
    shutil.move(original, relocated)
    path = relocated / report_name
    draws = mpr.ac_draws(mpr.load_run(path), path)
    assert len(draws) == 2
    assert abs(draws[0][0] - 17.0) < 1e-6   # min in-band S21, dB
    assert abs(draws[0][1] - (-1.5)) < 1e-6  # worst in-band S11, dB
    assert abs(draws[1][0] - 16.0) < 1e-6


# --- the sidecar reader is the shared one (issue #265) -----------------------


def test_the_sidecar_reader_is_the_shared_one():
    """Not a private copy: the reader the ac-gain / ac-stability records use."""
    import complex_vectors
    assert mpr.load_complex_vectors is complex_vectors.load_complex_vectors


def test_the_model_file_digest_is_the_shared_one():
    """Not a private copy: the sha256 every other renderer's inventory uses."""
    import provenance
    assert mpr.sha is provenance.sha
    assert not hasattr(mpr, "_sha256")


# --- the bench facts are the generator's (issue #276) -----------------------


def test_output_devices_are_the_dut_netlists_output_array():
    """The pilot and the psat record use the same DUT array size."""
    import gen_dut_benches as gdb
    n_devices, _nx = gdb.output_array()
    assert len(mpr.gmp.OUTPUT_DEVICES) == mpr.N_OUTPUT_DEVICES == n_devices


def _pilot_with_devices(monkeypatch, tmp_path, names):
    dut = tmp_path / "sg13g2-pa.spice"
    dut.write_text(".subckt sg13g2-pa RFIN RFOUT VCC GND\n"
                   "XQref VREF VREF GND GND npn13G2 Nx=10\n"
                   + "".join(f"{name} COLL VB GND GND npn13G2 Nx=10\n" for name in names)
                   + ".ends\n")
    monkeypatch.setattr(mpr.gmp.gdb, "NETLIST", dut)
    return load_script("_gen_mc_pilot_resized", "sim/mc-pilot/gen_mc_pilot.py")


def test_a_resized_output_array_resizes_the_pilot_benches_and_the_record(
        monkeypatch, tmp_path, capsys):
    """All four DC requests must measure the surviving instances in netlist order."""
    resized = _pilot_with_devices(monkeypatch, tmp_path, ["XQ2", "XQ4", "XQ14"])
    assert resized.OUTPUT_DEVICES == ["xq2", "xq4", "xq14"]
    probe = resized.probe_instances_request()
    assert probe["monte_carlo"]["instances"]["include"] == ["x1.xq2"]
    vectors = [f"@q.x1.{dev}.qnpn13g2[ic]" for dev in ("xq2", "xq4", "xq14")]
    for request in (resized.dc_request("stat"), resized.dc_request("mismatch"),
                    resized.probe_scale_request(), probe):
        measurements = {m["name"]: m["expr"] for m in request["measurements"]}
        assert list(measurements) == [
            "ic1", "ic2", "ic3", "ic_total", "ic_diff_12", "ic_ref", "icc_vcc"]
        assert [measurements[key] for key in ("ic1", "ic2", "ic3")] == vectors
        assert measurements["ic_total"] == " + ".join(vectors)
        assert measurements["ic_diff_12"] == "ic1 - ic2"
    deck = resized.dc_deck()
    assert "One draw's 3 output currents" in deck
    assert "never divided by 3, which would erase" in deck
    # The record imports gen_mc_pilot by name: hand it the resized generator.
    monkeypatch.setitem(sys.modules, "gen_mc_pilot", resized)
    record = load_script("_mc_pilot_record_resized", "sim/mc-pilot/mc_pilot_record.py")
    assert record.N_OUTPUT_DEVICES == 3
    path = _write(tmp_path / "op.json",
                  _dc_report("hbt_typ_mismatch", [[0.0, 1.0e-4, 0.0]] * 2, 0.0))
    side = tmp_path / "rec.json"
    rc = record.main(["mc_pilot_record.py", "rid", "deadbee", "0", "klt 0.9.0", "ngspice-47",
                      "--models-dir", str(tmp_path), "--json-out", str(side),
                      "--run", f"dc_mismatch={path}"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "sum of the 3 device currents, never the supply current divided by 3" in text
    assert "spread across the 3 identically biased output devices" in text
    assert "The DUT passive models could not be verified" in text
    assert "spread across the 14" not in text and "divided by 14" not in text
    out = json.loads(side.read_text())["dc_mismatch"]
    assert set(out["per_device"]) == {"ic1", "ic2", "ic3"}
    assert out["per_draw_device_spread"]["mean"] == pytest.approx(1.0e-4)


def test_one_output_device_cannot_supply_the_pilot_pair(monkeypatch, tmp_path):
    with pytest.raises(ValueError, match="at least two output devices"):
        _pilot_with_devices(monkeypatch, tmp_path, ["XQ1"]).outputs()


def test_section_names_come_from_the_generator_at_render_time(tmp_path, capsys, monkeypatch):
    """The record never retypes a cornerHBT.lib section name: rename one in
    `gen_mc_pilot.SECTIONS` and every place the record names it follows -- the
    conditions bullet, the runs table, the DC headings and the AC lines."""
    monkeypatch.setattr(mpr.gmp, "SECTIONS", {
        "stat": ("hbt_typ_stat_renamed", "process"),
        "mismatch": ("hbt_typ_mismatch_renamed", "mismatch"),
    })
    rc = mpr.main(["mc_pilot_record.py", "rid", "deadbee", "0", "klt 0.9.0", "ngspice-47",
                   "--models-dir", str(tmp_path), "--json-out", str(tmp_path / "j.json")])
    assert rc == 0
    text = capsys.readouterr().out
    assert ("- Sections run separately: `hbt_typ_stat_renamed` (process-only: "
            "`sg13g2_hbt_stat.lib` global gauss() multipliers, one draw common to every "
            "instance) and `hbt_typ_mismatch_renamed` (`sg13g2_hbt_mod_mismatch.lib`: "
            "per-instance `qarea=agauss(1, 0.1, mm_ok ? 1 : 0)`, `mm_ok=1` at default)") in text
    # (runs-table "what varies", the DC headings' and AC lines' label)
    for name, (what_section, what) in (
            ("hbt_typ_stat_renamed", ("process-only section", "process-only")),
            ("hbt_typ_mismatch_renamed", ("per-instance mismatch section", "per-instance"))):
        assert f"| `{name}` ({what_section}) |" in text
        assert f"### `{name}` ({what})" in text
        assert f"- `{name}` ({what}): no completed draws." in text
    assert "`hbt_typ_stat`" not in text and "`hbt_typ_mismatch`" not in text
    assert {section for _, _, section, _ in mpr.RUNS} == {"stat", "mismatch"}


def test_ac_draws_requires_an_archive_path_even_after_a_report_is_renamed(tmp_path):
    original = tmp_path / "submit-host"
    rep = _ac_report(original / "mc_ac_mismatch", "hbt_typ_mismatch", [17., 16.], [-1.5, -2.])
    _write(original / "mc_ac_mismatch.report.json", rep)
    checkout = tmp_path / "fresh-checkout"
    shutil.move(original, checkout)
    path = checkout / "mc_ac_mismatch.report.json"
    _ac_report(original / "mc_ac_mismatch", "hbt_typ_mismatch", [9., 8.], [-9., -8.])
    draws = mpr.ac_draws(mpr.load_run(path), path)
    assert [(round(a, 6), round(b, 6)) for a, b in draws] == [(17.0, -1.5), (16.0, -2.0)]

    renamed = path.rename(checkout / "report.json")
    with pytest.raises(ValueError, match=r"outside the report\.json run directory"):
        mpr.ac_draws(mpr.load_run(renamed), renamed)

    # A report-relative reference still identifies the archived draw after a rename.
    for corner in rep["corners"]:
        artifacts = corner["artifacts"]
        artifacts["complex_vectors"] = str(Path(artifacts["complex_vectors"]).relative_to(original))
    _write(renamed, rep)
    assert mpr.ac_draws(mpr.load_run(renamed), renamed) == draws


def test_the_pilot_and_the_ac_record_reduce_a_sidecar_to_the_same_figures(tmp_path):
    """Both renderers read a sidecar through the one reader: the pilot's per-draw
    (min S21, worst S11) is the pair the AC gain record prints as its band figures.

    The sidecar is the two-port shape the AC record's `stability()` needs (port 2
    mirrored), laid out as the archive keeps a run: the report beside the subtree
    named after it."""
    from test_ac_record import _sidecar
    import ac_record as AC
    side = tmp_path / "ac_gain" / "hbt_typ_novdd_27C" / "complex_vectors.json"
    side.parent.mkdir(parents=True)
    _sidecar(str(side), 10 ** (17.0 / 20), 10 ** (-1.5 / 20))
    report = _write(tmp_path / "ac_gain.report.json",
                    {"corners": [{"corner_id": "hbt_typ/novdd/27C", "status": "pass",
                                  "artifacts": {"complex_vectors": str(side)}}]})
    [draw] = mpr.ac_draws(mpr.load_run(report), Path(report))
    assert abs(draw[0] - 17.0) < 1e-6 and abs(draw[1] - (-1.5)) < 1e-6
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = AC.main(["ac_record.py", "gain", "rid", "deadbee", "0",
                      "klt 0.9.1", "ngspice-47", report])
    assert rc == 0
    assert f"min S21 over band {draw[0]:.2f} dB, worst S11 {draw[1]:.2f} dB." in buf.getvalue()


def test_each_draw_is_reduced_once_through_the_shared_band_extrema(tmp_path, monkeypatch):
    """Not a private copy of the band reduction (issue #301): one
    `sparams.band_extrema` call per completed draw, the function the AC gain
    record reduces each of its cells through."""
    import sparams
    rep = _ac_report(tmp_path / "mc_ac_mismatch", "hbt_typ_mismatch", [17., 16.], [-1.5, -2.])
    path = _write(tmp_path / "mc_ac_mismatch.report.json", rep)
    calls = []
    real = sparams.band_extrema

    def wrapped(s):
        calls.append(s)
        return real(s)

    monkeypatch.setattr(sparams, "band_extrema", wrapped)
    draws = mpr.ac_draws(mpr.load_run(path), Path(path))
    assert len(calls) == 2
    assert [(round(a, 6), round(b, 6)) for a, b in draws] == [(17.0, -1.5), (16.0, -2.0)]


def test_probe_capture_parses_envelope_among_noise(tmp_path):
    cap = tmp_path / "cap.json"
    cap.write_text('some log line\n{"schema_version": 1, "error": {\n'
                   '"command": "sim", "message": "refused: no switch"}}\ntail\n')
    probe = mpr.load_probe(str(cap))
    assert probe["kind"] == "refusal"
    assert probe["message"] == "refused: no switch"


def test_record_renders_both_sections_and_refusals(tmp_path, capsys):
    # stat: shared offset per draw (common movement, zero within-draw spread);
    # mismatch: per-device offsets. The pair delta is only in the mismatch feed.
    stat_offs = [[(0.05e-3) * k] * 14 for k in range(4)]
    mm_offs = []
    for k in range(4):
        mm_offs.append([0.02e-3 * ((i + k) % 3 - 1) for i in range(14)])
    files = {
        "dc_stat": _write(tmp_path / "dc_stat.json", _dc_report("hbt_typ_stat", stat_offs, 0.0)),
        "dc_mismatch": _write(tmp_path / "dc_mm.json",
                              _dc_report("hbt_typ_mismatch", mm_offs, 1.0e-4)),
        "ac_stat": _write(tmp_path / "ac_stat.report.json", _ac_report(tmp_path / "ac_stat", "hbt_typ_stat",
                                                                 [17.5, 17.4], [-1.2, -1.1])),
        "ac_mismatch": _write(tmp_path / "ac_mm.report.json", _ac_report(tmp_path / "ac_mm", "hbt_typ_mismatch",
                                                                   [17.3, 17.2], [-1.3, -1.2])),
    }
    (tmp_path / "scale.json").write_text(
        '{"schema_version":1,"error":{"command":"sim","message":"only gf180mcu, sky130"}}')
    (tmp_path / "inst.json").write_text(
        '{"schema_version":1,"error":{"command":"sim","message":"needs a known switch"}}')
    models = tmp_path / "models"
    models.mkdir()
    for name in mpr.MODEL_FILES:
        (models / name).write_text("* synthetic\n")
    json_out = tmp_path / "rec.json"
    toolchain = Path(__file__).resolve().parents[1] / "toolchain.json"
    client_pin = json.loads(toolchain.read_text())["klt"]["pin"]
    rc = mpr.main(["mc_pilot_record.py", "20261120-000000-deadbee", "deadbee", "0",
                   f"klt {client_pin}", "ngspice-47",
                   "--models-dir", str(models), "--json-out", str(json_out),
                   "--run", f"dc_stat={files['dc_stat']}",
                   "--run", f"dc_mismatch={files['dc_mismatch']}",
                   "--run", f"ac_stat={files['ac_stat']}",
                   "--run", f"ac_mismatch={files['ac_mismatch']}",
                   "--probe", f"scale={tmp_path / 'scale.json'}",
                   "--probe", f"instances={tmp_path / 'inst.json'}"])
    assert rc == 0
    text = capsys.readouterr().out
    # The two mechanisms are told apart in the tool-check answer.
    assert "Yes, from completed draws" in text
    assert "silicon mismatch" in text
    # The process-only section's within-draw spread is reported as exactly zero.
    assert "process section, 4 draws. The mean within-array range is 0 A (maximum 0 A)" in text
    # Both refusals are quoted verbatim and linked.
    assert "only gf180mcu, sky130" in text
    assert "needs a known switch" in text
    assert "2AMLogic/klayout-tools#5486" in text
    assert "2AMLogic/klayout-tools#5487" in text
    # All four runs are summarised with their section labels.
    for key in ("dc_stat", "dc_mismatch", "ac_stat", "ac_mismatch"):
        assert key in text
    assert "hbt_typ_stat" in text and "hbt_typ_mismatch" in text
    # The batch answer reads the summaries.
    assert "Yes. 4/4 baseline requests completed" in text
    assert "Fleet runner versions 0.9.3" in text
    # The JSON side output carries the per-device distributions.
    side = json.loads(json_out.read_text())
    assert set(side["dc_mismatch"]["per_device"]) == {f"ic{i}" for i in range(1, 15)}
    assert side["dc_mismatch"]["per_draw_device_spread"]["mean"] > 0
    assert side["dc_stat"]["per_draw_device_spread"]["mean"] == 0.0
    assert side["probes"]["scale"]["kind"] == "refusal"
    assert side["runs"]["dc_mismatch"]["n_completed"] == 4


def test_record_renders_a_total_refusal_as_the_evidence(tmp_path, capsys):
    # Nothing completed anywhere: the record is the refusal, and the tool-check
    # answer must NOT claim measured spread (issue: "Record zero spread only
    # when completed draws support it" -- and never invent nonzero either).
    models = tmp_path / "models"
    models.mkdir()
    for name in mpr.MODEL_FILES:
        (models / name).write_text("* synthetic\n")
    empty = tmp_path / "gone.json"
    empty.write_text("")
    bad_stderr = tmp_path / "gone.stderr"
    bad_stderr.write_text("batch_no_capacity: refused\nsecond line\n")
    rc = mpr.main(["mc_pilot_record.py", "20261120-000000-deadbee", "deadbee", "0",
                   "klt 0.9.0", "ngspice-47",
                   "--models-dir", str(models), "--json-out", str(tmp_path / "j.json"),
                   "--run", f"dc_stat={empty}:{bad_stderr}",
                   "--run", f"dc_mismatch={empty}:{bad_stderr}",
                   "--run", f"ac_stat={empty}:{bad_stderr}",
                   "--run", f"ac_mismatch={empty}:{bad_stderr}"])
    assert rc == 0
    text = capsys.readouterr().out
    assert "**REFUSED/FAILED**" in text
    assert "batch_no_capacity: refused" in text
    assert "No completed mismatch draws" in text
    assert "Not established. 0/4 baseline requests completed" in text
    assert "no local fallback" in text


def test_record_identifies_each_runs_passives_from_its_measured_deck(tmp_path, capsys):
    pilot = Path(mpr.__file__).parent
    header = mpr.gmp.dc_deck().partition(".subckt")[0]
    assert "Cin and Cblock use PDK cap_cmim" in header
    assert "at cap_typ, and Rb uses PDK rppd at res_typ" in header
    historical = pilot / "corners" / "20261124-112846-1e34f506"
    args = []
    for key, stem in (("ac_stat", "mc_ac_stat"), ("dc_stat", "mc_op_stat")):
        args.extend(["--run", f"{key}={historical / (stem + '.report.json')}"])
    for key, deck in (("ac_mismatch", "mc_ac_gain.spice"), ("dc_mismatch", "mc_op.spice")):
        env = {
            "netlist_sha256": mpr.sha(pilot / deck),
            "corner_section_libs": [{"name": name} for name in
                                    ("cornerHBT.lib", "cornerCAP.lib", "cornerRES.lib")],
        }
        path = _write(tmp_path / f"{key}.report.json", {"corners": [], "environment": env})
        args.extend(["--run", f"{key}={path}"])
    side = tmp_path / "record.json"
    assert mpr.main(["record", "fixture", "deadbee", "0", "klt", "ngspice",
                     "--models-dir", str(tmp_path), "--json-out", str(side), *args]) == 0
    md = capsys.readouterr().out
    runs = json.loads(side.read_text())["runs"]
    for key in ("dc_stat", "ac_stat"):
        assert "ideal capacitor and resistor cards" in runs[key]["models"]
        assert "cornerCAP.lib" not in runs[key]["models"]
        assert runs[key]["models"] in md
    for key in ("dc_mismatch", "ac_mismatch"):
        assert "PDK devices (`cap_cmim`, `rppd`)" in runs[key]["models"]
        assert "`cornerCAP.lib`, `cornerRES.lib`" in runs[key]["models"]
        assert runs[key]["models"] in md
    assert "fixed typical sections `cap_typ` and `res_typ`" in md
    assert "are lossless" not in md
    assert "HBTs are PDK devices" not in md


def test_record_keeps_verbatim_errors_from_lost_shards(tmp_path, capsys):
    messages = ["upload rejected on shard 1", "upload rejected on shard 2"]
    report = {
        "status": "error",
        "diagnostics": [{"severity": "warning", "message": "no measurement"}],
        "corners": [
            {"status": "error", "diagnostics": [{"severity": "error", "message": msg}]}
            for msg in [*messages, messages[0]]
        ],
    }
    path = _write(tmp_path / "op.json", report)
    side = tmp_path / "record.json"
    mpr.main(["record", "fixture", "deadbee", "0", "klt 0.9.0", "ngspice",
              "--models-dir", str(tmp_path), "--json-out", str(side),
              "--run", f"dc_mismatch={path}"])
    text = capsys.readouterr().out
    for msg in messages:
        assert text.count(msg) == 1
    run = json.loads(side.read_text())["runs"]["dc_mismatch"]
    assert run["errors"] == messages
    assert run["n_completed"] == 0


@pytest.mark.parametrize(("offsets", "conclusion"), [
    ([[0] * 14] * 2, "No within-array spread was observed"),
    ([[0] * 14], "One completed mismatch draw is insufficient"),
    ([[1e-4] + [0] * 13] * 2, "No draw-to-draw change"),
])
def test_conclusions_follow_draws_and_accepted_probe(tmp_path, capsys, offsets, conclusion):
    rep = _dc_report("hbt_typ_mismatch", offsets, 0)
    rep["environment"]["monte_carlo"]["n"] = 100
    path = _write(tmp_path / "op.json", rep)
    side = tmp_path / "out.json"
    mpr.main(["record", "fixture", "deadbee", "0", "klt 0.9.0", "ngspice",
              "--models-dir", str(tmp_path), "--json-out", str(side),
              "--run", f"dc_mismatch={path}", "--probe", f"scale={path}"])
    md = capsys.readouterr().out
    assert conclusion in md
    assert "Completed control draws for scale" in md
    assert "No negative control completed" not in md
    assert "Not established. 0/4 baseline requests completed" in md
    stats = json.loads(side.read_text())["probes"]["scale"]["ic_diff_12"]
    assert stats["n"] == len(offsets)
    if len(offsets) == 1:
        assert stats["stddev_sample"] is None


def test_a_shard_that_never_launched_does_not_stop_the_run_summary():
    """klt reports it as a null `remote.fleet[]` entry (capacity refusal)."""
    report = {"status": "error",
              "environment": {"remote": {"fleet": [{"job_id": "job-a"}, None]}}}
    assert mpr.run_summary(report)[3] == "jobs `job-a`"


def test_a_refused_run_counts_only_the_workers_that_ran(tmp_path, capsys):
    """The 2026-12-25 reports: three of the four launched no job and carry
    neither `fleet` nor `job_id`; the fourth has three worker blocks."""
    corners = Path(mpr.__file__).parent / "corners" / "20261225-075836-d773475e"
    args = []
    for key, stem in (("dc_stat", "mc_op_stat"), ("dc_mismatch", "mc_op_mismatch"),
                      ("ac_stat", "mc_ac_stat"), ("ac_mismatch", "mc_ac_mismatch")):
        args.extend(["--run", f"{key}={corners / (stem + '.report.json')}"])
    assert mpr.main(["record", "fixture", "deadbee", "0", "klt 0.10.0", "ngspice",
                     "--models-dir", str(tmp_path),
                     "--json-out", str(tmp_path / "out.json"), *args]) == 0
    md = capsys.readouterr().out
    assert "- 3 fleet entries across the reports." in md
    assert "? / ?" not in md
    assert "Not established. 0/4 baseline requests completed" in md


def test_a_single_job_report_is_its_own_worker_block():
    remote = {"job_id": "job-a", "instance_type": "m6i.large"}
    assert mpr.worker_blocks({"environment": {"remote": remote}}) == [remote]
    assert mpr.worker_blocks({"environment": {"remote": {"unrun_units": 100}}}) == []
