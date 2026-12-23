#!/usr/bin/env bash
# Render the record with the item-4 runset available to the pinned klt grader.
# Arguments are the klt invocation, e.g. scripts/render-signoff.sh uvx --from klayout-tools==0.10.9 klt
set -eu
cd "$(dirname "$0")/.."

runset=ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs
pdk_commit=5cccb161f7492697cfa52eb14dc03beb00bdca9e
runset_sha=e01bcb1ec5858e8069bade8f7fd7ec28c1026fc2fd0590e8f611d3398a5bbbd7

if [[ -z ${PDK_ROOT:-} ]]; then
  # Use the same local PDK discovery as the layout generator.
  source sim/env.sh >/dev/null 2>&1
fi
if [[ -z ${PDK_ROOT:-} || ! -f "$PDK_ROOT/$runset" ]]; then
  tmp=$(mktemp -d)
  trap 'rm -rf "$tmp"' EXIT
  export PDK_ROOT="$tmp"
  mkdir -p "$(dirname "$tmp/$runset")"
  curl --fail --silent --show-error --location --retry 2 --max-time 60 \
    "https://raw.githubusercontent.com/IHP-GmbH/IHP-Open-PDK/$pdk_commit/$runset" \
    --output "$tmp/$runset" || exit 1
fi
printf '%s  %s\n' "$runset_sha" "$PDK_ROOT/$runset" | sha256sum --check >&2 || exit 1
"$@" signoff --manifest manifests/sg13g2-pa.json --format json
