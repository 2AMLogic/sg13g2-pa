#!/usr/bin/env python3
"""Generate the DUT bench decks and `klt sim` requests (T1 item 9 benches).

    python3 -I sim/lib/gen_dut_benches.py            # (re)write the committed decks
    python3 -I sim/lib/gen_dut_benches.py --check    # fail if a committed deck is stale

Any other argument is a usage error (exit 2) and writes nothing; the shared driver
in ``bench_gen.py`` says why.

Writes, for the DUT `design/netlist/sg13g2-pa.spice` (`.subckt sg13g2-pa RFIN
RFOUT VCC GND`):

* ``sim/psat-sweep/psat_sweep.{spice,request.json}``  transient drive sweep
* ``sim/psat-sweep/psat_sweep_match.{spice,request.json}`` the same sweep through an
  ideal off-chip output match (``match`` variant; see ``psat_bench``), drive grid
  crossed with the declared PVT matrix
* ``sim/ac-gain/ac_gain.{spice,request.json}``        S-parameters over the band
* ``sim/ac-stability/ac_stability.{spice,request.json}`` S-parameters 10 MHz-30 GHz
* ``sim/pvt-matrix.json`` + ``sim/psat-sweep/psat_sweep_match.pvt-matrix.json``
  the declared PVT matrix (27 cells; the latter crossed with the drive grid)
  for ``klt corner-matrix check``

The DUT netlist is **inlined verbatim** into each deck (klt sim owns the
`.control` block, and an `.include` path would be resolved against an unknown
working directory), behind a header that records its sha256. ``--check``
recomputes that hash from the netlist on disk and byte-compares every generated
file, so a netlist change that is not regenerated fails loudly instead of
silently benching a stale copy.

The bench facts a record must restate -- ``F0_HZ``, ``RS_OHM``, ``RL_OHM``, the
nominal cell (``PROCESS_NOM``, ``TEMP_NOM_C``, ``VCC_NOM_V``), the declared PVT
matrix (``PVT_PROCESS_SECTIONS`` x ``PVT_TEMP_C`` x ``PVT_VCC_V``) and the DUT's
output array via ``output_array()`` -- are declared (or derived from the
netlist) here once; the reducers import them rather than keeping their own
copies. The two psat variants differ in more than a filename (load, harmonic
terminations, and which nodes carry the load power and the chip-boundary
current), so every one of those facts is declared in ``psat_bench(variant)``
and read from there by ``psat_record.py``: a deck whose extraction nodes moved
cannot leave a record quoting the other variant's labels.

The AC requests and the matched psat request declare the full PVT matrix (27
cells, T1 item 5); the committed ``sim/pvt-matrix.json`` and
``sim/psat-sweep/psat_sweep_match.pvt-matrix.json`` are the same declaration
in the two shapes ``klt corner-matrix`` checks requests and reports against.
The bare psat request stays at the nominal cell -- the ratified large-signal
rows are judged on the matched bench, whose harmonic terminations make the
bare deck's P_out/PAE not comparable with it.

The parts that are not specific to this DUT -- the pinned PDK name and corner-library
path, the host's capacity wait, the request skeleton and the write/``--check`` driver
-- live once in ``sim/lib/bench_gen.py``, shared with
``sim/device-npn13g2/gen_bench.py``.

Nothing here is a result; the decks are simulated benches. Of the DUT's output
network only ``Lchoke`` is an ideal passive; ``Cblock``, ``Cin`` and ``Rb`` are
PDK devices (decision record 0008), and every bench says so.
"""
import hashlib
import json
import collections
import math
import os
import pathlib
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
# The PDK constants, the request skeleton and the strict write/--check driver live
# once in sim/lib/bench_gen.py, shared with sim/device-npn13g2/gen_bench.py; never
# retype the corner-library path or the capacity wait here.
import bench_gen  # noqa: E402
from units import dbm  # noqa: E402

REPO = pathlib.Path(__file__).resolve().parents[2]
NETLIST = REPO / "design" / "netlist" / "sg13g2-pa.spice"

F0_HZ = 2.44175e9           # band centre (spec: Band row)
BAND_LO_HZ = 2.4e9
BAND_HI_HZ = 2.4835e9
RS_OHM = 50.0
RL_OHM = 50.0
VCC_NOM_V = 0.8             # DR 0003 (PROPOSED) nominal; the Supply row is DRAFT
PROCESS_NOM = "hbt_typ"
TEMP_NOM_C = 27

# --- The PVT corner matrix (spec "PVT corner box"; T1 item 5, issue #173) ---
#
# The 27 cells the grid benches cover: the three HBT sections of the pinned
# corner library x the spec's three ambient temperatures x the Supply row's
# +/-10 %. This triple is THE declaration -- the request axes, the committed
# matrix files `sim/pvt-matrix.json` and
# `sim/psat-sweep/psat_sweep_match.pvt-matrix.json`, and every matrix record
# derive from it, never from a second list. The Supply row is DRAFT (DR 0003
# PROPOSED), so every result off this matrix is provisional by construction.
PVT_PROCESS_SECTIONS = ("hbt_typ", "hbt_bcs", "hbt_wcs")
PVT_TEMP_C = (-40.0, 27.0, 125.0)
PVT_VCC_V = (round(0.9 * VCC_NOM_V, 3), float(VCC_NOM_V), round(1.1 * VCC_NOM_V, 3))
# The two committed matrix files: the 27-cell box (the small-signal benches'
# shape) and its drive-crossed expansion (the matched psat bench's shape --
# one full drive sweep per cell).
PVT_MATRIX_REL = "sim/pvt-matrix.json"
PSAT_MATCH_MATRIX_REL = "sim/psat-sweep/psat_sweep_match.pvt-matrix.json"

# Transient: the base-bias node settles with a time constant of ~70 RF periods
# (Cin x the mirror's Rb), so 500 periods (>= 100 required) give the spec's settling
# criterion room; step 2.0 ps < T/200 = 2.048 ps (the spec's maximum).
N_PERIODS = 500
T_PERIOD_S = 1.0 / F0_HZ
TRAN_STEP_S = 2.0e-12
TRAN_STOP_S = (N_PERIODS + 0.1) * T_PERIOD_S

# --- The off-chip output match (the `match` psat variant) -----------------
#
# The default psat deck drives a bare RL_OHM from RFOUT, so nothing transforms the
# load and the array is not loaded as the load-line study sized it. The `match`
# variant puts an IDEAL, LOSSLESS L-section between RFOUT and that same RL_OHM, so
# the collector sees the load-line resistance. It evidences the spec's **Fallback**
# Output-port cell ("50 ohm, off-chip output match (stated boundary)") and nothing
# else: the chip boundary is RFOUT (`design/README.md`), every element of the network
# is off chip, and no inductor model is involved (DR 0001 D-1 stays deferred).
#
# Nothing here is tuned to a result. The resistance comes from the load-line record's
# nominal cell and the DUT's own array size; the two element values are the closed-form
# L-section for that resistance, with the DUT's on-chip `Cblock` absorbed into the
# series branch to cancel its reactance at f0 before accounting for DUT shunts.
LOADLINE_RECORD = (REPO / "sim" / "device-npn13g2" / "records"
                   / "20261107-125027-93cf5ae.loadline.json")
# The load-line cell to size against: the nominal supply, nominal tolerance,
# saturated-swing row. `saturated` is the swing mode the study's own recommendation
# is drawn from; the `fixed-nominal` row of the same cell carries identical numbers
# today, so the selector names the mode rather than relying on that coincidence.
LOADLINE_SWING_MODE = "saturated"

# The batch fleet's whole-job ceiling and per-job overhead, as `klt` reports them in
# `environment.remote.job_ceiling` (fleet_config; see the job_ceiling block of
# sim/psat-sweep/records/20261107-125209-93cf5ae.md). They are the fleet's values, not
# this repo's: `klt` re-assesses every submit and warns if they have moved, so a stale
# copy here shows up as a warning on the run rather than as a silently oversized job.
BATCH_MAX_JOB_S = 3600.0
BATCH_JOB_OVERHEAD_S = 120.0
# The `simlong` image profile's ceiling (`batch.image_profile: "simlong"`; the fleet's
# `BATCH_SIMLONG_MAX_JOB_SECONDS`), the longest whole-job ceiling a `klt sim` job can
# run under. A one-unit job's bound is `options.timeout_s + overhead` and a bound equal
# to the ceiling is inside it, so the longest per-unit timeout it can carry is the
# difference, 7080 s.
BATCH_SIMLONG_MAX_JOB_S = 7200.0
PSAT_SIMLONG_MAX_UNIT_TIMEOUT_S = 7080
# Per-unit timeout for the matched sweep. The committed bare-deck run measured
# 6.87-7.54 s per drive point (72 corners, `psat_sweep.report.json` `runtime_s`), and the
# matched deck simulates the same transient with two extra ideal passives, so 300 s is
# ~40x the worst measured unit; 300 s lets whole shards fit the ceiling, so
# `remote.hosts` below is a handful rather than one per point.
PSAT_MATCH_TIMEOUT_S = 300
# Per-unit timeout for the bare sweep. A drive point's transient through the PDK `rppd`
# bias resistor (decision record 0008) took 9.4-10.7 s of ngspice engine time on the
# fleet across 71 corners (run 20261228-084445-ea2a9445, reported on PR #186), so 480 s
# is about 45x the worst measured unit. It is well inside the 2026-12-24 ruling's ceiling
# of 7080 s per corner (`PSAT_SIMLONG_MAX_UNIT_TIMEOUT_S`). The 2026-12-29 decision on
# #202 (`repack`) replaced the one-point-per-job shape: at 7080 s the 72 points needed 72
# jobs, and the `simlong` vCPU slice could not admit them.
PSAT_BARE_TIMEOUT_S = 480
# The fleet image profile the bare sweep runs under, as `batch.image_profile` names it.
PSAT_BARE_IMAGE_PROFILE = "simlong"
# Top of the matched drive grid, dBm available. The matched sweep EXTENDS the bare grid
# upward; it does not shift it (see `drive_grid_match_dbm`). Both ends are set by the
# first matched run, `sim/psat-sweep/records/20261114-032358-651c0cf-match.{md,json}`,
# which is committed as the evidence for them:
#
#   * P_out peaks at Pavail +5.2 dBm and has rolled off ~4 dB by +10, so +10.0 puts Psat
#     well inside the sweep (`psat_at_sweep_end: false`) without chasing it.
#   * Above roughly +17 dBm available the deck stops solving: that run's top 12 points
#     came back `KLT_STATUS_error` with ngspice's `timestep_too_small` (the transient
#     aborted, flagged on the bias-reference device `XQref`) and the two below them
#     `UNSETTLED`. Those drive levels also sit at collector peaks near 6 V against a
#     BVCEO(min) of 1.4 V. Either way there is nothing extractable up there, so the grid
#     stops below it rather than spending fleet units on points no record can use.
#
# This is a measured bound, not a fitted one: `reduce_sweep`'s `psat_at_sweep_end` still
# judges every run, and a record that reaches its sweep end is extended and rerun.
PSAT_MATCH_TOP_DBM = 10.0
# Top of the matched grid's COARSE (0.8 dB) tail. Above it every point is on the 0.4 dB
# fine step. The coarse tail exists only to establish the reference gain cheaply, in the
# flat region; everything that might be compressing is fine-stepped, because
# `reduce_sweep` requires <= 0.5 dB of *measured* P_in across the 1 dB compression
# bracket and that bracket's position is a property of the run, not of the grid.
#
# The bare deck can afford a coarse tail up to -16.8 dBm: it compresses 1 dB at
# P_in -16.6 dBm. The matched deck compresses far earlier in available drive -- the
# second matched run (`records/20261114-033006-28e69b9-match.*`, committed) measured the
# 1 dB point between Pavail -25.6 and -24.8 dBm, and was refused
# `SWEEP_STEP_TOO_COARSE` (0.912 dB across the bracket) for exactly that reason. Hence a
# coarse tail that stops at -28.0 dBm, which leaves the whole compressing range -- the
# bracket with ~3 dB to spare below it -- on the fine step.
PSAT_MATCH_COARSE_TOP_DBM = -28.0

# --- The P1dB linear-reference probe (issue #192) ---------------------------
#
# The spec's Output P1dB row takes its reference gain from "the linear region of the
# same sweep (drive >= 20 dB below the compressing level)". The committed matched grid
# CANNOT satisfy that sentence, and not by oversight: its bottom (-36.0 dBm available)
# was set by the corner-id encoding of the klt client it was built on (0.9.0), which
# formatted supply-axis values to three decimals (`vamp=0.010`), artifact directory
# included, so two drive points whose source amplitudes fell in one millivolt bucket
# collapsed onto one unit (the klayout-tools#5870 class of collision; the matrix
# record's committed corner ids show that 3-decimal format). Below roughly 10 mV of
# amplitude -- about -35.7 dBm available into 50 ohm -- no <= 1 dB spaced grid stayed
# one bucket per point, and `reduce_sweep` forbids steps above 1 dB before Psat, so
# the committed bench could not reach a reference region 20 dB under any cell that
# compresses above -48 dBm available. Every cell of the matrix record does: the
# earliest measured 1 dB point is at Pavail -25.6 dBm (nominal cell), which leaves the
# committed reference points only ~8-16 dB below compression depending on the cell.
# The pinned client (0.10.0) spells supply values losslessly, so that floor is gone
# (klayout-tools#5870 is fixed). The committed grid, its record and this probe's
# records are unchanged either way: extending the grid down and retiring the probe
# would change a bench and need new fleet records, which is a separate decision.
# Until then this probe is the bench that measures what the committed grid does not.
#
# It reuses the committed MATCHED deck unchanged (same load, harmonic terminations and
# extraction nodes -- it changes no bench fact) and swaps only the drive axis for a
# SPARSE low-drive one: 4 dB spacing, the finest that kept every corner id distinct
# down to -56 dBm available under that 3-decimal encoding (2 dB spacing collided
# below about -44 dBm: consecutive amplitudes shared the `vamp=0.003` bucket).
# -56 dBm is itself 28 dB below the earliest measured compression, so the
# probe's own lowest points already satisfy the spec sentence the committed
# grid violates; the top probe point IS the committed grid's bottom, so the
# two measurements bridge. The probe is NOT a drive sweep: its
# steps are 4 dB, its points bracket no compression, and `reduce_sweep` is never run
# on it -- its record extrapolates each cell's gain-vs-drive deficit to zero drive
# (`p1dbref_record.py`) and reports the error the committed three-lowest-points
# reference carries.
P1DBREF_PROBE_GRID_DBM = (-56.0, -52.0, -48.0, -44.0, -40.0, -36.0)
P1DBREF_PROBE_REQUEST_REL = "sim/psat-sweep/psat_sweep_match_p1dbref.request.json"


def drive_grid_dbm():
    """Available drive power, dBm, ascending. The reducer's step limits apply to the
    *measured* input power, which moves with the input match as the device
    compresses, so the available-power steps are kept below the limits with margin:
    0.8 dB in the linear region (limit 1 dB to Psat), 0.4 dB from -16.4 dBm up
    through compression and saturation (limit 0.5 dB across the 1 dB point)."""
    pts = [round(-36.0 + 0.8 * k, 1) for k in range(25)]            # -36.0 .. -16.8
    pts += [round(-16.4 + 0.4 * k, 1) for k in range(47)]           # -16.4 .. +2.0
    return pts


def drive_grid_match_dbm():
    """Available drive power, dBm, ascending, for the matched deck.

    Same start, same two step sizes and the same step limits as ``drive_grid_dbm()``,
    but the coarse/fine boundary and the top are the matched load's own. Both were
    settled by real runs rather than argued from the bare grid, because translating or
    reusing the bare grid does not work and the two failures are instructive:

    * **The bottom must not move.** A grid shifted up by the ~14.2 dB the load-drop
      estimate had predicted starts at -22.0 dBm, where this deck is already
      compressing, so the three lowest-drive points ``reduce_sweep`` takes its
      reference gain from disagree (0.391 dB against a 0.1 dB limit) and the whole
      reduction is refused ``LINEAR_REGION_NOT_FOUND``. First matched run,
      ``…-651c0cf-match``. The bottom also did not move DOWN: under the klt
      0.9.0 client this grid was built on, corner-id encoding rounded supply-axis
      values to three decimals, so below ~10 mV of source amplitude no <= 1 dB
      spaced grid kept one bucket per point (see ``P1DBREF_PROBE_GRID_DBM`` --
      the low-drive probe that measures the reference region that floor kept the
      committed grid out of). The pinned 0.10.0 client spells supply values
      losslessly, so the floor is gone; extending the committed grid down would
      change the bench and its records, which is a separate decision.
    * **The coarse tail must stop early.** With the bare grid's boundary (-16.8 dBm) the
      1 dB compression point lands inside the 0.8 dB region: measured P_in steps 0.912 dB
      across the bracket against a 0.5 dB limit, refused ``SWEEP_STEP_TOO_COARSE``.
      Second matched run, ``…-28e69b9-match``.

    So: 0.8 dB up to ``PSAT_MATCH_COARSE_TOP_DBM`` (the linear reference tail only), then
    0.4 dB the whole way to ``PSAT_MATCH_TOP_DBM``, which puts the entire compressing and
    saturating range on the fine step and the P1dB bracket well inside it. The measured
    P_in step tracks the available step at up to ~1.15x here (the input match improves as
    the device compresses), so 0.4 dB of available drive stays under the 0.5 dB limit.
    """
    lo, coarse_top, top, coarse, fine = -36.0, PSAT_MATCH_COARSE_TOP_DBM, PSAT_MATCH_TOP_DBM, 0.8, 0.4
    if not lo < coarse_top < top:
        raise ValueError(
            f"the matched grid needs {lo:g} < PSAT_MATCH_COARSE_TOP_DBM "
            f"({coarse_top:g}) < PSAT_MATCH_TOP_DBM ({top:g}): a coarse tail that does "
            "not end leaves the P1dB bracket on the 0.8 dB step, and a top below it "
            "never reaches saturation")
    n_coarse = int(round((coarse_top - lo) / coarse)) + 1
    pts = [round(lo + coarse * k, 1) for k in range(n_coarse)]
    n_fine = int(round((top - coarse_top) / fine))
    pts += [round(coarse_top + fine * (k + 1), 1) for k in range(n_fine)]
    return pts

def batch_hosts(unit_count, per_unit_timeout_s, ceiling_s=BATCH_MAX_JOB_S):
    """The smallest ``remote.hosts`` whose largest shard stays inside the fleet ceiling.

    Mirrors `klt`'s own pre-submit assessment (`sim_batch._assess_job_ceiling`): a job's
    conservative bound is ``units * options.timeout_s + overhead``, every shard holds at
    most ``ceil(units / hosts)`` units, and a bound *equal* to the ceiling is inside it.
    Deriving it here rather than writing a number keeps `remote.hosts` tracking the grid
    length: adding drive points cannot quietly push a shard past the ceiling, where every
    unit of an over-running job is reported ``batch_job_timeout``.

    ``ceiling_s`` is the ceiling of the request's ``batch.image_profile``: the default
    profile's ``BATCH_MAX_JOB_S``, or ``BATCH_SIMLONG_MAX_JOB_S`` under ``simlong``.

    A job's unit capacity is that bound solved for ``units``,
    ``floor((ceiling - overhead) / timeout)``. A nonpositive timeout has no such
    capacity, so it is refused rather than divided by.
    """
    if per_unit_timeout_s <= 0:
        raise ValueError(
            f"per_unit_timeout_s must be positive, got {per_unit_timeout_s:g}s: a zero or "
            f"negative timeout gives a job no finite unit capacity against the fleet's "
            f"{ceiling_s:g}s whole-job ceiling")
    per_job = math.floor((ceiling_s - BATCH_JOB_OVERHEAD_S) / per_unit_timeout_s)
    if per_job < 1:
        raise ValueError(
            f"a single unit's bound ({per_unit_timeout_s:g}s + "
            f"{BATCH_JOB_OVERHEAD_S:g}s) already exceeds the fleet's whole-job ceiling "
            f"({ceiling_s:g}s); no remote.hosts value fits -- lower the timeout")
    return math.ceil(unit_count / per_job)


def amp_v(p_avail_dbm):
    """Source EMF amplitude giving the available power into RS (P = A^2/(8 RS))."""
    p_w = 1e-3 * 10 ** (p_avail_dbm / 10.0)
    return math.sqrt(8.0 * RS_OHM * p_w)


def pvt_cell_count():
    """The cell count of the declared PVT matrix (3 sections x 3 temps x 3 supplies)."""
    return len(PVT_PROCESS_SECTIONS) * len(PVT_TEMP_C) * len(PVT_VCC_V)


def drive_supply_axis(grid, supplies=PVT_VCC_V):
    """A drive-sweep bench's `corners.supply_v`: the drive grid CROSSED with
    the supply points, as parallel per-index lists (klt sweeps multiple supply
    keys together by index, never as a cross product of their own).

    Supply-major, so the crossed expansion (process x supply x temperature)
    runs each cell's drive sweep as one contiguous run of units; `vcc` repeats
    the supply point across its whole sweep and `vamp` repeats the grid once
    per supply point. Every psat request crosses its drive grid here, each
    with its own grid, so each keeps its own drive levels, rounding and
    ordering: the matched sweep and the P1dB reference probe over the declared
    supply points, the bare sweep over the one nominal supply of the single
    cell it runs (it stays nominal-only by design; see `psat_request`).
    """
    vamps, vccs = [], []
    for vcc in supplies:
        for p in grid:
            vamps.append(round(amp_v(p), 9))
            vccs.append(vcc)
    return {"vamp": vamps, "vcc": vccs}


def _psat_tran_request(netlist, grid, timeout_s, process, temperature_c, supplies,
                       hosts=None, image_profile=None):
    """One Psat transient request: every one of the request's cells at every
    drive level of `grid`, one fleet unit per (cell, drive) pair.

    The bare sweep, the matched sweep and the P1dB reference probe are the same
    per-unit transient, so the analysis, the captured waveforms and the PDK
    passive preload are stated once, here, in the one `bench_gen.request` call
    that builds all three (issue #399). Everything that differs between them
    is an argument: the `process` sections and `temperature_c` the cells are
    crossed from, the `supplies` the grid is crossed with (`drive_supply_axis`),
    each unit's `timeout_s`, the explicit `remote.hosts` -- `None` leaves
    the host count to klt -- and the fleet image profile the timeout is judged
    against, which `None` leaves at the fleet's default.
    """
    req = bench_gen.request(
        netlist,
        {"kind": "tran", "args": f"{TRAN_STEP_S * 1e12:.6g}p {TRAN_STOP_S * 1e9:.6g}n"},
        {"timeout_s": timeout_s, "keep_artifacts": True, "waveforms": True,
         "capture_only": True, "save_mode": "netlist"},
        process=list(process), temperature_c=list(temperature_c),
        corners_extra={"supply_v": drive_supply_axis(grid, supplies)},
        batch=True, passives="corner", osdi=[bench_gen.OSDI_R3_CMC])
    if hosts is not None:
        req["remote"] = {"hosts": hosts}
    if image_profile is not None:
        req["batch"]["image_profile"] = image_profile
    return req


def _psat_match_request(grid):
    """The matched deck's request over the declared PVT matrix at a drive grid:
    the matched sweep's and the P1dB reference probe's shared shape (issue
    #263) -- 300 s a unit, `remote.hosts` derived from the crossed unit count
    so every shard fits the fleet ceiling."""
    n_units = pvt_cell_count() * len(grid)
    return _psat_tran_request(
        f"{PSAT_MATCH_NAME}.spice", grid, PSAT_MATCH_TIMEOUT_S,
        PVT_PROCESS_SECTIONS, PVT_TEMP_C, PVT_VCC_V,
        hosts=batch_hosts(n_units, PSAT_MATCH_TIMEOUT_S))


def p1dbref_probe_request():
    """The P1dB linear-reference probe request (issue #192): every declared PVT
    cell x the sparse low-drive grid, on the committed matched deck.

    Same options, timeout and sharding arithmetic as the matched matrix bench
    (it is the same per-unit transient); it is NOT a declared-matrix bench, so
    it gets no `klt corner-matrix` gate -- its coverage is the probe grid, and
    its record states both."""
    return _psat_match_request(P1DBREF_PROBE_GRID_DBM)


def _klt_supply_value(value):
    """klt's corner-id text for one supply value at the pinned 0.10.0
    (`sim_corner_point._format_supply_value`): ``.3f`` when that spelling
    round-trips, else the shortest round-trip repr, so two values that differ
    only below three decimals keep distinct ids."""
    spelled = f"{float(value):.3f}"
    return spelled if float(spelled) == float(value) else repr(float(value))


def klt_corner_id(process, supply_v, temperature_c):
    """The per-unit corner id `klt sim` names a unit with.

    Mirrors klayout-tools `sim_corner_point.CornerPoint.corner_id` at the
    pinned 0.10.0: ``<process>/<supply>V/<temp>C``, the supply label either
    ``<value>V`` (one key) or sorted ``key=value`` pairs joined by ``_``
    (several keys), each value spelled by `_klt_supply_value()`, and an
    integer-valued temperature without its ``.0``. Nothing screens with it:
    the pinned klt refuses a duplicated id itself, at the runners'
    `--dry-run`. What is left is `ac_band_extrema.py`'s id-versus-coordinates
    check and test fixtures, and a mirror can drift from the tool, so the dry
    run's own unit list stays the authority on what a submit dispatches.
    """
    if not supply_v:
        supply_label = "novdd"
    elif len(supply_v) == 1:
        supply_label = f"{_klt_supply_value(next(iter(supply_v.values())))}V"
    else:
        supply_label = "_".join(f"{k}={_klt_supply_value(v)}"
                                for k, v in sorted(supply_v.items())) + "V"
    temp = int(temperature_c) if float(temperature_c).is_integer() else temperature_c
    return f"{process}/{supply_label}/{temp}C"


def pvt_matrix():
    """The declared 27-cell matrix as a committed `klt corner-matrix` file: the
    small-signal benches' shape (one cell per unit, supply = the Vcc axis)."""
    return {
        "description": (
            "sg13g2-pa PVT corner box (spec/target-spec.md), declared once by "
            "sim/lib/gen_dut_benches.py across cornerHBT.lib process sections, "
            "ambient temperatures and supply points (DR 0003 PROPOSED -- Supply "
            "row DRAFT, so results are provisional). Checked against the "
            "ac-gain / ac-stability requests and reports with "
            "`klt corner-matrix check`."),
        "process": list(PVT_PROCESS_SECTIONS),
        "supply_v": {"vcc": list(PVT_VCC_V)},
        "temperature_c": list(PVT_TEMP_C),
    }


def psat_match_pvt_matrix():
    """The same declared 27 cells, crossed with the matched bench's drive grid
    (one full sweep per cell): the shape `klt corner-matrix` checks the
    matched psat request and report against. The cells are exactly
    `pvt_matrix()`'s; only the drive axis is added."""
    m = pvt_matrix()
    m["supply_v"] = drive_supply_axis(drive_grid_match_dbm())
    m["description"] = (
        "sg13g2-pa PVT corner box drive-crossed for sim/psat-sweep's matched "
        "bench: the cells of sim/pvt-matrix.json x the matched drive grid "
        "(one full sweep per cell; vamp/vcc pairs sweep together by index). "
        "Declared once by sim/lib/gen_dut_benches.py; Supply row DRAFT, so "
        "results are provisional. Checked with `klt corner-matrix check`.")
    return m


def netlist_text():
    return NETLIST.read_text()


def netlist_sha256():
    return hashlib.sha256(NETLIST.read_bytes()).hexdigest()


# One output-array device: an npn13G2 instance on the shared COLL/VB nodes, its size stated
# as `Nx=<positive integer>` and nothing after it. The bias reference (XQref, on VREF) is
# deliberately not matched.
_ARRAY_DEVICE_RE = re.compile(r"^(X\S+)\s+COLL\s+VB\s+GND\s+GND\s+npn13G2\s+Nx=([1-9]\d*)\s*$",
                              re.IGNORECASE)
# Any card that calls the model on those two nodes, however the rest of it is spelled. A
# card this matches and the pattern above does not is an array device that cannot be read.
_ARRAY_CALL_RE = re.compile(r"^\s*X\S+\s+COLL\s+VB\s.*\bnpn13G2\b", re.IGNORECASE)


def output_array_devices(text=None):
    """Return the lowercase instance names in netlist order and their common Nx.

    Every npn13G2 call on the shared COLL/VB nodes has to read as one array device. A card
    that does not (`Nx=1.0`, no Nx, a second parameter, other emitter or substrate nodes)
    raises ValueError by name: left out, it would shrink the device count the reducers
    divide by and the total Nx the load line is sized for, and raise nothing.
    """
    devices, unread = [], []
    for line in (netlist_text() if text is None else text).splitlines():
        card = _ARRAY_DEVICE_RE.match(line)
        if card:
            devices.append(card.groups())
        elif _ARRAY_CALL_RE.match(line):
            unread.append(line.strip())
    if unread:
        raise ValueError(
            f"cannot read the size of {len(unread)} output-array card(s) in {NETLIST}: "
            + "; ".join(repr(card) for card in unread)
            + ". Expected 'X<name> COLL VB GND GND npn13G2 Nx=<positive integer>'")
    if not devices:
        raise ValueError("no npn13G2 instance on the shared COLL/VB nodes "
                         f"(expected the output array in {NETLIST})")
    nxs = {int(nx) for _, nx in devices}
    if len(nxs) != 1:
        raise ValueError(f"output array mixes Nx values {sorted(nxs)} in {NETLIST}; "
                         "per-device stress is not well defined")
    return [name.lower() for name, _ in devices], nxs.pop()


def output_array(text=None):
    """``(device_count, nx)`` of the DUT's output array, read from the netlist.

    The reducers divide the collector current by the device count, so a hand-copied
    count silently under-reports per-device I_C when the array is resized. Raises
    ValueError when the netlist has no such array or mixes Nx values, so the record
    fails loudly instead of being graded against a stale divisor.
    """
    devices, nx = output_array_devices(text)
    return len(devices), nx


def tj_rise_v(text=None):
    """The trace carrying the representative device's temperature rise over ambient:
    ``v(xdut.<first output-array device>.t)``.

    The device is the FIRST one `output_array_devices()` returns, in netlist order:
    every array device shares COLL/VB and the card, so one self-heating node stands
    for all of them (the decks say so). Derived, never typed: both decks build their
    `.save` line from this (through `psat_bench`) and `psat_record.stress()` reads
    the same key, so a renamed first device moves the two together (issue #305)
    instead of leaving the decks asking for a device the inlined DUT does not have.
    """
    first = output_array_devices(text)[0][0]
    return f"v(xdut.{first}.t)"


# The DUT's on-chip DC block, between the collector (top plate) and RFOUT (bottom plate),
# a PDK cap_cmim card (decision record 0008). The matched network absorbs its reactance, so
# its nominal value is derived from the card for the same reason the array size is: a
# hand-copied 100p would silently stop cancelling if the DUT changed, leaving the collector
# reactively mismatched with no error raised.
_CBLOCK_RE = re.compile(r"^XCblock\s+COLL\s+RFOUT\s+cap_cmim\s+(.*)$", re.IGNORECASE | re.MULTILINE)
# capacitors_mod.lib `cmim_core` at the typical section (cap_carea = 1.5e-15 F/um2, CJSW =
# 40 aF/um): C = m x (CJ x w x l + CJSW x 2(w + l)). The corner sections move CJ, so the
# figure is the design value, not a corner or bias-point capacitance.
_CMIM_CJ_F_PER_M2, _CMIM_CJSW_F_PER_M = 1.5e-3, 40e-12

_SI_SUFFIX = {"f": 1e-15, "p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3,
              "k": 1e3, "meg": 1e6, "g": 1e9, "t": 1e12}


def _spice_value(text):
    """A SPICE element value (``100p``, ``1e-10``, ``4.7meg``) as a float.

    Only the suffixes ngspice documents, longest first so ``meg`` is not read as
    ``m``. A trailing unit word (``100pF``) is ignored the way ngspice ignores it.
    """
    s = text.strip().lower()
    m = re.match(r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*([a-z]*)$", s)
    if not m:
        raise ValueError(f"cannot read {text!r} as a SPICE element value")
    mantissa, suffix = float(m.group(1)), m.group(2)
    for name in sorted(_SI_SUFFIX, key=len, reverse=True):
        if suffix.startswith(name):
            return mantissa * _SI_SUFFIX[name]
    return mantissa


def cblock_farads(text=None):
    """The DUT's ``Cblock`` (top plate COLL, bottom plate RFOUT) in farads: the nominal
    capacitance of its ``cap_cmim`` card's geometry, from the PDK compact model's typical
    parameters."""
    # Archived benches before DR 0008 inlined a primitive capacitor.
    if text is not None:
        ideal = re.findall(r"^Cblock[ \t]+RFOUT[ \t]+COLL[ \t]+(\S+)[ \t]+m=1[ \t]*$",
                           text, re.I | re.M)
        if len(ideal) == 1 and not _CBLOCK_RE.search(text):
            return _spice_value(ideal[0])
    hits = _CBLOCK_RE.findall(netlist_text() if text is None else text)
    if len(hits) != 1:
        raise ValueError(f"expected exactly one `XCblock COLL RFOUT cap_cmim w= l= m=` line in "
                         f"{NETLIST}, found {len(hits)}; the matched output network "
                         "absorbs that element and cannot be derived without it")
    params = dict(t.lower().split("=", 1) for t in hits[0].split() if "=" in t)
    try:
        w, l, m = (_spice_value(params[k]) for k in ("w", "l", "m"))
    except KeyError as exc:
        raise ValueError(f"the Cblock cap_cmim card states no {exc.args[0]}= in {NETLIST}; "
                         "its nominal capacitance is derived from w, l and m") from exc
    return m * (_CMIM_CJ_F_PER_M2 * w * l + _CMIM_CJSW_F_PER_M * 2 * (w + l))


# The DUT's bias-feed damping resistor, across Lchoke (VCC-COLL). Issue #172 added it
# so the collector's low-frequency resonance with Lchoke is damped; the psat stress
# extractor closes KCL at COLL through its branch current, derived from the saved node
# pair as (v(VCC)-v(COLL))/Rdchoke, so its VALUE is read from the netlist here for the
# same reason Cblock's is: a hand-copied resistance silently mis-reports per-device I_C.
_RDCHOKE_RE = re.compile(
    r"^Rdchoke\s+(?:VCC\s+COLL|COLL\s+VCC)\s+(\S+)", re.IGNORECASE | re.MULTILINE)


def rdchoke_ohms(text=None):
    """The DUT's ``Rdchoke`` (across Lchoke) in ohms, read from the netlist.

    Either node order matches (xschem emits ``VCC COLL`` today; the resistor is
    symmetric). Exactly one line is required: with the damping branch absent the
    extractor's KCL at COLL is silently wrong for every RF sample, and with two it
    is not the circuit that was simulated.
    """
    hits = _RDCHOKE_RE.findall(netlist_text() if text is None else text)
    if len(hits) != 1:
        raise ValueError(f"expected exactly one `Rdchoke VCC COLL <value>` line in "
                         f"{NETLIST}, found {len(hits)}; the psat stress extractor "
                         "closes KCL at COLL through the bias-feed damping branch and "
                         "cannot be derived without it")
    return _spice_value(hits[0])


_RSHO_RE = re.compile(
    r"^Rsho\s+(?:RFOUT\s+GND|GND\s+RFOUT)\s+(\S+)", re.IGNORECASE | re.MULTILINE)


def rsho_ohms(text=None):
    """The DUT's ``Rsho`` (RFOUT to GND shunt) in ohms, read from the netlist.

    The psat stress extractor closes KCL at RFOUT as well as COLL: the current
    Cblock delivers to RFOUT splits between the chip boundary and this shunt, so
    its value is read here, never hand-copied.
    """
    hits = _RSHO_RE.findall(netlist_text() if text is None else text)
    if len(hits) != 1:
        raise ValueError(f"expected exactly one `Rsho RFOUT GND <value>` line in "
                         f"{NETLIST}, found {len(hits)}; the psat stress extractor "
                         "closes KCL at RFOUT through it and cannot be derived without it")
    return _spice_value(hits[0])


_LCHOKE_RE = re.compile(
    r"^Lchoke\s+(?:VCC\s+COLL|COLL\s+VCC)\s+(\S+)", re.IGNORECASE | re.MULTILINE)


def lchoke_henries(text=None):
    """The DUT's ``Lchoke`` (VCC-COLL bias feed) in henries, read from the netlist.

    Needed to state the load the collector actually sees: Lchoke (with Rdchoke across
    it) is a shunt branch on COLL, so the load is not just the external network
    through Cblock.
    """
    hits = _LCHOKE_RE.findall(netlist_text() if text is None else text)
    if len(hits) != 1:
        raise ValueError(f"expected exactly one `Lchoke VCC COLL <value>` line in "
                         f"{NETLIST}, found {len(hits)}; the collector load cannot "
                         "be stated without it")
    return _spice_value(hits[0])


def shunt_branches(text=None):
    """The shunt branches present in ``text``'s DUT: ``{key: value or None}``.

    ``text`` is the netlist or the deck a run measured. ``None`` means the DUT
    has no such element (a pre-#172 deck has neither ``Rsho`` nor ``Rdchoke``).
    A card of that name that the strict reader cannot read, or two of them,
    still raises.
    """
    text = netlist_text() if text is None else text
    readers = (("rsho_ohm", "Rsho", rsho_ohms), ("rdchoke_ohm", "Rdchoke", rdchoke_ohms),
               ("lchoke_h", "Lchoke", lchoke_henries))
    return {key: read(text) if re.search(rf"^{name}\s", text, re.I | re.M) else None
            for key, name, read in readers}


def loadline_cell(doc=None):
    """The load-line study's nominal cell, from the committed record.

    Selects on supply, tolerance and swing mode rather than an index, and refuses
    anything but exactly one hit -- the resistance the matched network presents is
    derived from this row, so picking the wrong cell (or silently picking the first of
    several) would size the network for an operating point the bench does not run.
    """
    doc = json.loads(LOADLINE_RECORD.read_text()) if doc is None else doc
    hits = [c for c in doc["cells"]
            if c.get("supply_nominal_v") == VCC_NOM_V
            and c.get("tolerance") == "nominal"
            and c.get("swing_mode") == LOADLINE_SWING_MODE]
    if len(hits) != 1:
        raise ValueError(
            f"{LOADLINE_RECORD.name}: expected exactly one cell with "
            f"supply_nominal_v={VCC_NOM_V:g}, tolerance='nominal', "
            f"swing_mode='{LOADLINE_SWING_MODE}', found {len(hits)}")
    return hits[0]


def l_section(ropt_ohm, cblock_f):
    """``(q, cp_f, ls_h)`` of the off-chip L-section at F0_HZ into RL_OHM.

    ``ls_h`` also cancels the series reactance of ``cblock_f``. The arithmetic only:
    ``match_network`` documents the topology and guards the range of ``ropt_ohm``.
    """
    w0 = 2.0 * math.pi * F0_HZ
    q = math.sqrt(RL_OHM / ropt_ohm - 1.0)
    return q, q / (w0 * RL_OHM), (q * ropt_ohm + 1.0 / (w0 * cblock_f)) / w0


def match_network(text=None, cell=None):
    """The ideal off-chip L-section, derived (never tuned, never hardcoded).

    ``r_per_nx_ohm`` is the load-line cell's own array-independent quantity,
    ``vswing_v / iq_per_nx_a``; dividing it by the DUT's **actual** total Nx gives
    the resistance the collector must see. The study's ``nx_needed.load_ohm_ideal``
    is deliberately NOT used: it is the load for the 106-Nx array the study
    *recommends*, not the array the netlist has, so reading it would size the
    network for a DUT that does not exist.

    Topology, series L toward the chip and shunt C across the 50 ohm side::

        COLL --[Cblock, ON CHIP]-- RFOUT |boundary| --[ls_h]--+--[RL_OHM]
                                                             |
                                                           [cp_f]
                                                             |
                                                            GND

    ``ls_h`` carries the plain L-section reactance ``q*ropt`` **plus** ``Cblock``'s
    ``1/(w0*Cblock)``, so the external network in series with Cblock gives
    ``ropt_ohm`` at f0. ``match_impedances`` includes the DUT's shunt branches.
    """
    n_units, nx = output_array(text)
    cell = loadline_cell() if cell is None else cell
    pout = cell["pout"]
    r_per_nx = cell["vswing_v"] / pout["iq_per_nx_a"]
    nx_total = n_units * nx
    ropt = r_per_nx / nx_total
    if not 0.0 < ropt < RL_OHM:
        raise ValueError(
            f"load-line resistance {ropt:g} ohm is not inside (0, {RL_OHM:g}): a "
            "two-element L-section can only step a load DOWN to the collector "
            f"(Q = sqrt({RL_OHM:g}/Ropt - 1) needs Ropt < {RL_OHM:g}). An array of "
            f"{nx_total} total Nx needs a different matching topology.")
    cblock = cblock_farads(text)
    w0 = 2.0 * math.pi * F0_HZ
    q, cp_f, ls_h = l_section(ropt, cblock)
    return {
        "n_units": n_units, "nx": nx, "nx_total": nx_total,
        "r_per_nx_ohm": r_per_nx,
        "ropt_ohm": ropt,
        "q": q,
        "cp_f": cp_f,
        "ls_h": ls_h,
        "ls_plain_h": q * ropt / w0,
        "cblock_f": cblock,
        "cblock_x_ohm": -1.0 / (w0 * cblock),
        "shunts": shunt_branches(text),
        # The analytic ceiling this load line goes with: the cell's per-Nx fundamental
        # power times the array. Hand arithmetic over the record, not a simulated result.
        "pout_ceiling_w": pout["pout_per_nx_w"] * nx_total,
        # Hand arithmetic (10*log10), not a simulated gain: the power ratio a fixed
        # collector current delivers into ropt vs RL_OHM (-14.19 dB here). It is NOT
        # the gain this bench loses -- the matched run measures ~2.97 dB of linear-gain
        # difference (records/20261114-034225-54cb27b-match.json against the bare
        # 20261107-125209-93cf5ae.json) -- and it is not, by itself, how far up the
        # drive grid had to move either, which measured +10.8 dB (Psat at Pavail
        # -5.6 -> +5.2 dBm, through the ideal lossless off-chip match). Same
        # direction as each measurement, a different number from both.
        "gain_drop_db": 10.0 * math.log10(ropt / RL_OHM),
        "loadline_record": LOADLINE_RECORD.relative_to(REPO).as_posix(),
        "loadline_cell": {"supply_nominal_v": cell["supply_nominal_v"],
                          "tolerance": cell["tolerance"],
                          "swing_mode": cell["swing_mode"],
                          "vswing_v": cell["vswing_v"],
                          "iq_per_nx_a": pout["iq_per_nx_a"],
                          "pout_per_nx_w": pout["pout_per_nx_w"]},
    }


ImpedanceRow = collections.namedtuple(
    "ImpedanceRow", "label f_hz z_external z_rfout z_coll_target z_coll")


def match_impedances(net=None, freqs=None):
    """``[ImpedanceRow, ...]``: the impedances that differ between the nodes.

    Four are kept distinct, because a record that quoted only one would not say what
    the array is actually loaded by (arithmetic over ideal elements, not simulated):

    - ``z_external``: the off-chip termination alone (Lmatch + Cmatch || Rl), looking
      into the chip boundary from RFOUT's far side.
    - ``z_rfout``: that termination with the DUT's ``Rsho`` shunt in parallel at RFOUT.

    The shunt branches are ``net["shunts"]``, read from the DUT the network was
    derived for; the live netlist is never consulted for a network passed in. A
    network without that key was recorded before the shunts were modelled (every
    such matrix record measured a DUT with neither ``Rsho`` nor ``Rdchoke``) and
    is replayed as it was computed then, with no shunt branch.
    - ``z_coll_target``: ``z_external`` in series with ``Cblock`` -- the design target
      the L-section is derived to make real ``ropt_ohm`` at f0. NOT the collector load.
    - ``z_coll``: the load actually presented to the collector: ``z_rfout`` in series
      with ``Cblock``, then in parallel with the shunt branches on COLL (``Rdchoke``
      and ``Lchoke``, both across VCC-COLL, VCC being an AC ground).
    """
    net = match_network() if net is None else net
    shunts = net.get("shunts") or {}
    rsho, rdchoke, lchoke = (shunts.get(k) for k in ("rsho_ohm", "rdchoke_ohm", "lchoke_h"))
    rows = freqs if freqs is not None else [
        ("f0", F0_HZ), ("2 f0", 2.0 * F0_HZ), ("3 f0", 3.0 * F0_HZ),
        ("band low", BAND_LO_HZ), ("band high", BAND_HI_HZ)]
    out = []
    for label, f in rows:
        w = 2.0 * math.pi * f
        z_c = 1.0 / (1j * w * net["cp_f"])
        z_cb = 1.0 / (1j * w * net["cblock_f"])
        z_ext = 1j * w * net["ls_h"] + (RL_OHM * z_c) / (RL_OHM + z_c)
        z_rfout = z_ext if rsho is None else 1.0 / (1.0 / z_ext + 1.0 / rsho)
        z_series = z_rfout + z_cb
        y_coll = 1.0 / z_series
        if rdchoke is not None:
            y_coll += 1.0 / rdchoke
        if lchoke is not None:
            y_coll += 1.0 / (1j * w * lchoke)
        z_coll = 1.0 / y_coll
        out.append(ImpedanceRow(label, f, z_ext, z_rfout, z_ext + z_cb, z_coll))
    return out


def dut_header(title, lines, generator="sim/lib/gen_dut_benches.py"):
    """The comment header every DUT deck opens with.

    `generator` names the file that writes the deck being built, so whoever
    edits the DUT is sent to the script that really regenerates it; the
    default is this module, and `sim/mc-pilot/gen_mc_pilot.py` passes its own
    path for the one deck it writes out of these helpers.
    """
    out = [f"* {title}", f"* GENERATED by {generator} -- do not edit; rerun it.",
           f"* DUT: design/netlist/sg13g2-pa.spice, sha256 {netlist_sha256()}, inlined verbatim below."]
    out += [f"* {line}".rstrip() for line in lines]
    return "\n".join(out) + "\n"


def dut_block():
    return "\n* ---- DUT (verbatim copy of design/netlist/sg13g2-pa.spice) ----\n" \
        + netlist_text().rstrip("\n") + "\n* ---- end DUT ----\n\n"


PSAT_VARIANTS = ("bare", "match")
PSAT_MATCH_NAME = "psat_sweep_match"


def psat_bench_name(variant):
    if variant not in PSAT_VARIANTS:
        raise ValueError(f"unknown psat variant {variant!r} (want one of {PSAT_VARIANTS})")
    return PSAT_MATCH_NAME if variant == "match" else "psat_sweep"


def _eng(x):
    """An element value for a deck line: plain scientific notation, no SI suffix.

    ngspice reads ``6.663497911019e-10`` and there is no suffix to mis-parse (and no
    in-line ``$`` comment to depend on). 13 significant digits, so the deck carries
    the derived value rather than a rounding of it; the engineering form and the
    derivation are spelled out in the deck header.
    """
    return f"{x:.12e}"


def _ic_formula_md(boundary, shunts):
    """The output array's KCL balance, naming only the branches the DUT has."""
    rdchoke = "" if shunts["rdchoke_ohm"] is None else " + (v(VCC)-v(COLL))/Rdchoke"
    rsho = "" if shunts["rsho_ohm"] is None else " - v(RFOUT)/Rsho"
    return f"(i(Lchoke){rdchoke} - {boundary}{rsho})"


def bare_pad_ohms(rsho_ohm):
    """What the die's ``RFOUT`` pad sees on the bare bench: the load resistor with
    the board's ``Rsho`` across it. Both are flat, so it holds at f0 and harmonics."""
    return RL_OHM * rsho_ohm / (RL_OHM + rsho_ohm)


def _bare_pad_md(rsho_ohm):
    if rsho_ohm is None:
        return ""
    return (f" That {RL_OHM:g} ohm is the load resistor, where power is measured. The "
            f"board's `Rsho` ({rsho_ohm:g} ohm) is across it (DR 0009), so the die's "
            f"`RFOUT` pad sees **{bare_pad_ohms(rsho_ohm):.2f} ohm** at f0, 2 f0 and 3 f0.")


def psat_bench(variant="bare", text=None):
    """Every fact the deck and the record must agree on, for one psat variant.

    ``psat_record.py`` reads the bench name, the load and harmonic-termination prose
    and the extraction nodes from here. `i(vlsense)` measures the load current
    in both variants. The matched bench also needs `i(vbsense)` at the input
    of the L-section. Adding the current through the board Rsho to either
    variant's boundary current gives the current through Cblock.
    ``tj_rise_v`` is the same trace for both variants (one DUT, one representative
    device): the one each `.save` line names and `stress()` looks up, derived by
    `tj_rise_v()` from the netlist rather than typed here or in the reducer.
    """
    name = psat_bench_name(variant)
    shunts = shunt_branches(text)
    if variant == "bare":
        return {
            "variant": "bare",
            "name": name,
            "suffix": "",
            # The bare external load is directly at the chip boundary.
            "p_out_v": "v(out)", "p_out_i": "i(vlsense)",
            "ic_sense_i": "i(vlsense)",
            "ic_sense_md": "i(load)",
            "rdchoke_ohm": shunts["rdchoke_ohm"],
            "rsho_ohm": shunts["rsho_ohm"],
            "ic_formula_md": _ic_formula_md("i(load)", shunts),
            "tj_rise_v": tj_rise_v(text),
            "network": None,
            "load_md": f"Load: {RL_OHM:g} ohm resistive.",
            "terminations_md": (
                f"**Harmonic terminations: ideal {RL_OHM:g} ohm at 2 f0 and 3 f0 "
                "(the default, labelled; a flat resistor).** Results under other "
                "terminations are not comparable." + _bare_pad_md(shunts["rsho_ohm"])),
        }
    net = match_network(text=text)
    return {
        "variant": "match",
        "name": name,
        "suffix": "-match",
        "ic_sense_i": "i(vbsense)",
        "ic_sense_md": "i(RFOUT boundary)",
        "rdchoke_ohm": shunts["rdchoke_ohm"],
        "rsho_ohm": shunts["rsho_ohm"],
        "ic_formula_md": _ic_formula_md("i(RFOUT boundary)", shunts),
        "tj_rise_v": tj_rise_v(text),
        **match_load_facts(net),
    }


def match_load_facts(net):
    """The matched bench's load-side facts, from a network block and nothing else.

    Where the load power is measured, what the load is and what terminates the
    harmonics. No netlist is read, so a record derived from an earlier run can
    state that run's own conditions from the ``output_network`` it recorded.
    """
    # A network recorded without `shunts` is replayed with no branch at the
    # collector at all, although the DUT it was derived for had an `Lchoke`.
    historical = "" if "shunts" in net else (
        " This network was recorded without the DUT's shunt branches, so these two "
        "figures are a historical approximation that **excludes the on-chip `Lchoke`** "
        "branch at the collector.")
    return {
        # P_out and the harmonics come from the 50 ohm resistor's OWN V and I (the spec's
        # "DFT of the load voltage/current"); `I_C` comes from the chip boundary.
        "p_out_v": "v(outl)", "p_out_i": "i(vlsense)",
        "network": net,
        "load_md": (
            f"Load: {RL_OHM:g} ohm resistive **through an ideal, lossless off-chip "
            f"L-section** (Ls {1e9 * net['ls_h']:.4f} nH series, Cp "
            f"{1e12 * net['cp_f']:.4f} pF shunt, Q {net['q']:.3f}). The nominal "
            f"collector load target is {net['ropt_ohm']:.4f} ohm at f0."),
        "terminations_md": (
            "**Harmonic terminations are NOT the labelled ideal-50-ohm default: the "
            "output network sets them.** Using the nominal on-chip blocking capacitance, "
            "the ideal-element calculation gives collector impedances of "
            f"{z_md(net, '2 f0')} at 2 f0 and {z_md(net, '3 f0')} at 3 f0. Per "
            "`spec/target-spec.md` (\"Harmonic terminations\"), a bench that changes "
            "them says so and its P_out or PAE **is not compared** with a run under "
            "other terminations." + historical),
    }


def z_md(net, label):
    """Format the collector impedance for a labelled frequency in the match network."""
    for row in match_impedances(net):
        if row.label == label:
            return f"{row.z_coll.real:.2f} {row.z_coll.imag:+.2f}j ohm"
    raise ValueError(f"no impedance row labelled {label!r}")


def psat_deck(variant="bare"):
    b = psat_bench(variant)
    if variant == "bare":
        h = dut_header(
            "Psat / P1dB / PAE drive sweep, transient (simulated bench, not a result)",
            [
                f"Source: EMF behind Rs = {RS_OHM:g} ohm; amplitude = v(amp), set per drive point by",
                "  klt sim corners.supply_v (`alter vamp=`), f0 = 2.44175 GHz (band centre).",
                f"Load: {RL_OHM:g} ohm resistive at f0 and, being a flat resistor, at 2 f0 and 3 f0",
                "  (the DEFAULT harmonic terminations: ideal 50 ohm, labelled so).",
                f"  That is the load-resistor plane, where power is measured. With the board's Rsho",
                f"  across it, the die's RFOUT pad sees {bare_pad_ohms(b['rsho_ohm']):.2f} ohm at f0, 2 f0 and 3 f0.",
                "Output network: Lchoke IDEAL (no inductor model); Cblock and Cin are PDK cap_cmim",
                "  and Rb a PDK rppd (decision record 0008), nominal figures at the cell's corner;",
                "  the board resistors Rin/Rshm/Rsho/Rdchoke are ideal and dissipate power (DR 0009).",
                "P_DC = full supply Vcc power, bias reference included (Iref is an ideal source from Vcc).",
                "Per-device I_C closes KCL at COLL and RFOUT as (i(Lchoke) + (v(VCC)-v(COLL))/Rdchoke -",
                "  i(Vlsense) - v(RFOUT)/Rsho) / N_UNITS: Rdchoke (issue #172) is the fourth branch on",
                "  COLL and the board shunt Rsho takes part of Cblock's current at RFOUT.",
                "Load current is measured through the 0 V source Vlsense (into the load);",
                "supply current through Vcc (delivered = -i(vcc)); input current is -i(bs).",
            ],
        )
        body = f"""Vcc vcc 0 dc {VCC_NOM_V}
Vamp amp 0 dc 0.1
Bs src 0 V = v(amp)*sin(2*3.14159265358979*{F0_HZ:.8g}*time)
Rs src in {RS_OHM:g}
Xdut in out vcc 0 sg13g2-pa
Vlsense out outl 0
Rl outl 0 {RL_OHM:g}
* Saved set: port/supply waveforms for rf_extract, plus the collector/base nodes and the
* self-heating temperature node of the first array device (the 14 devices share COLL/VB and
* are identical, so one is representative; the record says so).
.save v(out) v(in) v(vcc) v(amp) i(vlsense) i(vcc) i(bs) i(l.xdut.lchoke) v(xdut.coll) v(xdut.vb) {b['tj_rise_v']}
"""
        return h + dut_block() + body

    net = b["network"]
    zrows = match_impedances(net)
    h = dut_header(
        "Psat / P1dB / PAE drive sweep through an IDEAL OFF-CHIP OUTPUT MATCH "
        "(simulated bench, not a result)",
        [
            f"Source: EMF behind Rs = {RS_OHM:g} ohm; amplitude = v(amp), set per drive point by",
            "  klt sim corners.supply_v (`alter vamp=`), f0 = 2.44175 GHz (band centre). The",
            "  PVT matrix crosses that drive axis with the supply points and the HBT",
            f"  sections/temperatures ({pvt_cell_count()} cells x the drive grid): vcc is",
            f"  `alter vcc=` per unit, the deck's own Vcc line is the {VCC_NOM_V:g} V nominal.",
            "",
            "CHIP BOUNDARY IS RFOUT (node `out`; design/README.md). On the chip side:",
            "  the HBTs, Cblock, Cin and Rb (PDK devices, DR 0008). The DUT subcircuit",
            "  also contains the board choke, bias source and lossy resistors Rin/Rshm/Rsho/Rdchoke",
            "  (DRs 0007 and 0009). The input plane is before Rin. The L-section, Vbsense,",
            f"  Vlsense and the {RL_OHM:g} ohm load are off chip. Lmatch and Cmatch are IDEAL and LOSSLESS (no Q, no",
            "  self-resonance, no inductor model). This bench evidences the spec's FALLBACK",
            "  Output-port cell (`50 ohm, off-chip output match (stated boundary)`) and its",
            "  convention that an off-chip network's loss is NOT counted as the chip's.",
            "  The on-chip-match Target row stays unevidenced while DR 0001 D-1 is open.",
            "",
            "OUTPUT NETWORK (two-element L-section, derived -- not tuned to a result):",
            "",
            f"  COLL --[Cblock {1e12 * net['cblock_f']:g}p, ON CHIP]-- RFOUT |boundary| --[Lmatch]--+--[Rl]",
            "                                                              |",
            "                                                           [Cmatch]",
            "                                                              |",
            "                                                             GND",
            "",
            f"  Ropt  = {net['ropt_ohm']:.6f} ohm at the COLLECTOR",
            f"        = (vswing_v / iq_per_nx_a) / (total Nx) = ({net['loadline_cell']['vswing_v']:g}"
            f" / {net['loadline_cell']['iq_per_nx_a']:g}) / {net['nx_total']}",
            f"        from {net['loadline_record']}, cell",
            f"        supply_nominal_v {net['loadline_cell']['supply_nominal_v']:g} / "
            f"tolerance {net['loadline_cell']['tolerance']} / swing_mode "
            f"{net['loadline_cell']['swing_mode']},",
            f"        over the array this netlist has ({net['n_units']} devices x Nx="
            f"{net['nx']} = {net['nx_total']} Nx). The study's own nx_needed.load_ohm_ideal",
            "        is NOT used: it belongs to the 106-Nx array the study recommends.",
            f"  Q     = sqrt({RL_OHM:g}/Ropt - 1) = {net['q']:.6f}",
            f"  Cmatch= Q/(w0*{RL_OHM:g})          = {1e12 * net['cp_f']:.6f} pF",
            f"  Lmatch= (Q*Ropt + 1/(w0*Cblock))/w0 = {1e9 * net['ls_h']:.6f} nH",
            f"        = {1e9 * net['ls_plain_h']:.6f} nH L-section + "
            f"{1e9 * (net['ls_h'] - net['ls_plain_h']):.6f} nH absorbing Cblock",
            f"  Cblock is {net['cblock_x_ohm']:.4f} ohm reactive at f0 -- "
            f"{100 * abs(net['cblock_x_ohm']) / net['ropt_ohm']:.0f}% of Ropt, so it is",
            "        absorbed in closed form rather than neglected. Ropt is the DESIGN",
            "        TARGET: the external network in series with Cblock. It is NOT the",
            "        load the collector sees. That one also has Rsho in parallel at RFOUT",
            "        and Rdchoke || Lchoke in parallel at COLL, tabulated below as COLL;",
            "        the numerical case for leaving Lchoke alone, at the original design",
            "        point, is issue #116.",
            "",
            "HARMONIC TERMINATIONS ARE NO LONGER THE LABELLED IDEAL-50-OHM DEFAULT:",
            "  external termination (Lmatch + Cmatch || Rl) / design target (external in series",
            "  with Cblock, what the L-section is derived to make real Ropt) / ACTUAL collector",
            "  load (Rsho in parallel at RFOUT, series Cblock, then Rdchoke || Lchoke in",
            "  parallel at COLL) -- arithmetic over ideal elements:",
        ] + [
            f"    {r.label:9s} {r.f_hz / 1e9:7.5f} GHz   ext {r.z_external.real:8.4f} {r.z_external.imag:+8.4f}j"
            f"   target {r.z_coll_target.real:8.4f} {r.z_coll_target.imag:+8.4f}j"
            f"   COLL {r.z_coll.real:8.4f} {r.z_coll.imag:+8.4f}j ohm"
            for r in zrows
        ] + [
            "  Per spec/target-spec.md (\"Harmonic terminations\"), P_out and PAE from this",
            "  bench are NOT comparable with a run under other terminations.",
            "",
            "EXTRACTION NODES (they are not the bare deck's, and that is load-bearing):",
            f"  P_out, H2, H3 from the load's own V and I ({b['p_out_v']}, {b['p_out_i']}) --",
            "    the spec's `DFT of the load voltage/current`. Vlsense is 0 V, so",
            "    v(outl) == v(oload) and the pair is co-located at the resistor.",
            f"  Per-device I_C uses the L-section branch current ({b['ic_sense_i']}, through Vbsense at",
            "    RFOUT) = the current past Rsho, so KCL at COLL and RFOUT is (i(Lchoke) + ",
            "    (v(VCC)-v(COLL))/Rdchoke - i(Vbsense) - v(RFOUT)/Rsho) / "
            f"{net['n_units']}.",
            "    The load branch is NOT that current here: Cmatch shunts part of it.",
            "",
            f"Analytic ceiling for this load line: {net['nx_total']} Nx x "
            f"{net['loadline_cell']['pout_per_nx_w']:g} W = {net['pout_ceiling_w']:g} W = "
            f"{dbm(net['pout_ceiling_w']):.2f} dBm",
            "  (hand arithmetic over the load-line record, NOT a simulated result).",
            "P_DC = full supply Vcc power, bias reference included (Iref is an ideal source from Vcc).",
            "Supply current through Vcc (delivered = -i(vcc)); input current is -i(bs).",
        ],
    )
    body = f"""Vcc vcc 0 dc {VCC_NOM_V}
Vamp amp 0 dc 0.1
Bs src 0 V = v(amp)*sin(2*3.14159265358979*{F0_HZ:.8g}*time)
Rs src in {RS_OHM:g}
Xdut in out vcc 0 sg13g2-pa
* ---- L-section and load branch at the RFOUT pad, in parallel with board Rsho ----
Vbsense out onet 0
Lmatch onet oload {_eng(net['ls_h'])}
Cmatch oload 0 {_eng(net['cp_f'])}
Vlsense oload outl 0
Rl outl 0 {RL_OHM:g}
* Saved set: the load's own V and I (v(outl)/i(vlsense)) for P_out and the harmonics, the
* L-section branch current (i(vbsense)) for per-device I_C, the port/supply waveforms for
* rf_extract, and the collector/base nodes plus the self-heating temperature node of the
* first array device (the {net['n_units']} devices share COLL/VB and are identical, so one is
* representative; the record says so).
.save v(out) v(outl) v(in) v(vcc) v(amp) i(vbsense) i(vlsense) i(vcc) i(bs) i(l.xdut.lchoke) v(xdut.coll) v(xdut.vb) {b['tj_rise_v']}
"""
    return h + dut_block() + body


# --- The AC decks' DC-solve convergence aid (issue #188) -------------------
#
# ngspice's default minimum junction conductance (gmin 1e-12) lets the DC
# operating-point solve of the two AC decks hit a singular matrix inside the
# VBIC card's internal nodes at 125 C ambient on three PVT cells (hbt_bcs /
# 0.80 V and hbt_wcs / 0.72 V and 0.88 V). ngspice's own stepping recovered
# every time -- the completed sweeps' vectors matched a clean solve to
# < 5e-4 dB on every S-parameter -- but klt 0.9.0 cannot recognize that
# recovery for a capture-only AC request: its only independent completion
# signal for a corner without measurements is tran-specific
# (`_waveform_reached_tran_window`), so each corner graded `error` and the
# records withheld the three cells' figures as "did not simulate"
# (2AMLogic/klayout-tools#7120; the diagnosis and the OP/S-parameter
# equivalence evidence are issue #188's). Raising gmin two decades keeps the
# Jacobian regular through the stepping, so the same solve converges with no
# singular-matrix warning and the corner grades `pass` with no diagnostics,
# at a bias and S-parameter response indistinguishable from the default
# (operating-point currents within 6e-5 relative, S-parameters within
# 5e-4 dB). 1e-11 leaves the worst cell (hbt_wcs / 0.72 V / 125 C) singular,
# so 1e-10 is the smallest decade that clears all three.
AC_GMIN = 1e-10


def _ac_deck(title, extra_header):
    # The AC decks are only readable as S-parameters through
    # `sim/lib/sparams.py` `s_from_nodes`, whose 2 v(out)/vs forms are S21/S12
    # only when the source and load resistances are equal (with unequal ones the
    # transducer gain |2 Vout/Vs|^2 is off by Rs/Rl). Port 2 is also driven
    # behind RL_OHM here, so S22 would reference RL_OHM while the record labels
    # it RS_OHM. Refuse to build the deck rather than emit a silently
    # mislabelled S21 / transducer gain / S22 reference; whoever diverges the
    # two constants must teach `s_from_nodes` per-port reference impedances and
    # drop this guard in the same change.
    if RS_OHM != RL_OHM:
        raise ValueError(
            f"unequal port impedances RS_OHM={RS_OHM:g} ohm, RL_OHM={RL_OHM:g} ohm: "
            "sparams.s_from_nodes only supports equal port impedances, so the AC "
            "decks' S21, transducer gain and S22 reference would not be what the "
            "record labels them. Teach sparams.s_from_nodes per-port reference "
            "impedances before diverging the two constants.")
    h = dut_header(title, extra_header + [
        f"Two independent DUT copies so one analysis gives all four S-parameters (reference {RS_OHM:g} ohm):",
        f"  X1: AC source at port 1 (RFIN), {RL_OHM:g} ohm load at RFOUT      -> S11 = 2 v(in1)/vs - 1, S21 = 2 v(out1)/vs",
        f"  X2: AC source at port 2 (RFOUT), {RS_OHM:g} ohm termination at RFIN -> S22 = 2 v(out2)/vs - 1, S12 = 2 v(in2)/vs",
        f"Quiescent point: DC operating point at the cell's Vcc (the request sweeps the PVT",
        f"  matrix: {len(PVT_PROCESS_SECTIONS)} HBT sections x {len(PVT_TEMP_C)} temperatures x "
        f"{len(PVT_VCC_V)} supplies = {pvt_cell_count()} cells, klt `alter vcc=`; the deck's",
        f"  own Vcc line is the {VCC_NOM_V:g} V nominal). The bias is the DUT's own mirror.",
        "Output network: Lchoke IDEAL (no inductor model); Cblock and Cin are PDK cap_cmim and",
        "  Rb a PDK rppd (decision record 0008), nominal figures at the cell's corner; the",
        "  board resistors Rin/Rshm/Rsho/Rdchoke are ideal and dissipate power (DR 0009).",
        f"DC solve: .options gmin={AC_GMIN:g} (issue #188). Start VB and VREF of both copies",
        "  near forward bias. The .nodeset is released before linearisation.",
    ])
    body = f"""Vcc vcc 0 dc {VCC_NOM_V}
Vs1 s1 0 dc 0 ac 1
Rs1 s1 in1 {RS_OHM:g}
X1 in1 out1 vcc 0 sg13g2-pa
Rl1 out1 0 {RL_OHM:g}
Vs2 s2 0 dc 0 ac 1
Rs2 s2 out2 {RL_OHM:g}
X2 in2 out2 vcc 0 sg13g2-pa
Rt2 in2 0 {RS_OHM:g}
.options gmin={AC_GMIN:g}
.nodeset v(x1.vb)=0.7 v(x1.vref)=0.7 v(x2.vb)=0.7 v(x2.vref)=0.7
.save v(in1) v(out1) v(s1) v(in2) v(out2) v(s2)
"""
    return h + dut_block() + body


def ac_gain_deck():
    return _ac_deck("Small-signal gain and S11 over the band (simulated bench, not a result)",
                    ["Sweep: 11 linear points 2400 .. 2483.5 MHz (includes 2441.75 MHz exactly)."])


def ac_stability_deck():
    return _ac_deck("Small-signal stability, 10 MHz - 30 GHz (simulated bench, not a result)",
                    ["Sweep: 50 points/decade, 10 MHz .. 30 GHz (spec: >= 40 pts/decade)."])


def _matrix_request(netlist, analysis, options, corners_extra=None):
    """A bench's PVT-matrix request: the 27 declared cells, one fleet submit.

    The axes are the declared triple, never a per-request corner list, so
    `klt corner-matrix check --request` is clean by construction. The psat
    transient requests state that same triple through `_psat_tran_request`
    instead, which the nominal bare sweep shares (issue #399).
    """
    return bench_gen.request(netlist, analysis, options,
                             process=list(PVT_PROCESS_SECTIONS),
                             temperature_c=list(PVT_TEMP_C),
                             corners_extra=corners_extra, batch=True, passives="corner",
                             osdi=[bench_gen.OSDI_R3_CMC])


def psat_request(variant="bare"):
    b = psat_bench(variant)
    if variant == "bare":
        # The bare deck stays NOMINAL-ONLY. The ratified large-signal rows are
        # judged on the matched bench (the spec's Fallback output-port cell);
        # the bare deck's flat-50-ohm harmonic terminations make its P_out and
        # PAE not comparable with it, so running it across 27 cells would
        # spend 27 x 72 more fleet units evidencing no judged row. Its
        # nominal-cell run remains the item-9 cold start and the termination
        # the matched record's figures are explicitly NOT compared against.
        grid = drive_grid_dbm()
        # `batch_hosts` packs the grid into as few `simlong` jobs as that profile's
        # ceiling allows at this timeout: six jobs of 12 points for the 72-point grid.
        return _psat_tran_request(
            f"{b['name']}.spice", grid, PSAT_BARE_TIMEOUT_S,
            (PROCESS_NOM,), (TEMP_NOM_C,), (VCC_NOM_V,),
            hosts=batch_hosts(len(grid), PSAT_BARE_TIMEOUT_S, BATCH_SIMLONG_MAX_JOB_S),
            image_profile=PSAT_BARE_IMAGE_PROFILE)
    return _psat_match_request(drive_grid_match_dbm())


# The bare sweep's trial unit (operator ruling of 2026-12-24 on #202: one corner first,
# on `simlong`, before the 72-corner sweep): the committed bare request reduced to the
# TOP of its drive grid, as one job. Same deck, options and profile as every sweep unit,
# so a trial that fits its per-unit timeout is that request's most-driven point fitting.
# It names the batch backend itself: under a `batch` host default klt keeps a one-unit
# run on the submitting host, and the figure the ruling waits on is the fleet's.
PSAT_TRIAL_REQUEST_REL = "sim/psat-sweep/psat_sweep_trial.request.json"


def psat_trial_request():
    """The bare sweep's top-drive corner alone, as one fleet job."""
    req = psat_request("bare")
    for key, axis in req["corners"]["supply_v"].items():
        req["corners"]["supply_v"][key] = axis[-1:]
    req["remote"] = {"hosts": 1}
    req["backend"] = "batch"
    return req


# The six port vectors `sparams.s_from_nodes` reads. Declared once, as both
# `complex_vectors` (klt writes them to the complex_vectors.json sidecar) and
# `save_vectors` (the saved set stays these six, not `save all`); both need the
# request to omit `save_mode`.
AC_PORT_VECTORS = ["v(s1)", "v(in1)", "v(out1)", "v(in2)", "v(out2)", "v(s2)"]


AC_TIMEOUT_S = 300


def ac_options(timeout_s=AC_TIMEOUT_S):
    """The AC benches' options; the pilot passes its own per-unit `timeout_s`.

    `timeout_s` leads the dict: the committed requests are serialised in this
    key order, and the pilot's override must not move it.
    """
    return {"timeout_s": timeout_s, "keep_artifacts": True, "waveforms": True,
            "capture_only": True, "complex_vectors": list(AC_PORT_VECTORS),
            "save_vectors": list(AC_PORT_VECTORS)}


def _ac_request(name, analysis):
    """One AC bench's matrix request: the 27 declared cells (supply = Vcc)."""
    req = _matrix_request(
        name,
        analysis,
        ac_options(),
        corners_extra={"supply_v": {"vcc": list(PVT_VCC_V)}},
    )
    # 27 units x 300 s exceeds the fleet's whole-job ceiling in one job, so
    # shard the same way the matched psat bench does (3 jobs of <= 11 units).
    req["remote"] = {"hosts": batch_hosts(pvt_cell_count(), AC_TIMEOUT_S)}
    return req


def ac_gain_analysis():
    """The AC-gain sweep, once: `sim/mc-pilot/gen_mc_pilot.py` runs the same
    `ac_gain_deck()` and so must ask for the same sweep."""
    return {"kind": "ac", "args": f"lin 11 {BAND_LO_HZ:g} {BAND_HI_HZ:g}"}


def ac_gain_request():
    return _ac_request("ac_gain.spice", ac_gain_analysis())


def ac_stability_request():
    return _ac_request(
        "ac_stability.spice",
        {"kind": "ac", "args": "dec 50 10Meg 30G"},
    )


def outputs():
    """{repo-relative path: text}"""
    def j(obj):
        return json.dumps(obj, indent=2) + "\n"
    return {
        "sim/psat-sweep/psat_sweep.spice": psat_deck("bare"),
        "sim/psat-sweep/psat_sweep.request.json": j(psat_request("bare")),
        "sim/psat-sweep/psat_sweep_match.spice": psat_deck("match"),
        "sim/psat-sweep/psat_sweep_match.request.json": j(psat_request("match")),
        "sim/ac-gain/ac_gain.spice": ac_gain_deck(),
        "sim/ac-gain/ac_gain.request.json": j(ac_gain_request()),
        "sim/ac-stability/ac_stability.spice": ac_stability_deck(),
        "sim/ac-stability/ac_stability.request.json": j(ac_stability_request()),
        # The declared matrix, once, in the two shapes `klt corner-matrix`
        # checks: the 27-cell box (AC benches) and its drive-crossed
        # expansion (the matched psat bench). Committed next to the benches
        # they gate, regenerated only here.
        PVT_MATRIX_REL: j(pvt_matrix()),
        PSAT_MATCH_MATRIX_REL: j(psat_match_pvt_matrix()),
        # The P1dB linear-reference probe's request (issue #192): the committed
        # matched deck under a sparse low-drive axis. No deck of its own and no
        # declared-matrix file -- it is not a matrix bench.
        P1DBREF_PROBE_REQUEST_REL: j(p1dbref_probe_request()),
        # The bare sweep's trial unit (the #202 ruling's one corner first): the
        # committed bare request at its top drive point alone. No deck of its own.
        PSAT_TRIAL_REQUEST_REL: j(psat_trial_request()),
    }


def main(args):
    return bench_gen.write_or_check(
        outputs(), args, "gen_dut_benches.py", REPO,
        "python3 -I sim/lib/gen_dut_benches.py",
        ok_message="committed decks match design/netlist/sg13g2-pa.spice "
                   f"(sha256 {netlist_sha256()[:12]})")


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
