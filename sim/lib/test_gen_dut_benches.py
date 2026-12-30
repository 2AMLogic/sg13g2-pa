"""The AC decks may only be built when the two port impedances are equal.

`sim/lib/sparams.py` `s_from_nodes` reads these decks with the voltage-ratio
forms `2 v(out)/vs`, which are S21/S12 only when the source and load
resistances are equal, and `_ac_deck` drives port 2 behind `RL_OHM` while the
records label the reference `RS_OHM`. `RS_OHM` and `RL_OHM` are two independent
constants, so nothing but the guard tested here stops a one-constant edit from
producing records whose S21, transducer gain and S22 reference are not what
their labels say (issue #99). No simulator or PDK is needed.
"""
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gen_dut_benches as gdb  # noqa: E402

AC_BUILDERS = [gdb.ac_gain_deck, gdb.ac_stability_deck]
AC_BUILDER_IDS = [f.__name__ for f in AC_BUILDERS]


@pytest.mark.parametrize("build", AC_BUILDERS, ids=AC_BUILDER_IDS)
def test_ac_decks_carry_the_gmin_convergence_aid(build):
    """The DC-solve option is formatted from `AC_GMIN`, never retyped (issue #188).

    Raising gmin above ngspice's 1e-12 default is what keeps the 125 C PVT
    cells' operating-point stepping free of the singular-matrix warning klt
    grades `error` on, so the deck line and the constant must not diverge --
    and neither may drift back to the default, which re-breaks the three cells.
    Nor may it rise past 1e-10: that is the smallest decade clearing all three
    125 C cells (`gen_dut_benches.py`, issue #188) and the only value whose
    numerical inertness was measured (S-parameters within 5e-4 dB,
    operating-point currents within 6e-5 relative), so anything higher needs
    new equivalence evidence, not a silent edit (issue #205).
    """
    deck = build()
    assert f".options gmin={gdb.AC_GMIN:g}\n" in deck
    assert ".nodeset v(x1.vb)=0.7 v(x1.vref)=0.7 v(x2.vb)=0.7 v(x2.vref)=0.7" in deck.splitlines()
    assert gdb.AC_GMIN > 1e-12
    assert gdb.AC_GMIN <= 1e-10


@pytest.mark.parametrize("build", AC_BUILDERS, ids=AC_BUILDER_IDS)
def test_unequal_port_impedances_refuse_to_build_an_ac_deck(build, monkeypatch):
    """Both AC decks come from `_ac_deck`, so both must refuse."""
    monkeypatch.setattr(gdb, "RL_OHM", 2 * gdb.RS_OHM)
    with pytest.raises(ValueError) as exc:
        build()
    msg = str(exc.value)
    assert f"RS_OHM={gdb.RS_OHM:g}" in msg and f"RL_OHM={gdb.RL_OHM:g}" in msg
    assert "sparams.s_from_nodes" in msg


def test_unequal_port_impedances_refuse_to_render_the_generated_files(monkeypatch):
    """`outputs()` is what `--check` and the run scripts' pre-flight call."""
    monkeypatch.setattr(gdb, "RL_OHM", 2 * gdb.RS_OHM)
    with pytest.raises(ValueError, match="sparams.s_from_nodes"):
        gdb.outputs()


@pytest.mark.parametrize("build", AC_BUILDERS, ids=AC_BUILDER_IDS)
def test_equal_non_default_port_impedances_do_not_raise(build, monkeypatch):
    """The guard is on inequality, not on the value 50."""
    monkeypatch.setattr(gdb, "RS_OHM", 75.0)
    monkeypatch.setattr(gdb, "RL_OHM", 75.0)
    build()


def test_ac_deck_header_ports_are_formatted_from_the_constants(monkeypatch):
    """The two X1/X2 header lines are derived, not retyped as `50 ohm` literals."""
    monkeypatch.setattr(gdb, "RS_OHM", 75.0)
    monkeypatch.setattr(gdb, "RL_OHM", 75.0)
    header = gdb.ac_gain_deck().split("* ---- DUT", 1)[0]
    assert "75 ohm load at RFOUT" in header
    assert "75 ohm termination at RFIN" in header
    assert "reference 75 ohm" in header
    assert "50 ohm" not in header


def _port_lines(text):
    return [ln for ln in text.splitlines() if ln.startswith(("*   X1:", "*   X2:"))]


@pytest.mark.parametrize("build,deck", list(zip(AC_BUILDERS, [
    "sim/ac-gain/ac_gain.spice", "sim/ac-stability/ac_stability.spice"])),
    ids=AC_BUILDER_IDS)
def test_formatted_port_lines_match_the_committed_decks(build, deck):
    """At today's equal constants the formatted lines render byte-identically.

    Formatting them from `RL_OHM` / `RS_OHM` must not move a byte of committed
    evidence (`sim/ac-*/corners/` holds copies of these decks), so this compares
    the generated lines against the committed ones rather than retyping them.
    """
    committed = _port_lines(open(os.path.join(REPO, deck)).read())
    assert len(committed) == 2
    assert _port_lines(build()) == committed


# --- The matched psat variant: an ideal off-chip output match (issue #116) ---
#
# Everything the matched deck presents to the array is DERIVED -- from the load-line
# record's nominal cell and from the DUT netlist's own array size and `Cblock`. These
# tests pin that derivation, and in particular that it tracks `output_array()`: the
# failure these guard against is a resistance that stays at today's 1.9048 ohm after the
# array is resized, which would load the devices nothing like the study sized them for
# and raise nothing. They mirror the `output_array()` failure-mode tests in
# `test_device_limits.py`. No simulator or PDK is needed.

_LL_CELL = {
    "supply_nominal_v": 0.8, "tolerance": "nominal", "swing_mode": "saturated",
    "vswing_v": 0.4,
    "pout": {"iq_per_nx_a": 0.0015, "pout_per_nx_w": 3.0e-4},
}


def _array(n_units, nx, tiles=12):
    """A minimal DUT netlist: an n_units x Nx array, the bias reference, and Cblock as
    the committed PDK cap_cmim card (`tiles` 74.5 um unit cells, decision record 0008)."""
    return ("".join(f"XQ{i} COLL VB GND GND npn13G2 Nx={nx}\n"
                    for i in range(1, n_units + 1))
            + "XQref VREF VREF GND GND npn13G2 Nx=10\n"
            + f"XCblock COLL RFOUT cap_cmim w=74.5u l=74.5u m={tiles}\n")


def test_match_network_reproduces_the_committed_derivation():
    """1.9048 ohm / 6.5506 pF / 0.6663 nH from the committed record and netlist."""
    net = gdb.match_network()
    assert net["nx_total"] == 140                       # 14 devices x Nx=10
    assert net["r_per_nx_ohm"] == pytest.approx(266.6667, abs=1e-4)
    assert net["ropt_ohm"] == pytest.approx(1.9048, abs=1e-4)
    assert net["q"] == pytest.approx(5.0249, abs=1e-4)
    assert net["cp_f"] == pytest.approx(6.5506e-12, rel=1e-5)
    assert net["ls_h"] == pytest.approx(0.6663e-9, rel=1e-4)
    # The ceiling that goes with this load line, and the ropt/RL_OHM load ratio
    # (hand arithmetic -- the measured gain difference is only ~2.97 dB).
    assert net["pout_ceiling_w"] == pytest.approx(0.042, rel=1e-9)
    assert net["gain_drop_db"] == pytest.approx(-14.19, abs=0.01)


def test_match_network_tracks_output_array_rather_than_a_stale_divisor():
    """A different array must give a different Ropt -- not today's 1.9048 ohm.

    The resistance is `(vswing/iq per Nx) / total Nx`, so halving the array doubles it.
    A hardcoded or cached divisor passes every other test here and fails only this one.
    """
    ten = gdb.match_network(text=_array(10, 10), cell=_LL_CELL)
    assert ten["nx_total"] == 100
    assert ten["ropt_ohm"] == pytest.approx(266.6667 / 100, abs=1e-4)
    assert ten["ropt_ohm"] != pytest.approx(gdb.match_network()["ropt_ohm"], abs=1e-6)
    # and the Q / element values move with it, rather than being carried over
    assert ten["q"] == pytest.approx((50.0 / ten["ropt_ohm"] - 1) ** 0.5, rel=1e-9)
    assert ten["cp_f"] != pytest.approx(gdb.match_network()["cp_f"], rel=1e-6)


def test_match_network_does_not_use_the_recommended_arrays_load_ohm_ideal():
    """`nx_needed.load_ohm_ideal` (2.5157 ohm) belongs to the 106-Nx recommendation."""
    net = gdb.match_network()
    assert net["ropt_ohm"] != pytest.approx(2.5157, abs=1e-3)
    # It is the 140-Nx value, and the record's own figure is recovered at 106 Nx.
    assert net["r_per_nx_ohm"] / 106 == pytest.approx(2.515723, abs=1e-6)


def test_match_network_refuses_an_array_too_large_to_step_down_from_50_ohm():
    """Ropt >= RL_OHM has no two-element L-section: Q would be imaginary."""
    with pytest.raises(ValueError, match="L-section can only step a load DOWN"):
        gdb.match_network(text=_array(1, 2), cell=_LL_CELL)   # 266.667/2 = 133 ohm


def test_match_network_absorbs_cblock_so_the_design_target_is_real():
    """The point of the absorption: external + Cblock is purely resistive at f0.

    That is the DESIGN TARGET, not the collector load: Rsho at RFOUT and Rdchoke ||
    Lchoke at COLL also load the collector, so ``z_coll`` differs from it.
    """
    net = gdb.match_network()
    rows = {r.label: r for r in gdb.match_impedances(net)}
    r0 = rows["f0"]
    assert r0.z_coll_target.real == pytest.approx(net["ropt_ohm"], rel=1e-9)
    assert r0.z_coll_target.imag == pytest.approx(0.0, abs=1e-9)
    # The actual collector load is a different number (the shunt branches load it).
    assert r0.z_coll != pytest.approx(r0.z_coll_target, rel=1e-3)
    assert r0.z_coll.real == pytest.approx(1.878, abs=2e-3)
    # RFOUT is NOT the same number -- Cblock's reactance is still in series there.
    assert r0.z_external.imag == pytest.approx(-net["cblock_x_ohm"], rel=1e-9)
    assert abs(r0.z_external.imag) > 0.3 * net["ropt_ohm"]
    z3 = rows["3 f0"].z_coll
    assert z3.real == pytest.approx(5.56, abs=0.01) and z3.imag == pytest.approx(25.80, abs=0.01)
    # 2 f0 / 3 f0 are nothing like 50 ohm, which is why the record must say so.
    for lab in ("2 f0", "3 f0"):
        assert abs(rows[lab].z_coll - 50.0) > 20.0


def test_cblock_nominal_is_the_cmim_model_figure():
    """12 x 74.5 um tiles: CJ x area + CJSW x perimeter from capacitors_mod.lib, typical."""
    assert gdb.cblock_farads(_array(14, 10)) == pytest.approx(1.0004754e-10, rel=1e-6)


def test_match_network_reads_cblock_from_the_netlist(tmp_path, monkeypatch):
    """A changed Cblock must move the series branch, not be assumed 100 pF."""
    base = gdb.match_network(text=_array(14, 10), cell=_LL_CELL)
    half = gdb.match_network(text=_array(14, 10, tiles=6), cell=_LL_CELL)
    assert base["cblock_f"] == pytest.approx(100.0475e-12, rel=1e-6)
    assert half["cblock_f"] == pytest.approx(base["cblock_f"] / 2, rel=1e-12)
    # Same Ropt, so the plain L-section is identical and only the absorption moves.
    assert half["ls_plain_h"] == pytest.approx(base["ls_plain_h"], rel=1e-12)
    assert half["ls_h"] > base["ls_h"]
    # The deck must agree with itself: the header diagram and the embedded DUT
    # read the same netlist, so both carry the changed value -- a hand-copied
    # `100p` in the diagram would stay behind while the DUT moved (issue #187).
    alt = tmp_path / "dut-6-tiles.spice"
    alt.write_text(_array(14, 10, tiles=6)
                   + "Rdchoke VCC COLL 150 m=1\nRsho RFOUT GND 1k m=1\nLchoke VCC COLL 100n m=1\n")
    monkeypatch.setattr(gdb, "NETLIST", alt)
    header, embedded = gdb.psat_deck("match").split("* ---- DUT", 1)
    assert f"Cblock {half['cblock_f'] * 1e12:g}p, ON CHIP" in header
    assert f"Cblock {base['cblock_f'] * 1e12:g}p" not in header
    assert "XCblock COLL RFOUT cap_cmim w=74.5u l=74.5u m=6" in embedded
    assert "m=12" not in embedded


def test_cblock_farads_refuses_a_card_without_its_geometry():
    with pytest.raises(ValueError, match="states no l="):
        gdb.cblock_farads(_array(14, 10).replace(" l=74.5u", ""))


@pytest.mark.parametrize("text,count", [(_array(14, 10) * 2, 2), (_array(14, 10).replace(
    "XCblock COLL RFOUT cap_cmim w=74.5u l=74.5u m=12\n", ""), 0)])
def test_cblock_farads_refuses_anything_but_one_cblock_line(text, count):
    with pytest.raises(ValueError, match=f"found {count}"):
        gdb.cblock_farads(text)


def test_rdchoke_ohms_reads_the_committed_netlist():
    """`Rdchoke` (across Lchoke, issue #172) feeds the psat KCL; its value is read,
    never hand-copied, for the same reason `cblock_farads` is."""
    assert gdb.rdchoke_ohms() == pytest.approx(150.0, rel=1e-12)


@pytest.mark.parametrize("line", ["Rdchoke VCC COLL 220 m=1\n", "Rdchoke COLL VCC 220 m=1\n"])
def test_rdchoke_ohms_accepts_either_node_order(line):
    assert gdb.rdchoke_ohms(_array(1, 10) + line) == pytest.approx(220.0, rel=1e-12)


@pytest.mark.parametrize("text,count", [
    (_array(1, 10), 0),
    (_array(1, 10) + "Rdchoke VCC COLL 150 m=1\nRdchoke COLL VCC 150 m=1\n", 2),
])
def test_rdchoke_ohms_refuses_absent_or_duplicated_damping(text, count):
    """A missing damping branch would silently break KCL at COLL, not error out."""
    with pytest.raises(ValueError, match=f"found {count}"):
        gdb.rdchoke_ohms(text)


@pytest.mark.parametrize("text,want", [
    ("100p", 100e-12), ("1e-10", 1e-10), ("4.7meg", 4.7e6), ("2.2n", 2.2e-9),
    ("3m", 3e-3), ("100pF", 100e-12), ("5", 5.0), (".5n", 0.5e-9),
])
def test_spice_value_reads_the_suffixes_ngspice_documents(text, want):
    """`meg` must not be read as `m` -- a 10^9 error on a passive value."""
    assert gdb._spice_value(text) == pytest.approx(want, rel=1e-12)


def test_loadline_cell_selects_exactly_one_nominal_saturated_row():
    """The committed record has both a `saturated` and a `fixed-nominal` 0.8 V row."""
    cell = gdb.loadline_cell()
    assert cell["swing_mode"] == gdb.LOADLINE_SWING_MODE == "saturated"
    assert cell["tolerance"] == "nominal"
    assert cell["supply_nominal_v"] == gdb.VCC_NOM_V


def test_loadline_cell_refuses_an_ambiguous_or_absent_cell():
    with pytest.raises(ValueError, match="expected exactly one cell"):
        gdb.loadline_cell({"cells": [_LL_CELL, dict(_LL_CELL)]})
    with pytest.raises(ValueError, match="expected exactly one cell"):
        gdb.loadline_cell({"cells": []})


# --- psat_bench / the two decks: the variants must not be confusable ---


def _save_set(deck_text):
    """The `.save` line's trace names, as a set."""
    lines = [ln for ln in deck_text.splitlines() if ln.startswith(".save ")]
    assert len(lines) == 1
    return set(lines[0][len(".save "):].split())


def test_psat_bench_rejects_an_unknown_variant():
    with pytest.raises(ValueError, match="unknown psat variant"):
        gdb.psat_bench("matched")           # the plausible typo for "match"


def test_the_bare_psat_deck_and_request_are_byte_identical_to_the_committed_ones():
    """AC 6: adding the matched variant must not move a byte of the default bench.

    `sim/psat-sweep/records/20261107-125209-93cf5ae.*` is append-only evidence produced
    by the committed deck, and `evidence/item9.json` content-hashes the request.
    """
    assert gdb.psat_deck("bare") == open(
        os.path.join(REPO, "sim/psat-sweep/psat_sweep.spice")).read()
    assert gdb.psat_request("bare") == json.load(
        open(os.path.join(REPO, "sim/psat-sweep/psat_sweep.request.json")))
    # and the default argument is the bare variant, which the runner relies on
    assert gdb.psat_deck() == gdb.psat_deck("bare")
    assert gdb.psat_request() == gdb.psat_request("bare")


def test_the_matched_deck_saves_both_the_boundary_and_the_load_nodes():
    """AC 10. Both extraction nodes must be in the saved set or the reducer KeyErrors.

    The bare deck needs neither: one 0 V source is both its load sense and its chip
    boundary. The matched deck separates them, and this is the test that fails if a
    future edit saves only one.
    """
    bare, match = gdb.psat_bench("bare"), gdb.psat_bench("match")
    saved = _save_set(gdb.psat_deck("match"))
    for key in ("p_out_v", "p_out_i", "ic_sense_i", "tj_rise_v"):
        assert match[key] in saved, f"{match[key]} ({key}) missing from the matched .save"
    # The two senses really are different traces here, and the same one in the bare deck.
    assert match["ic_sense_i"] != match["p_out_i"]
    assert bare["ic_sense_i"] == bare["p_out_i"]
    # The load's V and I are co-located (Vlsense is 0 V), which is what makes v*i a power.
    assert match["p_out_v"] == "v(outl)" and match["p_out_i"] == "i(vlsense)"
    assert match["ic_sense_i"] == "i(vbsense)"
    # Nothing the bare deck saved was dropped: the stress and port columns still work.
    assert _save_set(gdb.psat_deck("bare")) <= saved


def test_the_matched_deck_instantiates_the_derived_element_values():
    """The deck carries the derived numbers, not a rounded or retyped pair."""
    net = gdb.match_network()
    body = gdb.psat_deck("match").split("* ---- end DUT ----", 1)[1]
    ls = [ln for ln in body.splitlines() if ln.startswith("Lmatch ")]
    cp = [ln for ln in body.splitlines() if ln.startswith("Cmatch ")]
    assert len(ls) == len(cp) == 1
    assert float(ls[0].split()[3]) == pytest.approx(net["ls_h"], rel=1e-12)
    assert float(cp[0].split()[3]) == pytest.approx(net["cp_f"], rel=1e-12)
    # Series L toward the chip, shunt C across the 50 ohm side, load behind the sense.
    assert "Vbsense out onet 0" in body            # the chip boundary, at RFOUT
    assert "Lmatch onet oload" in ls[0]
    assert "Cmatch oload 0" in cp[0]
    assert f"Rl outl 0 {gdb.RL_OHM:g}" in body


def test_the_matched_deck_header_restates_the_topology_and_its_provenance():
    """AC 1 and AC 2: declared once in the generator, restated in the deck header."""
    net = gdb.match_network()
    header = gdb.psat_deck("match").split("* ---- DUT", 1)[0]
    assert f"{net['ropt_ohm']:.6f} ohm at the COLLECTOR" in header
    assert f"{1e12 * net['cp_f']:.6f} pF" in header
    assert f"{1e9 * net['ls_h']:.6f} nH" in header
    assert net["loadline_record"] in header          # cites the record it came from
    assert "swing_mode saturated" in header          # ...and the row
    assert "nx_needed.load_ohm_ideal" in header      # ...and says what it did NOT use
    # The boundary, the ideality and the deferred decision are all stated.
    assert "CHIP BOUNDARY IS RFOUT" in header
    assert "IDEAL and LOSSLESS" in header
    assert "DR 0001 D-1" in header
    assert "FALLBACK" in header
    # The harmonic terminations are called out as no longer the default.
    assert "NO LONGER THE LABELLED IDEAL-50-OHM DEFAULT" in header
    # The choke is described by what the arithmetic covers, not by a reactance
    # copied from the original design point (issue #187).
    assert "DESIGN" in header and "NOT the" in header and "Rdchoke || Lchoke" in header
    assert "issue #116" in header
    assert "+j1534" not in header and "0.12%" not in header


def test_the_matched_terminations_prose_refuses_the_default_label():
    """The record's termination sentence must not claim the flat-resistor default."""
    bare = gdb.psat_bench("bare")["terminations_md"]
    match = gdb.psat_bench("match")["terminations_md"]
    assert "the default, labelled" in bare
    assert "the default, labelled" not in match
    assert "NOT the labelled ideal-50-ohm default" in match
    assert "is not compared" in match
    # It quotes the actual harmonic impedances, so the record cannot be read as 50 ohm.
    assert "at 2 f0" in match and "at 3 f0" in match
    assert "50 ohm" not in match.replace("ideal-50-ohm", "")


def test_the_matched_bench_record_suffix_cannot_collide_with_a_bare_record():
    assert gdb.psat_bench("bare")["suffix"] == ""
    assert gdb.psat_bench("match")["suffix"] == "-match"


def test_outputs_carries_both_psat_variants():
    """AC 6: `--check` byte-compares whatever `outputs()` lists, so both must be in it."""
    paths = set(gdb.outputs())
    assert "sim/psat-sweep/psat_sweep.spice" in paths
    assert "sim/psat-sweep/psat_sweep.request.json" in paths
    assert "sim/psat-sweep/psat_sweep_match.spice" in paths
    assert "sim/psat-sweep/psat_sweep_match.request.json" in paths


# --- the thermal vector follows the first output-array device (issue #305) ---
#
# Both decks save the self-heating temperature node of ONE representative array
# device, and `psat_record.stress()` looks the same trace up again. The instance
# name used to be typed three times; it is now derived once from the first name
# `output_array_devices()` returns and declared on the bench as `tj_rise_v`, so
# the `.save` lines and the reducer's lookup cannot name different devices. The
# committed DUT's first device is XQ1, so its decks do not move a byte (the
# byte-identity test above and `--check`); a renamed first device must move both.


def _renamed_dut(tmp_path, first="XQoutA"):
    """The committed DUT with ONLY its first array device renamed (issue #305's repro)."""
    text = gdb.netlist_text().replace("XQ1 COLL VB", f"{first} COLL VB", 1)
    alt = tmp_path / f"dut-{first.lower()}.spice"
    alt.write_text(text)
    return alt


def test_tj_rise_v_is_the_first_output_array_device_in_netlist_order():
    assert gdb.tj_rise_v(_array(3, 8)) == "v(xdut.xq1.t)"
    # Netlist order, not alphabetical -- and never the bias reference.
    text = ("XQz COLL VB GND GND npn13G2 Nx=10\n"
            "XQa COLL VB GND GND npn13G2 Nx=10\n"
            "XQref VREF VREF GND GND npn13G2 Nx=10\n")
    assert gdb.tj_rise_v(text) == "v(xdut.xqz.t)"
    assert "xqref" not in gdb.tj_rise_v(text)


@pytest.mark.parametrize("variant", list(gdb.PSAT_VARIANTS))
def test_each_deck_saves_the_benchs_thermal_vector(variant):
    """The committed DUT's first device is XQ1, so the vector is the probe both
    committed decks already save, and it is in each deck's `.save` set."""
    bench = gdb.psat_bench(variant)
    assert bench["tj_rise_v"] == gdb.tj_rise_v() == "v(xdut.xq1.t)"
    assert bench["tj_rise_v"] in _save_set(gdb.psat_deck(variant))


@pytest.mark.parametrize("variant", list(gdb.PSAT_VARIANTS))
def test_a_renamed_first_device_moves_each_decks_saved_thermal_vector(tmp_path, monkeypatch,
                                                                      variant):
    """Issue #305: with the first array device renamed, each deck inlines no XQ1
    instance at all, so a `.save` line still asking for `v(xdut.xq1.t)` names a
    device the deck does not have. The bench declares the vector and the `.save`
    line is built from it."""
    monkeypatch.setattr(gdb, "NETLIST", _renamed_dut(tmp_path))
    bench = gdb.psat_bench(variant)
    deck = gdb.psat_deck(variant)
    assert bench["tj_rise_v"] == "v(xdut.xqouta.t)"
    saved = _save_set(deck)
    assert bench["tj_rise_v"] in saved
    assert "v(xdut.xq1.t)" not in saved
    # The saved probe names a device the inlined DUT really has.
    assert "XQoutA COLL VB GND GND npn13G2 Nx=10" in deck.split("* ---- DUT", 1)[1]
    assert "\nXQ1 " not in deck


# --- The matched drive grid and its batch sharding ---


def test_the_matched_grid_starts_where_the_bare_one_does():
    """The bottom must not move: the linear reference gain is measured there.

    Pins the first matched run's failure -- a grid translated up by the ~14 dB of gain
    the load drop costs starts at -22.0 dBm, where this deck already compresses, and
    `reduce_sweep` refuses the reduction (`LINEAR_REGION_NOT_FOUND`, 0.391 dB of spread
    against a 0.1 dB limit) because its three reference points are no longer linear.
    """
    bare, match = gdb.drive_grid_dbm(), gdb.drive_grid_match_dbm()
    assert match[0] == bare[0] == -36.0
    assert match[:3] == bare[:3]          # the three reference points are the bare ones


def test_the_matched_grid_reaches_above_the_bare_grids_top():
    """Saturation sits ~11 dB further up in available drive -- measured, Psat at
    Pavail -5.6 -> +5.2 dBm through the ideal lossless off-chip match -- so the
    top has to move. The top is set by ``PSAT_MATCH_TOP_DBM`` from those runs,
    not derived from the load ratio."""
    bare, match = gdb.drive_grid_dbm(), gdb.drive_grid_match_dbm()
    assert match[-1] == pytest.approx(gdb.PSAT_MATCH_TOP_DBM, abs=1e-9)
    assert match[-1] > bare[-1]


def test_the_matched_grid_fine_steps_the_whole_compressing_range():
    """AC 9's real constraint, and the second matched run's failure.

    With the bare grid's coarse/fine boundary (-16.8 dBm) the 1 dB compression point
    landed inside the 0.8 dB region: 0.912 dB of measured P_in across the bracket
    against a 0.5 dB limit, refused `SWEEP_STEP_TOO_COARSE`. Everything that might be
    compressing has to be on the 0.4 dB step, with the measured bracket (-25.6 ..
    -24.8 dBm available) well inside it.
    """
    grid = gdb.drive_grid_match_dbm()
    steps = [round(b - a, 6) for a, b in zip(grid, grid[1:])]
    boundary = gdb.PSAT_MATCH_COARSE_TOP_DBM
    assert boundary == -28.0
    # coarse only in the reference tail, fine everywhere above it
    assert {s for g, s in zip(grid, steps) if g < boundary} == {0.8}
    assert {s for g, s in zip(grid, steps) if g >= boundary} == {0.4}
    # the measured 1 dB bracket is on the fine step, with margin below it
    assert boundary < -25.6 - 2.0
    # a 0.4 dB available step stays under the 0.5 dB P_in limit at the ~1.15x observed
    assert 0.4 * 1.15 < 0.5


def test_the_matched_grid_keeps_the_specs_step_limits():
    """<= 1 dB to saturation, <= 0.5 dB through compression (spec: Psat, P1dB rows)."""
    grid = gdb.drive_grid_match_dbm()
    assert grid == sorted(grid)
    assert len(grid) == len(set(grid)), "a repeated drive point would be a wasted unit"
    steps = [round(b - a, 6) for a, b in zip(grid, grid[1:])]
    assert max(steps) <= 1.0                      # never coarser than the Psat limit
    assert set(steps) <= {0.4, 0.8}               # the bare grid's two steps, unchanged


@pytest.mark.parametrize("coarse_top,top", [(-28.0, -28.0), (-40.0, 10.0), (-28.0, -30.0)])
def test_the_matched_grid_refuses_a_degenerate_range(coarse_top, top):
    """A tail that never ends, or a top that does not extend, defeats the bench."""
    import unittest.mock as _mock
    with _mock.patch.object(gdb, "PSAT_MATCH_COARSE_TOP_DBM", coarse_top), \
            _mock.patch.object(gdb, "PSAT_MATCH_TOP_DBM", top):
        with pytest.raises(ValueError, match="the matched grid needs"):
            gdb.drive_grid_match_dbm()


def test_batch_hosts_keeps_every_shard_inside_the_fleet_ceiling():
    """The matched request's `remote.hosts`, derived the way klt assesses it."""
    import math as _math
    for units, timeout in [(87, 300), (87, 1800), (10, 300), (1, 60)]:
        hosts = gdb.batch_hosts(units, timeout)
        per_shard = _math.ceil(units / hosts)
        bound = per_shard * timeout + gdb.BATCH_JOB_OVERHEAD_S
        assert bound <= gdb.BATCH_MAX_JOB_S, (units, timeout, hosts, bound)
        # ...and it is the SMALLEST such hosts (one fewer must not fit).
        if hosts > 1:
            worse = _math.ceil(units / (hosts - 1)) * timeout + gdb.BATCH_JOB_OVERHEAD_S
            assert worse > gdb.BATCH_MAX_JOB_S


def test_the_bare_psat_request_packs_its_grid_into_six_simlong_jobs():
    """The #202 `repack` decision: the 72 bare drive points in six jobs, the largest
    shard inside the `simlong` ceiling and each unit inside the 2026-12-24 limit."""
    import math as _math

    req = gdb.psat_request("bare")
    units = len(req["corners"]["supply_v"]["vamp"])
    hosts, timeout = req["remote"]["hosts"], req["options"]["timeout_s"]
    assert (units, hosts, timeout) == (72, 6, 480)
    assert req["batch"]["image_profile"] == "simlong"
    assert timeout <= gdb.PSAT_SIMLONG_MAX_UNIT_TIMEOUT_S
    largest = _math.ceil(units / hosts)
    assert largest == 12
    assert largest * timeout + gdb.BATCH_JOB_OVERHEAD_S <= gdb.BATCH_SIMLONG_MAX_JOB_S


def test_batch_hosts_judges_a_request_against_its_own_profiles_ceiling():
    """`ceiling_s` is the selected image profile's, never always the default's."""
    timeout = gdb.BATCH_SIMLONG_MAX_JOB_S - gdb.BATCH_JOB_OVERHEAD_S
    # One unit at the `simlong` limit fits `simlong` exactly (the ceiling is inclusive)
    # and is refused under the default profile, where no sharding rescues it.
    assert gdb.batch_hosts(72, timeout, gdb.BATCH_SIMLONG_MAX_JOB_S) == 72
    with pytest.raises(ValueError, match="no remote.hosts value fits"):
        gdb.batch_hosts(72, timeout)
    # The longer ceiling is consulted, not merely permissive: eight units at 1740 s
    # each are two per default-profile job and four per `simlong` job.
    assert gdb.batch_hosts(8, 1740) == 4
    assert gdb.batch_hosts(8, 1740, gdb.BATCH_SIMLONG_MAX_JOB_S) == 2


def test_batch_hosts_refuses_a_timeout_no_sharding_can_rescue():
    with pytest.raises(ValueError, match="no remote.hosts value fits"):
        gdb.batch_hosts(10, gdb.BATCH_MAX_JOB_S)


def test_batch_hosts_fits_a_bound_equal_to_the_ceiling_in_one_job():
    """The ceiling is inclusive: two units whose bound equals it share one host."""
    timeout = (gdb.BATCH_MAX_JOB_S - gdb.BATCH_JOB_OVERHEAD_S) / 2
    assert gdb.batch_hosts(2, timeout) == 1
    assert gdb.batch_hosts(3, timeout) == 2


@pytest.mark.parametrize("timeout", [0, -60])
def test_batch_hosts_refuses_a_nonpositive_timeout(timeout):
    """Zero or negative seconds per unit gives a job no finite capacity (issue #279)."""
    with pytest.raises(ValueError, match="per_unit_timeout_s must be positive"):
        gdb.batch_hosts(10, timeout)


def test_the_matched_request_carries_the_matrix_and_the_bare_one_stays_nominal():
    """The matched bench is the PVT-matrix bench (issue #173); the bare deck's
    figures are not comparable with it (its harmonic terminations differ), so it
    stays a one-cell request and evidences no judged row."""
    bare, match = gdb.psat_request("bare"), gdb.psat_request("match")
    assert bare["remote"]["hosts"] == gdb.batch_hosts(
        len(gdb.drive_grid_dbm()), gdb.PSAT_BARE_TIMEOUT_S, gdb.BATCH_SIMLONG_MAX_JOB_S)
    n_units = gdb.pvt_cell_count() * len(gdb.drive_grid_match_dbm())
    assert match["remote"]["hosts"] == gdb.batch_hosts(n_units, gdb.PSAT_MATCH_TIMEOUT_S)
    # Bare: one corner per drive point, at the one nominal cell.
    grid = gdb.drive_grid_dbm()
    assert [p["name"] for p in bare["corners"]["process"]] == [gdb.PROCESS_NOM]
    assert bare["corners"]["temperature_c"] == [gdb.TEMP_NOM_C]
    assert len(bare["corners"]["supply_v"]["vamp"]) == len(grid)
    assert set(bare["corners"]["supply_v"]["vcc"]) == {gdb.VCC_NOM_V}
    # Match: the declared sections x temperatures, and the drive grid crossed
    # with the supply points as parallel per-index lists (klt sweeps multiple
    # supply keys together by index -- the crossing cannot be two keys).
    axis = match["corners"]["supply_v"]
    assert [p["name"] for p in match["corners"]["process"]] == list(gdb.PVT_PROCESS_SECTIONS)
    assert match["corners"]["temperature_c"] == list(gdb.PVT_TEMP_C)
    assert len(axis["vamp"]) == len(axis["vcc"]) == len(gdb.drive_grid_match_dbm()) * len(gdb.PVT_VCC_V)
    # Every supply point carries the whole drive sweep exactly once.
    for vcc in gdb.PVT_VCC_V:
        drives = [round(p, 9) for p in (gdb.amp_v(p) for p in gdb.drive_grid_match_dbm())]
        got = [v for v, c in zip(axis["vamp"], axis["vcc"]) if c == vcc]
        assert got == drives
    # The host rule's capacity wait rides on every grid request.
    for req in (bare, match):
        assert req["batch"]["capacity_wait_s"] == 600
    assert match["netlist"] == "psat_sweep_match.spice"
    assert match["options"]["timeout_s"] == gdb.PSAT_MATCH_TIMEOUT_S


def test_the_bare_request_runs_on_simlong():
    """The bare sweep's per-job bound only fits under `simlong`, so the request
    must select that profile (#202).

    `klt` bounds a job at `timeout_s x units + overhead` against the selected
    image profile's ceiling and kills it there; a request that packed this many
    units without the profile would be warned and then lose a killed job's units.
    """
    bare = gdb.psat_request("bare")
    assert bare["options"]["timeout_s"] == gdb.PSAT_BARE_TIMEOUT_S
    assert bare["batch"]["image_profile"] == "simlong" == gdb.PSAT_BARE_IMAGE_PROFILE
    assert gdb.BATCH_SIMLONG_MAX_JOB_S > gdb.BATCH_MAX_JOB_S
    largest = -(-len(bare["corners"]["supply_v"]["vamp"]) // bare["remote"]["hosts"])
    bound = largest * gdb.PSAT_BARE_TIMEOUT_S + gdb.BATCH_JOB_OVERHEAD_S
    assert gdb.BATCH_MAX_JOB_S < bound <= gdb.BATCH_SIMLONG_MAX_JOB_S
    # The matched request, whose 300 s fits the default profile, is left on it.
    assert "image_profile" not in gdb.psat_request("match")["batch"]


def test_every_psat_request_is_the_same_transient_stated_once():
    """Issue #399: the bare sweep, the matched sweep and the P1dB probe are one
    per-unit transient, so the analysis and the captured waveforms are stated
    once and cannot drift apart between the bare and the matched requests. Only
    each request's own per-unit bound differs: the bare sweep's is 480 s on
    `simlong`, packed into six jobs (#202)."""
    bare, match, probe = (gdb.psat_request("bare"), gdb.psat_request("match"),
                          gdb.p1dbref_probe_request())
    assert bare["analysis"] == match["analysis"] == probe["analysis"]
    capture = {k: v for k, v in bare["options"].items() if k != "timeout_s"}
    for req in (match, probe):
        assert {k: v for k, v in req["options"].items() if k != "timeout_s"} == capture
    # ...and that one capture is the netlist-mode waveform set, on the PDK passives
    assert capture == {"keep_artifacts": True, "waveforms": True, "capture_only": True,
                       "save_mode": "netlist", "osdi_preload": [gdb.bench_gen.OSDI_R3_CMC]}
    assert bare["options"]["timeout_s"] == gdb.PSAT_BARE_TIMEOUT_S == 480
    assert match["options"]["timeout_s"] == probe["options"]["timeout_s"] == 300
    assert bare["remote"] == {"hosts": 6}


def test_all_three_psat_requests_go_through_the_one_transient_builder(monkeypatch):
    """A request assembled anywhere else could carry its own analysis or capture
    options, which is the divergence #399 removed."""
    calls = []
    monkeypatch.setattr(gdb, "_psat_tran_request",
                        lambda *a, **kw: calls.append((a, kw)) or "built")
    assert gdb.psat_request("bare") == gdb.psat_request("match") == "built"
    assert gdb.p1dbref_probe_request() == "built"
    assert len(calls) == 3


# --- The PVT corner matrix (issue #173) -----------------------------------
#
# The matrix is THE declaration: the requests' axes, the two committed
# `klt corner-matrix` files and the records' cell counts all derive from
# PVT_PROCESS_SECTIONS x PVT_TEMP_C x PVT_VCC_V. These tests pin the cell
# count, the crossing, and the crossed unit count each drive-crossed request's
# sharding is derived from. Distinct corner ids are klt's own invariant at the
# pinned 0.10.0: it spells supply values losslessly and refuses a duplicated id
# at the runners' `--dry-run`, and the generator holds no screen for it. No
# simulator or PDK.

def test_the_declared_matrix_is_27_cells_at_nominal_plus_minus_10pct():
    assert gdb.PVT_PROCESS_SECTIONS == ("hbt_typ", "hbt_bcs", "hbt_wcs")
    assert gdb.PVT_TEMP_C == (-40.0, 27.0, 125.0)
    assert gdb.PVT_VCC_V == (0.72, 0.8, 0.88)
    assert gdb.VCC_NOM_V in gdb.PVT_VCC_V
    assert gdb.pvt_cell_count() == 27


def test_the_committed_matrix_files_are_the_declaration():
    import json
    pvt = json.load(open(os.path.join(REPO, gdb.PVT_MATRIX_REL)))
    psat = json.load(open(os.path.join(REPO, gdb.PSAT_MATCH_MATRIX_REL)))
    assert pvt["process"] == list(gdb.PVT_PROCESS_SECTIONS)
    assert pvt["temperature_c"] == list(gdb.PVT_TEMP_C)
    assert pvt["supply_v"] == {"vcc": list(gdb.PVT_VCC_V)}
    # The psat file is the same cells crossed with the drive grid: the same
    # (vamp, vcc) pairs the request carries, cell for cell.
    axis = psat["supply_v"]
    assert len(axis["vamp"]) == len(axis["vcc"])
    req = gdb.psat_request("match")["corners"]["supply_v"]
    assert axis == req
    assert set(axis["vcc"]) == set(gdb.PVT_VCC_V)
    for vcc in gdb.PVT_VCC_V:
        assert sum(1 for c in axis["vcc"] if c == vcc) == len(gdb.drive_grid_match_dbm())


def test_the_ac_requests_declare_the_same_matrix():
    for req in (gdb.ac_gain_request(), gdb.ac_stability_request()):
        assert [p["name"] for p in req["corners"]["process"]] == list(gdb.PVT_PROCESS_SECTIONS)
        assert req["corners"]["temperature_c"] == list(gdb.PVT_TEMP_C)
        assert req["corners"]["supply_v"] == {"vcc": list(gdb.PVT_VCC_V)}
        # 27 units at 300 s need more than one ceiling-sized job: the request
        # says how many shards, the same way the psat bench does.
        assert req["remote"]["hosts"] == gdb.batch_hosts(27, gdb.AC_TIMEOUT_S)
        assert req["batch"]["capacity_wait_s"] == 600


def test_the_matched_request_shards_every_crossed_unit():
    """One unit per (cell, drive) pair -- 27 x 106 = 2862 -- and `remote.hosts`
    follows that count through `batch_hosts`, it is never typed."""
    grid = gdb.drive_grid_match_dbm()
    assert len(grid) == 106
    assert gdb.psat_request("match")["remote"]["hosts"] == gdb.batch_hosts(
        gdb.pvt_cell_count() * len(grid), gdb.PSAT_MATCH_TIMEOUT_S)


def test_the_corner_id_mirror_matches_klts_format():
    """The mirror follows the pinned 0.10.0 spelling (klayout-tools#5870): a
    supply value is `.3f` when that spelling round-trips and at full precision
    otherwise, so two values inside one millivolt keep distinct ids. The first
    id is the one `klt sim --dry-run` gives the committed request's first unit."""
    assert gdb.klt_corner_id("hbt_typ", {"vamp": 0.010023745, "vcc": 0.8}, 27) \
        == "hbt_typ/vamp=0.010023745_vcc=0.800V/27C"
    assert gdb.klt_corner_id("hbt_typ", {"vamp": 2.0, "vcc": 0.88}, -40) \
        == "hbt_typ/vamp=2.000_vcc=0.880V/-40C"
    assert gdb.klt_corner_id("hbt_typ", {"vcc": 0.72}, 125) == "hbt_typ/0.720V/125C"
    assert gdb.klt_corner_id("hbt_typ", {}, 27) == "hbt_typ/novdd/27C"
    close = {gdb.klt_corner_id("hbt_typ", {"vamp": v, "vcc": 0.8}, 27)
             for v in (0.01001, 0.01002)}
    assert close == {"hbt_typ/vamp=0.01001_vcc=0.800V/27C",
                     "hbt_typ/vamp=0.01002_vcc=0.800V/27C"}


def test_the_committed_grids_repeat_no_supply_point():
    """With lossless spelling two units share a corner id only when their
    supply values are equal -- the one collision the pinned klt still refuses,
    at `--dry-run`. Neither committed drive-crossed axis repeats a (vamp, vcc)
    pair, so both dry runs expand every declared unit."""
    for req in (gdb.psat_request("match"), gdb.p1dbref_probe_request()):
        axis = req["corners"]["supply_v"]
        pairs = list(zip(axis["vamp"], axis["vcc"]))
        assert len(set(pairs)) == len(pairs)


def test_outputs_emits_the_matrix_files():
    assert gdb.PVT_MATRIX_REL in gdb.outputs()
    assert gdb.PSAT_MATCH_MATRIX_REL in gdb.outputs()


# --- The P1dB linear-reference probe (issue #192) ---------------------------
#
# The spec's Output P1dB row takes its reference gain from "the linear region of
# the same sweep (drive >= 20 dB below the compressing level)". The committed
# matched grid does not reach that region: its bottom (-36.0 dBm available) was
# set by the 3-decimal corner-id encoding of the klt 0.9.0 client it was built
# on (the pinned 0.10.0 spells supply values losslessly; extending the grid is
# a separate decision), and every cell's compression is only ~8-16 dB above
# that bottom. The probe is the separate bench that measures the region the
# grid does not.


def test_the_reference_probe_grid_reaches_below_the_20dB_reference_line():
    """Compression only ever happens in the fine-stepped region (the coarse tail
    exists to be linear), so 20 dB below the fine region's start bounds how low
    the reference measurement must go for EVERY cell."""
    grid = gdb.P1DBREF_PROBE_GRID_DBM
    assert grid[0] <= gdb.PSAT_MATCH_COARSE_TOP_DBM - 20.0
    # uniform 4 dB spacing: the probe's committed grid, set while 2 dB still
    # collided below -44 dBm available at the 0.9.0 encoding
    steps = {round(b - a, 6) for a, b in zip(grid, grid[1:])}
    assert steps == {4.0}
    # the top probe point IS the committed grid's bottom: the probe bridges the
    # committed reference points instead of floating free of them
    assert grid[-1] == gdb.drive_grid_match_dbm()[0]


def test_the_reference_probe_request_rides_the_committed_matched_deck():
    req = gdb.p1dbref_probe_request()
    # 27 cells x 6 probe drives: every declared cell is probed at every probe
    # drive, and the sharding follows that crossed count
    n_units = gdb.pvt_cell_count() * len(gdb.P1DBREF_PROBE_GRID_DBM)
    assert n_units == 162
    # same committed deck the matrix bench uses (the probe changes NO bench
    # fact: load, terminations and extraction nodes are the matched bench's)
    assert req["netlist"] == "psat_sweep_match.spice"
    match = gdb.psat_request("match")
    assert req["analysis"] == match["analysis"]
    assert req["options"] == match["options"]
    assert req["remote"]["hosts"] == gdb.batch_hosts(n_units, gdb.PSAT_MATCH_TIMEOUT_S)
    assert req["batch"]["capacity_wait_s"] == 600
    axis = req["corners"]["supply_v"]
    assert [p["name"] for p in req["corners"]["process"]] == list(gdb.PVT_PROCESS_SECTIONS)
    assert req["corners"]["temperature_c"] == list(gdb.PVT_TEMP_C)
    assert len(axis["vamp"]) == len(axis["vcc"]) == len(gdb.P1DBREF_PROBE_GRID_DBM) * len(gdb.PVT_VCC_V)
    for vcc in gdb.PVT_VCC_V:
        got = [round(p, 9) for p in (gdb.amp_v(p) for p in gdb.P1DBREF_PROBE_GRID_DBM)]
        have = [v for v, c in zip(axis["vamp"], axis["vcc"]) if c == vcc]
        assert have == got


def test_outputs_emits_the_reference_probe_request():
    assert gdb.P1DBREF_PROBE_REQUEST_REL in gdb.outputs()


# --- The public deck helpers the Monte Carlo pilot shares (issue #267) -----


def test_dut_header_stamps_the_requested_generator():
    """`dut_header(generator=...)` names the file that really writes the deck.

    `sim/mc-pilot/mc_op.spice` is written by `gen_mc_pilot.py` out of this
    module's header and DUT block. Before the `generator` argument the pilot
    spliced its own name into line 2 by index, one line above the DUT sha256
    line, so a line inserted in the header would have been clobbered instead.
    """
    default = gdb.dut_header("A title", ["a line"])
    assert default.splitlines()[1] == \
        "* GENERATED by sim/lib/gen_dut_benches.py -- do not edit; rerun it."
    pilot = gdb.dut_header("A title", ["a line"],
                           generator="sim/mc-pilot/gen_mc_pilot.py")
    assert pilot.splitlines()[1] == \
        "* GENERATED by sim/mc-pilot/gen_mc_pilot.py -- do not edit; rerun it."
    assert pilot.splitlines()[0] == default.splitlines()[0]
    assert pilot.splitlines()[2:] == default.splitlines()[2:]
    assert pilot.endswith("\n")


def test_ac_options_take_the_timeout_and_keep_the_committed_key_order():
    """The pilot overrides only `timeout_s`; the key order is the committed JSON's."""
    keys = ["timeout_s", "keep_artifacts", "waveforms", "capture_only",
            "complex_vectors", "save_vectors"]
    assert list(gdb.ac_options()) == keys
    assert gdb.ac_options()["timeout_s"] == gdb.AC_TIMEOUT_S
    pilot = gdb.ac_options(timeout_s=120)
    assert list(pilot) == keys
    assert pilot["timeout_s"] == 120
    without_timeout = {k: v for k, v in gdb.ac_options().items() if k != "timeout_s"}
    assert {k: v for k, v in pilot.items() if k != "timeout_s"} == without_timeout


def test_ac_gain_request_is_built_from_ac_gain_analysis(monkeypatch):
    """`ac_gain_analysis()` is the one definition of the AC-gain sweep."""
    sentinel = {"kind": "ac", "args": "lin 3 1e9 2e9"}
    monkeypatch.setattr(gdb, "ac_gain_analysis", lambda: dict(sentinel))
    assert gdb.ac_gain_request()["analysis"] == sentinel
    assert gdb.ac_stability_request()["analysis"] != sentinel


# --- shunt branches come from the measured DUT, never the live netlist -------

def _without_shunts(text):
    return "\n".join(ln for ln in text.splitlines()
                     if not ln.startswith(("Rsho ", "Rdchoke "))) + "\n"


@pytest.mark.parametrize("variant", ["bare", "match"])
def test_psat_bench_of_a_deck_without_shunts_has_no_shunt_terms(variant):
    bench = gdb.psat_bench(variant, text=_without_shunts(gdb.netlist_text()))
    assert bench["rdchoke_ohm"] is None and bench["rsho_ohm"] is None
    assert "Rdchoke" not in bench["ic_formula_md"]
    assert "Rsho" not in bench["ic_formula_md"]


def test_archived_network_replay_ignores_the_live_shunts(monkeypatch):
    net = gdb.match_network()
    del net["shunts"]
    before = gdb.match_load_facts(net)
    z = {r.label: r for r in gdb.match_impedances(net)}["3 f0"]
    assert z.z_rfout == z.z_external
    assert z.z_coll == pytest.approx(z.z_coll_target, rel=1e-12)
    live = gdb.netlist_text().replace("Rsho RFOUT GND 1k", "Rsho RFOUT GND 5")
    monkeypatch.setattr(gdb, "netlist_text", lambda: live)
    assert gdb.match_load_facts(net) == before


def test_recorded_shunts_reproduce_after_the_live_shunts_change(monkeypatch):
    net = gdb.match_network()
    before = gdb.match_load_facts(net)
    live = gdb.netlist_text().replace("Rsho RFOUT GND 1k", "Rsho RFOUT GND 5")
    monkeypatch.setattr(gdb, "netlist_text", lambda: live)
    assert gdb.match_load_facts(net) == before
