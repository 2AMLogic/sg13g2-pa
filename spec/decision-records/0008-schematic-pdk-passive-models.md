# 0008: The schematic states `Rb`, `Cin` and `Cblock` as PDK devices

- **Status**: **RECORDS THE SELECTION THAT CLEARED THE HOLD ON #39.** No row of
  [`spec/target-spec.md`](../target-spec.md) is edited and no ratified row is
  relaxed. This record writes down the schematic-to-layout correspondence the
  closing LVS run compares against, and the nominal values and model
  provenance that make the schematic reproducible.
- **Date**: 2026-12-22 (recorded); the selection is dated 2026-12-12
- **Decided by**: fleet-decide round `20261212-r38`, question `r38-q24`,
  option `a`, auto-selected under `--yolo` at 87 % confidence and **not** an
  attended operator ruling; the scope was then approved by the Champion on
  #39 (2026-12-22). Recorded by a builder agent.
- **Issue**: [#39](https://github.com/2AMLogic/sg13g2-pa/issues/39) (item 4,
  the closing LVS run); it answers the correspondence question
  [0007](0007-lchoke-iref-off-chip.md) and the closing-run attempt of
  2026-12-10 left open
- **Answers**: how the netlist's passive cards correspond to the devices the
  layout draws, which the PDK's LVS runset refused to compare as ideal value
  cards

## The selection

**Option `a`: the layout follows the DR 0003 simulated schematic sizing, and
`Rb`, `Cin` and `Cblock` are expressed as PDK devices with geometry, so
`klt lvs` compares them one for one.**

The layout draws every unit cell DR 0003 states (14 x `Nx=10` on the array
and `Nx=10` on the bias branch, 150 unit cells), and the schematic's three
on-chip passives become PDK device cards at the geometry the layout already
drew under the standing ruling that they are on-chip ([0007](0007-lchoke-iref-off-chip.md)).
`Lchoke` and `Iref` stay off-chip and ideal exactly as 0007 records; their
treatment is not changed here.

## The cards

The schematic instantiates the PDK's own xschem symbols
(`sg13g2_pr/rppd.sym`, `sg13g2_pr/cap_cmim.sym`, IHP-Open-PDK `v0.3.0`,
`sim/pdk.json`). `klt netlist` writes them as subcircuit calls, which is the
form both consumers read: ngspice resolves them to the PDK compact models,
and `klt lvs` (`reference.form: "subckt-call"`) writes the native card the
IHP runset's reader pairs with.

| Card in `design/netlist/sg13g2-pa.spice` | Nominal value | Drawn as | Model |
|---|---|---|---|
| `XRb VB VREF GND rppd w=0.5u l=1.675u m=1 b=0` | 1.000 kOhm | an `rppd` body of 0.5 x 1.675 um, substrate on GND | `resistors_mod.lib` `rppd`, typical `rsh` 260 Ohm/sq (`res_typ`), Verilog-A `r3_cmc` |
| `XCin VB RFIN cap_cmim w=74.5u l=74.5u m=12` | 100.05 pF | 12 MIM tiles of 74.5 um, top plate `VB`, bottom plate `RFIN` | `capacitors_mod.lib` `cap_cmim`, typical `cap_carea` 1.5 fF/um2 (`cap_typ`) |
| `XCblock COLL RFOUT cap_cmim w=74.5u l=74.5u m=12` | 100.05 pF | 12 MIM tiles of 74.5 um, top plate `COLL`, bottom plate `RFOUT` | as `Cin` |

**Plate order.** The PDK's LVS reader takes a `cap_cmim` card's two nodes as
`mim_top`, `mim_btm` in that order, and the runset extracts the TopMetal1
plate as the top. So node 1 is the top plate and node 2 the bottom plate:
`Cin` is `VB RFIN` and `Cblock` is `COLL RFOUT`. The earlier netlist's
`Cblock RFOUT COLL` named the pad side first and compared reversed against
the drawn plates; the layout's choice of which plate sits on the pad nets is
unchanged (0007's follow-up), and only the card now states it.

**The resistor's order and substrate.** Node 1 (`P`) is the VB end, node 2
(`M`) the VREF end, and the third node is the substrate, `GND`: the net the
HBTs' substrate terminal names and the one drawn tap is on. `rppd` is a
three-terminal card; a two-terminal one does not compare.

## The nominal values, and what they are

The three figures are **nominal, from the compact models' typical
parameters, not extracted and not a corner**:

- `Rb`: R = rsh x leff / weff + 2 x rz with weff = w + 6 nm, rz = 35 Ohm.um /
  w and the typical rsh of 260 Ohm/sq, gives 1.000 kOhm at l = 1.675 um. The
  corner rsh (234 to 286 Ohm/sq) moves the sheet part by about -10 % to
  +10 %. The PDK symbol's own display formula omits the 140 Ohm of head
  resistance and prints about 861 Ohm; the schematic sets the label `value`
  to `1k` and the netlist carries only the geometry.
- `Cin`, `Cblock`: CJ x area + CJSW x perimeter with CJ = 1.5 fF/um2 and
  CJSW = 40 aF/um gives 8.337 pF per tile and 100.05 pF per capacitor. The
  `cap_carea` corners (0.9x of CJ at the low corner) move it by the same
  fraction. The tiles' series resistance (55 mOhm in the model) and the
  Metal5 bottom plates' coupling to the substrate are not modelled beyond
  what `cap_cmim` states.

The values are the placeholders DR 0003 left: untuned, not a match, and not
derived from any band. Whether 100 pF suits the design remains the
operator's question (0007); nothing here sizes it.

## What this implies

1. **The simulation DUT changes with the netlist.** The bench decks inline
   `design/netlist/sg13g2-pa.spice` verbatim. A deck for the new netlist
   loads the capacitor and resistor corner sections beside the HBT one
   (`cap_<corner>`, `res_<corner>`), so each PVT cell is one coherent corner,
   and preloads the resistor's compiled OSDI model (`r3_cmc.osdi`). One
   nominal cell of the ac-gain and of the psat deck was simulated locally
   on 2026-12-22 at klt 0.10.0 and ngspice-47 to show both decks run; no
   corner matrix or Monte Carlo run was made, and every simulated record in
   `sim/` still states the netlist it ran on. The committed AC decks stay
   the ones the archived AC records ran on until those benches are re-run
   (the batch fleet had no capacity on 2026-12-22); `gen_dut_benches.py
   --check` names them.
2. **Every simulated figure before this record is "through ideal
   passives".** The records under `sim/*/records/` are append-only and keep
   that label, which was true of the DUT they ran. The record renderers now
   say the choke is ideal and the three other passives are PDK devices.
3. **The item-1 envelope moves** (the schematic and the netlist it hashes),
   and with it every envelope and the signoff record, at the one pin.
4. **The LVS reference is still 0007's derivation**, unchanged: delete the
   `Lchoke` and `Iref` cards, append `COLL` and `VREF` to the ports, change
   nothing else. The passives ride along as the cards above.

## What this record does not decide

- It ratifies no spec row and tunes no value.
- It does not revisit 0007's off-chip boundary or its open questions (the
  capacitor values' fitness, the tap's adequacy, which resistor type the
  design intends: `rppd` is now the schematic's, and it is the layout's
  choice carried up).
- It does not source an inductor model (DR 0001 D-1 stays deferred).
