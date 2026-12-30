# spec

- [`target-spec.md`](target-spec.md) — the target table, the PDK limits and
  model validity window it is checked against, the PVT corner box, and the
  large-signal extraction method. Rows are RATIFIED or DRAFT.
- [`decision-records/`](decision-records/) — one decision per record, numbered
  `NNNN-<slug>.md`, append-only. [`0001-ratify-target-spec.md`](decision-records/0001-ratify-target-spec.md)
  ratifies the table and records each open question's resolution or deferral.
  [`0004-discharge-q4-thermal-node-check.md`](decision-records/0004-discharge-q4-thermal-node-check.md)
  is ratified (operator, 2026-11-30); records are append-only, so its own
  status line still reads PROPOSED — the ratification is recorded in
  [`0006-ratify-dr-0004.md`](decision-records/0006-ratify-dr-0004.md).
  [`0007-lchoke-iref-off-chip.md`](decision-records/0007-lchoke-iref-off-chip.md)
  records the operator's ruling that `Lchoke` and `Iref` are off-chip.
  [`0008-schematic-pdk-passive-models.md`](decision-records/0008-schematic-pdk-passive-models.md)
  records that the schematic states `Rb`, `Cin` and `Cblock` as PDK devices.
  [0009](decision-records/0009-board-stabilisation.md) specifies the board
  stabilisation components and the mapping from the assembly to the die pads.

See the repo README for scope. Agents do not relax a RATIFIED row to make a
result pass; a spec change needs a new decision record.
