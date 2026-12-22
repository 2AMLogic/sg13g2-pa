# layout

`smoke/` runs DRC and LVS on a PDK reference cell. `pa/` holds the PA layout.
Both use `klayout-tools==0.10.9` as recorded in `toolchain.json`.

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
a card it cannot draw: a size spelled any way but `Nx=<positive integer>`, a
second parameter, an instance other than `XQ<n>` or `XQref`, or more than one
`Nx` between the array and `XQref` (`pa/tests/test_generate.py`). Three regenerations at the committed scripts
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
`XQref`. The routed array with its trunks and pads spans x -11.55 to 139.35 and
y -20.0 to 101.67 (the bias branch included); with the two capacitors the
stream is 672.2 x 302.2 um (x -286.1 to 386.1, y -110.6 to 191.6). Each unit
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
| Metal1 | a collector post over every collector bar, 7.6 x 5.34 um | a base strap under the base bars of each row, 125.3 x 1.44 um | the cells' own emitter strips |
| Via1 | 105 per post (15 x 7 on a 0.50 um pitch) | 10 per unit cell | the cells' 8 per emitter |
| Metal2 | a collector strap per row, 3.415 um high | a base strap per row, 1.36 um high | an emitter strap per row, 3.435 um high, over the emitter pads |
| Via2 | 84 per row into the collector trunk | 18 per row into the base trunk | 84 per row into the ground trunk |
| Metal3 | the collector trunk, 6 um wide, up to the COLL label | the base trunk, 4.5 um wide, down to the VB label | the ground trunk, 6 um wide, down to the GND pin |

The ten rows' straps are joined only through the Metal3 trunks, so each net is
one connected component. The rows repeat the two-row design's corridor
unchanged: the same 9.11 um row pitch, the same 0.30 um between the Metal2
bands, and the trunks run from the south row's straps to the north row's. The router keeps 0.30 um between the different nets
it draws on Metal1 and Metal2 and 0.50 um on Metal3, puts every via on a
0.50 um pitch (0.31 um between cuts: above the foundry's 0.29 um for via
arrays larger than 3 x 3 and the deck's 0.22 um) with 0.10 um of metal around
it on both levels (the foundry's endcap minimum is 0.05 um), and draws no via
over a cell's contact bars. The parameters are in `pa/provenance.json` under
`params.routing`; the levels it derived from the cells are under
`routing.levels_um`.

### Bias branch drawn by `pa/route.py` (issue #344)

Drawn below the array (y -20.0 to -10.3). Coordinates are um.

| Device | What is drawn | Where |
|---|---|---|
| `XQref` | ten PDK `npn13G2` unit cells (`Nx=10`; the same fixed cell as the array's), each named by an `XQref` text on 63/0. Wired like one array row in which collector and base are one net: a collector post and a base strap on Metal1 per cell; a Metal2 collector band and a Metal2 base band along the whole row, both `VREF`, joined by one Metal2 jumper 1.36 um wide west of the first cell; the emitter band runs east on Metal2 to the GND trunk, which is extended south to meet it | first cell lower-left (12.45, -20.0), the row ending at x 97.45; jumper x 10.34 to 11.70 |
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
| top plate leaves | TopMetal1 strap, TopVia1 onto a separate Metal5 island, Via4, Metal4, Via3, a 4 um Metal3 strip at y = 7 into the `VB` trunk | the same at y = 12, into the `COLL` trunk |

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
a text on Metal3's text layer (30/25) lying on that net's Metal3; the four
subcircuit ports also carry a pin shape on 30/2, the PDK's `Metal3.pin`
purpose. There are no bond pads.

| Net | Metal3 shape | Label at | Pin | What it reaches |
|---|---|---|---|---|
| `RFIN` | `[-11.55, -3.0, -7.05, 1.0]` | `(-9.3, -1.0)` | yes | `Cin`'s bottom plate, by a Metal3 strip from the west. The shape sits 2 um west of the VB trunk |
| `VB` | trunk `[-5.05, -15.5, -0.55, 84.22]` | `(-2.8, -1.0)` | no (internal net) | the 140 bases, `Rb`'s west end and `Cin`'s top plate (Metal3 strip at y = 7 from the west) |
| `GND` | trunk `[120.35, -17.47, 126.35, 87.955]` | `(123.35, -1.0)` | yes, `[120.35, -3.0, 126.35, 1.0]` | the 150 emitters and the substrate tap |
| `COLL` | trunk `[126.85, 6.265, 132.85, 95.67]` | `(129.85, 93.67)` | yes, `[126.85, 91.67, 132.85, 95.67]` | the 140 collectors and `Cblock`'s top plate (Metal3 strip at y = 12 to the east); the off-chip `Lchoke` attaches here |
| `RFOUT` | `[134.85, 91.67, 139.35, 95.67]` | `(137.1, 93.67)` | yes | `Cblock`'s bottom plate, by a Metal3 strip to the east. 2 um east of the COLL trunk |
| `VCC` | `[126.85, 97.67, 132.85, 101.67]` | `(129.85, 99.67)` | yes | nothing on chip: `Lchoke` and `Iref` are off-chip. 2 um north of the COLL trunk |
| `VREF` | `[8.9, -19.5, 13.4, -15.5]` | `(11.15, -17.5)` | yes | `XQref`'s collector and base, and `Rb`'s east end |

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
klayout -b -r "$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc/ihp-sg13g2.drc" \
    -rd input=layout/pa/sg13g2_pa.gds -rd topcell=sg13g2_pa -rd tables=main \
    -rd threads=2 -rd report=<new>.lyrdb
klayout -b -r "$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/drc/rule_decks/sg13g2_maximal.drc" \
    -rd input=layout/pa/sg13g2_pa.gds -rd topcell=sg13g2_pa -rd threads=2 \
    -rd report=<new>.lyrdb
```

`generate.sh` runs `route.py --check-rules` on every stream it writes, so
`--check` covers it too. `lvs_reference.py --check` needs no PDK: it exits
`0` when `pa/lvs-reference.spice`, the LVS reference decision record 0007
derives from the committed netlist, and its provenance still reproduce. The
`klt lvs` line is the closing LVS run of T1 item 4 (the PDK's own runset,
`reference.form: "subckt-call"`); it reads the request from the repository
root so its paths resolve there, and `klt lvs --check
layout/reports/lvs-runset-klt-0.10.9.json` re-hashes its inputs.
`check-connectivity.sh` writes a dated, append-only
report under `reports/` and exits non-zero on any mismatch; its probe step first
requires one pin shape (30/2) on Metal3 under each of the RFIN, RFOUT, VCC,
GND, COLL and VREF labels (VB stays an internal label). The foundry's main
runset has no `MIM.a/b/e/f/g` or slit rules (it runs `MIM.c`, `MIM.d` and
`MIM.gR`); the second `klayout` command above, the foundry's `sg13g2_maximal.drc`,
does, and flags `MIM.g`, `MIM.h`, `MIM.b` and `MIM.e` on altered copies of the
stream (checked for this change). The
electromigration record is `python3 -I layout/pa/em.py --provenance
layout/pa/provenance.json --record <psat-sweep record.json> --netlist
design/netlist/sg13g2-pa.spice --out layout/reports/em-<date>.json --markdown`;
it also refuses to overwrite.

### What this layout is, and is not

Stated for the committed stream, GDS sha256 `b0837500...` (2026-12-22, `klt`
0.10.9). The earlier streams' records follow, dated.

- **Every unit cell of DR 0003's sizing, routed.** 140 PDK `npn13G2` unit
  cells on the array (14 devices x `Nx=10`, one column each) and 10 on the
  bias branch are wired to the netlist's connectivity: collectors to `COLL`,
  bases to `VB`, emitters to `GND`; `XQref`'s collectors and bases to `VREF`
  and its emitters to `GND`; `Rb` (`VB` to `VREF`) and a substrate tap
  (`GND`). The ports `RFIN`, `RFOUT`, `VCC`, `GND`, `COLL` and `VREF`
  terminate at the labelled Metal3 shapes above. The unit cells are unchanged
  PDK `npn13G2`; the routing adds metal and vias only, on Metal1 to Metal3 for
  the array and the bias branch, and on Metal3 to TopMetal1 for the
  capacitors. `Rb` and the tap are the PDK cells' shapes (see "Bias branch").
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
  `reports/connectivity-klt-0.10.9-20261222.json`, **508 of 508 probes
  found, 0 problems**: `COLL` in exactly one cluster holding its 140
  collectors, `Cblock`'s 12 top-plate probes and its label; `VB` its 140
  bases, `Rb.1`, `Cin`'s 12 top-plate probes and its label; `RFIN` `Cin`'s 12
  bottom-plate probes and its label; `RFOUT` `Cblock`'s 12 bottom-plate probes
  and its label; `GND` its 150 emitters, `TAP.B` and its label; `VREF`
  `XQref`'s 20 collector and base probes, `Rb.2` and its label; `VCC` a
  cluster of its own; no probe of one net in another net's cluster. A `klt
  components` pass over Metal1 to TopMetal1 and their vias is the cross-check:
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
  violations, 48 rules checked on 19 layers and 20 inapplicable. The 0.10.9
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
  metal, via and pin layer. `cont.width.1` (#58) is not waived and is not
  re-opened here. The foundry's own decks on this stream, IHP-Open-PDK
  v0.3.0 and KLayout 0.30.12: `ihp-sg13g2.drc` (`tables=main`) returned zero
  markers (`reports/drc-foundry-ihp-sg13g2-20261222.lyrdb`) and so did
  `sg13g2_maximal.drc`, which carries the `MIM.a/b/e/f/g/h` and slit rules
  the main runset lacks
  (`reports/drc-foundry-maximal-ihp-sg13g2-20261222.lyrdb`). Antenna rules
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
- **Electromigration: recorded against the DRAFT row, and not met.**
  `reports/em-20261222.json` comes from `pa/em.py`, which prices the
  conductor table in `pa/provenance.json` against the (P) §2.15 limits the
  DRAFT EM row of `spec/target-spec.md` quotes, at the per-device collector
  current of the retained design's 27-cell PVT record
  `sim/psat-sweep/records/20261122-020117-8062a122-match` divided by `Nx=10`
  per unit cell (the table counts unit cells). Those currents are
  **simulated** (ngspice transient, a DUT with ideal passives): at the
  record's worst cell (`hbt_bcs`, -40 C, VCC 0.88 V) the collector current
  is 11.52 mA peak and 2.33 mA DC per output device, 1.15 mA peak and 0.23 mA DC per
  unit; that point is labelled OUTSIDE MODEL WINDOW in the record. At the
  worst in-window point it is 3.45 mA peak and 1.27 mA DC per output device. Emitter
  conductors are priced at the collector current; base conductors and the
  isolated pads are listed but not assessed, because the bench extracts no
  base current and nothing is drawn on `RFIN`, `RFOUT` or `VCC`. The contact
  bars are listed and not priced: (P) gives 0.3 mA per contact and the HBT
  cell's contacts are bars. **The bias branch is not in the table**: `XQref`,
  `Rb`, the tap and the GND and VB trunk extensions carry the reference
  current (nominally 1 mA from the off-chip `Iref`) and are not priced;
  neither are the capacitors' tabs, straps and via stacks. At the worst cell,
  **6 of the 23 conductors are above the limit**; at the worst in-window
  point, 2 of 23 (the two trunks).

  | Net | Conductor | Drawn by | Layer | Width / vias | Limit (mA) | I DC (mA) | I pk (mA) | Flag |
  |---|---|---|---|---|---|---|---|---|
  | COLL | collector post | routing | Metal1 | 7.60 um | 7.60 | 0.23 | 1.15 | within: DC x0.03, peak x0.15 |
  | COLL | collector post via farm | routing | Via1 | 105 vias | 42.00 | 0.23 | 1.15 | within: DC x0.01, peak x0.03 |
  | COLL | collector bar | pdk-cell | Metal1 | 0.24 um | 0.36 | 0.23 | 1.15 | above limit at peak: x3.2 |
  | GND | emitter pad | pdk-cell | Metal2 | 1.55 um | 3.11 | 0.23 | 1.15 | within: DC x0.07, peak x0.37 |
  | GND | emitter Metal1 strip | pdk-cell | Metal1 | 0.70 um | 0.70 | 0.23 | 1.15 | above limit at peak: x1.6 |
  | GND | emitter via stack | pdk-cell | Via1 | 8 vias | 3.20 | 0.23 | 1.15 | within: DC x0.07, peak x0.36 |
  | GND | emitter strap | routing | Metal2 | 3.44 um | 6.87 | 3.26 | 16.13 | above limit at peak: x2.3 |
  | COLL | collector strap | routing | Metal2 | 3.42 um | 6.83 | 3.26 | 16.13 | above limit at peak: x2.4 |
  | GND | emitter strap-to-trunk via farm | routing | Via2 | 84 vias | 33.60 | 3.26 | 16.13 | within: DC x0.10, peak x0.48 |
  | COLL | collector strap-to-trunk via farm | routing | Via2 | 84 vias | 33.60 | 3.26 | 16.13 | within: DC x0.10, peak x0.48 |
  | GND | ground trunk | routing | Metal3 | 6.00 um | 12.00 | 32.56 | 161.34 | above limit: DC x2.7, peak x13.4 |
  | COLL | collector trunk | routing | Metal3 | 6.00 um | 12.00 | 32.56 | 161.34 | above limit: DC x2.7, peak x13.4 |

  The table leaves out the 11 conductors not assessed (the base path, the
  contact bars and the three isolated pads). With one tenth of a device's
  current per unit cell, the PDK cell's own collector bar (0.24 um of Metal1,
  priced at the table's 0.36 mA per narrow wire) is 3.2 times its limit at
  peak, where the one-cell-per-call layout made it 112 times; the row straps
  serve one unit of each of the 14 devices and are 2.4 times theirs; the
  trunks carry the whole array and are unchanged, 13.4 times theirs, because
  Metal1 to Metal3 carry 1 to 2 mA/um under this table and the corridor over
  a row is 3.4 um high. TopMetal1 (15 mA/um) is the layer that can carry this
  current and is not drawn for the array. The row is not ratified, its
  DC-vs-RMS reading is undecided (DR 0001, D-2), and no EM pass is claimed.
  The earlier records (`reports/em-20261207*.json`, one cell per call at the
  2026-11-21 record's 40.54 mA peak) are kept.
