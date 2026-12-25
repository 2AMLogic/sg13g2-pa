"""Exercise routing checks on the committed stream and on defective geometry."""
import sys
from pathlib import Path

import pytest

db = pytest.importorskip("klayout.db")
PA = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PA))
import route  # noqa: E402


def routed_layout():
    layout = db.Layout()
    layout.read(str(PA / "sg13g2_pa.gds"))
    return layout, layout.top_cell()


UNITS = range(1, 11)


def test_two_names_on_one_device_cannot_supply_probes():
    layout, top = routed_layout()
    names = {s.text_string: s for s in top.shapes(layout.layer(63, 0)).each()}
    names["XQ14"].text_trans = names["XQ13"].text_trans
    with pytest.raises(SystemExit, match="same device"):
        route.probes(layout, top)


def test_a_device_short_of_a_unit_cell_cannot_supply_probes():
    layout, top = routed_layout()
    texts = [s for s in top.shapes(layout.layer(63, 0)).each() if s.is_text() and s.text_string == "XQ7"]
    assert len(texts) == 10
    texts[0].delete()
    with pytest.raises(SystemExit, match="unit cells each"):
        route.probes(layout, top)


def test_every_unit_cell_is_drawn_and_probed():
    """DR 0003's sizing: 14 x Nx=10 on the array and Nx=10 on the bias branch, 150 cells."""
    layout, top = routed_layout()
    cells = [i for i in top.each_inst() if i.cell.name == "npn13G2"]
    assert len(cells) == 150
    probes = route.probes(layout, top)
    names = {p["name"]: p for p in probes}
    assert len(probes) == len(names) == 150 * 3 + 2 + 1 + 2 * 2 * 12 + 7
    for n in range(1, 15):
        for u in UNITS:
            assert names[f"XQ{n}#{u}.C"]["net"] == "COLL"
            assert names[f"XQ{n}#{u}.B"]["net"] == "VB"
            assert names[f"XQ{n}#{u}.E"]["net"] == "GND"
    for u in UNITS:
        assert names[f"XQref#{u}.C"]["net"] == names[f"XQref#{u}.B"]["net"] == "VREF"
        assert names[f"XQref#{u}.E"]["net"] == "GND"
    # Each device is one column: its units share a collector x, south to north.
    xs = {n: {names[f"XQ{n}#{u}.C"]["x"] for u in UNITS} for n in range(1, 15)}
    assert all(len(x) == 1 for x in xs.values()) and len({x.pop() for x in xs.values()}) == 14
    ys = [names[f"XQ1#{u}.C"]["y"] for u in UNITS]
    assert ys == sorted(ys) and len(set(ys)) == 10


def write_core_placement(path, columns):
    """Keep the western columns of the committed HBT array, before routing."""
    layout, top = routed_layout()
    core = [i for i in top.each_inst() if i.cell.name == "npn13G2" and i.bbox().bottom >= 0]
    xs = sorted({i.bbox().left for i in core})[:columns]
    bare = layout.create_cell("bare")
    for inst in core:
        if inst.bbox().left in xs:
            bare.insert(inst.cell_inst)
    bare.write(str(path))


def test_routing_refuses_a_column_with_the_wrong_unit_count(tmp_path):
    placement = tmp_path / "placement.gds"
    write_core_placement(placement, 14)
    output = tmp_path / "routed.gds"
    routing = tmp_path / "routing.json"
    with pytest.raises(SystemExit, match=r"XQ1 has 10 unit cells, expected --units 1"):
        route.main([str(placement), str(output), "--units", "1", "--routing", str(routing)])
    assert not output.exists()
    assert not routing.exists()


def test_eleven_columns_keep_the_substrate_tap_on_ground_and_clear_of_vref(tmp_path):
    placement, output = tmp_path / "placement.gds", tmp_path / "routed.gds"
    write_core_placement(placement, 11)
    assert route.main([str(placement), str(output), "--units", "10"]) == 0

    layout = db.Layout()
    layout.read(str(output))
    top = layout.top_cell()
    probes = {p["name"]: p for p in route.probes(layout, top)}
    top.flatten(True)
    extractor = db.LayoutToNetlist(db.RecursiveShapeIterator(layout, top, []))
    stack = ("Metal1", "Via1", "Metal2", "Via2", "Metal3", "Via3", "Metal4", "Via4", "Metal5",
             "TopVia1", "TopMetal1", "TopVia2", "TopMetal2")
    layers = {}
    for name in stack:
        region = extractor.make_layer(layout.layer(*route.LAYERS[name][:2]), name)
        extractor.connect(region)
        layers[name] = region
    for lower, via, upper in zip(stack[::2], stack[1::2], stack[2::2]):
        extractor.connect(layers[lower], layers[via])
        extractor.connect(layers[via], layers[upper])
    extractor.extract_netlist()

    def cluster(probe_name, metal):
        probe = probes[probe_name]
        point = db.DPoint(probe["x"], probe["y"])
        net = extractor.probe_net(layers[metal], point)
        assert net is not None, probe_name
        return net.cluster_id

    tap = cluster("TAP.B", "Metal1")
    assert tap == cluster("pin:GND", "TopMetal2")
    assert tap != cluster("pin:VREF", "Metal3")


@pytest.mark.parametrize("columns", [9, 10])
def test_too_short_an_emitter_strap_is_refused_before_writing(tmp_path, columns):
    placement = tmp_path / "placement.gds"
    write_core_placement(placement, columns)
    output, routing = tmp_path / "routed.gds", tmp_path / "routing.json"
    output.write_bytes(b"previous stream")
    routing.write_bytes(b"previous routing")
    with pytest.raises(SystemExit, match="no room for the substrate tap"):
        route.main([str(placement), str(output), "--units", "10", "--routing", str(routing)])
    assert output.read_bytes() == b"previous stream"
    assert routing.read_bytes() == b"previous routing"


def test_capacitor_plates_follow_the_card_order():
    """`XCblock COLL RFOUT`: node 1 is mim_top, so COLL is the top plate (decision record 0008)."""
    assert route.CAP_PLATES["Cblock.1"] == ("COLL", "TopMetal1")
    assert route.CAP_PLATES["Cblock.2"] == ("RFOUT", "Metal5")
    assert route.CAP_PLATES["Cin.1"] == ("VB", "TopMetal1")
    assert route.CAP_PLATES["Cin.2"] == ("RFIN", "Metal5")
    layout, top = routed_layout()
    top_plate = {p["layer"] for p in route.probes(layout, top) if p["name"].startswith("Cblock.1#")}
    assert top_plate == {route.ROLE["TopMetal1"]}


def test_committed_stream_passes_every_beol_rule():
    layout, top = routed_layout()
    assert {k: v for k, v in route.check_rules(layout, top).items() if v} == {}


@pytest.mark.parametrize("layer", ["Metal1", "Via1", "Metal2", "Via2", "Metal3", "Metal3.pin",
                                   "TopVia2", "TopMetal2", "TopMetal2.pin"])
def test_manufacturing_grid(layer):
    layout, top = routed_layout()
    shapes = top.shapes(layout.layer(*route.LAYERS[layer][:2]))
    rule = f"{layer}.offgrid"
    assert route.check_rules(layout, top)[rule] == 0
    shapes.insert(db.Box(100001, 0, 101000, 1000))
    assert route.check_rules(layout, top)[rule] > 0


@pytest.mark.parametrize("metal,gap", [("Metal1", 200), ("Metal2", 230), ("Metal3", 230)])
@pytest.mark.parametrize("overlap_e,overlap_f,expected", [(1000, 10000, 0), (6000, 13000, 1)])
def test_wide_spacing_checks_require_a_long_parallel_run(metal, gap, overlap_e, overlap_f, expected):
    layout = db.Layout()
    top = layout.create_cell("wide_spacing")
    shapes = top.shapes(layout.layer(*route.LAYERS[metal]))
    # The wide wires extend past each end of the narrow wire. Only their
    # parallel overlap contributes to the projection length.
    shapes.insert(db.Box(0, 0, 2000, 8000))
    shapes.insert(db.Box(20000, 0, 32000, 15000))
    prefix = "M" + metal[-1]
    shapes.insert(db.Box(2000 + gap, 1000, 2250 + gap, 1000 + overlap_e))
    shapes.insert(db.Box(32500, 1000, 34500, 1000 + overlap_f))
    counts = route.check_rules(layout, top)
    assert counts[f"{prefix}.e"] == expected
    assert counts[f"{prefix}.f"] == expected


def test_committed_stream_passes_the_pin_check():
    layout, top = routed_layout()
    route.check_pins(layout, top)


@pytest.mark.parametrize("port", ["RFIN", "RFOUT", "VCC", "GND", "COLL", "VREF"])
def test_removed_or_displaced_pin_fails(port):
    layout, top = routed_layout()
    metal = "TopMetal2" if port in route.TOP_PORTS else "Metal3"
    pin_layer = layout.layer(*route.LAYERS[f"{metal}.pin"])
    label = next(s for s in top.shapes(layout.layer(*route.LAYERS[f"{metal}.text"])).each()
                 if s.is_text() and s.text_string == port)
    point = route.text_at(label)[1]
    pin = next(s for s in top.shapes(pin_layer).each() if s.bbox().contains(point))
    pin.delete()
    with pytest.raises(SystemExit, match=f"{port} label lies on 0 pin"):
        route.probes(layout, top)
    # A pin moved off its metal no longer sits on the conductor.
    top.shapes(pin_layer).insert(db.Box(point.x + 500000, point.y, point.x + 501000, point.y + 1000))
    with pytest.raises(SystemExit, match="pin shapes|label lies"):
        route.check_pins(layout, top)


def conductors():
    import json
    return json.load(open(PA / "provenance.json"))


def test_array_buses_are_stacked_top_metals_sharing_the_current():
    rows = [c for c in conductors()["routing"]["conductors"] if c["segment"].startswith(("collector bus", "ground bus"))]
    assert sorted((c["net"], c["layer"], c["width_um"]) for c in rows) == [
        ("COLL", "TopMetal1", 29.0), ("COLL", "TopMetal2", 29.0),
        ("GND", "TopMetal1", 29.0), ("GND", "TopMetal2", 29.0)]
    assert all(c["devices_served"] == 140 and c["current_share"] == route.TM_SHARE[c["layer"]] for c in rows)
    assert sum(route.TM_SHARE.values()) == pytest.approx(1.0)


def test_no_array_trunk_is_left_on_the_thin_metals():
    wide = [c for c in conductors()["routing"]["conductors"]
            if c["devices_served"] == 140 and c["net"] != "VB"]
    assert wide and {c["layer"] for c in wide} <= {"TopMetal1", "TopMetal2", "TopVia2"}


def test_straps_are_tapped_under_every_column():
    prov = conductors()
    units, per_row = prov["params"]["units_per_device"], prov["netlist_devices"]
    assert (units, per_row, prov["devices_placed"], prov["bias_unit_cells_placed"]) == (10, 14, 140, 10)
    by_name = {c["segment"]: c for c in prov["routing"]["conductors"]}
    for strap, finger, tap in (("collector strap", "collector column finger", "collector strap-to-finger tap, TopVia1"),
                               ("emitter strap", "ground column finger", "ground strap-to-finger tap, TopVia1")):
        assert (by_name[strap]["devices_served"], by_name[strap]["count"]) == (1, units)
        assert (by_name[finger]["devices_served"], by_name[finger]["count"]) == (units, per_row)
        assert (by_name[tap]["devices_served"], by_name[tap]["count"]) == (1, units * per_row)
    layout, top = routed_layout()
    tops = db.Region(top.begin_shapes_rec(layout.layer(*route.LAYERS["TopVia1"][:2])))
    for inst in top.each_inst():
        box = inst.bbox()
        if inst.cell.name == "npn13G2" and box.bottom >= 0:
            # One TopVia1 farm for each net over every array cell.
            clusters = (tops & db.Region(box)).sized(1000).merged()
            assert clusters.count() == 2


@pytest.mark.parametrize("layer,rule", [("TopVia1", "TV1.c"), ("TopVia2", "TV2.d"),
                                        ("TopMetal1", "TM1.b"), ("TopMetal2", "TM2.b")])
def test_thick_level_rules_flag_a_defect(layer, rule):
    layout, top = routed_layout()
    assert route.check_rules(layout, top)[rule] == 0
    shapes = top.shapes(layout.layer(*route.LAYERS[layer][:2]))
    size = route.LAYERS[layer][2] if "Via" in layer else 3000
    shapes.insert(db.Box(900000, 0, 900000 + size, size))
    if "Via" not in layer:
        shapes.insert(db.Box(900000 + size + 1000, 0, 900000 + 2 * size + 1000, size))
    assert route.check_rules(layout, top)[rule] > 0


def test_rb_body_length_hits_one_kilohm_at_typical_sheet_resistance():
    body = route.rb_length_nm()
    weff = route.RB_W + 0.006
    ohms = route.RB_RSH * (body / 1000) / weff + 2 * route.RB_RZ_SPEC / route.RB_W
    assert body % route.GRID == 0
    assert abs(ohms - route.RB_OHMS) < 1.0


def test_rb_stretch_keeps_the_pdk_cell_at_its_own_length():
    assert sorted(route.rb_shapes(500)) == sorted(route.RPPD_CELL)
    longer = route.rb_shapes(1675)
    body = [s for s in longer if s[:2] == (28, 0)]
    assert body == [(28, 0, -200, 0, 700, 1675)]


def test_bias_branch_is_named_and_probed():
    layout, top = routed_layout()
    probes = {p["name"]: p for p in route.probes(layout, top)}
    assert {f"XQref#{u}.{t}" for u in UNITS for t in "CBE"} | {"Rb.1", "Rb.2", "TAP.B", "pin:VREF"} <= set(probes)
    assert (probes["Rb.1"]["net"], probes["Rb.2"]["net"], probes["TAP.B"]["net"]) == ("VB", "VREF", "GND")
    assert probes["Rb.1"]["x"] < probes["Rb.2"]["x"] < probes["XQref#1.C"]["x"] < probes["TAP.B"]["x"]


def test_capacitor_tiles_respect_the_mim_limits_and_hit_100_pf():
    """Nominal figures from the cmim compact model's parameters, not an extraction."""
    layout, top = routed_layout()
    tile = layout.cell(route.CAP_TILE_CELL)
    mim = db.Region(tile.shapes(layout.layer(*route.LAYERS["MIM"])))
    assert mim.count() == 1 and mim.area() / 1e6 <= 5625.0  # MIM.g
    side = route.PARAMS_UM["mim_side"]
    per_cap_pf = route.CAP_COLS * route.CAP_ROWS * route.nominal_cap_ff(side) / 1000
    assert abs(per_cap_pf - 100.0) < 0.1
    total = db.Region(top.begin_shapes_rec(layout.layer(*route.LAYERS["MIM"]))).area() / 1e6
    assert total == 2 * route.CAP_COLS * route.CAP_ROWS * (side ** 2) and total < 174800.0  # MIM.gR


def test_mim_spacing_and_plate_geometry():
    layout, top = routed_layout()
    mim = db.Region(top.begin_shapes_rec(layout.layer(*route.LAYERS["MIM"])))
    assert mim.space_check(600).count() == 0  # MIM.b
    assert mim.count() == 2 * route.CAP_COLS * route.CAP_ROWS
    m5 = db.Region(top.begin_shapes_rec(layout.layer(*route.LAYERS["Metal5"])))
    assert (mim.sized(600) - m5).is_empty()  # MIM.c: Metal5 encloses every MIM by 0.60 um
    tm1 = db.Region(top.begin_shapes_rec(layout.layer(*route.LAYERS["TopMetal1"])))
    assert tm1.space_check(1640).count() == 0 and tm1.width_check(1640).count() == 0  # TM1.a/b
