#!/usr/bin/env python3
"""
followup_run.py  —  why does the same qubit give a lower p1 in the Bell run than in the Hadamard run?

One job on one processor, on the qubits and pairs of a December repeat round. All circuits run in
the same job, so differences between them are not caused by a new calibration or by daily drift.

    prep00, prep01, prep10    prepare the state, measure            (requested, item 1)
    h_first                   H on the first qubit of each pair, no CZ, measure both    (item 2)
    h_all_paired              H on every healthy qubit, measure only the paired ones    (item 3)
    prep11                    completes the readout matrix of each pair       (reference)
    h_all                     the Hadamard generator, every qubit measured    (reference)
    bell                      the Bell-pair generator                         (reference)

    python followup_run.py plan   <repeat run directory>          checks, estimate, no submission
    python followup_run.py dry    <repeat run directory>          local simulation, no QPU
    python followup_run.py run    <repeat run directory> --live   REAL RUN, about 125 s of QPU time
    python followup_run.py resume <followup directory>            fetch a submitted job
    python followup_run.py analyse <followup directory>           summary.json, per_qubit.csv
"""

import argparse
import json
import os
import sys
from datetime import datetime, timezone

import numpy as np
from qiskit import QuantumCircuit
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2 as Sampler

import qrng_bell_pairs as bell
import repeat_run as rr
from repeat_analysis import write_csv

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "qrng_output", "followup")
NAMES = ["prep00", "prep01", "prep10", "prep11", "h_first", "h_all_paired", "h_all", "bell"]
SHOTS = 50_000


def layout_of(repeat_dir):
    """Pairs of the Bell run first, then the remaining qubits of the Hadamard run."""
    with open(os.path.join(repeat_dir, "manifest.json")) as f:
        m = json.load(f)
    paired = m["groups"]["bell"]["layout"]
    others = [q for q in m["groups"]["noise"]["layout"] if q not in set(paired)]
    return m["backend"], paired, others


def circuit(name, n_paired, n_all):
    wide = name.startswith("h_all")
    n = n_all if wide else n_paired
    measured = n_all if name == "h_all" else n_paired
    qc = QuantumCircuit(n, measured)
    first, second = range(0, n_paired, 2), range(1, n_paired, 2)
    if name.startswith("prep"):
        for q in (*(first if name[4] == "1" else ()), *(second if name[5] == "1" else ())):
            qc.x(q)
    elif name == "h_first":
        qc.h(first)
    elif wide:
        qc.h(range(n))
    else:
        qc.h(first)
        qc.cx(first, second)
    qc.measure(range(measured), range(measured))
    return qc


def transpile(backend, paired, others):
    out = []
    for name in NAMES:
        layout = paired + (others if name.startswith("h_all") else [])
        pm = generate_preset_pass_manager(optimization_level=1, backend=backend,
                                          initial_layout=layout)
        qc = pm.run(circuit(name, len(paired), len(paired) + len(others)))
        ops = qc.count_ops()
        n, k = len(paired), len(paired) // 2
        want = {"x": k * name[4:].count("1") if name.startswith("prep") else 0,
                "sx": {"h_first": k, "bell": 3 * k}.get(name, len(layout) if len(layout) > n else 0),
                "cz": k if name == "bell" else 0}
        measured = [None] * qc.num_clbits
        for i in qc.data:
            if i.operation.name == "measure":
                measured[qc.find_bit(i.clbits[0]).index] = qc.find_bit(i.qubits[0]).index
        if any(ops.get(g, 0) != c for g, c in want.items()) or measured != layout[:len(measured)]:
            raise RuntimeError(f"{name}: unexpected circuit after transpilation {dict(ops)}")
        out.append(qc)
    return out


def store(result, manifest, out):
    for name, res in zip(NAMES, result):
        rr.write_json(os.path.join(out, f"{name}_raw.json"),
                      {"run": {"circuit": name, "backend": manifest["backend"],
                               "pairs_used": manifest["pairs"], "other_qubits": manifest["others"],
                               "job_id": manifest["job_id"]},
                       "raw_measurements": list(res.data.values())[0].get_bitstrings()})


def finish(job, manifest, out, backend, dry):
    result = job.result()
    store(result, manifest, out)
    if not dry:
        rr.refresh(backend, dry)
        rr.save_calibration(backend, os.path.join(out, "calibration_after.json"))
        manifest["quantum_seconds"] = bell.qpu_seconds(job)
        manifest["metrics"] = bell._safe(job.metrics)
        print(f"QPU seconds: {manifest['quantum_seconds']}")
    manifest["finished"] = datetime.now(timezone.utc).isoformat()
    rr.write_json(os.path.join(out, "manifest.json"), manifest)
    analyse(out)


def load(out, name):
    with open(os.path.join(out, f"{name}_raw.json")) as f:
        shots = json.load(f)["raw_measurements"]
    return (np.frombuffer("".join(shots).encode(), np.uint8).reshape(len(shots), -1) - 48)[:, ::-1]


def outcomes(bits):
    code = 2 * bits[:, ::2] + bits[:, 1::2]
    return np.array([(code == c).mean(0) for c in range(4)])          # outcome x pair


def analyse(out):
    with open(os.path.join(out, "manifest.json")) as f:
        m = json.load(f)
    n = 2 * len(m["pairs"])
    data = {name: load(out, name)[:, :n] for name in NAMES}
    prob = {k: outcomes(v) for k, v in data.items()}                  # 4 x pairs
    p1 = {k: v.mean(0) for k, v in data.items()}
    # Readout matrix of each pair, R[measured, prepared, pair], and the outcome distribution
    # corrected with its inverse. State preparation errors are contained in R.
    R = np.stack([prob[f"prep{s}"] for s in ("00", "01", "10", "11")], axis=1)

    def corrected(name):
        x = np.stack([np.linalg.solve(R[:, :, k], prob[name][:, k]) for k in range(n // 2)], axis=1)
        return np.stack([x[2] + x[3], x[1] + x[3]], axis=1).ravel(), x

    cor = {k: corrected(k) for k in ("h_first", "h_all_paired", "h_all", "bell")}
    first = np.arange(n) % 2 == 0

    def stat(d):
        d = np.asarray(d, float)
        by_pair = d.reshape(-1, 2).mean(1) if len(d) == n else d    # qubits of a pair are not independent
        return {"mean": d.mean(), "se": by_pair.std(ddof=1) / np.sqrt(len(by_pair)), "median": float(np.median(d)),
                "negative": int((d < 0).sum()), "n": len(d)}

    eps10 = np.stack([1 - (prob["prep10"][2] + prob["prep10"][3]),
                      1 - (prob["prep01"][1] + prob["prep01"][3])], axis=1).ravel()   # read 0, sent 1
    eps01 = np.stack([prob["prep00"][2] + prob["prep00"][3],
                      prob["prep00"][1] + prob["prep00"][3]], axis=1).ravel()         # read 1, sent 0
    b = prob["bell"]
    ideal = (R[:, 0] + R[:, 3]) / 2                    # ideal Bell state seen through the readout
    model_keep = np.stack([ideal[2] + ideal[3], ideal[1] + ideal[3]], axis=1).ravel()
    model_discard = ideal[3] / (ideal[0] + ideal[3])
    xb = cor["bell"][1]
    res = {"backend": m["backend"], "dry_run": m["dry_run"], "shots": m["shots"],
           "quantum_seconds": m.get("quantum_seconds"), "pairs": n // 2,
           "p1_measured": {"h_all": stat(p1["h_all"]), "h_all_paired": stat(p1["h_all_paired"]),
                           "h_first (first qubits)": stat(p1["h_first"][first]),
                           "h_all (first qubits)": stat(p1["h_all"][first]),
                           "bell": stat(p1["bell"]), "bell (first qubits)": stat(p1["bell"][first]),
                           "bell_discard": stat(b[3] / (b[0] + b[3]))},
           "p1_readout_corrected": {k: stat(v[0]) for k, v in cor.items() if k != "h_first"}
           | {"h_first (first qubits)": stat(cor["h_first"][0][first])},
           "readout": {"P(0|1)": stat(eps10), "P(1|0)": stat(eps01),
                       "expected_shift_of_p1": stat((eps01 - eps10) / 2),
                       "ideal Bell state, p1 per qubit": stat(model_keep),
                       "ideal Bell state, p1 after discard": stat(model_discard),
                       "bell_discard, corrected": stat(xb[3] / (xb[0] + xb[3]))},
           "differences": {
               "bell - h_all": stat(p1["bell"] - p1["h_all"]),
               "bell - h_all, corrected": stat(cor["bell"][0] - cor["h_all"][0]),
               "h_all_paired - h_all": stat(p1["h_all_paired"] - p1["h_all"]),
               "h_first - h_all (first qubits)": stat((p1["h_first"] - p1["h_all"])[first]),
               "bell - h_first (first qubits)": stat((p1["bell"] - p1["h_first"])[first]),
               "bell - h_first, corrected (first qubits)":
                   stat((cor["bell"][0] - cor["h_first"][0])[first])}}
    rr.write_json(os.path.join(out, "summary.json"), res)
    qubits = [q for p in m["pairs"] for q in p]
    write_csv(os.path.join(out, "per_qubit.csv"),
              [{"qubit": q, "role": "first" if i % 2 == 0 else "second",
                "read0_sent1": eps10[i], "read1_sent0": eps01[i],
                **{f"p1_{k}": p1[k][i] for k in ("h_first", "h_all_paired", "h_all", "bell")},
                **{f"p1_{k}_corrected": v[0][i] for k, v in cor.items()}}
               for i, q in enumerate(qubits)])
    for part in ("p1_measured", "p1_readout_corrected", "readout", "differences"):
        print(f"\n{part}")
        for k, v in res[part].items():
            print(f"  {k:44s}{v['mean']:9.4f} +- {v['se']:.4f}  median {v['median']:8.4f}"
                  f"  below 0: {v['negative']}/{v['n']}")
    print(f"\nFiles -> {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["plan", "dry", "run", "resume", "analyse"])
    ap.add_argument("directory")
    ap.add_argument("--live", action="store_true", help="required for run")
    ap.add_argument("--shots", type=int)
    a = ap.parse_args()
    d = os.path.abspath(a.directory)
    if a.command == "analyse":
        return analyse(d)
    if a.command == "run" and not a.live:
        ap.error("run uses real QPU time; add --live to confirm")
    if a.command == "resume":
        with open(os.path.join(d, "manifest.json")) as f:
            m = json.load(f)
        service = QiskitRuntimeService()
        return finish(service.job(m["job_id"]), m, d, service.backend(m["backend"]), False)

    name, paired, others = layout_of(d)
    dry = a.command == "dry"
    shots = a.shots or (1_000 if dry else SHOTS)
    if dry:
        from qiskit_aer import AerSimulator
        from qiskit_ibm_runtime.fake_provider import FakeFez
        backend = FakeFez()
        mode = AerSimulator.from_backend(backend, method="matrix_product_state")
    else:
        service = QiskitRuntimeService()
        backend = mode = service.backend(name)
    isa = transpile(backend, paired, others)
    need = len(NAMES) * shots * rr.SEC_PER_SHOT + rr.SEC_PER_JOB
    print(f"{backend.name}: {len(paired) // 2} pairs, {len(paired) + len(others)} qubits, "
          f"{len(NAMES)} circuits x {shots:,} shots, ~{need:.0f} s QPU")
    if not dry:
        left = service.usage().get("usage_remaining_seconds")
        print(f"quota left {left} s, pending jobs {backend.status().pending_jobs}")
        if left is not None and left < need:
            sys.exit("Not enough QPU quota.")
    if a.command == "plan":
        return print("Circuits are as expected. Nothing was submitted.")

    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = os.path.join(ROOT, f"{'dry_' if dry else ''}{backend.name}_{ts}")
    os.makedirs(out)
    if not dry:
        rr.refresh(backend, dry)
        rr.save_calibration(backend, os.path.join(out, "calibration_before.json"))
    job = Sampler(mode=mode).run(isa, shots=shots)
    m = {"backend": backend.name, "timestamp": ts, "dry_run": dry, "shots": shots,
         "source": os.path.relpath(d, HERE), "circuits": NAMES, "job_id": job.job_id(),
         "pairs": [list(p) for p in zip(paired[::2], paired[1::2])], "others": others}
    rr.write_json(os.path.join(out, "manifest.json"), m)
    print(f"job {job.job_id()} -> {out}")
    finish(job, m, out, backend, dry)


if __name__ == "__main__":
    main()
