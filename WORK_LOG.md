# Work Log

Chronological record of merged PRs and closed issues, maintained by the Guide
triage role. Newest first.

## Archives

- [2026-10](work_log/WORK_LOG_2026-10.md)

## Entries

### 2026-12-31

- **PR #422**: Update the PA roadmap with verified simulation and layout evidence
- **PR #419**: refactor: derive connectivity probe groups once per layout report
- **PR #418**: Share the Psat L-section calculation between generation and back-off replay
- **Issue #420** (closed): Close out stale ROADMAP.md items: #172 and #42 are closed, and the cited klt 0.10.9 DRC already carries the klayout-tools#5435 fix
- **Issue #414** (closed): Derive connectivity probe groups once per layout report
- **Issue #415** (closed): Share the Psat L-section calculation between generation and back-off replay

### 2026-12-30

- **PR #417**: refactor: keep only the klt pin in layout/toolchain.json
- **Issue #396** (closed): Keep only the active klt pin in layout/toolchain.json
- **Issue #185** (closed): Design iteration: recover in-band S21 above 15 dB at the nominal cell (input network loss vs the >15 dB gain row)
- **PR #413**: perf: recover nominal PA gain with a lower-loss board input
- **Issue #202** (closed): Repack and collect the corrected bare Psat stress record for PR #186
- **Issue #172** (closed): Design iteration: small-signal stabilisation and input match at the nominal cell (mu > 1, S11 < -8 dB Fallback toward the -10 dB Target)
- **PR #186**: design+evidence: stabilise the nominal cell with a lossy input network (mu>1, S11 -14.5 dB) and land both psat benches
- **Issue #87** (closed): Simplify the npn13G2 device bench: read currents from the captured sweep, drop 108 probe elements and 216 .meas cards
- **PR #211**: sim: read npn13G2 device bench currents from captured sweeps instead of CCVS probes

### 2026-12-29

- **PR #411**: chore(loom): resync installed Loom to v0.20.203
- **PR #410**: sim: declare the smoke benches' capacity wait in their requests
- **PR #409**: chore(loom): resync installed Loom to v0.20.200
- **PR #407**: chore(loom): resync installed Loom to v0.20.199
- **Issue #112** (closed): Declare the smoke benches' capacity wait in their requests: run_smoke.sh's KLT_SIM_BACKEND guard re-forks klt's backend resolution

### 2026-12-28

- **PR #406**: chore(loom): resync installed Loom to v0.20.196
- **PR #405**: layout: ERC supply spec and klt erc report; T1 item 11 met (Closes #42)
- **Issue #42** (closed): T1 item 11 (Power delivery): PA klt erc supply spec plus LVS supply pairing

### 2026-12-27

- **PR #404**: chore(loom): resync installed Loom to v0.20.192

### 2026-12-26

- **PR #402**: chore(loom): resync installed Loom to v0.20.187
- **PR #400**: refactor(sim): build all three Psat requests with one transient builder
- **PR #401**: refactor(sim): build AC replay gaps in one place when a report is unavailable (#398)
- **PR #395**: feat(sim): report PAE at back-off and the harmonics from the Psat sweeps (#386)
- **PR #397**: chore(loom): resync installed Loom to v0.20.186
- **Issue #399** (closed): Use one transient request builder for the bare and matched Psat sweeps
- **Issue #398** (closed): Build AC replay gaps in one place when a report is unavailable
- **Issue #386** (closed): Report PAE at 6 dB back-off and the 2nd and 3rd harmonics from the committed Psat sweeps

### 2026-12-25

- **PR #394**: chore(loom): resync installed Loom to v0.20.184
- **PR #392**: sim: drop the unreachable errored-cells fallback in sim_corner_matrix_check
- **Issue #389** (closed): Drop the unreachable errored-cells fallback in sim_corner_matrix_check: pinned klt's coverage_complete already covers it
- **PR #391**: layout(pa): move collector and ground distribution to TopMetal1/TopMetal2 (#385)
- **PR #390**: docs(sim): record a passing fleet smoke run and the incomplete item-9 attest
- **PR #388**: chore(loom): drop the dead worktree:return npm script
- **Issue #385** (closed): Move the PA collector and ground trunks to the thick top metals: they are 20 times over the DC current limit
- **Issue #384** (closed): Remove the dead worktree:return npm script: its target .loom/scripts/worktree-return.sh does not exist
- **Issue #380** (closed): Retire the offline AC band extrema generator and freeze its table (operator decision)

### 2026-12-24

- **PR #383**: refactor(sim): drop the repo's corner-id collision screen
- **PR #381**: fix(sim): state runner and client klt versions in the smoke record; record the refused batch submits
- **Issue #382** (closed): Drop the repo's corner-id collision screen: pinned klt 0.10.0 spells supply values losslessly and refuses duplicates itself
- **PR #378**: chore(loom): resync installed Loom to v0.20.176
- **PR #377**: fix(sim): give unlaunched_shards and resumable their own scopes in the whole-run bullet
- **Issue #375** (closed): Record prose contradicts itself on the scope of klt's `unlaunched_shards`

### 2026-12-23

- **PR #374**: fix(sim): count never-launched fleet shards in record renderers

### 2026-12-22

- **PR #370**: feat(layout): draw every DR 0003 unit cell and match LVS on the PDK runset
- **Issue #39** (closed): T1 item 4 (LVS clean): klt lvs of the PA against its schematic netlist, every npn13G2 recognised
- **PR #369**: chore(loom): resync installed Loom to v0.20.165
- **PR #367**: chore(loom): resync installed Loom to v0.20.164

### 2026-12-17

- **PR #364**: Bump Repo Skills 0.26.1 -> 0.29.20

### 2026-12-16

- **PR #363**: chore(loom): resync installed Loom to v0.20.144
- **PR #361**: chore(loom): resync installed Loom to v0.20.136

### 2026-12-13

- **PR #360**: feat(sim): add offline AC band extrema table and replay tests
- **PR #354**: chore(loom): resync installed Loom to v0.20.125
- **Issue #359** (closed): T1 item 8 — trace gain and stability extrema across the RF band

### 2026-12-12

- **PR #357**: fix(layout): record klt.components from executed args
- **PR #355**: refactor(sim): trim unread fields from toolchain.json and pdk.json
- **Issue #356** (closed): Record the component check from the arguments it runs
- **Issue #104** (closed): Trim sim/toolchain.json and sim/pdk.json to the keys tooling reads: unread fact-sheet fields restate pins held elsewhere and have gone stale

### 2026-12-11

- **PR #352**: feat(layout): add the DR 0007 LVS reference and the item-4 run record

### 2026-12-10

- **PR #353**: fix(sim): pin the batch simulation client to klt 0.10.0
- **PR #350**: docs: correct README Layout bullet to the drawn and off-chip device split
- **PR #348**: feat(layout): draw Cin and Cblock as 12-tile MIM arrays (Part of #344)
- **PR #347**: refactor: scripts read the klt pin from layout/toolchain.json
- **PR #346**: feat(layout): draw XQref, Rb and a substrate tap; record Lchoke/Iref off-chip (Part of #344)
- **Issue #349** (closed): README.md's Layout bullet misstates the drawn devices: XQref, Rb, the substrate tie, Cin and Cblock are all drawn now
- **Issue #345** (closed): Single-source the layout klt pin: three scripts hand-copy KLT_PIN that layout/toolchain.json already holds
- **Issue #344** (closed): Complete the PA layout: draw XQref, Rb, Cin, Cblock and substrate tap; declare Lchoke and Iref off-chip (ruling on #39)
- **Issue #330** (closed): Route the PA layout: wire the 14-HBT placement so LVS can close item 4

### 2026-12-08

- **PR #342**: chore(loom): resync installed Loom to v0.20.112

### 2026-12-07

- **PR #341**: chore(loom): resync installed Loom to v0.20.108
- **PR #340**: docs: trim ROADMAP.md to direction and re-point mc-pilot citations
- **PR #339**: chore(loom): resync installed Loom to v0.20.103
- **PR #338**: refactor(sim): share the matrix gate sequence as sim_run_matrix_bench
- **PR #336**: chore(loom): resync installed Loom to v0.20.101
- **PR #334**: feat(layout): route the 14-HBT array and check it against the netlist
- **Issue #337** (closed): Share the matrix-bench gate sequence: sim_run_ac_bench and run_psat_sweep.sh --match run the same five gates from two hand-synced copies
- **Issue #333** (closed): Trim ROADMAP.md to direction: the hand-written status sections restate WORK_PLAN.md and the CI-gated signoff record, and are three weeks stale
- **Issue #219** (closed): Remove unused .dc.json artifact from npn13g2 device records

### 2026-12-06

- **PR #332**: refactor(sim): stop writing npn13G2 device record .dc.json sidecars
- **PR #331**: docs(layout): record staged LVS census for T1 item 4 (0/15 npn13G2)
- **PR #327**: chore(loom): resync installed Loom to v0.20.95

### 2026-12-05

- **PR #325**: chore(loom): resync installed Loom to v0.20.92
- **PR #321**: chore(loom): resync installed Loom to v0.20.87

### 2026-12-04

- **PR #322**: fix: report the verified PDK release and errors during setup
- **Issue #320** (closed): Remove the second PDK release lookup from setup-env.sh

### 2026-12-03

- **PR #314**: fix(sim): byte-compare generated decks in the bench freshness check
- **Issue #313** (closed): Remove newline normalization from the bench generator freshness check
- **PR #309**: refactor(sim): drop duplicated PVT values from matrix descriptions
- **Issue #307** (closed): Remove hard-coded PVT values from generated matrix descriptions
- **PR #306**: fix: derive the Psat thermal probe from the first output-array device
- **Issue #305** (closed): Derive the Psat temperature trace from the first DUT output transistor
- **PR #302**: refactor: compute AC band extrema once per cell in sparams; stability only in stability records
- **PR #299**: refactor: rely on by_cell insertion order in Psat and P1dB renderers
- **PR #254**: spec: record the operator's ratification of DR 0004 in status-only record 0006
- **Issue #301** (closed): Compute AC band extrema once for gain records and Monte Carlo draws
- **Issue #298** (closed): Remove redundant cell-order lists from the Psat and P1dB record renderers
- **Issue #252** (closed): Record status: decision record 0004 was ratified by operator on 2026-11-30 (PR #134); file still reads proposed
- **PR #296**: refactor: simplify RF window checks and report configured settings
- **Issue #293** (closed): Drop dead n_window plumbing, redundant n_period_guard, and retyped extractor literals from rf_extract.py and check_known_answer.py

### 2026-12-02

- **PR #295**: refactor: extract batch run provenance from the Psat renderer
- **PR #290**: fix: exit AC and matched Psat runners before dispatch on failed matrix preflight
- **PR #288**: refactor: derive thermal records from the bench constants
- **PR #289**: refactor(sim): derive Psat and P1dB record text from shared bench definitions
- **PR #284**: fix(sim): derive AC report bands and thresholds from their sources
- **PR #280**: fix: derive batch job capacity arithmetically in batch_hosts
- **Issue #291** (closed): Isolate batch log and receipt parsing from the Psat renderer
- **Issue #283** (closed): Stop AC and matched Psat runners before dispatch when matrix preflight fails
- **Issue #286** (closed): Drop redundant preflight from known-answer-thermal/run.sh and format retyped bench constants in thermal_record.py
- **Issue #285** (closed): Drop dead request_path plumbing, cross-module private accesses, and retyped bench literals from psat_record.py and p1dbref_record.py
- **Issue #281** (closed): Drop dead failure-tracker plumbing and retyped band/spec literals from ac_record.py
- **Issue #279** (closed): Compute batch shard capacity directly in batch_hosts
- **PR #278**: refactor(sim): single-source mc-pilot array size and section names
- **Issue #276** (closed): Single-source mc-pilot section names, array size, sha256 helper, and test loader
- **PR #272**: fix(sim): point AC runner headers at the DUT benches table
- **PR #275**: fix: use mc_pilot.__file__ for the private-access test's source path
- **Issue #271** (closed): Remove stale single-cell instructions from the AC gain and stability runners
- **Issue #273** (closed): Fix the undefined MC_PILOT_PY reference blocking signoff on main
- **PR #270**: test: derive the bench generator guards from GENERATORS and share one sim/ walk
- **PR #269**: refactor: share public DUT deck and AC helpers with the MC pilot
- **PR #266**: fix(sim): share the complex-vector sidecar reader so archived AC reports replay from a checkout
- **PR #264**: refactor: share matched transient request assembly across drive grids
- **Issue #268** (closed): Derive test_bench_gen guards from GENERATORS and share _sim_modules across sim/lib tests
- **Issue #267** (closed): Share public DUT deck and AC helpers between gen_dut_benches.py and gen_mc_pilot.py
- **Issue #265** (closed): Share the complex-vector reader so archived AC reports replay from a checkout
- **Issue #263** (closed): Build both matched transient requests with one function
- **PR #257**: fix(sim): take the worst cell in each row's own direction in the Psat matrix summary
- **PR #255**: fix(sim): link power-row findings to their open design iteration
- **Issue #256** (closed): Make the worst-cell aggregation explicit in the Psat matrix summary
- **Issue #214** (closed): Successor design-iteration tracker for the large-signal power rows (P1dB / Psat / peak PAE) after #192 closed

### 2026-12-01

- **PR #246**: fix(sim): label the load-line record with the study's recorded device size
- **Issue #242** (closed): Use the recorded device size in load-line Markdown labels

### 2026-11-30

- **PR #243**: fix(sim): label the bare-deck psat record's Tj max C column from the one scope-statement source
- **Issue #237** (closed): sim(psat-sweep): bare-deck record's Tj max C column carries no DR 0004 label, and the scope statement now has two source copies
- **PR #244**: docs: add the missing PR #134 entry to the 2026-11-30 work log
- **PR #241**: refactor: route MC pilot requests via bench_gen.request, guard roster
- **Issue #240** (closed): Record merged PR #134 in the November 30 work log
- **Issue #239** (closed): Route gen_mc_pilot.py through bench_gen.request and add it to the test_bench_gen.py guard
- **PR #236**: fix(sim): label psat PVT-matrix Tj figures self-heating unverified
- **PR #235**: fix(sim): label the psat record's Tj max C column self-heating unverified (transient peak and settling)
- **PR #134**: spec: record that DR 0001 Q4 (thermal-node known-answer check) is discharged
- **Issue #234** (closed): sim(psat-sweep): PVT-matrix record's Tj max C column carries no self-heating label (DR 0004)
- **Issue #203** (closed): sim(psat-sweep): align psat_record.py's Tj caveat with DR 0004's successor label (transient peak stays unverified)
- **Issue #132** (closed): spec: record that DR 0001 Q4/D-2 (thermal-node known-answer check) is discharged
- **PR #232**: chore(loom): resync installed Loom to v0.20.59

### 2026-11-29

- **PR #230**: chore: resync installed Loom surfaces

### 2026-11-24

- **PR #206**: test: cap AC_GMIN at the measured-inert 1e-10 decade
- **PR #175**: feat: Monte Carlo pilot on the HBT statistical sections and proposed DR 0005 statistical rows
- **Issue #205** (closed): Bound AC_GMIN from above, not just away from the ngspice default
- **Issue #174** (closed): T1 item 6: pilot Monte Carlo on the npn13G2 _stat / _mismatch sections and a PROPOSED decision record for the statistical spec rows
- **PR #225**: test: share one script loader across sim/lib tests and drop dead _load_psat_record
- **PR #222**: refactor(sim): single-source the PVT cell label and verdict rung
- **PR #220**: docs: record klayout_version_mismatch, 0.9.1 floor rationale and --rerun citations
- **Issue #223** (closed): Consolidate duplicated script-loader boilerplate across sim/lib tests and drop dead _load_psat_record
- **Issue #221** (closed): Consolidate duplicated record helpers (_cell_md, _rung, _cell_of) into sim/lib
- **Issue #215** (closed): layout/smoke/README.md: record the 0.9.1 klayout_version_mismatch alongside the coverage counts, and restore the why-0.9.1 floor rationale

### 2026-11-23

- **PR #218**: refactor: share corner extraction and waveform fixtures between psat and p1dbref reducers
- **PR #212**: sim: drop closed-issue tracker entries from finding_trackers
- **PR #217**: sim: make the npn13g2 load-line study analytic by removing its DC-data input
- **PR #213**: chore: align layout smoke and netlisting on klayout-tools 0.9.1
- **Issue #216** (closed): Share corner extraction and synthetic waveform fixtures between psat_record.py and p1dbref_record.py
- **Issue #210** (closed): Remove closed-issue entries from finding_trackers.py: #188 special case and #192 power-row link point at closed issues
- **Issue #93** (closed): Make loadline.py purely analytic: its simulated-DC input feeds an unread field and a Vbe check that cannot fire
- **Issue #85** (closed): Collapse the layout and design klt pins onto 0.9.1: four klt releases are pinned across the repo

- **PR #208**: refactor(sim): share the drive-axis builder between the matched psat sweep and its reference probe
- **PR #198**: fix: raise the AC decks' gmin so the three 125 C PVT cells simulate clean
- **Issue #207** (closed): Share the drive-axis builder between the matched Psat sweep and its reference probe
- **Issue #204** (closed): sim(known-answer-thermal): the thermal-node check covers Nx ∈ {1,4}; the psat DUT instantiates Nx=10
- **Issue #188** (closed): Diagnose AC error status after ngspice recovery in three 125 °C PVT cells

### 2026-11-22

- **PR #201**: sim(psat-sweep): verify the P1dB reference and refute the bias-feed candidate (27 cells)
- **PR #200**: test: consolidate the duplicated bash harnesses in sim/lib/test_env_sh.py
- **PR #196**: sim: matrix records name their findings' trackers and state whole-run shard provenance
- **PR #195**: test: parameterize the four sibling-import shapes of the dynamic-load hop
- **Issue #194** (closed): PVT-matrix records under-describe their own run: no design-iteration issue links, and a resumed sharded run's provenance line reports only the final round
- **Issue #192** (closed): Design iteration: large-signal power rows in the PVT matrix worst cells (P1dB missed everywhere; Psat < 10 dBm in three 0.72 V cells; peak PAE 14.7 % at hbt_wcs 125 C)
- **Issue #190** (closed): Consolidate the four sibling-import fixtures in the provenance tests
- **Issue #199** (closed): Consolidate the duplicated bash harnesses and dead fixture setup in sim/lib/test_env_sh.py

### 2026-11-21

- **Issue #173** (closed): T1 item 5: provisional PVT corner matrix on the three DUT benches (3 HBT corners x -40/27/125 C x supply +/-10 %)
- **PR #193**: Provisional 27-cell PVT matrix on the three DUT benches: psat-matched record, item-9 re-attest, per-row findings (#173)
- **Issue #187** (closed): Remove hand-copied Cblock and Lchoke values from matched Psat bench commentary
- **PR #189**: fix: stop hand-copying Cblock and Lchoke values in the matched Psat bench
- **Issue #176** (closed): Remove the unusable manual recovery recipe for missing dpkg-deb
- **PR #183**: fix: replace unusable missing-dpkg-deb recovery recipe with install-and-rerun
- **Issue #177** (closed): Consolidate PDK model suffix checks so a missing .mod include fails preflight
- **PR #181**: fix: fail preflight on a missing .mod model include
- **Issue #179** (closed): Move known-answer-thermal gen_bench.py onto sim/lib/bench_gen.py (lax --check overwrites evidence)

### 2026-11-19

- **PR #170**: chore: grade the signoff record against the klt wheel's bundled checklist
- **Issue #77** (closed): Remove vendored manifests/design-evidence-tiers.md: stale against the checklist the pinned klt wheel ships

### 2026-11-18

- **PR #166**: sim: use klt capture_only and complex_vectors instead of the exit-4 waiver and rawfile parser
- **Issue #100** (closed): Use klt's capture_only and complex_vectors request options: drop the --allow-not-checked exit-4 waiver and the hand-written ASCII rawfile parser
- **PR #164**: ci: add merge_group trigger to the signoff workflow
- **Issue #163** (closed): Merge queue: add the merge_group trigger to the required-check workflow(s)

### 2026-11-17

- **PR #159**: chore(loom): resync installed Loom to v0.19.1306

### 2026-11-16

- **PR #156**: chore(loom): resync installed Loom to v0.19.1305
- **PR #154**: chore(loom): resync installed Loom to v0.19.1302

### 2026-11-15

- **PR #152**: docs: document attest tool pins as floors, correct stale ngspice prose
- **Issue #139** (closed): attest: item 9 pins ngspice 46 but its evidence was produced on ngspice-47
- **PR #149**: test: follow spec_from_file_location sibling hops through bare and aliased imports
- **Issue #148** (closed): Inventory closure walk fails open on a bare-name spec_from_file_location call
- **PR #147**: test: guard that every record inventory pins its full sim/lib closure
- **Issue #144** (closed): Guard test: every record renderer's digest inventory pins every sim/lib module in its graded path
- **PR #145**: test: complete the provenance renderer roster and make it self-policing
- **Issue #133** (closed): sim/lib/test_record_provenance.py's RENDERERS list misses the sixth record renderer (thermal_record.py)
- **Issue #143** (closed): Thermal known-answer gen_bench re-implements bench_gen request/process_block
- **PR #114**: docs: roadmap as of 2026-11-13
- **PR #137**: refactor: single-source the watts-to-dBm conversion in sim/lib/units.py
- **Issue #125** (closed): Three more copies of the watts-to-dBm conversion remain outside sim/lib/rf_extract.py
- **PR #141**: docs: reword README verification sentence to route PVT coverage to item 5
- **Issue #128** (closed): README: the 'Built agent-native' paragraph still claims every claim traces to a PVT-corner result
- **PR #140**: refactor: route the thermal known-answer generator through bench_gen
- **Issue #138** (closed): Route the thermal known-answer generator through sim/lib/bench_gen.py: a third copy of the request skeleton, with a --check driver that writes on unknown arguments
- **PR #136**: attest: inventory the three unlisted benches in T1 item 9 and re-attest
- **Issue #131** (closed): attest: add sim/known-answer-thermal/ to the T1 item-9 testbench inventory
- **PR #129**: sim(psat-sweep): relabel gain_drop_db as the load-ratio estimate it is
- **Issue #121** (closed): sim: `gain_drop_db` is labelled as the gain the load drop costs, and the matched run measures ~3 dB, not 14.2 dB
- **PR #127**: fix: collapse generate.sh onto one temp dir and one EXIT trap
- **Issue #123** (closed): Collapse layout/pa/generate.sh onto one temp dir and one EXIT trap: the second trap replaces the first, so --check leaks its tree
- **PR #126**: refactor(sim): take the record provenance bullet and watts-to-dBm from sim/lib
- **Issue #119** (closed): Single-source the sim record provenance bullet and the watts-to-dBm conversion: ac_record.py and psat_record.py bypass sim/lib helpers that already exist

### 2026-11-14

- **PR #130**: sim(known-answer-thermal): known-answer-check the npn13G2 VBIC thermal node
- **Issue #115** (closed): sim: thermal-node known-answer check for npn13G2 self-heating (DR 0001 Q4)
- **PR #124**: docs(readme): state the design's actual state and add the PA reproduce rows
- **Issue #117** (closed): README: status lines are stale against the signoff record; refresh and re-attest item 10
- **PR #120**: sim(psat-sweep): bench the PA through an ideal off-chip output match at the stated chip boundary
- **Issue #116** (closed): sim(psat-sweep): bench-side ideal off-chip output match, with the chip boundary stated
- **PR #118**: refactor(sim): share one klt sim request skeleton and strict --check driver
- **Issue #111** (closed): Single-source the klt sim request skeleton: gen_bench.py and gen_dut_benches.py duplicate the PDK constants and the --check driver
- **PR #103**: fix(sim): derive the smoke record's model-input lines from each bench's report
- **Issue #96** (closed): Derive the smoke record's OSDI provenance from the run: summarize.py hard-codes a 'too old' claim and lists client OSDI hashes the fleet did not load
- **PR #109**: refactor(sim): route known-answer through sim_run_one and gate its ngspice logs
- **Issue #106** (closed): Route sim/known-answer/run.sh through sim_run_one: last open-coded klt sim invocation, and the only bench with no log gate
- **PR #110**: refactor(sim): collapse the two AC bench runners onto one shared driver
- **Issue #108** (closed): Collapse the two AC bench runners onto one shared path: run_ac_gain.sh and run_ac_stability.sh are the same script twice

### 2026-11-13

- **PR #102**: refactor(sim): let klt own the batch-capacity wait, drop sim_run_one's resubmit loop
- **Issue #95** (closed): Remove sim_run_one's shell capacity-resubmit loop: klt's batch.capacity_wait_s already waits out the same refusals
- **PR #105**: fix(sim): refuse to build the AC decks when RS_OHM != RL_OHM
- **PR #98**: refactor(sim): format the AC record's bench facts from the deck generator
- **PR #97**: refactor(sim): fold sim_check_log into sim_gate_logs and test the gate
- **Issue #99** (closed): AC record and deck header label unequal Rs/Rl S-parameters that sparams.s_from_nodes does not compute
- **Issue #92** (closed): Single-source the AC bench facts: ac_record.py retypes the nominal cell, port impedance and band that gen_dut_benches.py declares
- **Issue #90** (closed): Simplify sim/env.sh log gate: fold sim_check_log into sim_gate_logs, drop the unreachable BENCH_COMPLETE and exit-code checks
- **PR #91**: fix(ci): point check:all at the gate script and drop the no-op lint script
- **PR #88**: refactor(sim): format the npn13G2 window limits into both summarizers' record prose
- **PR #84**: refactor(sim): share one klt sim submit path across the waveform-only benches
- **PR #83**: refactor(sim): define the npn13G2 breakdown/window limits once in sim/lib
- **PR #82**: refactor(ci): run one gate script from both the workflow and check:ci
- **Issue #89** (closed): Wire or remove the placeholder check:all and lint npm scripts: both exit 0 without checking anything
- **Issue #86** (closed): summarize.py record prose still retypes the npn13G2 window limits as literals
- **Issue #80** (closed): Single-source the CI gate: package.json check:ci and signoff.yml are two hand-kept copies that have drifted
- **Issue #71** (closed): Single-source the npn13G2 breakdown/window limits: psat_record.py duplicates loadline.py
- **Issue #68** (closed): Simplify sim runners: let sim_run_one accept klt exit 4 and drop three open-coded copies
- **PR #78**: fix(signoff): regenerate the item-1 envelope at klt 0.9.1 and gate it in CI
- **PR #75**: docs(manifests): cite the clean 0.9.1 PA DRC report as T1 item 3
- **PR #74**: docs(layout): drop the stale klt.matches pin equality from layout/toolchain.json
- **Issue #76** (closed): T1 item 1 attest envelope no longer reproduces: provenance.input.paths null in the committed evidence
- **Issue #38** (closed): T1 item 3 (DRC clean): klt drc on the PA GDS with coverage disclosed
- **Issue #72** (closed): layout/toolchain.json: klt.matches still claims the signoff workflow installs klayout-tools 0.7.0
- **PR #70**: docs(layout): record PA DRC cont.width.1 result as a 0.7.0 deck artifact, add clean 0.9.1 report
- **Issue #58** (closed): DRC: 28 cont.width.1 violations inside PDK npn13G2 base cell on PA placement GDS

### 2026-11-12

- **PR #65**: Bump Repo Skills 0.25.10 -> 0.26.1

### 2026-11-07

- **PR #62**: feat(sim): add psat-sweep, ac-gain and ac-stability benches and attest T1 item 9
- **Issue #40** (closed): T1 item 9 (Testbenches shipped): benches for every ratified row (Psat sweep, gain/S11, stability, device stress)
- **PR #60**: chore: remove stale digital-flow rules from .gitignore
- **PR #59**: docs: record pinned klt drc run on PA GDS (28 cont.width.1 violations)
- **PR #57**: feat(layout): reproducible PA core placement GDS with provenance and item 2 envelope
- **PR #56**: feat: add xschem PA schematic, derived netlist and T1 item 1 attestation
- **PR #53**: Bump Repo Skills 0.25.1 -> 0.25.10
- **PR #45**: docs: propose single-stage npn13g2 topology (DR 0003, proposed)
- **Issue #55** (closed): Remove stale .gitignore entries for flow/cocotb/harness paths this repo lacks
- **Issue #37** (closed): T1 item 2 (Layout): reproducible PA layout generator and committed GDS
- **Issue #36** (closed): T1 item 1 (Design sources): topology decision from the load-line study, then PA schematics and derived netlist

### 2026-11-01

- **PR #50**: Bump Repo Skills 0.24.7 -> 0.25.1

