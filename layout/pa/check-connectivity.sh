#!/usr/bin/env bash
# Connectivity check of the routed PA layout (layout/pa/sg13g2_pa.gds) against
# the committed netlist (design/netlist/sg13g2-pa.spice).
#
#   layout/pa/check-connectivity.sh [report.json]
#
# Runs, at the pinned klt on the curated `sg13g2` deck:
#   1. `klt extract --probe` at every drawn terminal of every XQ<n> instance
#      and at every labelled net (the probes come from route.py --probes),
#   2. nets.py, which compares the probes' cluster ids with the netlist: each
#      net must join exactly its netlist terminals, no short between nets,
#   3. `klt components` across Metal1 to TopMetal2 and their vias as a cross-check:
#      exactly one labelled component per expected net, so no stray island.
#
# Writes one dated, append-only report (default
# layout/reports/connectivity-klt-<pin>-<date>.json; an existing file is never
# overwritten) and exits 0 only when both checks read `match`.
#
# Needs the pinned SG13G2 PDK (`source sim/env.sh`) and the `klt` release
# `klt.pin` in layout/toolchain.json names; local verification, not a stock-CI
# step. HBT recognition is not required: the deck recognises none.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
TOOLCHAIN="layout/toolchain.json"
KLT_PIN="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["klt"]["pin"])' \
    "$TOOLCHAIN")" \
  || { echo "check-connectivity.sh: KLT_PIN_UNREADABLE: cannot read klt.pin from $TOOLCHAIN" >&2; exit 3; }

NETLIST="design/netlist/sg13g2-pa.spice"
GDS="layout/pa/sg13g2_pa.gds"
TOP="sg13g2_pa"
DECK="sg13g2"
REPORT="${1:-layout/reports/connectivity-klt-${KLT_PIN}-$(date -u +%Y%m%d).json}"
if [[ -e "$REPORT" ]]; then
  echo "check-connectivity.sh: $REPORT exists; evidence is append-only, pass a new path" >&2
  exit 2
fi

# shellcheck source=/dev/null
source sim/env.sh >/dev/null

klt() { uvx --from "klayout-tools==${KLT_PIN}" klt "$@"; }
kpy() { uvx --from "klayout-tools==${KLT_PIN}" python "$@"; }

tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT

python3 -I layout/pa/lvs_reference.py --check > "$tmp/reference.json"
kpy layout/pa/route.py --probes "$GDS" > "$tmp/probes.json"
python3 -I - "$tmp/probes.json" > "$tmp/probe_args.txt" <<'PY'
import json, sys
for p in json.load(open(sys.argv[1])):
    print(f"--probe=name={p['name']},layer={p['layer']},x={p['x']},y={p['y']}")
PY
mapfile -t probe_args < "$tmp/probe_args.txt"

klt extract --format json "${probe_args[@]}" --top "$TOP" --deck "$DECK" \
    --pdk "$PDK" --pdk-root "$PDK_ROOT" -o "$tmp/extracted.spice" \
    "$GDS" > "$tmp/extract.json" 2> "$tmp/extract.stderr"
component_args=(
    components --format json --top "$TOP"
    --conductors '[{"name":"Metal1","layer":[8,0]},{"name":"Metal2","layer":[10,0]},{"name":"Metal3","layer":[30,0]},{"name":"Metal4","layer":[50,0]},{"name":"Metal5","layer":[67,0]},{"name":"TopMetal1","layer":[126,0]},{"name":"TopMetal2","layer":[134,0]}]'
    --vias '[{"name":"Via1","layer":[19,0],"between":["Metal1","Metal2"]},{"name":"Via2","layer":[29,0],"between":["Metal2","Metal3"]},{"name":"Via3","layer":[49,0],"between":["Metal3","Metal4"]},{"name":"Via4","layer":[66,0],"between":["Metal4","Metal5"]},{"name":"TopVia1","layer":[125,0],"between":["Metal5","TopMetal1"]},{"name":"TopVia2","layer":[133,0],"between":["TopMetal1","TopMetal2"]}]'
    --label-layers '[{"name":"Metal3.text","layer":[30,25],"conductor":"Metal3"},{"name":"TopMetal2.text","layer":[134,25],"conductor":"TopMetal2"}]'
    "$GDS"
)
klt "${component_args[@]}" > "$tmp/components.json"

summary="$(python3 -I - "$NETLIST" "$tmp/components.json" "$tmp/extract.json" \
    "$tmp/reference.json" "$tmp/extract.stderr" "$tmp/status" "$REPORT" "$GDS" "$KLT_PIN" "$DECK" "$PDK" "$TOP" \
    "${component_args[@]}" <<'PY'
import datetime, hashlib, json, shlex, sys
from pathlib import Path
# python -I leaves the script's directory off sys.path; the cwd is the repo root.
sys.path.insert(0, str(Path("layout/pa").resolve()))
from nets import check, expected_groups
(netlist_p, components_p, extract_p, reference_p, stderr_p, status_p, report_p,
 gds, pin, deck, pdk, top, *component_args) = sys.argv[1:]
projection = json.load(open(reference_p))
components = json.load(open(components_p))
extract = json.load(open(extract_p))
expect = expected_groups(Path(netlist_p).read_text())
verdict = check(extract["probes"], expect)
labels = sorted(label for c in components["components"] for label in c["labels"])
islands = components["component_count"] == len(expect) and labels == sorted(expect)
status = "match" if verdict["status"] == "match" and islands else "mismatch"
rec = {
    "schema_version": 1,
    "kind": "layout-connectivity-record",
    "date": datetime.datetime.now(datetime.timezone.utc).date().isoformat(),
    "status": status,
    "gds": {"path": gds, "content_hash": "sha256:" + hashlib.sha256(open(gds, "rb").read()).hexdigest()},
    "klt": {
        "pin": pin,
        "extract": f"uvx --from klayout-tools=={pin} klt extract --format json "
                   f"--probe=name=<XQ<n>.<C|B|E>|pin:<net>>,layer=<role>,x=<um>,y=<um> (one per probe "
                   f"from `layout/pa/route.py --probes {gds}`) --top {top} --deck {deck} "
                   f"--pdk {pdk} --pdk-root \"$PDK_ROOT\" -o <tmp>/extracted.spice {gds}",
        "components": shlex.join(["uvx", "--from", f"klayout-tools=={pin}", "klt", *component_args]),
    },
    "deck": extract["provenance"]["deck"],
    "device_recognition": {
        "device_count": extract.get("device_count"),
        "note": "HBT recognition is not required for this check: the curated deck recognises no "
                "npn13G2 (klayout-tools#1232), and each probe reads the metal under a terminal.",
    },
    "assembly_netlist": projection["source"],
    "die_reference": projection["reference"],
    "expected_groups": expect,
    "verdict": verdict,
    "components": {
        "status": "match" if islands else "mismatch",
        "expected_nets": sorted(expect),
        "component_count": components["component_count"],
        "components": [{"labels": c["labels"], "bbox_um": c["bbox_um"],
                        "conductors": {x["name"]: x["shape_count"] for x in c["conductors"]},
                        "vias": {x["name"]: x["shape_count"] for x in c["vias"]}}
                       for c in components["components"]],
    },
    "extract": extract,
    "extract_stderr": open(stderr_p).read().strip(),
}
try:
    with open(report_p, "x") as fh:
        json.dump(rec, fh, indent=2)
        fh.write("\n")
except FileExistsError:
    print(f"check-connectivity.sh: {report_p} exists; evidence is append-only, pass a new path", file=sys.stderr)
    sys.exit(2)
with open(status_p, "w") as fh:
    fh.write(status + "\n")
print(f"probes {verdict['found_count']}/{verdict['probe_count']} found, "
      f"{len(verdict['problems'])} problems; components {components['component_count']} "
      f"for {len(expect)} nets")
PY
)"
status="$(cat "$tmp/status")"
echo "check-connectivity.sh: $status ($summary; report: $REPORT)"
[[ "$status" == match ]]
