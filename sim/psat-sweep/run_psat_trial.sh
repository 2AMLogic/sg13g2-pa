#!/usr/bin/env bash
# run_psat_trial.sh -- the bare Psat sweep's trial corner: one drive point first,
# before the 72-corner sweep (operator ruling of 2026-12-24 on #202).
#
#   scripts/setup-env.sh && sim/psat-sweep/run_psat_trial.sh
#
# Submits the committed trial request (sim/lib/gen_dut_benches.py `psat_trial_request`:
# the bare sweep's top drive point alone, as one `simlong` job under the sweep's own
# deck, options and per-unit timeout) to the batch fleet, and prints the unit's
# measured runtime against that timeout. The sweep is run only once this fits; a
# corner that does not fit is reported as such and nothing else is launched.
#
# The artifacts land under corners/<id>-trial/ beside every run's, append-only: the
# report, the submit stderr and the corner's log. No record is rendered, because one
# drive point is not a sweep. One `klt sim` request, submitted once -- the capacity
# wait is the request's batch.capacity_wait_s, and a refusal that outlasts it is
# reported, never rerun locally. Needs python3.
#   run_psat_trial.sh --wait-for-capacity SECONDS
# waits longer than the request's 600 s, for a fleet that is over its vCPU
# budget: klt re-launches the same job with backoff inside the one submit, and a
# refusal that outlasts the longer budget is reported the same way.
# Exit codes: 0 the corner ran inside its timeout; 1 the run failed or the corner did
# not finish inside it (the report says which); 2 a bad argument; 3 preflight failed;
# 4 id collision.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BENCH="psat_sweep_trial"
WAIT_ARGS=()
case "${1:-}" in
  "") ;;
  --wait-for-capacity)
    [[ $# == 2 && "${2:-}" =~ ^[0-9]+$ ]] \
      || { echo "run_psat_trial.sh: --wait-for-capacity requires a whole number of seconds" >&2; exit 2; }
    WAIT_ARGS=(--wait-for-capacity "$2") ;;
  *) echo "run_psat_trial.sh: unknown argument '$1' (want --wait-for-capacity SECONDS or nothing)" >&2; exit 2 ;;
esac
# shellcheck source=../env.sh
source "${SCRIPT_DIR}/../env.sh"
sim_require_pdk run_psat_trial.sh --dut-passives
sim_resolve_klt

# The trial borrows the bare deck verbatim; a drifted deck would time a stale DUT.
python3 -I "${SCRIPT_DIR}/../lib/gen_dut_benches.py" --check

sim_begin_record --suffix "-trial" --pathspec sim --pathspec design \
    --pathspec ':!sim/psat-sweep/records' --pathspec ':!sim/psat-sweep/corners'
failed=0
sim_run_one "${BENCH}" ${WAIT_ARGS[@]+"${WAIT_ARGS[@]}"}
sim_gate_logs
# The waveform is large and regenerable; the report, the stderr and the log are kept.
find "${OUT}" -name 'waveform.raw' -delete -o -name 'waveform.raw.json' -delete
# The measurement the ruling asks for, read from klt's own report.
python3 -I - "${OUT}/${BENCH}.report.json" "${SCRIPT_DIR}/${BENCH}.request.json" \
    "${SIM_SCRIPT_NAME}" <<'PY' || failed=1
import json
import sys

report, request, name = sys.argv[1:4]
try:
    with open(report) as fh:
        rep = json.load(fh)
    with open(request) as fh:
        req = json.load(fh)
except (OSError, ValueError) as exc:
    print(f"{name}: no readable report at {report} ({exc})", file=sys.stderr)
    sys.exit(1)
timeout = req["options"]["timeout_s"]
remote = rep.get("environment", {}).get("remote") or {}
ceiling = remote.get("job_ceiling") or {}
corners = rep.get("corners") or []
ok = rep.get("status") == "pass" and len(corners) == 1
for c in corners:
    runtime = c.get("runtime_s")
    fit = c.get("status") == "pass" and c.get("engine_exit_code") == 0 \
        and runtime is not None and runtime <= timeout
    ok = ok and fit
    print(f"{name}: {c.get('corner_id')}: status {c.get('status')}, engine exit "
          f"{c.get('engine_exit_code')}, runtime {runtime} s of the {timeout} s per-unit "
          f"timeout -> {'FITS' if fit else 'DOES NOT FIT'}"
          + (f"; diagnostics: {json.dumps(c.get('diagnostics'))}" if c.get("diagnostics") else ""))
print(f"{name}: image profile {ceiling.get('image_profile')}, job bound {ceiling.get('job_bound_s')} s "
      f"of a {ceiling.get('max_job_seconds')} s ceiling ({ceiling.get('max_job_seconds_source')}); "
      f"fleet job {remote.get('job_id')} on {remote.get('instance_type')} ({remote.get('lifecycle')}): "
      f"state {remote.get('state')}, exit {remote.get('exit_code')}, job elapsed "
      f"{remote.get('elapsed_seconds')} s")
if not corners:
    print(f"{name}: the report carries no corner (status {rep.get('status')}); see the submit stderr",
          file=sys.stderr)
sys.exit(0 if ok else 1)
PY
echo "run_psat_trial.sh: artifacts ${OUT}"
(( failed == 0 )) || exit 1
