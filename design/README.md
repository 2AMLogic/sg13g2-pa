# design

Design sources for the PA: one xschem schematic, a project-local `xschemrc`,
and the SPICE netlist derived from them. T1 item 1 (design sources) attests
this set; see [`attest/item1.json`](../attest/item1.json).

## Contents

| File | Role |
|---|---|
| `sg13g2-pa.sch` | Source. Single flat schematic with three labelled groups: PA core, bias, matching / bias feed |
| `xschemrc` | Source. Symbol search path: xschem's stock `devices/` plus the PDK's `libs.tech/xschem` (`sg13g2_pr/npn13G2.sym`, `rppd.sym`, `cap_cmim.sym`). Reads `$PDK_ROOT` and `$PDK` |
| `netlist/sg13g2-pa.spice` | Derived by `klt netlist --block`; an includable `.subckt sg13g2-pa RFIN RFOUT VCC GND`. Never hand-edited |

The schematic is a single flat sheet rather than three sub-schematics: with
one stage there is no hierarchy to justify symbols for each part. The three
groups are labelled on the sheet.

## Topology and what it is (and is not)

Taken as-is from [`spec/decision-records/0003-first-topology-single-npn13g2.md`](../spec/decision-records/0003-first-topology-single-npn13g2.md),
which is **PROPOSED, not ratified**:

- Device `npn13G2`; 14 instances of `Nx=10` in parallel (140 Nx units); a
  single common-emitter stage, no stack.
- Supply nominal 0.8 V. The supply is a testbench matter (`VCC` is a port);
  the netlist carries no source. Supply, flavour and thermal spec rows stay
  DRAFT.
- **Matching: one ideal element and two PDK capacitors.** `Lchoke` (VCC to
  collector) is lossless, with no self-resonance, and off-chip (decision
  record 0007). `Cblock` (top plate on the collector, bottom plate on
  `RFOUT`) and `Cin` (top plate on the base bus, bottom plate on `INM`, the
  stabilisation network's tap node) are
  PDK `cap_cmim` devices, 12 tiles of 74.5 x 74.5 um each, 100.05 pF nominal
  at the typical corner ([decision record 0008](../spec/decision-records/0008-schematic-pdk-passive-models.md)).
  Their values (100 nH, 100 pF, 100 pF) are non-tuned placeholders for bias
  feed and DC blocking, not a match, and are not derived from any band.
  `RFOUT` is the off-chip match boundary. The band follows `sg13g2-lna`'s
  ratified band and has not been cited here yet. Any Pout or PAE figure
  derived from this netlist is **through an ideal inductor**; figures in the
  records before decision record 0008 are through ideal passives altogether.
- **Stabilisation and input match (issues #172 and #185): four ideal resistors, lossy
  by design.** `Rin` (22 Ω, series between `RFIN` and the `Cin` tap node
  `INM`) and `Rshm` (47 Ω, shunt `INM` to GND) form a **lossy resistive
  input match** — no inductor is added (DR 0001 D-1 open), so this is an
  explicitly labelled ideal-element match whose gain cost is paid in S21, not
  a lossless match. `Rsho` (1 kΩ, shunt at `RFOUT`) damps the output port at
  the bottom of the swept range, where `Cblock` leaves it a near-lossless
  reactance. `Rdchoke` (150 Ω, in parallel with `Lchoke`) damps the
  bias-feed/collector resonance below the band. [DR 0009](../spec/decision-records/0009-board-stabilisation.md)
  places all four on the board for this iteration. The simulation models their
  resistance only. Board node `INM` lands on the die pad marked `RFIN`.
  `Cin` DC-isolates the input shunt from the mirror bias.
- **Bias** is an ideal 1 mA reference current into a diode-connected
  `npn13G2` (`Nx=10`), mirrored 1:14 to the array through `Rb`, a PDK
  `rppd` of 0.5 x 1.675 um with its substrate on GND (1.000 kOhm nominal at
  the typical sheet resistance; decision record 0008). The 1 mA, the 1 kOhm
  and the resulting quiescent current are placeholders: the bias point is
  set against the load-line record by the large-signal bench, not by this
  issue. No temperature or beta compensation is modelled.
- No inductor model is used and no `sg13g2-vco` inductor number appears. The
  `consumes` question (DR 0001 D-1) stays open and flagged.
- At nominal bias the minimum in-band S21 is 12.565 dB with these board
  resistors, which must be 1 % parts. The [input-network comparison](../sim/ac-gain/records/20261230-141308-cf6645b6-input-sweep.md)
  reports both band-edge power budgets and links the stability sweep.

## Regenerate the netlist

`klt netlist` owns the xschem invocation (headless flags, hang kill); never
run `xschem` directly. It needs xschem and the pinned SG13G2 PDK
(`sim/pdk.json`: `v0.3.0`); `source sim/env.sh` sets `PDK` and `PDK_ROOT`.

```console
source sim/env.sh
uvx --from "klayout-tools==0.10.9" klt netlist design/sg13g2-pa.sch \
    -o design/netlist/sg13g2-pa.spice --rcfile design/xschemrc --block --relative-paths
```

The generation command writes a repository-relative schematic path so the
netlist has the same bytes in different worktrees.

## Check for drift (non-mutating)

```console
uvx --from "klayout-tools==0.10.9" klt netlist design/sg13g2-pa.sch \
    -o design/netlist/sg13g2-pa.spice --rcfile design/xschemrc --block --check
```

Exit `0` (`status: match`) when the committed netlist is what the schematic
produces, `3` (`status: drifted`) when it is not. The comparison is
normalised: the header lines `klt netlist` writes (`klt-netlist-inputs`,
`sch_path`) name the run and are not compared. Nothing is written. Shown
at creation: changing `100n` to `101n` in the committed netlist makes this
exit `3`; restoring it exits `0`. A stock CI runner has neither xschem nor
the PDK, so the inventory marks this check `local_only`: `klt signoff
--attest 1 --check` re-hashes the files there and skips this command,
reporting its committed outcome.

After any change to the schematic, `xschemrc` or the netlist, re-attest and
regenerate the verdict record, in that order (see
[`manifests/README.md`](../manifests/README.md)).
