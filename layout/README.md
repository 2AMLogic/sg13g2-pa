# layout

`smoke/` runs DRC and LVS on a PDK reference cell. `pa/` holds the PA layout.
`erc/` holds the ERC supply spec the PA's `klt erc` run reads (T1 item 11).
All use `klayout-tools==0.10.9` as recorded in `toolchain.json`.

## `pa/`: PA core placement, routing and bias branch (T1 item 2)

`pa/sg13g2_pa.gds` is **reproducibly generated** by `pa/generate.sh` from the
committed netlist `design/netlist/sg13g2-pa.spice`, in two steps: `klt gen
bjt_array` places `Nx` PDK `npn13G2` unit cells per `XQ<n>` device (one unit
row per `Nx`, one column per device; DR 0003's 14 x `Nx=10` is 140 cells),
then `pa/route.py` draws the wiring over that placement, the bias branch
(`XQref` as the same `Nx` unit cells in a row below the array, `Rb`, one
substrate tap) and the two capacitors `Cin` and `Cblock` (west and east of
the circuit). `pa/provenance.json` records the netlist's sha256, both generator
scripts' sha256, the `klt` pin, the PDK release, the GDS sha256, the unit-cell
counts, and the routing's levels, ports and conductor table. Regenerate with `layout/pa/generate.sh` (needs the pinned PDK; `source
sim/env.sh` is done by the script). Verify with
`layout/pa/generate.sh --check`: it regenerates into a temp dir and fails if
the GDS bytes or the provenance differ, so a netlist, script or pin change
turns the committed layout stale. The script reads the device count and `Nx`
in one pass over every card that calls `npn13G2`, and stops with
`NETLIST_HBT_UNSUPPORTED`, in both modes and before it generates anything, on
a card it cannot draw, including an unsupported size spelling, an extra
parameter, or different `Nx` values between devices. For an array of N
columns, the router writes the names `XQ1` through `XQ<N>`. The generator
requires that exact set of array names plus the bias device `XQref`.
Removing an interior device therefore reports the missing and unexpected
names before placement (`pa/tests/test_generate.py`). Three regenerations at the committed scripts
(one direct `route.py` run, `generate.sh`, and `generate.sh --check`) were
byte-identical. The check needs the PDK, so it is local-only and is not a step
in the stock-runner `signoff` workflow.

The routing step needs GDS writing that keeps the PDK cells as instances.
`klt draw` flattened whatever it was given as a base at the earlier 0.9.1 pin
(its `keep_hierarchy` option shipped after it,
[klayout-tools#6640](https://github.com/2AMLogic/klayout-tools/issues/6640)),
and `route.py` still runs on the pinned wheel's own `klayout.db` (`uvx --from
klayout-tools==0.10.9 python`), still a throwaway environment.

### Placement

`klt gen bjt_array` with ten unit rows and one column per device: 140 PDK
`npn13G2` unit cells on an 8.7 x 9.11 um pitch, the cells spanning 119.8 x
89.1 um (x 0.0 to 119.8, y 0.0 to 89.1; the collector posts reach 0.45 um
beyond them on each side). A netlist device `XQ<n>` is `Nx=10` unit cells in parallel (DR 0003;
decision record 0008), so every **column** is one device and `route.py` draws
all ten of its units: this is the layout the PDK's own LVS runset compares
against the schematic's `Nx=10` calls, `m=140` for the array and `m=10` for
`XQref`. The routed array with its buses and pads spans x -11.75 to 139.35 and
y -52.0 to 127.17 (the bias branch included; the `Cblock` feed runs on east to
x 162): 151.1 x 179.17 um, against 150.9 x 121.67 um with the Metal3 trunks.
With the two capacitors the stream is 672.2 x 302.2 um (x -286.1 to 386.1,
y -110.6 to 191.6), **unchanged**: the new buses lie inside the capacitors'
extent. Each unit
cell carries its device's netlist name as a text on 63/0: `XQ1` to `XQ14`,
west to east, on every unit of the column; the connectivity check numbers a
column's units south to north (`XQ<n>#1` to `XQ<n>#10`). The 14 devices are
identical and in parallel, so the column assignment is a convention for the
checks, not a netlist fact.

### Routing drawn by `pa/route.py`

The router reads each placed cell's own `C`, `B` and `E` terminal texts, finds
the metal under each, and draws:

| Level | COLL | VB | GND |
|---|---|---|---|
| Metal1 | a collector post over every collector bar, 7.6 x 5.34 um | a base strap under the base bars of each row | the cells' own emitter strips |
| Via1 | 105 per post (15 x 7 on a 0.50 um pitch) | 10 per unit cell | the cells' 8 per emitter |
| Metal2 | a collector strap per row, 3.415 um high | a base strap per row, 1.36 um high | an emitter strap per row, 3.435 um high, over the emitter pads |
| Via2 to TopVia1 | a tap stack under every column in every row: 35 Via2, 35 Via3, 35 Via4, 6 TopVia1, with 2.71 um Metal3/4/5 landing pads | 18 Via2 per row into the base trunk | the same tap stack as COLL |
| Metal3 | none | the base trunk, 4.5 um wide, down to the VB label | none |
| TopMetal1 | one 2.71 um finger per device column, up to the north bus | none | one 2.71 um finger per device column, down to the south bus |
| TopVia2 | 14 per finger end, 56 at the pin end | none | the same |
| TopMetal1 + TopMetal2 | a stitched 29 um bus north of the array (y 92.17 to 121.17), pin at its east end, running on to `Cblock` | none | a stitched 29 um bus south of the `XQref` row (y -52 to -23), pin at its west end |

#### Collector and ground distribution (issue #385)

Each net is carried up and out on the thick metals. In every row, each
column's unit current leaves its Metal2 strap through the tap stack in the
same column, so a strap segment carries one unit's current and not the row's.
A column's finger collects its ten units, and the fingers join the bus. The
two pins sit at opposite ends (COLL east, GND west), so the sum of the two
bus lengths is about the same for every column. The buses are TopMetal1 and
TopMetal2 drawn on top of each other and stitched with TopVia2 at every finger
end and at the pin.

**Splits assumed by the EM record.** None is simulated or extracted.

- *Columns:* every unit cell carries an equal current, and each column's two
  fingers take that column's ten. Bus and finger resistance drop will move
  some current along the straps between columns; that is not modelled. The
  margins at DC are 2.3x on a finger and 3.9x on a strap.
- *Row straps:* `devices_served = 1` per segment follows from a tap under
  every column.
- *Stacked bus:* TopMetal1 and TopMetal2 carry current in proportion to their
  sheet conductance, 37.93% and 62.07%, from the sheet resistances in the
  PDK's LVS deck (`res_extraction.lvs`: 0.018 and 0.011 Ohm/sq, typical). Each
  finger-end TopVia2 farm is priced at the finger's whole current, and each
  pin-end farm at TopMetal1's whole share.
- *Pins:* the pin shapes are TopMetal2 only, so each pin cross-section is
  priced at the full array current on TopMetal2 alone.
- *Bias branch:* every piece of the `Iref` path, and every `XQref` ground tap,
  is priced at the whole 1 mA reference current (per unit for the ten
  collector posts).

The routed array spans 14 columns; the row straps still join the columns.
The router keeps at least 0.30 um between the different nets it draws on
Metal1 and Metal2, 0.50 um on Metal3 and 1.64 um between TopMetal1 fingers,
puts every Via1 to Via4 on a 0.50 um pitch (0.31 um between cuts: above the
foundry's 0.29 um for via arrays larger than 3 x 3 and the deck's 0.22 um)
with 0.10 um of metal around it (the foundry's endcap minimum is 0.05 um),
and draws no via over a cell's contact bars. The parameters are in
`pa/provenance.json` under `params.routing`; the levels it derived from the
cells are under `routing.levels_um`.

### Bias branch drawn by `pa/route.py` (issue #344)

Drawn below the array (y -20.0 to -10.3). Coordinates are um.

| Device | What is drawn | Where |
|---|---|---|
| `XQref` | ten PDK `npn13G2` unit cells (`Nx=10`; the same fixed cell as the array's), each named by an `XQref` text on 63/0. Wired like one array row in which collector and base are one net: a collector post and a base strap on Metal1 per cell; a Metal2 collector band and a Metal2 base band along the whole row, both `VREF`, joined by one Metal2 jumper 1.36 um wide west of the first cell; the emitter band runs east on Metal2 and drops into each ground finger clear of the `VREF` pad | first cell lower-left (12.45, -20.0), the row ending at x 97.45; jumper x 10.34 to 11.70 |
| `Rb` | an `rppd` poly resistor: the PDK `rppd` cell's own shapes (`sg13g2_pr.gds`, w = 0.5 um) with the body stretched to l = 1.675 um, rotated to run along x. The west end (`Rb.1`, VB) goes up Via1 and Via2 to a Metal3 stub on the VB trunk, which is extended south; the east end (`Rb.2`, VREF) goes by Metal2 to the jumper | end pads at (4.765, -15.0) and (7.0, -15.0) |
| substrate tap | the PDK `ptap` cell's shapes (one tap, 0.78 um square) under the XQref row's emitter strap, east of the row, joined to it by one Via1 | pad centre (108.9, -15.755) |
| `VREF` pad | Metal3 over the jumper through a Via2 farm, with a label and a pin shape | see the port table |

`Rb`'s length comes from the PDK compact model (`resistors_mod.lib`, `rppd`):
R = rsh x leff / weff + 2 x rz, with weff = w + 6 nm, rz = 35 Ohm.um / w and
the typical rsh of 260 Ohm/sq, gives 1.000 kOhm at l = 1.675 um. That is a
nominal figure from the model's parameters, not an extraction; the model's
corner rsh (234 to 286 Ohm/sq) moves the sheet part by about -10% to +10%.
The schematic states the same device at the same geometry, `XRb VB VREF GND
rppd w=0.5u l=1.675u`, since decision record 0008; its third node is the
substrate, GND. The two cell copies (`RPPD_CELL`, `PTAP_CELL` in `route.py`) are in the script
because `klt gen --pdk-pcell` cannot load the PDK's PCell library at the
pinned release (already filed upstream:
[klayout-tools#4236](https://github.com/2AMLogic/klayout-tools/issues/4236)).

### Capacitors drawn by `pa/route.py` (issue #344)

`Cin` (`VB` to `RFIN`) and `Cblock` (`RFOUT` to `COLL`) are 100 pF cards in the
netlist. Each is drawn as **12 MIM tiles, 3 columns x 4 rows**, of one cell
`sg13g2_pa_cmim_tile` placed as an array at a 75.5 um pitch (tile and gap
below). Coordinates are um.

| | `Cin` | `Cblock` |
|---|---|---|
| array (x0, y0, x1, y1) | -285.5, -110.0, -60.0, 191.0 (west of the circuit) | 160.0, -110.0, 385.5, 191.0 (east of it) |
| bottom plate, Metal5 | `RFIN` | `RFOUT` |
| top plate, TopMetal1 | `VB` | `COLL` |
| bottom plate leaves | Metal5 tab, then Via4, Metal4, Via3, a 4 um Metal3 strip into the `RFIN` pad | the same, into the `RFOUT` pad |
| top plate leaves | TopMetal1 strap, TopVia1 onto a separate Metal5 island, Via4, Metal4, Via3, a 4 um Metal3 strip at y = 7 into the `VB` trunk | the 29 um `COLL` bus: its TopMetal1 runs onto the top plate (to x = 162), its TopMetal2 stops at x = 159 |

A tile is the PDK `cmim` cell's own construction at a larger side: the MIM
(36/0) 74.5 um square, Metal5 0.60 um outside it (the bottom plate; the 1.00 um
gap between tiles lets the rims overlap, so the 12 plates are one sheet), a
TopMetal1 plate 0.345 um inside it, and 3,364 Vmim 0.42 um squares on the cell's
1.26 um pitch joining the MIM to that plate. The top plates are joined by 6 um
TopMetal1 straps across the gaps (a mesh, so one strap is not a single point of
failure). The plates are bottom = pad side, top = internal side so the
substrate-coupled Metal5 sheet sits on the nets that already face a pad. The
netlist cards state that same order since decision record 0008: the PDK's LVS
reader takes a `cap_cmim` card's two nodes as `mim_top`, `mim_btm` in that
order, so node 1 is the TopMetal1 plate, `XCin VB RFIN` and `XCblock COLL
RFOUT`. (The earlier netlist's `Cblock RFOUT COLL` named the pad side first
and compared reversed; see [`../manifests/README.md`](../manifests/README.md),
"The closing-run attempt".)

Each tile is under the foundry's `Mim_g` limit (5,625 um2): 74.5 um square is
5,550 um2. The two capacitors are 2 x 66,603 = 133,206 um2 of MIM, under the
recommended 174,800 um2 per chip (`Mim_gR`; decision record 0007's estimate of
about 131,000 um2 stands within 2%). **The capacitance is nominal, from the
PDK compact model's parameters, not extracted:** `cmim_core` in
`capacitors_mod.lib` is C = CJ x area + CJSW x perimeter with typical
CJ = 1.5 fF/um2 and CJSW = 40 aF/um, which gives 8.337 pF per tile and
**100.05 pF per capacitor** at the typical corner (the PDK's own 7 um cell gives the
74.62 fF decision record 0007 quotes by the same formula). The model's
`cap_carea` corners (0.9x of CJ at the low corner) move that by the same
fraction, so the capacitors are not 100 pF at every corner. The routing
(straps, tabs, Via and Metal stacks) adds resistance and the 12 Metal5 plates
couple to the substrate; **neither is modelled or extracted**, so no
simulated figure in this repository includes them: the simulation records
still use ideal 100 pF capacitors.

#### Where the ports terminate (pin shapes and labels, no pads)

Coordinates are um in the top cell's frame, `[x0, y0, x1, y1]`. Every name is
a text on its metal's text layer (30/25 for Metal3, 134/25 for TopMetal2), and
every port also carries a pin shape on that metal's pin purpose (30/2 or
134/2). The `COLL` and `GND` pins are on TopMetal2; the others are on Metal3.
There are no bond pads.

| Net | Shape | Label at | Pin | What it reaches |
|---|---|---|---|---|
| `RFIN` | Metal3 `[-11.75, -3.0, -7.25, 1.0]` | `(-9.5, -1.0)` | yes | `Cin`'s bottom plate, by a Metal3 strip from the west. The shape sits 2 um west of the VB trunk |
| `VB` | Metal3 trunk `[-5.25, -15.5, -0.75, 84.22]` | `(-3.0, -1.0)` | no (internal net) | the 140 bases, `Rb`'s west end and `Cin`'s top plate (Metal3 strip at y = 7 from the west) |
| `GND` | TopMetal2 `[-8.0, -52.0, -4.0, -23.0]` | `(-6.0, -37.5)` | yes | the 150 emitters and the substrate tap, through the south bus |
| `COLL` | TopMetal2 `[126.85, 92.17, 130.85, 121.17]` | `(128.85, 106.67)` | yes | the 140 collectors and `Cblock`'s top plate, through the north bus; the off-chip `Lchoke` attaches here |
| `RFOUT` | Metal3 `[134.85, 82.0, 139.35, 86.0]` | `(137.1, 84.0)` | yes | `Cblock`'s bottom plate, by a Metal3 strip to the east. South of the COLL bus |
| `VCC` | Metal3 `[126.85, 123.17, 132.85, 127.17]` | `(129.85, 125.17)` | yes | nothing on chip: `Lchoke` and `Iref` are off-chip. 2 um north of the COLL bus |
| `VREF` | Metal3 `[8.9, -19.5, 13.4, -15.5]` | `(11.15, -17.5)` | yes | `XQref`'s collector and base, and `Rb`'s east end |

### Checks (local; each needs the pinned PDK)

```console
layout/pa/generate.sh --check
python3 -I layout/pa/lvs_reference.py --check
uvx --from "klayout-tools==0.10.9" klt drc --format json --deck sg13g2 \
    --top sg13g2_pa --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" \
    layout/pa/sg13g2_pa.gds > layout/reports/drc-klt-0.10.9.json
layout/pa/check-connectivity.sh
uvx --from klayout-tools==0.10.9 python layout/pa/route.py --check-rules \
    layout/pa/sg13g2_pa.gds
klt lvs --format json - < layout/pa/lvs-runset.request.json \
    > layout/reports/lvs-runset-klt-0.10.9.json
uvx --from klayout-tools==0.10.9 klt erc --deck sg13g2 --top sg13g2_pa \
    --format json -o layout/reports/erc-klt-0.10.9.json \
    layout/pa/sg13g2_pa.gds layout/erc/pa-supply-spec.json
uvx --from klayout-tools==0.10.9 klt erc --check layout/reports/erc-klt-0.10.9.json --rerun
klayout -b -r "$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc/ihp-sg13g2.drc" \
    -rd input=layout/pa/sg13g2_pa.gds -rd topcell=sg13g2_pa -rd tables=main \
    -rd threads=2 -rd report=<new>.lyrdb
klayout -b -r "$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/sg13g2_maximal.drc" \
    -rd input=layout/pa/sg13g2_pa.gds -rd topcell=sg13g2_pa -rd threads=2 \
    -rd report=<new>.lyrdb
```

`generate.sh` runs `route.py --check-rules` on every stream it writes, so
`--check` covers it too. `lvs_reference.py --check` needs no PDK: it exits
`0` when `pa/lvs-reference.spice`, the die reference derived from the committed netlist
under DRs 0007 and 0009, and its provenance still reproduce. The
`klt lvs` line is the closing LVS run of T1 item 4 (the PDK's own runset,
`reference.form: "subckt-call"`); it reads the request from the repository
root so its paths resolve there, and `klt lvs --check
layout/reports/lvs-runset-klt-0.10.9.json` re-hashes its inputs.
`check-connectivity.sh` writes a dated, append-only
report under `reports/` and exits non-zero on any mismatch; its probe step first
requires one pin shape on the right metal under each of the RFIN, RFOUT, VCC,
GND, COLL and VREF labels (TopMetal2 for GND and COLL, Metal3 for the rest;
VB stays an internal label). The foundry's main
runset has no `MIM.a/b/e/f/g` or slit rules (it runs `MIM.c`, `MIM.d` and
`MIM.gR`); the second `klayout` command above, the foundry's `sg13g2_maximal.drc`,
does, and flags `MIM.g`, `MIM.h`, `MIM.b` and `MIM.e` on altered copies of the
stream (checked for this change). The
electromigration record is `python3 -I layout/pa/em.py --provenance
layout/pa/provenance.json --record <psat-sweep record.json> --netlist
design/netlist/sg13g2-pa.spice --out layout/reports/em-<date>.json --markdown`;
it also refuses to overwrite. The `klt erc` run needs no PDK install (the
curated `sg13g2` deck ships with `klt`); it exits `4` by design, because the
antenna half has no gate to grade, and its verdict is `erc_status`
("ERC supply spec", below). `--check --rerun` replays it and reports `match`.

### What this layout is, and is not

Stated for the committed stream, GDS sha256 `69cc51cc...` (2026-12-25, `klt`
0.10.9). The earlier streams' records are dated and kept.

- **Every unit cell of DR 0003's sizing, routed.** 140 PDK `npn13G2` unit
  cells on the array (14 devices x `Nx=10`, one column each) and 10 on the
  bias branch are wired to the netlist's connectivity: collectors to `COLL`,
  bases to `VB`, emitters to `GND`; `XQref`'s collectors and bases to `VREF`
  and its emitters to `GND`; `Rb` (`VB` to `VREF`) and a substrate tap
  (`GND`). The ports `RFIN`, `RFOUT`, `VCC`, `GND`, `COLL` and `VREF`
  terminate at the labelled shapes above. The unit cells are unchanged
  PDK `npn13G2`; the routing adds metal and vias only, on Metal1 to TopMetal2
  for the array, Metal1 to Metal3 for the bias branch, and Metal3 to TopMetal1
  for the capacitors. `Rb` and the tap are the PDK cells' shapes (see "Bias branch").
- **The netlist correspondence holds (decision record 0008).** The PDK's own
  xschem symbol (`npn13G2.sym`) writes a schematic call for LVS as
  `le=900e-9 we=70.0n m=@Nx`, so the netlist's 14 array calls of `Nx=10` are
  `m=140` and `XQref` is `m=10`; the runset extracts the 140 and 10 unit cells
  as the same two devices, and the schematic's `Rb`, `Cin` and `Cblock` are
  PDK device cards at the drawn geometry. Until 2026-12-22 the layout held one
  unit cell per call (14 and 1), one tenth of the schematic, with ideal
  passive cards beside it; the PDK's runset extracted that stream as
  `reports/lvs-foundry-ihp-sg13g2-20261210-extracted.cir`.
- **On chip, drawn: `Cin` and `Cblock`** (see "Capacitors drawn by
  `pa/route.py`"), 12 MIM tiles each, nominal 100.05 pF at the typical corner.
- **Off-chip (decision record 0007):** `Lchoke` (`VCC` to `COLL`) and `Iref`
  (`VCC` to `VREF`, 1 mA). They are not drawn; `COLL` and `VREF` are pins so
  they can attach. The choke is an inductor and inductor sourcing is
  deferred (decision record 0001, D-1); no inductor model or spiral is built.
  The record states the LVS reference derivation (delete both cards, append
  `COLL` and `VREF` to the port list); the netlist is not edited.
- **Stabilisation network on the board.** The board input reaches the die pad
  labelled `RFIN` through `Rin`. The die pad is `INM` in the assembly.
  The LVS derivation checks the connections of `Rin`, `Rshm`, `Rsho` and
  `Rdchoke`, removes their board cards, and maps the bottom of `Cin` to the die
  pad. The terminal-probe expectation uses this same die reference.
  [DR 0009](../spec/decision-records/0009-board-stabilisation.md)
- **One substrate tap is drawn, adequacy is not shown.** The HBTs' fourth
  (substrate) terminal is tied to `GND` through one `ptap`; no guard ring and
  no substrate-resistance estimate backs it.
- **Connectivity: `match`.** `layout/pa/check-connectivity.sh` runs the check
  #330 names: `klt extract` on the curated `sg13g2` deck with a point-to-net
  probe (`--probe`) at every drawn terminal of every unit cell
  (`XQ<n>#<u>.<C|B|E>`, 450 probes), on each plate of all 12 tiles of `Cin`
  and `Cblock` (48), at `Rb`'s two ends and the tap, and at every labelled
  net; `pa/nets.py` derives the expectation from the netlist (`Nx` units per
  device, the cards' plate order, the resistor's substrate node) and compares
  the probes' `cluster_id`s with it. Record:
  `reports/connectivity-klt-0.10.9-20261230.json`, **508 of 508 probes
  found, 0 problems**: `COLL` in exactly one cluster holding its 140
  collectors, `Cblock`'s 12 top-plate probes and its label; `VB` its 140
  bases, `Rb.1`, `Cin`'s 12 top-plate probes and its label; `RFIN` `Cin`'s 12
  bottom-plate probes and its label; `RFOUT` `Cblock`'s 12 bottom-plate probes
  and its label; `GND` its 150 emitters, `TAP.B` and its label; `VREF`
  `XQref`'s 20 collector and base probes, `Rb.2` and its label; `VCC` a
  cluster of its own; no probe of one net in another net's cluster. A `klt
  components` pass over Metal1 to TopMetal2 and their vias is the cross-check:
  exactly seven components, one label each, and `dead_metal` is empty. HBT
  recognition is not needed for this check: the curated deck still recognises
  no `npn13G2` (its first warning names 150 `dantenna` candidates, the HBTs;
  klayout-tools#1232), though at 0.10.9 it does recognise the 24 `cap_cmim`
  tiles and the `rppd` (25 devices). On the first 150-cell stream the checker
  caught a real short: VREF jumper bars west of every `XQref` unit crossed the
  GND emitter band that runs along the row (4 problems, 6 components); the
  row now has one jumper, west of the first unit, and the record above is of
  the corrected stream. Earlier altered-copy exercises of the checker (via
  farms erased, bridges between straps, a plate strap or a TopVia1 farm
  erased, the `VREF` jumper cut, a floating rectangle) are recorded in the
  2026-12-10 report `reports/connectivity-klt-0.9.1-20261210-r2.json` and
  still describe the checker's reach; `klt extract --probe` answered at
  0.10.9, so no substitute checker was needed and no tool gap was filed.
- **DRC is `clean` on the curated deck (item 3).** `klt drc` at `klt` 0.10.9
  on this stream is `reports/drc-klt-0.10.9.json`: `status: clean`, 0
  violations, 54 rules checked on 21 layers and 14 inapplicable (the six
  TopVia2 and TopMetal2 rules now have geometry). The 0.10.9
  deck is larger than 0.9.1's: it now runs the Metal4, Metal5, TopMetal1,
  MIM, Via3, Via4 and TopVia1 rules the capacitors need
  (`metal5.enclosing.mim.1`, `mim.enclosing.topvia1.1`,
  `topmetal1.space.1`, `topmetal1.width.1` and the via and metal rules for
  those levels), a via's enclosure by the metal above it
  (`metal2.enclosing.via1.1`, `metal3.enclosing.via2.1`,
  `metal4.enclosing.via3.1`, `metal5.enclosing.via4.1`,
  `topmetal1.enclosing.topvia1.1`), the gatpoly rules and `cont.ongrid.1`.
  What still does not travel in the `clean`: `cont.width.1` and
  `cont.space.1` measure nothing (the routing draws no contact, and the
  cells' merged Cont polygons are bars); the deck does not transcribe the
  foundry's `CntB.*` bar-contact family; its `unchecked_rules` names six pSD
  rules it knows and does not evaluate; Vmim (129/0) and the resistor's
  layers `28/0`, `52/0`, `111/0` and `128/0` are drawn without rules; and
  the foundry's wide-line spacing and via-array rules (`M1.e`/`f`, `M2.e`/`f`,
  `M3.e`/`f`, `V1.b1`, `V2.b1`) are listed as `unmodeled_rules`. Those last
  three families and the via enclosures are what `route.py --check-rules`
  evaluates with KLayout's edge-pair checks, the values of (R), the PDK's
  layout-rules document; `generate.sh` runs it on every stream it writes, and
  on this stream every count is 0, as is the 5 nm grid check on every routed
  metal, via and pin layer. It now also measures TopVia1 and TopVia2 spacing
  and enclosure, TopMetal1 and TopMetal2 width and spacing, and `TM2.bR`. `cont.width.1` (#58) is not waived and is not
  re-opened here. The foundry's own decks on this stream, IHP-Open-PDK
  v0.3.0 and KLayout 0.30.12: `ihp-sg13g2.drc` (`tables=main`) returned zero
  markers (`reports/drc-foundry-ihp-sg13g2-20261225.lyrdb`) and so did
  `sg13g2_maximal.drc`, which carries the `MIM.a/b/e/f/g/h` and slit rules
  the main runset lacks
  (`reports/drc-foundry-maximal-ihp-sg13g2-20261225.lyrdb`). Antenna rules
  were not run. Full coverage disclosure: `manifests/README.md`, "T1 item 3
  (DRC clean)". Earlier reports (`reports/drc-klt-0.9.1*.json`, the 0.7.0
  `reports/drc.json` with the `cont.width.1` artifact, and the 2026-12-10
  foundry decks) are superseded for this stream and kept.
- **LVS is `match` on the PDK's own runset (item 4).** `reports/
  lvs-runset-klt-0.10.9.json`: `status: match`, 6 of 6 nets, 5 of 5 devices
  and 5 of 5 reference pins paired, one warning (`VB` is a layout-only pin),
  `power_connectivity: unchecked`. The record, the census and the warnings:
  `manifests/README.md`, "T1 item 4 (LVS clean)". The curated deck is not
  used for this compare because it recognises no HBT (the staged run of
  2026-12-06, `reports/extract-klt-0.9.1.json` and
  `reports/lvs-klt-0.9.1.error.json`); the earlier closing-run attempt
  (2026-12-10, `reports/lvs-runset-klt-0.9.1.error.json`) stopped in the
  runset's reader on the netlist's ideal passive cards.
- **ERC is `clean` on the supply spec (item 11).** `reports/erc-klt-0.10.9.json`
  on `erc/pa-supply-spec.json`: `COLL`, `GND` and `VREF` each one island with
  no unlabelled conductor on any metal they are routed on, no supply short on
  metal or through the substrate, and the one substrate tap checked and
  reaching `GND`. The claim, its bounds and the altered-copy exercises: "ERC
  supply spec" below.
- **Router-drawn conductors meet the DRAFT EM DC limits; the PDK cell does
  not.** The EM row stays DRAFT and no pass is claimed.
  `reports/em-20261225.json` applies the (P) §2.15 limits from
  `spec/target-spec.md` to the conductor table in `pa/provenance.json`, under
  the splits stated in "Collector and ground distribution". The currents come
  from the retained 1 kΩ design's [27-cell Psat
  record](../sim/psat-sweep/records/20261121-003533-b2746d0-match.md). That
  historical ngspice transient simulation used ideal passives and an off-chip
  match, and predates the PDK passive models of DR 0008.

  The worst cell is `hbt_bcs`, −40 °C, VCC 0.88 V, **outside the model
  window**, so these figures are a sizing bound and not a pass: 17.49 mA DC
  (upper bound) and 40.54 mA peak per device, 244.88 mA DC and 567.60 mA peak
  for the array.

  | Router-drawn conductor | Size | Limit (mA) | I DC (mA) | I pk (mA) | DC ratio | Peak ratio |
  |---|---|---|---|---|---|---|
  | collector post | Metal1 7.6 um | 7.60 | 1.75 | 4.05 | 0.23 | 0.53 |
  | collector / emitter strap | Metal2 3.42 / 3.44 um | 6.83 / 6.87 | 1.75 | 4.05 | 0.26 / 0.25 | 0.59 |
  | tap stack, weakest level (pads) | 2.71 um Metal3 to 5 | 5.42 | 1.75 | 4.05 | 0.32 | 0.75 |
  | column finger (each net) | TopMetal1 2.71 um | 40.65 | 17.49 | 40.54 | 0.43 | 0.997 |
  | bus, TopMetal1 share | 29 um | 435 | 92.9 / 93.3 | 215.3 | 0.21 | 0.49 |
  | bus, TopMetal2 share | 29 um | 464 | 152.0 / 152.6 | 352.3 | 0.33 | 0.76 |
  | **pin, TopMetal2 alone** | 29 um | 464 | 244.9 / 245.9 | 567.6 | 0.53 | **1.22** |

  Where two figures are given they are COLL / GND; GND adds the 1 mA reference
  current. The two pin cross-sections are over the limit **at peak**, not at
  DC. All other router-drawn conductors with an assessed current, including
  the via farms and the bias-branch path, are within the limit at DC and peak
  (bias branch: DC only).

  **Conductors inside the PDK `npn13G2` cell stay over** (not waived, and not
  changeable by the router):

  | Conductor | Size | DC ratio | Peak ratio |
  |---|---|---|---|
  | collector bar | Metal1 0.24 um | 4.9 | 11.3 |
  | emitter Metal1 strip | Metal1 0.70 um | 2.5 | 5.8 |
  | emitter pad | Metal2 1.55 um | 0.56 | 1.3 |
  | emitter via stack | 8 Via1 | 0.55 | 1.3 |

  At the highest in-window peak (`hbt_bcs`, −40 °C, VCC 0.80 V; 1.70 mA DC and
  3.85 mA peak per device) the record flags only the cell's collector bar.

  **Listed with no assessed current, not reported as within limit** (size and
  reason are on each row of the record): the base path (base via farms, straps,
  trunk, `Rb` stubs, the `XQref` base band), because the bench extracts no base
  current; the contact bars, which (P) limits per square contact; and the
  RF-only or DC-blocked path (the `Cblock` feed, the capacitors' meshes, tabs,
  straps and via stacks, the RFIN, RFOUT and VCC pads, the substrate tap via).
  The DC-vs-RMS reading of the row is still undecided (DR 0001, D-2). The
  earlier records `reports/em-20261222*.json` and `em-20261207*.json` describe
  the earlier streams; on the Metal3 trunks the trunk ratio was 20.4 at DC.

### ERC supply spec (T1 item 11)

`erc/pa-supply-spec.json` is the PA's `klt erc` supply spec, read on the
committed stream (GDS sha256 `69cc51cc...`, `klt` 0.10.9, `--deck sg13g2`)
into `reports/erc-klt-0.10.9.json`: **`erc_status: clean`, 0 findings**. The
run is the ERC half of item 11; the LVS half is the item-4 report, whose
`net_correspondence` pairs `COLL`, `GND` and `VREF`. The claim and the
record of the signoff: `manifests/README.md`, "T1 item 11 (power delivery)".
Simulated tooling output on a curated deck, not a signoff.

**What the spec declares.**

- **Stackup:** GatPoly (5/0) as the stack's first conductor, with Activ
  (1/0) as `active_layer`, then Metal1 to TopMetal2 with their vias (Cont,
  Via1 to Via4, TopVia1, TopVia2) and the PDK's text layers. The PA has no
  MOS gate: the only poly is `Rb`'s `rppd` body over field oxide, so
  `gates` is empty, the antenna half has nothing to grade (`status:
  not_checked`, `coverage.inapplicable: antenna:[] no_gates`, exit `4`) and
  the run is gated on `erc_status`. `--deck sg13g2` carves the `rppd` body
  out of the gate role (`provenance.devices`, 0.8375 um2), so `Rb`'s two
  heads reach their end pads without bridging `VB` and `VREF`. MIM (36/0)
  and Vmim (129/0) are deliberately not declared: a capacitor's plates are a
  device, not a wire, so `Cin` and `Cblock` do not join their nets here.
- **Supplies (`kind: supply`):** `COLL`, the collector supply rail, which
  `VCC` reaches through the off-chip `Lchoke` (decision record 0007);
  `GND`; and `VREF`, the bias feed, where the board's 1 mA `Iref` lands.
  `VCC` is not declared: on the die it is a labelled placeholder pad north
  of the bus that nothing on chip connects to, and it is no net of the LVS
  compare. `VB`, `RFIN` and `RFOUT` are not supplies and are not declared.
- **`roles` (the severed-rail check):** every metal each supply is routed
  on, `COLL` and `GND` from the Metal1 posts to the TopMetal2 bus, `VREF`
  Metal1 to Metal3. Declaring a role asserts that no conductor on it is
  unreachable from every label; the lower metals are shared with the bias
  and RF nets, so an orphan of any of them is reported under each declaring
  supply.
- **Tie:** the PA sits in the native p-substrate (the stream draws no
  NWell, nBuLay or PWell), so `well_layer` is `null` and the substrate
  region is asserted (`well_boxes`) as the circuit's footprint, x -11.75 to
  139.35 and y -52.0 to 127.17; the MIM arrays outside it hold no substrate
  device. A tap is p+ active, Activ and pSD, and this block draws exactly
  one, the PDK `ptap` cell under the `XQref` row, Activ `[108.61, -16.145,
  109.39, -15.365]`. The spec does **not** narrow the tie to that site with
  `tap_boxes`: every Activ and pSD shape in the region is examined, so a
  second p+ contact wired to another net is reported as a supply short
  through the substrate (a `tap_boxes` restriction hid exactly that, see the
  wrong-rail row below). The 150 HBT cells' outer p+ rings are Activ and pSD
  too, but no Cont cut touches them (each base contact sits inside its
  ring), so they join no net: of 151 merged Activ-and-pSD shapes in the
  stream only the `ptap` has a cut. It reaches `GND` through those cuts,
  Metal1 and one Via1 into the `XQref` emitter strap (`connect_to: metal1`,
  `through: cont`, `net: GND`).

**What the report says.**

- Each supply resolves to **one** labelled island (`matched_islands: 1`)
  and owns its roles with **`unlabelled_islands: 0`** on each: no conductor
  on Metal1 to TopMetal2 is unreachable from every label. `erc.supply_short`
  is clean, and so is `erc.supply_short.substrate`: with the deck's
  isolation layer (nBuLay) drawing nothing, the run derives one substrate
  body, `vsubs`, and only the `substrate_tie` reaches it (`provenance
  .substrate_bodies`), not by caller assertion (`substrate_continuity
  .by_assertion: false` in the record).
- `erc.missing_tie:["substrate_tie"]` is `checked`, and the record names
  it under `ties_checked_by_well_assertion` (the `well_boxes`): part of what
  the tie check rests on is the caller's word about where the substrate
  region is, which the citation states rather than leaves inside the
  envelope (`ties_checked_by_assertion` is empty). The report's
  `well_assertion_coverage` entry gives, of 1885.3584 um2 of drawn tap-layer
  (Activ) geometry, `uncovered_tap_area_um2: 0.0` outside the asserted box,
  `uncovered_tap_fraction: 0.0`. Separately, `extent_uncovered_fraction` is
  0.867: the asserted region is 13.3% of the top cell's extent, not the whole
  block, so it is not the degenerate assertion `klt erc` refuses to count.
- `erc_coverage.layers_in_stream_without_declaration` names `51/0`
  (HeatTrans, which the HBT base cell also marks with a text) and `63/0`
  (the instance and terminal name texts): the drawn layers carrying text
  that the spec declares nowhere. Reported, not graded. Five of the
  seven declared text layers carry no label in this stream, which the run
  warns of on stderr and records as `label_text_count: 0`; they are
  declared so a label placed anywhere the PDK allows resolves.

**What it does not say.**

- **Substrate-tap adequacy.** The tie check proves that the one tap exists
  inside the asserted region and reaches `GND`. It does not show the tap is
  enough for the HBTs' substrate resistance; decision record 0007 leaves
  that open, and the check does not close it. A finer assertion, the array
  alone (x -0.45 to 120.25, y -0.45 to 89.55), reports `erc.missing_tie` on
  this stream (tap not connected to `GND`): the array has no tap of its own. That assertion is not the
  committed one, and nothing here is relaxed to hide it.
- **Inside the devices.** The model has no device recognition and Activ is
  no conductor in it: the HBT terminals are reached where the routing meets
  the cell's Metal1 and Metal2, and a fault in a cell's own contact bars is
  invisible here. That is the probe record's reach ("Connectivity: `match`"
  above), which this run complements rather than repeats.
- **Antenna.** Not asked: there is no gate.

**Altered copies (scratch runs, 2026-12-28, the committed spec, not kept as
evidence).** Each copy differs from the stream by one edit (flattened, for
the erasures), and the run reports it:

| Edit | Finding |
|---|---|
| COLL bus cut at x = 100 to 124 um on TopMetal1 and TopMetal2, west of the pin | `erc.unlabelled_conductor` on `COLL`, `GND` and `VREF`: one orphan, the 140 collectors' network from Metal1 up (574 shapes on TopMetal1, bbox x -0.45 to 120.25) |
| the same cut, with a second `COLL` label on the west part | `erc.unconnected_net`: `COLL` resolves to 2 islands, both located |
| the `ptap` erased (Activ, pSD, Cont, Metal1, Via1) | `erc.missing_tie` (tap not connected to `GND`: the unwired HBT rings are all that is left) |
| the tap's Via1 erased | `erc.missing_tie` (tap not connected to `GND`) and `erc.unlabelled_conductor` on the orphaned 0.36 um2 Metal1 pad |
| one collector post (Metal1, `XQ1` unit 1) erased | `erc.unlabelled_conductor`: the cell's 0.444 um2 collector bar orphaned at `[2.425, 4.34, 4.275, 4.58]` |
| wrong-rail tap: the `ptap`'s Activ, pSD, Cont and Metal1 copied to (3.35, 7.70), under `XQ1`'s Metal1 collector post | `erc.supply_short` between `COLL` and `GND`, `via: substrate` (`vsubs`), both contact sites located |

The first and collector-post rows are what `roles` adds over the island count: with
one label per supply, `erc.unconnected_net` alone reads both copies clean.
The wrong-rail row is why the tie has no `tap_boxes`: with the tap site
restricted to the real `ptap`, that copy reports `erc_status: clean`.
The spec itself is validated by `klt erc --validate-spec
layout/erc/pa-supply-spec.json` (`status: valid`), and the committed report
reproduces byte for byte on a second run.
