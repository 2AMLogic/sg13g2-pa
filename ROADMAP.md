# Roadmap

`sg13g2-pa` is a 2.4 GHz SiGe HBT power amplifier on IHP SG13G2, built to
exercise the open PDK and `klt` on a large-signal, breakdown-limited block.

This file states direction, not status. Per-item state is the signoff
record's to report: the verdict of record is
[`manifests/sg13g2-pa.signoff.json`](manifests/sg13g2-pa.signoff.json), and it
wins over anything written here. Open work is in
[`WORK_PLAN.md`](WORK_PLAN.md), the generated label snapshot;
[`WORK_LOG.md`](WORK_LOG.md) is the merge history.

## Next

- **PVT matrix (item 5, `unmet / no_evidence`).** [PR #193](https://github.com/2AMLogic/sg13g2-pa/pull/193)
  recorded the provisional matrix on an earlier design.
  Re-run `ac-stability`, `ac-gain` and the matched Psat sweep on the current
  design. Simulate all 27 cells (three HBT corners, −40 / 27 / 125 °C,
  nominal supply and ±10 %) and judge every cell against the ratified rows
  without softening their limits. The supply row is still DRAFT.
  [#251](https://github.com/2AMLogic/sg13g2-pa/issues/251) tests how raising
  the reference current from 1 to 2 mA affects matched output P1dB, Psat
  and peak PAE.
  [#351](https://github.com/2AMLogic/sg13g2-pa/issues/351) tracks the fleet
  cold-start re-attestation on the pinned klt 0.10.0 simulation client.
  Item 9 remains `unmet / stale_evidence`.

## Later

- **Post-layout re-verification** (item 7) remains `unmet / no_evidence`.
  The choke and `Iref` are off-chip (DR 0007). The inductor model for an
  on-chip match is still open (DR 0001 D-1).
- **Ratify the DRAFT rows** with a decision record. First question: does the
  0.040 V margin to BVCEO(min) at 0.8 V +10 % (DR 0003) survive a real,
  reactive load, or is 0.7 V the nominal?
- **Monte Carlo evidence (item 6) and the characterization report (item 8).**
  Issue #174 closed with the [Monte Carlo pilot](sim/mc-pilot/records/20261120-202416-725d438.md)
  and the statistical rows proposed in [DR 0005](spec/decision-records/0005-statistical-rows.md).
  In the pilot, array currents differed within a draw only under the pinned
  mismatch card. The runner refused both HBT mismatch-switch probes at the
  time. The upstream issue has since closed
  ([klayout-tools#5486](https://github.com/2AMLogic/klayout-tools/issues/5486)).
  The operator still needs to ratify statistical rows for a `klt yield`
  campaign or declare the gap. Item 6 remains `unmet`.
- **`npn13g2v` or a stack.** First question: does the large-signal bench show
  the target cannot close on one `npn13g2` with margin? If so, repeat the
  load-line study completed in #21 on that flavour's card first.
- **Shuttle seat and measured silicon**, the README ladder's last rungs.

## Completed

- **Nominal small-signal stabilisation and input match.** [PR #186](https://github.com/2AMLogic/sg13g2-pa/pull/186)
  closed #172. At the nominal cell, simulated μ stayed above 1 from 10 MHz
  to 30 GHz and small-signal S11 at the board input stayed below −10 dB
  across the operating band.
- **LVS and supply ERC.** Issue #39 closed when the die matched the schematic
  reference on the PDK runset (item 4 `met`). [PR #405](https://github.com/2AMLogic/sg13g2-pa/pull/405)
  closed #42. Item 11 is `met` on the [supply ERC report](layout/reports/erc-klt-0.10.9.json)
  and the [item 4 LVS report](layout/reports/lvs-runset-klt-0.10.9.json).
- **PA DRC rerun.** The pinned klt 0.10.9 includes the square-contact coverage
  fix that closed klayout-tools#5435 ([upstream PR #5447](https://github.com/2AMLogic/klayout-tools/pull/5447)).
  The [PA DRC report](layout/reports/drc-klt-0.10.9.json) records zero
  violations. All 14 inapplicable rules cover NWell geometry absent from
  the stream. The stream contains four 0.160 × 0.160 µm square contacts on
  layer 6/0, and the deck checked both `cont.width.1` and `cont.space.1`.

## Not planned

- Upconversion mixer, LO, T/R switch and any linearization (README scope).
- Stacking or `npn13g2v` to chase the +20 dBm stretch before +15 dBm closes.
- Relaxing a ratified row, waiving a DRC rule or hand-editing a GDS or an
  envelope to obtain a `met`.
- Any claim of foundry signoff: the DRC verdict is a curated open-source
  deck's, with its coverage gaps stated.
