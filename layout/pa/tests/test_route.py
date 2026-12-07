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
