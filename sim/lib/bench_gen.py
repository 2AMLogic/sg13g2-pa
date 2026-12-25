"""The `klt sim` request skeleton and the write/`--check` driver, declared once.

The four bench generators in this repo -- `sim/lib/gen_dut_benches.py` (the
DUT benches), `sim/device-npn13g2/gen_bench.py` (the single-device benches),
`sim/known-answer-thermal/gen_bench.py` (the thermal known-answer benches) and
`sim/mc-pilot/gen_mc_pilot.py` (the Monte Carlo pilot) -- emit `klt sim`
requests against the same pinned PDK and gate their committed output the same
way. The parts that are *not* bench-specific live here so a PDK pin bump that
moves the corner library, or a change to the host's capacity-wait rule, is made
in one place instead of in whichever generator happens to be run:

* ``PDK_NAME``, ``CORNER_LIB``, ``CAPACITY_WAIT_S`` -- the pinned PDK facts
* ``process_block(names)`` -- the ``corners.process`` entries for those sections
* ``request(...)``         -- the request dict, in the key order the committed
  requests are already serialised in
* ``write_or_check(...)``  -- write the generated files, or byte-compare them

``write_or_check`` is deliberately strict about its arguments: it acts on
`--check` and on nothing else, and returns 2 on any other argument instead of
falling through to the write branch. The generated decks and requests are
content-hashed by `evidence/item9.json` and `attest/item9.json`, so a driver
that writes on an unrecognised argument turns the staleness gate into a gate
that passes *by overwriting the attested evidence* (issue #111). Two copies of
this driver had already diverged on exactly that point; `test_bench_gen.py`
pins the strict behaviour.

The bench-specific parts -- decks, measurements, corner grids, which files are
written where -- stay in the generators. Nothing here is a result.
"""
import pathlib
import sys

# The pinned PDK (sim/pdk.json, sim/toolchain.json) as `klt sim` names it, and the
# corner library the HBT process sections come from. A PDK release that moves this
# path is a one-line change here, not one per generator.
PDK_NAME = "ihp-sg13g2"
CORNER_LIB = "libs.tech/ngspice/models/cornerHBT.lib"
# The DUT's PDK passives (decision record 0008: cap_cmim, rppd) resolve from the capacitor and
# resistor corner libraries, whose sections parallel the HBT ones (hbt_typ -> cap_typ, res_typ).
CAP_LIB = "libs.tech/ngspice/models/cornerCAP.lib"
RES_LIB = "libs.tech/ngspice/models/cornerRES.lib"
# The poly resistor (`rppd`) is a Verilog-A model (resistors_mod.lib `r3_cmc`): ngspice loads
# it from the PDK's compiled OSDI object (scripts/setup-env.sh, sim/tools/build-osdi.sh).
OSDI_R3_CMC = {"pdk_relative": "libs.tech/ngspice/osdi/r3_cmc.osdi"}

# The fleet is vCPU-budgeted: wait with backoff instead of failing on
# batch_no_capacity (host rule; same effect as `--wait-for-capacity 600`).
# The field is inert off the batch backend, so it is safe to commit.
CAPACITY_WAIT_S = 600


def process_block(names, passives=None):
    """``corners.process`` for the named sections of ``CORNER_LIB``.

    ``passives="corner"`` adds, to every entry, the capacitor and resistor
    sections that parallel its HBT section (``hbt_bcs`` -> ``cap_bcs``,
    ``res_bcs``), so a DUT whose passives are PDK devices sees one coherent
    corner; ``passives="typ"`` adds the typical sections to every entry, for a
    bench whose statistics are the HBT sections' alone. ``None`` adds none.
    """
    out = []
    for p in names:
        corner = p.removeprefix("hbt_") if passives == "corner" else passives
        sections = [{"lib": CORNER_LIB, "section": p}]
        if corner:
            sections += [{"lib": CAP_LIB, "section": f"cap_{corner}"},
                         {"lib": RES_LIB, "section": f"res_{corner}"}]
        out.append({"name": p, "sections": sections})
    return out


def request(netlist, analysis, options, process, temperature_c,
            measurements=None, corners_extra=None, batch=False, monte_carlo=None,
            passives=None, osdi=None):
    """One `klt sim` request.

    ``process`` are section names for ``process_block`` (``passives`` is
    passed on to it, ``osdi`` becomes ``options.osdi_preload``, the Verilog-A
    models the deck's devices need); ``corners_extra`` adds
    further corner axes (e.g. ``supply_v``) after ``temperature_c``. Pass
    ``measurements`` only for a bench whose request carries `.meas` cards,
    ``monte_carlo`` only for a Monte Carlo request, and ``batch=True`` for a
    grid that goes to the fleet.

    Key order matters: the committed request JSON is content-hashed evidence, so
    the insertion order below is the order those files are already serialised in.
    """
    corners = {"process": process_block(process, passives), "temperature_c": list(temperature_c)}
    corners.update(corners_extra or {})
    req = {
        "netlist": netlist,
        "models": {"pdk": PDK_NAME},
        "corners": corners,
        "analysis": analysis,
    }
    if monte_carlo is not None:
        req["monte_carlo"] = monte_carlo
    if measurements is not None:
        req["measurements"] = measurements
    req["options"] = options
    if osdi is not None:
        req["options"]["osdi_preload"] = list(osdi)
    if batch:
        req["batch"] = {"capacity_wait_s": CAPACITY_WAIT_S}
    return req


def write_or_check(outputs, args, tool_name, root, regen_cmd, ok_message=None):
    """Write ``outputs``, or byte-compare them when ``args == ["--check"]``.

    ``outputs`` maps a path relative to ``root`` to its full text; ``args`` is
    the argument list *without* the program name (``sys.argv[1:]``);
    ``tool_name`` and ``regen_cmd`` appear in the messages. Each text is
    encoded as UTF-8 once, and those bytes are both what is written and what
    the check compares against the file: no newline translation and no locale
    encoding, so a CRLF copy of a deck is stale, not equal (issue #313).

    Returns 0 (written, or every file matches), 1 (at least one file is stale)
    or 2 (unusable arguments -- nothing is written and nothing is compared).
    Anything other than exactly ``--check`` is a usage error on purpose: see the
    module docstring.
    """
    check = args == ["--check"]
    if args and not check:
        print("usage: %s [--check]" % tool_name, file=sys.stderr)
        return 2
    stale = []
    for rel, text in outputs.items():
        path = pathlib.Path(root) / rel
        data = text.encode("utf-8")
        if check:
            if not path.is_file() or path.read_bytes() != data:
                stale.append(rel)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    if stale:
        print("%s: STALE_BENCH: regenerate with `%s`: %s"
              % (tool_name, regen_cmd, ", ".join(stale)), file=sys.stderr)
        return 1
    if check and ok_message:
        print("%s: %s" % (tool_name, ok_message))
    return 0
