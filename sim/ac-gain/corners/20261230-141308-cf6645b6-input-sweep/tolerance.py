"""Sensitivity and tolerance band of Rin and Rshm for two shortlisted pairs.

Print a CSV. Uses the same two-port transform of the baseline replays as
screen.py. Rin and Rshm vary independently; every other element is nominal.
Slopes are central differences over +/-1 % of one resistor. Box rows give the
worst value of each figure over a 41 x 41 grid spanning +/-tol on both.
"""

import csv
import sys

import numpy as np
from screen import baseline, pad, s_with_pad

from sparams import band_extrema, stability


def main():
    _, band = baseline("gain")
    _, wideband = baseline("stability")

    def figures(rin, rshm):
        network = pad(rin, rshm)
        gain, reflection = band_extrema(s_with_pad(network, band))
        mu = min(stability(s_with_pad(network, wideband))["mu"])
        return np.array([gain, reflection, mu])

    out = csv.writer(sys.stdout)
    out.writerow(["Rin_ohm", "Rshm_ohm", "quantity", "min_S21_dB", "worst_S11_dB", "min_mu"])
    for rin, rshm in ((22, 47), (20.5, 45.3)):
        out.writerow([rin, rshm, "nominal", *figures(rin, rshm)])
        d_rin = (figures(rin * 1.01, rshm) - figures(rin * 0.99, rshm)) / 2
        d_rshm = (figures(rin, rshm * 1.01) - figures(rin, rshm * 0.99)) / 2
        out.writerow([rin, rshm, "per +1% Rin", *d_rin])
        out.writerow([rin, rshm, "per +1% Rshm", *d_rshm])
        for tol in (0.01, 0.02, 0.05):
            scales = np.linspace(1 - tol, 1 + tol, 41)
            box = np.array([figures(rin * a, rshm * b) for a in scales for b in scales])
            out.writerow([rin, rshm, f"worst at +/-{tol:.0%}", box[:, 0].min(), box[:, 1].max(), box[:, 2].min()])


if __name__ == "__main__":
    main()
