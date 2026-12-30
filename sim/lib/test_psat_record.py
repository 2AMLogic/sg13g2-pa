"""`psat_record.py` reduces the deck it was told to, through that deck's own nodes.

The psat bench has two variants (issue #116): the default `bare` deck, which drives a
flat 50 ohm from `RFOUT`, and `match`, which puts an ideal off-chip L-section between
`RFOUT` and that load. They do not differ only in a filename -- the matched deck moves
BOTH extraction nodes:

* **`P_out`/H2/H3.** In the bare deck `Vlsense` is a 0 V source directly on `out`, so
  `v(out) * i(vlsense)` is the load power. With a network in between, `v(out)` and the
  load current are at different nodes and their product is not a power at all.
* **Per-device `I_C`.** `stress()` sums the currents entering COLL through Lchoke
  and Rdchoke, subtracts the external boundary and Rsho currents, and divides
  by the number of devices. In the matched bench the boundary current includes
  current diverted through Cmatch before the load.

Neither failure raises anything, so the tests below are what catch them: the synthetic
waveform deliberately gives every candidate trace a DIFFERENT amplitude, so a record
reduced through the wrong node produces a different number rather than the same one.
No simulator or PDK is needed.
"""
import contextlib
import io
import json
import math
import os
from pathlib import Path
import re
import sys

import numpy as np
import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import gen_dut_benches as gdb  # noqa: E402
from provenance import sha  # noqa: E402
from script_loader import load_script  # noqa: E402

MATCH_DECK_HASH = "sha256:" + sha(os.path.join(REPO, "sim/psat-sweep/psat_sweep_match.spice"))


PSAT = load_script("_psat_record_e2e", "sim/psat-sweep/psat_record.py")

# A steady sinusoid, long enough and fine enough for rf_extract (>= 100 periods,
# step <= T/200). Amplitudes are deliberately all different -- see the module docstring.
F0 = gdb.F0_HZ
N_PER = 120
PER_STEP = 400
V_OUT_A = 2.0          # v(out), the chip-boundary voltage (bare deck's load node)
V_OUTL_A = 1.2         # v(outl), the 50 ohm resistor's own node (matched deck)
I_LOAD_A = 0.030       # i(vlsense), the load current
I_BOUND_A = 0.080      # i(vbsense), the chip-boundary current -- distinctly larger
I_CHOKE = 0.200        # i(l.xdut.lchoke), the DC feed
VCC = gdb.VCC_NOM_V
I_VCC = -0.210         # ngspice sign: delivered = -i(vcc)


def _waveform(path, *, v_out=V_OUT_A, v_outl=V_OUTL_A, v_in=0.1,
              tj_key="v(xdut.xq1.t)", tj_rise=0.6, h3_ratio=0.0):
    """A settled steady-state trace carrying every node both variants may ask for.

    ``tj_key``/``tj_rise`` put the representative device's temperature rise on
    whatever trace the bench declares (issue #305); the default is the committed
    DUT's, the first array device's self-heating node. ``h3_ratio`` adds a 3rd
    harmonic of that amplitude ratio to the load's own voltage and current
    (issue #386), so the extracted H3 is 20 log10(ratio) dBc and H2 stays None.
    """
    n = N_PER * PER_STEP + 1
    t = np.arange(n) / (F0 * PER_STEP)
    s = np.sin(2 * math.pi * F0 * t)
    load = s + h3_ratio * np.sin(2 * math.pi * 3 * F0 * t)
    traces = {
        "v(out)": v_out * load,
        "v(outl)": v_outl * load,
        "v(in)": v_in * s,
        "v(vcc)": np.full(n, VCC),
        "v(amp)": np.full(n, 1.0),
        "i(vbsense)": I_BOUND_A * s,
        "i(vlsense)": I_LOAD_A * load,
        "i(vcc)": np.full(n, I_VCC),
        "i(bs)": -0.002 * s,
        "i(l.xdut.lchoke)": np.full(n, I_CHOKE),
        "v(xdut.coll)": VCC + 0.5 * s,
        "v(xdut.vb)": np.full(n, 0.85),
        tj_key: np.full(n, tj_rise),
    }
    names = ["time"] + list(traces)
    cols = [t] + list(traces.values())
    doc = {"variables": [{"name": nm} for nm in names],
           "points": np.column_stack(cols).tolist()}
    with open(path, "w") as fh:
        json.dump(doc, fh)
    return traces


def _snapshot(tmp_path, variant, edit):
    """A run whose measured deck is the committed one passed through ``edit``."""
    name = gdb.psat_bench_name(variant) + ".spice"
    inputs = Path(tmp_path) / "inputs"
    inputs.mkdir()
    (inputs / name).write_text(edit((Path(REPO) / "sim/psat-sweep" / name).read_text()))


def _run_psat(report, rep_path, out_json, variant="match", rid="rid"):
    """Write ``report`` to ``rep_path`` and run psat_record.main; returns (rc, stdout).

    A report that names no deck hash is given the committed deck's, as klt would."""
    env = report.setdefault("environment", {})
    if (variant in gdb.PSAT_VARIANTS and "netlist_sha256" not in env
            and "provenance" not in report):
        name = gdb.psat_bench_name(variant) + ".spice"
        deck = os.path.join(os.path.dirname(rep_path), "inputs", name)
        if not os.path.exists(deck):
            deck = os.path.join(REPO, "sim/psat-sweep", name)
        env["netlist_sha256"] = sha(deck)
    with open(rep_path, "w") as fh:
        json.dump(report, fh)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = PSAT.main(["psat_record.py", variant, rid, "deadbee", "0",
                        "klt 0.9.1", "ngspice-47", rep_path, out_json])
    return rc, buf.getvalue()


def _render(tmp_path, variant, remote="n/a", model_env=None, **wave):
    """Run psat_record.main for one variant; returns (markdown, json).

    ``**wave`` is forwarded to `_waveform`, so a test can move a trace."""
    wav = os.path.join(tmp_path, "waveform.raw.json")
    _waveform(wav, **wave)
    report = {
        "environment": {"backend": "test", "remote": remote, **(model_env or {})},
        "corners": [{
            "corner_id": "hbt_typ/vamp=1.000_vcc=0.800V/27C", "status": "pass",
            "supply_v": {"vamp": 1.0, "vcc": VCC}, "temperature_c": 27,
            "artifacts": {"waveform": wav},
        }],
    }
    rep_path = os.path.join(tmp_path, "report.json")
    out_json = os.path.join(tmp_path, f"rec-{variant}.json")
    rc, md = _run_psat(report, rep_path, out_json, variant, f"id-{variant}")
    # One point only, so reduce_sweep cannot find a linear region; the record still
    # renders (with `Reduction refused`) and the per-point and stress tables are what
    # these tests read.
    assert rc == 0
    return md, json.load(open(out_json))


@pytest.mark.parametrize("hashes", ["absent", "disagree", "unknown"])
def test_an_unverified_deck_is_refused_rather_than_read_from_the_checkout(tmp_path, hashes):
    """The KCL branches come from the measured deck; without it there is no I_C."""
    wav = str(tmp_path / "waveform.raw.json")
    _waveform(wav)
    good = sha(os.path.join(REPO, "sim/psat-sweep/psat_sweep.spice"))
    env, extra = {"netlist_sha256": "0" * 64}, {}
    if hashes == "absent":
        env, extra = {}, {"provenance": {}}
    elif hashes == "disagree":
        extra = {"provenance": {"input": {"content_hash": "sha256:" + good}}}
    report = {"environment": env, "corners": [], **extra}
    out_json = tmp_path / "rec.json"
    rc, md = _run_psat(report, str(tmp_path / "report.json"), str(out_json), "bare")
    assert rc == 2 and md == "" and not out_json.exists()


def test_the_bare_record_states_both_termination_planes(tmp_path):
    md, _doc = _render(str(tmp_path), "bare")
    assert "ideal 50 ohm at 2 f0 and 3 f0" in md
    assert "`RFOUT` pad sees **47.62 ohm**" in md


# --- the node that carries per-device I_C (AC 10) --------------------------


@pytest.mark.parametrize("variant,sense_amp", [("bare", I_LOAD_A), ("match", I_BOUND_A)])
def test_ic_is_taken_from_the_variants_own_boundary_trace(tmp_path, variant, sense_amp):
    """`(i(Lchoke) + (v(VCC)-v(COLL))/Rdchoke - <boundary> - v(RFOUT)/Rsho) / N_UNITS`.

    The bias-feed damping resistor `Rdchoke` hangs on `COLL` (issue #172), so KCL
    there closes through its branch current too; it is derived from the saved
    node pair rather than an extra saved vector, as `(v(VCC)-v(COLL))/Rdchoke`. `Rsho` (RFOUT to GND) takes
    `v(RFOUT)/Rsho` of Cblock's current before the boundary. In the synthetic trace the
    Rdchoke term is `-0.5/Rdchoke * sin(...)` and the Rsho term `V_OUT_A/Rsho * sin(...)`,
    both in phase with the boundary current, so the negative crest is the I_C peak -- and it is NOT the
    other variant's node that is read.
    """
    _md, doc = _render(str(tmp_path), variant)
    st = doc["points"][0]["stress"]
    rd_term = (0.5) / gdb.psat_bench(variant)["rdchoke_ohm"]
    rs_term = V_OUT_A / gdb.psat_bench(variant)["rsho_ohm"]
    want = (I_CHOKE + sense_amp + rd_term + rs_term) / gdb.output_array()[0]
    assert st["ic_pk_a"] == pytest.approx(want, rel=1e-6)
    # ...and it is NOT what the other variant's node would have given. This is the
    # assertion that fails if the matched deck's I_C silently keeps using the load branch.
    other = (I_CHOKE + (I_BOUND_A if variant == "bare" else I_LOAD_A) + rd_term + rs_term) / gdb.output_array()[0]
    assert st["ic_pk_a"] != pytest.approx(other, rel=1e-3)
    # ...and a reducer that forgot the Rdchoke branch entirely (the pre-#172 KCL)
    # gives a different peak; this is the assertion that fails if `stress()` stops
    # closing KCL through the bias-feed damping resistor.
    stale = (I_CHOKE + sense_amp - rd_term) / gdb.output_array()[0]   # the wrong-sign Rdchoke, no Rsho
    assert st["ic_pk_a"] != pytest.approx(stale, rel=1e-3)


# --- the node that carries P_out and the harmonics ------------------------


@pytest.mark.parametrize("variant,v_amp", [("bare", V_OUT_A), ("match", V_OUTL_A)])
def test_p_out_is_extracted_from_the_variants_own_load_node(tmp_path, variant, v_amp):
    """P_out = <V, I> at the LOAD. The matched deck's V is the resistor's, not RFOUT's."""
    _md, doc = _render(str(tmp_path), variant)
    # Fundamental power of two co-phase sinusoids: A_v * A_i / 2.
    assert doc["points"][0]["p_out_w"] == pytest.approx(v_amp * I_LOAD_A / 2, rel=1e-6)


def test_an_unknown_variant_is_refused_rather_than_defaulted(tmp_path):
    with pytest.raises(ValueError, match="unknown psat variant"):
        _render(str(tmp_path), "matched")


# --- the prose the record must and must not carry -------------------------


COMMITTED_BARE = os.path.join(
    REPO, "sim/psat-sweep/records/20261107-125209-93cf5ae.md")


def test_the_bare_records_load_and_terminations_line_has_not_moved(tmp_path):
    """Formatting it from the bench must render the committed wording byte-for-byte.

    `20261107-125209-93cf5ae.md` is append-only evidence and is never re-rendered, so
    this compares against its committed line rather than retyping the sentence.
    """
    # That run's DUT had neither board shunt.
    _snapshot(tmp_path, "bare", lambda text: re.sub(r"(?m)^(Rsho|Rdchoke) .*\n", "", text))
    md, _doc = _render(str(tmp_path), "bare")
    committed = [ln for ln in open(COMMITTED_BARE).read().splitlines()
                 if ln.startswith("- Load:")]
    assert len(committed) == 1
    assert [ln for ln in md.splitlines() if ln.startswith("- Load:")] == committed


def test_the_bare_record_still_names_its_own_deck(tmp_path):
    md, _doc = _render(str(tmp_path), "bare")
    assert "Bench `sim/psat-sweep/psat_sweep.spice`" in md
    assert "psat_sweep_match" not in md
    # ...and does not grow the matched record's sections.
    assert "## Output network and the chip boundary" not in md


def test_the_matched_record_states_the_terminations_and_refuses_the_comparison(tmp_path):
    """AC 8."""
    md, _doc = _render(str(tmp_path), "match")
    net = gdb.match_network()
    assert "Bench `sim/psat-sweep/psat_sweep_match.spice`" in md
    # It must NOT claim the labelled ideal-50-ohm default.
    assert "(the default, labelled; a flat resistor)" not in md
    assert "no longer the labelled ideal-50-ohm" in md
    # Both impedances, at f0 / 2 f0 / 3 f0, at BOTH nodes.
    assert "Into the network at `RFOUT`" in md and "Seen by `COLL` through `Cblock`" in md
    for r in gdb.match_impedances(net):
        for z in (r.z_external, r.z_coll_target, r.z_rfout, r.z_coll):
            assert f"{z.real:.3f} {z.imag:+.3f}j ohm" in md
    # And the explicit refusal to compare with the bare record.
    assert "20261107-125209-93cf5ae" in md
    assert "are not compared" in md
    assert "not** presented as an improvement" in md
    assert "different benches, not two measurements of one quantity" in md


def test_the_matched_record_names_the_nominal_cell_from_the_bench(tmp_path, monkeypatch):
    monkeypatch.setattr(gdb, "PROCESS_NOM", "hbt_wcs")
    monkeypatch.setattr(gdb, "TEMP_NOM_C", -40)
    monkeypatch.setattr(gdb, "VCC_NOM_V", 0.7)
    md, _doc = _render(tmp_path, "match")
    assert "it is one cell (`hbt_wcs`, -40 C, Vcc 0.7 V)" in md


def test_the_matched_record_states_the_chip_boundary_and_the_ideality(tmp_path):
    """AC 3 and AC 11."""
    models = {"netlist_sha256": MATCH_DECK_HASH.removeprefix("sha256:"), "corner_section_libs": [
        {"name": name} for name in ("cornerHBT.lib", "cornerCAP.lib", "cornerRES.lib")]}
    md, _doc = _render(str(tmp_path), "match", model_env=models)
    assert "chip boundary is `RFOUT`" in md
    # which elements are on which side: the choke ideal, the capacitors PDK devices (DR 0008)
    assert "`Cblock` and `Cin` are on the die" in md
    assert "board supplies `Lchoke` (ideal)" in md
    assert "four stabilisation resistors are on the board" in md
    assert "`cornerCAP.lib`" in md and "`cornerRES.lib`" in md
    assert "`Vbsense`, `Lmatch`" in md
    assert "decision record 0008" in md and "`cap_cmim`, `rppd`" in md
    assert "through **ideal passives" not in md
    assert "ideal and lossless" in md.lower()
    assert "no inductor model is used" in md.lower()
    assert "DR 0001 D-1" in md
    assert "Fallback" in md and "unevidenced" in md
    assert "not counted as the chip's" in md
    assert "not a pass/fail claim" in md.lower()


@pytest.mark.parametrize("variant,run", [
    ("bare", "20261124-113714-1e34f506"), ("match", "20261114-034225-54cb27b-match")])
def test_nominal_psat_replay_describes_the_recorded_ideal_passives(tmp_path, variant, run):
    report = Path(REPO) / "sim/psat-sweep/corners" / run / (gdb.psat_bench_name(variant) + ".report.json")
    md, record = _render(tmp_path, variant, model_env=json.loads(report.read_text())["environment"])
    if variant == "match":
        assert record["output_network"]["cblock_f"] == pytest.approx(100e-12, abs=1e-18)
    assert "ideal capacitor and resistor cards" in md
    assert "`cornerHBT.lib`" in md and "cornerCAP.lib" not in md
    assert "PDK devices" not in md


def test_the_matched_record_derives_ropt_and_cites_the_load_line_row(tmp_path):
    """AC 2: the number and its provenance, not a pasted constant."""
    md, doc = _render(str(tmp_path), "match")
    net = gdb.match_network()
    assert f"collector design target Ropt = {net['ropt_ohm']:.4f} ohm" in md
    assert net["loadline_record"] in md
    assert "swing_mode saturated" in md
    # It says, in the record, that the recommended array's figure was not used.
    assert "2.5157" in md and "106-Nx" in md
    # The derivation is carried in the JSON too, so the record is checkable.
    assert doc["output_network"]["ropt_ohm"] == pytest.approx(net["ropt_ohm"], rel=1e-12)
    assert doc["variant"] == "match"
    assert doc["bench"] == "psat_sweep_match"
    # The choke is described by what the arithmetic covers, not by a reactance
    # copied from the original design point (issue #187).
    assert "actual collector load includes the DUT shunts" in md
    assert "issue #116" in md.lower()
    assert "+j1534" not in md and "0.12 %" not in md


# --- every `Tj max C` column carries DR 0004's label, from one source (issue #237) --
#
# `stress()` takes Tj as the max of `ambient + v(x<inst>.t)` over the extraction
# window on both nominal variants exactly as in the matrix, so all three record
# paths carry the same scope statement and `_tj_scope_md` is its only source.

TJ_LABEL = "**self-heating unverified (transient peak and settling)**"
DR_0004 = "spec/decision-records/0004-discharge-q4-thermal-node-check.md"
NOMINAL_TJ_WHAT = "The `Tj max C` column below"
MATRIX_TJ_WHAT = ("The `Tj max C` column above and each cell's \"Worst stress\" "
                  "bullet under Per-cell detail")


def _assert_tj_scope(md, what):
    """The record carries DR 0004's statement once, as `_tj_scope_md` renders it."""
    assert md.count(TJ_LABEL) == 1
    assert DR_0004 in md
    assert "\n".join(PSAT._tj_scope_md(what)) in md


def test_the_tj_scope_statement_has_one_source():
    """The statement is written once, in `_tj_scope_md`; no record path keeps an
    inline copy that could drift from it (issue #237)."""
    src = Path(PSAT.__file__).read_text(encoding="utf-8")
    assert src.count("def _tj_scope_md(") == 1
    assert src.count("What is **not** checked") == 1


def test_the_matched_record_states_the_tj_check_and_its_scope(tmp_path):
    """AC (#115, DR 0004): the node is checked at DC; the transient `Tj` peak is not.

    `Tj max C` is the maximum of a transient waveform, which the known-answer check's
    `op` analysis cannot cover, so the record must carry DR 0004's successor label for
    it and must not tell the reader to read the column as checked."""
    md, _doc = _render(str(tmp_path), "match")
    _assert_tj_scope(md, NOMINAL_TJ_WHAT)
    stress_block = md.split("## Device stress", 1)[1].split("| Pavail dBm | Vce", 1)[0]
    assert "\n".join(PSAT._tj_scope_md(NOMINAL_TJ_WHAT)) in stress_block
    assert "#115" in md
    assert "known-answer checked" in md
    assert "`sim/known-answer-thermal/`" in md
    assert "20261114-205927-00b692a" in md   # the record that licensed the wording
    assert "v(x<inst>.t)" in md              # the node this record actually reads
    assert "Tj max C" in md                  # the column it qualifies is still there
    assert "known-answer checked at DC" in md
    assert "DC `rth` network" in md
    assert "device-to-node power path" in md
    assert "is the node the check drove" in md
    assert "**thermal-node verified (DC)**" in md
    assert "`cth`" in md
    assert "peak of a transient" in md
    assert "settling" in md
    assert "as checked within that scope" not in md
    assert "Read the `Tj` column as checked" not in md


def test_the_bare_record_carries_the_tj_scope_statement_too(tmp_path):
    """Issue #237: `stress()` takes Tj the same way on the bare deck, and that deck's
    thermal node is the same `v(xdut.xq1.t)` the DC check covers (both decks inline
    one DUT and save that one probe), so its `Tj max C` column carries DR 0004's
    label. What stays match-only is the `I_C` chip-boundary paragraph, which names
    a node the bare deck does not have."""
    md, _doc = _render(str(tmp_path), "bare")
    _assert_tj_scope(md, NOMINAL_TJ_WHAT)
    stress_block = md.split("## Device stress", 1)[1].split("| Pavail dBm | Vce", 1)[0]
    assert "\n".join(PSAT._tj_scope_md(NOMINAL_TJ_WHAT)) in stress_block
    assert "chip boundary" not in md
    assert "Vbsense" not in md


# --- the thermal trace is the bench's, not a retyped instance name (issue #305) --
#
# `stress()` used to look `v(xdut.xq1.t)` up literally -- a third copy of the
# instance name the two decks spell out in their `.save` lines. The bench now
# derives that vector from the first name `output_array_devices()` returns, the
# decks save it, and `stress()` reads the same key. Below, the DUT's first array
# device is renamed and the waveform carries ONLY the new thermal key: a reducer
# still on the literal finds no such trace (KeyError) and cannot produce a Tj.

RENAMED_TJ_KEY = "v(xdut.xqouta.t)"
RENAMED_TJ_RISE = 41.5     # C over ambient -- deliberately not the fixture's 0.6


def _renamed_dut(tmp_path):
    """The committed DUT with ONLY its first array device renamed (issue #305's repro)."""
    text = gdb.netlist_text().replace("XQ1 COLL VB", "XQoutA COLL VB", 1)
    alt = tmp_path / "dut-renamed.spice"
    alt.write_text(text)
    return alt


@pytest.mark.parametrize("variant", ["bare", "match"])
def test_tj_peak_on_the_committed_dut_is_unchanged(tmp_path, variant):
    """The committed DUT's derived vector is the probe the fixture has always
    carried, so the reduced `Tj max C` is the same `ambient + 0.6` it was before
    issue #305: the decks did not move a byte, and neither does the reading."""
    _md, doc = _render(tmp_path, variant)
    assert doc["points"][0]["stress"]["tj_max_c"] == pytest.approx(27 + 0.6)


@pytest.mark.parametrize("variant", ["bare", "match"])
def test_tj_peak_is_read_from_the_benchs_thermal_trace_after_a_rename(tmp_path, monkeypatch,
                                                                      variant):
    """Issue #305: `Tj max C` = ambient + the peak of the trace the BENCH names.

    The waveform carries `v(xdut.xqouta.t)` and no `v(xdut.xq1.t)` at all, so the
    figure can only have come from the renamed device's trace. This is the test
    that fails while `stress()` keeps a literal instance name of its own."""
    monkeypatch.setattr(gdb, "NETLIST", _renamed_dut(tmp_path))
    assert gdb.psat_bench(variant)["tj_rise_v"] == RENAMED_TJ_KEY
    _snapshot(tmp_path, variant, lambda text: text.replace("XQ1 COLL VB", "XQoutA COLL VB", 1))
    _md, doc = _render(tmp_path, variant, tj_key=RENAMED_TJ_KEY, tj_rise=RENAMED_TJ_RISE)
    # The waveform really has only the new thermal key, not both.
    wav = json.load(open(os.path.join(str(tmp_path), "waveform.raw.json")))
    names = [v["name"] for v in wav["variables"]]
    assert RENAMED_TJ_KEY in names and "v(xdut.xq1.t)" not in names
    st = doc["points"][0]["stress"]
    assert st["tj_max_c"] == pytest.approx(27 + RENAMED_TJ_RISE)
    assert st["tj_max_c"] != pytest.approx(27 + 0.6)      # not the committed probe's value
    assert st["frac_tj_outside"] == 0.0                   # 68.5 C is inside the (M) window


@pytest.mark.parametrize("module", [gdb, PSAT], ids=["gen_dut_benches", "psat_record"])
def test_neither_role_spells_out_the_device_instance_name(module):
    """The three literals are gone: neither file names a concrete `xdut.<inst>.t`.
    The generator builds the key from `output_array_devices()` and the reducer
    reads it off the bench -- the only way the two stay on one device."""
    src = Path(module.__file__).read_text(encoding="utf-8")
    assert not re.search(r"xdut\.\w+\.t", src), module.__name__


# --- the Conditions bullet must stay readable when the run is sharded ---------


def test_the_matched_record_summarizes_its_sharded_backend(tmp_path):
    """The matched bench shards on the batch fleet (`request.remote.hosts`); its
    record's Conditions bullet must carry the one-line summary, not the full
    per-shard environment captures."""
    fleet = [{"provider": "aws-batch-fleet", "job_id": f"klt-sim-{k:04x}",
              "region": "us-east-1", "instance_type": "m7i.4xlarge",
              "lifecycle": "spot", "runner_klt_version": "0.9.0",
              "elapsed_seconds": 30 + k} for k in range(3)]
    md, _doc = _render(str(tmp_path), "match", remote={"fleet": fleet})
    assert "3 fleet shards" in md
    assert "elapsed 30-32 s" in md
    assert "klt-sim-0000" in md and "klt-sim-0002" in md
    # the point: the worker captures are NOT inlined into the markdown, and the
    # summary says where the full capture lives
    assert "{'provider'" not in md and "'job_id'" not in md
    assert "full per-shard environment capture" in md


# --- findings point at the design iteration that tracks them (issue #194) ----


def _sweep_waveform(path, pin_w, pout_w, h3_ratio=0.0):
    """A settled steady-state trace for one drive point of a matrix cell.

    `v(in)`/`i(bs)` carry ``pin_w`` co-phase, `v(outl)`/`i(vlsense)` carry
    ``pout_w`` (with a 3rd harmonic of amplitude ratio ``h3_ratio``, see
    `_waveform`); the stress traces are constants (no findings test grades
    them). Amplitudes come from the powers, so a cell's rungs are set by the
    spec's own arithmetic on numbers the test chooses, not by retyped voltages.
    """
    _waveform(path, v_out=0.5, v_outl=2 * pout_w / (0.030 * (1 + h3_ratio ** 2)),   # voutl * 0.030 / 2 = pout_w
              v_in=2 * pin_w / 0.002, h3_ratio=h3_ratio)                            # vin * 0.002 / 2 = pin_w


def _findings_render(tmp_path, specs, remote="n/a", report_dir=None):
    """Run psat_record.main over a multi-cell report -- the matrix path.

    Each spec: ``proc``/``temp``/``vcc``; ``pins_dbm`` (drive points, P_in at
    the DUT input); ``gains_db`` per drive point (equal on the 3 lowest points
    -> a linear region reduce_sweep accepts), or ``pout_dbm`` per drive point
    instead; ``h3_ratio`` = the load's 3rd-harmonic amplitude ratio at every
    point; ``s11_ratio`` = P_in/P_avail at every point (sets the S11 rung;
    close to 1 is a good match); a non-pass ``status`` withholds every point
    in the cell.
    """
    corners = []
    for si, sp in enumerate(specs):
        for pi, pin_dbm in enumerate(sp["pins_dbm"]):
            cid = f"{sp['proc']}/pt{pi}"
            if sp.get("status", "pass") != "pass":
                corners.append({"corner_id": cid, "process": sp["proc"],
                                "temperature_c": sp["temp"],
                                "supply_v": {"vamp": 1.0, "vcc": sp["vcc"]},
                                "status": sp["status"]})
                continue
            pin_w = 10 ** (pin_dbm / 10) / 1000
            pout_w = (10 ** (sp["pout_dbm"][pi] / 10) / 1000 if "pout_dbm" in sp
                      else pin_w * 10 ** (sp["gains_db"][pi] / 10))
            ratio = sp["s11_ratios"][pi] if "s11_ratios" in sp else sp["s11_ratio"]
            vamp = math.sqrt(8 * gdb.RS_OHM * pin_w / ratio)
            wav = os.path.join(str(tmp_path), f"mw{si}-{pi}.json")
            _sweep_waveform(wav, pin_w, pout_w, h3_ratio=sp.get("h3_ratio", 0.0))
            corners.append({"corner_id": cid, "process": sp["proc"],
                            "temperature_c": sp["temp"],
                            "supply_v": {"vamp": vamp, "vcc": sp["vcc"]},
                            "status": "pass",
                            "artifacts": {"waveform": wav}})
    report = {"provenance": {"input": {"content_hash": MATCH_DECK_HASH}},
              "environment": {"backend": "test", "remote": remote},
              "corners": corners}
    rep_dir = report_dir or str(tmp_path)
    rep_path = os.path.join(rep_dir, "psat_sweep_match.report.json")
    out_json = os.path.join(str(tmp_path), "rec-matrix.json")
    rc, md = _run_psat(report, rep_path, out_json, "match", "rid-matrix")
    assert rc == 0
    return md, json.load(open(out_json))


ALL_MET = {"proc": "hbt_typ", "temp": 27.0, "vcc": 0.8,
           "pins_dbm": [-20, -19, -18, -17], "gains_db": [36] * 4,
           "s11_ratio": 0.95}


@pytest.mark.parametrize("cell_count", [1, 2])
def test_s11_at_psat_uses_the_peak_output_point(tmp_path, cell_count):
    sweep = dict(ALL_MET, pins_dbm=[-20, -19.5, -19, -18.5, -18],
                 gains_db=[20, 20, 20, 18, 17], s11_ratios=[0.5, 0.6, 0.9, 0.7, 0.8])
    md, doc = _findings_render(tmp_path, [sweep, dict(sweep, temp=125)][:cell_count])
    for cell in doc.get("cells", [doc]):
        index = cell["reduction"]["psat_index"]
        assert index == 2
        assert cell["points"][index]["s11_large_db"] == pytest.approx(-10, abs=0.001)
    assert md.count("Large-signal S11 at Psat = -10.00 dB") == cell_count
    assert "Seen by `COLL` through `Cblock`" in md
    nominal = doc["cells"][0] if cell_count == 2 else doc
    assert "\n".join(PSAT._stress_table(nominal["points"])) in md
    assert md.count("Ic pk mA | Tj max C | outside window") == 1


def test_the_matrix_record_links_each_finding_to_its_tracker(tmp_path):
    """Mixed verdicts: every row below its rung names its tracker, a met row
    acquires no link, and an errored transient unit remains visible without
    the AC error tracker (issue #194)."""
    specs = [
        # all-met cell (Psat +19 dBm, PAE 47 %, S11 -13 dB): no finding may name it
        dict(ALL_MET),
        # compressing cell: P1dB reached and missed, Psat/PAE missed, S11 missed
        {"proc": "hbt_wcs", "temp": 27.0, "vcc": 0.72,
         "pins_dbm": [-20, -19, -18, -17.5, -17],
         "gains_db": [20, 20, 20, 19.4, 18.8], "s11_ratio": 0.5},
        # single drive point: reduction refused, S11 met
        {"proc": "hbt_bcs", "temp": -40.0, "vcc": 0.72,
         "pins_dbm": [-10], "gains_db": [20], "s11_ratio": 0.95},
        # all points withheld by klt status
        {"proc": "hbt_bcs", "temp": 125.0, "vcc": 0.8,
         "pins_dbm": [-10, -11], "gains_db": [20, 20], "s11_ratio": 0.5,
         "status": "error"},
    ]
    md, _doc = _findings_render(tmp_path, specs)
    sec = md.split("## Findings and their trackers", 1)[1].split("## Per-cell detail", 1)[0]
    assert ("Input match (large-signal S11, worst drive): 1 cell below the Fallback "
            "rung (`missed`) -- design iteration #172." in sec)
    for row in ("Psat", "Output P1dB", "Peak PAE"):
        assert (f"{row}: 1 cell below the Fallback rung (`missed`) "
                "-- design iteration #251." in sec)
    assert ("2 sweep units excluded by klt status (`KLT_STATUS_error`) "
            "-- no design-iteration tracker." in sec)
    assert "#188" not in sec
    assert ("1 cell refused a reduction (`SWEEP_TOO_SHORT`) "
            "-- no design-iteration tracker." in sec)
    # the all-met cell is named nowhere in the findings section
    assert "hbt_typ" not in sec
    # ...and the cell with no extracted points renders a full-width `--` table row (18
    # columns, like every other row), not a shifted short one
    err_row = [ln for ln in md.splitlines() if ln.startswith("| `hbt_bcs` / 125 C / 0.8 V")][0]
    assert err_row.count("|") == 19          # 18 columns: the five back-off / harmonic cells of issue #386 included


def test_an_all_met_matrix_record_links_nothing(tmp_path):
    md, _doc = _findings_render(tmp_path, [dict(ALL_MET),
                                         dict(ALL_MET, proc="hbt_wcs", vcc=0.88)])
    sec = md.split("## Findings and their trackers", 1)[1].split("## Per-cell detail", 1)[0]
    assert "No verdict falls below its rung" in sec
    assert ("#172" not in sec and "#188" not in sec and "#192" not in sec
            and "#251" not in sec)


# --- the matrix summary names the worst cell in each row's own direction (issue #256)
#
# The spec binds the worst cell as each row's figure, and "worst" is not one
# direction: the `>` rows (Psat, output P1dB, peak PAE) are worst at the
# minimum, the `<` row (S11) at the maximum. `row_summary` reduced every row
# with `min`, so it reported the matrix's BEST input match as its worst. The
# cells below put the worse match on the lower-power cell, so the S11 maximum
# and the Psat minimum are the same cell: a summary taken in one direction for
# every row, either direction, names the other cell's figure.


def test_the_matrix_summary_takes_the_maximum_s11_and_the_minimum_psat(tmp_path):
    worse_match = dict(ALL_MET, gains_db=[30] * 4, s11_ratio=0.5)   # S11 -3.01 dB
    better_match = dict(ALL_MET, proc="hbt_wcs", s11_ratio=0.9)     # S11 -10.00 dB
    md, doc = _findings_render(tmp_path, [worse_match, better_match])
    (s11_a, psat_a, pae_a), (s11_b, psat_b, pae_b) = [
        (c["s11_large_worst_db"], c["reduction"]["psat_dbm"], c["reduction"]["peak_pae"])
        for c in doc["cells"]]
    assert s11_a != s11_b and psat_a != psat_b and pae_a != pae_b
    assert (s11_a > s11_b) == (psat_a < psat_b)      # one cell is worst on both rows
    summary = doc["row_summary"]
    assert summary["s11_large_worst_db"] == max(s11_a, s11_b)
    assert summary["psat_worst_dbm"] == min(psat_a, psat_b)
    assert summary["pae_worst"] == min(pae_a, pae_b)
    assert summary["p1db_worst_dbm"] is None         # not reached in either cell
    # The Markdown's summary line renders those same figures, and not the
    # better match's S11.
    line = next(ln for ln in md.splitlines() if "Worst cell over the matrix" in ln)
    assert f"S11 large {max(s11_a, s11_b):.2f} dB" in line
    assert f"S11 large {min(s11_a, s11_b):.2f} dB" not in line
    assert f"Psat {min(psat_a, psat_b):.2f} dBm" in line
    assert f"peak PAE {100 * min(pae_a, pae_b):.1f} %" in line
    assert "output P1dB" not in line                 # a null row prints nothing


def test_the_matrix_summary_stays_null_when_no_cell_has_a_figure(tmp_path):
    """Every unit withheld by klt status: no cell has any figure, so every row's
    worst cell stays null -- never a fabricated figure -- and the Markdown
    prints no "Worst cell" line. A matrix no cell of which produced a point is
    the one report that still renders but exits 1, so it cannot go through
    `_findings_render` (which asserts rc 0)."""
    corners = [{"corner_id": f"{proc}/pt0", "process": proc, "temperature_c": 27.0,
                "supply_v": {"vamp": 1.0, "vcc": 0.8}, "status": "error"}
               for proc in ("hbt_typ", "hbt_wcs")]
    report = {"provenance": {"input": {"content_hash": MATCH_DECK_HASH}},
              "environment": {"backend": "test", "remote": "n/a"}, "corners": corners}
    out_json = os.path.join(str(tmp_path), "rec.json")
    rc, md = _run_psat(report, os.path.join(str(tmp_path), "report.json"),
                       out_json, "match", "rid-matrix")
    assert rc == 1
    doc = json.load(open(out_json))
    assert [c["points"] for c in doc["cells"]] == [[], []]
    expected = {"psat_worst_dbm": None, "p1db_worst_dbm": None, "pae_worst": None,
                "s11_large_worst_db": None}
    # the DRAFT rows' ranges (issue #386) stay null too -- never a fabricated figure
    expected.update({k: None for k in ("backoff_pae_range", "h2_psat_range_dbc",
                                       "h3_psat_range_dbc", "h2_backoff_range_dbc",
                                       "h3_backoff_range_dbc")})
    assert doc["row_summary"] == expected
    assert "Worst cell over the matrix" not in md
    assert "Reported only, over the cells" not in md


# --- a resumed sharded run describes the whole run, not the last round ------


@pytest.mark.parametrize(("log", "saved", "dry_run", "expected_hosts", "expected_rounds"), [
    ("resume2", None, 3, "dry-run manifest (`hosts`) declares 3", "missing round logs: initial, resume1"),
    ("resume", 7, 3, "saved request (`remote.hosts`) declares 7", "unnumbered resume"),
    ("initial", None, None, "declared shards per attempt unknown", "only the initial submit log"),
])
def test_partial_run_evidence_preserves_cell_verdicts(
        tmp_path, log, saved, dry_run, expected_hosts, expected_rounds):
    run = tmp_path / "corners" / "rid"
    run.mkdir(parents=True)
    if saved is not None:
        (run / "psat_sweep_match.request.json").write_text(json.dumps({"remote": {"hosts": saved}}))
    if dry_run is not None:
        (run / "psat_sweep_match.dry-run.json").write_text(json.dumps({"hosts": dry_run}))
    suffix = "" if log == "initial" else f".{log}"
    (run / f"psat_sweep_match{suffix}.stderr").write_text("klt: batch job klt-sim-0001 submitting\n")
    # A submit and a receipt exist, but there is no message dating this launch to a round.
    job = run / "psat_sweep_match" / "klt-sim-0001"
    job.mkdir(parents=True)
    (job / "batch-receipt-klt-sim-0001.json").write_text(json.dumps({
        "job_id": job.name, "launched_at": "2026-11-21T10:00:00Z", "completed_at": "2026-11-21T10:01:00Z",
    }))
    one_point = dict(ALL_MET, pins_dbm=[-17], gains_db=[36])
    cells = [one_point, dict(one_point, proc="hbt_wcs", s11_ratio=0.5)]
    remote = {"fleet": [{"job_id": "klt-sim-0002"}]}
    md, _doc = _findings_render(tmp_path, cells, remote=remote, report_dir=run)
    conditions = md.split("## Conditions\n", 1)[1].split("\n## ", 1)[0]
    assert f"remote: `{PSAT.remote_md(remote)}`.\n- Sharded run provenance (whole run): " in conditions
    assert expected_hosts in md and "declares 261" not in md
    assert expected_rounds in md and "elapsed n/a" in md
    assert "1 submitted, 0 launches logged" in md
    assert "2 distinct launched job IDs" in md and "1 with timed receipts" in md
    assert "no round launch message" in md and "60 s (launch-to-completion" in md
    assert "describes the whole run" not in md
    assert "| -- | -- | -- | met |" in md and "| -- | -- | -- | missed |" in md


def test_a_round_that_lost_shards_to_a_capacity_refusal_still_renders(tmp_path):
    """klt pads a shard with no fleet block in `remote.fleet` with null. A
    shared-fleet `batch_no_capacity` refusal produces exactly that report (a
    matched run on the DR 0008 DUT, 2026-12-23, lost 257 of 261 shards), and the
    record must still be written -- it is the evidence a resume continues from."""
    run = tmp_path / "corners" / "rid"
    run.mkdir(parents=True)
    (run / "psat_sweep_match.stderr").write_text(
        "klt: batch job klt-sim-0001 submitting\n")
    remote = {"fleet": [None, {"job_id": "klt-sim-0001",
                               "client_submitted_at": "2026-12-23T22:11:38Z"},
                        None, None],
              "unlaunched_shards": 3, "resumable": True}
    cells = [dict(ALL_MET), dict(ALL_MET, proc="hbt_wcs")]   # two cells: the matrix path
    md, _doc = _findings_render(tmp_path, cells, remote=remote, report_dir=run)
    conditions = md.split("## Conditions\n", 1)[1].split("\n## ", 1)[0]
    assert "1 of 4 fleet shards in this report's final round (round-local)" in conditions
    assert "klt's shard map counts 3 shards submitted but never launched" in conditions
    assert ("1 of 4 final-fleet entries carry `client_submitted_at`, "
            "3 of them null (no fleet block)") in conditions
    assert "`resumable`" in conditions           # the round-local caveat still reads


def test_the_committed_matched_run_separates_fallback_from_missed():
    sidecar = Path(REPO, "sim/psat-sweep/records/20261121-003533-b2746d0-match.json")
    findings = PSAT._findings_md(json.loads(sidecar.read_text())["cells"])
    assert ("- Psat: 4 cells below the Fallback rung (`missed`), "
            "15 cells at the Fallback rung (`fallback`) -- design iteration #251." in findings)
    assert ("- Output P1dB: 25 cells below the Fallback rung (`missed`) "
            "-- design iteration #251." in findings)
    assert ("- Peak PAE: 1 cell below the Fallback rung (`missed`), "
            "13 cells at the Fallback rung (`fallback`) -- design iteration #251." in findings)
    assert ("- Input match (large-signal S11, worst drive): 27 cells below the Fallback "
            "rung (`missed`) -- design iteration #172." in findings)
    assert ("- 2 cells refused a reduction (`SWEEP_STEP_TOO_COARSE`) "
            "-- no design-iteration tracker." in findings)
    assert ("- 10 sweep units could not be extracted (`UNSETTLED`); excluded from "
            "their cells' reductions -- no design-iteration tracker." in findings)


# --- the two facts this record used to retype (issue #119) -----------------


def test_the_commit_bullet_is_provenance_commit_lines_own_output(tmp_path):
    """The record states its commit the way every other sim/ record does.

    `_render` passes git-sha `deadbee` with dirty `0`, so the bullet is exactly
    what `provenance.commit_line` returns for that pair -- not a second format
    that happens to carry the same sha.
    """
    import provenance
    md, _doc = _render(str(tmp_path), "match")
    assert provenance.commit_line("deadbee", "0") in md.splitlines()
    assert "- Repo `" not in md          # the retyped bullet is gone for good


def test_the_record_shares_the_watts_to_dbm_conversion_with_the_reducer(tmp_path):
    """One conversion per record: the table columns and the headline Psat agree.

    `reduce_sweep` converts through `rf_extract.dbm`; the per-point table used to
    convert through a local copy in psat_record. Asserting the module no longer
    carries its own is what keeps the two from drifting apart by a rounding rule.
    """
    import rf_extract as rx
    assert not hasattr(PSAT, "dbm"), "psat_record must not define its own dbm()"
    md, _doc = _render(str(tmp_path), "match")
    # the one drive point's P_in, as the table prints it, straight from the library
    p_in_w = _doc["points"][0]["p_in_w"]
    assert f"| {rx.dbm(p_in_w):.2f} |" in md


# --- the cell label and the rung are the shared ones (issue #221) ------------


def test_the_cell_helpers_are_the_shared_ones():
    """Not a private copy: the same three function objects every record uses."""
    import pvt_cells
    assert PSAT.cell_of is pvt_cells.cell_of
    assert PSAT.cell_md is pvt_cells.cell_md
    assert PSAT.rung is pvt_cells.rung


def test_an_errored_corner_with_a_null_supply_carries_its_cell():
    """The null-tolerant extraction the shared helper keeps (issue #221): a
    corner whose `supply_v` is an explicit null is still named, at the nominal."""
    rep = {"corners": [{"corner_id": "c0", "status": "error", "process": "hbt_wcs",
                        "temperature_c": 125, "supply_v": None}]}
    points, failures = PSAT.extract_corners(rep, gdb.psat_bench("match"))
    assert points == []
    assert failures == [{"corner_id": "c0", "code": "KLT_STATUS_error",
                         "cell": {"process": "hbt_wcs", "temperature_c": 125.0,
                                  "vcc": gdb.VCC_NOM_V}}]


# --- the PVT matrix record (issue #173) ------------------------------------
#
# A multi-cell report renders per cell: one reduction per cell (never one over
# points from different cells), the provisional banner, per-cell verdict rungs
# against the RATIFIED rows, and the 125 C window label. The same synthetic
# waveform serves every corner -- its P_out/P_in are constant, so each cell's
# reduction is a flat sweep (linear region found, P1dB not reached), which is
# enough to exercise the grouping and the grading.


def _matrix_render(tmp_path, model_report=None):
    tmp = str(tmp_path)
    wav = os.path.join(tmp, "waveform.raw.json")
    _waveform(wav)
    corners = []
    for proc, temp, vcc in (("hbt_typ", 27.0, 0.8), ("hbt_wcs", 125.0, 0.72)):
        for k in range(6):
            vamp = 0.01 + 0.001 * k
            corners.append({
                "corner_id": gdb.klt_corner_id(proc, {"vamp": vamp, "vcc": vcc}, temp),
                "process": proc, "temperature_c": temp, "status": "pass",
                "supply_v": {"vamp": vamp, "vcc": vcc},
                "artifacts": {"waveform": wav},
            })
    report = {"provenance": {"input": {"content_hash": MATCH_DECK_HASH}},
              "environment": {"backend": "test", "remote": "n/a"}, "corners": corners}
    if model_report:
        report["provenance"] = model_report["provenance"]
        report["environment"] = model_report["environment"]
    rep_path = os.path.join(tmp, "report.json")
    out_json = os.path.join(tmp, "rec.json")
    rc, md = _run_psat(report, rep_path, out_json)
    return rc, md, json.load(open(out_json))


def test_a_matrix_report_reduces_per_cell_and_labels_it_provisional(tmp_path):
    rc, md, doc = _matrix_render(tmp_path)
    assert rc == 0
    assert doc["pvt_matrix"] is True
    assert len(doc["cells"]) == 2
    for cell in doc["cells"]:
        assert len(cell["points"]) == 6          # the other cell's points are not in it
        assert cell["reduction"] is not None      # one reduction PER CELL
    assert doc["cells"][0]["cell"]["process"] == "hbt_typ"
    assert doc["cells"][1]["cell"] == {"process": "hbt_wcs", "temperature_c": 125.0,
                                       "vcc": 0.72}
    assert "PROVISIONAL: Supply row DRAFT" in md
    assert "2 of 27 declared cells" in md
    # The 27 C cell and the 125 C cell are separate detail blocks.
    assert "`hbt_typ` / 27 C / 0.8 V" in md
    assert "`hbt_wcs` / 125 C / 0.72 V" in md


def test_archived_psat_matrix_describes_the_models_in_its_snapshot(tmp_path):
    run = Path(REPO) / "sim/psat-sweep/corners/20261122-020117-8062a122-match"
    (tmp_path / "inputs").symlink_to(run / "inputs", target_is_directory=True)
    report = json.loads((run / "psat_sweep_match.report.json").read_text())
    rc, md, doc = _matrix_render(tmp_path, model_report=report)
    assert rc == 0
    assert doc["output_network"]["cblock_f"] == pytest.approx(100e-12, abs=1e-18)
    assert "ideal capacitor and resistor cards" in md and "cornerCAP.lib" not in md
    assert "`cornerHBT.lib`" in md


def test_candidate_matrix_identifies_and_links_its_archived_input(tmp_path):
    inputs = tmp_path / "inputs"
    inputs.mkdir()
    (inputs / gdb.NETLIST.name).symlink_to(gdb.NETLIST)
    deck = Path(REPO) / "sim/psat-sweep/psat_sweep_match.spice"
    (inputs / deck.name).symlink_to(deck)
    (inputs / "candidate.txt").write_text("Trial bias resistor.")
    rc, md, doc = _matrix_render(tmp_path)
    assert rc == 0
    assert doc["dut"] == {"netlist_sha256": sha(gdb.NETLIST), "deck_content_hash": MATCH_DECK_HASH,
                          "role": "candidate", "description": "Trial bias resistor."}
    assert "**Candidate DUT.** Trial bias resistor." in md
    assert "(inputs/sg13g2-pa.spice)" in md and "(inputs/psat_sweep_match.spice)" in md


def test_the_125c_cell_is_labelled_outside_the_window_not_passed(tmp_path):
    _rc, md, doc = _matrix_render(tmp_path)
    hot = doc["cells"][1]
    assert hot["cell"]["temperature_c"] == 125.0
    # Ambient alone sits at the window top, so Tj (125 + the card's rise) is
    # outside by construction -- the label must say so.
    assert hot["worst_stress"]["frac_tj_outside"] > 0
    block = md.split("`hbt_wcs` / 125 C / 0.72 V", 1)[1]
    assert "OUTSIDE MODEL WINDOW" in block
    # The verdict table never passes an outside-window cell: the stress label
    # column carries the label into the same row.
    assert "OUTSIDE MODEL WINDOW" in md.split("## Per-cell figures")[1].split("## Per-cell detail")[0]


def test_a_matrix_report_grades_ratified_rows_per_cell(tmp_path):
    _rc, md, doc = _matrix_render(tmp_path)
    # The synthetic load power is 1.2 V x 30 mA / 2 = 18 mW = 12.55 dBm: above
    # the +10 dBm Fallback and below the +15 dBm Target, so every cell's Psat
    # rung is `fallback` -- grading against sim/lib/spec_rows.py, not a retyped
    # threshold.
    psat = doc["cells"][0]["reduction"]["psat_dbm"]
    assert psat == pytest.approx(10 * math.log10(0.018 * 1e3), abs=0.05)
    assert psat > 10.0 and psat < 15.0
    figures = md.split("## Per-cell figures")[1].split("## Per-cell detail")[0]
    assert figures.count("| fallback |") >= 2      # the Psat column, both cells
    for rung in ("met", "fallback", "missed"):
        pass  # rungs are from rung(); the fallback count above pins the grading
    assert "worst cell over the matrix" in md.lower()


# --- the matrix record's Tj figures carry DR 0004's label (issue #234) --------
#
# `stress()` takes Tj as the max of `ambient + v(x<inst>.t)` over the extraction
# window, so the matrix's `Tj max C` column and each cell's "Worst stress" bullet
# are transient-extracted figures. The known-answer-thermal check's `op` analysis
# cannot cover those (DR 0004), so the record must label them rather than leave the
# column unqualified.


def test_the_matrix_record_labels_its_tj_figures_self_heating_unverified(tmp_path):
    _rc, md, _doc = _matrix_render(tmp_path)
    _assert_tj_scope(md, MATRIX_TJ_WHAT)
    assert "`cth`" in md
    assert "peak of a transient" in md
    # what IS checked, stated with its scope: the node at DC, never the column
    assert "known-answer checked at DC" in md
    assert "DC `rth` network" in md
    assert "device-to-node power path" in md
    assert "is the node the check drove" in md
    assert "checked within that scope" not in md
    assert "Read the `Tj` column as checked" not in md
    # one statement, beside the per-cell table, naming both figures it covers
    table_block = md.split("## Per-cell figures", 1)[1].split("Rungs are against", 1)[0]
    assert "\n".join(PSAT._tj_scope_md(MATRIX_TJ_WHAT)) in table_block


def test_the_nominal_cell_records_carry_no_matrix_tj_scope_statement(tmp_path):
    """The statement qualifies the per-cell table and "Worst stress" bullets, which
    only the matrix record has; the nominal-cell paths stay as they were."""
    for variant in ("bare", "match"):
        md, _doc = _render(str(tmp_path), variant)
        assert '"Worst stress" bullet' not in md
        assert "Per-cell detail" not in md


def test_matrix_preserves_first_seen_cell_order_with_failure_only_cells_last(tmp_path):
    """Cells appear in first-seen order: extracted cells first, then failure-only cells."""
    wav = str(tmp_path / "wav.json")
    _waveform(wav)
    corners = [
        {"corner_id": "hbt_bcs/fail0", "process": "hbt_bcs", "temperature_c": 125.0,
         "supply_v": {"vamp": 1.0, "vcc": 0.72}, "status": "error"},
        {"corner_id": "hbt_wcs/pt0", "process": "hbt_wcs", "temperature_c": 27.0,
         "supply_v": {"vamp": 0.01, "vcc": 0.88}, "status": "pass",
         "artifacts": {"waveform": wav}},
        {"corner_id": "hbt_typ/pt0", "process": "hbt_typ", "temperature_c": -40.0,
         "supply_v": {"vamp": 0.01, "vcc": 0.8}, "status": "pass",
         "artifacts": {"waveform": wav}},
        {"corner_id": "hbt_bcs/fail1", "process": "hbt_bcs", "temperature_c": -40.0,
         "supply_v": {"vamp": 1.0, "vcc": 0.88}, "status": "error"},
    ]
    report = {"provenance": {"input": {"content_hash": MATCH_DECK_HASH}},
              "environment": {"backend": "test", "remote": "n/a"}, "corners": corners}
    out_json = tmp_path / "rec.json"
    rc, md = _run_psat(report, str(tmp_path / "report.json"), str(out_json), "match", "rid-order")
    assert rc == 0
    doc = json.loads(out_json.read_text())
    expected = [
        {"process": "hbt_wcs", "temperature_c": 27.0, "vcc": 0.88},
        {"process": "hbt_typ", "temperature_c": -40.0, "vcc": 0.8},
        {"process": "hbt_bcs", "temperature_c": 125.0, "vcc": 0.72},
        {"process": "hbt_bcs", "temperature_c": -40.0, "vcc": 0.88},
    ]
    assert [c["cell"] for c in doc["cells"]] == expected
    assert [len(c["points"]) for c in doc["cells"]] == [1, 1, 0, 0]
    assert [len(c["failures"]) for c in doc["cells"]] == [0, 0, 1, 1]
    table_rows = [ln for ln in md.split("## Per-cell figures", 1)[1].split("## Per-cell detail", 1)[0].splitlines()
                  if ln.startswith("| `hbt_")]
    assert [r.split("|")[1].strip() for r in table_rows] == [
        "`hbt_wcs` / 27 C / 0.88 V",
        "`hbt_typ` / -40 C / 0.8 V",
        "`hbt_bcs` / 125 C / 0.72 V",
        "`hbt_bcs` / -40 C / 0.88 V",
    ]


# --- the two DRAFT rows: PAE at back-off and the harmonics (issue #386) ----------
#
# `reduce_sweep` reports them per cell (pinned in test_rf_extract.py on synthetic
# sweeps); what is pinned here is that the record SHOWS them -- the per-cell table,
# a per-cell bullet and a matrix-wide range -- with the bench's harmonic
# terminations beside the figures as the Harmonics row requires, and grades
# nothing: neither row has a rung column, a threshold or a findings line. The
# cells below go straight into `render_matrix` as already-extracted points, so
# a 61-point sweep costs no waveforms.

_STRESS = {"vce_pk_v": 1.3, "vce_min_v": 0.8, "vcb_pk_v": 0.45, "vbe_pk_v": 0.85,
           "vbe_min_v": 0.80, "ic_pk_a": 0.0, "tj_max_c": 27.6,
           "frac_vce_outside": 0.0, "frac_vbe_outside": 0.0, "frac_ic_outside": 0.0,
           "frac_tj_outside": 0.0, "breakdown_violation": False, "outside_window": False}
_STRESS["ic_pk_a"] = 0.02 / gdb.output_array()[0]      # 20 mA per device, inside the window


def _point(pin_dbm, pout_dbm, pae=None, h2_dbc=None, h3_dbc=None):
    """One extracted drive point as `extract_corners` would hand it to the reducer."""
    return {"p_in_w": 1e-3 * 10 ** (pin_dbm / 10), "p_out_w": 1e-3 * 10 ** (pout_dbm / 10),
            "pae": pae, "h2_dbc": h2_dbc, "h3_dbc": h3_dbc, "p_avail_dbm": pin_dbm + 10.0,
            "s11_large_db": -10.0, "stress": dict(_STRESS)}


def _limiter_points(h3_offset_db=0.0, with_harmonics=True):
    """A soft limiter (20 dB gain, 10 dBm knee) swept -30..0 dBm in 0.5 dB steps.

    PAE is proportional to P_out (0.45 at the knee); H2 rises 0.5 dB per dB of
    drive from -30 dBc and H3 0.3 dB per dB from -40 dBc, less ``h3_offset_db``.
    """
    out = []
    for k in range(61):
        pin = -30.0 + 0.5 * k
        p_lin = 10 ** ((pin + 20) / 10)                        # mW, before the knee
        pout = 10 * math.log10(p_lin * 10 / (p_lin + 10))      # dBm
        harm = (pin + 30.0) if with_harmonics else None
        out.append(_point(pin, pout, 0.045 * 10 ** (pout / 10),
                          None if harm is None else -30.0 + 0.5 * harm,
                          None if harm is None else -40.0 + 0.3 * harm - h3_offset_db))
    return out


NOT_REACHED_POINTS = [_point(p, p + 36, 0.30, -20.0, -30.0) for p in (-20.0, -19.0, -18.0, -17.0)]


def _draft_rows_render(tmp_path, sweeps):
    """`render_matrix` over already-extracted points: ``((proc, temp, vcc), points)``."""
    bench = gdb.psat_bench("match")
    by_cell = {}
    for (proc, temp, vcc), points in sweeps:
        by_cell[(proc, temp, vcc)] = {"cell": {"process": proc, "temperature_c": temp, "vcc": vcc},
                                      "points": [dict(p) for p in points], "failures": []}
    rep = {"provenance": {"input": {"content_hash": MATCH_DECK_HASH}},
           "environment": {"backend": "test", "remote": "n/a"}, "corners": []}
    out_json = os.path.join(str(tmp_path), "rec-draft.json")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = PSAT.render_matrix("match", "rid-draft", "deadbee", "0", "klt", "ngspice",
                                bench, bench["network"], rep, by_cell, out_json)
    assert rc == 0
    return buf.getvalue(), json.load(open(out_json))


def _table_rows(md):
    sec = md.split("## Per-cell figures", 1)[1].split("## Per-cell detail", 1)[0]
    return {ln.split("|")[1].strip(): [c.strip() for c in ln.split("|")[1:-1]]
            for ln in sec.splitlines() if ln.startswith("| `hbt_")}


def test_the_matrix_table_shows_the_draft_rows_per_cell(tmp_path):
    md, doc = _draft_rows_render(tmp_path, [
        (("hbt_typ", 27.0, 0.8), _limiter_points()),
        (("hbt_wcs", 27.0, 0.72), _limiter_points(h3_offset_db=6.0)),
        (("hbt_bcs", -40.0, 0.8), NOT_REACHED_POINTS),
        (("hbt_bcs", 125.0, 0.88), [_point(-10.0, 0.0)]),      # refused: SWEEP_TOO_SHORT
    ])
    rows = _table_rows(md)
    a, b, c, refused = doc["cells"]
    assert [c_["reduction_error"] and c_["reduction_error"]["code"] for c_ in (a, b, c, refused)] == \
        [None, None, None, "SWEEP_TOO_SHORT"]
    # columns 4..8 (0-based) are the five new cells, after Peak PAE
    ra, rb, rc = a["reduction"], b["reduction"], c["reduction"]
    assert ra["backoff_status"] == rb["backoff_status"] == "reached"
    assert rc["backoff_status"] == "not_reached"
    assert ra["h2_dbc_at_psat"] == pytest.approx(-15.0) and ra["h3_dbc_at_psat"] == pytest.approx(-31.0)
    assert rb["h3_dbc_at_psat"] == pytest.approx(-37.0)      # the same sweep, H3 6 dB lower
    assert rows["`hbt_typ` / 27 C / 0.8 V"][4:9] == [
        f"{100 * ra['pae_at_backoff']:.1f}", "-15.0", "-31.0", "-22.6", "-35.6"]
    assert rows["`hbt_wcs` / 27 C / 0.72 V"][4:9] == [
        f"{100 * rb['pae_at_backoff']:.1f}", "-15.0", "-37.0", "-22.6", "-41.6"]
    assert rows["`hbt_bcs` / -40 C / 0.8 V"][4:9] == [
        "not reached", "-20.0", "-30.0", "not reached", "not reached"]
    assert rows["`hbt_bcs` / 125 C / 0.88 V"][4:9] == ["--"] * 5
    # the back-off point sits 6 dB under Psat, on the rising side, by interpolation
    assert ra["backoff_p_out_dbm"] == pytest.approx(ra["psat_dbm"] - 6.0)
    assert ra["backoff_bracket"] == [29, 30]                      # P_in -15.5 .. -15.0 dBm
    assert ra["h3_dbc_at_backoff"] == pytest.approx(-40.0 + 0.3 * (ra["backoff_p_in_dbm"] + 30.0))
    assert ra["pae_at_backoff"] == pytest.approx(0.045 * 10 ** (ra["backoff_p_out_dbm"] / 10), rel=0.02)


def test_the_draft_rows_carry_the_terminations_beside_them_and_no_verdict(tmp_path):
    md, doc = _draft_rows_render(tmp_path, [
        (("hbt_typ", 27.0, 0.8), _limiter_points()),
        (("hbt_wcs", 27.0, 0.72), _limiter_points(h3_offset_db=6.0)),
        (("hbt_bcs", -40.0, 0.8), NOT_REACHED_POINTS),
    ])
    a, b, _c = doc["cells"]
    table = md.split("## Per-cell figures", 1)[1].split("Rungs are against", 1)[0]
    # beside the table: the status of both rows, the interpolation, and -- from the
    # bench, not retyped -- where the harmonics are measured and what terminates them
    assert "**Reported only (DRAFT rows, no threshold, no verdict).**" in table
    assert "interpolated linearly in P_out (dB)" in table
    assert "`not reached` means the sweep's lowest drive already sits above that level" in table
    assert gdb.psat_bench("match")["terminations_md"] in table
    assert ("(`v(outl)`, `i(vlsense)`), **after the ideal off-chip L-section, not at the "
            "collector**" in table)
    # the summary is a range over the cells with a figure, never a worst cell (the spec
    # binds that for RATIFIED rows only). The harmonics at Psat are a figure even where
    # back-off is not reached, so all three cells enter those ranges while the back-off
    # ranges take the two that reach it.
    summary = doc["row_summary"]
    at_psat = [c_["reduction"]["h3_dbc_at_psat"] for c_ in doc["cells"]]
    assert at_psat == [-31.0, -37.0, -30.0]
    assert summary["h3_psat_range_dbc"] == [min(at_psat), max(at_psat)] == [-37.0, -30.0]
    assert summary["h2_psat_range_dbc"] == [-20.0, -15.0]      # the not-reached cell too
    assert summary["h3_backoff_range_dbc"] == pytest.approx([-41.586, -35.586], abs=1e-3)
    assert summary["backoff_pae_range"] == [b["reduction"]["pae_at_backoff"]] * 2
    line = next(ln for ln in md.splitlines() if ln.startswith("**Reported only, over the cells"))
    assert ("PAE at Psat - 6 dB 10.3..10.3 %; H2 at Psat -20.0..-15.0 dBc; "
            "H3 at Psat -37.0..-30.0 dBc; H2 at Psat - 6 dB -22.6..-22.6 dBc; "
            "H3 at Psat - 6 dB -41.6..-35.6 dBc.") in line
    # the per-cell bullets name the back-off point and its bracket, or say not reached
    ra = a["reduction"]
    block_a = md.split("### `hbt_typ` / 27 C / 0.8 V", 1)[1].split("### ", 1)[0]
    assert (f"- Harmonics at Psat: H2 {ra['h2_dbc_at_psat']:.1f} dBc, H3 {ra['h3_dbc_at_psat']:.1f} dBc; "
            f"at Psat - 6 dB ({ra['backoff_p_out_dbm']:.2f} dBm, P_in {ra['backoff_p_in_dbm']:.2f} dBm): "
            f"PAE {100 * ra['pae_at_backoff']:.1f} %, H2 {ra['h2_dbc_at_backoff']:.1f} dBc, "
            f"H3 {ra['h3_dbc_at_backoff']:.1f} dBc "
            "(interpolated between P_in -15.50 and -15.00 dBm).") in block_a
    block_c = md.split("### `hbt_bcs` / -40 C / 0.8 V", 1)[1].split("### ", 1)[0]
    assert ("- Harmonics at Psat: H2 -20.0 dBc, H3 -30.0 dBc; PAE and harmonics at Psat - 6 dB: "
            "not reached (lowest drive already above it; no extrapolation).") in block_c
    # nothing grades either row: no rung column, no findings line, no threshold
    header = next(ln for ln in md.splitlines() if ln.startswith("| Cell |"))
    assert header.count("|") == 19 and "rung" not in header.lower()
    findings = md.split("## Findings and their trackers", 1)[1].split("## Per-cell detail", 1)[0]
    assert "back-off" not in findings.lower() and "harmonic" not in findings.lower()
    for key in ("backoff", "harmonic", "h2", "h3"):
        assert key not in {k.lower() for k in PSAT.sr.__dict__ if k.isupper()}, key   # no threshold


def test_the_nominal_record_reports_the_draft_rows_from_its_reduction(tmp_path):
    """One cell: the single-cell path carries the same bullet and the same paragraph."""
    spec = {"proc": "hbt_typ", "temp": 27.0, "vcc": 0.8,
            "pins_dbm": [-20, -19, -18, -17], "gains_db": [36] * 4, "s11_ratio": 0.95,
            "h3_ratio": 0.1}
    md, doc = _findings_render(tmp_path, [spec])
    assert "pvt_matrix" not in doc                         # the nominal-cell record
    red = doc["reduction"]
    assert red["backoff_status"] == "not_reached" and red["h3_dbc_at_psat"] == pytest.approx(-20.0)
    reduction = md.split("## Reduction (extracted points only)", 1)[1].split("## Per-point results", 1)[0]
    assert (f"- Harmonics at Psat: H2 None, H3 {red['h3_dbc_at_psat']:.1f} dBc; PAE and harmonics "
            "at Psat - 6 dB: not reached (lowest drive already above it; no extrapolation).") in reduction
    assert "**Reported only (DRAFT rows, no threshold, no verdict).**" in reduction
    assert gdb.psat_bench("match")["terminations_md"] in reduction
