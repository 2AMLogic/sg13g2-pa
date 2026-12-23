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

- **Small-signal stabilisation and input match** (#172). Done when
  `ac-stability` and `ac-gain` records at the nominal cell show mu > 1 over
  10 MHz to 30 GHz and S11 < -8 dB (Fallback), with every added element's
  source stated. Unblocked: the off-chip match bench (PR #120) fixes the load
  the device sees.
- **Provisional PVT matrix on the three DUT benches** (3 HBT corners, -40 /
  27 / 125 C, supply +/-10 %). The matrix benches and their provisional
  records landed with #173 (all three benches, every simulated cell window-
  and breakdown-labelled, Supply row still DRAFT). What remains is design
  work the matrix exposed, not bench work: every cell misses Stability and
  Input match (#172), P1dB is missed in every reduced cell and Psat / peak
  PAE fall under their Fallback rungs in the worst cells (#192), and three
  125 C cells do not simulate on the two AC benches (#188; the psat
  transients simulated all 27 cells, and two cold `hbt_bcs` cells refused
  their reduction on drive-grid granularity -- recorded as findings, not
  passes). Done when a re-run of the three benches after #172/#188/#192
  shows every cell simulated with the ratified rows judged without
  softening.
- **LVS `match` for item 4** (the layout at DR 0003's unit-cell sizing, the
  schematic's passives as PDK devices, and `klt lvs` on the PDK's own runset).
  Done: `status: match` on 2026-12-22, item 4 `met`; #39. Left open by it:
  the DUT bench requests moved with the schematic (DR 0008), so the item-9
  cold-start attest is stale until the benches re-run on the fleet (#351).
- **Re-run the PA DRC on a klt release that includes the fix for
  [klayout-tools#5435](https://github.com/2AMLogic/klayout-tools/issues/5435)**
  (closed upstream). Done when the cited report no longer grades
  `cont.width.1` and `cont.space.1` as `checked` on a stream with no square
  contacts. No issue; the release carrying the fix was not identified here.

## Later

- **ERC supply evidence** (item 11, #42, on the item-4 report) and
  post-layout re-verification (item 7). The complete layout and the LVS
  `match` landed (#39); the choke and `Iref` are off-chip (DR 0007), so the
  open passive question is the inductor model for an on-chip match (DR 0001
  D-1).
- **Ratify the DRAFT rows** with a decision record. First question: does the
  0.040 V margin to BVCEO(min) at 0.8 V +10 % (DR 0003) survive a real,
  reactive load, or is 0.7 V the nominal?
- **Monte Carlo evidence (item 6) and the characterization report (item 8).**
  The first question — which ratified rows are statistical — is answered in
  proposal by [DR 0005](spec/decision-records/0005-statistical-rows.md)
  (PROPOSED; #174), on the feasibility evidence of the
  [mc-pilot](sim/mc-pilot/records/20261120-202416-725d438.md): the simulated array
  currents differed within a draw only under the pinned mismatch card.
  The pilot recorded two refusals for HBT mismatch-switch probes
  ([2AMLogic/klayout-tools#5486](https://github.com/2AMLogic/klayout-tools/issues/5486)).
  Item 6 stays `unmet` until the operator ratifies statistical rows (then a
  `klt yield` campaign) or declares the gap.
- **`npn13g2v` or a stack.** First question: does the large-signal bench show
  the target cannot close on one `npn13g2` with margin? If so, the #21
  load-line study is repeated on that flavour's card first.
- **Shuttle seat and measured silicon**, the README ladder's last rungs.

## Not planned

- Upconversion mixer, LO, T/R switch and any linearization (README scope).
- Stacking or `npn13g2v` to chase the +20 dBm stretch before +15 dBm closes.
- Relaxing a ratified row, waiving a DRC rule or hand-editing a GDS or an
  envelope to obtain a `met`.
- Any claim of foundry signoff: the DRC verdict is a curated open-source
  deck's, with its coverage gaps stated.
