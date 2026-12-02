"""`complex_vectors.py` is the one reader for klt's `complex_vectors.json` sidecar.

The ac-gain / ac-stability records (`ac_record.py`) and the Monte Carlo pilot's
AC draw loop (`mc_pilot_record.py`) reduce the same port vectors, so the lookup
and the decoding of the real and imaginary arrays live there once (issue #265).
What a renderer does with the arrays -- grading a cell, skipping a missing draw
-- stays with its caller and is tested there.

klt records each sidecar's absolute path as the submit host saw it, and the
archive keeps the subtree named after the report beside the report. The tests
build that shape under a "submit host" directory, move it, and check the reader
finds the archive's own copy -- never the submit host's path, even where that
path still exists. No simulator or PDK.
"""
import json
import os
import shutil
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import complex_vectors as cv  # noqa: E402

RID = "20261202-000000-deadbee"
JOB = "klt-sim-8be3dd12fb22"
CORNERS = ("hbt_typ_0p720V_n40C", "hbt_typ_0p880V_125C")
FREQS = [2.4e9, 2.44e9, 2.48e9]


def _sidecar(path, tag):
    """A sidecar whose every value encodes `tag`, so two copies are told apart."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {name: {"real": [tag + 0.5] * len(FREQS), "imag": [tag + 0.25] * len(FREQS)}
            for name in ("v(s1)", "v(in1)", "v(out1)")}
    path.write_text(json.dumps({"frequency_hz": FREQS, "points": len(FREQS),
                                "vectors": list(data), "data": data}))
    return path


def _archive(root, tag):
    """The shape `klt sim -o` writes and the archive keeps: `<stem>.report.json`
    beside the `<stem>/` subtree, the shard job and corner directories inside.
    -> (report path, [sidecar path])."""
    run = root / "sim" / "ac-gain" / "corners" / RID
    sides = [_sidecar(run / "ac_gain" / JOB / corner / "complex_vectors.json", tag)
             for corner in CORNERS]
    report = run / "ac_gain.report.json"
    report.write_text(json.dumps({"corners": [
        {"status": "pass", "artifacts": {"complex_vectors": str(s)}} for s in sides]}))
    return report, sides


def _artifacts(report):
    return [c["artifacts"]["complex_vectors"] for c in json.loads(report.read_text())["corners"]]


def _relocated(tmp_path, tag):
    """A run recorded on the submit host, then moved to a fresh checkout.
    -> (the relocated report, the recorded submit-host paths, the fresh checkout)."""
    report, _ = _archive(tmp_path / "submit-host", tag)
    recorded = _artifacts(report)
    checkout = tmp_path / "fresh-checkout"
    shutil.move(str(tmp_path / "submit-host"), checkout)
    return checkout / report.relative_to(tmp_path / "submit-host"), recorded, checkout


def test_an_archived_sidecar_is_read_beside_its_report_after_relocation(tmp_path):
    report, recorded, _ = _relocated(tmp_path, tag=1.0)
    for art in recorded:
        assert not os.path.exists(art)          # the submit host's path is gone
        freq, d = cv.load_complex_vectors(art, report)
        assert freq.tolist() == FREQS
        assert set(d) == {"v(s1)", "v(in1)", "v(out1)"}
        assert all(np.all(v == 1.5 + 1.25j) for v in d.values())


def test_a_live_run_reads_the_recorded_path(tmp_path):
    """Right after `klt sim`, report and sidecars sit where they were recorded:
    the re-rooted path is the recorded one. Both renderers pass the report as
    they hold it -- ac_record a str, mc_pilot_record a Path."""
    report, sides = _archive(tmp_path, tag=0.0)
    for side in sides:
        assert cv.sidecar_path(str(side), report) == side
        assert cv.sidecar_path(str(side), str(report)) == side
        assert cv.load_complex_vectors(str(side), report)


def test_the_archives_copy_is_preferred_over_the_submit_hosts(tmp_path):
    """Both copies exist -- the archive was relocated, and the submit host has
    since re-run the same run id -- and the render reads the archive's own."""
    report, recorded, _ = _relocated(tmp_path, tag=1.0)
    _archive(tmp_path / "submit-host", tag=7.0)
    for art in recorded:
        assert os.path.exists(art)              # the submit host's copy is there
        _, d = cv.load_complex_vectors(art, report)
        assert all(np.all(v == 1.5 + 1.25j) for v in d.values())


def test_an_incomplete_archive_fails_on_its_own_copy_not_the_submit_hosts(tmp_path):
    """The archive lost a sidecar; the submit host still has it. The committed
    evidence is what a record renders from, so the render fails rather than
    reading a path that is not in the archive."""
    report, recorded, _ = _relocated(tmp_path, tag=1.0)
    _archive(tmp_path / "submit-host", tag=7.0)
    (report.parent / "ac_gain" / JOB / CORNERS[0] / "complex_vectors.json").unlink()
    with pytest.raises(FileNotFoundError):
        cv.load_complex_vectors(recorded[0], report)
    _, d = cv.load_complex_vectors(recorded[1], report)    # the kept one still reads
    assert all(np.all(v == 1.5 + 1.25j) for v in d.values())


def test_a_report_relative_reference_is_taken_relative_to_the_report(tmp_path):
    report, sides = _archive(tmp_path, tag=0.0)
    rel = f"ac_gain/{JOB}/{CORNERS[0]}/complex_vectors.json"
    assert cv.sidecar_path(rel, report) == sides[0]
    report.write_text(json.dumps({"corners": [
        {"status": "pass", "artifacts": {"complex_vectors": rel}}]}))
    [art] = _artifacts(report)
    assert cv.load_complex_vectors(art, report)[0].tolist() == FREQS


def test_a_direct_path_is_opened_as_recorded(tmp_path):
    """A sidecar klt wrote outside any subtree named after the report -- the
    shape the renderer tests feed a report that is not a klt report name."""
    side = _sidecar(tmp_path / "cv0.json", 0.0)
    for name in ("report.json", "ac_gain.json", "ac_gain.report"):
        report = tmp_path / name
        report.write_text("{}")
        assert cv.sidecar_path(str(side), report) == side
    assert cv.load_complex_vectors(str(side), tmp_path / "report.json")[0].tolist() == FREQS


def test_a_klt_report_refuses_a_sidecar_outside_its_run_directory(tmp_path):
    """The pilot's validation, kept: a `<run>.report.json` whose sidecar never
    ran through `<run>/` names no archive copy, so it is refused by name rather
    than opened at a path only the submit host had."""
    report = tmp_path / "ac_gain.report.json"
    report.write_text("{}")
    for side in (tmp_path / "elsewhere" / "complex_vectors.json",
                 tmp_path / "ac_gain_old" / JOB / CORNERS[0] / "complex_vectors.json"):
        _sidecar(side, 0.0)
        with pytest.raises(ValueError, match="outside the ac_gain run directory"):
            cv.sidecar_path(str(side), report)


def test_decodes_the_frequency_and_the_real_and_imaginary_arrays(tmp_path):
    path = tmp_path / "complex_vectors.json"
    path.write_text(json.dumps({"frequency_hz": [1, 2.5], "points": 2, "vectors": ["v(s1)"],
                                "data": {"v(s1)": {"real": [3, 0], "imag": [4, -1.5]}}}))
    freq, d = cv.load_complex_vectors(str(path), tmp_path / "report.json")
    assert freq.dtype == float and freq.tolist() == [1.0, 2.5]
    assert d["v(s1)"].dtype == complex and d["v(s1)"].tolist() == [3 + 4j, -1.5j]
