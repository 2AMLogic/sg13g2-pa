#!/usr/bin/env bash
# run_psat_sweep.sh -- psat-sweep bench: Psat / P1dB / PAE / device stress from a transient
# drive sweep (simulated evidence, not a result).
#
#   scripts/setup-env.sh && sim/psat-sweep/run_psat_sweep.sh
#   scripts/setup-env.sh && sim/psat-sweep/run_psat_sweep.sh --match
#
# Use --candidate "description of the design change" for a matched candidate run.
# Its description and exact inputs travel with the record.
#
# --match runs the `match` bench variant instead of the default `bare` one: the same
# sweep, but through an IDEAL, LOSSLESS off-chip output match between RFOUT (the stated
# chip boundary) and the 50 ohm load, so the collector sees the load-line resistance the
# array was sized for instead of a flat 50 ohm. Its record is suffixed `-match`
# (sim_begin_record --suffix, the same mechanism known-answer/run.sh --wrong-load uses)
# so it can never overwrite or be mistaken for a bare-deck record. Both decks are
# committed and both are byte-compared by gen_dut_benches.py --check. The two are NOT
# comparable results: the matched deck changes the harmonic terminations, which
# spec/target-spec.md forbids comparing P_out or PAE across -- psat_record.py prints
# that caveat into the matched record from the bench declaration.
#
# The sweep is one `klt sim` request with one corner per drive point
# (corners.supply_v sets the source amplitude), i.e. a grid: on the dispatch worker
# KLT_SIM_BACKEND=batch sends it to the Spot batch fleet, and the request's
# batch.capacity_wait_s (600) makes klt wait for capacity instead of failing. That
# wait is klt's own and the request is the only place it is set. A submit that still
# fails is reported and never rerun locally; no `ngspice -b` loop is launched here.
# Needs python3 + numpy. Writes the append-only records/<timestamp>-<sha>.{md,json} and the klt
# artifacts under corners/<id>/.
# Exit codes: 0 ok; 1 a run or the record failed; 2 a bad argument; 3 preflight failed;
# 4 id collision.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The bench variant, and with it the deck, the request, the drive grid, the extraction
# nodes and the record's load/termination prose -- all declared in
# sim/lib/gen_dut_benches.py `psat_bench`, never duplicated here.
VARIANT=bare
SUFFIX=""
case "${1:-}" in
  "") ;;
  --match)
    [[ $# == 1 ]] || { echo "--match takes no additional arguments" >&2; exit 2; }
    VARIANT=match; SUFFIX="-match" ;;
  --candidate)
    [[ $# == 2 && -n "${2:-}" ]] || { echo "--candidate requires a description" >&2; exit 2; }
    VARIANT=match; SUFFIX="-match" ;;
  *) echo "run_psat_sweep.sh: unknown argument '$1' (want --match, --candidate DESCRIPTION or nothing)" >&2; exit 2 ;;
esac
BENCH="psat_sweep"
[[ "${VARIANT}" == bare ]] || BENCH="psat_sweep_match"
# shellcheck source=../env.sh
source "${SCRIPT_DIR}/../env.sh"
sim_require_pdk run_psat_sweep.sh
sim_require_numpy
sim_resolve_klt

# The deck must match the DUT netlist. (The extractor's known-answer record,
# sim/known-answer/records/, is the gate before any DUT record and is not re-run here.)
python3 -I "${SCRIPT_DIR}/../lib/gen_dut_benches.py" --check

sim_begin_record --suffix "${SUFFIX}" --pathspec sim --pathspec design --pathspec ':!sim/psat-sweep/records' --pathspec ':!sim/psat-sweep/corners'
failed=0
# The matched variant is the PVT-matrix bench (issue #173): screen the per-unit
# corner ids (klt collapses close supply values, klayout-tools#5870) and check
# the request against the declared drive-crossed matrix BEFORE the submit (a
# failure exits here, before dispatch), and
# the finished report against it after. The bare variant stays nominal-only
# (no declared matrix; its cold start is the item-9 run).
if [[ "${VARIANT}" == match ]]; then
  mkdir "${OUT}/inputs"
  cp "${SCRIPT_DIR}/${BENCH}.spice" "${REPO_ROOT}/design/netlist/sg13g2-pa.spice" "${OUT}/inputs/"
  if [[ "$1" == --candidate ]]; then
    printf '%s\n' "$2" > "${OUT}/inputs/candidate.txt"
  fi
  sim_dry_run_corner_ids "${BENCH}" || exit 1
  sim_corner_matrix_check "${SCRIPT_DIR}/psat_sweep_match.pvt-matrix.json" request \
      "${SCRIPT_DIR}/${BENCH}.request.json" "${BENCH}" || exit 1
fi
# The corner statuses gate (psat_record.py, sim_gate_logs). sim_run_one submits
# once -- the capacity wait is the request's batch.capacity_wait_s -- never
# reruns locally, and sets failed=1 rather than exiting, so the gate below is
# what stops the record. (--capacity-retries is a --batch-set-only flag at the
# pinned klt 0.9.0; the single-request wait above is the mechanism this repo
# pins, see sim/README.md "Running grids".) The matched variant is the PVT
# characterization bench (issue #173): corners that errored are RECORDED as
# cells that did not simulate (a finding, not a reason to narrow the box), so
# its klt exit 4 is waived and exactly the report's errored-corner logs skip
# the log gate; the bare variant stays strict.
if [[ "${VARIANT}" == match ]]; then
  sim_run_one "${BENCH}" --allow-errored-corners
  sim_gate_logs --skip-errored-from "${OUT}/${BENCH}.report.json"
else
  sim_run_one "${BENCH}"
  sim_gate_logs
fi
if [[ "${VARIANT}" == match ]]; then
  sim_corner_matrix_check "${SCRIPT_DIR}/psat_sweep_match.pvt-matrix.json" report \
      "${OUT}/${BENCH}.report.json" "${BENCH}" || failed=1
fi
(( failed == 0 )) || exit 1

REC="${RECORDS_DIR}/${RECORD_ID}.md"
python3 -I "${SCRIPT_DIR}/psat_record.py" "${VARIANT}" "${RECORD_ID}" "${REPO_GIT_SHA}" "${DIRTY}" \
  "${KLT_VERSION}" "${NGSPICE_VERSION}" "${OUT}/${BENCH}.report.json" \
  "${RECORDS_DIR}/${RECORD_ID}.json" > "${REC}" || exit 1
# The waveforms are large (tens of MB per drive point) and regenerable; the reports, logs and the
# record's JSON are kept, the raw traces are not.
find "${OUT}" -name 'waveform.raw' -delete -o -name 'waveform.raw.json' -delete
echo "run_psat_sweep.sh: record ${REC}"
