#!/usr/bin/env python3
"""Route layout/pa's npn13G2 placement to the PA netlist's connectivity.

    route.py <placement.gds> <routed.gds> --units N [--routing <routing.json>]
    route.py --probes <routed.gds>
    route.py --check-rules <routed.gds>

The placement is a `klt gen bjt_array` grid of unit rows x device columns, one
PDK `npn13G2` unit cell each. A netlist device `XQ<n>` is `Nx` unit cells in
parallel (DR 0003: 14 x `Nx=10`, 140 Nx units), so every column is one device
and `--units` is its `Nx`: the layout draws all of them. The bias device
`XQref` is drawn the same way, `Nx` unit cells in a row south of the array.

The array's collector and ground current is carried on the thick top metals
(issue #385): a TopMetal1 finger of each net over every device column, tapped
down to that net's Metal2 row strap in every row, joining a TopMetal1 +
TopMetal2 bus north (COLL, pin at the east end) and south (GND, pin at the
west end) of the circuit.

Draws, over that placement, the wiring the netlist `design/netlist/
sg13g2-pa.spice` asks of the drawn HBTs -- collectors to COLL, bases to VB,
emitters to GND -- and the labelled pin shapes of the ports RFIN, RFOUT, VCC
and GND; and the bias branch (issue #344): the `XQref` row with collector and
base joined (net VREF), the resistor `Rb` (VB to VREF), and a substrate tap on
GND; and the two capacitors `Cin` (VB to RFIN) and `Cblock` (RFOUT to COLL),
each a 3 x 4 tiling of MIM capacitors (Metal5 bottom plate, TopMetal1 top
plate) wired to the existing nets. It draws no Lchoke or Iref (off-chip,
decision record 0007).

Needs the pinned wheel's klayout.db:

    uvx --from klayout-tools==<pin> python layout/pa/route.py <placement.gds> <out.gds>

`--probes` reads a routed stream back and prints the point-to-net probes the
connectivity check asks `klt extract` for: one at every drawn terminal of
every unit cell (`XQ<n>#<u>.<C|B|E>`, unit `u` counted south to north, named
by the instance texts this script writes) and one at every labelled net.

`--check-rules` evaluates the foundry BEOL rules the curated `sg13g2` deck
does not transcribe (drawing grid, wide-line spacing, via arrays, a via's
enclosure by both metals) and exits 1 on a violation. `generate.sh` runs
the checks on every stream it writes.
"""
import argparse
import json
import re
import sys

import klayout.db as db

DBU_UM = 0.001
GRID = 5  # SG13G2 drawing grid, in 1 nm database units
LAYERS = {
    "Cont": (6, 0), "Metal1": (8, 0), "Via1": (19, 0, 190), "Metal2": (10, 0),
    "Via2": (29, 0, 190), "Metal3": (30, 0), "Metal3.text": (30, 25), "Metal3.pin": (30, 2),
    "instance name": (63, 0),
    "Via3": (49, 0, 190), "Metal4": (50, 0), "Via4": (66, 0, 190), "Metal5": (67, 0),
    "TopVia1": (125, 0, 420), "TopMetal1": (126, 0), "MIM": (36, 0), "Vmim": (129, 0, 420),
    "TopVia2": (133, 0, 900), "TopMetal2": (134, 0), "TopMetal2.pin": (134, 2), "TopMetal2.text": (134, 25),
}
ROLE = {"Metal1": "metal0", "Metal2": "metal1", "Metal3": "metal2", "Metal4": "metal3",
        "Metal5": "metal4", "TopMetal1": "metal5", "TopMetal2": "metal6"}
TERMINALS = ("C", "B", "E")
CARRIES = {"COLL": "collector", "GND": "emitter", "VB": "base", "RFIN": "none", "RFOUT": "none", "VCC": "none"}
# COLL and VREF are pins so the off-chip Lchoke and Iref can attach (decision record 0007).
PORTS = (("RFIN", True), ("RFOUT", True), ("VCC", True), ("GND", True), ("COLL", True), ("VB", False),
         ("VREF", True))
TOP_PORTS = ("COLL", "GND")  # pins on TopMetal2; every other port is on Metal3
# Sheet resistance, ohm/sq: the PDK LVS deck's RSH_RES_TOPMETAL1/2 (res_extraction.lvs). A stitched
# TopMetal1 + TopMetal2 bus is assumed to split its current as the two sheet conductances.
TM_RSH = {"TopMetal1": 0.018, "TopMetal2": 0.011}
TM_SHARE = {k: round((1 / v) / sum(1 / x for x in TM_RSH.values()), 4) for k, v in TM_RSH.items()}
INSTANCE_NAME = re.compile(r"^XQ([0-9]+|ref)$")
PROBE_TEXT = re.compile(r"^(Rb\.[12]|TAP\.B|(Cin|Cblock)\.[12]#[0-9]+)$")
# Capacitor terminal -> (die net, plate). Die RFIN is assembly INM (DR 0009). Reference: `XCin VB RFIN`, `XCblock COLL RFOUT`. The
# PDK's LVS reader takes a cap_cmim card's nodes as mim_top, mim_btm in that order, so terminal 1 is
# the top plate (TopMetal1, the internal side) and terminal 2 the bottom plate (Metal5, the pad side).
CAP_PLATES = {"Cin.1": ("VB", "TopMetal1"), "Cin.2": ("RFIN", "Metal5"),
              "Cblock.1": ("COLL", "TopMetal1"), "Cblock.2": ("RFOUT", "Metal5")}
NET_OF = {"C": "COLL", "B": "VB", "E": "GND"}
REF_NET_OF = {"C": "VREF", "B": "VREF", "E": "GND"}
CAP_COLS, CAP_ROWS = 3, 4
CAP_TILE_CELL = "sg13g2_pa_cmim_tile"  # MIM tiles per capacitor: 12 x 8.33 pF nominal
RB_OHMS, RB_RSH, RB_W, RB_RZ_SPEC = 1000.0, 260.0, 0.5, 35.0  # ohm; rppd typ rsh ohm/sq; um; ohm.um
TEXT_SIZE = 500
PARAMS_UM = {
    "gap": 0.30,
    "via_pitch": 0.50,
    "via_enclosure": 0.10,
    "post_gap": 1.10,
    "base_depth": 1.20,
    "base_farm_half_width": 1.20,
    "pad_cover": 0.015,
    "trunk_offset": 0.75,
    "finger_width": 2.71,
    "finger_half_gap": 0.82,
    "bus_width": 29.00,
    "coll_bus_gap": 0.50,
    "gnd_bus_top": -23.00,
    "gnd_pin_x": -8.00,
    "coll_pin_offset": 7.05,
    "pin_length": 4.00,
    "pin_stitch_length": 8.00,
    "stitch_pitch": 2.00,
    "ref_strap_overhang": 6.55,
    "rfout_y": 82.00,
    "base_trunk_width": 4.50,
    "pad_height": 4.00,
    "pad_width": 4.50,
    "pad_clearance": 2.00,
    "south_margin": 3.00,
    "ref_x": 12.00,
    "ref_y": -20.00,
    "jumper_width": 1.36,
    "rb_x": 7.00,
    "rb_y": -15.00,
    "vref_pad_x": 8.90,
    "mim_side": 74.50,
    "mim_gap": 1.00,
    "mim_m5_enclosure": 0.60,
    "mim_tm1_inset": 0.345,
    "mim_vmim_inset": 0.765,
    "mim_vmim_pitch": 1.26,
    "cap_y0": -110.00,
    "cin_x_east": -60.00,
    "cblock_x_west": 160.00,
    "cap_tab_width": 4.00,
    "cap_land_width": 7.00,
    "cap_land_height": 6.00,
    "cap_land_offset": 4.00,
    "cap_topvia_pitch": 0.90,
    "cap_strap_width": 6.00,
    "cin_top_y": 7.00,
}
MIM_C_FF_PER_UM2, MIM_C_FF_PER_UM = 1.5, 0.04  # cap_mod cmim_core: CJ = 1.5 fF/um2, CJSW = 40 aF/um


def nm(microns):
    return round(microns / DBU_UM)


def um(dbu):
    return round(dbu * DBU_UM, 3)


def um_box(rect):
    return [um(rect.left), um(rect.bottom), um(rect.right), um(rect.top)]


def grid_midpoint(lo, hi):
    """Midpoint rounded down to a manufacturing-grid coordinate."""
    return (lo + hi) // (2 * GRID) * GRID


def centre(rect):
    return (rect.left + rect.right) // 2, (rect.bottom + rect.top) // 2


def text_at(shape):
    trans = shape.text_trans if not callable(shape.text_trans) else shape.text_trans()
    return shape.text_string, db.Point(trans.disp.x, trans.disp.y)


class Drawing:
    """Every shape this script adds to the top cell, and the conductor table
    the electromigration record reads."""

    def __init__(self, layout, top):
        self.layout, self.top = layout, top
        self.conductors = []

    def box(self, layer, x0, y0, x1, y1):
        self.top.shapes(self.layout.layer(*LAYERS[layer])).insert(db.Box(x0, y0, x1, y1))

    def raw(self, layer, datatype, x0, y0, x1, y1):
        self.top.shapes(self.layout.layer(layer, datatype)).insert(db.Box(x0, y0, x1, y1))

    def text(self, layer, string, x, y):
        label = db.Text(string, db.Trans(int(x), int(y)))
        label.size = TEXT_SIZE
        self.top.shapes(self.layout.layer(*LAYERS[layer])).insert(label)

    def conductor(self, net, segment, origin, layer, kind, carries=None, devices=0, count=1, **facts):
        self.conductors.append({"net": net, "segment": segment, "origin": origin, "layer": layer,
                                "kind": kind, "carries": carries or CARRIES[net],
                                "devices_served": devices, "count": count, **facts})

    def wire(self, net, segment, origin, layer, width, devices, count=1, record=True, **facts):
        if record:
            self.conductor(net, segment, origin, layer, "wire", devices=devices, count=count,
                           width_um=um(width), **facts)

    def farm(self, net, segment, origin, layer, centers, devices, count=1, record=True, **facts):
        half = LAYERS[layer][2] // 2
        for cx, cy in centers:
            self.box(layer, cx - half, cy - half, cx + half, cy + half)
        if record:
            self.conductor(net, segment, origin, layer, "via", devices=devices, count=count,
                           via_count=len(centers), **facts)


def grid(x0, y0, x1, y1, pitch):
    """Centres of a pitch grid filling [x0, x1] x [y0, y1], centred in it."""
    nx, ny = (x1 - x0) // pitch + 1, (y1 - y0) // pitch + 1
    ox = grid_midpoint(x0, x1 - (nx - 1) * pitch)
    oy = grid_midpoint(y0, y1 - (ny - 1) * pitch)
    return [(ox + i * pitch, oy + j * pitch) for j in range(ny) for i in range(nx)]


def single_top(layout):
    tops = list(layout.top_cells())
    if len(tops) != 1:
        raise SystemExit(f"route.py: expected one top cell, found {[c.name for c in tops]}")
    return tops[0]


def instance_shapes(layout, inst, layer):
    it = inst.cell.begin_shapes_rec(layout.layer(*LAYERS[layer][:2]))
    out = []
    while not it.at_end():
        shape = it.shape()
        if not shape.is_text():
            out.append(shape.polygon.bbox().transformed(inst.cplx_trans * it.trans()))
        it.next()
    return out


# Geometry of the PDK `rppd` cell (sg13g2_pr.gds, 0.5 x 0.5 um, w = 0.5 um), as (layer, datatype,
# x0, y0, x1, y1) in nm with the body along y from 0 to 500. `rb_shapes` stretches the body: a
# box above y = 500 moves up by the extension, a box ending at y = 500 grows by it.
RPPD_CELL = (
    (8, 0, 20, 630, 480, 930), (8, 0, 20, -430, 480, -130), (6, 0, 70, 700, 430, 860),
    (6, 0, 70, -360, 430, -200), (14, 0, -180, 500, 680, 1110), (14, 0, -180, 0, 680, 500),
    (14, 0, -180, -610, 680, 0), (5, 0, 0, 700, 500, 930), (5, 0, 0, 500, 500, 700),
    (5, 0, 0, -430, 500, -200), (5, 0, 0, -200, 500, 0), (28, 0, -200, 0, 700, 500),
    (8, 2, 20, 630, 480, 930), (8, 2, 20, -430, 480, -130), (111, 0, -180, 500, 680, 1110),
    (111, 0, -200, 0, 700, 500), (111, 0, -180, -610, 680, 0), (128, 0, 0, 0, 500, 500),
    (52, 0, 0, 0, 500, 500),
)
# Geometry of the PDK `ptap` cell, 0.78 um square.
PTAP_CELL = (
    (8, 0, 90, 90, 690, 690), (6, 0, 480, 480, 640, 640), (6, 0, 140, 480, 300, 640),
    (6, 0, 480, 140, 640, 300), (6, 0, 140, 140, 300, 300), (1, 0, 0, 0, 780, 780),
    (14, 0, -30, -30, 810, 810), (8, 2, 90, 90, 690, 690),
)


def rb_length_nm():
    """Body length l (nm, 5 nm grid) at which the rppd compact model gives RB_OHMS at the typical
    sheet resistance: R = rsh * leff / weff + 2 * rz, weff = w + 6 nm, rz = 35 ohm.um / w."""
    weff = RB_W + 0.006
    leff = (RB_OHMS - 2 * RB_RZ_SPEC / RB_W) * weff / RB_RSH
    return int(round(leff * 1000 / GRID)) * GRID


def rb_shapes(body_nm):
    ext = body_nm - 500
    out = []
    for layer, dt, x0, y0, x1, y1 in RPPD_CELL:
        if y0 >= 500:
            y0, y1 = y0 + ext, y1 + ext
        elif y1 == 500:
            y1 += ext
        out.append((layer, dt, x0, y0, x1, y1))
    return out


def rotated(box, tx, ty):
    """A cell-frame box after R90 ((x, y) -> (-y, x)) and a shift."""
    x0, y0, x1, y1 = box
    return -y1 + tx, x0 + ty, -y0 + tx, x1 + ty


def placed_devices(layout, top):
    """Every placed HBT: its bbox, its terminal rectangles and their metal."""
    def terminal_texts(cell):
        found = {}
        for li in layout.layer_indexes():
            for s in cell.shapes(li).each():
                if s.is_text() and s.text_string in TERMINALS:
                    found[s.text_string] = text_at(s)[1]
        return found

    # The capacitor tile cell (CAP_TILE_CELL) is a second child; the HBT is the one with C/B/E texts.
    children = [c for c in (layout.cell(ci) for ci in top.each_child_cell()) if terminal_texts(c)]
    if len(children) != 1:
        raise SystemExit(f"route.py: expected one device cell under {top.name}, found "
                         f"{[c.name for c in children]}")
    cell = children[0]
    anchors = terminal_texts(cell)
    if sorted(anchors) != sorted(TERMINALS):
        raise SystemExit(f"route.py: {cell.name} carries no C/B/E terminal texts")
    devices = []
    for inst in top.each_inst():
        if inst.cell != cell:
            continue
        shapes = {layer: instance_shapes(layout, inst, layer) for layer in ("Metal1", "Metal2")}
        entry = {"bbox": inst.bbox(), "terms": {}, "trans": inst.trans}
        for term in TERMINALS:
            point = inst.trans * anchors[term]
            for layer in ("Metal2", "Metal1"):
                hits = [b for b in shapes[layer] if b.contains(point)]
                if hits:
                    if len(hits) != 1:
                        raise SystemExit(f"route.py: the {term} text of an {cell.name} falls on "
                                         f"{len(hits)} {layer} shapes")
                    entry["terms"][term] = {"layer": layer, "rect": hits[0]}
                    break
            else:
                raise SystemExit(f"route.py: no metal under the {term} text of an {cell.name}")
        for layer in ("Metal1", "Via1", "Cont"):
            entry[layer] = instance_shapes(layout, inst, layer)
        devices.append(entry)
    if not devices:
        raise SystemExit(f"route.py: {top.name} instantiates no {cell.name}")
    return cell.name, devices


def name_instances(devices, texts):
    """Netlist name -> the unit cells drawn for it, south to north.

    Without `texts`, a bare placement, the cells are named column by column
    from the west: every cell of a column is one unit of the same netlist
    device `XQ<n>` (its `Nx`), so a placement of unit rows x device columns
    names `XQ1..XQ<columns>`. With `texts`, the `XQ<n>` texts of a routed
    stream, the names are read back from the stream: each unit cell carries
    its device's name, and the bias device `XQref` is among them.
    """
    south_to_north = lambda k: (devices[k]["bbox"].bottom, devices[k]["bbox"].left)  # noqa: E731
    order = sorted(range(len(devices)), key=south_to_north)
    if texts is None:
        columns = {}
        for k in order:
            columns.setdefault(devices[k]["bbox"].left, []).append(k)
        cols = [ks for _, ks in sorted(columns.items())]
        if len({len(ks) for ks in cols}) != 1:
            raise SystemExit("route.py: the placement is not a full grid of equal columns")
        return {f"XQ{c + 1}": ks for c, ks in enumerate(cols)}
    names = {}
    for string, point in texts:
        if not INSTANCE_NAME.match(string):
            continue
        inside = [k for k in order if devices[k]["bbox"].contains(point)]
        if len(inside) != 1:
            raise SystemExit(f"route.py: the instance text {string} names {len(inside)} devices")
        if any(inside[0] in ks for ks in names.values()):
            raise SystemExit("route.py: multiple instance texts name the same device; "
                             "each unit cell needs one name")
        names.setdefault(string, []).append(inside[0])
    groups = {name: sorted(ks, key=south_to_north) for name, ks in names.items()}
    core = sorted((n for n in groups if n != "XQref"), key=lambda s: int(s[2:]))
    sizes = {len(ks) for ks in groups.values()}
    if core != [f"XQ{n}" for n in range(1, len(core) + 1)]:
        raise SystemExit(f"route.py: the instance texts {sorted(names)} do not name "
                         f"XQ1..XQ{len(core)}")
    if len(sizes) != 1:
        raise SystemExit(f"route.py: the instance texts name devices of {sorted(sizes)} unit cells "
                         "each; every device has the same Nx")
    return groups


def instance_texts(layout, top):
    return [text_at(s) for s in top.shapes(layout.layer(*LAYERS["instance name"])).each() if s.is_text()]


def device_conductors(draw, d, n_dev):
    c, b, e = (d["terms"][t]["rect"] for t in TERMINALS)
    draw.conductor("COLL", "collector bar", "pdk-cell", "Metal1", "wire", devices=1, count=n_dev,
                   width_um=um(min(c.width(), c.height())))
    draw.conductor("VB", "base bar", "pdk-cell", "Metal1", "wire", devices=1, count=n_dev,
                   width_um=um(min(b.width(), b.height())))
    draw.conductor("GND", "emitter pad", "pdk-cell", "Metal2", "wire", devices=1, count=n_dev,
                   width_um=um(min(e.width(), e.height())))
    strips = [s for s in d["Metal1"] if s != c and s != b]
    if len(strips) == 1:
        draw.conductor("GND", "emitter Metal1 strip", "pdk-cell", "Metal1", "wire", devices=1,
                       count=n_dev, width_um=um(min(strips[0].width(), strips[0].height())))
    draw.conductor("GND", "emitter via stack", "pdk-cell", "Via1", "via", devices=1, count=n_dev,
                   via_count=len(d["Via1"]))
    for term, net, label in (("C", "COLL", "collector contact bar"), ("B", "VB", "base contact bar")):
        bar = d["terms"][term]["rect"]
        near = min(d["Cont"], key=lambda r: abs(centre(r)[0] - centre(bar)[0]) + abs(centre(r)[1] - centre(bar)[1]))
        draw.conductor(net, label, "pdk-cell", "Cont", "unpriced", devices=1, count=n_dev,
                       width_um=um(min(near.width(), near.height())),
                       length_um=um(max(near.width(), near.height())))


def nominal_cap_ff(side_um):
    """cmim_core (capacitors_mod.lib, typical): CJ x area + CJSW x perimeter, side in um."""
    return MIM_C_FF_PER_UM2 * side_um * side_um + MIM_C_FF_PER_UM * 4 * side_um


def mim_tile(layout, p):
    """One MIM tile in its own cell, origin at the MIM's lower-left corner: the MIM (36/0), the
    Metal5 bottom plate 0.60 um outside it, the TopMetal1 top plate 0.345 um inside it and a Vmim
    farm joining the MIM to the top plate. Insets and via pitch are the PDK cmim cell's own."""
    side, enc, ins = nm(p["mim_side"]), nm(p["mim_m5_enclosure"]), nm(p["mim_tm1_inset"])
    vin, vpitch, vsize = nm(p["mim_vmim_inset"]), nm(p["mim_vmim_pitch"]), LAYERS["Vmim"][2]
    cell = layout.create_cell(CAP_TILE_CELL)

    def put(layer, x0, y0, x1, y1):
        cell.shapes(layout.layer(*LAYERS[layer][:2])).insert(db.Box(x0, y0, x1, y1))

    put("MIM", 0, 0, side, side)
    put("Metal5", -enc, -enc, side + enc, side + enc)
    put("TopMetal1", ins, ins, side - ins, side - ins)
    count = (side - 2 * vin - vsize) // vpitch + 1
    slack = side - 2 * vin - ((count - 1) * vpitch + vsize)
    start = vin + slack // 2 // GRID * GRID
    for i in range(count):
        for j in range(count):
            put("Vmim", start + i * vpitch, start + j * vpitch, start + i * vpitch + vsize,
                start + j * vpitch + vsize)
    return cell, count


def via_centres(x0, y0, x1, y1, via, p):
    """The capacitor-exit via grid of one level over a rectangle."""
    pitch = nm(p["cap_topvia_pitch"]) if via == "TopVia1" else nm(p["via_pitch"])
    inset = (nm(0.42) if via == "TopVia1" else nm(p["via_enclosure"])) + LAYERS[via][2] // 2
    return grid(x0 + inset, y0 + inset, x1 - inset, y1 - inset, pitch)


def via_count(x0, y0, x1, y1, via, p):
    return len(via_centres(x0, y0, x1, y1, via, p))


def tap_stack(draw, net, segment, rect, p, devices, count, record, **facts):
    """A Metal2 strap to TopMetal1 finger stack over `rect`: Via2, Metal3, Via3, Metal4, Via4,
    Metal5, TopVia1. `p` is in database units."""
    x0, y0, x1, y1 = rect
    for via, pad in (("Via2", "Metal3"), ("Via3", "Metal4"), ("Via4", "Metal5"), ("TopVia1", None)):
        if via == "TopVia1":
            inset, pitch = nm(0.42) + LAYERS[via][2] // 2, p["cap_topvia_pitch"]
        else:
            inset, pitch = p["via_enclosure"] + LAYERS[via][2] // 2, p["via_pitch"]
        draw.farm(net, f"{segment}, {via}", "routing", via,
                  grid(x0 + inset, y0 + inset, x1 - inset, y1 - inset, pitch),
                  devices, count, record=record, **facts)
        if pad:
            draw.box(pad, x0, y0, x1, y1)
            draw.wire(net, f"{segment}, {pad} pad", "routing", pad, min(x1 - x0, y1 - y0),
                      devices, count, record=record, **facts)


def top_farm(draw, x0, y0, x1, y1, p):
    """TopVia2 centres over a TopMetal1 + TopMetal2 overlap, enclosed 0.50 um by both."""
    inset = nm(0.5) + LAYERS["TopVia2"][2] // 2
    centres = grid(x0 + inset, y0 + inset, x1 - inset, y1 - inset, p["stitch_pitch"])
    half = LAYERS["TopVia2"][2] // 2
    for cx, cy in centres:
        draw.box("TopVia2", cx - half, cy - half, cx + half, cy + half)
    return len(centres)


def via_stack(draw, rect, vias, p):
    """A farm of each via layer in `vias` over `rect`, each inset by its metal enclosure."""
    for via in vias:
        draw.farm("-", "cap", "routing", via, via_centres(*rect, via, p), 0, record=False)


def draw_cap(draw, top, tile, p, name, x0, outward, bottom_y, bottom_end, top_y=None, top_end=None):
    """One capacitor: CAP_COLS x CAP_ROWS tiles on a shared Metal5 sheet (the bottom plate) and one
    TopMetal1 network (the top plate; straps cross the gaps). Both plates leave the array on the
    side facing the circuit (`outward` is +1 or -1 in x) and drop to Metal3: the bottom plate by a
    Metal5 tab, the top plate by a TopMetal1 strap onto a separate Metal5 island (TopVia1), then
    Via4, Metal4 and Via3. Metal3 strips run to `bottom_end` (into the pad, over `bottom_y`, a
    (y0, y1) pair) and `top_end` (into the trunk, centred on `top_y`). With no `top_y` the top plate
    is left to the caller: the COLL bus runs straight onto `Cblock`'s TopMetal1."""
    side, gap = nm(p["mim_side"]), nm(p["mim_gap"])
    pitch, ins, strap = side + gap, nm(p["mim_tm1_inset"]), nm(p["cap_strap_width"])
    land_w, land_h, off = nm(p["cap_land_width"]), nm(p["cap_land_height"]), nm(p["cap_land_offset"])
    y0 = nm(p["cap_y0"])
    width, height = CAP_COLS * side + (CAP_COLS - 1) * gap, CAP_ROWS * side + (CAP_ROWS - 1) * gap
    top.insert(db.CellInstArray(tile.cell_index(), db.Trans(x0, y0), db.Vector(pitch, 0),
                                db.Vector(0, pitch), CAP_COLS, CAP_ROWS))
    for r in range(CAP_ROWS):
        for c in range(CAP_COLS):
            ox, oy = x0 + c * pitch, y0 + r * pitch
            for term in (1, 2):
                draw.text("instance name", f"{name}.{term}#{r * CAP_COLS + c + 1}", ox + side // 2, oy + side // 2)
            if c + 1 < CAP_COLS:
                draw.box("TopMetal1", ox + side - ins - nm(1.0), oy + (side - strap) // 2,
                         ox + pitch + ins + nm(1.0), oy + (side + strap) // 2)
            if r + 1 < CAP_ROWS:
                draw.box("TopMetal1", ox + (side - strap) // 2, oy + side - ins - nm(1.0),
                         ox + (side + strap) // 2, oy + pitch + ins + nm(1.0))
    edge = x0 + width if outward > 0 else x0  # the MIM edge facing the circuit

    def span(u0, u1, *more):  # x extent of [u0, u1] outward of the edge, joined with the x values in `more`
        xs = [edge + outward * u0, edge + outward * u1, *more]
        return min(xs), max(xs)

    by0, by1 = bottom_y
    lx0, lx1 = span(off, off + land_w)
    tab0, tab1 = span(-nm(1.0), off + land_w)
    draw.box("Metal5", tab0, by0, tab1, by1)
    draw.box("Metal4", lx0, by0, lx1, by1)
    via_stack(draw, (lx0, by0, lx1, by1), ("Via4", "Via3"), p)
    s0, s1 = span(off, off + land_w, bottom_end)
    draw.box("Metal3", s0, by0, s1, by1)

    facts = {"carries": "none"}
    draw.wire(name, "capacitor top-plate mesh", "routing", "TopMetal1", strap, 0, **facts)
    draw.wire(name, "capacitor bottom-plate tab", "routing", "Metal5", by1 - by0, 0, **facts)
    for layer in ("Metal4", "Metal3"):
        draw.wire(name, f"capacitor bottom-plate exit, {layer}", "routing", layer,
                  min(lx1 - lx0, by1 - by0), 0, **facts)
    for via in ("Via4", "Via3"):
        draw.conductor(name, f"capacitor bottom-plate exit, {via}", "routing", via, "via",
                       via_count=via_count(lx0, by0, lx1, by1, via, p), **facts)
    result = {"tiles": CAP_COLS * CAP_ROWS, "tile_side_um": p["mim_side"],
              "mim_area_um2": round(CAP_COLS * CAP_ROWS * p["mim_side"] ** 2, 2),
              "nominal_ff": round(CAP_COLS * CAP_ROWS * nominal_cap_ff(p["mim_side"]), 1),
              "array_um": [um(x0), um(y0), um(x0 + width), um(y0 + height)]}
    if top_y is None:
        return result

    ty0, ty1 = top_y - land_h // 2, top_y + land_h // 2
    ux0, ux1 = span(off, off + land_h)
    strap0, strap1 = span(-nm(5.0), off + land_h)
    draw.box("TopMetal1", strap0, ty0, strap1, ty1)
    for layer in ("Metal5", "Metal4", "Metal3"):
        draw.box(layer, ux0, ty0, ux1, ty1)
    m0, m1 = span(off, off + land_h, top_end)
    draw.box("Metal3", m0, top_y - nm(2.0), m1, top_y + nm(2.0))
    via_stack(draw, (ux0, ty0, ux1, ty1), ("TopVia1", "Via4", "Via3"), p)
    draw.wire(name, "capacitor top-plate strap", "routing", "TopMetal1", ty1 - ty0, 0, **facts)
    for layer in ("Metal5", "Metal4"):
        draw.wire(name, f"capacitor top-plate island, {layer}", "routing", layer,
                  min(ux1 - ux0, ty1 - ty0), 0, **facts)
    draw.wire(name, "capacitor top-plate strip", "routing", "Metal3", nm(4.0), 0, **facts)
    for via in ("TopVia1", "Via4", "Via3"):
        draw.conductor(name, f"capacitor top-plate exit, {via}", "routing", via, "via",
                       via_count=via_count(ux0, ty0, ux1, ty1, via, p), **facts)
    return result


def route(layout, top, devices, groups, cell_name, units):
    """Draw the wiring over `devices`, named by `groups` (name -> unit cells).

    A netlist device is one column of unit cells: every row of the placement
    holds one unit of each device, so a row's straps carry the same share of
    every device; a column's two TopMetal1 fingers join the rows.
    """
    p = {k: nm(v) for k, v in PARAMS_UM.items()}
    draw = Drawing(layout, top)
    n_dev = len(groups)
    for name, column in groups.items():
        if len(column) != units:
            raise SystemExit(f"route.py: {name} has {len(column)} unit cells, expected --units {units}")
    name_of = {k: name for name, ks in groups.items() for k in ks}
    by_row = {}
    for ks in groups.values():
        for k in ks:
            by_row.setdefault(devices[k]["bbox"].bottom, []).append(k)
    rows = [sorted(ks, key=lambda k: devices[k]["bbox"].left) for _, ks in sorted(by_row.items())]
    if len(rows) != units or any(len(row) != n_dev for row in rows):
        raise SystemExit(f"route.py: expected {units} unit rows of {n_dev} cells, found rows of "
                         f"{[len(r) for r in rows]}")
    n_units = n_dev * units
    boxes = [devices[k]["bbox"] for ks in groups.values() for k in ks]
    left, right, bottom = min(b.left for b in boxes), max(b.right for b in boxes), min(b.bottom for b in boxes)
    # For a single column, keep the posts inside the device footprint.
    first_box = devices[rows[0][0]]["bbox"]
    post_width = first_box.width()
    if n_dev > 1:
        pitch_x = devices[rows[0][1]]["bbox"].left - first_box.left
        post_width = pitch_x - p["post_gap"]
    else:
        pitch_x = first_box.width() + nm(2.0)  # `klt gen bjt_array` leaves 2 um between cells
    post_half = grid_midpoint(0, post_width)
    via1, via2, enc, pitch = LAYERS["Via1"][2], LAYERS["Via2"][2], p["via_enclosure"], p["via_pitch"]
    inset = {via1: enc + via1 // 2, via2: enc + via2 // 2}

    t = devices[rows[0][0]]["terms"]
    y0 = first_box.bottom
    b_bot, b_top = t["B"]["rect"].bottom - y0, t["B"]["rect"].top - y0
    e_bot, e_top = t["E"]["rect"].bottom - y0, t["E"]["rect"].top - y0
    c_bot = t["C"]["rect"].bottom - y0
    # One row stands alone: the generator's 2 um gap stands in for the row pitch.
    row_pitch = devices[rows[1][0]]["bbox"].bottom - y0 if len(rows) > 1 else first_box.height() + nm(2.0)
    base_bot = b_bot - p["base_depth"]
    gnd_bot = e_bot - p["pad_cover"]
    budget = row_pitch + base_bot - (e_top + p["pad_cover"]) - 2 * p["gap"]
    if budget < e_top - e_bot:
        raise SystemExit("route.py: the row pitch leaves no corridor between the rows")
    coll_h = grid_midpoint(0, budget + e_top - e_bot + p["pad_cover"])
    gnd_top = e_top + p["pad_cover"] + budget - coll_h
    coll_bot = gnd_top + p["gap"]
    coll_top = coll_bot + coll_h
    levels = {"base_strap_bottom": base_bot, "base_strap_metal2_top": gnd_bot - p["gap"],
              "emitter_strap": [gnd_bot, gnd_top], "collector_strap": [coll_bot, coll_top],
              "base_bar": [b_bot, b_top], "emitter_pad": [e_bot, e_top], "collector_bar_bottom": c_bot}

    farm_sizes = {}
    for r, row in enumerate(rows):
        for c, k in enumerate(row):
            first, d = r == 0 and c == 0, devices[k]
            yc = d["bbox"].bottom
            c_rect, b_rect = d["terms"]["C"]["rect"], d["terms"]["B"]["rect"]
            x0, x1 = centre(c_rect)[0] - post_half, centre(c_rect)[0] + post_half
            draw.box("Metal1", x0, yc + c_bot, x1, yc + coll_top)
            draw.wire("COLL", "collector post", "routing", "Metal1", x1 - x0, 1, n_units, record=first)
            xb = centre(b_rect)[0]
            for net, segment, x_range, y_range in (
                    ("COLL", "collector post via farm", (x0, x1), (yc + coll_bot, yc + coll_top)),
                    ("VB", "base via farm", (xb - p["base_farm_half_width"], xb + p["base_farm_half_width"]),
                     (yc + base_bot, yc + b_bot))):
                centers = grid(x_range[0] + inset[via1], y_range[0] + inset[via1],
                               x_range[1] - inset[via1], y_range[1] - inset[via1], pitch)
                if farm_sizes.setdefault(segment, len(centers)) != len(centers):
                    raise SystemExit(f"route.py: the {segment} differs between devices")
                draw.farm(net, segment, "routing", "Via1", centers, 1, n_units, record=first)
            draw.text("instance name", name_of[k], d["bbox"].left + nm(0.1), d["bbox"].bottom + nm(0.1))
            if first:
                device_conductors(draw, d, n_units)

    strap_west = centre(devices[rows[0][0]]["terms"]["C"]["rect"])[0] - post_half
    strap_east = centre(devices[rows[0][-1]]["terms"]["C"]["rect"])[0] + post_half
    vb_x0 = left - p["trunk_offset"] - p["base_trunk_width"]
    south = bottom - p["south_margin"]
    pad_h = p["pad_height"]
    gnd_end = right + p["ref_strap_overhang"]  # the XQref emitter strap runs this far east
    vb_x = (vb_x0, left - p["trunk_offset"])
    y1 = devices[rows[-1][0]]["bbox"].bottom
    north = y1 + coll_top
    for r, row in enumerate(rows):
        first, y = r == 0, devices[row[0]]["bbox"].bottom
        draw.box("Metal1", vb_x0, y + base_bot, strap_east, y + b_top)
        draw.box("Metal2", vb_x0, y + base_bot, strap_east, y + gnd_bot - p["gap"])
        draw.box("Metal2", strap_west, y + gnd_bot, strap_east, y + gnd_top)
        draw.box("Metal2", strap_west, y + coll_bot, strap_east, y + coll_top)
        draw.wire("VB", "base strap, Metal1", "routing", "Metal1", b_top - base_bot, n_dev, len(rows), record=first)
        draw.wire("VB", "base strap, Metal2", "routing", "Metal2", (gnd_bot - p["gap"]) - base_bot,
                  n_dev, len(rows), record=first)
        # A strap is tapped under every column, so a segment carries one unit's current.
        draw.wire("GND", "emitter strap", "routing", "Metal2", gnd_top - gnd_bot, 1, len(rows), record=first)
        draw.wire("COLL", "collector strap", "routing", "Metal2", coll_top - coll_bot, 1, len(rows), record=first)
        for net, segment, x_range, y_range in (
                ("VB", "base strap-to-trunk via farm", vb_x, (y + base_bot, y + gnd_bot - p["gap"])),):
            x0f, x1f = x_range[0] + inset[via2], x_range[1] - inset[via2]
            y0f, y1f = y_range[0] + inset[via2], y_range[1] - inset[via2]
            if x1f < x0f or y1f < y0f:
                raise SystemExit(f"route.py: no room for the {net} {segment}")
            centers = grid(x0f, y0f, x1f, y1f, pitch)
            if farm_sizes.setdefault(segment, len(centers)) != len(centers):
                raise SystemExit(f"route.py: the {segment} differs between rows")
            draw.farm(net, segment, "routing", "Via2", centers, n_dev, len(rows), record=first)

    draw.box("Metal3", vb_x[0], south, vb_x[1], y1 + gnd_bot - p["gap"])
    draw.wire("VB", "base trunk and pad", "routing", "Metal3", vb_x[1] - vb_x[0], n_units)

    # ---- collector and ground distribution (issue #385): per column, one TopMetal1 finger of each
    # net over every row, tapped to the strap in every row; a stitched TopMetal1 + TopMetal2 bus per
    # net, north (COLL, pin east) and south (GND, pin west). Opposite pin ends even out the paths.
    fw, fg = p["finger_width"], p["finger_half_gap"]
    centres = [centre(devices[k]["terms"]["C"]["rect"])[0] for k in rows[0]]
    fingers = {"GND": [(cx - fg - fw, cx - fg) for cx in centres],
               "COLL": [(cx + fg, cx + fg + fw) for cx in centres]}
    bus_y = {"COLL": (north + p["coll_bus_gap"], north + p["coll_bus_gap"] + p["bus_width"]),
             "GND": (p["gnd_bus_top"] - p["bus_width"], p["gnd_bus_top"])}
    pin_x = {"COLL": (right + p["coll_pin_offset"], right + p["coll_pin_offset"] + p["pin_length"]),
             "GND": (p["gnd_pin_x"], p["gnd_pin_x"] + p["pin_length"])}
    names = {"COLL": "collector", "GND": "ground"}
    taps = {"COLL": (coll_bot, coll_top), "GND": (gnd_bot, gnd_top)}
    for r, row in enumerate(rows):
        y = devices[row[0]]["bbox"].bottom
        for net, (lo, hi) in taps.items():
            for c, (fx0, fx1) in enumerate(fingers[net]):
                tap_stack(draw, net, f"{names[net]} strap-to-finger tap", (fx0, y + lo, fx1, y + hi), p,
                          1, n_units, record=r == 0 and c == 0)
    # Finger ends: COLL runs from the south row's strap up onto its bus, GND from its bus up to the
    # north row's strap.
    finger_y = {"COLL": (y0 + coll_bot, bus_y["COLL"][1]), "GND": (bus_y["GND"][0], y1 + gnd_top)}
    # TopMetal2 and TopMetal1 extents of each bus. COLL's runs on to Cblock: RF only past the pin.
    bus_x = {"COLL": (fingers["GND"][0][0], p["cblock_x_west"] - nm(1.0)),
             "GND": (pin_x["GND"][0], fingers["GND"][-1][1])}
    tm1_x = {"COLL": (bus_x["COLL"][0], p["cblock_x_west"] + nm(2.0)), "GND": bus_x["GND"]}
    for net, name in names.items():
        by0, by1 = bus_y[net]
        bias = {"plus_bias": True} if net == "GND" else {}
        for fx0, fx1 in fingers[net]:
            draw.box("TopMetal1", fx0, finger_y[net][0], fx1, finger_y[net][1])
            stitches = top_farm(draw, fx0, by0, fx1, by1, p)
        draw.wire(net, f"{name} column finger", "routing", "TopMetal1", fw, units, n_dev)
        draw.conductor(net, f"{name} finger-to-bus stitch", "routing", "TopVia2", "via", devices=units,
                       count=n_dev, via_count=stitches)
        px0, px1 = pin_x[net]
        half = p["pin_stitch_length"] // 2
        sx0 = max(bus_x[net][0], (px0 + px1) // 2 - half)
        if net == "COLL":  # keep clear of the last finger's own stitches
            sx0 = max(sx0, fingers[net][-1][1] + nm(1.5))
        pin_stitches = top_farm(draw, sx0, by0, sx0 + p["pin_stitch_length"], by1, p)
        draw.conductor(net, f"{name} pin stitch", "routing", "TopVia2", "via", devices=n_units,
                       via_count=pin_stitches, current_share=TM_SHARE["TopMetal1"], **bias)
        for layer, (x0b, x1b) in (("TopMetal1", tm1_x[net]), ("TopMetal2", bus_x[net])):
            draw.box(layer, x0b, by0, x1b, by1)
            draw.wire(net, f"{name} bus, {layer}", "routing", layer, by1 - by0, n_units,
                      current_share=TM_SHARE[layer], **bias)
        draw.wire(net, f"{name} pin, TopMetal2 alone", "routing", "TopMetal2", by1 - by0, n_units, **bias)
    for layer in ("TopMetal1", "TopMetal2"):
        draw.wire("COLL", f"collector feed to Cblock, {layer}", "routing", layer,
                  bus_y["COLL"][1] - bus_y["COLL"][0], 0, carries="none")

    # ---- bias branch (issue #344): XQref, Nx unit cells with C and B joined (VREF), Rb (VB - VREF),
    # substrate tap. The XQref row sits south of the array, one row of the array's own wiring in
    # which collector and base are one net: collector post and base strap on Metal1 per cell, a
    # Metal2 collector band and base band along the whole row (both VREF), joined by one Metal2
    # jumper west of the first cell; the emitter band runs east on Metal2 into the
    # ground fingers, down to the south bus. VREF leaves on a Metal3 pad over the jumper.
    d1 = devices[rows[0][0]]
    if d1["trans"].rot != 0 or d1["trans"].is_mirror():
        raise SystemExit("route.py: the placed HBTs are rotated; XQref is placed unrotated")
    template_x = centre(d1["terms"]["C"]["rect"])[0] - post_half  # the array post's west edge
    yr = p["ref_y"]
    hw, jw = p["base_farm_half_width"], p["jumper_width"]
    half1, half2, half3 = via1 // 2, via2 // 2, nm(0.25)
    ref, ref_origins = [], []
    for u in range(units):
        dx = p["ref_x"] + u * pitch_x - template_x
        dy = yr - d1["bbox"].bottom
        top.insert(db.CellInstArray(layout.cell(cell_name).cell_index(),
                                    db.Trans(db.Vector(d1["trans"].disp.x + dx, d1["trans"].disp.y + dy))))
        cx, xb = centre(d1["terms"]["C"]["rect"])[0] + dx, centre(d1["terms"]["B"]["rect"])[0] + dx
        rx0, rx1 = cx - post_half, cx + post_half
        jx0 = rx0 - p["gap"] - jw
        ref.append((rx0, rx1, jx0))
        ref_origins.append((d1["bbox"].left + dx, yr))
        draw.text("instance name", "XQref", d1["bbox"].left + dx + nm(0.1), yr + nm(0.1))
        draw.box("Metal1", rx0, yr + c_bot, rx1, yr + coll_top)
        draw.farm("VREF", "ref collector post via farm", "routing", "Via1",
                  grid(rx0 + inset[via1], yr + coll_bot + inset[via1], rx1 - inset[via1],
                       yr + coll_top - inset[via1], pitch), 1, record=False)
        draw.farm("VREF", "ref base via farm", "routing", "Via1",
                  grid(xb - hw + inset[via1], yr + base_bot + inset[via1], xb + hw - inset[via1],
                       yr + b_bot - inset[via1], pitch), 1, record=False)
        draw.box("Metal1", xb - hw, yr + base_bot, xb + hw, yr + b_top)
    rx0, _, jx0 = ref[0]
    rx1 = ref[-1][1]
    ref_right = d1["bbox"].right + (p["ref_x"] + (units - 1) * pitch_x - template_x)
    draw.box("Metal2", jx0, yr + base_bot, rx1, yr + gnd_bot - p["gap"])
    draw.box("Metal2", jx0, yr + coll_bot, rx1, yr + coll_top)
    draw.box("Metal2", jx0, yr + base_bot, jx0 + jw, yr + coll_top)
    draw.box("Metal2", rx0, yr + gnd_bot, gnd_end, yr + gnd_top)
    draw.wire("GND", "ref emitter strap", "routing", "Metal2", gnd_top - gnd_bot, units,
              carries="bias-emitter")
    # The strap drops into every ground finger clear of the VREF pad. Each tap is priced at the
    # whole reference current.
    under = [f for f in fingers["GND"] if f[0] > max(rx0, p["vref_pad_x"] + p["pad_width"] + nm(0.5))]
    for i, (fx0, fx1) in enumerate(under):
        tap_stack(draw, "GND", "ref emitter strap-to-finger tap", (fx0, yr + gnd_bot, fx1, yr + gnd_top),
                  p, units, len(under), record=i == 0, carries="bias-emitter")
    # VREF pad on Metal3 over the first jumper.
    vx0 = p["vref_pad_x"]
    vpad = (vx0, yr + nm(0.5), vx0 + p["pad_width"], yr + nm(0.5) + pad_h)
    draw.box("Metal3", *vpad)
    vref_centres = grid(max(jx0, vpad[0]) + inset[via2], max(yr + base_bot, vpad[1]) + inset[via2],
                        min(jx0 + jw, vpad[2]) - inset[via2], min(yr + coll_top, vpad[3]) - inset[via2], pitch)
    vref_vias = len(vref_centres)
    draw.farm("VREF", "ref strap-to-pad via farm", "routing", "Via2", vref_centres, 1, record=False)
    # The Iref path, VREF pad to the XQref collectors: each piece priced at the whole reference current.
    bias = {"carries": "bias-collector"}
    draw.wire("VREF", "ref pad", "routing", "Metal3", p["pad_height"], units, **bias)
    draw.conductor("VREF", "ref strap-to-pad via farm", "routing", "Via2", "via", devices=units,
                   via_count=vref_vias, **bias)
    draw.wire("VREF", "ref jumper", "routing", "Metal2", jw, units, **bias)
    draw.wire("VREF", "ref collector band", "routing", "Metal2", coll_top - coll_bot, units, **bias)
    draw.wire("VREF", "ref collector post", "routing", "Metal1", 2 * post_half, 1, units, **bias)
    draw.conductor("VREF", "ref collector post via farm", "routing", "Via1", "via", devices=1, count=units,
                   via_count=farm_sizes["collector post via farm"], **bias)
    draw.wire("VREF", "ref base band", "routing", "Metal2", (gnd_bot - p["gap"]) - base_bot, units,
              carries="base")
    draw.wire("VB", "Rb end stubs", "routing", "Metal2", 2 * half3, units, carries="base")
    draw.conductor("GND", "substrate tap via", "routing", "Via1", "via", via_count=1, carries="none")
    # Rb: rppd, body along x, 1 kohm at the typical sheet resistance; VB side west, VREF side east.
    body = rb_length_nm()
    ext = body - 500
    rtx, rty = p["rb_x"] - 280, p["rb_y"] - 250
    for layer, dt, x0, y0, x1, y1 in rb_shapes(body):
        draw.raw(layer, dt, *rotated((x0, y0, x1, y1), rtx, rty))
    west = (rtx - 780 - ext, rty + 250)   # top head: Metal1 pad centre, the VB end
    east = (rtx + 280, rty + 250)         # bottom head: the VREF end
    for (px, py), label in ((west, "Rb.1"), (east, "Rb.2")):
        draw.text("instance name", label, px, py)
    draw.box("Via1", west[0] - half1, west[1] - half1, west[0] + half1, west[1] + half1)
    draw.box("Metal2", west[0] - half3, west[1] - half3, west[0] + half3, west[1] + half3)
    draw.box("Via2", west[0] - half2, west[1] - half2, west[0] + half2, west[1] + half2)
    draw.box("Metal3", vb_x[1] - nm(0.5), west[1] - nm(0.5), west[0] + half3 + nm(0.25), west[1] + nm(0.5))
    draw.box("Metal3", vb_x[0], west[1] - nm(0.5), vb_x[1], south)
    draw.box("Via1", east[0] - half1, east[1] - half1, east[0] + half1, east[1] + half1)
    draw.box("Metal2", east[0] - half3, east[1] - half3, jx0 + nm(0.5), east[1] + half3)
    # Place the ptap on the XQref emitter strap (Metal2, GND). The collector post
    # can overhang the last HBT. Keep the entire tap east of both with routing clearance.
    tap_min_x = max(ref_right, rx1) + p["gap"] - min(box[2] for box in PTAP_CELL)
    tap_max_x = gnd_end - max(box[4] for box in PTAP_CELL)
    if tap_min_x > tap_max_x:
        raise SystemExit("route.py: no room for the substrate tap east of XQref on the GND strap")
    # Prefer the gap just east of the array. A narrow array can put that under the bias
    # row, leaving space for the tap farther east on the same strap.
    tx = grid_midpoint(ref_right, right + p["trunk_offset"]) - 390
    if not tap_min_x <= tx <= tap_max_x:
        tx = grid_midpoint(tap_min_x, tap_max_x)
    ty = yr + (gnd_bot + gnd_top) // 2 // GRID * GRID - 390
    for layer, dt, x0, y0, x1, y1 in PTAP_CELL:
        draw.raw(layer, dt, x0 + tx, y0 + ty, x1 + tx, y1 + ty)
    tc = (tx + 390, ty + 390)
    draw.text("instance name", "TAP.B", *tc)
    draw.box("Via1", tc[0] - half1, tc[1] - half1, tc[0] + half1, tc[1] + half1)

    pad_w = p["pad_width"]
    vcc_x = (pin_x["COLL"][0], pin_x["COLL"][0] + nm(6.0))
    rfout_x = vcc_x[1] + p["pad_clearance"]
    vcc_y = bus_y["COLL"][1] + p["pad_clearance"]
    pads = {
        "VB": (vb_x[0], south, vb_x[1], south + pad_h),
        "RFIN": (vb_x[0] - p["pad_clearance"] - pad_w, south, vb_x[0] - p["pad_clearance"], south + pad_h),
        "GND": (pin_x["GND"][0], bus_y["GND"][0], pin_x["GND"][1], bus_y["GND"][1]),
        "COLL": (pin_x["COLL"][0], bus_y["COLL"][0], pin_x["COLL"][1], bus_y["COLL"][1]),
        "RFOUT": (rfout_x, p["rfout_y"], rfout_x + pad_w, p["rfout_y"] + pad_h),
        "VCC": (vcc_x[0], vcc_y, vcc_x[1], vcc_y + pad_h),
        "VREF": vpad,
    }
    # ---- Cin (VB to RFIN) and Cblock (RFOUT to COLL): the bottom plate takes the pad net, the top
    # plate the internal net (CAP_PLATES). Cin sits west of the circuit, Cblock east of it.
    tile, vmim_count = mim_tile(layout, PARAMS_UM)
    cap_width = CAP_COLS * nm(PARAMS_UM["mim_side"]) + (CAP_COLS - 1) * nm(PARAMS_UM["mim_gap"])
    caps = {
        "Cin": draw_cap(draw, top, tile, PARAMS_UM, "Cin", p["cin_x_east"] - cap_width, +1,
                        (pads["RFIN"][1], pads["RFIN"][3]), pads["RFIN"][2] - nm(1.0),
                        p["cin_top_y"], vb_x[0] + nm(1.0)),
        "Cblock": draw_cap(draw, top, tile, PARAMS_UM, "Cblock", p["cblock_x_west"], -1,
                           (pads["RFOUT"][1], pads["RFOUT"][3]), pads["RFOUT"][0] + nm(1.0)),
    }
    for name, cap in caps.items():
        cap["vmim_per_tile"] = vmim_count * vmim_count
    for name, is_port in PORTS:
        x0p, y0p, x1p, y1p = pads[name]
        if name in ("RFIN", "RFOUT", "VCC"):  # VREF's pad is drawn with its via farm
            draw.box("Metal3", x0p, y0p, x1p, y1p)
        metal = "TopMetal2" if name in TOP_PORTS else "Metal3"
        if is_port:
            draw.box(f"{metal}.pin", x0p, y0p, x1p, y1p)
        if name not in ("VB", "GND", "COLL", "VREF"):  # these nets' conductors are recorded above
            draw.wire(name, "pad", "routing", "Metal3", min(x1p - x0p, y1p - y0p), 0)
        cx, cy = (x0p + x1p) // 2, (y0p + y1p) // 2
        draw.text(f"{metal}.text", name, cx, cy)

    # Every unit cell is the same unrotated PDK cell, so one terminal table, measured from a
    # cell's lower-left corner, applies to each origin listed under a device.
    ox, oy = d1["bbox"].left, d1["bbox"].bottom
    terminals = {t: {"layer": d["layer"], "rect_um": [um(d["rect"].left - ox), um(d["rect"].bottom - oy),
                                                     um(d["rect"].right - ox), um(d["rect"].top - oy)],
                     "probe_layer": ROLE[d["layer"]],
                     "probe_um": [um(centre(d["rect"])[0] - ox), um(centre(d["rect"])[1] - oy)]}
                 for t, d in d1["terms"].items()}
    origins = {name: [(devices[k]["bbox"].left, devices[k]["bbox"].bottom) for k in ks]
               for name, ks in groups.items()}
    origins["XQref"] = ref_origins
    routing = {
        "top": top.name,
        "units_per_device": units,
        "devices": {name: {"unit_cells": len(ks), "instance_origins_um": [[um(x), um(y)] for x, y in ks],
                           "terminals_from_origin_um": terminals}
                    for name, ks in sorted(origins.items(), key=lambda kv: (kv[0] == "XQref", int(kv[0][2:]) if kv[0] != "XQref" else 0))},
        "levels_um": {k: ([um(v) for v in vs] if isinstance(vs, list) else um(vs)) for k, vs in levels.items()},
        "params_um": dict(PARAMS_UM),
        "ports": [{"name": name, "pin": is_port, "layer": "TopMetal2" if name in TOP_PORTS else "Metal3", "rect_um": [um(v) for v in pads[name]],
                   "label_um": [um((pads[name][0] + pads[name][2]) // 2), um((pads[name][1] + pads[name][3]) // 2)]}
                  for name, is_port in PORTS],
        "conductors": draw.conductors,
        "capacitors": caps,
        "bbox_um": um_box(top.bbox()),
    }
    return routing


def label_points(layout, top):
    """Net label -> (metal, point) for every text on a port text layer."""
    out = []
    for metal in ("Metal3", "TopMetal2"):
        for s in top.shapes(layout.layer(*LAYERS[f"{metal}.text"])).each():
            if s.is_text():
                string, point = text_at(s)
                out.append((string, metal, point))
    return out


def check_pins(layout, top):
    """Each external port needs exactly one label on its metal (TopMetal2 for TOP_PORTS, else
    Metal3) and exactly one pin shape on that metal containing it; VB stays an internal label."""
    labels = {}
    for string, metal, point in label_points(layout, top):
        labels.setdefault(string, []).append((metal, point))
    expected = [name for name, is_port in PORTS if is_port]
    for name, _ in PORTS:
        if len(labels.get(name, [])) != 1:
            raise SystemExit(f"route.py: expected one {name} label, found {len(labels.get(name, []))}")
    total = 0
    for metal in ("Metal3", "TopMetal2"):
        pins = [s.polygon for s in top.shapes(layout.layer(*LAYERS[f"{metal}.pin"])).each() if not s.is_text()]
        total += len(pins)
        region = db.Region(top.begin_shapes_rec(layout.layer(*LAYERS[metal][:2])))
        for name in expected:
            if (name in TOP_PORTS) != (metal == "TopMetal2"):
                continue
            label_metal, point = labels[name][0]
            hits = [pin for pin in pins if pin.bbox().contains(point)]
            if label_metal != metal or len(hits) != 1:
                raise SystemExit(f"route.py: the {name} label lies on {len(hits)} pin shapes, expected 1")
            if not (db.Region(hits[0]) - region).is_empty():
                raise SystemExit(f"route.py: the {name} pin shape is not on {metal}")
    if total != len(expected):
        raise SystemExit(f"route.py: expected {len(expected)} pin shapes, found {total}")


def probes(layout, top):
    check_pins(layout, top)
    _cell, devices = placed_devices(layout, top)
    groups = name_instances(devices, instance_texts(layout, top))
    out = []
    for name, ks in sorted(groups.items(), key=lambda kv: (kv[0] == "XQref", int(kv[0][2:]) if kv[0] != "XQref" else 0)):
        nets = REF_NET_OF if name == "XQref" else NET_OF
        for unit, k in enumerate(ks, 1):  # south to north
            for term in TERMINALS:
                d = devices[k]["terms"][term]
                x, y = centre(d["rect"])
                out.append({"name": f"{name}#{unit}.{term}", "net": nets[term], "layer": ROLE[d["layer"]],
                            "x": um(x), "y": um(y)})
    # Rb's two Metal1 end pads and the substrate tap's Metal1 pad, named by texts on 63/0.
    nets = {"Rb.1": "VB", "Rb.2": "VREF", "TAP.B": "GND"}
    for string, point in sorted(instance_texts(layout, top), key=lambda t: t[0]):
        if not PROBE_TEXT.match(string):
            continue
        if "#" in string:  # a capacitor tile's plate: Cin.1#<k> ...
            net, plate = CAP_PLATES[string.split("#")[0]]
            out.append({"name": string, "net": net, "layer": ROLE[plate], "x": um(point.x), "y": um(point.y)})
        else:
            out.append({"name": string, "net": nets[string], "layer": ROLE["Metal1"],
                        "x": um(point.x), "y": um(point.y)})
    for string, metal, point in sorted(label_points(layout, top), key=lambda t: t[0]):
        out.append({"name": f"pin:{string}", "net": string, "layer": ROLE[metal],
                    "x": um(point.x), "y": um(point.y)})
    return out


def check_rules(layout, top):
    """The foundry BEOL rules the curated `sg13g2` deck does not transcribe
    and the routing relies on, as (R) rule id -> offending edge pairs.

    (R) is `SG13G2_os_layout_rules.pdf` Rev. 0.4, sections 5.16-5.20: wide-line
    spacing (M1.e/f, Mn.e/f), via spacing inside an array (V1.b1, V2.b1), and
    a via's enclosure by the metal below and above it (V*.c/c1, Mn.c/c1). The
    spacing rules run over each metal with the cells' own shapes included;
    the via rules run over the routing's vias only, and V*.b1 is applied in
    every direction, which is stricter than (R). The grid check covers the
    vertices of every routed metal, via and pin shape.
    """
    euclidian = db.Region.Euclidian

    def region(layer, direct=False):
        li = layout.layer(*LAYERS[layer][:2])
        return db.Region(top.shapes(li)) if direct else db.Region(top.begin_shapes_rec(li))

    def wide(r, w):
        return r.sized(-w // 2).sized(w // 2)

    def spacing(a, b, limit, run):
        # The foundry deck requires overlap strictly greater than run, with no upper bound.
        return a.separation_check(b, limit, min_projection=run + 1).count()

    metal = {n: region(n) for n in ("Metal1", "Metal2", "Metal3", "Metal4", "Metal5")}
    out = {"M1.e": spacing(metal["Metal1"], wide(metal["Metal1"], 300), 220, 1000),
           "M1.f": spacing(metal["Metal1"], wide(metal["Metal1"], 10000), 600, 10000)}
    for name, n in (("Metal2", "M2"), ("Metal3", "M3")):
        out[f"{n}.e"] = spacing(metal[name], wide(metal[name], 390), 240, 1000)
        out[f"{n}.f"] = spacing(metal[name], wide(metal[name], 10000), 600, 10000)
    for via, v, below, lower, upper, over in (("Via1", "V1", "Metal1", 10, "Metal2", "M2"),
                                              ("Via2", "V2", "Metal2", 5, "Metal3", "M3"),
                                              ("Via3", "V3", "Metal3", 5, "Metal4", "M4"),
                                              ("Via4", "V4", "Metal4", 5, "Metal5", "M5")):
        vias = region(via, True)
        out[f"{v}.b1"] = vias.space_check(290, euclidian).count()
        out[f"{v}.c"] = (vias.sized(lower) - metal[below]).count()
        out[f"{v}.c1"] = (vias.sized(50) - metal[below]).count()
        out[f"{over}.c"] = (vias.sized(5) - metal[upper]).count()
        out[f"{over}.c1"] = (vias.sized(50) - metal[upper]).count()
    # The thick levels: TopVia1 0.42 um (TV1.b/c/d), TopVia2 0.90 um (TV2.b/c/d), TopMetal1 and
    # TopMetal2 width and space (TM1.a/b, TM2.a/b) and the wide TopMetal2 space TM2.bR.
    tm1, tm2 = region("TopMetal1"), region("TopMetal2")
    for via, v, lower, below, above, space, enc_lo, enc_hi in (
            ("TopVia1", "TV1", region("Metal5"), "Metal5", tm1, 420, 100, 420),
            ("TopVia2", "TV2", tm1, "TopMetal1", tm2, 1060, 500, 500)):
        vias = region(via, True)
        out[f"{v}.b"] = vias.space_check(space, euclidian).count()
        out[f"{v}.c"] = (vias.sized(enc_lo) - lower).count()
        out[f"{v}.d"] = (vias.sized(enc_hi) - above).count()
    for n, r, width, space in (("TM1", tm1, 1640, 1640), ("TM2", tm2, 2000, 2000)):
        out[f"{n}.a"] = r.merged().width_check(width).count()
        out[f"{n}.b"] = r.merged().space_check(space).count()
    out["TM2.bR"] = spacing(tm2, wide(tm2, 5000), 5000, 50000)
    for name in (*metal, "Via1", "Via2", "Via3", "Via4", "TopVia1", "TopMetal1", "TopVia2", "TopMetal2",
                 "MIM", "Vmim", "Metal3.pin", "TopMetal2.pin"):
        shapes = region(name)
        shapes.merged_semantics = False  # Also check vertices hidden by overlapping shapes.
        out[f"{name}.offgrid"] = shapes.grid_check(GRID, GRID).count()
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(prog="route.py", description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--units", type=int, metavar="N",
                        help="unit cells per netlist device (its Nx); the placement is N unit rows "
                             "by one column per device")
    parser.add_argument("--routing", metavar="JSON", help="also write the routing record here")
    parser.add_argument("--probes", metavar="GDS", help="print the probes of a routed stream")
    parser.add_argument("--check-rules", metavar="GDS", help="evaluate the BEOL rules, exit 1 on a violation")
    parser.add_argument("input", nargs="?", help="the `klt gen bjt_array` placement")
    parser.add_argument("output", nargs="?", help="the routed stream to write")
    args = parser.parse_args(argv)
    if args.probes or args.check_rules:
        if args.input or args.output or args.units or args.routing:
            parser.error("--probes and --check-rules take one stream and nothing else")
        layout = db.Layout()
        layout.read(args.probes or args.check_rules)
        if args.probes:
            json.dump(probes(layout, single_top(layout)), sys.stdout, indent=2)
            sys.stdout.write("\n")
            return 0
        counts = check_rules(layout, single_top(layout))
        json.dump(counts, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        failed = {k: v for k, v in counts.items() if v}
        if failed:
            sys.stderr.write(f"route.py: --check-rules failed: {failed}\n")
            return 1
        return 0
    if not (args.input and args.output):
        parser.error("routing needs <placement.gds> <routed.gds> --units N")
    if args.units is None or args.units < 1:
        parser.error("--units N (N >= 1) is required: it is the devices' Nx")
    layout = db.Layout()
    layout.read(args.input)
    if abs(layout.dbu - DBU_UM) > 1e-12:
        raise SystemExit(f"route.py: dbu {layout.dbu} is not {DBU_UM} um")
    top = single_top(layout)
    _cell, devices = placed_devices(layout, top)
    groups = name_instances(devices, None)
    routing = route(layout, top, devices, groups, _cell, args.units)
    options = db.SaveLayoutOptions()
    options.format = "GDS2"
    options.gds2_write_timestamps = False
    layout.write(args.output, options)
    if args.routing:
        with open(args.routing, "w") as fh:
            json.dump(routing, fh, indent=2)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
