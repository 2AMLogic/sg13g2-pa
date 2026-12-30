# Clarification to record 20261121-003533-b2746d0-match-backoff: collector impedance

No new simulation. The record is unchanged.

Its collector impedances, 0.49 +15.19j ohm at 2 f0 and 0.22 +27.15j ohm at
3 f0, are a historical approximation that **excludes the on-chip `Lchoke`**.
The DUT of the source run had a 100 nH `Lchoke` from `VCC` to `COLL`
(`sim/psat-sweep/corners/20261121-003533-b2746d0-match/inputs/sg13g2-pa.spice`).
With that branch in parallel, the values at the collector are about
0.485 +15.119j ohm at 2 f0 and 0.216 +26.991j ohm at 3 f0 (arithmetic over
ideal elements).
