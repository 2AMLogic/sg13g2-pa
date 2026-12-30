"""nets.py: the netlist-derived connectivity expectation and the verdict over
`klt extract --probe` results.

Two layers: the expectation (which probes must share one extracted cluster,
derived from the committed netlist and nothing else), and the verdict (every
way a probe table can disagree with that expectation: an open, a short, a
missing or unfound probe, a wrongly named net, an unexpected probe).
"""
import json
import os
import sys
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import nets  # noqa: E402

NETLIST_REL = "design/netlist/sg13g2-pa.spice"

# The committed netlist's shape: PDK passive cards (decision record 0008), a capacitor's
# node 1 its top plate and node 2 its bottom plate.
SMALL = """** sch_path: /tmp/dut.sch
.subckt dut RFIN RFOUT VCC GND
*.ipin RFIN
XQ1 COLL VB GND GND npn13G2 Nx=10
XQ2 COLL VB GND GND npn13G2 Nx=10
Iref VCC VREF 1m
XQref VREF VREF GND GND npn13G2 Nx=10
XRb VB VREF GND rppd w=0.5u l=1.675u m=1 b=0
Lchoke VCC COLL 100n m=1
XCblock COLL RFOUT cap_cmim w=74.5u l=74.5u m=12
XCin VB RFIN cap_cmim w=74.5u l=74.5u m=12
.ends
"""
UNITS = range(1, 11)


def probe(name, cluster, net, found=True):
    return {"name": name, "layer": "metal0", "x_um": 0.0, "y_um": 0.0,
            "found": found, "net": net if found else None,
            "cluster_id": cluster if found else None}


def probes_from(groups):
    return [probe(n, net, net) for net, members in groups.items() for n in members]


def test_expectation_follows_the_drawn_devices_and_the_ports():
    groups = nets.expected_groups(SMALL)
    assert set(groups) == {"COLL", "VB", "GND", "RFIN", "RFOUT", "VCC", "VREF"}
    tiles = range(1, nets.CAP_TILES + 1)
    assert set(groups["COLL"]) == {f"XQ{n}#{u}.C" for n in (1, 2) for u in UNITS} | {"pin:COLL", *(f"Cblock.1#{k}" for k in tiles)}
    assert set(groups["VB"]) == {f"XQ{n}#{u}.B" for n in (1, 2) for u in UNITS} | {"Rb.1", "pin:VB", *(f"Cin.1#{k}" for k in tiles)}
    assert set(groups["GND"]) == {f"XQ{n}#{u}.E" for n in (1, 2, "ref") for u in UNITS} | {"TAP.B", "pin:GND"}
    assert set(groups["VREF"]) == {f"XQref#{u}.{t}" for u in UNITS for t in "CB"} | {"Rb.2", "pin:VREF"}
    assert set(groups["RFIN"]) == {"pin:RFIN", *(f"Cin.2#{k}" for k in tiles)}
    assert set(groups["RFOUT"]) == {"pin:RFOUT", *(f"Cblock.2#{k}" for k in tiles)}
    assert groups["VCC"] == ["pin:VCC"]


def test_undrawn_devices_add_no_probe():
    groups = nets.expected_groups(SMALL)
    names = {n for members in groups.values() for n in members}
    assert not any(n.endswith(".S") for n in names)
    assert not any(n.startswith(("Lchoke", "Iref")) for n in names)


def test_every_unit_cell_of_every_device_is_probed():
    groups = nets.expected_groups(SMALL)
    for net, term in (("COLL", "C"), ("VB", "B"), ("GND", "E")):
        for n in (1, 2):
            assert {f"XQ{n}#{u}.{term}" for u in UNITS} <= set(groups[net])
    assert {f"XQref#{u}.C" for u in UNITS} | {f"XQref#{u}.B" for u in UNITS} <= set(groups["VREF"])
    assert not any("#11." in n for members in groups.values() for n in members)


def test_the_resistor_substrate_must_be_the_tap_net():
    for sub in ("VCC", "VREF"):
        with pytest.raises(ValueError, match="substrate node"):
            nets.expected_groups(SMALL.replace("XRb VB VREF GND rppd", f"XRb VB VREF {sub} rppd"))


def test_a_resistor_card_without_a_substrate_node_is_refused():
    with pytest.raises(ValueError, match="two ends and a substrate node"):
        nets.expected_groups(SMALL.replace("XRb VB VREF GND rppd", "XRb VB VREF rppd"))


def test_an_hbt_card_without_a_positive_nx_is_refused():
    for card in ("XQ2 COLL VB GND GND npn13G2", "XQ2 COLL VB GND GND npn13G2 Nx=0"):
        with pytest.raises(ValueError, match="Nx"):
            nets.expected_groups(SMALL.replace("XQ2 COLL VB GND GND npn13G2 Nx=10", card))


def test_capacitor_plates_follow_the_card_order():
    groups = nets.expected_groups(SMALL)
    assert {"Cblock.1#1", "Cblock.1#12"} <= set(groups["COLL"]) and {"Cblock.2#1"} <= set(groups["RFOUT"])
    assert {"Cin.1#1"} <= set(groups["VB"]) and {"Cin.2#12"} <= set(groups["RFIN"])


def test_one_substrate_net_is_required_for_the_single_tap():
    text = SMALL.replace("XQ2 COLL VB GND GND", "XQ2 COLL VB GND VCC")
    with pytest.raises(ValueError):
        nets.expected_groups(text)


def test_parse_reads_cards_not_comments():
    doc = nets.parse(SMALL)
    assert doc["name"] == "dut"
    assert doc["ports"] == ["RFIN", "RFOUT", "VCC", "GND"]
    assert set(doc["devices"]) == {"XQ1", "XQ2", "XQref"}
    assert doc["devices"]["XQ1"] == {"model": "npn13G2", "nodes": ["COLL", "VB", "GND", "GND"], "nx": 10}
    assert doc["cards"]["Iref"]["nodes"] == ["VCC", "VREF"]
    assert doc["cards"]["Iref"]["value"] == "1m"
    assert doc["cards"]["XRb"] == {"nodes": ["VB", "VREF", "GND"], "value": "rppd",
                                   "params": ["w=0.5u", "l=1.675u", "m=1", "b=0"]}
    assert doc["cards"]["XCblock"]["nodes"] == ["COLL", "RFOUT"]
    assert doc["devices"]["XQref"]["nodes"] == ["VREF", "VREF", "GND", "GND"]
    assert "ends" not in doc["cards"] and "ipin" not in doc["cards"]


def test_expectation_on_the_committed_netlist():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), NETLIST_REL)
    groups = nets.expected_groups(Path(path).read_text())
    assert set(groups) == {"COLL", "VB", "GND", "RFIN", "RFOUT", "VCC", "VREF"}
    for term, net in (("C", "COLL"), ("B", "VB"), ("E", "GND")):
        assert {f"XQ{n}#{u}.{term}" for n in range(1, 15) for u in UNITS} <= set(groups[net])
    # 150 unit cells x 3 terminals, Rb's two ends, the tap, 2 x 24 plate probes and 7 labels.
    assert len(groups["COLL"]) == 140 + 12 + 1 and len(groups["VB"]) == 140 + 1 + 12 + 1
    assert len(groups["GND"]) == 150 + 1 + 1
    # Assembly INM reaches the physical RFIN pad, downstream of board Rin.
    assert set(groups["RFIN"]) == {"pin:RFIN", *(f"Cin.2#{k}" for k in range(1, 13))}
    assert len(groups["RFOUT"]) == 1 + 12
    assert set(groups["VREF"]) == {f"XQref#{u}.{t}" for u in UNITS for t in "CB"} | {"Rb.2", "pin:VREF"}
    assert sum(len(m) for m in groups.values()) == 150 * 3 + 2 + 1 + 2 * 2 * 12 + 7


def test_expectation_refuses_a_netlist_without_drawn_devices():
    with pytest.raises(ValueError):
        nets.expected_groups(".subckt dut A B C GND\n.ends\n")


def test_verdict_match():
    groups = nets.expected_groups(SMALL)
    out = nets.check(json.dumps(probes_from(groups)), groups)
    assert out["status"] == "match"
    assert out["problems"] == []
    assert out["clusters"]["COLL"] == "COLL"
    expected = {n for members in groups.values() for n in members}
    assert out["probe_count"] == out["found_count"] == len(expected) == 148


def test_verdict_short_between_two_nets():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    for p in table:
        if p["name"] == "XQ1#1.B":
            p["cluster_id"] = "COLL"
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("short" in p and "XQ1#1.B" in p for p in out["problems"])


def test_verdict_open_inside_one_net():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    for p in table:
        if p["name"] == "XQ2#10.C":  # the north unit of XQ2 falls off the collector net
            p["cluster_id"] = "COLL-row-10"
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("open" in p and "COLL" in p for p in out["problems"])
    assert out["clusters"]["COLL"] is None


def test_verdict_unfound_probe():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    next(p for p in table if p["name"] == "XQ1#1.E").update(found=False, net=None, cluster_id=None)
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("not found" in p and "XQ1#1.E" in p for p in out["problems"])


def test_verdict_probe_never_asked_for():
    groups = nets.expected_groups(SMALL)
    table = [p for p in probes_from(groups) if p["name"] != "pin:GND"]
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("missing" in p and "pin:GND" in p for p in out["problems"])


def test_verdict_wrong_net_name():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    next(p for p in table if p["name"] == "XQ1#10.C")["net"] = "VB"
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("name" in p and "XQ1#10.C" in p for p in out["problems"])


def test_verdict_unnamed_net():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    next(p for p in table if p["name"] == "pin:VCC")["net"] = None
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("name" in p and "pin:VCC" in p for p in out["problems"])


def test_verdict_unexpected_probe():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    table.append(probe("pin:STRAY", "stray", "STRAY"))
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("unexpected" in p and "pin:STRAY" in p for p in out["problems"])


def test_check_accepts_a_report_object_or_a_table():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    assert nets.check(table, groups)["status"] == "match"
    assert nets.check({"probes": table}, groups)["status"] == "match"


def test_check_cli_exit_status(tmp_path, capsys):
    groups = nets.expected_groups(SMALL)
    netlist = tmp_path / "dut.spice"
    netlist.write_text(SMALL)
    good = tmp_path / "good.json"
    good.write_text(json.dumps({"probes": probes_from(groups)}))
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps({"probes": probes_from(groups)[:-1]}))
    assert nets.main(["--check", str(good), str(netlist)]) == 0
    assert nets.main(["--check", str(bad), str(netlist)]) == 1
    assert nets.main([]) == 2
    assert nets.main(["--expect", str(netlist)]) == 0
    capsys.readouterr()


def test_capacitor_plate_open_between_tiles_is_reported():
    groups = nets.expected_groups(SMALL)
    probes = probes_from(groups)
    for p in probes:
        if p["name"] == "Cin.2#7":  # one tile's bottom plate falls off the RFIN net
            p["cluster_id"] = "island"
    verdict = nets.check(probes, groups)
    assert verdict["status"] == "mismatch"
    assert any("open: RFIN" in x for x in verdict["problems"])


def test_tile_count_matches_the_router():
    pytest.importorskip("klayout.db")
    import route
    assert nets.CAP_TILES == route.CAP_COLS * route.CAP_ROWS
