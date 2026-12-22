"""layout/pa/generate.sh reads the array's size from every card of the netlist
that calls the HBT, and refuses a card it cannot draw before it generates
anything.

No klt, PDK or network is needed. The script runs from a scratch tree that
holds the script, sim/env.sh, layout/toolchain.json and the netlist under
test, and `uvx` is a stub that records its argv and fails. A run that reaches
the generator therefore stops at its first klt call, whose argv states the
size it read; a run that is refused never calls the stub.
"""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]
SCRIPT = "layout/pa/generate.sh"
NETLIST = "design/netlist/sg13g2-pa.spice"
COMMITTED = (REPO / NETLIST).read_text()
OUTPUTS = ["layout/pa/sg13g2_pa.gds", "layout/pa/provenance.json"]
REFUSAL = "generate.sh: NETLIST_HBT_UNSUPPORTED: " + NETLIST

STUB = """#!/usr/bin/env bash
# Stands in for `uvx`: records its argv and fails, so nothing is generated.
printf '%s\\n' "$*" >> "${ARGV_LOG}"
exit 1
"""


def with_card(head, card, text=COMMITTED):
    """<text> with the one card named <head> replaced by <card>; '' drops it."""
    lines = text.splitlines()
    at = [i for i, line in enumerate(lines) if line.split()[:1] == [head]]
    assert len(at) == 1, head
    lines[at[0]:at[0] + 1] = [card] if card else []
    return "\n".join(lines) + "\n"


def run(netlist, *args):
    """Run generate.sh <args> from a scratch tree whose netlist is <netlist>.
    Return (exit status, stderr, the stub's argv lines, the outputs written)."""
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        for rel in [SCRIPT, "sim/env.sh", "layout/toolchain.json"]:
            (tmp / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(REPO / rel, tmp / rel)
        (tmp / NETLIST).parent.mkdir(parents=True, exist_ok=True)
        (tmp / NETLIST).write_text(netlist)
        argv_log = tmp / "argv.log"
        argv_log.touch()
        stubs = tmp / "bin"
        stubs.mkdir()
        (stubs / "uvx").write_text(STUB)
        (stubs / "uvx").chmod(0o755)
        env = dict(os.environ, ARGV_LOG=str(argv_log))
        env["PATH"] = os.pathsep.join([str(stubs), env["PATH"]])
        proc = subprocess.run(["bash", str(tmp / SCRIPT), *args], capture_output=True,
                              text=True, env=env, cwd=tmp, timeout=120)
        written = [rel for rel in OUTPUTS if (tmp / rel).exists()]
        return proc.returncode, proc.stderr, argv_log.read_text().splitlines(), written


def assert_refused(netlist, *named):
    """Both modes stop on <netlist> by name, before any klt call or output."""
    for args in ((), ("--check",)):
        rc, err, argv, written = run(netlist, *args)
        assert rc == 1, err
        assert REFUSAL in err
        for text in named:
            assert text in err
        assert argv == []
        assert written == []


def test_the_committed_netlist_reaches_the_generator_at_its_own_size():
    rc, err, argv, written = run(COMMITTED)
    assert rc == 1, err  # the stub fails the first klt call
    assert REFUSAL not in err
    assert len(argv) == 1
    assert 'klt gen bjt_array --params {"rows": 10, "cols": 14} ' in argv[0]
    assert written == []


def test_a_resized_array_changes_the_placement_request():
    resized = with_card("XQ14", "").replace("Nx=10", "Nx=8")
    _, err, argv, _ = run(resized)
    assert REFUSAL not in err
    assert len(argv) == 1
    assert 'klt gen bjt_array --params {"rows": 8, "cols": 13} ' in argv[0]


def test_removing_a_middle_device_is_refused_before_generating_renumbered_columns():
    assert_refused(with_card("XQ7", ""), "missing XQ7", "unexpected XQ14")


@pytest.mark.parametrize("name", ["XQ0", "XQ01"])
def test_a_noncanonical_column_name_is_refused(name):
    assert_refused(with_card("XQ1", f"{name} COLL VB GND GND npn13G2 Nx=10"),
                   "missing XQ1", f"unexpected {name}")


def test_one_card_with_a_decimal_size_stops_the_generator_before_any_output():
    """The reviewed defect: XQ1 at `Nx=1.0` was counted as a column while the
    other 13 cards supplied its size, so 140 cells were drawn for a netlist
    stating 131 and `--check` reported the layout fresh."""
    changed = with_card("XQ1", "XQ1 COLL VB GND GND npn13G2 Nx=1.0")
    assert changed.count("Nx=10") == COMMITTED.count("Nx=10") - 1
    assert_refused(changed, "XQ1 must end in", "Nx=1.0")


UNSUPPORTED = [
    pytest.param("XQ1", "XQ1 COLL VB GND GND npn13G2", "XQ1 must end in", id="no_size"),
    pytest.param("XQ7", "XQ7 COLL VB GND GND npn13G2 nx=10", "nx=10", id="lowercase_parameter"),
    pytest.param("XQ7", "XQ7 COLL VB GND GND npn13G2 Nx=0", "Nx=0", id="zero_size"),
    pytest.param("XQ7", "XQ7 COLL VB GND GND npn13G2 Nx=1e1", "Nx=1e1", id="exponent_size"),
    pytest.param("XQ7", "XQ7 COLL VB GND GND npn13G2 Nx=10 m=2", "m=2", id="second_parameter"),
    pytest.param("XQ7", "XQ7 COLL VB GND GND npn13G2 Nx=10\n+ m=2", "m=2", id="continued_parameter"),
    pytest.param("XQ7", "XQ7 COLL VB GND GND npn13G2 Nx=10 ; ten", "; ten", id="trailing_text"),
    pytest.param("XQ14", "XQ14 COLL VB GND GND NPN13G2 Nx=10", "NPN13G2", id="model_case"),
    pytest.param("XQ14", "XQdrv COLL VB GND GND npn13G2 Nx=10", "XQdrv calls npn13G2", id="undrawn_instance"),
    pytest.param("XQ14", "xq14 COLL VB GND GND npn13G2 Nx=10", "xq14 calls npn13G2", id="instance_case"),
    pytest.param("XQ2", "XQ1 COLL VB GND GND npn13G2 Nx=10", "XQ1 is on more than one card", id="name_used_twice"),
    pytest.param("XQref", "XQref VREF VREF GND GND npn13G2 Nx=1.0", "XQref must end in", id="bias_decimal_size"),
]


@pytest.mark.parametrize("head, card, named", UNSUPPORTED)
def test_an_unsupported_hbt_card_stops_the_generator_by_name(head, card, named):
    assert_refused(with_card(head, card), named)


@pytest.mark.parametrize("head, card", [
    pytest.param("XQ1", "XQ1 COLL VB GND GND npn13G2 Nx=1", id="array_device"),
    pytest.param("XQref", "XQref VREF VREF GND GND npn13G2 Nx=1", id="bias_device"),
])
def test_mixed_sizes_stop_the_generator_and_name_each_size(head, card):
    assert_refused(with_card(head, card), "more than one size", f"Nx=1 on {head};", "Nx=10 on ")


def test_a_netlist_without_the_bias_device_or_the_array_is_refused():
    assert_refused(with_card("XQref", ""), "no XQref npn13G2 device")
    no_array = COMMITTED
    for n in range(1, 15):
        no_array = with_card(f"XQ{n}", "", no_array)
    assert_refused(no_array, "no XQ<n> npn13G2 device")
