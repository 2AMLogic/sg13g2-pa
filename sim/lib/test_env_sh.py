"""Unit tests for the two shared gates in sim/env.sh: `sim_run_one`, the one
`klt sim` submit path every bench shares, and `sim_gate_logs`, the per-corner
ngspice-log gate every bench runs after it.

No simulator, PDK or network is needed. For `sim_run_one`, `klt` is replaced by
a stub whose exit code and stderr the test chooses, so what is under test is the
runner's own exit handling. For `sim_gate_logs`, the test writes the ngspice
logs itself, so what is under test is which log text fails a point and which
does not.

`sim_run_one` submits once: a fleet capacity refusal is waited out by `klt`
itself -- from the request's `batch.capacity_wait_s`, or a
`--wait-for-capacity` the caller passes through -- so there is no shell-level
resubmit to exercise here.
"""

import json
import pytest
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ENV_SH = REPO / "sim" / "env.sh"


def _run_env(body, env=None):
    """Run a bash <body> with sim/env.sh sourced, the way every harness does:
    `set -uo pipefail`, the source tolerated (a PDK-less host must not abort
    the test before the functions under test are defined), SIM_SCRIPT_NAME set.
    """
    script = (
        "set -uo pipefail\n"
        'source "' + str(ENV_SH) + '" >/dev/null 2>&1 || true\n'
        "SIM_SCRIPT_NAME=test_env_sh\n"
        + body
    )
    return subprocess.run(["bash", "-c", script], capture_output=True,
                          text=True, env=env, timeout=120)


def _parse_failed(proc, allow_exit=False):
    """Read a harness run's `RESULT failed=<n>` verdict; return (failed, stderr).

    A stdout without the marker means the harness died before its own verdict:
    with allow_exit the process's own exit code is returned instead (the gates
    report usage errors that way); without it the run is a test failure.
    """
    if "RESULT failed=" not in proc.stdout:
        if allow_exit:
            return proc.returncode, proc.stderr
        raise AssertionError(
            f"harness died before its verdict: {proc.stdout}{proc.stderr}")
    return int(proc.stdout.rsplit("RESULT failed=", 1)[1].strip()), proc.stderr


def _write_stub(path, text):
    """Write an executable stub script (each harness's fake `klt`)."""
    path.write_text(text)
    path.chmod(0o755)


STUB = """#!/usr/bin/env bash
# Stands in for `klt`: records its argv, emits the chosen stderr, exits STUB_RC.
printf '%s\\n' "$@" >> "${ARGV_LOG}"
printf '%s' "${STUB_STDERR:-}" >&2
printf '{"status": "stub"}\\n'
exit "${STUB_RC:-0}"
"""


def run_one(args, rc=0, stderr_text=""):
    """Run `sim_run_one <args>` against the stub; return (failed, stdout, argv)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "bench").mkdir()
        (tmp / "out").mkdir()
        argv_log = tmp / "argv.log"
        argv_log.touch()
        _write_stub(tmp / "klt-stub", STUB)
        body = (
            """
SCRIPT_DIR="__TMP__/bench"
OUT="__TMP__/out"
KLT_CMD=("__TMP__/klt-stub")
failed=0
sim_run_one __ARGS__
echo "RESULT failed=${failed}"
"""
            .replace("__TMP__", str(tmp))
            .replace("__ARGS__", args)
        )
        env = dict(os.environ, STUB_RC=str(rc), STUB_STDERR=stderr_text,
                   ARGV_LOG=str(argv_log))
        proc = _run_env(body, env)
        failed, _ = _parse_failed(proc)
        return failed, proc.stdout, argv_log.read_text().splitlines()


def test_clean_run_is_a_success():
    failed, out, _ = run_one("bench", rc=0)
    assert failed == 0
    assert out.count("klt sim bench") == 1


def test_exit_4_is_always_a_failure():
    # Without --allow-errored-corners no bench is waived: a waveform-only
    # request sets `options.capture_only`, so klt exits 0 when every corner
    # simulated; exit 4 means corners errored and the strict default refuses.
    failed, _, _ = run_one("bench", rc=4)
    assert failed == 1


def test_exit_4_is_tolerated_only_when_the_bench_allows_errored_corners():
    # The characterization-matrix waiver (issue #173): a corner that errored is
    # a cell the record must show as "did not simulate", so the matrix benches
    # pass --allow-errored-corners and exit 4 alone does not set failed. The
    # waiver is exit-4 only: every other non-zero exit still fails, waived or
    # not.
    failed, _, _ = run_one("bench --allow-errored-corners", rc=4)
    assert failed == 0
    for rc in (1, 2, 3, 5):
        failed, _, _ = run_one("bench --allow-errored-corners", rc=rc)
        assert failed == 1, f"exit {rc} must still be a failure"


def test_every_non_zero_exit_is_a_failure():
    for rc in (1, 2, 3, 4, 5):
        failed, _, _ = run_one("bench", rc=rc)
        assert failed == 1, f"exit {rc} must be a failure"


def test_extra_args_are_passed_through_to_klt():
    _, _, argv = run_one("bench --backend local", rc=0)
    assert "--backend" in argv and "local" in argv
    assert "bench.request.json" in argv


def test_a_failure_is_submitted_once_whatever_its_cause():
    # klt owns the capacity wait (the request's batch.capacity_wait_s), so the
    # runner submits exactly once and reports: a capacity refusal that outlasts
    # that wait is not re-submitted here, and neither is any other failure.
    for stderr_text in ("error: batch_no_capacity",
                        "error: batch_concurrency_cap",
                        "error: BATCH_MAX_CONCURRENT_INSTANCES reached",
                        "error: BATCH_MAX_VCPU reached",
                        "error: netlist is broken"):
        failed, out, _ = run_one("bench", rc=1, stderr_text=stderr_text)
        assert failed == 1, stderr_text
        assert out.count("klt sim bench") == 1, f"re-submitted: {out}"


# --- sim_gate_logs --------------------------------------------------------
#
# The log gate is pure text matching over ${OUT}/<corner>/<point>/ngspice.log,
# so the test writes the logs directly. These cases pin the contract the
# runners rely on: an error pattern fails the point, a gmin-recovered singular
# matrix is tolerated only when the bench asks for it, and nothing else about
# a log (exit codes, completion markers) is consulted.

CLEAN_LOG = """Circuit: ** sg13g2 pa bench
Doing analysis at TEMP = 27.000000 and TNOM = 27.000000
No. of Data Rows : 101
"""

GMIN_RECOVERED_LOG = CLEAN_LOG + """Warning: singular matrix:  check nodes net3 and net3
Trying dynamic gmin stepping
Dynamic gmin stepping completed
"""


def gate(logs, args="", corners=None):
    """Run `sim_gate_logs <args>` over {point: text}; return (failed, stderr).

    corners, when given, is the report's corner list: (corner_id, status,
    point) with the point naming the same directory the log was written to, so
    the fixture report references the very logs the test wrote -- one tree,
    like a real collect. Passing it writes report.json and appends
    `--skip-errored-from <report>` to the invocation.
    """
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for point, text in logs.items():
            log = tmp / "out" / point / "ngspice.log"
            log.parent.mkdir(parents=True)
            log.write_text(text)
        if corners is not None:
            report = tmp / "report.json"
            report.write_text(json.dumps({
                "corners": [
                    {"corner_id": cid, "status": st,
                     "artifacts": {"log": str(tmp / "out" / point / "ngspice.log")}}
                    for cid, st, point in corners
                ],
            }))
            args = f"{args} --skip-errored-from {report}".strip()
        body = (
            """
OUT="__TMP__/out"
failed=0
sim_gate_logs __ARGS__
echo "RESULT failed=${failed}"
"""
            .replace("__TMP__", str(tmp))
            .replace("__ARGS__", args)
        )
        return _parse_failed(_run_env(body), allow_exit=True)


def test_a_clean_log_passes_the_gate():
    # No BENCH_COMPLETE marker and no exit code are involved: klt-generated
    # logs carry neither, and this log is what a good corner looks like.
    failed, err = gate({"tt/27c": CLEAN_LOG})
    assert failed == 0, err
    assert "FAILED" not in err


def test_an_error_pattern_fails_the_point_and_names_it():
    failed, err = gate({"tt/27c": CLEAN_LOG + "Timestep too small; time = 1e-12\n"})
    assert failed == 1
    assert "FAILED tt/27c" in err
    assert "ngspice.log" in err


def test_bad_log_in_one_batch_shard_fails_the_gate():
    failed, err = gate({
        "mc_op_stat/job-a/mc0": CLEAN_LOG,
        "mc_op_stat/job-b/mc1": CLEAN_LOG + "Timestep too small\n",
    })
    assert failed == 1
    assert "FAILED mc_op_stat/job-b/mc1" in err


def test_every_error_pattern_fails_a_point():
    for needle in ("Unable to find definition of model npn13G2",
                   "osdi file couldn't be loaded",
                   "Unknown model type bogus",
                   "can't open file: no such file or directory",
                   "Warning: singular matrix: check nodes",
                   "Timestep too small",
                   "convergence problem in dcop",
                   "doAnalyses: iteration limit reached, analysis failed",
                   "Error: unknown subckt"):
        failed, err = gate({"tt/27c": CLEAN_LOG + needle + "\n"})
        assert failed == 1, f"{needle!r} did not fail the gate: {err}"


def test_one_bad_log_fails_the_whole_gate():
    failed, err = gate({
        "tt/27c": CLEAN_LOG,
        "ss/m40c": CLEAN_LOG + "convergence problem\n",
        "ff/125c": CLEAN_LOG,
    })
    assert failed == 1
    assert "FAILED ss/m40c" in err
    assert "FAILED tt/27c" not in err


def test_recovered_gmin_fails_the_gate_by_default():
    failed, err = gate({"tt/27c": GMIN_RECOVERED_LOG})
    assert failed == 1, err
    assert "FAILED tt/27c" in err


def test_recovered_gmin_is_tolerated_only_when_the_bench_asks():
    failed, err = gate({"tt/27c": GMIN_RECOVERED_LOG}, "--tolerate-recovered-gmin")
    assert failed == 0, err


def test_tolerating_recovered_gmin_waives_nothing_else():
    # The filter drops only the "Warning: singular matrix" lines; any other
    # error in the same log still fails the point.
    log = GMIN_RECOVERED_LOG + "Unable to find definition of model npn13G2\n"
    failed, err = gate({"tt/27c": log}, "--tolerate-recovered-gmin")
    assert failed == 1, err
    assert "FAILED tt/27c" in err


def test_an_unrecovered_singular_matrix_fails_even_when_tolerating():
    # No "Dynamic gmin stepping completed" line, so the filter does not apply.
    log = CLEAN_LOG + "Warning: singular matrix:  check nodes net3 and net3\n"
    failed, err = gate({"tt/27c": log}, "--tolerate-recovered-gmin")
    assert failed == 1, err


def test_the_failure_message_names_the_real_log_not_a_filtered_copy():
    # Under --tolerate-recovered-gmin the gate greps a filtered temporary copy;
    # the path it reports must still be the recorded log an operator can open.
    log = GMIN_RECOVERED_LOG + "Timestep too small\n"
    failed, err = gate({"tt/27c": log}, "--tolerate-recovered-gmin")
    assert failed == 1
    assert "see " in err and err.strip().endswith("out/tt/27c/ngspice.log")


def test_an_unknown_option_is_a_usage_error():
    rc, err = gate({"tt/27c": CLEAN_LOG}, "--no-such-flag")
    assert rc == 2, err
    assert "unknown option" in err


def test_a_gate_over_no_logs_is_not_a_failure():
    # An empty OUT means the submit path already failed and reported it; the
    # log gate must not invent a second failure from an unmatched glob.
    failed, err = gate({})
    assert failed == 0, err


# --- sim_gate_logs --skip-errored-from --------------------------------------
#
# The characterization-matrix waiver (issue #173): exactly the logs of corners
# the REPORT grades `status: "error"` skip the gate -- their diagnostics are
# the record's "did not simulate" cells. The statuses come from klt's report,
# never from re-parsing the log text, and nothing else is waived.


BAD_LOG = CLEAN_LOG + "Warning: singular matrix:  check nodes net3 and net3\n"


def test_skip_errored_from_skips_exactly_the_errored_corners_log():
    failed, err = gate(
        {"hot/125c": BAD_LOG, "tt/27c": CLEAN_LOG},
        corners=[("hbt_wcs/0.800V/125C", "error", "hot/125c"),
                 ("hbt_typ/0.800V/27C", "pass", "tt/27c")])
    assert failed == 0, err
    assert "errored corner" in err and "hot/125c" in err


def test_skip_errored_from_waives_nothing_else():
    # A pass-status corner's bad log still fails the gate, and the errored
    # corner's log is not skipped when the report grades it pass.
    failed, err = gate(
        {"hot/125c": BAD_LOG, "tt/27c": BAD_LOG},
        corners=[("hbt_wcs/0.800V/125C", "pass", "hot/125c"),
                 ("hbt_typ/0.800V/27C", "pass", "tt/27c")])
    assert failed == 1, err
    assert "FAILED hot/125c" in err and "FAILED tt/27c" in err


def test_skip_errored_from_with_an_unreadable_report_waives_nothing():
    # A report that cannot be read gates everything: the strict default.
    with tempfile.TemporaryDirectory() as tmp:
        broken = Path(tmp) / "report.json"
        broken.write_text("{not json")
        failed, err = gate({"hot": BAD_LOG},
                           f"--skip-errored-from {broken}")
    assert failed == 1, err


def test_skip_errored_from_needs_a_value():
    rc, err = gate({}, "--skip-errored-from")
    assert rc == 2, err
    assert "needs a value" in err


# --- sim_corner_matrix_check -----------------------------------------------
#
# The `klt corner-matrix` gate: the stub IS klt (its stdout is the verdict the
# test chooses), so what is under test is the gate's own reading of the
# verdict -- and, for the errored-cells case, its cross-check of the verdict
# against the report klt graded (issue #173, 2AMLogic/klayout-tools#7008).

CM_KLT_STUB = """#!/usr/bin/env bash
cat "${VERDICT_JSON}"
exit "${VERDICT_RC:-0}"
"""


def cm_check(mode, verdict, report=None, verdict_rc=0):
    """Run the gate in <mode> with a chosen verdict; return (failed, stdout)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (tmp / "out").mkdir()
        (tmp / "matrix.json").write_text("{}\n")
        verdict_json = tmp / "verdict.json"
        verdict_json.write_text(json.dumps(verdict))
        src = tmp / ("report.json" if report is not None else "request.json")
        if report is not None:
            src.write_text(json.dumps(report))
        else:
            src.write_text("{}\n")
        _write_stub(tmp / "klt-stub", CM_KLT_STUB)
        body = (
            """
OUT="__TMP__/out"
KLT_CMD=("__TMP__/klt-stub")
failed=0
sim_corner_matrix_check __TMP__/matrix.json __MODE__ __SRC__ bench || failed=1
echo "RESULT failed=${failed}"
"""
            .replace("__TMP__", str(tmp))
            .replace("__MODE__", mode)
            .replace("__SRC__", str(src))
        )
        env = dict(os.environ, VERDICT_JSON=str(verdict_json),
                   VERDICT_RC=str(verdict_rc))
        proc = _run_env(body, env)
        failed, _ = _parse_failed(proc)
        return failed, proc.stdout


def _report(corners):
    return {"corners": corners}


ERRORED_CELL = {"corner_id": "hbt_wcs/0.800V/125C", "status": "error"}
PASS_CELL = {"corner_id": "hbt_typ/0.800V/27C", "status": "pass"}


def test_a_complete_verdict_passes():
    failed, out = cm_check("report", {"mode": "report", "matrix_size": 2,
                                      "coverage_complete": True, "complete": True,
                                      "missing": [], "extra": [], "duplicate": []},
                           report=_report([PASS_CELL, ERRORED_CELL]))
    assert failed == 0, out
    assert "covers all 2 declared tuples" in out


def test_the_errored_cells_case_passes_and_cites_the_upstream_gap():
    # klt cannot check a matrix whose cells legitimately fail clean
    # (klayout-tools#7008): not_simulated conflates never-ran with
    # ran-and-errored. The gate accepts the errored-cells case -- missing /
    # extra / duplicate empty AND every not_simulated tuple a corner the
    # report itself grades non-pass -- and says so.
    failed, out = cm_check(
        "report",
        {"mode": "report", "matrix_size": 2, "coverage_complete": False,
         "complete": False, "missing": [], "extra": [], "duplicate": [],
         "not_simulated": ["hbt_wcs/0.800V/125C"]},
        report=_report([PASS_CELL, ERRORED_CELL]),
        verdict_rc=3)
    assert failed == 0, out
    assert "2 declared tuples observed once" in out
    assert "1 errored" in out and "klayout-tools#7008" in out


def test_a_not_simulated_tuple_that_never_ran_still_fails():
    # The cross-check is the whole waiver: a not_simulated entry with no
    # matching non-pass corner in the report is a coverage hole, not an
    # errored cell.
    failed, out = cm_check(
        "report",
        {"mode": "report", "matrix_size": 2, "coverage_complete": False,
         "complete": False, "missing": [], "extra": [], "duplicate": [],
         "not_simulated": ["hbt_wcs/0.800V/125C", "hbt_typ/0.720V/-40C"]},
        report=_report([PASS_CELL, ERRORED_CELL]),
        verdict_rc=3)
    assert failed == 1, out
    assert "CORNER_MATRIX_INCOMPLETE" not in out  # the failure is on stderr


def test_a_missing_or_duplicated_tuple_fails_even_with_errored_cells():
    for verdict in (
        {"mode": "report", "matrix_size": 3, "coverage_complete": False,
         "complete": False, "missing": ["hbt_typ/0.720V/-40C"], "extra": [],
         "duplicate": [], "not_simulated": ["hbt_wcs/0.800V/125C"]},
        {"mode": "report", "matrix_size": 2, "coverage_complete": False,
         "complete": False, "missing": [], "extra": [],
         "duplicate": ["hbt_typ/0.800V/27C"], "not_simulated": []},
    ):
        failed, _ = cm_check("report", verdict,
                             report=_report([PASS_CELL, ERRORED_CELL]),
                             verdict_rc=3)
        assert failed == 1, verdict


@pytest.mark.parametrize("coverage_complete", [True, False])
def test_a_unit_the_fleet_never_ran_fails_whatever_klt_says(coverage_complete):
    # A lost shard's units are listed with status `error`, so klt 0.10.0 can
    # call the coverage complete and the errored-cells cross-check can match.
    lost = dict(ERRORED_CELL, diagnostics=[{"code": "lost_shard"}])
    failed, out = cm_check(
        "report",
        {"mode": "report", "matrix_size": 2,
         "coverage_complete": coverage_complete, "missing": [], "extra": [],
         "duplicate": [], "not_simulated": [lost["corner_id"]]},
        report=_report([PASS_CELL, lost]),
        verdict_rc=0 if coverage_complete else 3)
    assert failed == 1, out
    assert "covers all" not in out


@pytest.mark.parametrize(("report", "expected"), [
    ("ac-stability/corners/20261225-074501-d773475e/ac_stability.report.json", 1),
    ("ac-gain/corners/20261225-073725-d773475e/ac_gain.report.json", 0),
])
def test_the_archived_reports_split_on_unrun_units(report, expected):
    # Stability lost two shards (18 units); gain ran all 27, one errored.
    archived = json.loads((Path(__file__).resolve().parents[1] / report).read_text())
    failed, out = cm_check("report", {"mode": "report", "matrix_size": 27,
                                      "coverage_complete": True},
                           report=archived)
    assert failed == expected, out


def test_request_mode_has_no_errored_cells_waiver():
    # A not-complete request verdict fails; the waiver reads the REPORT's own
    # corner statuses and a request has none.
    failed, _ = cm_check(
        "request",
        {"mode": "request", "matrix_size": 2, "coverage_complete": None,
         "complete": False, "missing": [], "extra": [], "duplicate": [],
         "not_simulated": ["hbt_wcs/0.800V/125C"]},
        verdict_rc=3)
    assert failed == 1


# --- sim_run_ac_bench -----------------------------------------------------
#
# The shared body of the two AC bench runners (sim/ac-gain/run_ac_gain.sh and
# sim/ac-stability/run_ac_stability.sh), which differ only in the bench name.
# These cases pin the gate order the benches' append-only evidence depends on:
# a stale deck stops the bench before it submits, a failed submit or a failed
# corner log stops the record, the `kind` reaches ac_record.py, and records and
# corners land under the calling bench's own directory.
#
# No simulator, PDK or network: `klt`, `gen_dut_benches.py` and `ac_record.py`
# are stubs under a temporary `sim/` tree the test points SIM_DIR at, and
# `sim_resolve_klt` is replaced so nothing is fetched through uvx.

AC_KLT_STUB = """#!/usr/bin/env bash
# Stands in for `klt` for the AC driver: records its argv, writes a per-corner
# ngspice.log under its -o directory, answers the three call shapes the driver
# makes (a --dry-run unit expansion, a corner-matrix verdict, a sim report),
# exits STUB_RC for the full submit; the two preflight calls (dry run, matrix
# check) exit 0 unless STUB_DRY_DUP (a duplicated corner id, which the pinned
# klt refuses at the dry run) / STUB_MATRIX_MISSING (request lacks a tuple) ask
# them to fail.
out=""
prev=""
dry=0
for a in "$@"; do
  [[ "${prev}" == "-o" ]] && out="${a}"
  [[ "${a}" == "--dry-run" ]] && dry=1
  prev="${a}"
done
printf '%s\\n' "$@" >> "${ARGV_LOG}"
if [[ -n "${out}" && -n "${STUB_LOG:-}" ]]; then
  mkdir -p "${out}/tt"
  printf '%s' "${STUB_LOG}" > "${out}/tt/ngspice.log"
fi
if [[ "${1:-}" == "corner-matrix" ]]; then
  if [[ -n "${STUB_MATRIX_MISSING:-}" ]]; then
    printf '{"mode": "request", "matrix_size": 2, "observed_count": 1, "coverage_complete": null, "complete": false, "missing": ["stub/0.720V/-40C"], "extra": [], "duplicate": []}\\n'
    exit 3
  fi
  printf '{"mode": "stub", "matrix_size": 2, "observed_count": 2, "coverage_complete": true, "complete": true, "missing": [], "extra": [], "duplicate": []}\\n'
  exit 0
elif (( dry )); then
  if [[ -n "${STUB_DRY_DUP:-}" ]]; then
    printf '{"error": {"command": "sim", "message": "corner point 6 duplicates point 3 (both resolve to corner_id stub/0.800V/27C)"}}\\n' >&2
    exit 1
  fi
  printf '{"status": "valid", "units": [{"corner_id": "stub/0.800V/27C"}, {"corner_id": "stub/0.720V/-40C"}]}\\n'
  exit 0
else
  printf '{"status": "stub"}\\n'
fi
exit "${STUB_RC:-0}"
"""

GEN_DECK_STUB = """import os
import sys

if os.environ.get("STUB_DECK_STALE"):
    sys.stderr.write("gen_dut_benches.py: committed deck is stale\\n")
    sys.exit(1)
sys.exit(0)
"""

AC_RECORD_STUB = """import os
import sys

with open(os.environ["RECORD_ARGV_LOG"], "w") as fh:
    fh.write("\\n".join(sys.argv[1:]))
print("# stub record")
sys.exit(int(os.environ.get("STUB_RECORD_RC", "0")))
"""


class AcRun:
    """The observable outcome of one `sim_run_ac_bench` invocation.

    Everything is captured eagerly: the sandbox is a TemporaryDirectory that is
    gone by the time a test reads this.
    """

    def __init__(self, proc, argv, record_argv, records, corners, dry_run):
        self.returncode = proc.returncode
        self.stdout = proc.stdout
        self.stderr = proc.stderr
        self.argv = argv                # what the klt stub was called with
        self.record_argv = record_argv  # what ac_record.py was called with
        self._records = records         # {kind: [record file names]}
        self._corners = corners         # {kind: [corner dir names]}
        self._dry_run = dry_run         # {kind: the run's <bench>.dry-run.json}

    def records(self, kind):
        return self._records[kind]

    def corners(self, kind):
        return self._corners[kind]

    def dry_run(self, kind):
        return self._dry_run[kind]


def run_ac(args, dir_kind="gain", rc=0, log=None, stale=False, record_rc=0,
           extra_env=None):
    """Run `sim_run_ac_bench <args>` from sim/ac-<dir_kind>/ against the stubs.

    rc is the klt stub's exit status (0, what a clean `capture_only` run exits);
    log is the ngspice log it writes.
    """
    if log is None:
        log = CLEAN_LOG
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        lib = tmp / "sim" / "lib"
        lib.mkdir(parents=True)
        (lib / "gen_dut_benches.py").write_text(GEN_DECK_STUB)
        (lib / "ac_record.py").write_text(AC_RECORD_STUB)
        bench_dirs = {}
        for kind in ("gain", "stability"):
            d = tmp / "sim" / f"ac-{kind}"
            d.mkdir()
            bench_dirs[kind] = d
        _write_stub(tmp / "klt-stub", AC_KLT_STUB)
        argv_log = tmp / "argv.log"
        argv_log.touch()
        record_argv_log = tmp / "record-argv.log"
        # `set -e` is enabled only after sourcing, so a PDK-less host cannot
        # abort the source before the functions under test are defined -- the
        # runners themselves run the driver under `set -euo pipefail`.
        body = (
            """
SIM_DIR="__TMP__/sim"
REPO_ROOT="__TMP__"
SCRIPT_DIR="__TMP__/sim/ac-__DIR__"
NGSPICE_VERSION="ngspice-stub"
sim_resolve_klt() { KLT_CMD=("__TMP__/klt-stub"); KLT_VERSION="klt-stub"; }
set -e
sim_run_ac_bench __ARGS__
"""
            .replace("__TMP__", str(tmp))
            .replace("__DIR__", dir_kind)
            .replace("__ARGS__", args)
        )
        env = dict(os.environ, STUB_RC=str(rc), STUB_LOG=log,
                   ARGV_LOG=str(argv_log), RECORD_ARGV_LOG=str(record_argv_log),
                   STUB_RECORD_RC=str(record_rc))
        env.pop("STUB_DECK_STALE", None)
        env.update(extra_env or {})
        if stale:
            env["STUB_DECK_STALE"] = "1"
        proc = _run_env(body, env)
        record_argv = (record_argv_log.read_text().splitlines()
                       if record_argv_log.exists() else [])
        # Read the sandbox out before the TemporaryDirectory is removed.
        records = {k: sorted(p.name for p in (d / "records").glob("*.md"))
                   for k, d in bench_dirs.items()}
        corners = {k: sorted(p.name for p in (d / "corners").glob("*")
                             if p.is_dir())
                   for k, d in bench_dirs.items()}
        dry_run = {}
        for k, d in bench_dirs.items():
            manifests = list((d / "corners").glob(f"*/ac_{k}.dry-run.json"))
            try:
                dry_run[k] = (json.loads(manifests[0].read_text())
                              if len(manifests) == 1 else None)
            except ValueError:          # a dry run klt refused writes no manifest
                dry_run[k] = None
        return AcRun(proc, argv_log.read_text().splitlines(), record_argv,
                     records, corners, dry_run)


def test_a_clean_ac_run_writes_one_record():
    # A waveform-only request sets `capture_only`, so a good run exits 0; the
    # corner log is what gates, and the record is written.
    r = run_ac("gain")
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert len(r.records("gain")) == 1, r.stderr
    assert "record " in r.stdout


def test_the_kind_selects_the_request_the_report_and_the_renderer_argument():
    for kind, other in (("gain", "stability"), ("stability", "gain")):
        r = run_ac(kind, dir_kind=kind)
        assert r.returncode == 0, (r.stdout, r.stderr)
        assert f"ac_{kind}.request.json" in r.argv, r.argv
        assert f"ac_{other}.request.json" not in r.argv
        # ac_record.py takes the kind as argv[1] and renders both benches.
        assert r.record_argv[0] == kind, r.record_argv
        assert r.record_argv[-1].endswith(f"ac_{kind}.report.json"), r.record_argv


def test_the_ac_submit_is_one_fleet_run_with_matrix_screens():
    # One real submit (no --backend flag: the host's KLT_SIM_BACKEND decides,
    # batch on the dispatch worker), bracketed by the pre-submit screens (a
    # --dry-run unit expansion and a corner-matrix request check) and the
    # post-run corner-matrix report check.
    r = run_ac("gain")
    assert r.argv.count("--dry-run") == 1, r.argv
    assert r.argv.count("corner-matrix") == 2, r.argv
    assert "--request" in r.argv and "--report" in r.argv
    assert sum(1 for a in r.argv if a.endswith("pvt-matrix.json")) == 2, r.argv
    assert "--backend" not in r.argv
    # Exactly one submit of the request (the dry run expands, it does not run).
    submits = sum(1 for a in r.argv if a == "sim") - 1  # one `sim` is the dry run
    assert submits == 1, f"re-submitted: {r.argv}"
    # The dry run's manifest -- klt's own unit list -- is the run's committed
    # evidence of the check (sim/lib/batch_provenance.py reads its `hosts`).
    assert r.dry_run("gain") == {"status": "valid", "units": [
        {"corner_id": "stub/0.800V/27C"}, {"corner_id": "stub/0.720V/-40C"}]}


def test_a_failing_corner_log_stops_the_record():
    # The whole point of sharing the body: this gate must hold for both benches.
    for kind in ("gain", "stability"):
        r = run_ac(kind, dir_kind=kind,
                   log=CLEAN_LOG + "Timestep too small; time = 1e-12\n")
        assert r.returncode == 1, (kind, r.stdout, r.stderr)
        assert r.records(kind) == [], f"{kind}: record written past a failed gate"
        assert r.record_argv == [], f"{kind}: renderer ran past a failed gate"
        assert "FAILED" in r.stderr


def test_a_failed_submit_stops_the_record():
    # The preflight calls succeed; only the full submit exits 1.
    r = run_ac("gain", rc=1)
    assert r.returncode == 1, (r.stdout, r.stderr)
    assert _full_submits(r.argv) == 1, r.argv
    assert r.records("gain") == []
    assert r.record_argv == []
    assert "klt sim exited 1" in r.stderr


def _full_submits(argv):
    # `sim` appears once per klt sim call (dry run included).
    return sum(1 for a in argv if a == "sim") - argv.count("--dry-run")


def test_a_preflight_rejection_stops_the_runner_before_any_submit():
    # A dry run klt refuses (a duplicated corner id: the pinned client's own
    # check, exited non-zero) or a request missing a matrix tuple
    # (corner-matrix request check) must exit 1 with no full submit and no
    # record render: the backend never sees a rejected request.
    for kind in ("gain", "stability"):
        for knob in ("STUB_DRY_DUP", "STUB_MATRIX_MISSING"):
            r = run_ac(kind, dir_kind=kind, extra_env={knob: "1"})
            assert r.returncode == 1, (kind, knob, r.stdout, r.stderr)
            assert _full_submits(r.argv) == 0, (kind, knob, r.argv)
            assert r.records(kind) == [] and r.record_argv == [], (kind, knob)
            if knob == "STUB_DRY_DUP":
                assert "klt sim --dry-run exited 1" in r.stderr, (kind, r.stderr)
                assert r.dry_run(kind) is None, (kind, knob)
            else:
                assert r.dry_run(kind)["status"] == "valid", (kind, knob)


def test_a_valid_matrix_submits_exactly_once():
    r = run_ac("gain")
    assert r.returncode == 0, (r.stdout, r.stderr)
    assert _full_submits(r.argv) == 1, r.argv


def test_a_stale_deck_stops_the_bench_before_it_submits():
    r = run_ac("gain", stale=True)
    assert r.returncode != 0
    assert r.argv == [], f"klt ran past the staleness gate: {r.argv}"
    assert r.records("gain") == []
    assert "stale" in r.stderr


def test_a_record_render_failure_fails_the_bench():
    r = run_ac("gain", record_rc=1)
    assert r.returncode == 1, (r.stdout, r.stderr)


def test_records_and_corners_land_in_the_calling_bench_directory():
    # sim_begin_record derives OUT and RECORDS_DIR from the caller's
    # SCRIPT_DIR, so each wrapper's evidence stays under its own bench
    # directory even though the body is shared.
    for kind, other in (("gain", "stability"), ("stability", "gain")):
        r = run_ac(kind, dir_kind=kind)
        assert len(r.records(kind)) == 1
        assert len(r.corners(kind)) == 1
        assert r.records(other) == [], f"{kind} wrote into ac-{other}/records"
        assert r.corners(other) == [], f"{kind} wrote into ac-{other}/corners"


def test_an_unknown_kind_is_a_usage_error():
    r = run_ac("psat")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "unknown kind" in r.stderr
    assert r.argv == []


def test_a_missing_kind_is_a_usage_error():
    r = run_ac("")
    assert r.returncode == 2, (r.stdout, r.stderr)
    assert "is required" in r.stderr
    assert r.argv == []


# --- run_psat_sweep.sh --match ----------------------------------------------
#
# The matched Psat runner defers nothing before the submit either: a failed
# preflight (duplicate corner id, request missing a matrix tuple) exits 1 with
# no full `klt sim`. The real script runs in a temporary tree whose sim/env.sh
# sources the real one and then replaces only the PDK/numpy/klt-resolution
# preflights, so the real dry-run and matrix-check functions are exercised.

PSAT_SH = ENV_SH.parent / "psat-sweep" / "run_psat_sweep.sh"


def run_psat_match(extra_env=None):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bench = tmp / "sim" / "psat-sweep"
        (tmp / "sim" / "lib").mkdir(parents=True)
        (tmp / "design" / "netlist").mkdir(parents=True)
        bench.mkdir()
        (tmp / "sim" / "lib" / "gen_dut_benches.py").write_text(GEN_DECK_STUB)
        (tmp / "design" / "netlist" / "sg13g2-pa.spice").write_text("* dut\n")
        for name in ("psat_sweep_match.spice", "psat_sweep_match.request.json",
                     "psat_sweep_match.pvt-matrix.json"):
            (bench / name).write_text("{}\n")
        (tmp / "sim" / "pvt-matrix.json").write_text("{}\n")
        shutil.copy(PSAT_SH, bench / "run_psat_sweep.sh")
        _write_stub(tmp / "klt-stub", AC_KLT_STUB)
        (tmp / "sim" / "env.sh").write_text(
            f'''source "{ENV_SH}"
SIM_DIR="{tmp}/sim"; REPO_ROOT="{tmp}"; SIM_PDK_PROVENANCE_JSON=""
sim_require_pdk() {{ SIM_SCRIPT_NAME="$1"; NGSPICE_VERSION=stub; }}
sim_require_numpy() {{ :; }}
sim_resolve_klt() {{ KLT_CMD=("{tmp}/klt-stub"); KLT_VERSION=klt-stub; }}
''')
        argv_log = tmp / "argv.log"
        argv_log.touch()
        env = dict(os.environ, ARGV_LOG=str(argv_log), STUB_LOG=CLEAN_LOG,
                   RECORD_ARGV_LOG=str(tmp / "rec.log"))
        env.update(extra_env or {})
        proc = subprocess.run(["bash", str(bench / "run_psat_sweep.sh"), "--match"],
                              capture_output=True, text=True, env=env, timeout=120)
        records = sorted(p.name for p in (bench / "records").glob("*.md")) \
            if (bench / "records").exists() else []
        return proc, argv_log.read_text().splitlines(), records


def test_a_psat_match_preflight_rejection_stops_before_any_submit():
    for knob in ("STUB_DRY_DUP", "STUB_MATRIX_MISSING"):
        proc, argv, records = run_psat_match({knob: "1"})
        assert proc.returncode == 1, (knob, proc.stdout, proc.stderr)
        assert _full_submits(argv) == 0, (knob, argv)
        assert records == [], knob


def test_a_valid_psat_match_matrix_submits_exactly_once():
    proc, argv, _ = run_psat_match()
    # The renderer (psat_record.py) is not stubbed, so the run may fail at the
    # record step; the claim here is the submit count and that it got that far.
    assert _full_submits(argv) == 1, (argv, proc.stderr)


def run_psat_bare(*runner_args, extra_env=None):
    # The bare variant of the same runner, in the same temporary tree: strict
    # sim_run_one path, no matrix screens.
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bench = tmp / "sim" / "psat-sweep"
        (tmp / "sim" / "lib").mkdir(parents=True)
        (tmp / "design" / "netlist").mkdir(parents=True)
        bench.mkdir()
        (tmp / "sim" / "lib" / "gen_dut_benches.py").write_text(GEN_DECK_STUB)
        (tmp / "design" / "netlist" / "sg13g2-pa.spice").write_text("* dut\n")
        for name in ("psat_sweep.spice", "psat_sweep.request.json"):
            (bench / name).write_text("{}\n")
        shutil.copy(PSAT_SH, bench / "run_psat_sweep.sh")
        _write_stub(tmp / "klt-stub", AC_KLT_STUB)
        (tmp / "sim" / "env.sh").write_text(
            f'''source "{ENV_SH}"
SIM_DIR="{tmp}/sim"; REPO_ROOT="{tmp}"; SIM_PDK_PROVENANCE_JSON=""
sim_require_pdk() {{ SIM_SCRIPT_NAME="$1"; NGSPICE_VERSION=stub; }}
sim_require_numpy() {{ :; }}
sim_resolve_klt() {{ KLT_CMD=("{tmp}/klt-stub"); KLT_VERSION=klt-stub; }}
''')
        argv_log = tmp / "argv.log"
        argv_log.touch()
        env = dict(os.environ, ARGV_LOG=str(argv_log), STUB_LOG=CLEAN_LOG,
                   RECORD_ARGV_LOG=str(tmp / "rec.log"))
        env.update(extra_env or {})
        proc = subprocess.run(["bash", str(bench / "run_psat_sweep.sh"), *runner_args],
                              capture_output=True, text=True, env=env, timeout=120)
        return proc, argv_log.read_text().splitlines()


def test_a_bare_psat_capacity_wait_reaches_the_one_submit():
    proc, argv = run_psat_bare("--wait-for-capacity", "2100")
    submits = [i for i in range(len(argv) - 1) if argv[i] == "sim"]
    assert len(submits) == 1, argv
    i = submits[0]
    assert argv[i:] == ["sim", "--format", "json", "-o", argv[i + 4],
                        "--wait-for-capacity", "2100", "psat_sweep.request.json"], argv


def test_the_bare_psat_runner_without_a_wait_submits_as_before():
    _, argv = run_psat_bare()
    submits = [i for i in range(len(argv) - 1) if argv[i] == "sim"]
    assert len(submits) == 1, argv
    i = submits[0]
    assert argv[i:] == ["sim", "--format", "json", "-o", argv[i + 4],
                        "psat_sweep.request.json"], argv


def test_a_bare_psat_runner_rejects_a_bad_wait_or_unknown_argument():
    for args in (["--wait-for-capacity"], ["--wait-for-capacity", "600s"],
                 ["--wait-for-capacity", "600", "--match"], ["--wait", "600"]):
        proc, argv = run_psat_bare(*args)
        assert proc.returncode == 2, (args, proc.stdout, proc.stderr)
        assert argv == [], (args, argv)
        assert "run_psat_sweep.sh:" in proc.stderr, (args, proc.stderr)


def _klt_gate_order(argv):
    # Where each matrix-bench gate sits in the flat klt argv log: the dry run,
    # the request check, the single full submit, the report check.
    submits = [i for i in range(len(argv) - 1)
               if argv[i] == "sim" and argv[i + 1] != "--dry-run"]
    assert len(submits) == 1, argv
    return argv.index("--dry-run"), argv.index("--request"), submits[0], argv.index("--report")


def test_both_matrix_runners_issue_the_shared_gate_sequence_in_order():
    # sim_run_matrix_bench is the one sequence behind the AC benches and the
    # matched Psat bench: dry-run screen, request check, the single submit,
    # report check -- in that order whichever runner enters it -- and each
    # runner's own declared matrix is the one both checks read.
    for runner, argv, matrix in (
            ("ac", run_ac("gain").argv, "pvt-matrix.json"),
            ("psat", run_psat_match()[1], "psat_sweep_match.pvt-matrix.json")):
        order = _klt_gate_order(argv)
        assert order == tuple(sorted(order)), (runner, order, argv)
        assert sum(1 for a in argv if a.endswith("/" + matrix)) == 2, (runner, argv)


# --- run_psat_trial.sh --------------------------------------------------------
#
# The bare sweep's trial corner (operator ruling of 2026-12-24 on #202) is one
# submit whose whole product is a verdict: did the unit finish inside the sweep's
# per-unit timeout. The real script runs in a temporary tree whose sim/env.sh
# sources the real one and replaces the PDK and klt preflights, so the real
# sim_begin_record, sim_run_one and sim_gate_logs are exercised; the fake `klt`
# prints the one-corner report the verdict is read from and leaves the artifacts
# a real collect leaves.

PSAT_TRIAL_SH = ENV_SH.parent / "psat-sweep" / "run_psat_trial.sh"

TRIAL_KLT_STUB = """#!/usr/bin/env bash
# Stands in for `klt sim`: records its argv, writes the corner artifacts under -o,
# prints a one-corner report, exits TRIAL_KLT_RC.
printf '%s\\n' "$@" >> "${ARGV_LOG}"
out=""; prev=""
for a in "$@"; do [ "$prev" = "-o" ] && out="$a"; prev="$a"; done
corner_dir="${out}/hbt_typ_vamp0p796_vcc0p800V_27C"
mkdir -p "${corner_dir}"
printf 'Circuit: stub\\n' > "${corner_dir}/ngspice.log"
printf 'raw' > "${corner_dir}/waveform.raw"
[ -z "${TRIAL_NO_REPORT:-}" ] || exit "${TRIAL_KLT_RC:-0}"
python3 - <<'PY'
import json
import os

runtime = os.environ.get("TRIAL_RUNTIME")
corner = {"corner_id": "hbt_typ/vamp=0.796214341_vcc=0.800V/27C",
          "status": os.environ.get("TRIAL_STATUS", "pass"),
          "runtime_s": float(runtime) if runtime else None,
          "engine_exit_code": 0 if runtime else None}
if not runtime:
    corner["diagnostics"] = [{"code": "timeout"}]
report = {"status": os.environ.get("TRIAL_REPORT_STATUS", "pass"), "corner_count": 1,
          "corners": [corner],
          "environment": {"remote": {
              "job_id": "klt-sim-stub", "instance_type": "m6i.4xlarge", "lifecycle": "spot",
              "state": "done", "exit_code": "0", "elapsed_seconds": 123,
              "job_ceiling": {"image_profile": "simlong", "job_bound_s": 7200.0,
                              "max_job_seconds": 7200.0,
                              "max_job_seconds_source": "fleet_config"}}}}
print(json.dumps(report))
PY
exit "${TRIAL_KLT_RC:-0}"
"""


def run_psat_trial(extra_env=None, runner_args=()):
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        bench = tmp / "sim" / "psat-sweep"
        (tmp / "sim" / "lib").mkdir(parents=True)
        (tmp / "design" / "netlist").mkdir(parents=True)
        bench.mkdir()
        (tmp / "sim" / "lib" / "gen_dut_benches.py").write_text(GEN_DECK_STUB)
        (tmp / "design" / "netlist" / "sg13g2-pa.spice").write_text("* dut\n")
        (bench / "psat_sweep_trial.request.json").write_text('{"options": {"timeout_s": 7080}}\n')
        shutil.copy(PSAT_TRIAL_SH, bench / "run_psat_trial.sh")
        _write_stub(tmp / "klt-stub", TRIAL_KLT_STUB)
        (tmp / "sim" / "env.sh").write_text(
            f'''source "{ENV_SH}"
SIM_DIR="{tmp}/sim"; REPO_ROOT="{tmp}"; SIM_PDK_PROVENANCE_JSON=""
sim_require_pdk() {{ SIM_SCRIPT_NAME="$1"; NGSPICE_VERSION=stub; }}
sim_resolve_klt() {{ KLT_CMD=("{tmp}/klt-stub"); KLT_VERSION=klt-stub; }}
''')
        argv_log = tmp / "argv.log"
        argv_log.touch()
        env = dict(os.environ, ARGV_LOG=str(argv_log))
        env.update(extra_env or {})
        proc = subprocess.run(["bash", str(bench / "run_psat_trial.sh"), *runner_args],
                              capture_output=True, text=True, env=env, timeout=120)
        argv = argv_log.read_text().splitlines()
        corners = bench / "corners"
        runs = sorted(p.name for p in corners.glob("*-trial")) if corners.exists() else []
        kept = sorted(str(p.relative_to(corners)) for p in corners.glob("*-trial/**/*")
                      if p.is_file()) if runs else []
        return proc, argv, runs, kept


def _trial_submits(argv):
    return [i for i in range(len(argv) - 1) if argv[i] == "sim"]


def test_a_trial_corner_inside_the_timeout_fits_and_is_submitted_once():
    proc, argv, runs, kept = run_psat_trial({"TRIAL_RUNTIME": "1234.5"})
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "runtime 1234.5 s of the 7080 s per-unit timeout -> FITS" in proc.stdout
    assert "image profile simlong" in proc.stdout and "m6i.4xlarge" in proc.stdout
    # One submit, and the request carries the backend and the capacity wait itself.
    submits = _trial_submits(argv)
    assert len(submits) == 1, argv
    i = submits[0]
    assert argv[i:] == ["sim", "--format", "json", "-o", argv[i + 4],
                        "psat_sweep_trial.request.json"]
    assert len(runs) == 1 and runs[0].endswith("-trial"), runs
    # The report and the corner's log are kept; the waveform is not.
    assert any(k.endswith("/psat_sweep_trial.report.json") for k in kept), kept
    assert any(k.endswith("/ngspice.log") for k in kept), kept
    assert not any("waveform.raw" in k for k in kept), kept


def test_a_trial_corner_past_the_timeout_does_not_fit():
    proc, argv, _, _ = run_psat_trial({"TRIAL_RUNTIME": "7081"})
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert "DOES NOT FIT" in proc.stdout
    assert len(_trial_submits(argv)) == 1, argv


def test_a_trial_corner_killed_by_the_timeout_is_reported_and_not_retried():
    # klt exits nonzero and its report carries no runtime: the same verdict, and
    # the runner neither resubmits nor falls back to a local run.
    proc, argv, _, _ = run_psat_trial({"TRIAL_STATUS": "error", "TRIAL_REPORT_STATUS": "error",
                                       "TRIAL_KLT_RC": "1"})
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert "DOES NOT FIT" in proc.stdout and "timeout" in proc.stdout
    assert "klt sim exited 1" in proc.stderr
    assert len(_trial_submits(argv)) == 1, argv


def test_a_trial_submit_that_produced_no_report_fails_by_name():
    # A refused launch: klt's error is on stderr and the report is empty.
    proc, argv, _, _ = run_psat_trial({"TRIAL_KLT_RC": "1", "TRIAL_NO_REPORT": "1"})
    assert proc.returncode == 1, (proc.stdout, proc.stderr)
    assert "no readable report" in proc.stderr
    assert len(_trial_submits(argv)) == 1, argv


def test_a_stale_deck_stops_the_trial_before_it_submits():
    proc, argv, runs, _ = run_psat_trial({"STUB_DECK_STALE": "1"})
    assert proc.returncode != 0
    assert argv == [] and runs == [], (argv, runs)
    assert "stale" in proc.stderr


def test_the_trial_verdict_is_inclusive_at_the_timeout():
    # The per-unit timeout is a bound a unit may use in full: equal fits, and a
    # fraction of a second more does not.
    for runtime, verdict, rc in (("7080", "FITS", 0), ("7080.5", "DOES NOT FIT", 1)):
        proc, _, _, _ = run_psat_trial({"TRIAL_RUNTIME": runtime})
        assert proc.returncode == rc, (runtime, proc.stdout, proc.stderr)
        assert f"-> {verdict}" in proc.stdout


def test_a_longer_capacity_wait_is_passed_to_the_one_submit():
    # A fleet over its vCPU budget outlasts the request's 600 s; the operator's
    # wait is klt's own --wait-for-capacity, which overrides the request's
    # batch.capacity_wait_s inside the same single submit. The verdict, the kept
    # artifacts and the submit count do not change with it.
    proc, argv, runs, kept = run_psat_trial({"TRIAL_RUNTIME": "1234.5"},
                                           runner_args=["--wait-for-capacity", "2400"])
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "runtime 1234.5 s of the 7080 s per-unit timeout -> FITS" in proc.stdout
    submits = _trial_submits(argv)
    assert len(submits) == 1, argv
    i = submits[0]
    assert argv[i:] == ["sim", "--format", "json", "-o", argv[i + 4],
                        "--wait-for-capacity", "2400", "psat_sweep_trial.request.json"]
    assert len(runs) == 1 and runs[0].endswith("-trial"), runs
    assert any(k.endswith("/psat_sweep_trial.report.json") for k in kept), kept
    assert not any("waveform.raw" in k for k in kept), kept


def test_a_bad_capacity_wait_or_an_unknown_argument_is_a_usage_error():
    # Nothing is submitted on a malformed wait, and a value is never guessed.
    for args in (["--wait-for-capacity"], ["--wait-for-capacity", "600s"],
                 ["--wait-for-capacity", "-1"], ["--wait-for-capacity", "600", "extra"],
                 ["--wait", "600"], ["600"]):
        proc, argv, runs, _ = run_psat_trial({"TRIAL_RUNTIME": "1"}, runner_args=args)
        assert proc.returncode == 2, (args, proc.stdout, proc.stderr)
        assert argv == [] and runs == [], (args, argv, runs)
        assert "run_psat_trial.sh:" in proc.stderr, (args, proc.stderr)
    proc, argv, _, _ = run_psat_trial({"TRIAL_RUNTIME": "1"},
                                      runner_args=["--wait-for-capacity", "0"])
    # 0 is klt's own "one attempt": a valid budget, not a usage error.
    assert proc.returncode == 0, (proc.stdout, proc.stderr)
    assert "--wait-for-capacity" in argv and "0" in argv, argv
