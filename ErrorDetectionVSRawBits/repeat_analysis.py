#!/usr/bin/env python3
"""
repeat_analysis.py  —  analysis of a repeat_run.py round. Does not use the QPU.

    python repeat_analysis.py <run directory>             summary, diagnostics, calibration table
    python repeat_analysis.py <run directory> --bits      also write *.bits for the NIST tools
    python repeat_analysis.py <run directory> --h90b NOISE BELL
                                                          full paper analysis with extraction, using
                                                          the SP 800-90B estimates of the new streams

Writes to <run directory>/analysis/:
    summary.json       bias, discard versus keep, correlations; July values next to them if the
                       processor was used in July
    diagnostics.csv    per pair: outcome probabilities of prep11 and prep11cz, measured Bell p1
    calibration.csv    per qubit used: readout errors, T1, T2, sx error, before each group

In diagnostics.csv, bell_p1_model is what the Bell stream should show if the only errors were
those seen by prep11cz (for the 11 branch) and the calibrated prob_meas1_prep0 (for the 00
branch). It is a simple model for judging how much of the bias these errors explain.
"""

import argparse
import csv
import glob
import json
import os

import numpy as np

import paper_analysis as pa


def load(run_dir, name):
    path, = glob.glob(os.path.join(run_dir, f"{name}_*_raw.json"))
    with open(path) as f:
        d = json.load(f)
    shots = d["raw_measurements"]
    bits = np.frombuffer("".join(shots).encode(), dtype=np.uint8).reshape(len(shots), -1) - 48
    return d["run"], bits[:, ::-1]


def outcomes(bits):
    """Per pair: probabilities of 00, 01, 10, 11 (first qubit written first)."""
    code = 2 * bits[:, ::2] + bits[:, 1::2]
    return np.array([(code == c).mean(axis=0) for c in range(4)])


def calibration(run_dir, group):
    with open(os.path.join(run_dir, f"calibration_{group}.json")) as f:
        p = json.load(f)["properties"]
    qubits = [{x["name"]: x["value"] for x in q} for q in p["qubits"]]
    sx, cz = {}, {}
    for g in p["gates"]:
        err = next((x["value"] for x in g["parameters"] if x["name"] == "gate_error"), None)
        if g["gate"] == "sx":
            sx[g["qubits"][0]] = err
        elif g["gate"] == "cz":
            cz[frozenset(g["qubits"])] = err
    return qubits, sx, cz


def write_csv(path, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


def summarise(run_dir):
    _, nb = load(run_dir, "noise")
    _, bb = load(run_dir, "bell")
    first, second = bb[:, ::2], bb[:, 1::2]
    ok = first == second
    x = np.where(ok, first, np.nan)
    return {
        "noise": {"sources": pa.summary(nb.mean(0), nb.mean()),
                  **pa.correlations(nb.astype(np.float64))},
        "bell": {"sources": pa.summary(np.nanmean(x, axis=0), first[ok].mean()),
                 "keep_first": pa.summary(first.mean(0), first.mean()),
                 "keep_second": pa.summary(second.mean(0), second.mean()),
                 "p01": float(((first == 0) & (second == 1)).mean()),
                 "p10": float(((first == 1) & (second == 0)).mean()),
                 **pa.correlations(x)}}


def diagnostics(run_dir):
    run, b0 = load(run_dir, "prep11")
    _, b1 = load(run_dir, "prep11cz")
    bell_run, bb = load(run_dir, "bell")
    assert run["pairs_used"] == bell_run["pairs_used"]
    plain, with_cz, bell = outcomes(b0), outcomes(b1), outcomes(bb)
    n0, n1 = len(b0), len(b1)
    qubits, _, cz = calibration(run_dir, "diag")
    rows = []
    for k, (a, b) in enumerate(run["pairs_used"]):
        p, c, m = plain[:, k], with_cz[:, k], bell[:, k]
        read00 = np.prod([1 - qubits[q].get("prob_meas1_prep0", np.nan) for q in (a, b)])
        rows.append({
            "q_first": a, "q_second": b, "cz_error_calibrated": cz.get(frozenset((a, b))),
            **{f"prep11_p{o}": p[i] for i, o in enumerate(("00", "01", "10", "11"))},
            **{f"prep11cz_p{o}": c[i] for i, o in enumerate(("00", "01", "10", "11"))},
            "p11_lost_by_cz": p[3] - c[3],
            "p11_lost_by_cz_stderr": np.sqrt(p[3] * (1 - p[3]) / n0 + c[3] * (1 - c[3]) / n1),
            "bell_p1": m[3] / (m[0] + m[3]),
            "bell_p1_model": c[3] / (c[3] + read00 + c[0])})
    return rows


def calibration_rows(run_dir):
    rows = []
    for group, name in (("noise", "noise"), ("bell", "bell"), ("diag", "prep11")):
        run, _ = load(run_dir, name)
        used = run.get("qubits_used") or [q for p in run["pairs_used"] for q in p]
        qubits, sx, _ = calibration(run_dir, group)
        rows += [{"group": group, "qubit": q, "sx_error": sx.get(q),
                  **{k: qubits[q].get(k) for k in ("readout_error", "prob_meas0_prep1",
                                                   "prob_meas1_prep0", "T1", "T2")}}
                 for q in used]
    return rows


def paper_pipeline(run_dir, out, h_noise, h_bell):
    """Same extraction and tests as the paper, with the same Toeplitz seed."""
    pa.OUT = out
    pa.H_90B = {"noise_repeat": h_noise, "bell_repeat": h_bell}
    pa.load = lambda key: load(run_dir, key.split("_")[0])
    pa.check_toeplitz()
    for key in pa.H_90B:
        pa.run_stream(key)


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("run_dir")
    ap.add_argument("--bits", action="store_true")
    ap.add_argument("--h90b", nargs=2, type=float, metavar=("NOISE", "BELL"))
    a = ap.parse_args()
    run_dir = os.path.abspath(a.run_dir)
    out = os.path.join(run_dir, "analysis")
    os.makedirs(out, exist_ok=True)

    with open(os.path.join(run_dir, "manifest.json")) as f:
        manifest = json.load(f)
    if manifest["dry_run"]:
        print("DRY RUN: simulated data, not a result.\n")
    new = summarise(run_dir)
    result = {"backend": manifest["backend"], "timestamp": manifest["timestamp"],
              "dry_run": manifest["dry_run"], "repeat": new, "july": {}}
    short = manifest["backend"].replace("ibm_", "")
    july_dir = os.path.dirname(pa.SEED_FILE)
    for s in ("noise", "bell"):
        path = os.path.join(july_dir, f"{s}_{short}.json")
        if os.path.exists(path):
            with open(path) as f:
                old = json.load(f)
            result["july"][s] = {k: old[k] for k in new[s]}
    with open(os.path.join(out, "summary.json"), "w") as f:
        json.dump(result, f, indent=1)

    print(f"{'stream':14s}{'pooled bias':>13s}{'mean bias':>11s}{'max bias':>10s}{'p1<0.5':>8s}")
    for label, data in (("repeat", new), ("july", result["july"])):
        for s in data:
            r = data[s]["sources"]
            print(f"{s + ' ' + label:14s}{r['pooled_bias']:13.4f}{r['mean_bias']:11.4f}"
                  f"{r['max_bias']:10.4f}{r['frac_below_half']:8.0%}")
    b = new["bell"]
    print(f"\nBell pooled bias: discard {b['sources']['pooled_bias']:.4f}, "
          f"keep first {b['keep_first']['pooled_bias']:.4f}, "
          f"keep second {b['keep_second']['pooled_bias']:.4f}   "
          f"p01 {b['p01']:.4f}  p10 {b['p10']:.4f}")

    rows = diagnostics(run_dir)
    write_csv(os.path.join(out, "diagnostics.csv"), rows)
    write_csv(os.path.join(out, "calibration.csv"), calibration_rows(run_dir))
    col = {k: np.array([r[k] for r in rows], dtype=float) for k in rows[0]}
    err = np.sqrt((col["p11_lost_by_cz_stderr"] ** 2).sum()) / len(rows)
    print(f"\nDiagnostics, mean over {len(rows)} pairs")
    print(f"  P(11) after prep11        {col['prep11_p11'].mean():.4f}")
    print(f"  P(11) after prep11 + CZ   {col['prep11cz_p11'].mean():.4f}")
    print(f"  lost by the CZ            {col['p11_lost_by_cz'].mean():.4f} +- {err:.4f}")
    print(f"  Bell p1 measured / model  {col['bell_p1'].mean():.4f} / "
          f"{col['bell_p1_model'].mean():.4f}")

    if a.bits:
        _, nb = load(run_dir, "noise")
        _, bb = load(run_dir, "bell")
        ok = bb[:, ::2] == bb[:, 1::2]
        for name, s in (("noise", nb.ravel()), ("bell", bb[:, ::2][ok])):
            with open(os.path.join(out, f"{name}_raw.bits"), "wb") as f:
                f.write((s + 48).astype(np.uint8).tobytes())
    if a.h90b:
        paper_pipeline(run_dir, out, *a.h90b)
    print(f"\nFiles -> {out}")


if __name__ == "__main__":
    main()
