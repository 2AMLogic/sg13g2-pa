#!/usr/bin/env python3
"""Netlist-derived connectivity expectation for layout/pa, and the verdict over
`klt extract --probe` results.

    nets.py --expect <netlist.spice>                   expected net groups, as JSON
    nets.py --check <extract.json> <netlist.spice>     verdict; exit 0 match, 1 mismatch

An expected group is one netlist net and the probes that must share one
extracted cluster: every drawn device terminal on that net and the layout's
own label for the net (`pin:<net>`).

- An `XQ<n>` instance of the PDK HBT (the core `XQ<n>` and the bias device
  `XQref`) is `Nx` unit cells (DR 0003), and every unit is drawn: probes
  `XQ<n>#<u>.<C|B|E>` for u = 1..Nx, south to north.
- The resistor `Rb` is a PDK `rppd` card (`XRb n1 n2 sub rppd w= l=`): probes
  `Rb.1`, `Rb.2` on its Metal1 end pads, node 1 and node 2 of the card, and
  its substrate node must be the HBTs' substrate net, where the one tap is
  drawn (probe `TAP.B`).
- The capacitors `Cin` and `Cblock` are PDK `cap_cmim` cards (`XCin n1 n2
  cap_cmim w= l= m=`): node 1 is the top plate (TopMetal1) and node 2 the
  bottom plate (Metal5), the order the PDK's LVS reader takes a card in
  (decision record 0008). Each terminal is probed on its plate in every one
  of the CAP_TILES MIM tiles (`Cin.1#1` ... `Cin.2#12`), so a plate that is
  open between tiles shows up as a split net.

The LVS derivation checks the board connections and supplies the die net
names before grouping probes (DRs 0007 and 0009).
"""
import json
import re
from pathlib import Path
import sys

# The CLI is also invoked with python -I.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from lvs_reference import derive

TERMINALS = ("C", "B", "E")
DRAWN = re.compile(r"^XQ([0-9]+|ref)$")
DRAWN_PASSIVES = {"Rb": "rppd"}  # instance name -> the PDK model the layout draws
DRAWN_CAPS = {"Cin": "cap_cmim", "Cblock": "cap_cmim"}
CAP_TILES = 12  # route.py CAP_COLS x CAP_ROWS


def parse(text):
    """Split a SPICE netlist into its ports, the drawn devices, every other card."""
    name, ports, devices, cards = None, [], {}, {}
    for raw in text.splitlines():
        tokens = raw.split("*", 1)[0].split()
        if not tokens:
            continue
        head = tokens[0]
        bare = [t for t in tokens[1:] if "=" not in t]
        if head.startswith("."):
            if head.lower() == ".subckt":
                name, ports = bare[0], bare[1:]
            continue
        card = {"nodes": bare[:-1], "value": bare[-1],
                "params": [t for t in tokens[1:] if "=" in t]}
        cards[head] = card
        if DRAWN.match(head) and card["value"] == "npn13G2" and len(card["nodes"]) >= 3:
            nx = [t for t in card["params"] if t.lower().startswith("nx=")]
            units = int(nx[0].split("=")[1]) if len(nx) == 1 else 0
            if units < 1:
                raise ValueError(f"{head}: an npn13G2 card states Nx as a positive integer")
            devices[head] = {"model": card["value"], "nodes": card["nodes"], "nx": units}
    return {"name": name, "ports": ports, "devices": devices, "cards": cards}


def expected_groups(text):
    """Net name -> probe names that must form exactly one extracted cluster."""
    doc = parse(derive(text))
    if not doc["devices"]:
        raise ValueError("no drawn XQ<n> npn13G2 device in the netlist")
    groups = {net: set() for net in doc["ports"]}
    for dev, device in doc["devices"].items():
        for unit in range(1, device["nx"] + 1):
            for term, net in zip(TERMINALS, device["nodes"][:3], strict=True):
                groups.setdefault(net, set()).add(f"{dev}#{unit}.{term}")
    substrates = {d["nodes"][3] for d in doc["devices"].values() if len(d["nodes"]) > 3}
    if len(substrates) != 1:
        raise ValueError(f"the drawn HBTs name {len(substrates)} substrate nets; one tap is drawn")
    tap_net = substrates.pop()
    for card, model in DRAWN_PASSIVES.items():
        head, c = "X" + card, doc["cards"].get("X" + card)
        if c and c["value"] == model:
            if len(c["nodes"]) != 3:
                raise ValueError(f"{head}: a {model} card names two ends and a substrate node")
            for i, net in enumerate(c["nodes"][:2], 1):
                groups.setdefault(net, set()).add(f"{card}.{i}")
            if c["nodes"][2] != tap_net:
                raise ValueError(f"{head}: its substrate node is {c['nodes'][2]}, but the tap is "
                                 f"drawn on {tap_net}")
    for card, model in DRAWN_CAPS.items():
        head, c = "X" + card, doc["cards"].get("X" + card)
        if c and c["value"] == model and len(c["nodes"]) == 2:
            for i, net in enumerate(c["nodes"], 1):
                for k in range(1, CAP_TILES + 1):
                    groups.setdefault(net, set()).add(f"{card}.{i}#{k}")
    groups.setdefault(tap_net, set()).add("TAP.B")
    for net in groups:
        groups[net].add(f"pin:{net}")
    return {net: sorted(members) for net, members in groups.items()}


def check(probes, groups):
    """Compare a probe table with the expectation.

    `probes` is the `probes[]` list of a `klt extract` report, or the report
    itself. Every probe must be found; every group must be exactly one
    cluster, holding no probe of another group, named after its net.
    """
    if isinstance(probes, str):
        probes = json.loads(probes)
    if isinstance(probes, dict):
        probes = probes["probes"]
    table = {p["name"]: p for p in probes}
    problems = []
    clusters = {}
    for p in probes:
        if p.get("found"):
            clusters.setdefault(p["cluster_id"], []).append(p["name"])
    expected = {name for members in groups.values() for name in members}
    for name in sorted(expected - set(table)):
        problems.append(f"missing probe {name}: the extract run did not ask for it")
    for name in sorted(set(table) - expected):
        problems.append(f"unexpected probe {name}: no netlist terminal or port asks for it")
    for name in sorted(expected & set(table)):
        if not table[name].get("found"):
            problems.append(f"not found: {name} at ({table[name]['x_um']}, {table[name]['y_um']}) "
                            f"on {table[name]['layer']}")
    verdict = {}
    for net, members in sorted(groups.items()):
        found = [table[m] for m in members if m in table and table[m].get("found")]
        ids = sorted({p["cluster_id"] for p in found})
        if len(ids) != 1:
            problems.append(f"open: {net} spans {len(ids)} clusters {ids}")
            verdict[net] = None
            continue
        cid = ids[0]
        verdict[net] = cid
        extras = sorted(set(clusters[cid]) - set(members))
        if extras:
            others = sorted({g for g, ms in groups.items() if set(ms) & set(extras)})
            problems.append(f"short: {net} cluster {cid} also holds {extras} of {others}")
        wrong = sorted(p["name"] for p in found if p.get("net") != net)
        if wrong:
            labels = sorted({str(p.get("net")) for p in found if p["name"] in wrong})
            problems.append(f"name: {net} cluster {cid} holds probes labelled {labels}: {wrong}")
    return {"status": "match" if not problems else "mismatch",
            "problems": problems,
            "clusters": verdict,
            "probe_count": len(probes),
            "found_count": sum(1 for p in probes if p.get("found"))}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) == 2 and argv[0] == "--expect":
        with open(argv[1]) as fh:
            json.dump(expected_groups(fh.read()), sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0
    if len(argv) == 3 and argv[0] == "--check":
        with open(argv[1]) as fh:
            probes = json.load(fh)["probes"]
        with open(argv[2]) as fh:
            groups = expected_groups(fh.read())
        out = check(probes, groups)
        json.dump(out, sys.stdout, indent=2)
        sys.stdout.write("\n")
        return 0 if out["status"] == "match" else 1
    sys.stderr.write(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main())
