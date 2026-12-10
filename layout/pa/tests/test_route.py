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


def test_two_names_on_one_device_cannot_supply_probes():
    layout, top = routed_layout()
    names = {s.text_string: s for s in top.shapes(layout.layer(63, 0)).each()}
    names["XQ14"].text_trans = names["XQ13"].text_trans
    with pytest.raises(SystemExit, match="same device"):
        route.probes(layout, top)


@pytest.mark.parametrize("layer", ["Metal1", "Via1", "Metal2", "Via2", "Metal3", "Metal3.pin"])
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
    pin_layer = layout.layer(*route.LAYERS["Metal3.pin"])
    label = next(s for s in top.shapes(layout.layer(*route.LAYERS["Metal3.text"])).each()
                 if s.is_text() and s.text_string == port)
    point = route.text_at(label)[1]
    pin = next(s for s in top.shapes(pin_layer).each() if s.bbox().contains(point))
    pin.delete()
    with pytest.raises(SystemExit, match=f"{port} label lies on 0 pin"):
        route.probes(layout, top)
    # A pin moved off Metal3 no longer sits on the conductor.
    top.shapes(pin_layer).insert(db.Box(point.x + 500000, point.y, point.x + 501000, point.y + 1000))
    with pytest.raises(SystemExit, match="pin shapes|label lies"):
        route.check_pins(layout, top)


def test_collector_trunk_is_recorded_once_at_its_drawn_width():
    import json
    prov = json.load(open(PA / "provenance.json"))
    coll = [c for c in prov["routing"]["conductors"] if c["net"] == "COLL" and c["layer"] == "Metal3"]
    assert [(c["segment"], c["width_um"]) for c in coll] == [("collector trunk", 6.0)]


def test_vb_strap_rows_serve_one_row_of_devices():
    import json
    prov = json.load(open(PA / "provenance.json"))
    per_row = prov["devices_placed"] // 2
    strap = ("base strap, Metal1", "base strap, Metal2", "base strap-to-trunk via farm")
    vb = [c for c in prov["routing"]["conductors"] if c["net"] == "VB" and c["segment"] in strap]
    assert len(vb) == 3 and all(c["devices_served"] == per_row and c["count"] == 2 for c in vb)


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
    names = {p["name"] for p in route.probes(layout, top)}
    assert {"XQref.C", "XQref.B", "XQref.E", "Rb.1", "Rb.2", "TAP.B", "pin:VREF"} <= names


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
