# 0007: `Lchoke` and `Iref` are off-chip; pins and LVS reference treatment

- **Status**: **RECORDS THE OPERATOR'S RULING.** No row of
  [`spec/target-spec.md`](../target-spec.md) is edited and no ratified row is
  relaxed. This record only writes the ruling down and states what it implies
  for the layout and for the closing LVS run.
- **Date**: 2026-12-10 (recorded); the ruling is dated 2026-12-09
- **Decided by**: the operator, option `a` of the ruling on #39 (attended
  round `20261209-r33`). Recorded by a builder agent.
- **Issue**: [#344](https://github.com/2AMLogic/sg13g2-pa/issues/344); feeds
  [#39](https://github.com/2AMLogic/sg13g2-pa/issues/39) (item 4, closing LVS)
- **Answers**: the "where do the choke and the bias source live" question that
  `layout/README.md` left to #39

## The ruling

`XQref`, `Rb`, `Cin`, `Cblock` and the substrate tap are drawn on-chip.
**`Lchoke` and `Iref` are off-chip**: the choke (an inductor, `VCC` to `COLL`)
and the bias current source (`VCC` to `VREF`, 1 mA) are supplied by the board
or test fixture and are not drawn in `layout/pa/sg13g2_pa.gds`.

## What this implies

1. **No inductor is drawn and no inductor model is built.** DR 0001 D-1 still
   defers inductor sourcing; `sg13g2-vco`'s inductor model needs a `consumes`
   edge, which is an operator decision and is not taken here. Nothing in this
   record uses an on-chip inductance, so the output-match numbers that
   already state "ideal passives" are unchanged by it.
2. **Two internal nets become pins.** An off-chip element must reach the die:
   - `COLL` is the choke's far node (and, once `Cblock` is drawn, the
     capacitor's). It carries a pin shape (`Metal3.pin`, 30/2) on its existing
     Metal3 collector trunk, at the label that was already there.
   - `VREF` is the reference node of `XQref`, `Rb` and `Iref`. It is a new
     Metal3 pad with a pin shape and a label, fed from the metal that joins
     `XQref`'s collector and base.
   `VCC` is already a pin and is where both off-chip elements return.
   `VB` stays an internal net.
3. **LVS reference netlist: a derivation, not an edit.** The committed
   `design/netlist/sg13g2-pa.spice` is not touched. The reference the closing
   run compares against is derived from it by exactly these steps, and the run
   records the source netlist's sha256 and the derived text's:
   1. delete the `Lchoke` and `Iref` cards;
   2. append `COLL` and `VREF` to the `.subckt` port list, after `GND`,
      in that order;
   3. change nothing else: the on-chip cards, including the as-yet undrawn
      `Cin` and `Cblock`, stay as the netlist has them.

   The layout side states the same two extra ports as its pins (item 2), so
   both sides present `RFIN RFOUT VCC GND COLL VREF`. Writing and running the
   derivation, and the LVS itself, belong to #39; this record fixes only what
   it must do.
4. **`Iref`'s value is not lost.** The 1 mA reference current is the board's
   obligation at the `VREF` pin; the simulated records already treat it as an
   ideal source, and they stay labelled so.

## What this record does not decide

- **`Cin` and `Cblock` at 100 pF each are large on this PDK.** The PDK's
  `cmim` cell is 6.99 um square and 74.62 fF, so 100 pF is about 1,340 cells
  or about 65,500 um2 per capacitor. The foundry deck limits one MIM to
  5,625 um2 (`Mim_g`), so each capacitor is at least twelve MIMs, and the two
  together are about 131,000 um2 against a recommended 174,800 um2 of MIM per
  chip (`Mim_gR`). The routed HBT array is 90.0 x 31.79 um (2,861 um2).
  Whether those values stand is a design question for the operator, not
  something this layout can settle; the drawing of both capacitors is left
  open on #344.
- **Substrate-tap adequacy.** One `ptap` is drawn. This record does not claim
  it is enough for the HBTs' substrate resistance.
- **The `Rb` value.** `Rb` is a bare 1 kOhm card with no model. The layout
  draws it as an `rppd` poly resistor stretched to 1 kOhm at the typical
  sheet resistance (260 Ohm/sq); which resistor type the design intends is
  unrecorded, and the `rppd` choice is the layout's, open to change.

## Follow-up (2026-12-10, #344): `Cin` and `Cblock` are drawn

Appended; nothing above is edited. The "left open on #344" item is closed in
the layout, under the standing ruling that both capacitors are on-chip, at the
card values (100 pF each). No value was changed and no spec row is touched.
Each capacitor is 12 tiles of a 74.5 um MIM (5,550 um2, under `Mim_g`'s
5,625 um2), 66,603 um2 each and 133,206 um2 together, against the 174,800 um2
`Mim_gR` recommendation; the estimate of about 131,000 um2 above was within
2% of that. The capacitance is nominal from the `cmim_core` parameters
(100.05 pF each at the typical corner), not extracted, and `layout/README.md`
("Capacitors drawn by `pa/route.py`") states what is and is not modelled. The
choice of which plate sits on which net (bottom plate on `RFIN` / `RFOUT`) is
the layout's. Whether 100 pF values suit the design remains the operator's
question; they were not shrunk here.
