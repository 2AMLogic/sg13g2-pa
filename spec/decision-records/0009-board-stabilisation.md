# 0009. Board connections for the proposed stabilised PA

**Status** Proposed implementation for the nominal-cell iteration in #172 and
PR #186, 2026-12-30. The design schematic and its simulation decks describe the
die together with its board components. This record defines the die used for
layout verification of that assembly. The spec rows retain their existing status.

| Board component | Assembly connections | Die connection |
|---|---|---|
| `Rin`, 22 Ω | Board input `RFIN` to `INM` | The downstream node `INM` lands on the pad marked `RFIN` |
| `Rshm`, 47 Ω | `INM` to `GND` | Across the die input and ground pads |
| `Rsho`, 1 kΩ | `RFOUT` to `GND` | Across the die output and ground pads |
| `Rdchoke`, 150 Ω | `VCC` to `COLL` | Across the board choke at the collector feed |

The original #172 assembly used 33 Ω and 56 Ω at the input. Issue #185
changed the values at those two board positions after comparing nominal
gain, input reflection, stability and resistor
tolerance. Both input resistors need 1 % parts. [Resistor comparison](../../sim/ac-gain/records/20261230-141308-cf6645b6-input-sweep.md)

These are ideal resistors in the electrical model. Each connection is available
at an existing labelled metal port. Here “pad” means the block's pin landing.
Bond pads and package interconnect belong to die integration. This placement permits the lossy network to be tested with
the routed die and keeps its resistor values independent of a poly resistor
geometry. Board traces, package parasitics and resistor tolerances have yet to
be modelled. DR 0007 specifies the board choke and bias source.

The die LVS reference removes these four cards as well as `Lchoke` and `Iref`,
exposes `COLL` and `VREF`, and connects the bottom plate of `XCin` to die port
`RFIN`. On the assembly side only `Rin` reaches the source-side `RFIN`.
Connecting the source directly to the die pad would bypass the series resistor.
All twelve capacitor tiles must reach the pad. The die geometry is the same as
before this board change. LVS and the metal probes check the die, while the
assembly netlist supplies the board connections above.

Gain and input reflection are referenced to the **board input**. The transient
benches measure output power at the 50 Ω load and count dissipation in the
stabilisation network in the assembly response. At `RFOUT` current divides
between `Rsho` and the load path. In the matched bench `Vbsense` measures only
the path into the L-section. These planes matter when comparing PAE or input
match with a die-only requirement.
