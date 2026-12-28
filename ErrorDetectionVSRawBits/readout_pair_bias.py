#!/usr/bin/env python3
"""
readout_pair_bias.py  —  |p1 - 0.5| of Bell versus Hadamard in the same pair (paper, Sec. 5.8).

Uses the stored raw data of the follow-up jobs (28 December 2026). Needs only numpy, no QPU.

    python readout_pair_bias.py                       both stored follow-up runs
    python readout_pair_bias.py <followup directory>  one run

For each pair of qubits:
    Bell       |p1 - 0.5| after discarding 01 and 10
    Hadamard   mean of |p1 - 0.5| of the two qubits, circuit h_all
    gap        Bell - Hadamard
The table shows means over pairs, measured and corrected for readout. The correction solves
R x = p for each pair, where column s of the 4x4 matrix R is the outcome distribution measured
after preparing s = 00, 01, 10, 11. Preparation errors are therefore counted as readout errors.
The 95% interval of the gap is a bootstrap over pairs. "shift" is the signed mean p1 of Bell
minus Hadamard, for comparison.

Writes readout_pair_bias.csv (one row per pair) to the run directory.
"""

import csv
import glob
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
STATES = ("00", "01", "10", "11")


def outcomes(run_dir, name, n_pairs):
    """Outcome probabilities, pairs x 4. The paired qubits come first in every circuit."""
    with open(os.path.join(run_dir, f"{name}_raw.json")) as f:
        shots = json.load(f)["raw_measurements"]
    bits = np.frombuffer("".join(shots).encode(), np.uint8).reshape(len(shots), -1) - 48
    bits = bits[:, ::-1][:, :2 * n_pairs]                      # column i == classical bit i
    code = 2 * bits[:, ::2] + bits[:, 1::2]
    return np.stack([(code == c).mean(0) for c in range(4)], axis=1)


def p1_values(bell, hadamard):
    """p1 of Bell after discard (pairs) and of the two Hadamard qubits (pairs x 2)."""
    return (bell[:, 3] / (bell[:, 0] + bell[:, 3]),
            np.stack([hadamard[:, 2] + hadamard[:, 3], hadamard[:, 1] + hadamard[:, 3]], axis=1))


def analyse(run_dir):
    with open(os.path.join(run_dir, "manifest.json")) as f:
        manifest = json.load(f)
    pairs = manifest["pairs"]
    bell, had = (outcomes(run_dir, n, len(pairs)) for n in ("bell", "h_all"))
    readout = np.stack([outcomes(run_dir, f"prep{s}", len(pairs)) for s in STATES], axis=2)

    def correct(p):
        return np.linalg.solve(readout, p[:, :, None])[:, :, 0]

    print(f"\n{manifest['backend']}, {len(pairs)} pairs" + ("  (DRY RUN)" * manifest["dry_run"]))
    print(f"{'':12s}{'Hadamard':>10s}{'Bell':>10s}{'gap':>10s}{'95% interval':>20s}{'shift':>10s}")
    pick = np.random.default_rng(0).integers(0, len(pairs), (10_000, len(pairs)))
    rows = [{"q_first": a, "q_second": b} for a, b in pairs]
    for label, data in (("measured", (bell, had)), ("corrected", (correct(bell), correct(had)))):
        b, h = p1_values(*data)
        bias_b, bias_h = np.abs(b - 0.5), np.abs(h - 0.5).mean(1)
        gap = bias_b - bias_h
        low, high = np.percentile(gap[pick].mean(1), [2.5, 97.5])
        print(f"{label:12s}{bias_h.mean():10.4f}{bias_b.mean():10.4f}{gap.mean():10.4f}"
              f"{f'{low:.4f} to {high:.4f}':>20s}{b.mean() - h.mean():10.4f}")
        for k, row in enumerate(rows):
            row.update({f"bias_hadamard_{label}": bias_h[k], f"bias_bell_{label}": bias_b[k],
                        f"gap_{label}": gap[k]})
    with open(os.path.join(run_dir, "readout_pair_bias.csv"), "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    if len(sys.argv) > 2 or sys.argv[1:2] in (["-h"], ["--help"]):
        sys.exit(__doc__)
    dirs = sys.argv[1:] or sorted(glob.glob(os.path.join(HERE, "qrng_output", "followup", "ibm_*")))
    for d in dirs:
        analyse(d)
