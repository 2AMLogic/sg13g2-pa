"""em.py: the electromigration record for the routed layout -- the (P) 2.15
limits as the DRAFT spec row quotes them, the capacity of each conductor, and
the flag against the worst PVT cell's collector current.

The row is DRAFT: this module reports and flags, it never grades a pass.
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import em  # noqa: E402

NETLIST = ".subckt dut RFIN RFOUT VCC GND\n" + "".join(
    f"XQ{n} COLL VB GND GND npn13G2 Nx=10\n" for n in range(1, 15)) + (
        "XQref VREF VREF GND GND npn13G2 Nx=10\nIref VCC VREF 1m\n.ends\n")

RECORD = {
    "record_id": "20260101-000000-abcdef0-match",
    "cells": [
        {"cell": {"process": "hbt_typ", "temperature_c": 27.0, "vcc": 0.8},
         "points": [
             {"p_out_w": 0.010, "p_dc_w": 0.080, "corner_id": "typ/27C/0.80V/lo",
              "stress": {"ic_pk_a": 0.0100, "outside_window": False}},
             {"p_out_w": 0.020, "p_dc_w": 0.160, "corner_id": "typ/27C/0.80V/hi",
              "stress": {"ic_pk_a": 0.0300, "outside_window": True}},
             {"p_out_w": None, "p_dc_w": None, "corner_id": "typ/27C/0.80V/err", "stress": None},
         ]},
        {"cell": {"process": "hbt_bcs", "temperature_c": -40.0, "vcc": 0.88},
         "points": [
             {"p_out_w": 0.030, "p_dc_w": 0.2164, "corner_id": "bcs/-40C/0.88V/hi",
              "stress": {"ic_pk_a": 0.04054, "outside_window": True}},
             {"p_out_w": 0.005, "p_dc_w": 0.050, "corner_id": "bcs/-40C/0.88V/lo",
              "stress": {"ic_pk_a": 0.0040, "outside_window": False}},
         ]},
    ],
}

# `devices_served` counts unit cells: each XQ<n> above is Nx=10 of them, and a
# conductor carries 1/Nx of a device's current per unit.
CONDUCTORS = [
    {"net": "COLL", "segment": "collector bar", "origin": "pdk-cell", "layer": "Metal1",
     "kind": "wire", "width_um": 0.24, "carries": "collector", "devices_served": 1},
    {"net": "COLL", "segment": "row strap", "origin": "routing", "layer": "Metal2",
     "kind": "wire", "width_um": 3.38, "carries": "collector", "devices_served": 70},
    {"net": "COLL", "segment": "post via farm", "origin": "routing", "layer": "Via1",
     "kind": "via", "via_count": 119, "carries": "collector", "devices_served": 10},
    {"net": "GND", "segment": "row strap", "origin": "routing", "layer": "Metal2",
     "kind": "wire", "width_um": 3.47, "carries": "emitter", "devices_served": 70},
    {"net": "VB", "segment": "row strap", "origin": "routing", "layer": "Metal1",
     "kind": "wire", "width_um": 1.44, "carries": "base", "devices_served": 140},
    {"net": "RFIN", "segment": "pad", "origin": "routing", "layer": "Metal3",
     "kind": "wire", "width_um": 5.0, "carries": "none", "devices_served": 0},
    {"net": "COLL", "segment": "collector contact bar", "origin": "pdk-cell", "layer": "Cont",
     "kind": "unpriced", "width_um": 0.16, "carries": "collector", "devices_served": 1},
]


@pytest.mark.parametrize("conductor,expected", [
    ({"kind": "wire", "layer": "Metal1", "width_um": 7.6}, 7.6),
    ({"kind": "wire", "layer": "Metal1", "width_um": 0.24}, 0.36),
    ({"kind": "wire", "layer": "Metal1", "width_um": 0.36}, 0.36),
    ({"kind": "wire", "layer": "Metal2", "width_um": 3.38}, 6.76),
    ({"kind": "wire", "layer": "Metal5", "width_um": 3.38}, 6.76),
    ({"kind": "wire", "layer": "Metal2", "width_um": 0.25}, 0.6),
    ({"kind": "wire", "layer": "TopMetal1", "width_um": 2.0}, 30.0),
    ({"kind": "wire", "layer": "TopMetal2", "width_um": 2.0}, 32.0),
    ({"kind": "via", "layer": "Via1", "via_count": 119}, 47.6),
    ({"kind": "via", "layer": "Via4", "via_count": 8}, 3.2),
    ({"kind": "via", "layer": "TopVia1", "via_count": 10}, 14.0),
])
def test_capacity_ma(conductor, expected):
    assert em.capacity_ma(conductor) == pytest.approx(expected)


@pytest.mark.parametrize("conductor", [
    {"kind": "wire", "layer": "Metal1", "width_um": 0.15},
    {"kind": "wire", "layer": "Metal2", "width_um": 0.19},
    {"kind": "wire", "layer": "Gold", "width_um": 1.0},
    {"kind": "via", "layer": "Cont", "via_count": 1},
])
def test_capacity_refuses_what_the_table_does_not_cover(conductor):
    with pytest.raises(ValueError):
        em.capacity_ma(conductor)


# The worst cell's current of one unit cell: 17.4935 mA and 40.54 mA per device, over Nx=10.
UNIT_DC_MA, UNIT_PK_MA = 17.4935 / 10, 40.54 / 10


def test_assess_flags_against_both_readings():
    strap = em.assess(CONDUCTORS[1], i_dc_ma=UNIT_DC_MA, i_pk_ma=UNIT_PK_MA)
    assert strap["capacity_ma"] == pytest.approx(6.76)
    assert strap["i_dc_ma"] == pytest.approx(70 * UNIT_DC_MA)
    assert strap["i_pk_ma"] == pytest.approx(70 * UNIT_PK_MA)
    assert strap["flagged_dc"] and strap["flagged_pk"]
    farm = em.assess(CONDUCTORS[2], i_dc_ma=UNIT_DC_MA, i_pk_ma=UNIT_PK_MA)
    assert not farm["flagged_dc"] and not farm["flagged_pk"]
    assert farm["ratio_pk"] == pytest.approx(40.54 / 47.6)


def test_assess_leaves_base_and_undrawn_currents_unassessed():
    base = em.assess(CONDUCTORS[4], i_dc_ma=UNIT_DC_MA, i_pk_ma=UNIT_PK_MA)
    pad = em.assess(CONDUCTORS[5], i_dc_ma=UNIT_DC_MA, i_pk_ma=UNIT_PK_MA)
    bar = em.assess(CONDUCTORS[6], i_dc_ma=UNIT_DC_MA, i_pk_ma=UNIT_PK_MA)
    for row in (base, pad, bar):
        assert row["i_dc_ma"] is None and row["i_pk_ma"] is None
        assert row["assessed"] is False and row["flagged_dc"] is False and row["flagged_pk"] is False
    assert bar["capacity_ma"] is None


def test_currents_take_the_worst_cell_and_the_worst_in_window_point():
    cur = em.currents(RECORD, n_devices=14, i_ref_a=1e-3)
    worst = cur["worst_cell"]
    assert worst["cell"] == {"process": "hbt_bcs", "temperature_c": -40.0, "vcc": 0.88}
    assert worst["corner_id"] == "bcs/-40C/0.88V/hi"
    assert worst["ic_pk_ma"] == pytest.approx(40.54)
    assert worst["ic_dc_ma"] == pytest.approx((0.2164 / 0.88 - 1e-3) / 14 * 1e3)
    assert worst["outside_window"] is True
    inwin = cur["worst_in_window"]
    assert inwin["corner_id"] == "typ/27C/0.80V/lo"
    assert inwin["ic_pk_ma"] == pytest.approx(10.0)
    assert inwin["outside_window"] is False
    assert cur["record_id"] == "20260101-000000-abcdef0-match"


def test_currents_accept_a_single_cell_record():
    flat = {"record_id": "bare", "points": RECORD["cells"][0]["points"]}
    cur = em.currents(flat, n_devices=14, i_ref_a=1e-3)
    assert cur["worst_cell"]["ic_pk_ma"] == pytest.approx(30.0)
    assert cur["worst_in_window"]["ic_pk_ma"] == pytest.approx(10.0)


def test_report_names_every_flagged_conductor_and_claims_no_pass():
    rep = em.report(CONDUCTORS, RECORD, NETLIST)
    assert rep["spec_row"]["status"] == "DRAFT"
    assert rep["em_pass_claimed"] is False
    flagged = [f"{c['net']} {c['segment']}" for c in rep["conductors"] if c["flagged_dc"] or c["flagged_pk"]]
    assert flagged == ["COLL collector bar", "COLL row strap", "GND row strap"]
    assert rep["flagged"] == flagged
    assert rep["n_devices"] == 14 and rep["units_per_device"] == 10
    assert rep["not_assessed"] == ["VB row strap", "RFIN pad", "COLL collector contact bar"]


def test_markdown_table_has_one_row_per_conductor():
    text = em.markdown(em.report(CONDUCTORS, RECORD, NETLIST))
    lines = [ln for ln in text.splitlines() if ln.startswith("|")]
    assert len(lines) == len(CONDUCTORS) + 2
    assert "DRAFT" in text


def test_cli_writes_a_dated_report_and_never_overwrites(tmp_path, monkeypatch):
    prov = tmp_path / "provenance.json"
    prov.write_text(json.dumps({"gds": {"path": "layout/pa/sg13g2_pa.gds", "content_hash": "sha256:00"},
                                "routing": {"conductors": CONDUCTORS}}))
    rec = tmp_path / "record.json"
    rec.write_text(json.dumps(RECORD))
    ntl = tmp_path / "dut.spice"
    ntl.write_text(NETLIST)
    out = tmp_path / "em-20260101.json"
    args = ["--provenance", str(prov), "--record", str(rec), "--netlist", str(ntl),
            "--out", str(out), "--date", "2026-01-01"]
    assert em.main(args) == 0
    doc = json.loads(out.read_text())
    assert doc["date"] == "2026-01-01" and doc["gds"]["content_hash"] == "sha256:00"
    assert doc["currents"]["worst_cell"]["ic_pk_ma"] == pytest.approx(40.54)
    assert em.main(args) == 2

    out.unlink()
    measure = em.report

    def competing_writer(*inputs):
        out.write_text("winner")
        return measure(*inputs)

    monkeypatch.setattr(em, "report", competing_writer)
    assert em.main(args) == 2
    assert out.read_text() == "winner"


def test_an_array_trunk_of_six_um_metal3_is_flagged_at_dc():
    """Negative control (issue #385): the trunk the top-metal buses replaced."""
    trunk = {"net": "COLL", "segment": "array trunk", "origin": "routing", "layer": "Metal3",
             "kind": "wire", "width_um": 6.0, "carries": "collector", "devices_served": 140}
    rep = em.report([trunk], RECORD, NETLIST)
    row = rep["conductors"][0]
    assert row["flagged_dc"] and row["ratio_dc"] > 1.0
    assert [o["conductor"] for o in rep["router_over_dc_limit"]] == ["COLL array trunk"]


def test_bus_share_bias_current_and_reasons():
    bus = {"kind": "wire", "layer": "TopMetal2", "width_um": 29.0, "carries": "emitter",
           "devices_served": 140, "current_share": 0.5, "plus_bias": True}
    row = em.assess(bus, i_dc_ma=1.0, i_pk_ma=2.0, i_ref_ma=1.0, units=10)
    assert row["i_dc_ma"] == pytest.approx(70.5) and row["i_pk_ma"] == pytest.approx(140.0)
    ref = {"kind": "wire", "layer": "Metal2", "width_um": 1.36, "carries": "bias-collector",
           "devices_served": 10}
    row = em.assess(ref, i_dc_ma=1.0, i_pk_ma=2.0, i_ref_ma=1.0, units=10)
    assert row["i_dc_ma"] == pytest.approx(1.0) and row["i_pk_ma"] is None and not row["flagged_pk"]
    base = em.assess(dict(bus, carries="base"), i_dc_ma=1.0, i_pk_ma=2.0)
    assert "base" in base["not_assessed_reason"]


def test_committed_layout_keeps_every_router_conductor_within_its_dc_limit():
    root = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
    with open(os.path.join(os.path.dirname(HERE), "provenance.json")) as fh:
        conductors = json.load(fh)["routing"]["conductors"]
    with open(os.path.join(root, "sim/psat-sweep/records/20261121-003533-b2746d0-match.json")) as fh:
        record = json.load(fh)
    with open(os.path.join(root, "design/netlist/sg13g2-pa.spice")) as fh:
        netlist = fh.read()
    rep = em.report(conductors, record, netlist)
    assert rep["router_over_dc_limit"] == []
    assert all(r["assessed"] or r["not_assessed_reason"] for r in rep["conductors"])
