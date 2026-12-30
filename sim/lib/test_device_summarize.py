"""summarize.py reads npn13G2 currents from the captured sweep and fails loudly on gaps (issue #87)."""
import hashlib
import importlib.util
import json
import os
import shutil
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
SUM = os.path.join(os.path.dirname(HERE), "device-npn13g2", "summarize.py")
_spec = importlib.util.spec_from_file_location("dev_summarize", SUM)
S = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(S)
gb = S.gb
LEGACY_RUN = Path(SUM).parent / "corners" / "20261107-125027-93cf5ae"


def _dc(tmp_path, drop_col=None, drop_point=None):
    axis = [round(0.1 * k, 1) for k in range(21)]
    names = ["v-sweep"] + ["i(vs_%s)" % gb.tag(nx, v) for nx in gb.NX for v in gb.VBE]
    if drop_col:
        names.remove(drop_col)
    pts = [[x] + [x * 1e-3] * (len(names) - 1) for x in axis if x != drop_point]
    p = tmp_path / "waveform.raw.json"
    p.write_text(json.dumps({"variables": [{"name": n} for n in names], "points": pts}))
    return {"artifacts": {"waveform": str(p)}}


def test_dc_reads_ic_at_vce_points(tmp_path):
    ic = S.read_dc(_dc(tmp_path), tmp_path / "report.json")
    assert ic[(4, 0.82, 1.0)] == pytest.approx(1e-3)
    assert len(ic) == len(gb.NX) * len(gb.VBE) * len(gb.VCE)


def test_dc_missing_column_fails(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        S.read_dc(_dc(tmp_path, drop_col="i(vs_n4_v82)"), tmp_path / "report.json")


def test_dc_missing_point_fails(tmp_path):
    with pytest.raises(ValueError, match="not on the captured grid"):
        S.read_dc(_dc(tmp_path, drop_point=1.0), tmp_path / "report.json")


def _ft(tmp_path, freqs=(20e9, 35e9, 50e9), drop=None):
    names = ["frequency"]
    points = [[freq] for freq in freqs]
    for nx in gb.NX:
        for v in gb.VBE:
            for q, scale in (("vs", 3.0), ("vb", 1.0)):
                name = "i(%s_%s)" % (q, gb.tag(nx, v))
                if name != drop:
                    names.append(name)
                    for row in points:
                        row.append(scale * nx * v * row[0] / 1e9)
    p = tmp_path / "waveform.raw.json"
    p.write_text(json.dumps({"variables": [{"name": n} for n in names], "points": points}))
    return {"artifacts": {"waveform": str(p)}}


def test_ft_magnitudes(tmp_path):
    ft = S.read_ft(_ft(tmp_path), tmp_path / "report.json")
    first, last = ft[(4, 0.82)]
    assert first == pytest.approx((196.8, 65.6))
    assert last == pytest.approx((492.0, 164.0))


def test_ft_missing_frequency_fails(tmp_path):
    with pytest.raises(ValueError, match="not on the captured grid"):
        S.read_ft(_ft(tmp_path, freqs=(20e9, 35e9)), tmp_path / "report.json")


def test_ft_missing_column_fails(tmp_path):
    with pytest.raises(ValueError, match="missing"):
        S.read_ft(_ft(tmp_path, drop="i(vb_n4_v82)"), tmp_path / "report.json")


def test_decks_carry_the_nodeset_initial_guess():
    spec = importlib.util.spec_from_file_location(
        "gen_bench_under_test",
        os.path.join(os.path.dirname(__file__), "..", "device-npn13g2", "gen_bench.py"))
    gb = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gb)
    for deck in (gb.dc_deck(), gb.ft_deck()):
        assert ".nodeset all=0.0" in deck.splitlines()


def _meas(values):
    """A corner as recorded before waveform capture: `artifacts.waveform` is null."""
    return {"artifacts": {"waveform": None},
            "measurements": [{"name": n, "value": v} for n, v in values.items()]}


def test_dc_reads_archived_meas_corner():
    corner = _meas({"ic_n4_v82_vce100": 2e-3, "ic_n4_v82_vce200": None})
    assert S.read_dc(corner, None, method="measurements") == {(4, 0.82, 1.0): 2e-3}


def test_ft_reads_archived_meas_corner():
    tg, f = gb.tag(4, 0.82), gb.FT_FREQS[0]
    corner = _meas({"icac_%s_f%s" % (tg, f): 3.0, "ibac_%s_f%s" % (tg, f): 1.0})
    ft = S.read_ft(corner, None, method="measurements")
    assert ft[(4, 0.82)][0] == (3.0, 1.0)
    assert ft[(4, 0.82)][1] == (None, None)


@pytest.mark.parametrize("corner", [{"artifacts": {"waveform": None}, "measurements": []},
                                   {"artifacts": {"waveform": 123}}, {}])
@pytest.mark.parametrize("read", [S.read_dc, S.read_ft])
def test_corner_with_no_data_fails_as_value_error(read, corner):
    with pytest.raises(ValueError, match="no captured waveform"):
        read(corner, None)


def _archive(out_dir, grid=None):
    inputs = out_dir / "inputs"
    inputs.mkdir(parents=True)
    for bench, request, make_corner in (("dc_family", gb.dc_request(), _dc), ("ft", gb.ft_request(), _ft)):
        if grid is not None:
            request["corners"] = grid
        (inputs / f"{bench}.request.json").write_text(json.dumps(request))
        deck = f"* {bench} fixture\n"
        (inputs / f"{bench}.spice").write_text(deck)
        corners = []
        for process in request["corners"]["process"]:
            name = process["name"]
            for temp in request["corners"]["temperature_c"]:
                run_dir = out_dir / bench / "klt-sim-test" / f"{name}_{temp}C"
                run_dir.mkdir(parents=True)
                corner = make_corner(run_dir)
                corner.update(corner_id=f"{name}/novdd/{temp}C", process=name,
                              temperature_c=temp, supply_v={}, status="pass")
                corners.append(corner)
        report = {"status": "pass", "passed": len(corners), "failed": 0, "errored": 0,
                  "corner_count": len(corners), "corners": corners,
                  "netlist": {"path": f"inputs/{bench}.spice", "scope": "repo"},
                  "environment": {"netlist_sha256": hashlib.sha256(deck.encode()).hexdigest()}}
        (out_dir / f"{bench}.report.json").write_text(json.dumps(report))


def _render(out_dir, tmp_path, capsys):
    prov = tmp_path / "provenance.json"
    prov.write_text(json.dumps({"pinned_release_tag": "v0.3.0",
                                "installed_release_raw": "v0.3.0",
                                "identity_route": "fixture", "model_inputs": []}))
    rc = S.main(["summarize.py", "fixture", "abc1234", "0", "klt", "ngspice",
                 str(prov), str(out_dir)])
    return rc, capsys.readouterr()


def _first_waveform_path(out_dir, bench):
    report = json.loads((out_dir / f"{bench}.report.json").read_text())
    return Path(report["corners"][0]["artifacts"]["waveform"])


def _edit_waveform(out_dir, bench, row, *, col=None, value=None):
    path = _first_waveform_path(out_dir, bench)
    waveform = json.loads(path.read_text())
    point = waveform["points"][row]
    if col is None:
        point.pop()
    else:
        point[col] = value
    path.write_text(json.dumps(waveform))


def test_render_reads_relocated_waveforms_even_with_conflicting_original(tmp_path, capsys):
    original = tmp_path / "submit-host"
    archive = tmp_path / "archive"
    _archive(original)
    rc, expected = _render(original, tmp_path, capsys)
    assert rc == 0
    assert expected.err == ""

    shutil.move(original, archive)
    assert not original.exists()
    assert _render(archive, tmp_path, capsys) == (0, expected)

    shutil.copytree(archive, original)
    _edit_waveform(original, "dc_family", 10, col=1, value=2e-3)
    _edit_waveform(original, "ft", 0, col=1, value=1.0)
    assert _render(original, tmp_path, capsys)[1].out != expected.out
    assert _render(archive, tmp_path, capsys) == (0, expected)


@pytest.mark.parametrize("bench,row,coordinate", [("dc_family", 10, "Vce=1"), ("ft", 0, "f=20e9 Hz")])
@pytest.mark.parametrize("offset", [0, 5e-10], ids=["same-coordinate", "within-tolerance"])
def test_render_rejects_ambiguous_sweep_point(tmp_path, capsys, bench, row, coordinate, offset):
    archive = tmp_path / "archive"
    _archive(archive)
    path = _first_waveform_path(archive, bench)
    waveform = json.loads(path.read_text())
    duplicate = waveform["points"][row].copy()
    duplicate[0] *= 1 + offset
    duplicate[1] *= 2
    waveform["points"].append(duplicate)
    path.write_text(json.dumps(waveform))

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "hbt_typ/novdd/-40C" in result.err
    assert coordinate in result.err
    assert "multiple" in result.err
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 |" in result.out.split("**hbt_bcs, +27 C**")[1]


@pytest.mark.parametrize("bench,row,col", [("dc_family", 10, 1), ("ft", 0, 1), ("ft", 0, 2)])
@pytest.mark.parametrize("bad_sample", [None, float("nan"), float("inf"), True, "0.001"])
def test_render_rejects_invalid_required_current(tmp_path, capsys, bench, row, col, bad_sample):
    archive = tmp_path / "archive"
    _archive(archive)
    _edit_waveform(archive, bench, row, col=col, value=bad_sample)

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "hbt_typ/novdd/-40C" in result.err
    assert "finite number" in result.err
    # The other process corner still has both its DC and AC currents.
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 |" in result.out.split("**hbt_bcs, +27 C**")[1]


def test_render_reports_short_waveform_row_and_continues(tmp_path, capsys):
    archive = tmp_path / "archive"
    _archive(archive)
    _edit_waveform(archive, "dc_family", 10)

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "hbt_typ/novdd/-40C" in result.err
    assert "row 11" in result.err
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 |" in result.out.split("**hbt_bcs, +27 C**")[1]


@pytest.mark.parametrize("bench,expected_row", [
    ("dc_family", "| 1 | 0.70 | unresolved | 3 | 60 | 3 | 150 | unresolved | unresolved |"),
    ("ft", "| 1 | 0.70 | 1 | unresolved | unresolved | unresolved | unresolved | 11.35 | -28.6 |"),
], ids=["dc_family", "ft"])
def test_capture_only_request_rejects_legacy_corner(tmp_path, capsys, bench, expected_row):
    archive = tmp_path / "archive"
    _archive(archive)
    path = archive / f"{bench}.report.json"
    report = json.loads(path.read_text())
    legacy = json.loads((LEGACY_RUN / path.name).read_text())["corners"][0]
    assert legacy["corner_id"] == report["corners"][0]["corner_id"] == "hbt_typ/novdd/-40C"
    assert legacy["measurements"] and not legacy["artifacts"]["waveform"]
    report["corners"][0] = legacy
    path.write_text(json.dumps(report))

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert f"{path.name}: hbt_typ/novdd/-40C: unresolved (corner has no captured waveform)" in result.err
    assert "8 of 9 requested corners usable" in result.out
    assert expected_row in result.out.split("**hbt_typ, -40 C**")[1].split("**")[0]
    good_table = result.out.split("**hbt_bcs, +27 C**")[1].split("**")[0]
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 | 11.35 | 38.4 |" in good_table


def test_each_bench_uses_its_own_request_when_both_sources_exist(tmp_path, capsys):
    archive = tmp_path / "archive"
    _archive(archive)
    request = gb.ft_request()
    request["analysis"]["args"] = "dec 20 10e9 100e9"
    request["options"].pop("capture_only")
    deck = (LEGACY_RUN / "ft/hbt_typ_novdd_n40C/corner.cir").read_text()
    request["measurements"] = [{"name": line.split()[2], "spice": line, "unit": "A"}
                               for line in deck.splitlines() if line.startswith(".meas ")]
    (archive / "inputs/ft.request.json").write_text(json.dumps(request))
    # Every AC corner carries both the fixture waveform and legacy measurements.
    path = archive / "ft.report.json"
    report = json.loads(path.read_text())
    old = json.loads((LEGACY_RUN / path.name).read_text())
    measured = {c["corner_id"]: c["measurements"] for c in old["corners"]}
    for corner in report["corners"]:
        corner["measurements"] = measured[corner["corner_id"]]
    path.write_text(json.dumps(report))

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 0 and result.err == ""
    assert "`dc_family` reads currents from the captured sweep" in result.out
    assert "`ft` reads currents from per-point `.meas` results" in result.out
    assert "`.ac dec` 10-100 GHz" in result.out
    table = result.out.split("**hbt_typ, -40 C**")[1].split("**")[0]
    assert "| 1 | 0.70 | 1 | 0.3939 | 7.879 | 0.3944 | 19.72 | 11.35 | -28.6 |" in table


@pytest.mark.parametrize("bench", ["dc_family", "ft"])
def test_failed_corner_with_retained_waveform_is_unresolved(tmp_path, capsys, bench):
    archive = tmp_path / "archive"
    _archive(archive)
    path = archive / f"{bench}.report.json"
    report = json.loads(path.read_text())
    report.update(status="error", errored=1, passed=report["passed"] - 1)
    report["corners"][0].update(status="error", diagnostics=[
        {"severity": "error", "code": "singular_matrix"}])
    path.write_text(json.dumps(report))
    assert _first_waveform_path(archive, bench).is_file()

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert f"{bench} `hbt_typ/novdd/-40C`: status error" in result.out
    dc_table = result.out.split("**hbt_typ, -40 C, Nx=1**")[1].split("**")[0]
    ft_table = result.out.split("**hbt_typ, -40 C**")[1].split("**")[0]
    good_table = result.out.split("**hbt_bcs, +27 C**")[1].split("**")[0]
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 | 11.35 | 38.4 |" in good_table
    if bench == "dc_family":
        assert "| 0.70 |" + " unresolved |" * len(gb.VCE) in dc_table
        assert "| 1 | 0.70 | unresolved | 3 | 60 | 3 | 150 | unresolved | unresolved |" in ft_table
    else:
        assert "| 0.70 | 0.4 | 0.6 | 0.8 | 1 | 1.2 | 1.4 | 1.6 | 2 |" in dc_table
        assert "| 1 | 0.70 | 1 | unresolved | unresolved | unresolved | unresolved | 11.35 | -28.6 |" in ft_table


@pytest.mark.parametrize("bench", ["dc_family", "ft"])
@pytest.mark.parametrize("defect", ["missing", "duplicate", "unexpected"])
def test_render_rejects_incomplete_corner_grid(tmp_path, capsys, bench, defect):
    archive = tmp_path / "archive"
    _archive(archive)
    path = archive / f"{bench}.report.json"
    report = json.loads(path.read_text())
    corners = report["corners"]
    missing = next(c for c in corners if c["corner_id"] == "hbt_wcs/novdd/125C")
    corners.remove(missing)
    if defect == "duplicate":
        # Keep the advertised count and the actual count at nine.
        duplicate = next(c for c in corners if c["corner_id"] == "hbt_typ/novdd/27C")
        corners.append(duplicate.copy())
    elif defect == "unexpected":
        corners.append(dict(missing, corner_id="hbt_wcs/novdd/126C", temperature_c=126))
    path.write_text(json.dumps(report))

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert f"{bench}.report.json: hbt_wcs/novdd/125C: missing corner" in result.err
    assert f"{bench} `hbt_wcs/novdd/125C`: missing corner" in result.out
    unresolved = ("| 1 | 0.70 | unresolved | 3 | 60 | 3 | 150 | unresolved | unresolved |"
                  if bench == "dc_family" else
                  "| 1 | 0.70 | 1 | unresolved | unresolved | unresolved | unresolved |")
    missing_table = result.out.split("**hbt_wcs, +125 C**")[1].split("**")[0]
    assert unresolved in missing_table
    if defect == "duplicate":
        assert f"{bench}.report.json: hbt_typ/novdd/27C: duplicate corner" in result.err
        duplicate_table = result.out.split("**hbt_typ, +27 C**")[1].split("**")[0]
        assert unresolved in duplicate_table
        assert "7 of 9 requested corners usable" in result.out
    else:
        assert "8 of 9 requested corners usable" in result.out
    if defect == "unexpected":
        assert f"{bench}.report.json: hbt_wcs/novdd/126C: unexpected corner" in result.err
    good_table = result.out.split("**hbt_bcs, +27 C**")[1].split("**")[0]
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 | 11.35 | 38.4 |" in good_table


@pytest.mark.parametrize("bench", ["dc_family", "ft"])
@pytest.mark.parametrize("axis", ["process", "temperature_c"])
def test_render_checks_report_against_its_archived_grid(tmp_path, capsys, bench, axis):
    archive = tmp_path / "archive"
    _archive(archive)
    path = archive / "inputs" / f"{bench}.request.json"
    request = json.loads(path.read_text())
    if axis == "temperature_c":
        request["corners"][axis][-1] = 85
        changes = [(process, 125, process, 85) for process in gb.PROCESS]
    else:
        request["corners"][axis][-1]["name"] = "hbt_other"
        changes = [("hbt_wcs", temp, "hbt_other", temp) for temp in gb.TEMPS]
    path.write_text(json.dumps(request))

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "6 of 9 requested corners usable" in result.out
    for old_process, old_temp, process, temp in changes:
        assert f"{bench}.report.json: {old_process}/novdd/{old_temp}C: unexpected corner" in result.err
        assert f"{bench}.report.json: {process}/novdd/{temp}C: missing corner" in result.err
        if bench == "dc_family":
            table = result.out.split(f"**{process}, {temp:+d} C, Nx=1**")[1].split("**")[0]
            assert "| 0.70 |" + " unresolved |" * len(gb.VCE) in table
            companion = result.out.split(f"**{old_process}, {old_temp:+d} C**")[1].split("**")[0]
            assert "| 1 | 0.70 | unresolved | 3 | 60 | 3 | 150 |" in companion
        else:
            table = result.out.split(f"**{process}, {temp:+d} C**")[1].split("**")[0]
            assert "| 1 | 0.70 |" + " unresolved |" * 7 in table
            assert f"**{old_process}, {old_temp:+d} C**" not in result.out
            companion = result.out.split(f"**{old_process}, {old_temp:+d} C, Nx=1**")[1].split("**")[0]
            assert "| 0.70 | 0.4 | 0.6 | 0.8 | 1 |" in companion
    good_table = result.out.split("**hbt_typ, +27 C**")[1].split("**")[0]
    assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 |" in good_table


def test_render_uses_requested_corners_for_both_tables(tmp_path, capsys):
    archive = tmp_path / "archive"
    grid = {"process": gb.dc_request()["corners"]["process"][:1], "temperature_c": [27.0, 27.00001]}
    _archive(archive, grid)

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 0 and result.err == ""
    assert result.out.count("** (simulated)") == 2 * (len(gb.NX) + 1)
    for temp in ("+27", "+27.00001"):
        assert f"**hbt_typ, {temp} C, Nx=1**" in result.out
        table = result.out.split(f"**hbt_typ, {temp} C**")[1].split("**")[0]
        assert "| 1 | 0.70 | 1 | 3 | 60 | 3 | 150 |" in table


@pytest.mark.parametrize("axes,error", [
    ({"supply_v": {"vdd": [1.2]}}, "process and temperature_c corner axes"),
    ({"temperature_c": [27, 27.0]}, "duplicate"),
    ({"temperature_c": [True]}, "finite temperatures"),
])
def test_invalid_archived_grid_fails_only_its_bench(tmp_path, capsys, axes, error):
    archive = tmp_path / "archive"
    _archive(archive)
    path = archive / "inputs/ft.request.json"
    request = json.loads(path.read_text())
    request["corners"].update(axes)
    path.write_text(json.dumps(request))

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1 and error in result.err
    assert "**hbt_typ, +27 C**" not in result.out
    table = result.out.split("**hbt_typ, +27 C, Nx=1**")[1].split("**")[0]
    assert "| 0.70 | 0.4 | 0.6 | 0.8 | 1 |" in table


def test_render_uses_the_archived_input_bytes(tmp_path, capsys):
    archive = tmp_path / "archive"
    _archive(archive)
    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 0
    for path in (archive / "inputs").iterdir():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert f"- `sim/device-npn13g2/{path.name}` `{digest}`" in result.out


def test_missing_request_snapshot_cannot_borrow_the_checkout_digest(tmp_path, capsys):
    archive = tmp_path / "archive"
    _archive(archive)
    (archive / "inputs/dc_family.request.json").unlink()
    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "- `sim/device-npn13g2/dc_family.request.json` (run digest unavailable)" in result.out
    assert "dc_family.report.json: request provenance" in result.err


@pytest.mark.parametrize("scope", ["repo", "external"])
def test_missing_inputs_directory_cannot_replay_as_legacy(tmp_path, capsys, scope):
    archive = tmp_path / "archive"
    _archive(archive)
    if scope == "external":
        for path in archive.glob("*.report.json"):
            report = json.loads(path.read_text())
            report["netlist"] = {"path": None, "scope": scope}
            path.write_text(json.dumps(report))

    rc, original = _render(archive, tmp_path, capsys)
    assert rc == 0 and original.err == ""
    (tmp_path / "fixture.md").write_text(original.out)
    (archive / "inputs").rename(tmp_path / "removed-inputs")

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    for bench in ("dc_family", "ft"):
        assert f"{bench}.report.json: request provenance: missing inputs/" in result.err
        assert f"- `sim/device-npn13g2/{bench}.request.json` (run digest unavailable)" in result.out
    assert "from the original record inventory" not in result.out
    assert "** (simulated)" not in result.out


@pytest.mark.parametrize("bench,other", [("dc_family", "ft"), ("ft", "dc_family")])
def test_render_rejects_a_request_from_the_other_bench(tmp_path, capsys, bench, other):
    archive = tmp_path / "archive"
    _archive(archive)
    shutil.copyfile(archive / f"inputs/{other}.request.json", archive / f"inputs/{bench}.request.json")

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert f"{bench}.report.json: request provenance" in result.err
    assert f"names {other}.spice, expected {bench}.spice" in result.err
    assert f"- `sim/device-npn13g2/{bench}.request.json` (run digest unavailable)" in result.out
    if bench == "dc_family":
        assert "| 1 | 0.70 | unresolved | 3 | 60 | 3 | 150 |" in result.out
        assert ", Nx=1** (simulated)" not in result.out
    else:
        assert "| 0.70 | 0.4 | 0.6 | 0.8 | 1 |" in result.out
        assert "| 1 | 0.70 | 1 | 3 | 60 |" not in result.out


@pytest.mark.parametrize("netlist", [{"path": "inputs/ft.spice", "scope": "repo"},
                                     {"path": None, "scope": "external"}])
def test_render_checks_the_reported_deck_bytes(tmp_path, capsys, netlist):
    archive = tmp_path / "archive"
    _archive(archive)
    report_path = archive / "ft.report.json"
    report = json.loads(report_path.read_text())
    report["netlist"] = netlist
    report_path.write_text(json.dumps(report))
    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 0 and result.err == ""

    (archive / "inputs/ft.spice").write_text("* different deck with the same name\n")

    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "ft.report.json: request provenance: ft.spice differs from the reported netlist" in result.err
    assert "| 0.70 | 0.4 | 0.6 | 0.8 | 1 |" in result.out
    assert "| 1 | 0.70 | 1 | 3 | 60 |" not in result.out


def test_render_checks_the_batch_receipt_request_identity(tmp_path, capsys):
    archive = tmp_path / "archive"
    _archive(archive)
    report_path = archive / "ft.report.json"
    report = json.loads(report_path.read_text())
    job = "klt-sim-test"
    report["environment"]["remote"] = {"provider": "aws-batch-fleet", "job_id": job}
    report_path.write_text(json.dumps(report))
    request_path = archive / "inputs/ft.request.json"
    request = json.loads(request_path.read_text())
    submitted = {key: value for key, value in request.items() if key != "batch"}
    canonical = json.dumps(submitted, sort_keys=True, separators=(",", ":"))
    receipt_path = archive / "ft/batch-receipt.json"
    receipt_path.write_text(json.dumps({
        "job_id": job,
        "netlist_sha256": report["environment"]["netlist_sha256"],
        "request_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }))

    # The receipt identifies the request's contents independently of formatting
    # and the submitter's capacity wait.
    request["batch"]["capacity_wait_s"] = 30
    request_path.write_text(json.dumps(request, indent=4))
    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 0 and result.err == ""

    request["analysis"]["args"] = "lin 4 20e9 50e9"
    request_path.write_text(json.dumps(request))
    rc, result = _render(archive, tmp_path, capsys)
    assert rc == 1
    assert "ft.report.json: request provenance: archived request does not match the batch receipt" in result.err
    assert "- `sim/device-npn13g2/ft.request.json` (run digest unavailable)" in result.out
    assert "| 0.70 | 0.4 | 0.6 | 0.8 | 1 |" in result.out
    assert "| 1 | 0.70 | 1 | 3 | 60 |" not in result.out
