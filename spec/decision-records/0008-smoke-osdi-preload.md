# 0008. OSDI models for the LV inverter smoke benches

**Proposed for operator ratification.**

On 2026-12-12 the operator selected option `a` in ruling `r38-f43`, refining
the single-object preload selected in `q129`. The operator ratifies this
record separately. A ratification after merge is documented in a new
status record, as for DR 0004. [Operator ruling on #122](https://github.com/2AMLogic/sg13g2-pa/issues/122#issuecomment-7660904934)
· [DR 0004 ratification](0006-ratify-dr-0004.md)

## Decision

Supersede the DR 0001 clause that makes `--osdi` check `cornerMOSlv.lib`
and `r3_cmc.osdi`. The smoke preflight checks the LV corner library and hashes
the two OSDI objects its model cards use. Both the DC and transient inverter
requests preload those same objects, `psp103.osdi` and `psp103_nqs.osdi`.
[DR 0001, simulation environment](0001-adopt-lna-sim-env.md)

With the pinned PDK v0.3.0, `sg13g2_moslv_parm.lib` declares both
`psp103va` and `pspnqs103va` cards. The inverters select the former at
the default `rfmode=0`, but ngspice parses both. In single-corner probes,
omitting the NQS object produced six `Unknown model type` lines per MOS
corner and failed the smoke log gate. Loading both produced zero such lines.
[Probe results](https://github.com/2AMLogic/sg13g2-pa/issues/122#issuecomment-7602697297)

The PDK setup builds and checks its full four-object list. The resistor
(`r3_cmc.osdi`) and varicap (`mosvar.osdi`) belong to model libraries
outside the LV inverter decks' include tree.
