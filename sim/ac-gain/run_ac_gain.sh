#!/usr/bin/env bash
# run_ac_gain.sh -- ac-gain bench: S21 / S11 / S22 over the band (simulated evidence, not a result).
#
#   scripts/setup-env.sh && sim/ac-gain/run_ac_gain.sh
#
# One `klt sim` request over the full 27-cell PVT matrix, never one nominal cell:
# the backend is the host's (KLT_SIM_BACKEND=batch: the batch fleet). The DUT
# benches table in ../README.md, the `ac-gain/` row, describes this command.
# Exit codes: 0 ok; 1 the run or the record failed; 3 preflight failed; 4 id collision.
#
# The body is `sim_run_ac_bench` in ../env.sh, shared with the ac-stability
# bench -- the two differ only in the bench name. This file stays the bench's
# own entry point: attest/item9.json pins it as the cold-start argv.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=../env.sh
source "${SCRIPT_DIR}/../env.sh"
sim_require_pdk run_ac_gain.sh --dut-passives
sim_require_numpy
sim_run_ac_bench gain
