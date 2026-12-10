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
# What it draws: one PDK `npn13G2` cell per PA core device in the netlist
# (XQ<n>, via `klt gen bjt_array`), placed 2 rows x N/2 columns, then the
# routing `layout/pa/route.py` draws over that placement: collectors to COLL,
# bases to VB, emitters to GND, and the labelled pin shapes of RFIN, RFOUT, VCC
# and GND (COLL and VREF are pins too). It also draws the bias branch (issue
# #344): XQref, Rb and a substrate tap, and the two capacitors Cin (VB to
# RFIN) and Cblock (RFOUT to COLL), each a 3 x 4 tiling of 74.5 um MIMs
# (about 100 pF nominal). It draws no Lchoke or Iref (off-chip, decision
# record 0007). See layout/README.md.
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

# PA core devices: XQ<digits> instances of npn13G2 (not XQref, the bias diode).
n_dev="$(grep -cE '^XQ[0-9]+ .* npn13G2( |$)' "$NETLIST")"
if (( n_dev < 2 || n_dev % 2 != 0 )); then
  echo "generate.sh: expected an even number (>=2) of XQ<n> npn13G2 devices, found $n_dev" >&2
  exit 1
fi
rows=2
cols=$(( n_dev / 2 ))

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
kpy "$ROUTER" "$placement" "$out" --routing "$routing"
kpy "$ROUTER" --check-rules "$out"

python3 -I - "$report" "$out" "$prov_out" "$NETLIST" "$SELF" "$ROUTER" \
    "$KLT_PIN" "$n_dev" "$rows" "$cols" "$routing" <<'PY'
import hashlib, json, os, sys
report, gds, prov, netlist, script, router, pin, n, rows, cols, routing_path = sys.argv[1:]
sha = lambda p: "sha256:" + hashlib.sha256(open(p, "rb").read()).hexdigest()
r = json.load(open(report))
routing = json.load(open(routing_path))
rec = {
    "schema_version": 2,
    "description": "Provenance of layout/pa/sg13g2_pa.gds (T1 item 2). PDK npn13G2 cells placed by klt gen bjt_array and routed by layout/pa/route.py: collectors to COLL, bases to VB, emitters to GND, pin shapes for RFIN, RFOUT, VCC, GND, COLL and VREF; the bias branch XQref (an npn13G2 with collector and base on VREF), Rb (an rppd body stretched to 1 kohm, VB to VREF) and one ptap substrate tap on GND; and Cin (VB to RFIN) and Cblock (RFOUT to COLL), each 12 MIM tiles (Metal5 bottom plate, TopMetal1 top plate) of 74.5 um, 100.05 pF nominal from the cmim model parameters, not extracted. No Lchoke or Iref is drawn (off-chip, decision record 0007). See layout/README.md.",
    "netlist": {"path": netlist, "content_hash": sha(netlist)},
    "generator": {
        "script": script,
        "script_content_hash": sha(script),
        "routing_script": router,
        "routing_script_content_hash": sha(router),
        "note": "A commit id cannot name the commit that contains its own provenance file; the scripts' content hashes are recorded instead.",
    },
    "klt": {"pin": pin, "run_as": f"uvx --from klayout-tools=={pin} klt gen bjt_array; uvx --from klayout-tools=={pin} python layout/pa/route.py"},
    "pdk": r.get("pdk"),
    "params": {"generator": "bjt_array", "rows": int(rows), "cols": int(cols), "cell_name": "sg13g2_pa",
               "routing": routing["params_um"]},
    "devices_placed": int(n),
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
