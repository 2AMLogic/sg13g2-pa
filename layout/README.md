# layout

`smoke/` runs DRC and LVS on a PDK reference cell. `pa/` holds the PA layout.
Both use `klayout-tools==0.9.1` as recorded in `toolchain.json`.

## `pa/`: PA core placement, routing and bias branch (T1 item 2)

`pa/sg13g2_pa.gds` is **reproducibly generated** by `pa/generate.sh` from the
committed netlist `design/netlist/sg13g2-pa.spice`, in two steps: `klt gen
bjt_array` places one PDK `npn13G2` cell per `XQ<n>` device in two rows, then
`pa/route.py` draws the wiring over that placement, the bias branch
(`XQref`, `Rb`, one substrate tap, below the array) and the two capacitors
`Cin` and `Cblock` (west and east of the circuit). `pa/provenance.json`
records the netlist's sha256, both generator scripts' sha256, the `klt` pin,
the PDK release, the GDS sha256, and the routing's levels, ports and conductor
table. Regenerate with `layout/pa/generate.sh` (needs the pinned PDK; `source
sim/env.sh` is done by the script). Verify with
`layout/pa/generate.sh --check`: it regenerates into a temp dir and fails if
the GDS bytes or the provenance differ, so a netlist, script or pin change
turns the committed layout stale. Three regenerations at the committed scripts
(one direct `route.py` run, `generate.sh`, and `generate.sh --check`) were
byte-identical. The check needs the PDK, so it is local-only and is not a step
in the stock-runner `signoff` workflow.

The routing step needs GDS writing that keeps the PDK cells as instances.
`klt draw` at 0.9.1 flattens whatever it is given as a base (its
`keep_hierarchy` option ships after the pin,
[klayout-tools#6640](https://github.com/2AMLogic/klayout-tools/issues/6640)),
so `route.py` runs on the pinned wheel's own `klayout.db` (`uvx --from
klayout-tools==0.9.1 python`), still a throwaway environment.

### Placement

`klt gen bjt_array` with two rows and one column per pair of devices: 14 PDK
`npn13G2` cells on an 8.7 x 9.11 um pitch, cells spanning 58.9 x 16.22 um. The
routed array's bounding box is 90.0 x 31.79 um (x -11.55 to 78.45, y -3.0 to
28.79); with the bias branch the circuit is 90.0 x 48.79 um (y -20.0 to 28.79), and
with the two capacitors the stream is 632.2 x 302.2 um (x -286.1 to 346.1, y
-110.6 to 191.6). Each instance carries its netlist name as a text on 63/0: `XQ1` to
`XQ7` along the south row and `XQ8` to `XQ14` along the north row, west to
east. The 14 devices are identical and in parallel, so that assignment is a
convention for the checks and for #39, not a netlist fact.

### Routing drawn by `pa/route.py`

The router reads each placed cell's own `C`, `B` and `E` terminal texts, finds
the metal under each, and draws:

| Level | COLL | VB | GND |
|---|---|---|---|
| Metal1 | a collector post over every collector bar, 7.6 x 5.34 um | a base strap under the base bars of each row, 64.4 x 1.44 um | the cells' own emitter strips |
| Via1 | 105 per post (15 x 7 on a 0.50 um pitch) | 10 per device | the cells' 8 per emitter |
| Metal2 | a collector strap per row, 3.415 um high | a base strap per row, 1.36 um high | an emitter strap per row, 3.435 um high, over the emitter pads |
| Via2 | 84 per row into the collector trunk | 18 per row into the base trunk | 84 per row into the ground trunk |
| Metal3 | the collector trunk, 6 um wide, up to the COLL label | the base trunk, 4.5 um wide, down to the VB label | the ground trunk, 6 um wide, down to the GND pin |

The two rows' straps are joined only through the Metal3 trunks, so each net is
one connected component. The router keeps 0.30 um between the different nets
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
| `XQref` | a second PDK `npn13G2` cell (the same fixed cell as the array; `Nx` is not honoured, as for `XQ<n>`), named by an `XQref` text on 63/0. Collector post and base strap wired like one array row; a Metal2 jumper 1.36 um wide west of the cell joins collector and base, which is `VREF`; the emitter strap runs east on Metal2 to the GND trunk, which is extended south to meet it | cell lower-left (12.45, -20.0); jumper x 10.34 to 11.70 |
| `Rb` | an `rppd` poly resistor: the PDK `rppd` cell's own shapes (`sg13g2_pr.gds`, w = 0.5 um) with the body stretched to l = 1.675 um, rotated to run along x. The west end (`Rb.1`, VB) goes up Via1 and Via2 to a Metal3 stub on the VB trunk, which is extended south; the east end (`Rb.2`, VREF) goes by Metal2 to the jumper | end pads at (4.765, -15.0) and (7.0, -15.0) |
| substrate tap | the PDK `ptap` cell's shapes (one tap, 0.78 um square) under the emitter strap, joined to it by one Via1 | pad centre (35.0, -15.755) |
| `VREF` pad | Metal3 over the jumper through a Via2 farm, with a label and a pin shape | see the port table |

`Rb`'s length comes from the PDK compact model (`resistors_mod.lib`, `rppd`):
R = rsh x leff / weff + 2 x rz, with weff = w + 6 nm, rz = 35 Ohm.um / w and
the typical rsh of 260 Ohm/sq, gives 1.000 kOhm at l = 1.675 um. That is a
nominal figure from the model's parameters, not an extraction; the model's
corner rsh (234 to 286 Ohm/sq) moves the sheet part by about -10% to +10%.
The two cell copies (`RPPD_CELL`, `PTAP_CELL` in `route.py`) are in the script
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
| array (x0, y0, x1, y1) | -285.5, -110.0, -60.0, 191.0 (west of the circuit) | 120.0, -110.0, 345.5, 191.0 (east of it) |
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
substrate-coupled Metal5 sheet sits on the nets that already face a pad. That
choice is the layout's; the netlist cards carry no polarity. The PDK's LVS
runset does read an order from a capacitor card: its reader takes the two
nodes as `mim_top`, `mim_btm` in that order, so `Cin` (`VB RFIN`) compares in
the layout's order and `Cblock` (`RFOUT COLL`) is reversed against the drawn
plates ([`../manifests/README.md`](../manifests/README.md), "The closing-run
attempt").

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
| `VB` | trunk `[-5.05, -15.5, -0.55, 11.34]` | `(-2.8, -1.0)` | no (internal net) | the 14 bases, `Rb`'s west end and `Cin`'s top plate (Metal3 strip at y = 7 from the west) |
| `GND` | trunk `[59.45, -17.47, 65.45, 15.075]` | `(62.45, -1.0)` | yes, `[59.45, -3.0, 65.45, 1.0]` | the 14 emitters, `XQref`'s emitter and the substrate tap |
| `COLL` | trunk `[65.95, 6.265, 71.95, 22.79]` | `(68.95, 20.79)` | yes, `[65.95, 18.79, 71.95, 22.79]` | the 14 collectors and `Cblock`'s top plate (Metal3 strip at y = 12 to the east); the off-chip `Lchoke` attaches here |
| `RFOUT` | `[73.95, 18.79, 78.45, 22.79]` | `(76.2, 20.79)` | yes | `Cblock`'s bottom plate, by a Metal3 strip to the east. 2 um east of the COLL trunk |
| `VCC` | `[65.95, 24.79, 71.95, 28.79]` | `(68.95, 26.79)` | yes | nothing on chip: `Lchoke` and `Iref` are off-chip. 2 um north of the COLL trunk |
| `VREF` | `[8.9, -19.5, 13.4, -15.5]` | `(11.15, -17.5)` | yes | `XQref`'s collector and base, and `Rb`'s east end |

### Checks (local; each needs the pinned PDK)

```console
layout/pa/generate.sh --check
python3 -I layout/pa/lvs_reference.py --check
uvx --from "klayout-tools==0.9.1" klt drc --format json --deck sg13g2 \
    --top sg13g2_pa --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" \
    layout/pa/sg13g2_pa.gds > layout/reports/drc-klt-0.9.1.json
layout/pa/check-connectivity.sh
uvx --from klayout-tools==0.9.1 python layout/pa/route.py --check-rules \
    layout/pa/sg13g2_pa.gds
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
derives from the committed netlist, and its provenance still reproduce.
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

- **Routing of the array and the bias branch.** The 14 placed HBTs are wired
  to the netlist's connectivity: collectors to `COLL`, bases to `VB`, emitters
  to `GND`. The bias branch wires `XQref` (collector and base to `VREF`,
  emitter to `GND`), `Rb` (`VB` to `VREF`) and a substrate tap (`GND`). The
  ports `RFIN`, `RFOUT`, `VCC`, `GND`, `COLL` and `VREF` terminate at the
  labelled Metal3 shapes above. The HBT cells are unchanged PDK `npn13G2`;
  the routing adds metal and vias only, on Metal1 to Metal3 for the array and
  the bias branch, and on Metal3 to TopMetal1 for the capacitors. `Rb` and
  the tap are the PDK cells' shapes (see "Bias branch").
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
  #330 names: `klt extract` on the curated `sg13g2` deck at `klt` 0.9.1 with a
  point-to-net probe (`--probe`) at every drawn terminal of every `XQ<n>`, on
  each of the 12 tiles' plates of `Cin` and `Cblock` (Metal5 or TopMetal1, the
  deck's `metal4` / `metal5` roles) and at every labelled net, and `pa/nets.py`
  compares the probes' `cluster_id`s
  with the netlist. HBT recognition is not needed: the deck still recognises
  0 devices, and each probe reads the metal under a terminal. Record:
  `reports/connectivity-klt-0.9.1-20261210-r2.json` (the capacitors added; the
  earlier `...20261210-r1.json` and `...20261207-r3.json` are superseded and
  kept). 103 of 103 probes found; `COLL` in exactly one cluster holding its 14
  collectors, `Cblock`'s 12 top-plate probes and its label; `VB` its 14 bases,
  `Rb.1`, `Cin`'s 12 top-plate probes and its label; `RFIN` `Cin`'s 12
  bottom-plate probes and its label; `RFOUT` `Cblock`'s 12 bottom-plate probes
  and its label; `GND` its 14 emitters, `XQref.E`, `TAP.B` and its label;
  `VREF` `XQref.C`, `XQref.B`, `Rb.2` and its label; `VCC` a cluster of its own;
  no probe of one net in another net's cluster. A `klt components` pass over
  Metal1 to TopMetal1 and their vias (Via1 to Via4, TopVia1) is the
  cross-check: exactly seven components, one label each, so no stray island
  (`dead_metal` is empty). The checker was exercised on altered copies of the
  stream. For the capacitors: with the TopMetal1 straps around `Cin`'s corner
  tile erased (the 12 plates are a mesh, so one strap does not open it) it
  reports `VB` open across 2 clusters; with every TopVia1 farm erased it
  reports `COLL` and `VB` open; with a Metal5 bridge from `Cblock`'s bottom
  tab to its top-plate island it reports the `RFOUT`/`COLL` short. Earlier, on
  the array and the bias branch: with the via
  farms into the north row's collector and emitter straps erased it reports 14
  probes not found (and 8 components); with a 0.2 x 0.4 um Metal2 bridge
  between a base strap and an emitter strap it reports the short (and 5
  components); with a floating 1 x 1 um Metal2 rectangle the probes still
  match but the component count is 7 (that run predates the bias branch, whose
  nets make the baseline 7). Two further altered copies of the routed bias
  branch were run at the new baseline: with 1.5 um of the `VREF` jumper's
  Metal2 removed it reports `XQref.C` not found (and 8 components); with a
  Metal2 bridge from `Rb`'s VREF stub to the emitter strap it reports the
  `VREF`/`GND` short (and 6 components). `klt extract --probe` answered at 0.9.1,
  so no substitute checker was needed and no tool gap was filed for it.
- **DRC is `clean`; no LVS `match` is claimed** (items 3 and 4). With the
  capacitors drawn, `klt drc` on the current stream (GDS sha256 `83c6fc42...`)
  at `klt` 0.9.1 is `reports/drc-klt-0.9.1-20261210-r2.json` (and the undated
  `reports/drc-klt-0.9.1.json` item 3 cites): `status: clean`, 0
  violations, 42 rules checked on 17 layers and 20 inapplicable. The earlier
  report for the bias-branch stream (GDS `6f50f452...`),
  `reports/drc-klt-0.9.1-20261210.json`, is superseded and kept. The capacitors
  bring Metal4, Metal5, TopMetal1, MIM, Via3, Via4 and TopVia1 rules into
  play (`metal5.enclosing.mim.1`, `mim.enclosing.topvia1.1`,
  `topmetal1.space.1`, `topmetal1.width.1` and the via and metal rules for
  those levels); Vmim (129/0) is "without rules" in the curated deck, so
  nothing there measures the Vmim farm. The bias branch's earlier note stands:
  `Rb`'s own geometry is not measured by the curated deck, and `cont.width.1`
  (#58) is not waived and not re-opened here.
  The foundry's *main* runset (`ihp-sg13g2.drc`, `tables=main`) on this stream
  returned zero markers (`reports/drc-foundry-ihp-sg13g2-20261210-r2.lyrdb`),
  but that runset runs only `MIM.c`, `MIM.d` and `MIM.gR` from the MIM table:
  it has no `MIM.a`, `MIM.b`, `MIM.e`, `MIM.f`, `MIM.g`, `MIM.h` or the slit rules.
  The foundry's `sg13g2_maximal.drc` (same PDK and KLayout, deep mode) has them,
  and on this stream returned zero markers
  (`reports/drc-foundry-maximal-ihp-sg13g2-20261210.lyrdb`); it flags `MIM.g`
  and `MIM.h` on a 6,400 um2 MIM without plates, and `MIM.b` and `MIM.e` on a
  MIM and a TopMetal1 shape 0.3 um from the Cin array (altered copies, checked
  for this change; the copies are not kept). Antenna rules were not run.
  `route.py --check-rules` is all zeros, with Via3, Via4, Metal4 and Metal5
  enclosure and off-grid checks added for this change. What follows is the
  earlier text for the bias-branch and array-only streams; it keeps the
  statement of the deck's limits, and "the same GDS" below means that earlier
  stream.
  An independent run of the foundry's `ihp-sg13g2.drc`
  (IHP-Open-PDK v0.3.0, KLayout 0.30.12, `tables=main`, deep mode) on the
  same GDS returned zero markers (`reports/drc-foundry-ihp-sg13g2-20261210.lyrdb`). `route.py --check-rules` is all zeros. `cont.width.1`
  (#58) is not waived and is not re-opened here. The paragraph below describes
  the earlier array-only stream (GDS sha256 `1f34b8e9...`), whose report is
  `reports/drc-klt-0.9.1.json` and is superseded for the current GDS:
  `klt drc` on the routed stream at `klt` 0.9.1 is `reports/drc-klt-0.9.1.json`,
  `status: clean`, 0 violations, and `klt drc --check` on it reports `match`
  against the committed GDS, sha256 `1f34b8e9...`.
  The routing brings five rules into play that had nothing to measure on the
  placement (`metal2.enclosing.via2.1`, `metal3.space.1`, `metal3.width.1`,
  `via2.space.1`, `via2.width.1`): 20 rules are checked and 42 are skipped for
  no applicable geometry (15 and 47 on the placement), and `30/2`, `30/25`
  join the layers drawn without rules. The report on the unrouted placement
  (GDS sha256 `630bfca6...`) is superseded and stays in git history at commit
  `52bba4f5`. The earlier `reports/drc.json` run at `klt` 0.7.0 is
  `violations` (28, `cont.width.1`) and is **superseded**: 0.7.0's deck
  measured the PDK `npn13G2` cell's contact *bars* with the foundry's
  square-contact rule (`Cnt.a`, which upstream applies to `cont_sq` only). It
  is kept as append-only evidence of the artifact. Limits that travel with the
  `clean`: `cont.width.1` and `cont.space.1` still measure nothing (the
  routing draws no contact, and the cells' 28 merged Cont polygons are bars),
  and the curated deck does not transcribe the foundry's `CntB.*` bar-contact
  family, so bar spacing (`CntB.b1`) was not evaluated. Three more limits
  matter for the routing, and two are closed by a check of this repo's own:
  the curated deck does not transcribe the foundry's wide-line spacing rules
  (`M1.e`, `M2.e`, `M3.e`: 0.22 / 0.24 / 0.24 um when a line is wider than
  0.3 / 0.39 um and the parallel run exceeds 1 um; `M*.f` at 10 um), its
  via-array rule (`V1.b1`, `V2.b1`: 0.29 um inside an array larger than
  3 x 3), or a via's enclosure by the metal above it. `route.py
  --check-rules`, which `generate.sh` runs on every stream it writes,
  evaluates those rules with the values of (R), the PDK's layout-rules
  document, using KLayout's edge-pair checks; on the committed stream every
  count is 0. The generator also checks every routed metal, via and pin
  vertex on the 5 nm drawing grid. An independent run of IHP-Open-PDK
  v0.3.0’s `ihp-sg13g2.drc` with KLayout 0.30.12 and `tables=main`
  returned zero markers. Reducing the via pitch to 0.45 um triggers both
  array-spacing checks (`V1.b1` and `V2.b1`). The gap is filed generically as
  [klayout-tools#9209](https://github.com/2AMLogic/klayout-tools/issues/9209).
  What stays unmeasured is the deck's lack of any min-area, max-width or
  density rule for a metal. Full derivation, citations and the
  coverage disclosure: `manifests/README.md`, "T1 item 3 (DRC clean)". That
  report is cited as T1 item 3 in `manifests/sg13g2-pa.json`. The item-2
  envelope (`evidence/item2.json`) only checks that the stream reads, has a
  non-empty top cell and a dbu on grid, and binds the GDS by content hash.
- **Electromigration: the bias branch is not in the table.** The EM record
  below prices the array's conductors from the provenance at the time it was
  written and is not regenerated here: `XQref`, `Rb`, the tap and the GND and
  VB trunk extensions carry the reference current (nominally 1 mA from the
  off-chip `Iref`) and are not priced; neither are the capacitors' tabs,
  straps and via stacks, which carry the RF signal current (nothing in this
  repository estimates it). The record binds the earlier provenance and is
  stale against the current GDS.
- **Electromigration: recorded against the DRAFT row, and not met at the
  worst-cell current.** `reports/em-20261207-r3.json` comes from `pa/em.py`,
  which prices the conductor table in `pa/provenance.json` against the (P)
  §2.15 limits the DRAFT EM row of `spec/target-spec.md` quotes, at the
  per-device collector current of the retained design's 27-cell PVT record
  `sim/psat-sweep/records/20261121-003533-b2746d0-match`. Those currents are
  **simulated** (ngspice transient, ideal passives, ideal off-chip
  L-section): at the record's worst cell (`hbt_bcs`, -40 C, VCC 0.88 V) the
  collector current is 40.54 mA peak and 17.49 mA DC per device, where DC is
  an upper bound (P_DC / V_CC less the 1 mA reference, over 14 devices). That
  point is itself labelled OUTSIDE MODEL WINDOW in the record. At the worst
  point inside the model window the current is 3.85 mA peak and 1.70 mA DC per
  device. Emitter conductors are priced at the collector current; base
  conductors and the isolated pads are listed but not assessed, because the
  bench extracts no base current and nothing is drawn on `RFIN`, `RFOUT` or
  `VCC`. The contact bars are listed and not priced: (P) gives 0.3 mA per
  contact and the HBT cell's contacts are bars.

  At the worst cell, 11 of the 23 conductors are above the limit; at the
  worst in-window point, 8 of 23.

  | Net | Conductor | Drawn by | Layer | Width / vias | Limit (mA) | I DC (mA) | I pk (mA) | Flag |
  |---|---|---|---|---|---|---|---|---|
  | COLL | collector post | routing | Metal1 | 7.60 um | 7.60 | 17.49 | 40.54 | above limit: DC x2.3, peak x5.3 |
  | COLL | collector post via farm | routing | Via1 | 105 vias | 42.00 | 17.49 | 40.54 | within: DC x0.42, peak x0.97 |
  | VB | base via farm | routing | Via1 | 10 vias | 4.00 | - | - | not assessed |
  | COLL | collector bar | pdk-cell | Metal1 | 0.24 um | 0.36 | 17.49 | 40.54 | above limit: DC x48.6, peak x112.6 |
  | VB | base bar | pdk-cell | Metal1 | 0.24 um | 0.36 | - | - | not assessed |
  | GND | emitter pad | pdk-cell | Metal2 | 1.55 um | 3.11 | 17.49 | 40.54 | above limit: DC x5.6, peak x13.0 |
  | GND | emitter Metal1 strip | pdk-cell | Metal1 | 0.70 um | 0.70 | 17.49 | 40.54 | above limit: DC x25.0, peak x57.9 |
  | GND | emitter via stack | pdk-cell | Via1 | 8 vias | 3.20 | 17.49 | 40.54 | above limit: DC x5.5, peak x12.7 |
  | COLL | collector contact bar | pdk-cell | Cont | 0.16 um | - | - | - | not assessed |
  | VB | base contact bar | pdk-cell | Cont | 0.16 um | - | - | - | not assessed |
  | VB | base strap, Metal1 | routing | Metal1 | 1.44 um | 1.44 | - | - | not assessed |
  | VB | base strap, Metal2 | routing | Metal2 | 1.36 um | 2.72 | - | - | not assessed |
  | GND | emitter strap | routing | Metal2 | 3.44 um | 6.87 | 122.44 | 283.80 | above limit: DC x17.8, peak x41.3 |
  | COLL | collector strap | routing | Metal2 | 3.42 um | 6.83 | 122.44 | 283.80 | above limit: DC x17.9, peak x41.6 |
  | VB | base strap-to-trunk via farm | routing | Via2 | 18 vias | 7.20 | - | - | not assessed |
  | GND | emitter strap-to-trunk via farm | routing | Via2 | 84 vias | 33.60 | 122.44 | 283.80 | above limit: DC x3.6, peak x8.4 |
  | COLL | collector strap-to-trunk via farm | routing | Via2 | 84 vias | 33.60 | 122.44 | 283.80 | above limit: DC x3.6, peak x8.4 |
  | VB | base trunk and pad | routing | Metal3 | 4.50 um | 9.00 | - | - | not assessed |
  | GND | ground trunk | routing | Metal3 | 6.00 um | 12.00 | 244.88 | 567.60 | above limit: DC x20.4, peak x47.3 |
  | COLL | collector trunk | routing | Metal3 | 6.00 um | 12.00 | 244.88 | 567.60 | above limit: DC x20.4, peak x47.3 |
  | RFIN | pad | routing | Metal3 | 4.00 um | 8.00 | - | - | not assessed |
  | RFOUT | pad | routing | Metal3 | 4.00 um | 8.00 | - | - | not assessed |
  | VCC | pad | routing | Metal3 | 4.00 um | 8.00 | - | - | not assessed |

  The binding conductor is not the routing but the PDK cell. Its collector bar
  is 0.24 um of Metal1: below the 0.36 um the row's 1 mA/um figure applies to,
  so it is priced at the table's 0.36 mA per narrow wire. Merged with the post
  and read as a wide wire across the bar's 1.85 um length it would be 1.85
  mA, still 9.5 times the DC and 22 times the peak current; its eight emitter
  vias are 3.2 mA. No routing can change those. Of what the routing draws,
  only the collector post via farms are within the limit at the worst-cell
  current (42.0 mA, 0.97 of the peak current); the posts, straps and trunks are not, because Metal1 to
  Metal3 carry 1 to 2 mA/um under this table and the corridor over a row is
  3.4 um high. Metal4, Metal5 and the top metals are not used; TopMetal1 (15
  mA/um) is the layer that can carry this current and is not drawn here. The
  row is not ratified, its DC-vs-RMS reading is undecided (DR 0001, D-2), and
  no EM pass is claimed.
- **The netlist correspondence does not hold: the layout has one tenth of
  the schematic's HBTs.** The netlist devices are `Nx=10`, and the PDK's own
  xschem symbol (`npn13G2.sym`) writes that call for LVS as `le=900e-9
  we=70.0n m=@Nx`: `Nx` is the multiplier, so the 14 array calls are `m=140`
  and `XQref` is `m=10`. The PDK `npn13G2` cell is a fixed single-emitter
  layout and `klt gen` ignored the `Nx` parameter (generator note in
  `provenance.json`), so the layout holds one unit cell per call: 14 and 1.
  The PDK's LVS runset extracts them as such
  (`reports/lvs-foundry-ihp-sg13g2-20261210-extracted.cir`). Whether the
  layout is completed to the schematic or the schematic is re-sized is a
  design ruling, open on #39. `Rb`, `Cin` and `Cblock` have the same gap in
  another form: the netlist states ideal values where the layout draws PDK
  devices with geometry.
- **For item 4 there is the staged census run and a closing-run attempt,
  and neither is a compare.** On the curated `sg13g2` deck at `klt` 0.9.1,
  `klt extract` recognises none of the HBTs (0 devices), and `klt lvs`
  (`pa/lvs.request.json`) exits `1` on the item-1 netlist's `Iref` card. The
  PDK's own runset recognises all 15, but its reader cannot read the LVS
  reference decision record 0007 derives (`pa/lvs-reference.spice`): it stops
  on the netlist's ideal capacitor card, exit `1`, no report
  (`pa/lvs-runset.request.json`,
  `reports/lvs-runset-klt-0.9.1.error.json`). Records:
  `manifests/README.md`, "T1 item 4 (LVS clean)". The staged census report
  `reports/extract-klt-0.9.1.json` binds the unrouted stream (GDS sha256
  `630bfca6...`), so `klt extract --check` on it now reports `drifted` against
  the routed GDS; it stays as the record of that run.
