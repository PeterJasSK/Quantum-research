#!/usr/bin/env python3
"""
topology_figure.py  —  map of the qubits and Bell pairs used in July 2026, from the stored runs.

Writes paper/fig_topology.pdf (vector, for the paper) and paper/fig_topology.png (600 dpi).
Heron r2 numbering: eight rows of 16 qubits, with four connecting qubits after each row.
"""

import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from qiskit_ibm_runtime.fake_provider import FakeFez, FakeMarrakesh

import paper_analysis as pa


def position(q):
    row, col = divmod(q, 20)
    if col < 16:
        return col, -2 * row
    return 4 * (col - 16) + (3 if row % 2 == 0 else 1), -2 * row - 1


def draw(ax, name, backend):
    healthy = set(pa.load(f"noise_{name}")[0]["qubits_used"])
    pairs = {frozenset(p) for p in pa.load(f"bell_{name}")[0]["pairs_used"]}
    edges = {frozenset(e) for e in backend.coupling_map.get_edges()}
    assert pairs <= edges and {q for p in pairs for q in p} <= healthy
    for e in edges:
        (x1, y1), (x2, y2) = (position(q) for q in e)
        assert abs(x1 - x2) + abs(y1 - y2) == 1
        used = e in pairs
        ax.plot([x1, x2], [y1, y2], color="#d62728" if used else "0.75",
                lw=4.5 if used else 1.0, zorder=1, solid_capstyle="butt")
    for q in range(backend.num_qubits):
        x, y = position(q)
        ok = q in healthy
        ax.scatter(x, y, s=92, zorder=2, linewidths=0.9, facecolor="#1f3b73" if ok else "white",
                   edgecolor="#1f3b73" if ok else "0.45")
        ax.text(x, y, q, ha="center", va="center", fontsize=4.6, zorder=3,
                color="white" if ok else "0.35")
    ax.set_title(f"IBM {name.capitalize()}: {len(healthy)} qubits, {len(pairs)} pairs", fontsize=9)
    ax.set_aspect("equal")
    ax.axis("off")


fig, axes = plt.subplots(1, 2, figsize=(7.6, 4.0))
draw(axes[0], "fez", FakeFez())
draw(axes[1], "marrakesh", FakeMarrakesh())
fig.tight_layout(w_pad=1.5)
for ext in ("pdf", "png"):
    fig.savefig(os.path.join(pa.HERE, "paper", f"fig_topology.{ext}"), dpi=600)
