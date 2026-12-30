"""Recompute the #185 resistor screen from the two baseline AC replays.

Print a CSV of every pair, highest minimum band gain first within each grid.
Rin and Rshm form a series/shunt two-port in front of the biased amplifier.
Use 50 ohms to normalize B and C in the chain matrices.
"""

import csv
import json
import sys
from pathlib import Path

import numpy as np

RUN = Path(__file__).resolve().parent
SIM = RUN.parents[2]
sys.path.insert(0, str(SIM / "lib"))
from complex_vectors import load_complex_vectors
from sparams import band_extrema, s_from_nodes, stability


def pad(series, shunt):
    return np.array([[1 + series / shunt, series / 50], [50 / shunt, 1]])


def baseline(kind):
    bench = "ac_" + kind
    report = SIM / ("ac-" + kind) / "corners" / RUN.name / "baseline" / (bench + ".report.json")
    (corner,) = json.loads(report.read_text())["corners"]
    freq, nodes = load_complex_vectors(
        corner["artifacts"]["complex_vectors"], report, require_run_dir=True, validate_samples=True
    )
    s = s_from_nodes(nodes)
    s11, s12, s21, s22 = (s[name] for name in ("s11", "s12", "s21", "s22"))
    product = s12 * s21
    a = (1 + s11) * (1 - s22) + product
    b = (1 + s11) * (1 + s22) - product
    c = (1 - s11) * (1 - s22) - product
    d = (1 - s11) * (1 + s22) + product
    assembly = np.array([[a, b], [c, d]]).transpose(2, 0, 1) / (2 * s21[:, None, None])
    return freq, np.linalg.inv(pad(33, 56)) @ assembly


def s_with_pad(network, fixed_network):
    a, b, c, d = (network @ fixed_network).transpose(1, 2, 0).reshape(4, -1)
    total = a + b + c + d
    return {
        "s11": (a + b - c - d) / total,
        "s21": 2 / total,
        "s12": 2 * (a * d - b * c) / total,
        "s22": (-a + b - c + d) / total,
    }


def main():
    _, band = baseline("gain")
    freq, wideband = baseline("stability")
    e24 = (10, 11, 12, 13, 15, 16, 18, 20, 22, 24, 27, 30, 33, 36, 39, 43, 47, 51, 56, 62, 68, 75, 82, 91)
    grids = [
        (
            "E24",
            [float(f"{r}e{n}") for n in range(-2, 2) for r in e24],
            [float(f"{r}e{n}") for n in range(-1, 5) for r in e24],
        ),
        (
            "E96",
            [18.2, 18.7, 19.1, 19.6, 20, 20.5, 21, 21.5, 22.1, 22.6, 23.2, 23.7, 24.3, 24.9],
            [38.3, 39.2, 40.2, 41.2, 42.2, 43.2, 44.2, 45.3, 46.4, 47.5, 48.7, 49.9, 51.1, 52.3],
        ),
    ]
    csv_out = csv.writer(sys.stdout)
    csv_out.writerow(
        [
            "grid",
            "Rin_ohm",
            "Rshm_ohm",
            "min_S21_dB",
            "worst_S11_dB",
            "min_mu",
            "f_min_mu_Hz",
            "min_k",
            "max_abs_delta",
            "max_abs_S11",
            "max_abs_S22",
            "eligibility",
        ]
    )
    for name, series, shunts in grids:
        rows = []
        for rin in series:
            for rshm in shunts:
                network = pad(rin, rshm)
                gain, reflection = band_extrema(s_with_pad(network, band))
                sweep = stability(s_with_pad(network, wideband))
                i = np.argmin(sweep["mu"])
                mu = sweep["mu"][i]
                p1, p2 = sweep["max_abs_s11"], sweep["max_abs_s22"]
                checks = {"band S11": reflection < -10, "mu": mu > 1, "abs(S11)": p1 < 1, "abs(S22)": p2 < 1}
                failed = " + ".join(label for label, passed in checks.items() if not passed)
                rows.append(
                    (
                        name,
                        rin,
                        rshm,
                        gain,
                        reflection,
                        mu,
                        freq[i],
                        min(sweep["k"]),
                        max(sweep["abs_delta"]),
                        p1,
                        p2,
                        failed or "eligible",
                    )
                )
        csv_out.writerows(sorted(rows, key=lambda row: row[3], reverse=True))


if __name__ == "__main__":
    main()
