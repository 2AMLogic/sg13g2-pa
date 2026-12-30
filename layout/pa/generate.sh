#!/usr/bin/env bash
# Regenerate layout/pa/sg13g2_pa.gds and layout/pa/provenance.json from the
# committed netlist (design/netlist/sg13g2-pa.spice).
#
#   layout/pa/generate.sh           write the GDS and the provenance file
#   layout/pa/generate.sh --check   regenerate to a temp dir; exit 0 only if the
#                                   committed GDS bytes and provenance still
#                                   match and the netlist hash is current
#
# Needs the pinned SG13G2 PDK (`source sim/env.sh` sets PDK_ROOT/PDK) and
# network access for uvx the first time. klt and the routing step's klayout.db
# both run through a throwaway uvx environment at the release `klt.pin` in
# layout/toolchain.json names, never a host install.
#
# What it draws: every unit cell of DR 0003's sizing. A netlist device XQ<n>
# is `Nx` PDK `npn13G2` unit cells in parallel, so `klt gen bjt_array` places
# Nx unit rows by one column per device (14 x Nx=10: 140 cells), and the
# routing `layout/pa/route.py` draws over that placement: collectors to COLL,
# bases to VB, emitters to GND (collector and ground on the thick top metals,
# issue #385), and the labelled pin shapes of RFIN, RFOUT, VCC
# and GND (COLL and VREF are pins too). It also draws the bias branch (issue
# #344): XQref as the same Nx unit cells in a row south of the array, Rb and a
# substrate tap, and the two capacitors Cin (VB to RFIN) and Cblock (RFOUT to
# COLL), each a 3 x 4 tiling of 74.5 um MIMs (about 100 pF nominal). It draws
# the die only. DRs 0007 and 0009 specify the board components and pad mapping.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
TOOLCHAIN="layout/toolchain.json"
KLT_PIN="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["klt"]["pin"])' \
    "$TOOLCHAIN")" \
  || { echo "generate.sh: KLT_PIN_UNREADABLE: cannot read klt.pin from $TOOLCHAIN" >&2; exit 3; }

mode=write
[[ "${1:-}" == "--check" ]] && mode=check

NETLIST="design/netlist/sg13g2-pa.spice"
GDS="layout/pa/sg13g2_pa.gds"
PROV="layout/pa/provenance.json"
SELF="layout/pa/generate.sh"
ROUTER="layout/pa/route.py"

# shellcheck source=/dev/null
source sim/env.sh >/dev/null

# PA core devices: XQ<digits> instances of npn13G2 (not XQref, the bias diode),
# each `Nx` unit cells. The layout draws all of them: one unit row per Nx,
# one column per device.
#
# The device count and the size are read in one pass over every card that
# calls npn13G2, so a card cannot be counted as a column and left out of the
# size. Each such card must be `XQ<n>` or `XQref` and end in `npn13G2
# Nx=<positive integer>`, the spelling `klt netlist` writes, with no other
# parameter; the array and XQref must state one Nx between them. Any other
# card is refused here by name, before a GDS or a provenance file is written:
# another size spelling (`Nx=1.0`, `nx=10`, `Nx=0`, no Nx), a second
# parameter (`m=2`, also on a `+` line), another instance name, a name used
# twice, nonconsecutive column names, mixed sizes, a missing array or XQref.
array="$(python3 -I - "$NETLIST" <<'PY'
import re
import sys

netlist = sys.argv[1]
MODEL, BIAS = "npn13G2", "XQref"
ARRAY = re.compile(r"XQ[0-9]+")
SIZE = re.compile(r"Nx=([1-9][0-9]*)")

cards = []  # one entry per card: a `+` line continues the card before it
for raw in open(netlist, encoding="utf-8").read().splitlines():
    line = raw.strip()
    if not line or line.startswith("*"):
        continue
    if line.startswith("+") and cards:
        cards[-1] += " " + line[1:].strip()
    else:
        cards.append(line)

problems, sizes = [], {}
for card in cards:
    tokens = card.split()
    if tokens[0].startswith(".") or MODEL.lower() not in (t.lower() for t in tokens):
        continue
    head, size = tokens[0], SIZE.fullmatch(tokens[-1])
    if not (ARRAY.fullmatch(head) or head == BIAS):
        problems.append(f"{head} calls {MODEL} but the layout draws only XQ<n> and {BIAS}: '{card}'")
    elif tokens[-2] != MODEL or not size or any("=" in t for t in tokens[1:-1]):
        problems.append(f"{head} must end in '{MODEL} Nx=<positive integer>' with no other "
                        f"parameter, found '{card}'")
    elif head in sizes:
        problems.append(f"{head} is on more than one card")
    else:
        sizes[head] = int(size.group(1))

if not problems:
    array_names = sizes.keys() - {BIAS}
    # route.py labels columns from west to east as XQ1 through XQ<count>.
    expected_names = {f"XQ{n}" for n in range(1, len(array_names) + 1)}
    if not array_names:
        problems.append(f"no XQ<n> {MODEL} device")
    elif array_names != expected_names:
        missing = ", ".join(sorted(expected_names - array_names))
        unexpected = ", ".join(sorted(array_names - expected_names))
        problems.append(f"expected array names XQ1 through XQ{len(array_names)} "
                        f"(missing {missing}, unexpected {unexpected})")
    if BIAS not in sizes:
        problems.append(f"no {BIAS} {MODEL} device")
    by_size = {}
    for head, nx in sizes.items():
        by_size.setdefault(nx, []).append(head)
    if len(by_size) > 1:
        stated = "; ".join(f"Nx={nx} on {' '.join(heads)}" for nx, heads in sorted(by_size.items()))
        problems.append(f"the {MODEL} cards state more than one size ({stated}); the layout "
                        f"draws one unit-cell count for every array device and {BIAS}")

if problems:
    for problem in problems:
        print(f"generate.sh: NETLIST_HBT_UNSUPPORTED: {netlist}: {problem}", file=sys.stderr)
    sys.exit(1)
print(len(sizes) - 1, sizes[BIAS])
PY
)" || { echo "generate.sh: nothing was generated." >&2; exit 1; }
read -r n_dev units <<<"$array"
if [[ ! "$n_dev" =~ ^[1-9][0-9]*$ || ! "$units" =~ ^[1-9][0-9]*$ ]]; then
  echo "generate.sh: NETLIST_HBT_UNSUPPORTED: $NETLIST: could not read the array size (got '${array}'); nothing was generated." >&2
  exit 1
fi
rows="$units"
cols="$n_dev"

# Stage write-mode outputs beside the destination so validation finishes before
# either artifact is replaced and readers only ever open a complete stream.
if [[ $mode == write ]]; then
  tmp="$(mktemp -d "$ROOT/layout/pa/.generate.XXXXXXXX")"
else
  tmp="$(mktemp -d)"
fi
trap 'rm -rf "$tmp"' EXIT
report="$tmp/klt_report.json"
placement="$tmp/placement.gds"
routing="$tmp/routing.json"
out="$tmp/sg13g2_pa.gds"
prov_out="$tmp/provenance.json"

klt() { uvx --from "klayout-tools==${KLT_PIN}" klt "$@"; }
kpy() { uvx --from "klayout-tools==${KLT_PIN}" python "$@"; }
klt gen bjt_array --params "{\"rows\": ${rows}, \"cols\": ${cols}}" \
    --cell-name sg13g2_pa -o "$placement" --format json > "$report"
kpy "$ROUTER" "$placement" "$out" --units "$units" --routing "$routing"
kpy "$ROUTER" --check-rules "$out"

python3 -I - "$report" "$out" "$prov_out" "$NETLIST" "$SELF" "$ROUTER" \
    "$KLT_PIN" "$n_dev" "$units" "$rows" "$cols" "$routing" <<'PY'
import hashlib, json, os, sys
report, gds, prov, netlist, script, router, pin, n, units, rows, cols, routing_path = sys.argv[1:]
sha = lambda p: "sha256:" + hashlib.sha256(open(p, "rb").read()).hexdigest()
# Bind the same board-to-die projection that is compared by the LVS runset.
sys.path.insert(0, os.path.dirname(router))
from lvs_reference import derive
with open(netlist) as source:
    die_hash = "sha256:" + hashlib.sha256(derive(source.read()).encode()).hexdigest()
r = json.load(open(report))
routing = json.load(open(routing_path))
rec = {
    "schema_version": 2,
    "description": "Provenance of layout/pa/sg13g2_pa.gds (T1 item 2). Every unit cell of DR 0003's sizing: klt gen bjt_array places Nx PDK npn13G2 unit cells per netlist device (14 x Nx=10, one unit row per Nx and one column per device) and layout/pa/route.py routes them: collectors to COLL, bases to VB, emitters to GND, collector and ground current on TopMetal1 fingers and stacked TopMetal1 + TopMetal2 buses, pin shapes for RFIN, RFOUT, VCC, GND, COLL (GND and COLL on TopMetal2) and VREF; the bias branch XQref (the same Nx unit cells in a row south of the array, collector and base on VREF), Rb (an rppd body stretched to 1 kohm, VB to VREF, substrate on GND) and one ptap substrate tap on GND; and Cin (top plate VB, bottom plate RFIN) and Cblock (top plate COLL, bottom plate RFOUT), each 12 MIM tiles (Metal5 bottom plate, TopMetal1 top plate) of 74.5 um, 100.05 pF nominal from the cmim model parameters, not extracted, the card order of decision record 0008. The board supplies Lchoke and Iref (DR 0007) and Rin, Rshm, Rsho and Rdchoke (DR 0009). The die RFIN pad is assembly INM at the junction of Rin, Rshm and Cin. See layout/README.md.",
    "netlist": {"path": netlist, "content_hash": sha(netlist)},
    "die_reference": {"path": "layout/pa/lvs-reference.spice", "content_hash": die_hash},
    "generator": {
        "script": script,
        "script_content_hash": sha(script),
        "routing_script": router,
        "routing_script_content_hash": sha(router),
        "note": "A commit id cannot name the commit that contains its own provenance file; the scripts' content hashes are recorded instead.",
    },
    "klt": {"pin": pin, "run_as": f"uvx --from klayout-tools=={pin} klt gen bjt_array; uvx --from klayout-tools=={pin} python layout/pa/route.py --units Nx"},
    "pdk": r.get("pdk"),
    "params": {"generator": "bjt_array", "rows": int(rows), "cols": int(cols), "cell_name": "sg13g2_pa",
               "units_per_device": int(units), "routing": routing["params_um"]},
    "netlist_devices": int(n),
    "devices_placed": int(n) * int(units),
    "bias_unit_cells_placed": int(units),
    "routing": {k: routing[k] for k in ("devices", "levels_um", "ports", "conductors", "capacitors", "bbox_um")},
    "gds": {"path": "layout/pa/sg13g2_pa.gds", "content_hash": sha(gds), "bbox_um": routing["bbox_um"]},
    "generator_notes": [x.replace(os.environ["PDK_ROOT"], "$PDK_ROOT") for x in r.get("drc_hints", {}).get("notes", [])],
    "reproducibility": "Byte-identical on regeneration (layout/pa/generate.sh --check compares GDS bytes).",
}
json.dump(rec, open(prov, "w"), indent=2); open(prov, "a").write("\n")
PY

if [[ $mode == check ]]; then
  cmp -s "$out" "$ROOT/$GDS" || { echo "STALE: regenerated GDS bytes differ from $GDS" >&2; exit 1; }
  cmp -s "$prov_out" "$ROOT/$PROV" || { echo "STALE: regenerated provenance differs from $PROV (netlist, generator or pin changed)" >&2; exit 1; }
  echo "layout/pa is fresh (GDS bytes and provenance reproduce)."
else
  mv "$out" "$GDS"
  mv "$prov_out" "$PROV"
  echo "wrote $GDS and $PROV"
fi
