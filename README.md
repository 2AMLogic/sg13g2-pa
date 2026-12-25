# sg13g2-pa

A SiGe HBT power amplifier on
[IHP SG13G2](https://github.com/IHP-GmbH/IHP-Open-PDK), IHP's open-source
130 nm SiGe BiCMOS PDK — designed by AI agents driving
[klayout-tools](https://github.com/2AMLogic/klayout-tools) and the
open-source xschem + ngspice flow.

**The core spec is ratified. The first topology has provisional results across a
27-cell process, voltage and temperature (PVT) matrix.**

**No bench row below is a pass claim against the ratified spec.** Every
matched-Psat cell is flagged `BREAKDOWN VIOLATION; OUTSIDE MODEL WINDOW`
(peak `V_CE` 3.781–5.375 V against the ~1.4 V minimum BVCEO documented
below), so those figures are outside the VBIC model card's validity window and
are not quoted as passes.

- **Spec.** The core rows of [`spec/target-spec.md`](spec/target-spec.md) are
  ratified by
  [decision record 0001](spec/decision-records/0001-ratify-target-spec.md),
  amended for the Device-stress row by
  [DR 0002](spec/decision-records/0002-device-stress-target-cell.md). The rows
  marked DRAFT in the table below are **not** ratified, and the
  inductor/passive-model source is deferred on an operator decision
  (DR 0001, D-1).
- **Topology.** A single-stage `npn13g2` array,
  [DR 0003](spec/decision-records/0003-first-topology-single-npn13g2.md) —
  **PROPOSED, not ratified.** A schematic and its derived netlist are
  committed.
- **Layout.** Every unit cell of DR 0003's sizing, **routed**: 140 `npn13G2`
  unit cells on the array (14 devices × `Nx=10`, one column each) and 10 on
  the bias branch, collectors to `COLL`, bases to `VB`, emitters to `GND`,
  with labelled pin shapes and no pads for `RFIN`, `RFOUT`, `VCC`, `GND`,
  `COLL` and `VREF`. Also drawn on chip: `Rb` as a PDK `rppd`, one substrate
  tap, and `Cin` and `Cblock` as 12-tile PDK MIM arrays whose cards state the
  drawn plate order ([DR 0008](spec/decision-records/0008-schematic-pdk-passive-models.md)).
  `Lchoke` and `Iref` are off-chip
  ([DR 0007](spec/decision-records/0007-lchoke-iref-off-chip.md);
  [`layout/README.md`](layout/README.md)). DRC is clean on that stream, its
  connectivity check matches the netlist, and **LVS matches the schematic on
  the PDK's own runset** (`klt lvs`, `klayout-runset` engine, `status: match`,
  150 unit HBTs paired as `m=140` and `m=10`; one warning, `VB` a
  layout-only pin). The DRAFT EM row is not met at the worst-cell current.
  ([`manifests/README.md`](manifests/README.md), "T1 item 4").
- **Simulation.** Both AC benches now report figures for all 27 PVT cells,
  including the three 125 °C cells recovered with `gmin=1e-10`. Every cell
  misses the input-match Fallback and the small-signal stability requirement.
  See the [gain and input-match record](sim/ac-gain/records/20261124-112319-1e34f506.md)
  and [stability record](sim/ac-stability/records/20261124-112453-1e34f506.md).
  The matched Psat bench simulated all 27 cells and extracted figures for 25.
  At two cold cells the drive steps were too coarse to extract the figures.
  All three benches ran on a DUT with ideal passives, and the Supply row is
  still DRAFT; since DR 0008 the netlist states `Rb`, `Cin` and `Cblock` as
  PDK devices, and the records will say so when the benches re-run.
  The matched bench uses an ideal, lossless off-chip L-section at the spec's
  *Fallback* output boundary. The *Target* on-chip match awaits the passive
  model decision in DR 0001 D-1. See [bench conditions and records](sim/README.md).

Per-item state is the signoff record's to report, not this file's — see **T1
status** just below. The near-term plan is [`WORK_PLAN.md`](WORK_PLAN.md).

**T1 status.** The tier verdict is graded by `klt signoff`, not read by hand;
the verdict of record is
[`manifests/sg13g2-pa.signoff.json`](manifests/sg13g2-pa.signoff.json), and
[`manifests/README.md`](manifests/README.md) says how it is regenerated and
checked in CI.

**Built agent-native.** Every specification, decision record, testbench, and
line of documentation here is produced by AI agents working from a ratified
spec and an append-only evidence trail — not human-authored work that agents
merely assisted with. Verification is the product: every claim traces to a
recorded result that states its corner and testbench, and PVT-matrix coverage
is graded by the signoff record (item 5), not asserted here. Where the agents
hit friction with the open-source tooling — most often
[klayout-tools](https://github.com/2AMLogic/klayout-tools) — that friction is
filed as a public issue against the tool itself, so the fix benefits everyone
using SG13G2, not just this repo.

## Why this block, on this PDK

The receive side of the SG13G2 RF canaries (`sg13g2-lna`, `sg13g2-mixer`)
is small-signal. A power amplifier is the transmit-side counterpart and the
opposite kind of problem: large-signal, efficiency-driven, and bounded by
breakdown rather than noise.

That makes it a hard, honest test of the open PDK and tools:

- **Breakdown sets the design.** SG13G2's PDK documents three HBT flavours.
  The high-speed `npn13g2` / `npn13g2l` have a collector-emitter breakdown
  (BVCEO) of about 1.4 V minimum; `npn13g2v` trades fT for a higher BVCEO,
  about 2.2 V minimum. A PA's collector swings well beyond its supply, so
  device choice, stacking and the load line are first-order decisions.
- **The model card has a validity window.** The VBIC HBT models are
  characterized over a stated `V_CE` range; a PA's peak swing can leave it.
  Every result has to say where it sits relative to that window.
- **The output network is passive-limited.** The output match and any
  harmonic termination need inductors. Their models, losses and
  self-resonance are where an open-PDK PA is most likely to be wrong.
- **Thermal and electromigration limits** on the output devices and the
  top-metal routing become first-order, which exercises the rule deck in
  places a small-signal block never reaches.

## Scope

- **In scope**: a driver and output stage, their bias, the on-chip output
  match (or a stated off-chip boundary), and the testbench load.
- **Not in scope**: the upconversion mixer, the LO, a transmit/receive
  switch, and any linearization (digital predistortion, envelope tracking).

## Target specification (see [`spec/target-spec.md`](spec/target-spec.md))

Ratified by [decision record 0001](spec/decision-records/0001-ratify-target-spec.md)
on approval of its PR. Rows marked DRAFT are not ratified yet. The spec file
is authoritative; this table is a summary of it and must match it. All rows
are *targets*, not results. The band follows the sibling LNA's ratified band
(`sg13g2-lna` `50728637`) so the RF canaries share one frequency plan.

| Parameter | Fallback | Target | Stretch |
|---|---|---|---|
| Band | 2400–2483.5 MHz | 2400–2483.5 MHz | — |
| Saturated output power | > +10 dBm | > +15 dBm | > +20 dBm |
| Output P1dB | > +7 dBm | > +12 dBm | > +17 dBm |
| Power gain | > 10 dB | > 15 dB | > 20 dB |
| Peak PAE | > 15% | > 25% | > 35% |
| PAE at back-off (Psat − 6 dB) — DRAFT | reported, no threshold | reported, no threshold | — |
| Input match (S11) | < −8 dB | < −10 dB | < −15 dB |
| Ports | 50 Ω, off-chip output match | 50 Ω, on-chip output match | — |
| Inductor / passive models — DRAFT | each inductor's source, Q and self-resonance stated at every use; source deferred (operator `consumes` decision) | same | — |
| Stability, small-signal | μ > 1, 10 MHz–30 GHz, every corner (k, \|Δ\|, negative-resistance check reported) | same | — |
| Stability, large-signal — DRAFT | no sustained non-harmonic line, threshold not set | same | — |
| Supply — DRAFT | single rail, nominal set by the first load-line study, ±10% | same | — |
| Device and stacking — DRAFT | single `npn13g2` first; stack or `npn13g2v` only if the target cannot close with margin | same | stack/`npn13g2v` for +20 dBm only |
| Device stress | no device beyond its documented breakdown over the full swing, every corner | same, inside the model card's validity window | — |
| Thermal, electromigration — DRAFT | junction temperature reported; PDK current-density limits applied after layout | same | — |
| Harmonics (2nd, 3rd) — DRAFT | reported at Psat and Psat − 6 dB, no threshold | same | — |
| Area — DRAFT | reported | reported | — |
| Signoff | DRC + LVS clean | DRC + LVS clean, post-layout re-verified | — |

Maturity ladder: spec ratified → device and passive characterization →
schematic simulated across PVT → layout DRC/LVS-clean → post-layout
re-verification → shuttle seat → measured silicon.
The `npn13g2` load-line study and provisional schematic PVT runs are recorded.
Passive characterization awaits the inductor-source decision (DR 0001 D-1).
The completed layout is DRC-clean, its connectivity check matches the
netlist, and LVS matches the schematic on the PDK's own runset.

## Tool flow

- **Design and simulation**: xschem + ngspice with the SG13G2 VBIC HBT
  models; S-parameter benches for match and stability, transient
  large-signal benches for output power, compression and efficiency.
- **Layout, DRC, LVS**: klayout-tools (`klt`).

## Reproduce

Every committed result has one documented command. Run them from the repo
root. `scripts/setup-env.sh` fetches the pinned PDK and builds the OSDI models
into `~/.cache/sg13g2-pa`; it installs nothing host-wide. Simulation grids go
through `klt sim` (the Spot batch fleet on dispatch workers via
`KLT_SIM_BACKEND=batch`) and are never hand-launched as `ngspice -b` loops.

| Result | Command | Output |
|---|---|---|
| Environment (PDK + OSDI) | `scripts/setup-env.sh` (`--check` verifies only, offline) | `~/.cache/sg13g2-pa` |
| Toolchain smoke (inverter corners, one `npn13g2` operating point) | `sim/smoke/run_smoke.sh` | `sim/smoke/records/` |
| Known-answer check of `sim/lib/rf_extract.py` | `sim/known-answer/run.sh` (`--wrong-load` is the negative control and is expected to exit 1) | `sim/known-answer/records/` |
| DC thermal-node known-answer check | `sim/known-answer-thermal/run.sh` | `sim/known-answer-thermal/records/` |
| `npn13g2` device load-line study | `sim/device-npn13g2/run_device.sh` | `sim/device-npn13g2/records/` |
| Monte Carlo pilot for HBT process variation and mismatch at the nominal cell | `sim/mc-pilot/run_mc_pilot.sh` | `sim/mc-pilot/records/` |
| Psat, P1dB, peak PAE, large-signal S11, device stress and harmonics | `sim/psat-sweep/run_psat_sweep.sh` for the bare 50 Ω nominal cell, or `sim/psat-sweep/run_psat_sweep.sh --match` for the 27-cell off-chip match | `sim/psat-sweep/records/` |
| Power gain and small-signal S11 over the band | `sim/ac-gain/run_ac_gain.sh` | `sim/ac-gain/records/` |
| Small-signal stability (μ, μ', k, \|Δ\|, negative-resistance check, 10 MHz–30 GHz) | `sim/ac-stability/run_ac_stability.sh` | `sim/ac-stability/records/` |
| PA layout reproduces from the committed netlist | `layout/pa/generate.sh --check` | pass/fail on stdout; binds `layout/pa/sg13g2_pa.gds` and `layout/pa/provenance.json` |
| PA DRC report is fresh against the committed stream and deck | `uvx --from "klayout-tools==0.10.9" klt drc --check layout/reports/drc-klt-0.10.9.json` | `status: match` on stdout; the report is `layout/reports/drc-klt-0.10.9.json` |
| PA layout connectivity against the netlist | `layout/pa/check-connectivity.sh` (writes a dated, append-only report) | `match` and exit 0 on stdout; the report is `layout/reports/connectivity-klt-0.10.9-<date>.json` |
| LVS reference reproduces from the committed netlist (decision record 0007) | `python3 -I layout/pa/lvs_reference.py --check` | `status: match` on stdout; the reference is `layout/pa/lvs-reference.spice` |
| PA LVS report is fresh against the committed stream, reference and runset | `uvx --from "klayout-tools==0.10.9" klt lvs --check layout/reports/lvs-runset-klt-0.10.9.json` | `status: match` on stdout; the report is `layout/reports/lvs-runset-klt-0.10.9.json` (`status: match`, engine `klayout-runset`) |
| Layout smoke DRC/LVS (reference cell, not the PA) | the `klt drc` / `klt lvs` commands in [`layout/smoke/README.md`](layout/smoke/README.md) | `layout/smoke/reports/` |
| Tier verdict of record | the `klt signoff --manifest` command in [`manifests/README.md`](manifests/README.md) | `manifests/sg13g2-pa.signoff.json` |
| Unit tests | `python3 -m pytest sim/lib layout` (needs only numpy and pytest) | stdout |

The environment, smoke, known-answer, device load-line, Monte Carlo pilot, layout-smoke, tier
verdict and unit-test rows are toolchain, characterization or hygiene checks,
not PA design results. The five rows for the DUT benches, the layout generator
and the PA DRC, connectivity and LVS rows cover the proposed PA, under a
PROPOSED topology, so none of them is a pass claim against the ratified spec;
the committed simulation records were made through ideal passives. Each
simulation record states its corner, testbench and findings. The DRC and LVS
reports cover the completed layout. The three bench scripts,
`layout/pa/generate.sh --check` and `layout/pa/check-connectivity.sh` need the
PDK (`scripts/setup-env.sh` first); `klt drc --check`, `klt lvs --check`,
`lvs_reference.py --check`, the tier verdict and the unit tests do not.

## Repo layout

```
spec/          ratified spec + decision records
design/        schematics / netlists (xschem)
sim/           testbenches + PVT corner results (ngspice)
layout/        GDS + DRC/LVS reports (klayout-tools driven)
measurements/  silicon characterization (empty until tape-out)
```

## License

Apache License 2.0 — see [LICENSE](LICENSE).
