"""lvs_reference.py: the LVS reference is decision record 0007's derivation of
the committed netlist, and `--check` keeps the committed copy honest.

No klt, PDK or network is needed. The derivation is exercised on a small
netlist of the committed netlist's shape; the CLI is run on the committed
files and on a scratch derivation of the committed netlist.
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import lvs_reference  # noqa: E402

REPO = Path(HERE).parents[2]
SCRIPT = REPO / "layout/pa/lvs_reference.py"
NETLIST = REPO / "design/netlist/sg13g2-pa.spice"
REFERENCE = REPO / "layout/pa/lvs-reference.spice"
PROVENANCE = REPO / "layout/pa/lvs-reference.provenance.json"

HEADER = ".subckt dut RFIN RFOUT VCC GND\n"
# The committed netlist's shape: PDK passive cards (decision record 0008) beside the HBTs.
SMALL = (
    "** sch_path: /tmp/dut.sch\n"
    + HEADER
    + "*.ipin RFIN\n"
    + "XQ1 COLL VB GND GND npn13G2 Nx=10\n"
    + "XQ2 COLL VB GND GND npn13G2 Nx=10\n"
    + "Iref VCC VREF 1m\n"
    + "XQref VREF VREF GND GND npn13G2 Nx=10\n"
    + "XRb VB VREF GND rppd w=0.5u l=1.675u m=1 b=0\n"
    + "Lchoke VCC COLL 100n m=1\n"
    + "XCblock COLL RFOUT cap_cmim w=74.5u l=74.5u m=12\n"
    + "XCin VB RFIN cap_cmim w=74.5u l=74.5u m=12\n"
    + ".ends\n"
)
OFF_CHIP = ("Iref VCC VREF 1m", "Lchoke VCC COLL 100n m=1")


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def run(*args):
    return subprocess.run([sys.executable, "-I", str(SCRIPT), *map(str, args)],
                          capture_output=True, text=True, check=False)


@pytest.fixture
def tree(tmp_path):
    """A scratch derivation of the committed netlist: the three files as this
    tool writes them, for a test to alter one and run `--check`."""
    source = tmp_path / NETLIST.name
    shutil.copy(NETLIST, source)
    done = run("--netlist", source, "-o", tmp_path / REFERENCE.name,
               "--provenance", tmp_path / PROVENANCE.name)
    assert done.returncode == 0, done.stderr
    return tmp_path


def args_of(tree):
    return ("--netlist", tree / NETLIST.name, "--reference", tree / REFERENCE.name,
            "--provenance", tree / PROVENANCE.name)


def test_derivation_is_exactly_record_0007():
    reference = lvs_reference.derive(SMALL)
    header = HEADER[:-1]
    assert reference.splitlines() == [header + " COLL VREF" if l == header else l
                                      for l in SMALL.splitlines() if l not in OFF_CHIP]
    assert reference.endswith("\n") and SMALL.count("\n") - reference.count("\n") == 2


BOARD = ("Rdchoke VCC COLL 150 m=1\n"
         "Rsho RFOUT GND 1k m=1\n"
         "Rin RFIN INM 33 m=1\n"
         "Rshm INM GND 56 m=1\n")
ASSEMBLY = SMALL.replace("XCin VB RFIN", BOARD + "XCin VB INM")


def test_board_network_projects_to_the_same_die_as_dr_0007():
    assert lvs_reference.derive(ASSEMBLY) == lvs_reference.derive(SMALL)


@pytest.mark.parametrize("before,after,error", [
    ("XCin VB INM", "XCin VB RFIN", "DIE_INPUT_CONNECTION"),
    ("XCin VB INM", "XCin INM VB", "DIE_INPUT_CONNECTION"),
    ("XRb VB VREF", "XRb RFIN VREF", "DIE_INPUT_CONNECTION"),
    ("Rin RFIN INM", "Rin RFIN RFIN", "OFF_CHIP_CONNECTION"),
    ("Rshm INM GND", "Rshm RFIN GND", "OFF_CHIP_CONNECTION"),
    ("Rsho RFOUT GND", "Rsho COLL GND", "OFF_CHIP_CONNECTION"),
    ("Rdchoke VCC COLL", "Rdchoke VCC GND", "OFF_CHIP_CONNECTION"),
    ("Rin RFIN INM 33 m=1\n", "", "OFF_CHIP_CARD_MISSING"),
    ("Rshm INM GND 56 m=1\n", "Rshm INM GND 56 m=1\n" * 2, "OFF_CHIP_CARD_NOT_UNIQUE"),
])
def test_board_derivation_rejects_a_bypass_or_wrong_board_connection(before, after, error):
    with pytest.raises(lvs_reference.ShapeError, match=error):
        lvs_reference.derive(ASSEMBLY.replace(before, after))


def test_derivation_keeps_the_netlist_untouched():
    text = SMALL
    lvs_reference.derive(text)
    assert text == SMALL


@pytest.mark.parametrize("needle,replacement,name", [
    ("Iref VCC VREF 1m\n", "", "OFF_CHIP_CARD_MISSING"),
    ("Lchoke VCC COLL 100n m=1\n", "", "OFF_CHIP_CARD_MISSING"),
    ("Lchoke VCC COLL 100n m=1\n", "Lchoke VCC COLL 100n m=1\nIref VCC VREF 2m\n",
     "OFF_CHIP_CARD_NOT_UNIQUE"),
    ("Iref VCC VREF 1m\n", "Iref VCC VREF 1m\n+ x=1\n", "CONTINUATION_AFTER_REMOVED_CARD"),
])
def test_derivation_refuses_a_missing_or_repeated_off_chip_card(needle, replacement, name):
    with pytest.raises(lvs_reference.ShapeError) as info:
        lvs_reference.derive(SMALL.replace(needle, replacement))
    assert info.value.name == name


@pytest.mark.parametrize("header,name", [
    ("", "SUBCKT_MISSING"),
    (HEADER + HEADER, "SUBCKT_NOT_UNIQUE"),
    (".subckt dut RFIN RFOUT VCC GND COLL VREF\n", "PORT_LIST_UNEXPECTED"),
    (".subckt dut RFIN RFOUT GND VCC\n", "PORT_LIST_UNEXPECTED"),
    (".subckt dut RFIN RFOUT VCC GND VB\n", "PORT_LIST_UNEXPECTED"),
    (".subckt dut\n", "PORT_LIST_UNEXPECTED"),
])
def test_derivation_refuses_another_port_list_or_subckt_count(header, name):
    with pytest.raises(lvs_reference.ShapeError) as info:
        lvs_reference.derive(SMALL.replace(HEADER, header))
    assert info.value.name == name


def test_a_comment_naming_an_off_chip_card_is_not_a_card():
    reference = lvs_reference.derive(
        SMALL.replace("*.ipin RFIN\n", "*.ipin RFIN\n* Iref is off-chip\n"))
    assert "* Iref is off-chip" in reference.splitlines()
    assert "Iref VCC VREF 1m" not in reference


def test_cli_writes_the_reference_and_its_provenance(tmp_path):
    source = tmp_path / "dut.spice"
    source.write_text(SMALL)
    out, prov = tmp_path / "ref.spice", tmp_path / "ref.json"
    done = run("--netlist", source, "-o", out, "--provenance", prov)
    assert done.returncode == 0, done.stderr
    assert out.read_text() == lvs_reference.derive(SMALL)
    record = json.loads(prov.read_text())
    assert json.loads(done.stdout) == record
    assert record["source"] == {"path": str(source), "content_hash": sha(SMALL.encode())}
    assert record["reference"] == {"path": str(out), "content_hash": sha(out.read_bytes())}
    assert record["decision_record"] == "spec/decision-records/0007-lchoke-iref-off-chip.md"
    assert record["removed_cards"] == ["Iref", "Lchoke"]
    assert record["ports"] == ["RFIN", "RFOUT", "VCC", "GND", "COLL", "VREF"]


def test_cli_refuses_a_netlist_of_another_shape_and_writes_nothing(tmp_path):
    source = tmp_path / "dut.spice"
    source.write_text(SMALL.replace("Iref VCC VREF 1m\n", ""))
    out = tmp_path / "ref.spice"
    done = run("--netlist", source, "-o", out)
    assert done.returncode == 3
    assert "OFF_CHIP_CARD_MISSING" in done.stderr
    assert not out.exists() and done.stdout == ""


def test_cli_refuses_a_missing_netlist(tmp_path):
    done = run("--netlist", tmp_path / "absent.spice", "-o", tmp_path / "ref.spice")
    assert done.returncode == 3
    assert "NETLIST_NOT_FOUND" in done.stderr


def test_check_passes_on_the_committed_files():
    done = run("--check")
    assert done.returncode == 0, done.stderr or done.stdout
    record = json.loads(done.stdout)
    assert record["status"] == "match"
    assert set(record["removed_cards"]) == {"Iref", "Lchoke", "Rin", "Rshm", "Rsho", "Rdchoke"}
    assert record["die_pin_to_assembly_net"] == {"RFIN": "INM"}
    assert record["source"]["path"] == "design/netlist/sg13g2-pa.spice"
    assert record["source"]["content_hash"] == sha(NETLIST.read_bytes())
    assert record["reference"]["path"] == "layout/pa/lvs-reference.spice"
    assert record["reference"]["content_hash"] == sha(REFERENCE.read_bytes())


def test_check_passes_on_a_scratch_copy(tree):
    done = run("--check", *args_of(tree))
    assert done.returncode == 0, done.stderr or done.stdout


@pytest.mark.parametrize("target", [NETLIST, REFERENCE, PROVENANCE])
def test_check_fails_when_one_of_the_three_no_longer_agrees(tree, target):
    path = tree / target.name
    path.write_text(path.read_text() + "\n")
    done = run("--check", *args_of(tree))
    assert done.returncode == 1
    assert json.loads(done.stdout)["status"] == "drifted"


def test_check_fails_when_a_card_is_put_back_by_hand(tree):
    path = tree / REFERENCE.name
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(l for l in lines if not l.startswith("Cin "))
                     + "Iref VCC VREF 1m\n")
    done = run("--check", *args_of(tree))
    assert done.returncode == 1
    assert json.loads(done.stdout)["status"] == "drifted"


def test_check_fails_when_the_provenance_names_another_hash(tree):
    path = tree / PROVENANCE.name
    record = json.loads(path.read_text())
    record["source"]["content_hash"] = "sha256:" + "0" * 64
    path.write_text(json.dumps(record))
    done = run("--check", *args_of(tree))
    assert done.returncode == 1


def test_check_reports_a_missing_committed_copy_as_drift(tmp_path):
    source = tmp_path / "dut.spice"
    source.write_text(SMALL)
    done = run("--check", "--netlist", source, "--reference", tmp_path / "absent.spice",
               "--provenance", tmp_path / "absent.json")
    assert done.returncode == 1
    assert json.loads(done.stdout)["status"] == "drifted"
