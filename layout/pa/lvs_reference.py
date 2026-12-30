#!/usr/bin/env python3
"""LVS reference for the PA: decision record 0007's derivation of the committed
netlist (design/netlist/sg13g2-pa.spice), which is not edited.

    lvs_reference.py [-o PATH] [--provenance PATH]
        derive the reference and write it (default layout/pa/lvs-reference.spice)
        with its provenance (default layout/pa/lvs-reference.provenance.json);
        print the provenance as JSON; exit 0
    lvs_reference.py --check [--netlist PATH] [--reference PATH] [--provenance PATH]
        the committed reference and provenance are what the committed netlist
        derives to; exit 0 match, 1 drifted

DR 0007 removes the board choke and bias source and exposes COLL and VREF.
For a stabilised assembly DR 0009 also removes the four board resistors and
maps the board's INM (after Rin) to the existing die pad labelled RFIN.
The run records the source netlist's sha256 and the derived text's, so both
are written to the provenance file and `--check` re-derives them.

A netlist of any other shape is refused by name (exit 3) rather than derived:
the record describes the committed netlist, and a schematic that changed needs
its derivation looked at again. Exit codes: 0 written or match, 1 drifted,
2 usage, 3 a named precondition failed and nothing was written.
"""
import argparse
import hashlib
import json
import os
import re
import sys

SELF = "lvs_reference.py"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DECISION_RECORD = "spec/decision-records/0007-lchoke-iref-off-chip.md"
NETLIST = "design/netlist/sg13g2-pa.spice"
REFERENCE = "layout/pa/lvs-reference.spice"
PROVENANCE = "layout/pa/lvs-reference.provenance.json"

PORTS = ("RFIN", "RFOUT", "VCC", "GND")
ADDED_PORTS = ("COLL", "VREF")
BIAS_CONNECTIONS = {"Iref": ("VCC", "VREF"), "Lchoke": ("VCC", "COLL")}
STABILISATION = {"Rin": ("RFIN", "INM"), "Rshm": ("INM", "GND"),
                 "Rsho": ("RFOUT", "GND"), "Rdchoke": ("VCC", "COLL")}
STABILISATION_RECORD = "spec/decision-records/0009-board-stabilisation.md"
STEPS = [
    "delete the Lchoke and Iref cards",
    "append COLL and VREF to the .subckt port list, after GND, in that order",
    "change nothing else",
]


class ShapeError(ValueError):
    """The netlist is not of the shape decision record 0007 derives from."""

    def __init__(self, name, message):
        super().__init__(f"{name}: {message}")
        self.name = name


def _derive(text):
    out, removed, subckts, after_removed = [], [], 0, False
    lines = text.splitlines(keepends=True)
    # Recognise both the original DR 0007 assembly and the board network. Even
    # a single remaining resistor or INM terminal requires the full new boundary.
    cards = [line.split() for line in lines if line.strip() and not line.lstrip().startswith("*")]
    stabilised = any(t[0] in STABILISATION or "INM" in t[1:] for t in cards)
    off_chip = BIAS_CONNECTIONS | STABILISATION if stabilised else BIAS_CONNECTIONS
    input_caps = 0
    for lineno, line in enumerate(lines, 1):
        body = line.rstrip("\r\n")
        eol = line[len(body):]
        tokens = body.split()
        if not tokens or tokens[0].startswith("*"):
            out.append(line)
            continue
        if tokens[0] in off_chip:
            ends = tuple(tokens[1:3])
            expected = off_chip[tokens[0]]
            if ends != expected:
                raise ShapeError("OFF_CHIP_CONNECTION", f"line {lineno}: {tokens[0]} connects "
                                 f"{ends}, expected {expected}")
            removed.append(tokens[0])
            after_removed = True
            continue
        if tokens[0].startswith("+") and after_removed:
            raise ShapeError(
                "CONTINUATION_AFTER_REMOVED_CARD",
                f"line {lineno} continues the removed '{removed[-1]}' card",
            )
        after_removed = False
        if tokens[0].lower() == ".subckt":
            subckts += 1
            if tokens[2:] != list(PORTS):
                raise ShapeError(
                    "PORT_LIST_UNEXPECTED",
                    f"line {lineno}: the .subckt port list is {' '.join(tokens[2:])}, "
                    f"but the record appends COLL and VREF after GND, so it expects "
                    f"{' '.join(PORTS)}",
                )
            line = body.rstrip() + " " + " ".join(ADDED_PORTS) + eol
        elif stabilised and tokens[0] == "XCin":
            if tokens[1:4] != ["VB", "INM", "cap_cmim"]:
                raise ShapeError("DIE_INPUT_CONNECTION", f"line {lineno}: expected XCin VB INM cap_cmim")
            input_caps += 1
            line = re.sub(r"^(\s*XCin\s+VB\s+)INM\b", r"\g<1>RFIN", line)
        elif stabilised and {"RFIN", "INM"}.intersection(t.upper() for t in tokens[1:]):
            raise ShapeError("DIE_INPUT_CONNECTION", f"line {lineno}: unexpected input connection: {body}")
        out.append(line)
    if stabilised and input_caps != 1:
        raise ShapeError("DIE_INPUT_CONNECTION", f"expected one XCin connected to INM, found {input_caps}")
    if subckts != 1:
        raise ShapeError(
            "SUBCKT_MISSING" if subckts == 0 else "SUBCKT_NOT_UNIQUE",
            f"found {subckts} .subckt lines, expected 1",
        )
    for name in off_chip:
        count = removed.count(name)
        if count != 1:
            raise ShapeError(
                "OFF_CHIP_CARD_MISSING" if count == 0 else "OFF_CHIP_CARD_NOT_UNIQUE",
                f"found {count} '{name}' cards, expected 1",
            )
    return "".join(out), removed


def derive(text):
    """The LVS reference decision record 0007 derives from netlist `text`."""
    return _derive(text)[0]


def _digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def _shown(path):
    """A path under the repository as the repo names it, any other in full."""
    path = os.path.abspath(path)
    if path == ROOT or path.startswith(ROOT + os.sep):
        return os.path.relpath(path, ROOT)
    return path


def record(source_path, source, reference_path, reference, removed):
    """Provenance of one derivation: what was derived from what, by hash."""
    stabilised = "Rin" in removed
    steps = STEPS.copy()
    if stabilised:
        steps[0:1] = ["delete the board cards " + ", ".join(removed),
                      "connect the Cin bottom plate (assembly INM) to the die pad RFIN"]
    return {
        "schema_version": 1,
        "kind": "lvs-reference-derivation",
        "description": "Die LVS reference derived from the assembly netlist by layout/pa/lvs_reference.py.",
        "decision_record": DECISION_RECORD,
        **({"stabilisation_record": STABILISATION_RECORD,
            "die_pin_to_assembly_net": {"RFIN": "INM"}} if stabilised else {}),
        "steps": steps,
        "source": {"path": _shown(source_path), "content_hash": _digest(source)},
        "reference": {"path": _shown(reference_path), "content_hash": _digest(reference)},
        "removed_cards": removed,
        "ports": list(PORTS + ADDED_PORTS),
    }


def _read(path, what):
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError as exc:
        raise ShapeError(what, f"cannot read {path}: {exc.strerror or exc}") from exc


def _write(path, data):
    with open(path, "wb") as handle:
        handle.write(data)


def _canonical(record_):
    return (json.dumps(record_, indent=2) + "\n").encode()


def _derive_from(source_path, source, reference_path):
    """`(derived reference as bytes, its provenance record)`."""
    try:
        text, removed = _derive(source.decode())
    except UnicodeDecodeError as exc:
        raise ShapeError("NETLIST_UNREADABLE", f"{source_path} is not UTF-8 text") from exc
    reference = text.encode()
    return reference, record(source_path, source, reference_path, reference, removed)


def _generate(args):
    try:
        source = _read(args.netlist, "NETLIST_NOT_FOUND")
        reference, made = _derive_from(args.netlist, source, args.output)
    except ShapeError as exc:
        print(f"{SELF}: {exc}", file=sys.stderr)
        return 3
    _write(args.output, reference)
    _write(args.provenance, _canonical(made))
    print(json.dumps(made, indent=2))
    return 0


def _check(args):
    try:
        source = _read(args.netlist, "NETLIST_NOT_FOUND")
        reference, made = _derive_from(args.netlist, source, args.reference)
    except ShapeError as exc:
        print(f"{SELF}: {exc}", file=sys.stderr)
        return 3
    problems = []
    for path, expected, what in (
        (args.reference, reference, "the derived reference"),
        (args.provenance, _canonical(made), "the provenance of the derivation"),
    ):
        try:
            committed = _read(path, "UNREADABLE")
        except ShapeError as exc:
            problems.append(str(exc))
            continue
        if committed != expected:
            problems.append(f"{path} is not {what}: regenerate it with {SELF}")
    print(json.dumps({"status": "drifted" if problems else "match", "problems": problems,
                      **made}, indent=2))
    return 1 if problems else 0


def main(argv=None):
    parser = argparse.ArgumentParser(prog=SELF, description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--netlist", default=os.path.join(ROOT, NETLIST),
                        help="the schematic netlist (default: the committed one)")
    parser.add_argument("--check", action="store_true",
                        help="compare the committed reference and provenance with what "
                             "the netlist derives to; write nothing")
    parser.add_argument("-o", "--output", default=os.path.join(ROOT, REFERENCE),
                        help="where to write the derived reference")
    parser.add_argument("--reference", default=os.path.join(ROOT, REFERENCE),
                        help="the committed reference, for --check")
    parser.add_argument("--provenance", default=os.path.join(ROOT, PROVENANCE),
                        help="the provenance file: written, or compared with --check")
    args = parser.parse_args(argv)
    return _check(args) if args.check else _generate(args)


if __name__ == "__main__":
    sys.exit(main())
