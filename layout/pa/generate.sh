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
# bases to VB, emitters to GND, and the labelled pin shapes of RFIN, RFOUT, VCC
# and GND (COLL and VREF are pins too). It also draws the bias branch (issue
# #344): XQref as the same Nx unit cells in a row south of the array, Rb and a
# substrate tap, and the two capacitors Cin (VB to RFIN) and Cblock (RFOUT to
# COLL), each a 3 x 4 tiling of 74.5 um MIMs (about 100 pF nominal). It draws
# no Lchoke or Iref (off-chip, decision record 0007). See layout/README.md.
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
n_dev="$(grep -cE '^XQ[0-9]+ .* npn13G2( |$)' "$NETLIST")"
if (( n_dev < 1 )); then
  echo "generate.sh: expected at least one XQ<n> npn13G2 device, found $n_dev" >&2
  exit 1
fi
units="$(grep -oE '^XQ[0-9]+ .* npn13G2 Nx=[0-9]+( |$)' "$NETLIST" | sed -E 's/.*Nx=//' | sort -u)"
if [[ ! "$units" =~ ^[1-9][0-9]*$ ]]; then
  echo "generate.sh: expected one Nx value, a positive integer, on every XQ<n> npn13G2 card of $NETLIST, found '${units}'" >&2
  exit 1
fi
if (( $(grep -cE "^XQref .* npn13G2 Nx=${units}( |$)" "$NETLIST") != 1 )); then
  echo "generate.sh: expected XQref to carry the same Nx=${units} as the array" >&2
  exit 1
fi
rows="$units"
cols="$n_dev"

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
report="$tmp/klt_report.json"
placement="$tmp/placement.gds"
routing="$tmp/routing.json"
out="$ROOT/${GDS}"
prov_out="$ROOT/${PROV}"
if [[ $mode == check ]]; then
  out="$tmp/sg13g2_pa.gds"; prov_out="$tmp/provenance.json"
fi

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
r = json.load(open(report))
routing = json.load(open(routing_path))
rec = {
    "schema_version": 2,
    "description": "Provenance of layout/pa/sg13g2_pa.gds (T1 item 2). Every unit cell of DR 0003's sizing: klt gen bjt_array places Nx PDK npn13G2 unit cells per netlist device (14 x Nx=10, one unit row per Nx and one column per device) and layout/pa/route.py routes them: collectors to COLL, bases to VB, emitters to GND, pin shapes for RFIN, RFOUT, VCC, GND, COLL and VREF; the bias branch XQref (the same Nx unit cells in a row south of the array, collector and base on VREF), Rb (an rppd body stretched to 1 kohm, VB to VREF, substrate on GND) and one ptap substrate tap on GND; and Cin (top plate VB, bottom plate RFIN) and Cblock (top plate COLL, bottom plate RFOUT), each 12 MIM tiles (Metal5 bottom plate, TopMetal1 top plate) of 74.5 um, 100.05 pF nominal from the cmim model parameters, not extracted, the card order of decision record 0008. No Lchoke or Iref is drawn (off-chip, decision record 0007). See layout/README.md.",
    "netlist": {"path": netlist, "content_hash": sha(netlist)},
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
  echo "wrote $GDS and $PROV"
fi
