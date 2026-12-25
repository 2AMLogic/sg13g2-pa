"""The shared write/`--check` driver must act on `--check` and on nothing else.

`sim/lib/bench_gen.py` holds the one copy of the `klt sim` request skeleton and
of the driver every bench generator gates its committed output with. Before
issue #111 there were two drivers, and the weaker one tested `"--check" in
argv` by membership: any *other* argument fell through to the write branch, so a
typo'd flag (`--chek`) rewrote the decks that `evidence/item9.json` and
`attest/item9.json` content-hash -- a staleness gate that passes by overwriting
the attested evidence. The tests below pin the strict behaviour, for the driver
and for all four generators that now route through it, rather than restating
it in a comment. Issue #239 adds the roster guard at the end: a generator that
joins `sim/` without joining `GENERATORS` is caught by name, the way
`test_record_provenance.py` catches an unlisted record renderer. Issue #268
makes that roster the one list for generator checks. The private-access check
uses `sim_modules()` so it also covers record renderers and shared helpers.
Issue #313 adds the byte-identity tests: the driver compared through a
text-mode read, which folds CRLF to LF, so a newline-rewritten copy of a
content-hashed deck passed `--check`.

The request-skeleton tests pin the serialised key order, because the committed
`*.request.json` files are content-hashed evidence: a reordered dict is a
changed file. No simulator or PDK is needed.
"""
import ast
import json
import os
import sys

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
import bench_gen as bg  # noqa: E402
import gen_dut_benches as gdb  # noqa: E402
from script_loader import load_script, sim_modules  # noqa: E402

# the device, thermal and Monte Carlo pilot generators live outside sim/lib/
gen_bench = load_script("gen_bench", "sim/device-npn13g2/gen_bench.py")
thermal_gen_bench = load_script("thermal_gen_bench", "sim/known-answer-thermal/gen_bench.py")
mc_pilot = load_script("gen_mc_pilot", "sim/mc-pilot/gen_mc_pilot.py")

GENERATORS = [gen_bench, gdb, thermal_gen_bench, mc_pilot]
GENERATOR_IDS = [gen.__name__ for gen in GENERATORS]


def _generator_sources():
    return [os.path.relpath(gen.__file__, REPO) for gen in GENERATORS]

# Anything that is not exactly ["--check"]: a typo, a near-miss, a repeat, an
# extra argument beside a valid one, a bare word, and the empty string.
BAD_ARGS = [["--chek"], ["-c"], ["check"], ["--check", "--check"],
            ["--check", "extra"], ["--write"], [""], ["--help"]]
BAD_IDS = ["+".join(a) or "empty-string" for a in BAD_ARGS]

OUTPUTS = {"a.txt": "alpha\n", "sub/b.txt": "beta\n"}


def _written(root):
    return {rel: (root / rel).read_text() for rel in OUTPUTS if (root / rel).is_file()}


# --- the driver -----------------------------------------------------------


def test_no_argument_writes_every_output(tmp_path):
    assert bg.write_or_check(OUTPUTS, [], "t.py", tmp_path, "t.py") == 0
    assert _written(tmp_path) == OUTPUTS


def test_check_on_a_matching_tree_passes(tmp_path):
    bg.write_or_check(OUTPUTS, [], "t.py", tmp_path, "t.py")
    assert bg.write_or_check(OUTPUTS, ["--check"], "t.py", tmp_path, "t.py") == 0


def test_check_reports_a_stale_file_without_rewriting_it(tmp_path, capsys):
    bg.write_or_check(OUTPUTS, [], "t.py", tmp_path, "t.py")
    (tmp_path / "a.txt").write_text("stale\n")
    assert bg.write_or_check(OUTPUTS, ["--check"], "t.py", tmp_path, "regen-me") == 1
    err = capsys.readouterr().err
    assert "STALE_BENCH" in err and "a.txt" in err and "regen-me" in err
    assert (tmp_path / "a.txt").read_text() == "stale\n"   # the gate did not "fix" it


def test_check_reports_a_missing_file_without_writing_it_back(tmp_path):
    bg.write_or_check(OUTPUTS, [], "t.py", tmp_path, "t.py")
    (tmp_path / "a.txt").unlink()
    assert bg.write_or_check(OUTPUTS, ["--check"], "t.py", tmp_path, "t.py") == 1
    assert not (tmp_path / "a.txt").exists()


DECK = {"deck.spice": ".end\n"}
# Both read as ".end\n" in text mode; neither is the bytes DECK encodes to.
NEWLINE_VARIANTS = [b".end\r\n", b".end\r"]
NEWLINE_IDS = ["crlf", "lone-cr"]


@pytest.mark.parametrize("on_disk", NEWLINE_VARIANTS, ids=NEWLINE_IDS)
def test_check_reports_a_newline_rewritten_copy_as_stale_and_leaves_its_bytes_alone(
    on_disk, tmp_path, capsys
):
    """Issue #313: the gate compares bytes, so a CRLF copy is stale, not equal."""
    (tmp_path / "deck.spice").write_bytes(on_disk)
    assert bg.write_or_check(DECK, ["--check"], "t.py", tmp_path, "regen-me") == 1
    err = capsys.readouterr().err
    assert "STALE_BENCH" in err and "deck.spice" in err and "regen-me" in err
    assert (tmp_path / "deck.spice").read_bytes() == on_disk


def test_a_write_produces_the_lf_bytes_and_the_next_check_passes(tmp_path):
    bg.write_or_check(DECK, [], "t.py", tmp_path, "t.py")
    assert (tmp_path / "deck.spice").read_bytes() == b".end\n"
    assert bg.write_or_check(DECK, ["--check"], "t.py", tmp_path, "t.py") == 0


def test_the_ok_message_is_printed_only_on_a_passing_check(tmp_path, capsys):
    bg.write_or_check(OUTPUTS, [], "t.py", tmp_path, "t.py", ok_message="all fresh")
    assert "all fresh" not in capsys.readouterr().out
    bg.write_or_check(OUTPUTS, ["--check"], "t.py", tmp_path, "t.py", ok_message="all fresh")
    assert "t.py: all fresh" in capsys.readouterr().out


@pytest.mark.parametrize("args", BAD_ARGS, ids=BAD_IDS)
def test_an_argument_other_than_check_is_a_usage_error_and_writes_nothing(args, tmp_path, capsys):
    """The whole point of issue #111: no argument falls through to the write branch."""
    assert bg.write_or_check(OUTPUTS, args, "t.py", tmp_path, "t.py") == 2
    assert _written(tmp_path) == {}
    assert "usage: t.py [--check]" in capsys.readouterr().err


@pytest.mark.parametrize("args", BAD_ARGS, ids=BAD_IDS)
def test_a_bad_argument_leaves_an_already_written_tree_untouched(args, tmp_path):
    bg.write_or_check(OUTPUTS, [], "t.py", tmp_path, "t.py")
    (tmp_path / "a.txt").write_text("stale\n")
    assert bg.write_or_check(OUTPUTS, args, "t.py", tmp_path, "t.py") == 2
    assert (tmp_path / "a.txt").read_text() == "stale\n"


# --- every generator routes through that one driver -----------------------


def _generator_outputs(gen):
    """`{repo-relative path: text}` for everything `gen` hands the driver.

    Captured from the driver call itself: `gen.main(["--check"])` runs against
    a stand-in that records `(outputs, root)` and returns, so nothing is
    written, and no generator's dict-builder name (`files()` or `outputs()`)
    nor its root directory is restated here. Two generators root their paths
    at the repo and two at their own directory; this is the one place that
    knows, so every guard below covers a generator's whole output the moment
    it joins `GENERATORS`.
    """
    captured = {}

    def record(outputs, _args, _tool_name, root, _regen_cmd, ok_message=None):
        captured.update((os.path.relpath(os.path.join(os.fspath(root), rel), REPO), text)
                        for rel, text in outputs.items())
        return 0

    real = gen.bench_gen.write_or_check
    gen.bench_gen.write_or_check = record
    try:
        gen.main(["--check"])
    finally:
        gen.bench_gen.write_or_check = real
    return captured


@pytest.mark.parametrize("gen", GENERATORS, ids=GENERATOR_IDS)
def test_every_generator_shares_the_one_driver(gen):
    """Neither generator may grow a second copy of it."""
    assert gen.bench_gen is bg


@pytest.mark.parametrize("args", BAD_ARGS + [[], ["--check"]],
                         ids=BAD_IDS + ["no-args", "--check"])
@pytest.mark.parametrize("gen", GENERATORS, ids=GENERATOR_IDS)
def test_every_generator_hands_its_arguments_to_the_driver_verbatim(gen, args, monkeypatch):
    """No generator does its own argv parsing, so there is one rule to reason about.

    The driver's own tests above cover what each argument then *means*; this
    pins that the generator neither filters nor reinterprets them, and returns
    whatever the driver decides.
    """
    seen = {}

    def record(outputs, a, tool_name, root, regen_cmd, ok_message=None):
        seen.update(args=a, tool_name=tool_name, outputs=sorted(outputs))
        return 7                                  # a sentinel, not a real exit code

    monkeypatch.setattr(gen.bench_gen, "write_or_check", record)
    assert gen.main(args) == 7
    assert seen["args"] == args
    assert seen["outputs"], f"{gen.__name__} passed no outputs to the driver"


@pytest.mark.parametrize("args", BAD_ARGS, ids=BAD_IDS)
@pytest.mark.parametrize("gen", GENERATORS, ids=GENERATOR_IDS)
def test_an_unknown_argument_rewrites_none_of_the_committed_files(gen, args):
    """End to end, against the real committed tree: exit 2 and not a byte moved.

    This is the regression the consolidation exists for. Both content *and*
    mtime are compared, because the committed tree is normally already fresh --
    a rewrite would reproduce the same bytes and only the mtime would betray it.
    """
    paths = [os.path.join(REPO, rel) for rel in _generator_outputs(gen)]
    before = {p: (os.stat(p).st_mtime_ns, open(p, "rb").read()) for p in paths}
    assert before, f"{gen.__name__} has no committed outputs to protect"
    assert gen.main(args) == 2
    after = {p: (os.stat(p).st_mtime_ns, open(p, "rb").read()) for p in paths}
    assert after == before


# --- the request skeleton -------------------------------------------------


def test_process_block_uses_the_single_corner_library():
    assert bg.process_block(["hbt_typ", "hbt_wcs"]) == [
        {"name": "hbt_typ", "sections": [{"lib": bg.CORNER_LIB, "section": "hbt_typ"}]},
        {"name": "hbt_wcs", "sections": [{"lib": bg.CORNER_LIB, "section": "hbt_wcs"}]}]


def test_request_key_order_without_measurements_or_batch():
    req = bg.request("n.spice", {"kind": "ac"}, {"timeout_s": 1},
                     process=["hbt_typ"], temperature_c=[27])
    assert list(req) == ["netlist", "models", "corners", "analysis", "options"]
    assert list(req["corners"]) == ["process", "temperature_c"]
    assert req["models"] == {"pdk": bg.PDK_NAME}
    assert "batch" not in req


def test_request_key_order_with_measurements_corners_extra_and_batch():
    req = bg.request("n.spice", {"kind": "dc"}, {"timeout_s": 1},
                     process=["hbt_typ"], temperature_c=[27],
                     measurements=[{"name": "m"}],
                     corners_extra={"supply_v": {"vcc": [0.8]}}, batch=True)
    assert list(req) == ["netlist", "models", "corners", "analysis", "measurements",
                         "options", "batch"]
    assert list(req["corners"]) == ["process", "temperature_c", "supply_v"]
    assert req["batch"] == {"capacity_wait_s": bg.CAPACITY_WAIT_S}


@pytest.mark.parametrize("measurements, keys", [
    ([{"name": "m"}],
     ["netlist", "models", "corners", "analysis", "monte_carlo", "measurements",
      "options", "batch"]),
    (None,
     ["netlist", "models", "corners", "analysis", "monte_carlo", "options", "batch"]),
], ids=["with_measurements", "without_measurements"])
def test_request_key_order_with_monte_carlo(measurements, keys):
    """The pilot's committed requests serialise ``monte_carlo`` straight after
    ``analysis``, whether or not a measurements block sits between it and
    ``options`` -- the key order the six ``sim/mc-pilot/*.request.json`` files
    already on disk are hashed in."""
    req = bg.request("n.spice", {"kind": "op"}, {"timeout_s": 1},
                     process=["hbt_typ_stat"], temperature_c=[27],
                     measurements=measurements, monte_carlo={"n": 2, "seed": 1},
                     batch=True)
    assert list(req) == keys
    assert req["monte_carlo"] == {"n": 2, "seed": 1}


def test_the_temperature_axis_is_a_list_even_when_given_a_tuple():
    """The generators pass tuples; the committed requests hold JSON lists."""
    req = bg.request("n.spice", {}, {}, process=("hbt_typ",), temperature_c=(-40, 27, 125))
    assert req["corners"]["temperature_c"] == [-40, 27, 125]
    json.dumps(req)


# Every *.request.json the generators commit, each with the text the generator
# produces for it, straight from the driver call: a generator that adds a
# request is checked here without an edit to this file.
GENERATED_REQUESTS = [
    pytest.param(rel, text, id=rel)
    for gen in GENERATORS
    for rel, text in sorted(_generator_outputs(gen).items())
    if rel.endswith(".request.json")]


# The benches that inline the PA DUT: its PDK passives (decision record 0008) resolve
# from the capacitor and resistor corner libraries beside the HBT one. The single-device
# bench instantiates no passive and takes the HBT library alone.
DUT_BENCHES = ("sim/psat-sweep/", "sim/ac-gain/", "sim/ac-stability/", "sim/mc-pilot/")


@pytest.mark.parametrize("rel, text", GENERATED_REQUESTS)
def test_every_generated_request_carries_the_shared_pdk_facts(rel, text):
    req = json.loads(text)
    assert req["models"] == {"pdk": bg.PDK_NAME}
    want = [bg.CORNER_LIB] + ([bg.CAP_LIB, bg.RES_LIB] if rel.startswith(DUT_BENCHES) else [])
    for entry in req["corners"]["process"]:
        assert [s["lib"] for s in entry["sections"]] == want
    if "batch" in req:
        assert req["batch"]["capacity_wait_s"] == bg.CAPACITY_WAIT_S
        # `image_profile` is the one bench-specific key added beside the shared wait
        # (the bare psat sweep's `simlong`, #202); nothing else widens the skeleton.
        assert set(req["batch"]) <= {"capacity_wait_s", "image_profile"}


@pytest.mark.parametrize("src", _generator_sources())
def test_neither_generator_retypes_a_constant_bench_gen_owns(src):
    """A PDK release that moves the corner library is one edit, in bench_gen.py."""
    text = open(os.path.join(REPO, src)).read()
    for literal in (bg.CORNER_LIB, bg.PDK_NAME, "capacity_wait_s"):
        assert literal not in text, f"{src} retypes {literal!r}; bench_gen.py owns it"


# --- the generator roster ---------------------------------------------------


def test_the_generator_roster_names_every_module_that_imports_bench_gen():
    """A new generator cannot join sim/ without joining GENERATORS (issue #239).

    `sim/mc-pilot/gen_mc_pilot.py` landed after the three generators above and
    open-coded its own request dicts for exactly as long as nothing checked this
    roster: the retype guard passed only because it was never run against that
    file. A source-substring check, not an import graph.
    """
    sources = _generator_sources()
    unlisted = []
    for rel in sim_modules():
        with open(os.path.join(REPO, rel)) as fh:
            src = fh.read()
        if ("import bench_gen" in src or "from bench_gen import" in src) \
                and rel not in sources:
            unlisted.append(rel)
    assert not unlisted, (
        "these modules use sim/lib/bench_gen.py but are missing from GENERATORS; "
        f"add them so every guard above covers them: {unlisted}")


# --- public helpers shared across simulation modules ----------------------


def test_mc_pilot_ac_request_takes_its_sweep_and_options_from_gen_dut_benches(monkeypatch):
    """The pilot's AC request is gen_dut_benches' AC-gain sweep at the pilot's timeout.

    `mc_ac_gain.spice` IS gen_dut_benches' `ac_gain_deck()`, so the sweep run
    on it must be whatever `ac_gain_analysis()` says -- not a copy retyped in
    the pilot that keeps `lin 11` after the helper moves to another grid.
    """
    sweep = {"kind": "ac", "args": "lin 3 1e9 2e9"}
    seen_timeouts = []

    def options(timeout_s=None):
        seen_timeouts.append(timeout_s)
        return {"timeout_s": timeout_s, "marker": True}

    monkeypatch.setattr(gdb, "ac_gain_analysis", lambda: dict(sweep))
    monkeypatch.setattr(gdb, "ac_options", options)
    for section in ("stat", "mismatch"):
        req = mc_pilot.ac_request(section)
        assert req["analysis"] == sweep
        assert req["options"] == {"timeout_s": mc_pilot.UNIT_TIMEOUT_S, "marker": True,
                                  "osdi_preload": [bg.OSDI_R3_CMC]}
    assert seen_timeouts == [mc_pilot.UNIT_TIMEOUT_S] * 2


def test_mc_pilot_ac_request_matches_the_ac_gain_sweep_at_the_pilot_timeout():
    """Unpatched: the committed pilot requests against the real helpers."""
    for section in ("stat", "mismatch"):
        req = mc_pilot.ac_request(section)
        assert req["analysis"] == gdb.ac_gain_analysis()
        assert req["analysis"] == gdb.ac_gain_request()["analysis"]
        # The pilot's options are the AC bench's plus the resistor model's OSDI preload.
        assert req["options"] == {**gdb.ac_options(timeout_s=mc_pilot.UNIT_TIMEOUT_S),
                                  "osdi_preload": [bg.OSDI_R3_CMC]}
        assert list(req["options"]) == list(gdb.ac_options()) + ["osdi_preload"]


def test_mc_pilot_op_deck_header_names_its_own_generator_and_keeps_the_dut_sha_line():
    """`mc_op.spice` says who regenerates it, one line above the DUT sha256 line."""
    lines = mc_pilot.dc_deck().splitlines()
    assert lines[0].startswith("* Monte Carlo pilot:")
    assert lines[1] == "* GENERATED by sim/mc-pilot/gen_mc_pilot.py -- do not edit; rerun it."
    assert lines[2] == (f"* DUT: design/netlist/sg13g2-pa.spice, sha256 "
                        f"{gdb.netlist_sha256()}, inlined verbatim below.")


@pytest.mark.parametrize("src", sorted(sim_modules()))
def test_sim_module_uses_public_names_from_its_imports(src):
    """Check both imported module aliases and direct imports of private names."""
    with open(os.path.join(REPO, src)) as fh:
        tree = ast.parse(fh.read(), src)
    modules = {alias.asname or alias.name.split(".")[0]
               for node in ast.walk(tree) if isinstance(node, ast.Import)
               for alias in node.names}
    private = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) \
                and node.value.id in modules and node.attr.startswith("_"):
            private.append(f"line {node.lineno}: {node.value.id}.{node.attr}")
        elif isinstance(node, ast.ImportFrom):
            private += [f"line {node.lineno}: from {node.module} import {alias.name}"
                        for alias in node.names if alias.name.startswith("_")]
    assert not private, (
        f"{src} reaches into a private name of a module it imports; "
        f"promote the helper in its owner instead: {private}")
