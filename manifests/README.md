# Block manifest and tier-verdict record

This directory holds this block's `klt signoff` input and its committed
output, the machine-readable form of [the T1 checklist shipped with the
pinned `klayout-tools` wheel](https://github.com/2AMLogic/klayout-tools/blob/v0.10.9/docs/design-evidence-tiers.md)
(the checklist is not vendored in this repo; see the file list below).

## Files

- **`sg13g2-pa.json`**: the block manifest. `block: sg13g2-pa`,
  `kind: analog` (a SiGe HBT power amplifier, no digital partition) and an
  `evidence` map. Citations are added one T1 item at a time as artifacts
  land, each pinning the `content_hash` of what it cites. Items 1 (design
  sources, from `evidence/item1.json`), 2 (layout stream, from
  `evidence/item2.json`), 3 (DRC clean, from
  `../layout/reports/drc-klt-0.10.9.json`), 4 (LVS clean, from
  `../layout/reports/lvs-runset-klt-0.10.9.json`), 9 (testbenches shipped,
  from `evidence/item9.json`) and 10 (repo hygiene, from `evidence/item10.json`)
  are cited today, and 11 (power delivery) cites two parts as a list, the
  ERC report and the item-4 LVS report. **Item 5 (corner verification) is
  deliberately not
  cited**: the provisional PVT matrix (#173) put per-cell records on all
  three DUT benches, and `klt signoff --manifest` grades item 5 on every
  ratified row meeting its cell in every corner -- the matrix honestly
  records Stability and Input match missed in every simulated cell (#172),
  P1dB missed in every reduced cell with Psat and peak PAE under their
  Fallback rungs in the worst cells (#192), and three 125 C cells that did
  not simulate on the two AC benches (#188), so the item stays
  `unmet, no_evidence`-class until the design iterations (#172, #188, #192)
  close and the benches re-run. Citing it now would grade `unmet` with
  the matrix as evidence; the citation is added when it can grade `met`.
- **`../layout/reports/drc-klt-0.10.9.json`**: the item-3 citation. Unlike
  items 1, 2, 9 and 10 there is no `evidence/item3.json` wrapper and no
  `--attest` step: `klt drc` already emits a first-class envelope, so the
  manifest cites the report itself and `klt signoff` grades its `status`
  directly (`citation.kind: "drc"`). The manifest's `content_hash` for item 3
  is the **stream's** hash, `sha256sum layout/pa/sg13g2_pa.gds` — the same
  value item 2 pins — because that is what the envelope's
  `provenance.input.content_hash` names and what `input_verified` re-hashes.
  Generated, never hand-edited. See "T1 item 3 (DRC)" below for the claim and
  the coverage disclosure that must travel with it.
- **`../layout/reports/lvs-runset-klt-0.10.9.json`**: the item-4 citation,
  the closing LVS run of 2026-12-22 on the PDK's own runset (`klt lvs`,
  `engine: "klayout-runset"`). As with item 3 there is no wrapper: the
  manifest cites the report and `klt signoff` grades it (`citation.kind:
  "lvs"`) on `status`, `power_connectivity`, the runset pin and the device
  census. The manifest's `content_hash` for item 4 is again the **stream's**
  hash, the report's `provenance.input.content_hash`; the reference netlist is
  bound separately (`reference_drift`, below). Generated, never hand-edited.
  See "T1 item 4 (LVS clean)" below.
- **`../layout/reports/erc-klt-0.10.9.json`** and **`../layout/erc/pa-supply-spec.json`**:
  item 11's ERC part. The manifest cites the report, and the report's
  `spec` names the supply spec it ran on; `klt signoff` reads that document
  off disk and re-hashes it against the report's `provenance.spec
  .content_hash` before trusting its declarations. As with items 3 and 4
  there is no wrapper: the manifest's `content_hash` for the ERC part is the
  **stream's** hash, the report's `provenance.input.content_hash`. The LVS
  part of item 11 is the item-4 report itself, cited a second time.
  Generated, never hand-edited. See "T1 item 11 (power delivery)" below.
- **`../attest/item1.json`**: the item-1 attestation inventory (the xschem
  schematic and `xschemrc`, plus the netlist derived from them with its
  `klt netlist --check` freshness command, `local_only`).
- **`../evidence/item1.json`**: the envelope `klt signoff --attest 1`
  produced from it. Generated, never hand-edited.
- **`../evidence/item2.json`**: the envelope `klt signoff --attest 2`
  produced from `layout/pa/sg13g2_pa.gds`. Generated, never hand-edited. The
  manifest's `content_hash` for item 2 is `sha256sum layout/pa/sg13g2_pa.gds`.
- **`../attest/item9.json`**: the item-9 attestation inventory: every committed
  bench (`sim/smoke`, `sim/known-answer`, `sim/known-answer-thermal`,
  `sim/device-npn13g2`, `sim/psat-sweep`, `sim/ac-gain`, `sim/ac-stability`,
  `sim/mc-pilot`),
  each primary bench with its cold-start argv (`local_only`: they need the
  pinned PDK, ngspice, numpy and, for the grid benches, the batch fleet), plus
  the PDK and tool pins. The tool pins are a **minimum-version floor**, not an
  exact record of the host that produced the evidence: a pin is satisfied by
  any later version of the same tool, so a worker-image bump does not falsify
  it (**except `klt`**: 0.10.9 requires `pins.tools.klt` to equal the attesting
  build, see "Regenerate") — `pins.tools.ngspice: "46"` is satisfied by the ngspice-47 the committed
  evidence actually ran on (verified 2026-11-15; see the envelope bullet
  below). For the other tools the floor is a documented claim, not an enforced
  one: `klt` does not compare them against the host — its pin check records the
  declared value only (upstream gap:
  [`2AMLogic/klayout-tools#5563`](https://github.com/2AMLogic/klayout-tools/issues/5563)).
  The semantics live here rather than in the inventory because editing that
  file at all changes its sha256 and forces a full re-attest (item 9's
  manifest hash is the inventory hash).
- **`../evidence/item9.json`**: the envelope `klt signoff --attest 9` produced from
  it. Generated, never hand-edited. The manifest's `content_hash` for item 9 is
  `sha256sum attest/item9.json`. The committed evidence was produced on
  **ngspice-47** (verified 2026-11-15); the simulator that actually ran each
  bench is stated per bench in the append-only `sim/*/records/` — e.g. the
  captured batch-worker banner in
  `sim/psat-sweep/records/20261115-051641-e0a560f.md` — which is the provenance
  of record, not this envelope's pins.
- **`../attest/item10.json`**: the item-10 attestation inventory (hygiene
  files plus the PDK-free checks run on a stock CI runner).
- **`../evidence/item10.json`**: the envelope `klt signoff --attest 10`
  produced from it. Generated, never hand-edited.
- **The T1-T4 checklist** (not a file here): the grader parses the copy
  bundled with the pinned `klayout-tools` wheel, so the pin fixes its bytes;
  read it at [the v0.10.9 release tag](https://github.com/2AMLogic/klayout-tools/blob/v0.10.9/docs/design-evidence-tiers.md).
  The record's `source_doc_content_hash` identifies the exact checklist bytes
  that were parsed.
- **`sg13g2-pa.signoff.json`**: **the verdict of record**, the committed
  output of the command below. Never hand-edit it.
- **`../layout/reports/extract-klt-0.9.1.json`** and
  **`../layout/reports/lvs-klt-0.9.1.error.json`**: the staged item-4 census
  run of 2026-12-06 (request `../layout/pa/lvs.request.json`). **Not cited by
  the manifest**: neither is an LVS result, and neither says `match`. Kept as
  the record of that run; see "T1 item 4 (LVS clean)" below.
- **`../layout/reports/lvs-foundry-ihp-sg13g2-20261210-extracted.cir`** (with
  its `-extraction.log.txt`) and
  **`../layout/reports/lvs-runset-klt-0.9.1.error.json`**: the item-4
  closing-run attempt of 2026-12-10, on the PDK's own LVS runset
  (request `../layout/pa/lvs-runset.request.json`; reference
  `../layout/pa/lvs-reference.spice`, which `../layout/pa/lvs_reference.py`
  derives from the item-1 netlist per decision record 0007). The first is
  the runset's extraction of the one-unit-cell-per-call layout of that date;
  the second is the compare, which did not run. **Not cited by the
  manifest**: no `status` exists. Kept as the record of that attempt; see "T1
  item 4 (LVS clean)".
- **`../layout/reports/connectivity-klt-0.10.9-20261225.json`** and
  **`../layout/reports/em-20261225.json`**: the committed layout's connectivity
  record (`klt extract --probe` with `../layout/pa/nets.py`, cross-checked by
  `klt components`; written by `../layout/pa/check-connectivity.sh`) and its
  electromigration record against the DRAFT EM row (written by
  `../layout/pa/em.py` using the retained 1 kΩ ideal-passive simulation).
  The 2026-12-22 records describe the Metal3-trunk stream it replaced.
  **Not cited by the manifest**: no T1 item grades
  either. Both are dated and append-only, as are their predecessors (the
  `connectivity-klt-0.9.1-*` and `em-20261207*` files); see
  [`../layout/README.md`](../layout/README.md).

## Regenerate

Signoff, layout and schematic netlisting use `klayout-tools==0.10.9`
(`klt.pin` in [`../layout/toolchain.json`](../layout/toolchain.json)).
Simulation uses 0.10.0 to match the batch fleet (`sim/toolchain.json`).
0.10.9 is the first release that can run **and grade** this block's closing
LVS run: it writes the SG13G2 native reference cards the IHP runset's reader
accepts, grades a runset report on a case-folded census with the
parallel-card accounting of klayout-tools PR #9765 (in releases from 0.10.2),
and carries the SG13G2 runset pin (`e01bcb1e...` for IHP-Open-PDK v0.3.0).
The #85 operator ruling still holds the signoff and layout pins on one
version; the pin is not a capability floor. The capability floor for signoff
and layout is 0.9.0: `--attest` first ships in 0.8.0, while `--attest 2`
(layout stream) and the sg13g2 HBT flavor of `klt gen bjt_array` first ship
in 0.9.0. Every envelope and the record were regenerated at 0.10.9 on
2026-12-22 (a pin bump also moves the bundled checklist,
`source_doc_content_hash` in the record), **except the item-9 envelope**: it
was not re-attested and still records producer version 0.9.1.

Item 1 (needs xschem and the PDK; `source sim/env.sh` first):

```console
uvx --from "klayout-tools==0.10.9" klt signoff \
    --attest 1 --inventory attest/item1.json -o evidence/item1.json
```

The manifest's `content_hash` for item 1 is the **input-set digest** the
envelope records at `provenance.input.content_hash` — a single hash over all
four input files (`attest/item1.json`, `design/netlist/sg13g2-pa.spice`,
`design/sg13g2-pa.sch`, `design/xschemrc`), not `sha256sum attest/item1.json`.
Read it out of the regenerated envelope rather than computing it by hand:

```console
python3 -I -c 'import json;print(json.load(open("evidence/item1.json"))["provenance"]["input"]["content_hash"])'
```

Up to `klt` 0.8.0 the envelope hashed the inventory file alone, so the two
values coincided; 0.9.1 and later hash the input set and they no longer do.
Pinning the inventory hash under 0.10.9 grades item 1 `unmet` /
`stale_evidence`, and
`klt signoff --manifest` then re-hashes each of the four members and reports
them individually (`member <path>: verified`).

This is specific to item 1, the only inventory here that declares a
multi-file input set (`sources` plus `derived`). Items 9 and 10 declare a
single input, so 0.10.9 still records `provenance.input.path` for them and
their manifest hashes stay `sha256sum attest/item9.json` and
`sha256sum attest/item10.json` as stated below — do not "correct" those to an
input-set digest.

Item 2 (the layout stream; regenerate the GDS first, see
[`../layout/README.md`](../layout/README.md)):

```console
layout/pa/generate.sh --check   # must pass: the committed GDS reproduces
uvx --from "klayout-tools==0.10.9" klt signoff --attest 2 \
    --input layout/pa/sg13g2_pa.gds \
    --generator layout/pa/generate.sh \
    --regenerated-hash "sha256:$(sha256sum layout/pa/sg13g2_pa.gds | cut -d' ' -f1)" \
    -o evidence/item2.json
```

`--regenerated-hash` is only honest after `generate.sh --check` passed, because
`--generator` is echoed and never run by `klt`.

Item 3 (the DRC report; there is no attest step — the report *is* the
envelope). Re-running it needs the PDK (`scripts/setup-env.sh`, then
`source sim/env.sh` for `PDK_ROOT`); the freshness check does not:

```console
uvx --from "klayout-tools==0.10.9" klt drc --check layout/reports/drc-klt-0.10.9.json
```

Exit `0` and `status: match` means the committed report still binds the
committed GDS and deck. Regenerate it — and the record below — whenever
either hash moves:

```console
uvx --from "klayout-tools==0.10.9" klt drc --format json --deck sg13g2 \
    --top sg13g2_pa --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" \
    layout/pa/sg13g2_pa.gds > layout/reports/drc-klt-0.10.9.json
```

The manifest's `content_hash` for item 3 is
`sha256sum layout/pa/sg13g2_pa.gds`, not the report's own hash. A re-run that
is not `clean` is reported as not clean and item 3 goes back to `unmet`; the
deck is not relaxed and no rule is waived to recover a `met`.

Item 4 (the LVS report; the report *is* the envelope, as for item 3). Its
reference is checked without the PDK:

```console
python3 -I layout/pa/lvs_reference.py --check
```

Exit `0` and `status: match` when `layout/pa/lvs-reference.spice` and its
provenance are what decision records 0007 and 0009 derive from the committed netlist;
exit `1` and `status: drifted` otherwise. The unit tests run the same check.
The run itself needs the PDK and the standalone KLayout application (after
`source sim/env.sh`, from the repository root; the request is read from
stdin so its repository-relative paths resolve there):

```console
uvx --from "klayout-tools==0.10.9" klt lvs --format json - \
    < layout/pa/lvs-runset.request.json > layout/reports/lvs-runset-klt-0.10.9.json
```

Exit `0` and `status: match`. Freshness (`layout`, `reference` and runset
hashes, then the full replay):

```console
uvx --from "klayout-tools==0.10.9" klt lvs --check layout/reports/lvs-runset-klt-0.10.9.json
uvx --from "klayout-tools==0.10.9" klt lvs --check layout/reports/lvs-runset-klt-0.10.9.json --rerun
```

Both exit `0` with `status: match` on the committed report. Regenerate the
report, and then the record, whenever the GDS, the reference or the pin
moves.

Item 11 (the ERC report; as for items 3 and 4 the report *is* the envelope,
and there is no attest step). It needs no PDK: the curated `sg13g2` deck
ships with `klt`. From the repository root:

```console
uvx --from "klayout-tools==0.10.9" klt erc --validate-spec layout/erc/pa-supply-spec.json
uvx --from "klayout-tools==0.10.9" klt erc --deck sg13g2 --top sg13g2_pa \
    --format json -o layout/reports/erc-klt-0.10.9.json \
    layout/pa/sg13g2_pa.gds layout/erc/pa-supply-spec.json > /dev/null
```

Exit `4` is the run's by-design status (the antenna half has no gate to
grade); gate on `erc_status: clean` in the report. Freshness:

```console
uvx --from "klayout-tools==0.10.9" klt erc --check layout/reports/erc-klt-0.10.9.json
uvx --from "klayout-tools==0.10.9" klt erc --check layout/reports/erc-klt-0.10.9.json --rerun
```

Both exit `0` with `status: match` on the committed report; the first
re-hashes the stream, the spec and the deck against the report's
provenance, the second also replays the run and diffs the verdict-bearing
fields. Regenerate the report, and then the record, whenever the GDS, the
spec or the pin moves. Run the command from the repository root: the report
records the spec's path as given, and `klt signoff` resolves it relative to
the report's own directory, then the checkout root, then its own working
directory.

Item 9 (runs every cold start for real, so it needs `scripts/setup-env.sh`
done, ngspice, a `python3` with numpy on `PATH`, and the batch fleet for the grid
benches; allow about two hours when the fleet is busy (106 minutes on
2026-12-25), and it appends a record under each bench's `records/`):

```console
KLT_SIM_BACKEND=batch uvx --from "klayout-tools==0.10.0" klt signoff \
    --attest 9 --inventory attest/item9.json -o evidence/item9.json
```

Set `KLT_SIM_BACKEND=batch` as shown: without it `sim/smoke/run_smoke.sh` runs
both inverter grids locally.

**The attesting `klt` here is the simulation pin, not the signoff pin**, and it
must equal `pins.tools.klt` in the inventory: `klt` 0.10.9 fails the attest
with `pin klt 0.10.0 (running 0.10.9)`. A 0.10.0 envelope grades item 9 `met`
under the 0.10.9 render below (checked 2026-12-25 with every cold start
replaced by `true`, which tests the pin and the grading, not the benches).
The command needs the inventory at 0.10.0; land that change together with the
regenerated envelope.

Order matters. The item-10 envelope hashes `README.md`, `LICENSE` and the CI
workflow byte-for-byte, so finish every edit to those first, then attest,
then render the record:

```console
uvx --from "klayout-tools==0.10.9" klt signoff \
    --attest 10 --inventory attest/item10.json -o evidence/item10.json
```

**Run that from a `python3` that already has `numpy` and `pytest`** -- a venv
is enough. The inventory's `unit-tests` check runs `python3 -m pytest`, and
`klt signoff --attest` removes its own virtualenv's `bin` directory from
`PATH` before running an inventory check, so the `python3` the check finds is
the host's. At 0.9.1 and at 0.10.9 (checked 2026-12-22), `uvx --with numpy
--with pytest` therefore does *not* reach it and the check fails with `No
module named pytest`; the `--with` recipe this file used to give never had
any effect (whether an earlier `klt` behaved differently was not measured). CI has no such split -- its `pip
install` puts `klt`, `numpy` and `pytest` in one interpreter. The same
applies to `--check`.

If `attest/item10.json` changed, update its `content_hash` in
`sg13g2-pa.json` (`sha256sum attest/item10.json`) before the next step.

```console
scripts/render-signoff.sh uvx --from "klayout-tools==0.10.9" klt \
    > manifests/sg13g2-pa.signoff.json
```

`klt signoff --manifest` exits `3` when at least one item is `unmet` (a valid
run: `unmet` with a per-item `reason` is the honest statement of the gap) and
`0` when every T1 item is `met`; the redirect still writes the record on `3`.

The CI gate uses this same command. It verifies the SHA-256 of the IHP
v0.3.0 LVS runset before klt rehashes the item 4 citation. With the runset
under `PDK_ROOT` or a PDK installation found by `sim/env.sh`, the render
works offline. Otherwise the script fetches
that one file from the pinned IHP commit into a temporary PDK root. A
mismatched runset fails the render. The full LVS replay still uses the PDK
installation as described above.

Any change that affects the verdict (new evidence, a manifest edit, a `klt`
pin bump — which also changes the bundled checklist) regenerates and commits
the record in the same PR. **Any later edit to `README.md`, `LICENSE` or the workflow drifts
the envelope and fails CI**; re-run the attest command above and regenerate
the record in the same PR. Check locally with
`./scripts/check-ci.sh` (below), or on its own with
`klt signoff --attest 10 --inventory attest/item10.json --check evidence/item10.json`
(exit `0` holds, `3` drifted).

## Freshness is CI-enforced

The gate is [`../scripts/check-ci.sh`](../scripts/check-ci.sh), which holds
the check list once and reads the `klt` pin from `klt.pin` in
[`../layout/toolchain.json`](../layout/toolchain.json), as
`layout/pa/generate.sh` and `layout/pa/check-connectivity.sh` do.
[`.github/workflows/signoff.yml`](../.github/workflows/signoff.yml) runs it on
every push and pull request, and `npm run check:ci` runs the same script
locally, so the two cannot check different things -- they did for six days
(issue #76, issue #80). It re-renders the record with the pinned `klt` and
byte-compares it against the committed one, so a manifest change without a
regenerated record fails, locally as well as in CI. A pin bump edits `klt.pin`
there and the workflow's own `pip install` (`klayout-tools==0.10.9` since
2026-12-22); the installed version is compared against that pin at run time
and a mismatch stops the run, so those two cannot drift silently. Locally the script needs a `python3` with `numpy` and `pytest`
(above) and reports a missing one by name (`PYTEST_ENV_INCOMPLETE`) instead of
failing inside `klt`.

The gate also re-attests items **1** and **10** against their committed
envelopes (`klt signoff --attest N --inventory attest/itemN.json --check
evidence/itemN.json`), so an envelope left stale behind a `klt` pin bump or an
edited input fails there too. Both checks run on a stock runner without the
PDK: item 1's only PDK-dependent check (`klt netlist --check`) is marked
`local_only` in the inventory, so `--check` skips it and compares hashes only.
Items 2, 3 and 9 are not re-attested in the gate — item 2 needs the GDS generator,
item 3 the DRC deck, and item 9 runs the benches. Item 11's ERC report is not
re-run there either; the record render does re-hash the stream it names and the
spec document it read against the report's own pins, so an edited spec or a
re-routed stream flips the item to `stale_evidence` and the byte-compare fails.

## Current verdict

`tier: null`, 6 of 11 T1 items met: design sources, layout stream, DRC, **LVS**
(since 2026-12-22), **power delivery** (since 2026-12-28) and repo hygiene.
Items 5-8 have `no_evidence`.

**Item 9 (testbenches shipped) is `unmet` / `stale_evidence` since
2026-12-22, and was `met` before.** The schematic's `Rb`, `Cin` and `Cblock`
became PDK devices ([decision record 0008](../spec/decision-records/0008-schematic-pdk-passive-models.md)),
so every DUT bench request changed: each process corner now loads the paired
`cap_<corner>` and `res_<corner>` sections beside its HBT section, and the
requests preload the resistor's compiled OSDI model. `klt signoff` re-hashes
the request files the item-9 envelope recorded, finds all ten DUT-bench
requests changed, and renders the item stale (`artifact_binding.members` names
them). The two inverter smoke requests are stale members too: they gained
`batch.capacity_wait_s: 600` (#112), with no change to their decks, corners or
measurements. The envelope is not regenerated because its attest runs every bench
cold and the batch fleet has not had the capacity: on 2026-12-22, and again on
2026-12-25, when `sim/mc-pilot`, `sim/psat-sweep` and `sim/smoke` failed their
cold starts on `batch_no_capacity` (600 s capacity wait exhausted). The attest
counted the other five cold starts as passed (50 of 54 checks), but one of them
lost coverage: `sim/ac-stability` returned success with 2 shards never launched,
so 18 of its 27 cells never ran (8 gave figures and 1 reached ngspice and
errored;
[record](../sim/ac-stability/records/20261225-074501-d773475e.md)). The
corner-matrix gate in `sim/env.sh` now fails a report with unrun units, and
still accepts cells that reached the simulator and errored.
[`sim/mc-pilot`'s refusal record](../sim/mc-pilot/records/20261225-075836-d773475e.md)
was rendered afterwards from that run's saved reports, with no resubmission.
A separate smoke run the same day
passed both inverter grids on the fleet with runner and client `klt` 0.10.0
([record](../sim/smoke/records/20261225-071358-c5acff52.md)). The cold-start
refresh is tracked in #351. What the 2026-11-24 attest established stands as a dated
fact: on the pre-0008 DUT the pinned attester passed 32 of 32 checks from a
submitter with the `batch-runner-submit` profile (the earlier 28/32 run of
2026-11-21, missing the profile, stays in `sim/mc-pilot/records/`). One
nominal cell of the regenerated ac-gain deck and of the bare psat deck was
simulated locally on 2026-12-22 (klt 0.10.0, ngspice-47) and passed; that is
a deck probe, not the attest.
[Attester envelope](../evidence/item9.json) · [Pilot record](../sim/mc-pilot/records/20261124-112846-1e34f506.md)

**Item 6 (Monte Carlo evidence) waits on ratification.** The mc-pilot
([`sim/mc-pilot/`](../sim/mc-pilot/), #174) established feasibility and
[DR 0005](../spec/decision-records/0005-statistical-rows.md) (PROPOSED)
classifies every ratified row and proposes the statistical rows; the item
stays `unmet` / `no_evidence` with a null citation until the operator
ratifies those rows (then a `klt yield` campaign supplies the citation) or
declares the item a gap. Nothing in the manifest cites item 6 today.

## T1 item 3 (DRC clean)

### The claim

`manifests/sg13g2-pa.json` cites
[`../layout/reports/drc-klt-0.10.9.json`](../layout/reports/drc-klt-0.10.9.json)
as item 3, and the record renders item 3 **`met`**: `citation.kind: "drc"`,
`check_status: "clean"`, `exit_status: 0`, `input_verified: true` against
`sha256:69cc51cc116ce8d88b7bf3c4d25ebde25e7aeb4dcd3c9a7224c2cf66749b43f8`
(`layout/pa/sg13g2_pa.gds`, the 150-unit-cell stream of 2026-12-25, with the
top-metal collector and ground distribution of issue #385). `klt drc --check` on the committed report reports
`status: match`, so the report is fresh against that stream and against deck
`sg13g2` `sha256:bcfa8067d9f73bdf8a5918df39d0209799a1b422e7191274f401bd5e8b01d208`
(the 0.10.9 deck).

Item 3's gap disclosure is **claimant-enforced, not tool-enforced** — `klt
signoff` grades the item on `status: "clean"` alone — so the `met` above is
not by itself evidence that the gaps were disclosed. The disclosure this
claim rests on is the rest of this section, and specifically:

- The `coverage` fields the checklist names, quoted verbatim from the cited
  envelope in "Coverage disclosure" below: `coverage.deck_scope`,
  `coverage.layers_in_stream_without_rules` (14 layers, non-empty),
  `coverage.rules_skipped` (14 rules, non-empty), `coverage.unchecked_rules`
  (6 rules) and `coverage.unmodeled_rules` (230 rules).
- Limits that the `coverage` block does **not** surface, set out in "What the
  `clean` does and does not cover" below: `cont.width.1` and `cont.space.1`
  are **vacuous** on this stream (zero square contacts); the foundry's
  `CntB.b1` bar-to-bar spacing rule is **not transcribed by this deck** and
  was never evaluated on the cells' contact bars; and the foundry's
  wide-line spacing and via-array rules, now listed as `unmodeled_rules`,
  are measured only by this repo's own `route.py --check-rules`.

This is a curated open-source deck's verdict on a simulated flow, not a
foundry signoff. No rule was waived, no deck was relaxed and the GDS was not
edited to obtain it.

### The report of record (2026-12-25, `klt` 0.10.9)

- Report: [`../layout/reports/drc-klt-0.10.9.json`](../layout/reports/drc-klt-0.10.9.json),
  `status: clean`, `violation_count: 0`, schema_version 3.
- Stream: `layout/pa/sg13g2_pa.gds`, sha256 `69cc51cc...` (the hash in
  `layout/pa/provenance.json`): 140 array unit cells, 10 bias-branch unit
  cells, the routing, `Rb`, the tap and the two 12-tile MIM arrays.
- Tool: `klt` 0.10.9 (`provenance.klt_reinstall_spec klayout-tools==0.10.9`,
  `klt_git_commit af4268097dde4c1abbd3bc862dd3fa95b6c5e952`), the pin
  `layout/pa/generate.sh` and the `signoff` workflow use. KLayout 0.30.14,
  the release 0.10.9 was tested against (`klayout_version_mismatch: false`).
  Deck `sg13g2`, content hash `sha256:bcfa8067d9f73bdf8a5918df39d0209799a1b422e7191274f401bd5e8b01d208`.
  PDK IHP-Open-PDK `fetched:0.3.0`.
- Command (from the repo root, after `scripts/setup-env.sh`, with
  `source sim/env.sh` for `PDK_ROOT`):
  `uvx --from klayout-tools==0.10.9 klt drc --format json --deck sg13g2 --top sg13g2_pa --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" layout/pa/sg13g2_pa.gds > layout/reports/drc-klt-0.10.9.json`
  (exit 0 = clean). Freshness:
  `uvx --from klayout-tools==0.10.9 klt drc --check layout/reports/drc-klt-0.10.9.json`
  (reports `match`); regenerate whenever the GDS hash changes.
- The earlier reports are kept as append-only evidence: the 0.9.1 reports
  (`drc-klt-0.9.1.json`, `drc-klt-0.9.1-20261210*.json`) on the one-cell-per-
  call streams, the foundry-deck runs of 2026-12-10, and the 0.7.0
  [`../layout/reports/drc.json`](../layout/reports/drc.json) (`status:
  violations`, 28), the record of the `cont.width.1` artifact below.
- Independent of the curated deck, the foundry's own decks (IHP-Open-PDK
  v0.3.0, KLayout 0.30.12) returned zero markers on this stream:
  `ihp-sg13g2.drc` with `tables=main`
  (`../layout/reports/drc-foundry-ihp-sg13g2-20261225.lyrdb`) and
  `sg13g2_maximal.drc`
  (`../layout/reports/drc-foundry-maximal-ihp-sg13g2-20261225.lyrdb`), which
  carries the `MIM.a/b/e/f/g/h` and slit rules the main runset lacks.
  Antenna rules were not run.

### The 28 `cont.width.1` violations were a deck artifact

The 28 `cont.width.1` violations previously recorded here were **not real
violations**. They were an artifact of the curated `klt` 0.7.0 `sg13g2` deck
applying the foundry's square-contact rule to the PDK's bar contacts. The
same stream re-run on `klt` 0.9.1 reports **`status: clean`, 0 violations**,
with `cont.width.1` still in `coverage.rules_checked` (the rule ran; it was
not dropped or relaxed). No deck was relaxed and no waiver is claimed.

### Why the 0.7.0 result was wrong

In the pinned PDK (IHP-Open-PDK v0.3.0) the foundry runset splits Cont (6/0)
into squares and bars before any Cont rule runs
(`libs.tech/klayout/tech/drc/ihp-sg13g2.drc`, "cont/contbar general
derivations"):

```ruby
cont_nseal = cont_drw.not(edgeseal_drw)
contbar    = cont_nseal.non_squares
cont_sq    = cont_nseal.not(contbar)
```

`Cnt.a` — the "min. and max. Cont width 0.16 µm" rule the curated deck
transcribes as `cont.width.1` — is measured on `cont_sq` **only**
(`rule_decks/feol/5_14_cont.drc`):

```ruby
cnt_a_l = cont_sq.without_bbox_width(cnt_a_value.um)
```

All 28 flagged polygons are 1.65 × 0.16 µm or 1.52 × 0.16 µm. Those are
non-squares, so the foundry runset routes them to `contbar` and `Cnt.a`
never sees them. Bars are governed by the separate 5.15 ContBar table
(`rule_decks/feol/5_15_contbar.drc`), which contains **no** bar width or
size rule at all — only `CntB.b1` (bar-to-bar space for a common run
> 5 µm) and `CntB.h1` (min. Metal1 enclosure), and `CntB.h1` explicitly
excludes the HBT cell: `contbar.not(npn13g2)`. The foundry deck therefore
treats these PDK-authored bars as legal geometry by construction.

`klt` 0.7.0's `cont.width.1` carried no layer selection, so it measured
every merged Cont polygon, bars included. `klt` 0.8.0 added
`layer_selection="squares"` to `cont.width.1` and `cont.space.1`, mirroring
upstream's `cont_sq`; the deck source cites klayout-tools issues #2943 and
#3139 for it. Both are closed, so no new tool issue was filed for this
cause — see "Residual gap" below for what was filed instead.

### The 0.9.1 report on the earlier stream (2026-12-10, superseded)

What follows is the 0.9.1 record as written on 2026-12-10, kept for its
stream and its coverage history; it is superseded for the committed stream
by the report of record above.

- Report: [`../layout/reports/drc-klt-0.9.1.json`](../layout/reports/drc-klt-0.9.1.json),
  `status: clean`, `violation_count: 0`, schema_version 3.
- Stream: `layout/pa/sg13g2_pa.gds`, sha256
  `1f34b8e9650c16c7096fc6b8330a6246037497233f9fc29e8ada898fbc5c2544` — the
  hash in `layout/pa/provenance.json`. The routed stream #330 landed; the
  report on the unrouted placement (sha256 `630bfca6...`) is superseded and
  stays in git history at commit `52bba4f5`.
- Tool: `klt` 0.9.1 (`provenance.klt_reinstall_spec`,
  `klt_git_commit 4d0d29be4fd991f499d59e783a908082d5e24c56`), the same pin
  `layout/pa/generate.sh` and the `signoff` workflow already use. KLayout
  engine 0.30.14 (`klt` warned it differs from the 0.30.12 it was tested
  against; `provenance.klayout_version_mismatch: true` — `klt` states the
  verdict is unaffected, counts such as `rules_skipped` may differ). Deck
  `sg13g2`, content hash
  `sha256:1c95db40596afc5412e216009bcf0b775d1d74895b32738447eccbc76336dd15`.
  PDK IHP-Open-PDK `fetched:0.3.0` (0.9.1 records
  `provenance.pdk.version`; 0.7.0 left it `null`).
- Command (from the repo root, after `scripts/setup-env.sh`, with
  `source sim/env.sh` for `PDK_ROOT`):
  `uvx --from klayout-tools==0.9.1 klt drc --format json --deck sg13g2 --top sg13g2_pa --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" layout/pa/sg13g2_pa.gds > layout/reports/drc-klt-0.9.1.json`
  (exit 0 = clean). Freshness:
  `uvx --from klayout-tools==0.9.1 klt drc --check layout/reports/drc-klt-0.9.1.json`
  (reports `match`); regenerate whenever the GDS hash changes.
- The superseded 0.7.0 report is kept as append-only evidence at
  [`../layout/reports/drc.json`](../layout/reports/drc.json) (`status:
  violations`, 28). It is the record of the artifact, not a current result.

### What the `clean` does and does not cover

This is simulated tooling output from a curated deck, not a foundry signoff.
Limits that travel with it (the 0.10.9 deck; the earlier deck's limits are
recorded under "The 28 `cont.width.1` violations" and below):

- **`cont.width.1` and `cont.space.1` are vacuous on this stream.** All 300
  merged Cont polygons in the GDS are bars (two per unit cell); there are
  **zero** square contacts, so `layer_selection="squares"` leaves both rules
  with nothing to measure. They nevertheless appear in `coverage.rules_checked`
  and `coverage.checked`. Their `clean` means "no square contacts exist
  here", not "square contacts were measured and passed".
- **The cells' contact bars get no size or spacing check from this deck.** The
  curated deck does not transcribe the `CntB.*` family. The foundry deck has
  no bar width rule either, so nothing is being hidden on size, but
  `CntB.b1` bar spacing is a real foundry rule that this run did not
  evaluate, and the coverage block does not disclose that, because 6/0 does
  have rules.
- **The foundry's wide-line spacing and via-array rules are `unmodeled`.**
  `M1.e`/`f`, `M2.e`/`f`, `M3.e`/`f` and `V1.b1`, `V2.b1` to `V4.b1` appear
  by name in `coverage.unmodeled_rules` (230 entries, with the fill, seal,
  antenna, latch-up, pad, slit and `M*.c/d` families). The routing keeps
  0.30 um between nets on Metal1 and Metal2, 0.50 um on Metal3 and a 0.50 um
  Via1-Via4 pitch, and `layout/pa/route.py --check-rules`, run by
  `layout/pa/generate.sh` on every stream it writes, evaluates those rules
  and every via's enclosure by the metal below and above it with KLayout's
  edge-pair checks: the expressions from (R), including the TopVia1, TopVia2, TopMetal1,
  TopMetal2 and `TM2.bR` ones added with issue #385, all 0 on the committed
  stream, and the 5 nm drawing grid on all routed geometry layers. That
  check is this repo's own, not the foundry deck's.
- **A via's enclosure is checked on both levels at 0.10.9.** The earlier
  deck looked at the lower metal only; 0.10.9 adds
  `metal2.enclosing.via1.1`, `metal3.enclosing.via2.1`,
  `metal4.enclosing.via3.1`, `metal5.enclosing.via4.1` and
  `topmetal1.enclosing.topvia1.1`, so `--check-rules` is now a second
  opinion rather than the only one.
- **Six pSD rules the deck knows are not evaluated** (`coverage
  .unchecked_rules`: `Cnt.g1`, `Cnt.g2`, `pSD.c`, `pSD.c1`, `pSD.d`,
  `pSD.d1`, all on 14/0), and `Rb`'s layers `28/0`, `52/0`, `111/0` and
  `128/0` and the Vmim layer `129/0` are drawn without rules, so the
  resistor body and the MIM via farms are not measured at all.
- **No min-area, max-width or density rule exists for any metal in this
  deck.**

### Residual gap filed

The `cont_sq` fix is upstream and closed. What remains is generic: a rule
narrowed by `layer_selection` grades `checked` even when the selection
empties its input, so a stream can earn `clean` with the rule listed as
checked and zero geometry measured — while rules with no input geometry at
all are correctly graded `inapplicable` / `no_applicable_geometry`. Filed
generically as
[`2AMLogic/klayout-tools#5435`](https://github.com/2AMLogic/klayout-tools/issues/5435)
per the friction protocol.

A second gap was filed with #330's routing, also generically:
[`2AMLogic/klayout-tools#9209`](https://github.com/2AMLogic/klayout-tools/issues/9209),
the foundry BEOL rules above that the curated deck does not transcribe, with
three `klt draw` fixtures that read `clean`.

### Coverage disclosure

Quoted verbatim from `coverage` in `drc-klt-0.10.9.json` (item 3's
disclosure, claimant-enforced; these must accompany any `clean` claim):

- `coverage.deck_scope`: `Act, Cnt, Cont upper-landing containment (curated), Gat, M1, M2, M3, M4, M5, MIM, NW, Offgrid, TM1, TM2, TV1, TV2, V1, V2, V3, V4, Via1 upper-landing containment (curated), Via2 upper-landing containment (curated), Via3 upper-landing containment (curated), Via4 upper-landing containment (curated), pSD`
- `coverage.layers_in_stream_without_rules` (drawn in the GDS, no rule in the
  deck): `8/2, 10/2, 26/0, 28/0, 30/2, 30/25, 33/0, 51/0, 52/0, 111/0, 128/0, 129/0,
  134/2, 134/25`
- `coverage.rules_skipped` (14 rules): `nwell.enclosing.nactiv.1, nwell.enclosing.nactiv.dig.1, nwell.enclosing.nactiv.hv.1, nwell.enclosing.pactiv.1, nwell.enclosing.pactiv.dig.1, nwell.enclosing.pactiv.hv.1, nwell.space.1, nwell.space.nactiv.1, nwell.space.nactiv.dig.1, nwell.space.nactiv.hv.1, nwell.space.pactiv.1, nwell.space.pactiv.dig.1, nwell.space.pactiv.hv.1, nwell.width.1`
- `coverage.unchecked_rules` (6 rules): `Cnt.g1, Cnt.g2, pSD.c, pSD.c1, pSD.d, pSD.d1`
- `coverage.unmodeled_rules` (foundry rules the deck does not model, 230):
  `AFil.a, AFil.a1, AFil.b, AFil.c, AFil.c1, AFil.d, AFil.e, AFil.g, AFil.g1, AFil.g2, AFil.g3, AFil.i, AFil.j, Ant.a, Ant.b_Metal1, Ant.b_Metal2, Ant.b_Metal3, Ant.b_Metal4, Ant.b_Metal5, Ant.b_TopMetal1, Ant.b_TopMetal2, Ant.c, Ant.d_TopVia1, Ant.d_TopVia2, Ant.d_Via1, Ant.d_Via2, Ant.d_Via3, Ant.d_Via4, Ant.e_Metal1, Ant.e_Metal2, Ant.e_Metal3, Ant.e_Metal4, Ant.e_Metal5, Ant.e_TopMetal1, Ant.e_TopMetal2, Ant.f_TopVia1, Ant.f_TopVia2, Ant.f_Via1, Ant.f_Via2, Ant.f_Via3, Ant.f_Via4, Ant.g, Ant.h, Ant.i, GFil.a, GFil.b, GFil.c, GFil.d, GFil.e, GFil.f, GFil.g, GFil.i, GFil.j, Gat.a3, Gat.a4, LU.a, LU.c, LU.c1, LU.d, LU.d1, M1.c1, M1.d, M1.e, M1.f, M2.c, M2.c1, M2.d, M2.e, M2.f, M3.c, M3.c1, M3.d, M3.e, M3.f, M4.c, M4.c1, M4.d, M4.e, M4.f, M5.c, M5.c1, M5.d, M5.e, M5.f, NW.b1, Pad.a1, Pad.aR, Pad.bR, Pad.d, Pad.d1R, Pad.dR, Pad.gR, Pad.jR, Pad.kR, Pas.a, Pas.b, Pas.c, Seal.a_Activ, Seal.a_Metal1, Seal.a_Metal2, Seal.a_Metal3, Seal.a_Metal4, Seal.a_Metal5, Seal.a_TopMetal1, Seal.a_TopMetal2, Seal.a_pSD, Seal.b_activ, Seal.b_metal1, Seal.b_metal2, Seal.b_metal3, Seal.b_metal4, Seal.b_metal5, Seal.b_psd, Seal.b_topmetal1, Seal.b_topmetal2, Seal.c, Seal.c1.Via1, Seal.c1.Via2, Seal.c1.Via3, Seal.c1.Via4, Seal.c2, Seal.c3, Seal.d.Cont, Seal.d.TopVia1, Seal.d.TopVia2, Seal.d.Via1, Seal.d.Via2, Seal.d.Via3, Seal.d.Via4, Seal.e, Seal.f.Activ, Seal.f.Metal1, Seal.f.Metal2, Seal.f.Metal3, Seal.f.Metal4, Seal.f.Metal5, Seal.f.TopMetal1, Seal.f.TopMetal2, Seal.f.pSD, Seal.k, Seal.l, Seal.m, Seal.n, Slt.a.M1, Slt.a.M2, Slt.a.M3, Slt.a.M4, Slt.a.M5, Slt.a.TM1, Slt.a.TM2, Slt.b.M1, Slt.b.M2, Slt.b.M3, Slt.b.M4, Slt.b.M5, Slt.b.TM1, Slt.b.TM2, Slt.c.M1, Slt.c.M2, Slt.c.M3, Slt.c.M4, Slt.c.M5, Slt.c.TM1, Slt.c.TM2, Slt.e.M1, Slt.e.M2, Slt.e.M3, Slt.e.M4, Slt.e.M5, Slt.e.TM1, Slt.e.TM2, Slt.e1_M1, Slt.e1_M2, Slt.e1_M3, Slt.e1_M4, Slt.e1_M5, Slt.e1_TM1, Slt.e1_TM2, Slt.f.M1, Slt.f.M2, Slt.f.M3, Slt.f.M4, Slt.f.M5, Slt.f.TM1, Slt.f.TM2, Slt.g.M5, Slt.g.TM1, Slt.h1, Slt.h2.M2, Slt.h2.M3, Slt.h2.M4, Slt.h2.M5, Slt.h3, Slt.h4, Slt.i_M1, Slt.i_M2, Slt.i_M3, Slt.i_M4, Slt.i_M5, Slt.i_TM1, Slt.i_TM2, TGO.a, TGO.b, TGO.c, TGO.d, TGO.e, TGO.f, TM1.c, TM1.d, TM1Fil.a, TM1Fil.a1, TM1Fil.b, TM1Fil.c, TM1Fil.d, TM2.bR, TM2.c, TM2.d, TM2Fil.a, TM2Fil.a1, TM2Fil.b, TM2Fil.c, TM2Fil.d, V1.b1, V1.c1, V2.b1, V2.c1, V3.b1, V3.c1, V4.b1, V4.c1`

`coverage.skipped` is `[]`, `coverage.nothing_checked` is `false`,
`coverage.marker_blind_layers_in_stream` is `[]`, and all 14 `rules_skipped`
entries also appear in `coverage.inapplicable` with reason
`no_applicable_geometry`. `coverage.layers_checked` is
`1/0, 1/20, 5/0, 6/0, 7/21, 8/0, 10/0, 14/0, 19/0, 29/0, 30/0, 36/0, 49/0, 50/0, 63/0, 66/0, 67/0, 125/0, 126/0,
133/0, 134/0` and `coverage.rules_checked` has 54 rules: `activ.enclosing.cont.1,
activ.space.1, activ.width.1, cont.ongrid.1, cont.space.1, cont.width.1,
gatpoly.enclosing.cont.1, gatpoly.separation.activ.1, gatpoly.space.1,
gatpoly.width.1, metal1.enclosing.cont.1, metal1.enclosing.via1.1,
metal1.space.1, metal1.width.1, metal2.enclosing.via1.1,
metal2.enclosing.via2.1, metal2.space.1, metal2.width.1,
metal3.enclosing.via2.1, metal3.enclosing.via3.1, metal3.space.1,
metal3.width.1, metal4.enclosing.via3.1, metal4.enclosing.via4.1,
metal4.space.1, metal4.width.1, metal5.enclosing.mim.1,
metal5.enclosing.topvia1.1, metal5.enclosing.via4.1, metal5.space.1,
metal5.width.1, mim.enclosing.topvia1.1, psd.area.1, psd.space.1,
psd.width.1, topmetal1.enclosing.topvia1.1, topmetal1.space.1,
topmetal1.width.1, topmetal1.enclosing.topvia2.1,
topmetal2.enclosing.topvia2.1, topmetal2.space.1, topmetal2.width.1,
topvia1.space.1, topvia1.width.1, topvia2.space.1, topvia2.width.1, via1.space.1,
via1.width.1, via2.space.1, via2.width.1, via3.space.1, via3.width.1,
via4.space.1, via4.width.1`, two of which (`cont.width.1`, `cont.space.1`)
measured nothing, as above. The layers the HBT cell, the resistor and the
pin shapes draw without rules are not DRC-checked at all, so this `clean`
does not cover them.

Relative to the 0.9.1 report on the one-cell-per-call stream, the 0.10.9
deck brought 28 rules into `rules_checked` (the Metal4, Metal5, TopMetal1,
TopVia1, Via3 and Via4 families, the gatpoly rules, the upper-metal via
enclosures and `cont.ongrid.1`) and lists the wide-line and via-array
families as `unmodeled_rules` instead of leaving them unmentioned; the
0.7.0-to-0.9.1 history is under "The 28 `cont.width.1` violations" below.

### What would take item 3 back to `unmet`

The citation is pinned to one stream and one deck, so it is not durable by
itself:

- The GDS changes (`layout/pa/generate.sh` re-run with a different result).
  `klt drc --check` then reports `drifted`, `input_verified` goes `false`,
  and the item is `unmet` until the DRC is re-run on the new stream and both
  the report and the record are regenerated in the same PR.
- The `klt` pin or the deck moves. A different deck content hash is a
  different measurement. Keep the layout and signoff pins in sync with
  `klt.pin` in [`../layout/toolchain.json`](../layout/toolchain.json).
- The re-run is not `clean`. That is reported as not clean and item 3 goes
  back to `unmet` with its `reason`; the deck is not relaxed and no rule is
  waived to recover a `met`.

Item 4 (LVS) is a separate item; its record is under "T1 item 4 (LVS clean)"
below. A DRC re-run that is not `clean` and an LVS re-run that is not `match`
are each reported as such.

## T1 item 4 (LVS clean)

### The claim

`manifests/sg13g2-pa.json` cites
[`../layout/reports/lvs-runset-klt-0.10.9.json`](../layout/reports/lvs-runset-klt-0.10.9.json)
as item 4, and the record renders item 4 **`met`** (since 2026-12-22):
`citation.kind: "lvs"`, `check_status: "match"`, `exit_status: 0`,
`engine: "klayout-runset"`, `input_verified: true` against the stream's hash
`sha256:69cc51cc...` (the report's `provenance.input.content_hash`, the value
the manifest pins), `runset_content_hash
sha256:e01bcb1ec5858e8069bade8f7fd7ec28c1026fc2fd0590e8f611d3398a5bbbd7`
(resolved by the grader's allowlist to IHP-Open-PDK `v0.3.0`, commit
`5cccb161`), `reference_drift.state: "current"` for
`layout/pa/lvs-reference.spice` (`sha256:2f67c671...`, the decision record
0007 derivation of the item-1 netlist), and `coverage_qualification:
"partial_coverage"` with 40 runset classes `declared_not_recognized`, every
one of them a class this block does not instantiate (disclosure only, issue
#6902). The closing run is recorded under "The closing run (2026-12-22)"
below; the two earlier attempts, each recorded as it came out, follow it.

**The one warning, and the two statuses the checklist asks for.** The report's
`mismatches` holds exactly one entry, severity `warning`: `pin 'VB' of circuit
'sg13g2_pa' is present only on the layout side, but the runset's own compare
graded the pin pair matched (Match)`. `VB` is an internal net in the schematic
and a labelled net in the layout (the label names it for the connectivity
check), so the runset extracts it as a top-level pin the reference does not
list; the compare paired it with the reference's internal `VB` net and the
item-4 grade is not affected. `power_connectivity.status` is
**`unchecked`**: `no subcircuit instance in the runset's extracted netlist
declares a power/ground-named pin -- the extraction carries no instance-level
power connectivity to check`. The checklist accepts `unchecked` for this item
(the question was never asked, not "verified"). For item 11 the analog
column does not need `"match"` either: that requirement belongs to the
branch citing a place-and-route PDN, and this block's branch instead reads
the supply pairing out of `net_correspondence` ("T1 item 11 (power
delivery)" below), which `unchecked` leaves intact. `body_verification` is
**`null`**: the
`klayout-runset` engine emits no `body_verification` block (the foundry runset
does its own extraction and compare), so no body was verified by this report
and none is claimed.

No deck was relaxed, no device was hand-edited and no netlist was substituted
to obtain the `match`.

### The closing run (2026-12-22, re-run 2026-12-25)

Re-run on 2026-12-25 on the stream with the top-metal distribution (issue
#385), same reference, runset and `klt` pin: `status: match` with the same
counts and the same single warning. The text below describes that report.

Made after the three prerequisites closed: the layout draws every unit cell
of DR 0003's sizing (140 on the array, 10 on the bias branch), the schematic
states its passives as PDK devices at the drawn geometry (decision record
0008), and `klt` 0.10.9 runs and grades the report. Simulated tooling output
on the PDK's own runset, not a signoff.

- Report: [`../layout/reports/lvs-runset-klt-0.10.9.json`](../layout/reports/lvs-runset-klt-0.10.9.json),
  `status: match`, `mismatch_count: 1` (the warning above), `error_count: 0`,
  schema_version 3, `engine: "klayout-runset"`, `reference_conversion:
  {form: "subckt-call", native_cards: true}`. Counts: nets 6 layout / 6
  reference / **6 matched**; devices 5 / 5 / **5 matched**; pins 6 / 5 / 5
  matched. `net_correspondence` pairs `COLL`, `GND`, `RFIN`, `RFOUT`, `VB`
  and `VREF` by name. `sg13g2_passive_pairing.status: "all_devices_paired"`.
- The **device census**, the tier document's fourth runset condition:
  `device_census.layout` `{npn13G2: 2, rppd: 1, cap_cmim: 2}`,
  `device_census.reference` `{NPN13G2: 2, RPPD: 1, CAP_CMIM: 2}` and
  `device_census.reference_source` `{NPN13G2: 2, RPPD: 1, CAP_CMIM: 2}`:
  equal, case-folded, with the reference-source evidence present. The two
  `npn13G2` devices are the runset's simplification of the 140 parallel array
  units (`m=140`) and the 10 bias units (`m=10`); the reference's 14 cards of
  `Nx=10` and `XQref`'s one simplify to the same two multipliers, and the
  compare found the device parameters equal. Each capacitor is twelve
  `cap_cmim` units (`m=12`), `Rb` one `rppd` of 0.5 x 1.675 um.
- Tool: `klt` 0.10.9 (`klt_git_commit af4268097dde4c1abbd3bc862dd3fa95b6c5e952`,
  `klt_reinstall_spec klayout-tools==0.10.9`), KLayout application 0.30.12
  (`provenance.klayout_version` and `provenance.runset
  .klayout_application_version`), pip klayout module 0.30.14
  (`klayout_module_version`). Runset `sg13g2.lvs`, content hash
  `sha256:e01bcb1ec5858e8069bade8f7fd7ec28c1026fc2fd0590e8f611d3398a5bbbd7`,
  the digest `signoff_runset.PINNED_RUNSETS` holds for IHP-Open-PDK v0.3.0;
  `comparison_mode: "foundry_runset"` (the runset unmodified),
  `strict_top_port_mode: true`, `deck_vars: {}`, `engine_error_lines: []`.
  IHP-Open-PDK `fetched:0.3.0`.
- Inputs. Layout `layout/pa/sg13g2_pa.gds`, sha256
  `69cc51cc116ce8d88b7bf3c4d25ebde25e7aeb4dcd3c9a7224c2cf66749b43f8`.
  Reference `layout/pa/lvs-reference.spice`, sha256
  `2f67c671b8818b3ed2e2103a79182914a31fb3c57b27f828d0c0f3120c671c66`, the
  whole include closure (one file), derived by
  [`../layout/pa/lvs_reference.py`](../layout/pa/lvs_reference.py) from
  `design/netlist/sg13g2-pa.spice` (sha256 `d4b19390...`, the hash
  `evidence/item1.json` records) by decision record 0007's three steps and
  nothing else; `python3 -I layout/pa/lvs_reference.py --check` reports
  `match`. Its device cards are the schematic's own: 15 `npn13G2` calls of
  `Nx=10`, `XRb VB VREF GND rppd w=0.5u l=1.675u m=1 b=0`, and the two
  `cap_cmim` cards of 12 x 74.5 um, `Cin VB RFIN` and `Cblock COLL RFOUT`.
  `reference.form: "subckt-call"` has `klt` convert them to the native cards
  the IHP reader accepts (`Q<n> ... npn13G2 le=900n we=70n m=<Nx>`,
  `R<n> A B SUB rppd ...`, `C<n> PLUS MINUS cap_cmim ...`), which is how the
  attempt of 2026-12-10's reader failure is avoided: there are no ideal value
  cards left to collide.
- Request: [`../layout/pa/lvs-runset.request.json`](../layout/pa/lvs-runset.request.json),
  the committed GDS on `sg13g2_pa` against the reference on `sg13g2-pa`, the
  runset named as the `$PDK_ROOT` token. Command, from the repo root after
  `source sim/env.sh` (the request is read from stdin so its paths resolve
  against the root; see "Regenerate"):
  `uvx --from "klayout-tools==0.10.9" klt lvs --format json - < layout/pa/lvs-runset.request.json > layout/reports/lvs-runset-klt-0.10.9.json`
  (exit 0). Freshness: `klt lvs --check` on the committed report reports
  `status: match` with `environment.layout_sha256`,
  `environment.reference_sha256` and `provenance.runset.content_hash` all
  `[OK]`, and so does `--check --rerun`, which re-runs the compare and diffs
  the verdict-bearing fields.
- What the compare does not see. The runset's simplification folds the 140
  array units into one device before the compare, so the report proves the
  **multiplier** `m=140`, not which 140 cells carry it: that each of the 150
  unit cells sits on its netlist net is the connectivity record's finding
  (`../layout/reports/connectivity-klt-0.10.9-20261225.json`, 508 of 508
  probes). The substrate tap is extracted as no device. `VB`'s layout-only
  pin is the one warning. `body_verification` is `null` on this engine, and
  `power_connectivity` is `unchecked`.

### The staged run (2026-12-06)

Made on the unrouted placement, the stream as it stood then. This part
records what that run found.

### Result in one line

Simulated tooling output from a curated deck, not a signoff, on the unrouted
stream:

**0 of 15 `npn13G2` instances are recognised.** The curated `sg13g2` extraction
deck at `klt` 0.9.1 extracts **no device at all** from
`layout/pa/sg13g2_pa.gds` (`device_count: 0`), and `klt lvs` against the item-1
netlist does not run: it exits `1` before any compare, because KLayout's SPICE
reader has no element type for the netlist's `I` card (`Iref`).

### The device census (`klt extract --no-netlist`)

- Report: [`../layout/reports/extract-klt-0.9.1.json`](../layout/reports/extract-klt-0.9.1.json),
  `status: extracted`, schema_version 4. `--no-netlist` is the census-only
  mode: it writes no netlist anywhere and reports `netlist_path` and
  `netlist_sha256` as `null`; the counts are those of a normal run.
- Stream at the time of the run: `layout/pa/sg13g2_pa.gds`, sha256
  `630bfca67b12d51f1d422ecf3221252f480e128e33a39c825e9201c4408135ee`, the
  unrouted placement, the hash `layout/pa/provenance.json` recorded and items
  2 and 3 pinned then. That run did not regenerate or edit the GDS. #330 has
  since routed the stream (sha256 `1f34b8e9...`), so this report binds a hash
  that is no longer the committed one: `klt extract --check` on it now reports
  `drifted` (exit 3) on `provenance.input.content_hash`. It is left as the
  record of the staged run; the closing run supersedes it.
- Tool: `klt` 0.9.1 (`klt_reinstall_spec klayout-tools==0.9.1`,
  `klt_git_commit 4d0d29be4fd991f499d59e783a908082d5e24c56`), the pin
  `layout/toolchain.json` names and the item-3 report ran with. KLayout engine
  0.30.14; `klt` 0.9.1 was tested against 0.30.12. This run printed no version
  warning and the extract envelope has no `klayout_version_mismatch` field,
  unlike the DRC and smoke LVS envelopes. Deck `sg13g2`, content hash
  `sha256:1c95db40596afc5412e216009bcf0b775d1d74895b32738447eccbc76336dd15`,
  the deck hash the item-3 report records. PDK IHP-Open-PDK `fetched:0.3.0`.
- Command (from the repo root, after `scripts/setup-env.sh`, with
  `source sim/env.sh` for `PDK_ROOT`):
  `uvx --from klayout-tools==0.9.1 klt extract --format json --no-netlist --deck sg13g2 --top sg13g2_pa --pdk ihp-sg13g2 --pdk-root "$PDK_ROOT" layout/pa/sg13g2_pa.gds > layout/reports/extract-klt-0.9.1.json`
  (exit 0). Freshness:
  `uvx --from klayout-tools==0.9.1 klt extract --check layout/reports/extract-klt-0.9.1.json`
  reported `status: match`, exit 0 against the unrouted stream. It re-hashes
  the stream and the deck only, and ran here with and without `PDK_ROOT` set.
  Against the routed stream it reports `drifted`, exit 3, as above. Two runs
  of the command differed only in the report's `timing` block.

What the report says, field by field:

| Field | Value |
|---|---|
| `device_count`, `device_counts` | `0`, `{}`: no device of any class |
| `device_classes` | the nine classes this deck can recognise: `nfet, pfet, cap_cmim, rfcmim, cap_cmomi, cap_cmomf, resistor, dantenna, dpantenna`. No bipolar class. |
| `net_count`, `nets` | 1: `vsubs`, the substrate net. No drawn net is extracted. |
| `pin_count` | 1 (`vsubs`); no named pin exists (warning 2) |
| `warnings` | 5, quoted below |
| `dead_metal` | 168 clusters, 168 shapes: 42 on 8/0, 14 on 10/0, 112 on 19/0 |
| `ignored_layers` | 5 layers carrying 11 shapes: `1/20, 26/0, 33/0, 51/0, 63/0` |
| `device_recognition_only_layers` | `7/21` (1 shape), `8/2` (2), `10/2` (1) |
| `missing_flavour_markers` | `hv`, marker 44/0 |
| `unsupported_devices`, `dummy_devices_dropped` | `[]`, `0` |

`coverage.declared_not_recognized`, the field issue #39 asks to record,
is emitted by the `klayout-runset` engine only. Neither curated-deck envelope
committed here has a `coverage` block, so the census is read from
`device_count`, `device_classes` and the first warning.

### Reference side

`design/netlist/sg13g2-pa.spice` (sha256
`b10bc89410f84bd0051a7009fd1648c1d12a46bda2ffebfc54bd0e6e33f056c6`, the hash
`layout/pa/provenance.json` records) declares 15 `npn13G2` instances, `XQ1`
to `XQ14` and the bias device `XQref`, each `Nx=10`; plus `Rb` (R), `Lchoke`
(L), `Cblock` and `Cin` (C); and the current source `Iref` (I). The GDS as it
stood then placed 14 of the 15 HBTs (`XQ1` to `XQ14`); `XQref` and the four
passives were not drawn ([`../layout/README.md`](../layout/README.md)).

The staged census is therefore: **declared 15, drawn 14, recognised 0.**

### The as-is `klt lvs` run: exit 1, no report

- Request: [`../layout/pa/lvs.request.json`](../layout/pa/lvs.request.json),
  shaped like `layout/smoke/lvs-pdk-cdl.request.json`: the committed GDS on
  the curated deck against the item-1 netlist **as committed**, with no
  conversion form.
- Result: **exit `1`, empty stdout.** The envelope `klt` wrote to stderr is
  committed verbatim as
  [`../layout/reports/lvs-klt-0.9.1.error.json`](../layout/reports/lvs-klt-0.9.1.error.json).
  Its message, with the two absolute paths shortened to `<checkout>`:

  ```
  could not parse reference netlist '<checkout>/design/netlist/sg13g2-pa.spice':
  Not a known element type: 'I' in <checkout>/design/netlist/sg13g2-pa.spice, line 21 in Netlist.read
  ```

  Line 21 is `Iref VCC VREF 1m`. The committed file keeps the full paths of
  the checkout the run was made in.
- Command, from the repo root:
  `uvx --from klayout-tools==0.9.1 klt lvs --format json layout/pa/lvs.request.json`.
  Two runs produced byte-identical stderr.
- `Iref` is the only card the reader rejects. Read with the pinned wheel's
  `klayout.db` 0.30.14, `R`, `C`, `L`, `D` and `X` cards parse, including an
  `X` card naming an undefined subcircuit; `V`, `I`, `E`, `G`, `F`, `H`, `K`
  and `B` do not. `Lchoke` is therefore not a second blocker.
- Adding `reference.form: "subckt-call"` with `reference.deck: "sg13g2"`, the
  settings of `layout/smoke/lvs-simform.request.json`, gives the same exit and
  the same message. `npn13G2` is not in that deck's reference device table, so
  the conversion leaves the card alone and the reader stops at the same line.
- **No compare ran.** There is no `status`, no `counts`, no `mismatches` and no
  **`body_verification` status**: that field exists only in an LVS report, and
  none was produced. Item 4's `power_connectivity.status` condition is likewise
  unreached. Nothing in this change says `match`, `mismatch` or `verified`
  about the PA.

### Why the HBTs are not recognised, and why no tool issue was filed for it

The curated deck declines to declare SiGe HBTs. That is a recorded decision in
the pinned wheel, not an oversight: `decks/sg13g2.py` at 0.9.1, section "SiGe
HBTs -- investigated, declined (issue #1232)", explains that SG13G2's own LVS
deck extracts `npn13G2` with a hand-written `CustomBJTExtractor` that measures
each instance's `Nx` and `m` from its drawn emitter geometry, tells
`npn13G2`, `npn13G2l` and `npn13G2v` apart by size-filtered regions, and gives
them a fourth, substrate, terminal, none of which the deck's `BipolarDevice`
model expresses. The same section states the consequence this run shows:
"A drawn SiGe HBT continues to extract as ordinary unconnected geometry
(a `klt lvs` `device.unmatched`/short, never a wrong device)".

The report's first warning is the tool saying so about this stream, verbatim:

> 14 candidate 'dantenna' regions match every other drawn-layer predicate of that device class but are missing its device-recognition marker Recog.diode (99/31) -- so this geometry extracted as no device at all rather than as a diode, and the zero device count for this class is not evidence that the layout contains none. Draw the missing layer(s), or run `klt deck devices --deck sg13g2 --class dantenna` for the class's complete marker/requires/excludes set. See docs/cli/extract.md's 'Marker-gated and predicate-gated device classes' section. Note: this geometry also matches SiGe HBT (npn13G2/npn13G2l/npn13G2v), a device family this deck does not model, so it is probably not a diode at all -- see the sg13g2.py docstring section 'SiGe HBTs -- investigated, declined (issue #1232)'.

Fourteen regions, one per placed cell: the HBTs are not devices to this deck.

The reference side has the same gap. `npn13G2` is not in the deck's reference
device table either (`pdk_models._BIPOLAR_MODEL_TABLE` at 0.9.1 holds sky130
`pnp` entries only), so a readable reference would not have given a
device-level compare of the HBTs: the reader takes an `XQ<n> … npn13G2 Nx=10`
card as a call to an undefined subcircuit, an instance of an empty circuit
rather than a device (checked 2026-12-06 with the pinned wheel's reader on a
four-line netlist).

Upstream state, each read on 2026-12-06 and all closed:

- [`klayout-tools#1232`](https://github.com/2AMLogic/klayout-tools/issues/1232):
  the curated deck has no SiGe HBT recognition. Closed as declined.
- [`klayout-tools#2864`](https://github.com/2AMLogic/klayout-tools/issues/2864):
  operator ruling of 2026-10-08 that the PDK's own KLayout LVS runset is the
  accepted route for SG13G2 bipolars.
- [`klayout-tools#2870`](https://github.com/2AMLogic/klayout-tools/issues/2870):
  the tiers accept a PDK-runset LVS report as evidence for T1 item 4, under
  its pinned-runset conditions.
- [`klayout-tools#4397`](https://github.com/2AMLogic/klayout-tools/issues/4397):
  live verification that the `klayout-runset` engine recognises `npn13G2` on
  the PDK's own golden testcase. Closed 2026-11-23 as completed, measured on a
  klt 0.9.3 development build, not on the 0.9.1 pinned here. Its record also
  notes that citing such a report for item 4 graded
  `unmet` / `runset_unrecognised_device` at that build.
  `layout/pa/provenance.json` cites #4397 as the tracker for "extraction/LVS
  recognition of npn13G2"; the curated deck's position did not change with it.
  Recognition comes from the runset route.

No new issue is filed for the HBT gap: it is tracked and ruled on upstream,
and a duplicate would add nothing.

### Friction filed

The `I` card is a different gap and had no upstream issue. Filed generically
per the friction protocol as
[`2AMLogic/klayout-tools#9183`](https://github.com/2AMLogic/klayout-tools/issues/9183):
`klt lvs` cannot read a reference netlist that contains a source card.
KLayout's reader rejects every independent and controlled source letter
(`V`, `I`, `E`, `G`, `F`, `H`, `K`, `B`), the run exits `1` with no report, and
no request option drops sources with an in-band disclosure. The issue carries a
design-free repro and the reader-level matrix.

### The five warnings

Quoted from the report's `warnings`; the first is quoted in full above.

2. ``found 0 pin-name label(s) on any of this deck's label layers (5/1, 8/25, 10/25, 30/25, 50/25, 67/25, 126/25, 134/25) anywhere in 'sg13g2_pa' -- no net can be named, so 0 top-level pins will be promoted below and `klt lvs` will have no net/device anchor to seed a match against a reference netlist.``
3. ``168 routing-stack clusters (168 shapes on 10/0, 19/0, 8/0) join no extracted net -- no via lands on this geometry and no same-layer wiring touches it, so it is invisible to the extracted netlist and to every downstream `klt lvs`/`klt sim` view; deliberate dead metal (artwork, fill) is expected here, unexplained dead metal usually means the connection you intended is missing``
4. ``deck 'sg13g2' declares MOS flavour 'hv' scoped by marker layer 44/0, but that layer has no shapes in the layout; every MOS device binds to the deck's default flavour``. Not applicable: this stream has no MOS.
5. ``5 layers (1/20, 26/0, 33/0, 51/0, 63/0) carrying 11 shapes are outside 'sg13g2' deck's connectivity graph -- this geometry is invisible to extraction``

### What the census does and does not cover

This is simulated tooling output from a curated deck, not a signoff. Limits
that travel with it:

- **`device_count: 0` does not mean the placement is empty.** Fourteen HBT
  cells are drawn. The deck has no class to extract them into, so they are
  invisible to the extracted netlist except as unconnected geometry.
- **The 168 dead-metal clusters are the placed cells' own shapes.** Twelve per
  placed cell (3 on 8/0, 1 on 10/0, 8 on 19/0), uniform across the 14 cells:
  the shapes drawn inside each PDK `npn13G2` cell on the deck's `metal0`,
  `metal1` and `via0` layers. Nothing joins them, because no device connects
  them and nothing is routed to them. In that run that was the unrouted
  placement, not a missing connection in a drawn route; on the routed stream
  `dead_metal` is empty (`../layout/reports/connectivity-klt-0.9.1-20261207-r3.json`).
- **Five layers carrying 11 shapes are outside the deck's connectivity graph**
  (`1/20, 26/0, 33/0, 51/0, 63/0`), and three more are recognition-only
  (`7/21, 8/2, 10/2`). They are invisible to this extraction.
- **No pin exists.** No label is drawn on any of the deck's label layers, so
  `klt lvs` would have had no net or device anchor against any reference.

### What the staged run left open

As written on 2026-12-06, after the operator ruling gated the closing run on
#330. The closing-run attempt below is where each of the three stands.

1. **The complete layout.** #330 landed the array wiring on 2026-12-07:
   collectors to `COLL`, bases to `VB`, emitters to `GND`, pin shapes and
   name labels for `RFIN`, `RFOUT`, `VCC` and `GND` and labels on `COLL` and
   `VB`. Still undrawn: `XQref`, `Rb`, `Cin`, `Cblock`, an inductor decision
   for `Lchoke` (decision record 0001, D-1) and any substrate tie for the
   HBTs' fourth terminal.
2. **A reference `klt lvs` can read.** The item-1 netlist's `Iref` card stops
   the reader (#9183). Either the schematic's bias source becomes a
   layout-realisable element, which is a design change through `spec/`, or the
   LVS reference is a derivation that drops it, which needs a recorded decision
   on which file is the reference of record. No derived reference is committed
   in this change and the netlist is not edited to fit the placement.
3. **An engine that recognises the HBTs.** The curated deck does not. The
   PDK-runset route is the accepted one (#2864), admissible for devices the
   curated deck does not recognise under its pinned-runset conditions (#2870).
   No runset run was made in the staged run, and whether the pinned `klt`
   0.9.1 carries the SG13G2 runset pin was not checked.

### The closing-run attempt (2026-12-10)

Made on the committed layout (GDS sha256 `83c6fc42...`, the stream items 2
and 3 pin), after #330 and #334 routed the array and #344 drew `XQref`, `Rb`,
`Cin`, `Cblock` and the substrate tap, and after decision record 0007 fixed
the LVS reference treatment. Simulated tooling output, not a signoff.

**The reference.** Decision record 0007's derivation of the item-1 netlist,
written and run by
[`../layout/pa/lvs_reference.py`](../layout/pa/lvs_reference.py): delete the
`Lchoke` and `Iref` cards; append `COLL` and `VREF` to the `.subckt` port list
after `GND`, in that order; change nothing else. The netlist is not edited.
The derived text is committed as
[`../layout/pa/lvs-reference.spice`](../layout/pa/lvs-reference.spice), sha256
`7f9d25f56bb51afd40e9ab82738eec381076394f16203997ab5e0e43de5a1c9d`, and
both hashes are in
[`../layout/pa/lvs-reference.provenance.json`](../layout/pa/lvs-reference.provenance.json):
the source is `b10bc894...`, the hash `layout/pa/provenance.json` records.
The tool refuses, by name, a netlist of any other shape, and `--check` holds
the committed copy to the derivation (the unit tests run it).

**The engine.** The PDK-runset path the tiers accept for a device family the
curated deck does not recognise (klayout-tools#2864, #2870): `klt lvs` with
`"engine": "klayout-runset"` runs IHP's own `sg13g2.lvs` with the standalone
KLayout application. The runset is the pinned one, sha256 `e01bcb1e...`, the
digest `klt`'s `signoff_runset.PINNED_RUNSETS` holds for IHP-Open-PDK v0.3.0
(`5cccb161`): the first of the tier doc's four runset conditions. The curated
deck is not being avoided: it recognises no HBT (the staged run;
klayout-tools#1232, closed as declined).

**The layout side: every HBT is recognised.** The runset's own extraction of
the committed stream, with its compare switched off (`net_only`, flat mode,
default simplification), is
[`../layout/reports/lvs-foundry-ihp-sg13g2-20261210-extracted.cir`](../layout/reports/lvs-foundry-ihp-sg13g2-20261210-extracted.cir),
and the runset's log of that run is
[`lvs-foundry-ihp-sg13g2-20261210-extraction.log.txt`](../layout/reports/lvs-foundry-ihp-sg13g2-20261210-extraction.log.txt).
It is named `.log.txt` because the repository ignores `*.log`.
KLayout application 0.30.12, IHP-Open-PDK v0.3.0. Command, from a scratch
directory because the runset writes beside its input unless `target_netlist`
is given:

```console
klayout -b -r "$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs" \
    -rd input=<checkout>/layout/pa/sg13g2_pa.gds -rd topcell=sg13g2_pa \
    -rd net_only=true -rd target_netlist=<new>-extracted.cir \
    -rd report=<scratch>.lvsdb > <new>.log 2>&1
```

Exit `0`, with no error or warning line in the log. Three runs gave the same
netlist after its dated header line. Extracted:

```
.SUBCKT sg13g2_pa COLL GND RFIN RFOUT VB VREF
Q$1 VREF VREF GND GND npn13G2 we=70n le=900n Nx=1 m=1
Q$2 COLL VB GND GND npn13G2 we=70n le=900n Nx=1 m=14
R$16 VB VREF GND rppd w=0.5u l=1.675u ps=0u b=0 m=1
C$17 COLL RFOUT cap_cmim w=74.5u l=74.5u A=5550.25p P=298u m=12
C$19 VB RFIN cap_cmim w=74.5u l=74.5u A=5550.25p P=298u m=12
.ENDS sg13g2_pa
```

The census on this engine is **declared 15, drawn 15, recognised 15**: each
of the 15 PDK `npn13G2` cells extracts as one `npn13G2` with a single 0.07 x
0.9 um emitter (`we=70n`, `le=900n`, `Nx=1`). The runset's simplification
joins the 14 cells of the array into one device of `m=14`; `XQref` is the
`m=1` device on `VREF`. `Rb` extracts as `rppd`, each capacitor as twelve
`cap_cmim` tiles (`m=12`), and the substrate tap as no device. This is the
runset's layout netlist. It is not a compare and it says nothing about the
schematic.

**The compare: exit 1, no report.** Request:
[`../layout/pa/lvs-runset.request.json`](../layout/pa/lvs-runset.request.json),
the committed GDS on `sg13g2_pa` against the derived reference on
`sg13g2-pa`. Command, from the repo root after `source sim/env.sh`:

```console
uvx --from "klayout-tools==0.9.1" klt lvs --format json \
    --deck-file "$PDK_ROOT/ihp-sg13g2/libs.tech/klayout/tech/lvs/sg13g2.lvs" \
    layout/pa/lvs-runset.request.json
```

Result: **exit `1`, empty stdout.** The envelope `klt` wrote to stderr is
committed verbatim as
[`../layout/reports/lvs-runset-klt-0.9.1.error.json`](../layout/reports/lvs-runset-klt-0.9.1.error.json).
Its message leads with:

```
last error: ERROR: RuntimeError: RuntimeError: Invalid terminal name: 'mim_top' in Device::connect_terminal in NetlistSpiceReaderDelegate::element
klayout exited with status 1 while running the LVS runset -- no trustworthy verdict (klayout application 0.30.12, pip klayout module 0.30.14). klayout's own output:
```

followed by the runset's log, whose last error line names the file and line:
`... in <checkout>/layout/pa/lvs-reference.spice, line 23 in Netlist::read`.
Line 23 is `Cblock RFOUT COLL 100p m=1`. The runset reads the reference
before it derives a layer (`sg13g2.lvs` calls `schematic(...)` ahead of the
extraction), so no extraction, no top alignment and no compare ran: there is
no `status`, no `body_verification` and no `power_connectivity` for this
attempt. Two runs differed only in the runset's temporary directory, its
timestamps and its memory figures.

**Why the reader stops, and why the pin is not the cause.** IHP's reader
delegate (`rule_decks/custom_reader.lvs`, `CustomReader`) turns `M`, `C`, `R`,
`Q`, `L` and `D` cards into devices and caches each device class by model
name alone (`device_class_key`). The item-1 netlist writes its passives as
ideal value cards with no PDK model (`Rb ... 1k`, `Cin ... 100p`, `Cblock ...
100p`). With no model to key on, the first such card is read and the second
of another type is created in the first one's class, where its terminals do
not exist. Checked with design-free four-line references through the same
engine: an `R` card then a `C` card fails with `'mim_top'`, a `C` then an `R`
with `'A'`, and at `klt` 0.10.0 either card alone is read and dropped from
the compare. The derived reference fails the same way at `klt` 0.9.1 and
0.10.0, with `reference.form: "subckt-call"` and without it. Filed as
[`2AMLogic/klayout-tools#9749`](https://github.com/2AMLogic/klayout-tools/issues/9749).

**What a compare would face.** Read from the committed files and the PDK,
not from a run; none compared. Each is a difference between the schematic
and the layout:

1. **The HBT count.** The PDK's own xschem symbol fixes the LVS form of a
   schematic call: `npn13G2.sym`, `lvs_format="Q@name @pinlist @model
   le=900e-9 we=70.0n m=@Nx"`. `Nx` is the multiplier. The item-1 netlist's
   14 array calls of `Nx=10` are therefore `m=140` and `XQref` is `m=10` in
   LVS form: the 150 unit devices the item-1 netlist states, DR 0003's 140
   Nx units for the array and 10 for the bias device. The layout holds 14
   and 1 (the census above): one PDK `npn13G2` cell per call is one tenth
   of each call.
2. **The passives.** `Rb`, `Cin` and `Cblock` are ideal value cards; the
   layout draws an `rppd` of 0.5 x 1.675 um and two twelve-tile `cap_cmim`
   arrays. A compare pairs a card with a device only when the schematic
   states the device and its geometry.
3. **`Cblock`'s plate order.** The reader maps a capacitor card's two nodes
   to `mim_top`, `mim_btm` in that order (`gen_mim_terms`). The layout has
   `COLL` on the top plate and `RFOUT` on the bottom; the card lists `RFOUT`
   first. `Cin` (`VB RFIN`) is in the layout's order.
4. **`VB` as a pin.** The `VB` label makes the runset extract `VB` as a
   top-level pin, where the schematic keeps it internal.

A scratch compare at `klt` 0.10.0 confirms the list. Its reference is not
the derived one and is not committed: the HBT calls were left to `klt`'s own
conversion per the symbol, and the three passives were transcribed to the
drawn geometry. With `Cblock`'s card reversed it pairs all five devices and
all six nets, and its findings are the two HBT multiplier pairs (`m=14`
against `m=140`, `m=1` against `m=10`), graded with warnings on the devices,
and the four nets those devices touch. With the multipliers made equal too
it reports `match` with one warning, `VB` as a layout-only pin. With
`Cblock`'s card left as the netlist has it, that device and its two nets are
reported as not matching. `klt signoff` at 0.10.0 refuses even the `match`
report, as `runset_unrecognised_device` on the count of source cards
(klayout-tools#9753; item 3 below). It is not evidence, it is not cited and
it says nothing for item 4; the record is in a comment on #39.

### What would take item 4 back to `unmet`

The citation binds one stream, one reference, one runset and one pin, so it is
not durable by itself:

- The GDS changes (`layout/pa/generate.sh` re-run with a different result).
  `klt lvs --check` then reports `drifted`, `input_verified` goes `false`,
  and the item is `unmet` until the LVS is re-run on the new stream and both
  the report and the record are regenerated in the same PR.
- The item-1 netlist changes without the reference being re-derived, or the
  reference is edited by hand. `lvs_reference.py --check` reports `drifted`,
  `klt lvs --check` reports the reference `drifted`, and the grader renders
  the item `stale_evidence` (`reference_drift.state: "stale"`): the compare
  proved an equivalence with a netlist that is no longer there.
- The `klt` pin or the runset moves. A different runset content hash is a
  different measurement (`runset_hash_mismatch`, or `runset_not_pinned` if
  the new digest is not on the grader's allowlist). Keep the layout and
  signoff pins on `klt.pin` in [`../layout/toolchain.json`](../layout/toolchain.json).
- The re-run is not `match`, or its census stops balancing (a card the
  runset's reader drops, a class the layout instantiates and the reference
  does not account for: `runset_unrecognised_device`). That is reported as
  not `match`; no deck is relaxed, no device is hand-edited and no netlist is
  substituted to recover a `met`.

The history of this item, in order: the staged census run of 2026-12-06 on
the curated deck (0 of 15 HBTs recognised, no compare), the closing-run
attempt of 2026-12-10 on the runset (15 of 15 recognised, no compare: the
reader refused the ideal passive cards), and the closing run of 2026-12-22
above (`match`). Item 11 (ERC and supply pairing, #42) consumes the closing
report as its LVS half; it is a separate item with its own claim, in "T1
item 11 (power delivery)" below, and nothing in this section claims it.

## T1 item 11 (power delivery)

### The claim

`manifests/sg13g2-pa.json` cites item 11 as a list of two parts:
[`../layout/reports/erc-klt-0.10.9.json`](../layout/reports/erc-klt-0.10.9.json),
a `klt erc` run on the supply spec
[`../layout/erc/pa-supply-spec.json`](../layout/erc/pa-supply-spec.json), and
the item-4 LVS report
[`../layout/reports/lvs-runset-klt-0.10.9.json`](../layout/reports/lvs-runset-klt-0.10.9.json),
cited a second time. The record renders item 11 **`met`** (since 2026-12-28):
the ERC part at `erc_status: clean` with every declared supply one island, no
supply-side finding, the declared tie checked and the substrate path
evaluated clean; the LVS part `status: match` on the PDK's own runset, with
`COLL`, `GND` and `VREF` each paired in its `net_correspondence`. This is the
analog column: no place-and-route part is cited, so the LVS half is that the
reference carried the supplies, and the record states
`power_connectivity_status: "unchecked"` beside the `met` without grading
on it.

The spec declares three supplies: `COLL`, the collector supply rail (the DRAFT
Supply row names a single rail; `VCC` reaches it on the die through the
off-chip `Lchoke`, decision record 0007), `GND`, and `VREF`, the bias feed
the board's 1 mA `Iref` lands on. `VCC` is not declared: on the die it is a
labelled placeholder pad that nothing connects to, and the LVS compare does
not pair it. The stackup covers every metal the supplies are routed on,
Metal1 to TopMetal2, and each supply declares those metals as its `roles`.

### The report of record (2026-12-28, `klt` 0.10.9)

- Report: [`../layout/reports/erc-klt-0.10.9.json`](../layout/reports/erc-klt-0.10.9.json),
  schema_version 2, `erc_status: clean`, `erc_finding_count: 0`, `status:
  not_checked` (the antenna half: `coverage.inapplicable` is `antenna:[]`,
  reason `no_gates`, because the PA has no MOS gate). The run exits `4` by
  design for that `not_checked`; `klt signoff` grades item 11 on the
  connectivity half and does not read the antenna status. The citation's
  `exit_status: 0` is the grader's inference for a readable, non-error
  envelope, not the run's own exit code
  ([klayout-tools#11672](https://github.com/2AMLogic/klayout-tools/issues/11672)).
- Stream: `layout/pa/sg13g2_pa.gds`, sha256 `69cc51cc...`, the hash items 2,
  3 and 4 pin. Spec sha256 `54542d93...`, pinned in the report's
  `provenance.spec.content_hash`.
- Tool: `klt` 0.10.9 (`klt_git_commit af4268097dde4c1abbd3bc862dd3fa95b6c5e952`,
  `klt_reinstall_spec klayout-tools==0.10.9`), pip klayout module 0.30.14,
  deck `sg13g2` (`--deck sg13g2`: the device-marker carve-out for `Rb`, and
  the deck's `substrate_isolation` layer), content hash
  `sha256:bcfa8067d9f73bdf8a5918df39d0209799a1b422e7191274f401bd5e8b01d208`,
  the 0.10.9 deck item 3's DRC names. No PDK install is needed.
- Command (from the repository root; see "Regenerate"):
  `uvx --from klayout-tools==0.10.9 klt erc --deck sg13g2 --top sg13g2_pa --format json -o layout/reports/erc-klt-0.10.9.json layout/pa/sg13g2_pa.gds layout/erc/pa-supply-spec.json`.
  A second run is byte-identical. Freshness: `klt erc --check
  layout/reports/erc-klt-0.10.9.json` reports `match` on the stream, spec and
  deck hashes, and `--check --rerun` replays the run and reports `match` with
  no drift.
- What it found, quoted from the report: `nets[]` `COLL`, `GND` and `VREF`
  each `matched_islands: 1` of `expected_islands: 1`, and
  `unlabelled_islands: 0` on the roles each owns (Metal1 to TopMetal2 for
  `COLL` and `GND`, Metal1 to Metal3 for `VREF`); `erc.supply_short` clean;
  `erc.supply_short.substrate` `checked`, with one derived substrate body
  `vsubs` reached by the `substrate_tie` alone (`provenance.substrate_bodies`);
  `erc.missing_tie:["substrate_tie"]` `checked`, `erc_coverage.skipped` and
  `inapplicable` empty.
- What the citation carries: `power_delivery.supply_nets` `[COLL, GND,
  VREF]`; `supply_unlabelled_islands` `{COLL: 0, GND: 0, VREF: 0}`, the
  severed-rail negative, measured over the whole conductor of each supply's
  roles and not only over what carries a label; `ties_checked_by_assertion`
  empty and `ties_checked_by_well_assertion` `["erc.missing_tie:
  [\"substrate_tie\"]"]`; `substrate_continuity` `{checked: true,
  by_assertion: false}`.
- LVS half: the item-4 report's `net_correspondence` pairs `COLL`, `GND` and
  `VREF`, each by name and as a pin, and `options.power_connectivity` is not
  disabled. The pairing is a participation test, not a second opinion: it is
  implied by the compare's `match` and would be destroyed by any mismatch.

### What the `met` does and does not cover

Simulated tooling output on a curated deck, not a signoff.

- **The tie check rests partly on the caller's word.** The block draws no
  well of any kind, so the substrate region is a `well_boxes` assertion (the
  circuit's footprint, x -11.75 to 139.35 and y -52.0 to 127.17, 13.3% of the
  top cell's extent). Of 1885.3584 um2 of drawn tap-layer (Activ) geometry,
  `uncovered_tap_area_um2` outside that box is 0.0 and
  `uncovered_tap_fraction` is 0.0. The tap site is not asserted: the spec
  carries no `tap_boxes`, so any p+ contact in the region that is wired to
  another net is reported. The run walks the `ptap`'s connection to `GND`
  through its Cont, Metal1 and Via1, and the record names the tie in
  `ties_checked_by_well_assertion`, so the weaker provenance is read from
  the verdict of record and not discovered in the envelope.
- **Substrate-tap adequacy is not shown, and was not the question.** The
  check proves the one tap exists in the asserted region and reaches `GND`.
  Decision record 0007 leaves open whether one tap is enough for the HBTs'
  substrate resistance; that stands. On a scratch copy of the spec that
  asserts the array alone as the substrate region, the same stream reports
  `erc.missing_tie`: the array has no tap of its own. The committed assertion
  is the circuit, and this is said here rather than left in the envelope.
- **No device is recognised.** The model is metal and vias: the MIM
  capacitors' plates do not join their nets (MIM and Vmim are not declared),
  the HBT terminals are reached where the routing meets the cell's Metal1 and
  Metal2, and a fault inside a cell's contact bars is invisible here. The
  per-terminal connectivity is the probe record's
  ([`../layout/reports/connectivity-klt-0.10.9-20261225.json`](../layout/reports/connectivity-klt-0.10.9-20261225.json),
  508 of 508 probes), which this run complements: it adds the label-resolved
  island count, the unlabelled remainder on every routed metal, the supply
  short on metal and through the substrate, and the tie.
- **The antenna question was not asked** (`no_gates`), and no antenna
  verdict is claimed.
- **What the negative controls showed** (scratch copies of the stream, the
  committed spec, 2026-12-28; not kept as evidence): a COLL bus cut west of
  the pin is `erc.unlabelled_conductor` with the orphan located; the same cut
  with a second label is `erc.unconnected_net`, two islands; the tap erased
  is `erc.missing_tie`; a copy of the tap wired to `COLL` is
  `erc.supply_short` through the substrate; the tap's Via1 erased is `erc.missing_tie` and an
  orphaned Metal1 pad; one collector post erased is `erc.unlabelled_conductor`
  on the cell's 0.444 um2 collector bar. With one label per supply, the
  island count alone reads the bus cut and the erased post clean; `roles`
  is what catches them. The table is in [`../layout/README.md`](../layout/README.md),
  "ERC supply spec".

No spec row was relaxed, no finding was suppressed and no layout was edited
to obtain the `met`.

### What would take item 11 back to `unmet`

- The GDS changes, or the spec is edited after the run. `klt erc --check`
  reports `drifted`, the record re-hash of the stream or the spec disagrees
  with the report's pins, and the item is `stale_evidence` until `klt erc` is
  re-run and the report and the record regenerated (checked: an edited spec
  renders `stale_evidence`).
- The re-run finds something: a supply that is not one island, orphaned
  conductor on an owned metal, a supply short on metal or through the
  substrate, or a missing tie (`supply_not_continuous`); a tie the run could
  not check or was not asked about (`supply_spec_incomplete`,
  `tie_coverage_incomplete`); a substrate path it could not decide
  (`substrate_isolation_undecidable`). Each is reported as found; none is
  waived.
- The LVS half fails. The item-4 report not matching renders
  `lvs_did_not_pass` when the ERC half is complete; an unpinned or modified
  runset, or a drifted reference, renders as item 4 does.
- The `klt` pin moves. Regenerate the report, then the record, at the new pin.
