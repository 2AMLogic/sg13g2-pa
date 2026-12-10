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

SMALL = """** sch_path: /tmp/dut.sch
.subckt dut RFIN RFOUT VCC GND
*.ipin RFIN
XQ1 COLL VB GND GND npn13G2 Nx=10
XQ2 COLL VB GND GND npn13G2 Nx=10
Iref VCC VREF 1m
XQref VREF VREF GND GND npn13G2 Nx=10
Rb VB VREF 1k m=1
Lchoke VCC COLL 100n m=1
Cblock RFOUT COLL 100p m=1
Cin VB RFIN 100p m=1
.ends
"""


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
    assert set(groups["COLL"]) == {"XQ1.C", "XQ2.C", "pin:COLL", *(f"Cblock.2#{k}" for k in tiles)}
    assert set(groups["VB"]) == {"XQ1.B", "XQ2.B", "Rb.1", "pin:VB", *(f"Cin.1#{k}" for k in tiles)}
    assert set(groups["GND"]) == {"XQ1.E", "XQ2.E", "XQref.E", "TAP.B", "pin:GND"}
    assert set(groups["VREF"]) == {"XQref.C", "XQref.B", "Rb.2", "pin:VREF"}
    assert set(groups["RFIN"]) == {"pin:RFIN", *(f"Cin.2#{k}" for k in tiles)}
    assert set(groups["RFOUT"]) == {"pin:RFOUT", *(f"Cblock.1#{k}" for k in tiles)}
    assert groups["VCC"] == ["pin:VCC"]


def test_undrawn_devices_add_no_probe():
    groups = nets.expected_groups(SMALL)
    names = {n for members in groups.values() for n in members}
    assert not any(n.endswith(".S") for n in names)
    assert not any(n.startswith(("Lchoke", "Iref")) for n in names)


def test_one_substrate_net_is_required_for_the_single_tap():
    text = SMALL.replace("XQ2 COLL VB GND GND", "XQ2 COLL VB GND VCC")
    with pytest.raises(ValueError):
        nets.expected_groups(text)


def test_parse_reads_cards_not_comments():
    doc = nets.parse(SMALL)
    assert doc["name"] == "dut"
    assert doc["ports"] == ["RFIN", "RFOUT", "VCC", "GND"]
    assert set(doc["devices"]) == {"XQ1", "XQ2", "XQref"}
    assert doc["devices"]["XQ1"] == {"model": "npn13G2", "nodes": ["COLL", "VB", "GND", "GND"]}
    assert doc["cards"]["Iref"]["nodes"] == ["VCC", "VREF"]
    assert doc["cards"]["Iref"]["value"] == "1m"
    assert doc["cards"]["Rb"]["params"] == ["m=1"]
    assert doc["devices"]["XQref"]["nodes"] == ["VREF", "VREF", "GND", "GND"]
    assert "ends" not in doc["cards"] and "ipin" not in doc["cards"]


def test_expectation_on_the_committed_netlist():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(HERE))), NETLIST_REL)
    groups = nets.expected_groups(Path(path).read_text())
    assert set(groups) == {"COLL", "VB", "GND", "RFIN", "RFOUT", "VCC", "VREF"}
    for term, net in (("C", "COLL"), ("B", "VB"), ("E", "GND")):
        assert {f"XQ{n}.{term}" for n in range(1, 15)} <= set(groups[net])
    assert len(groups["COLL"]) == 15 + 12 and len(groups["VB"]) == 16 + 12 and len(groups["GND"]) == 17
    assert len(groups["RFIN"]) == len(groups["RFOUT"]) == 1 + 12
    assert set(groups["VREF"]) == {"XQref.C", "XQref.B", "Rb.2", "pin:VREF"}


def test_expectation_refuses_a_netlist_without_drawn_devices():
    with pytest.raises(ValueError):
        nets.expected_groups(".subckt dut A B C GND\n.ends\n")


def test_verdict_match():
    groups = nets.expected_groups(SMALL)
    out = nets.check(json.dumps(probes_from(groups)), groups)
    assert out["status"] == "match"
    assert out["problems"] == []
    assert out["clusters"]["COLL"] == "COLL"
    assert out["probe_count"] == out["found_count"] == 19 + 4 * 12


def test_verdict_short_between_two_nets():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    for p in table:
        if p["name"] == "XQ1.B":
            p["cluster_id"] = "COLL"
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("short" in p and "XQ1.B" in p for p in out["problems"])


def test_verdict_open_inside_one_net():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    for p in table:
        if p["name"] == "XQ2.C":
            p["cluster_id"] = "COLL-row-2"
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("open" in p and "COLL" in p for p in out["problems"])
    assert out["clusters"]["COLL"] is None


def test_verdict_unfound_probe():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    next(p for p in table if p["name"] == "XQ1.E").update(found=False, net=None, cluster_id=None)
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("not found" in p and "XQ1.E" in p for p in out["problems"])


def test_verdict_probe_never_asked_for():
    groups = nets.expected_groups(SMALL)
    table = [p for p in probes_from(groups) if p["name"] != "pin:GND"]
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("missing" in p and "pin:GND" in p for p in out["problems"])


def test_verdict_wrong_net_name():
    groups = nets.expected_groups(SMALL)
    table = probes_from(groups)
    next(p for p in table if p["name"] == "XQ1.C")["net"] = "VB"
    out = nets.check(json.dumps(table), groups)
    assert out["status"] == "mismatch"
    assert any("name" in p and "XQ1.C" in p for p in out["problems"])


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
