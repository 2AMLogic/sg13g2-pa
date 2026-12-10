#!/usr/bin/env python3
"""Route layout/pa's npn13G2 placement to the PA netlist's connectivity.

    route.py <placement.gds> <routed.gds> [--routing <routing.json>]
    route.py --probes <routed.gds>
    route.py --check-rules <routed.gds>

Draws, on top of a `klt gen bjt_array` placement, the wiring the netlist
`design/netlist/sg13g2-pa.spice` asks of the drawn HBTs -- collectors to COLL,
bases to VB, emitters to GND -- and the labelled pin shapes of the ports
RFIN, RFOUT, VCC and GND; and the bias branch (issue #344): a second HBT `XQref`
with collector and base joined (net VREF), the resistor `Rb` (VB to VREF), and a
substrate tap on GND. It draws no Cin, Cblock or Lchoke.

Needs the pinned wheel's klayout.db:

    uvx --from klayout-tools==<pin> python layout/pa/route.py <placement.gds> <out.gds>

`--probes` reads a routed stream back and prints the point-to-net probes the
connectivity check asks `klt extract` for: one at every drawn terminal of
every `XQ<n>` instance (named by the instance texts this script writes) and
one at every labelled net.

`--check-rules` evaluates the foundry BEOL rules the curated `sg13g2` deck
does not transcribe (drawing grid, wide-line spacing, via arrays, a via's
enclosure by both metals) and exits 1 on a violation. `generate.sh` runs
the checks on every stream it writes.
"""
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
}
ROLE = {"Metal1": "metal0", "Metal2": "metal1", "Metal3": "metal2"}
TERMINALS = ("C", "B", "E")
NET_OF = {"C": "COLL", "B": "VB", "E": "GND"}
CARRIES = {"COLL": "collector", "GND": "emitter", "VB": "base", "RFIN": "none", "RFOUT": "none", "VCC": "none"}
# COLL and VREF are pins so the off-chip Lchoke and Iref can attach (decision record 0007).
PORTS = (("RFIN", True), ("RFOUT", True), ("VCC", True), ("GND", True), ("COLL", True), ("VB", False),
         ("VREF", True))
INSTANCE_NAME = re.compile(r"^XQ([0-9]+|ref)$")
PROBE_TEXT = re.compile(r"^(Rb\.[12]|TAP\.B)$")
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
    "trunk_offset": 0.55,
    "trunk_width": 6.00,
    "trunk_sep": 0.50,
    "base_trunk_width": 4.50,
    "pad_height": 4.00,
    "pad_width": 4.50,
    "pad_clearance": 2.00,
    "south_margin": 3.00,
    "ref_x": 12.00,
    "ref_y": -20.00,
    "jumper_width": 1.36,
    "tap_x": 35.00,
    "rb_x": 7.00,
    "rb_y": -15.00,
    "vref_pad_x": 8.90,
}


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

    def wire(self, net, segment, origin, layer, width, devices, count=1, record=True):
        if record:
            self.conductor(net, segment, origin, layer, "wire", devices=devices, count=count,
                           width_um=um(width))

    def farm(self, net, segment, origin, layer, centers, devices, count=1, record=True):
        half = LAYERS[layer][2] // 2
        for cx, cy in centers:
            self.box(layer, cx - half, cy - half, cx + half, cy + half)
        if record:
            self.conductor(net, segment, origin, layer, "via", devices=devices, count=count,
                           via_count=len(centers))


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
    children = [layout.cell(ci) for ci in top.each_child_cell()]
    if len(children) != 1:
        raise SystemExit(f"route.py: expected one device cell under {top.name}, found "
                         f"{[c.name for c in children]}")
    cell = children[0]
    anchors = {}
    for li in layout.layer_indexes():
        for s in cell.shapes(li).each():
            if s.is_text() and s.text_string in TERMINALS:
                anchors[s.text_string] = text_at(s)[1]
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
    """Netlist name -> placed HBT.

    With `texts`, the `XQ<n>` texts of a routed stream, the names are read
    back from the stream. Without them, a bare placement, they are assigned
    row by row from the south-west, so they can be written.
    """
    order = sorted(range(len(devices)), key=lambda k: (devices[k]["bbox"].bottom, devices[k]["bbox"].left))
    if texts is None:
        rows = {}
        for k in order:
            rows.setdefault(devices[k]["bbox"].bottom, []).append(k)
        cols = {len(v) for v in rows.values()}
        if len(cols) != 1:
            raise SystemExit("route.py: the placement is not a full grid of equal rows")
        return {f"XQ{r * len(ks) + c + 1}": k
                for r, (_y, ks) in enumerate(sorted(rows.items())) for c, k in enumerate(ks)}
    names = {}
    for string, point in texts:
        if not INSTANCE_NAME.match(string):
            continue
        inside = [k for k in order if devices[k]["bbox"].contains(point)]
        if len(inside) != 1 or string in names:
            raise SystemExit(f"route.py: the instance text {string} names {len(inside)} devices")
        names[string] = inside[0]
    core = sorted((n for n in names if n != "XQref"), key=lambda s: int(s[2:]))
    if "XQref" in names:
        order = [k for k in order if k != names["XQref"]]
    if core != [f"XQ{n}" for n in range(1, len(order) + 1)]:
        raise SystemExit(f"route.py: the instance texts {sorted(names)} do not name "
                         f"XQ1..XQ{len(order)}")
    if len(set(names.values())) != len(names):
        raise SystemExit("route.py: multiple instance texts name the same device; each HBT needs one name")
    return names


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


def route(layout, top, devices, names, params_um, cell_name):
    p = {k: nm(v) for k, v in params_um.items()}
    draw = Drawing(layout, top)
    order = sorted(names, key=lambda s: int(s[2:]))
    by_row = {}
    for name in order:
        by_row.setdefault(devices[names[name]]["bbox"].bottom, []).append(names[name])
    rows = [sorted(ks, key=lambda k: devices[k]["bbox"].left) for _, ks in sorted(by_row.items())]
    if len(rows) != 2 or len(rows[0]) != len(rows[1]):
        raise SystemExit(f"route.py: expected two equal rows of HBTs, found rows of "
                         f"{[len(r) for r in rows]}")
    n_dev, per_row = len(devices), len(rows[0])
    boxes = [devices[k]["bbox"] for k in names.values()]
    left, right, bottom = min(b.left for b in boxes), max(b.right for b in boxes), min(b.bottom for b in boxes)
    # For a single column, keep the posts inside the device footprint.
    first_box = devices[rows[0][0]]["bbox"]
    post_width = first_box.width()
    if per_row > 1:
        pitch_x = devices[rows[0][1]]["bbox"].left - first_box.left
        post_width = pitch_x - p["post_gap"]
    post_half = grid_midpoint(0, post_width)
    via1, via2, enc, pitch = LAYERS["Via1"][2], LAYERS["Via2"][2], p["via_enclosure"], p["via_pitch"]
    inset = {via1: enc + via1 // 2, via2: enc + via2 // 2}

    t = devices[rows[0][0]]["terms"]
    y0 = devices[rows[0][0]]["bbox"].bottom
    b_bot, b_top = t["B"]["rect"].bottom - y0, t["B"]["rect"].top - y0
    e_bot, e_top = t["E"]["rect"].bottom - y0, t["E"]["rect"].top - y0
    c_bot = t["C"]["rect"].bottom - y0
    row_pitch = devices[rows[1][0]]["bbox"].bottom - y0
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
    for i, name in enumerate(order):
        first, d = i == 0, devices[names[name]]
        yc = d["bbox"].bottom
        c, b = d["terms"]["C"]["rect"], d["terms"]["B"]["rect"]
        x0, x1 = centre(c)[0] - post_half, centre(c)[0] + post_half
        draw.box("Metal1", x0, yc + c_bot, x1, yc + coll_top)
        draw.wire("COLL", "collector post", "routing", "Metal1", x1 - x0, 1, n_dev, record=first)
        xb = centre(b)[0]
        for net, segment, x_range, y_range in (
                ("COLL", "collector post via farm", (x0, x1), (yc + coll_bot, yc + coll_top)),
                ("VB", "base via farm", (xb - p["base_farm_half_width"], xb + p["base_farm_half_width"]),
                 (yc + base_bot, yc + b_bot))):
            centers = grid(x_range[0] + inset[via1], y_range[0] + inset[via1],
                           x_range[1] - inset[via1], y_range[1] - inset[via1], pitch)
            if farm_sizes.setdefault(segment, len(centers)) != len(centers):
                raise SystemExit(f"route.py: the {segment} differs between devices")
            draw.farm(net, segment, "routing", "Via1", centers, 1, n_dev, record=first)
        draw.text("instance name", name, d["bbox"].left + nm(0.1), d["bbox"].bottom + nm(0.1))
        if first:
            device_conductors(draw, d, n_dev)

    strap_west = centre(devices[rows[0][0]]["terms"]["C"]["rect"])[0] - post_half
    strap_east = centre(devices[rows[0][-1]]["terms"]["C"]["rect"])[0] + post_half
    vb_x0 = left - p["trunk_offset"] - p["base_trunk_width"]
    for row in rows:
        y = devices[row[0]]["bbox"].bottom
        draw.box("Metal1", vb_x0, y + base_bot, strap_east, y + b_top)
        draw.box("Metal2", vb_x0, y + base_bot, strap_east, y + gnd_bot - p["gap"])

    south = bottom - p["south_margin"]
    pad_h = p["pad_height"]
    gnd_x = (right + p["trunk_offset"], right + p["trunk_offset"] + p["trunk_width"])
    coll_x = (gnd_x[1] + p["trunk_sep"], gnd_x[1] + p["trunk_sep"] + p["trunk_width"])
    vb_x = (vb_x0, left - p["trunk_offset"])
    y1 = devices[rows[1][0]]["bbox"].bottom
    north = y1 + coll_top
    for r, row in enumerate(rows):
        first, y = r == 0, devices[row[0]]["bbox"].bottom
        draw.box("Metal2", strap_west, y + gnd_bot, gnd_x[1], y + gnd_top)
        draw.box("Metal2", strap_west, y + coll_bot, coll_x[1], y + coll_top)
        draw.wire("VB", "base strap, Metal1", "routing", "Metal1", b_top - base_bot, per_row, len(rows), record=first)
        draw.wire("VB", "base strap, Metal2", "routing", "Metal2", (gnd_bot - p["gap"]) - base_bot,
                  per_row, len(rows), record=first)
        draw.wire("GND", "emitter strap", "routing", "Metal2", gnd_top - gnd_bot, per_row, len(rows), record=first)
        draw.wire("COLL", "collector strap", "routing", "Metal2", coll_top - coll_bot, per_row, len(rows), record=first)
        for net, segment, x_range, y_range, devices_served in (
                ("VB", "base strap-to-trunk via farm", vb_x, (y + base_bot, y + gnd_bot - p["gap"]), per_row),
                ("GND", "emitter strap-to-trunk via farm", gnd_x, (y + gnd_bot, y + gnd_top), per_row),
                ("COLL", "collector strap-to-trunk via farm", coll_x, (y + coll_bot, y + coll_top), per_row)):
            x0f, x1f = x_range[0] + inset[via2], x_range[1] - inset[via2]
            y0f, y1f = y_range[0] + inset[via2], y_range[1] - inset[via2]
            if x1f < x0f or y1f < y0f:
                raise SystemExit(f"route.py: no room for the {net} {segment}")
            centers = grid(x0f, y0f, x1f, y1f, pitch)
            if farm_sizes.setdefault(segment, len(centers)) != len(centers):
                raise SystemExit(f"route.py: the {segment} differs between rows")
            draw.farm(net, segment, "routing", "Via2", centers, devices_served, len(rows), record=first)

    draw.box("Metal3", vb_x[0], south, vb_x[1], y1 + gnd_bot - p["gap"])
    draw.wire("VB", "base trunk and pad", "routing", "Metal3", vb_x[1] - vb_x[0], n_dev)
    draw.box("Metal3", gnd_x[0], south, gnd_x[1], y1 + gnd_top)
    draw.wire("GND", "ground trunk", "routing", "Metal3", gnd_x[1] - gnd_x[0], n_dev)
    draw.box("Metal3", coll_x[0], y0 + coll_bot, coll_x[1], north + pad_h)
    draw.wire("COLL", "collector trunk", "routing", "Metal3", coll_x[1] - coll_x[0], n_dev)


    # ---- bias branch (issue #344): XQref (C and B joined = VREF), Rb (VB - VREF), substrate tap.
    # XQref is a second placed npn13G2 wired like one row of the array: collector post and base
    # strap on Metal1, the two joined by a Metal2 jumper west of the cell, the emitter strap east
    # to the GND trunk (extended south). VREF leaves on a Metal3 pad over the jumper.
    d1 = devices[names["XQ1"]]
    dx = p["ref_x"] - (centre(d1["terms"]["C"]["rect"])[0] - post_half)
    dy = p["ref_y"] - d1["bbox"].bottom
    if d1["trans"].rot != 0 or d1["trans"].is_mirror():
        raise SystemExit("route.py: the placed HBTs are rotated; XQref is placed unrotated")
    ref_trans = db.Trans(db.Vector(d1["trans"].disp.x + dx, d1["trans"].disp.y + dy))
    top.insert(db.CellInstArray(layout.cell(cell_name).cell_index(), ref_trans))
    yr = p["ref_y"]
    cx, xb = centre(d1["terms"]["C"]["rect"])[0] + dx, centre(d1["terms"]["B"]["rect"])[0] + dx
    rx0, rx1 = cx - post_half, cx + post_half
    jw = p["jumper_width"]
    jx0 = rx0 - p["gap"] - jw
    draw.text("instance name", "XQref", d1["bbox"].left + dx + nm(0.1), yr + nm(0.1))
    draw.box("Metal1", rx0, yr + c_bot, rx1, yr + coll_top)
    hw = p["base_farm_half_width"]
    draw.farm("COLL", "ref", "routing", "Via1", grid(rx0 + inset[via1], yr + coll_bot + inset[via1],
              rx1 - inset[via1], yr + coll_top - inset[via1], pitch), 1, record=False)
    draw.farm("VB", "ref", "routing", "Via1", grid(xb - hw + inset[via1], yr + base_bot + inset[via1],
              xb + hw - inset[via1], yr + b_bot - inset[via1], pitch), 1, record=False)
    draw.box("Metal1", xb - hw, yr + base_bot, xb + hw, yr + b_top)
    draw.box("Metal2", jx0, yr + base_bot, rx1, yr + gnd_bot - p["gap"])
    draw.box("Metal2", jx0, yr + coll_bot, rx1, yr + coll_top)
    draw.box("Metal2", jx0, yr + base_bot, jx0 + jw, yr + coll_top)
    draw.box("Metal2", rx0, yr + gnd_bot, gnd_x[1], yr + gnd_top)
    draw.box("Metal3", gnd_x[0], yr + gnd_bot, gnd_x[1], south)
    x0f, x1f = gnd_x[0] + inset[via2], gnd_x[1] - inset[via2]
    draw.farm("GND", "ref", "routing", "Via2", grid(x0f, yr + gnd_bot + inset[via2], x1f,
              yr + gnd_top - inset[via2], pitch), 1, record=False)
    # VREF pad on Metal3 over the jumper.
    vx0 = p["vref_pad_x"]
    vpad = (vx0, yr + nm(0.5), vx0 + p["pad_width"], yr + nm(0.5) + pad_h)
    draw.box("Metal3", *vpad)
    draw.farm("VREF", "ref", "routing", "Via2", grid(max(jx0, vpad[0]) + inset[via2], max(yr + base_bot, vpad[1]) + inset[via2],
              min(jx0 + jw, vpad[2]) - inset[via2], min(yr + coll_top, vpad[3]) - inset[via2], pitch), 1, record=False)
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
    half1, half2, half3 = via1 // 2, via2 // 2, nm(0.25)
    draw.box("Via1", west[0] - half1, west[1] - half1, west[0] + half1, west[1] + half1)
    draw.box("Metal2", west[0] - half3, west[1] - half3, west[0] + half3, west[1] + half3)
    draw.box("Via2", west[0] - half2, west[1] - half2, west[0] + half2, west[1] + half2)
    draw.box("Metal3", vb_x[1] - nm(0.5), west[1] - nm(0.5), west[0] + half3 + nm(0.25), west[1] + nm(0.5))
    draw.box("Metal3", vb_x[0], west[1] - nm(0.5), vb_x[1], south)
    draw.box("Via1", east[0] - half1, east[1] - half1, east[0] + half1, east[1] + half1)
    draw.box("Metal2", east[0] - half3, east[1] - half3, jx0 + nm(0.5), east[1] + half3)
    # Substrate tap: the PDK ptap cell's geometry on the emitter strap's Metal2 (GND).
    tx, ty = p["tap_x"] - 390, yr + (gnd_bot + gnd_top) // 2 // GRID * GRID - 390
    for layer, dt, x0, y0, x1, y1 in PTAP_CELL:
        draw.raw(layer, dt, x0 + tx, y0 + ty, x1 + tx, y1 + ty)
    tc = (tx + 390, ty + 390)
    draw.text("instance name", "TAP.B", *tc)
    draw.box("Via1", tc[0] - half1, tc[1] - half1, tc[0] + half1, tc[1] + half1)

    pad_w = p["pad_width"]
    pads = {
        "VB": (vb_x[0], south, vb_x[1], south + pad_h),
        "RFIN": (vb_x[0] - p["pad_clearance"] - pad_w, south, vb_x[0] - p["pad_clearance"], south + pad_h),
        "GND": (gnd_x[0], south, gnd_x[1], south + pad_h),
        "COLL": (coll_x[0], north, coll_x[1], north + pad_h),
        "RFOUT": (coll_x[1] + p["pad_clearance"], north, coll_x[1] + p["pad_clearance"] + pad_w, north + pad_h),
        "VCC": (coll_x[0], north + pad_h + p["pad_clearance"], coll_x[1], north + 2 * pad_h + p["pad_clearance"]),
        "VREF": vpad,
    }
    for name, is_port in PORTS:
        x0p, y0p, x1p, y1p = pads[name]
        if name in ("RFIN", "RFOUT", "VCC"):  # VREF's pad is drawn with its via farm
            draw.box("Metal3", x0p, y0p, x1p, y1p)
        if is_port:
            draw.box("Metal3.pin", x0p, y0p, x1p, y1p)
        if name not in ("VB", "GND", "COLL", "VREF"):  # these nets' trunks run on to the label
            draw.wire(name, "pad", "routing", "Metal3", min(x1p - x0p, y1p - y0p), 0)
        cx, cy = (x0p + x1p) // 2, (y0p + y1p) // 2
        draw.text("Metal3.text", name, cx, cy)

    routing = {
        "top": top.name,
        "devices": {name: {"instance_origin_um": um_box(devices[names[name]]["bbox"])[:2],
                           "terminals": {t: {"layer": d["layer"], "rect_um": um_box(d["rect"]),
                                             "probe_layer": ROLE[d["layer"]],
                                             "probe_um": [um(v) for v in centre(d["rect"])]}
                                         for t, d in devices[names[name]]["terms"].items()}}
                    for name in order},
        "levels_um": {k: ([um(v) for v in vs] if isinstance(vs, list) else um(vs)) for k, vs in levels.items()},
        "params_um": dict(params_um),
        "ports": [{"name": name, "pin": is_port, "layer": "Metal3", "rect_um": [um(v) for v in pads[name]],
                   "label_um": [um((pads[name][0] + pads[name][2]) // 2), um((pads[name][1] + pads[name][3]) // 2)]}
                  for name, is_port in PORTS],
        "conductors": draw.conductors,
        "bbox_um": um_box(top.bbox()),
    }
    return routing


def check_pins(layout, top):
    """Each external port (RFIN, RFOUT, VCC, GND) needs exactly one pin shape
    (30/2) on Metal3 that contains its label; COLL and VB stay internal labels."""
    labels = {}
    for s in top.shapes(layout.layer(*LAYERS["Metal3.text"])).each():
        if s.is_text():
            labels.setdefault(s.text_string, []).append(text_at(s)[1])
    pins = [s.polygon for s in top.shapes(layout.layer(*LAYERS["Metal3.pin"])).each() if not s.is_text()]
    metal = db.Region(top.begin_shapes_rec(layout.layer(*LAYERS["Metal3"][:2])))
    expected = [name for name, is_port in PORTS if is_port]
    for name, _ in PORTS:
        if len(labels.get(name, [])) != 1:
            raise SystemExit(f"route.py: expected one {name} label, found {len(labels.get(name, []))}")
    for name in expected:
        point = labels[name][0]
        hits = [pin for pin in pins if pin.bbox().contains(point)]
        if len(hits) != 1:
            raise SystemExit(f"route.py: the {name} label lies on {len(hits)} pin shapes, expected 1")
        if not (db.Region(hits[0]) - metal).is_empty():
            raise SystemExit(f"route.py: the {name} pin shape is not on Metal3")
    if len(pins) != len(expected):
        raise SystemExit(f"route.py: expected {len(expected)} pin shapes, found {len(pins)}")


def probes(layout, top):
    check_pins(layout, top)
    _cell, devices = placed_devices(layout, top)
    names = name_instances(devices, instance_texts(layout, top))
    out = []
    for name in sorted(names, key=lambda s: (s == "XQref", int(s[2:]) if s != "XQref" else 0)):
        for term in TERMINALS:
            d = devices[names[name]]["terms"][term]
            x, y = centre(d["rect"])
            net = "VREF" if name == "XQref" and term in "CB" else NET_OF[term]
            out.append({"name": f"{name}.{term}", "net": net, "layer": ROLE[d["layer"]],
                        "x": um(x), "y": um(y)})
    # Rb's two Metal1 end pads and the substrate tap's Metal1 pad, named by texts on 63/0.
    nets = {"Rb.1": "VB", "Rb.2": "VREF", "TAP.B": "GND"}
    for string, point in sorted(instance_texts(layout, top), key=lambda t: t[0]):
        if PROBE_TEXT.match(string):
            out.append({"name": string, "net": nets[string], "layer": ROLE["Metal1"],
                        "x": um(point.x), "y": um(point.y)})
    labels = sorted((text_at(s) for s in top.shapes(layout.layer(*LAYERS["Metal3.text"])).each()
                     if s.is_text()), key=lambda t: t[0])
    for string, point in labels:
        out.append({"name": f"pin:{string}", "net": string, "layer": ROLE["Metal3"],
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

    metal = {n: region(n) for n in ("Metal1", "Metal2", "Metal3")}
    out = {"M1.e": spacing(metal["Metal1"], wide(metal["Metal1"], 300), 220, 1000),
           "M1.f": spacing(metal["Metal1"], wide(metal["Metal1"], 10000), 600, 10000)}
    for name, n in (("Metal2", "M2"), ("Metal3", "M3")):
        out[f"{n}.e"] = spacing(metal[name], wide(metal[name], 390), 240, 1000)
        out[f"{n}.f"] = spacing(metal[name], wide(metal[name], 10000), 600, 10000)
    for via, v, below, lower, upper, over in (("Via1", "V1", "Metal1", 10, "Metal2", "M2"),
                                              ("Via2", "V2", "Metal2", 5, "Metal3", "M3")):
        vias = region(via, True)
        out[f"{v}.b1"] = vias.space_check(290, euclidian).count()
        out[f"{v}.c"] = (vias.sized(lower) - metal[below]).count()
        out[f"{v}.c1"] = (vias.sized(50) - metal[below]).count()
        out[f"{over}.c"] = (vias.sized(5) - metal[upper]).count()
        out[f"{over}.c1"] = (vias.sized(50) - metal[upper]).count()
    for name in (*metal, "Via1", "Via2", "Metal3.pin"):
        shapes = region(name)
        shapes.merged_semantics = False  # Also check vertices hidden by overlapping shapes.
        out[f"{name}.offgrid"] = shapes.grid_check(GRID, GRID).count()
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--check-rules":
        layout = db.Layout()
        layout.read(argv[1])
        counts = check_rules(layout, single_top(layout))
        json.dump(counts, sys.stdout, indent=2, sort_keys=True)
        failed = {k: v for k, v in counts.items() if v}
        sys.stdout.write("\n")
        if failed:
            sys.stderr.write(f"route.py: --check-rules failed: {failed}\n")
            return 1
        return 0
    if len(argv) == 2 and argv[0] == "--probes":
        layout = db.Layout()
        layout.read(argv[1])
        json.dump(probes(layout, single_top(layout)), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if len(argv) not in (2, 4) or (len(argv) == 4 and argv[2] != "--routing"):
        sys.stderr.write(__doc__)
        return 2
    layout = db.Layout()
    layout.read(argv[0])
    if abs(layout.dbu - DBU_UM) > 1e-12:
        raise SystemExit(f"route.py: dbu {layout.dbu} is not {DBU_UM} um")
    top = single_top(layout)
    _cell, devices = placed_devices(layout, top)
    names = name_instances(devices, None)
    routing = route(layout, top, devices, names, PARAMS_UM, _cell)
    options = db.SaveLayoutOptions()
    options.format = "GDS2"
    options.gds2_write_timestamps = False
    layout.write(argv[1], options)
    if len(argv) == 4:
        with open(argv[3], "w") as fh:
            json.dump(routing, fh, indent=2)
            fh.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
