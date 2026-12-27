#!/usr/bin/env python3
"""
repeat_run.py  —  repeat of the July 2026 experiment, in reversed order, with diagnostics.

One round on one processor is three job groups, in this order (July ran Bell first):

    noise   all-Hadamard QRNG, every healthy qubit            (as qrng_noise_hadamard.py)
    bell    Bell-pair QRNG on the greedy coupler matching      (as qrng_bell_pairs.py)
    diag    same pairs as "bell", two circuits in one job:
              prep11      prepare |11>, measure
              prep11cz    prepare |11>, CZ, measure

Qubit selection, circuits and transpiler settings are those of the July scripts, which are
imported. The calibration is fetched again before each group and once after the last one,
and the complete IBM record is saved every time.

    python repeat_run.py plan   ibm_fez           selection and QPU estimate, submits nothing
    python repeat_run.py dry                      whole pipeline on a local fake processor
    python repeat_run.py run    ibm_fez --live    REAL RUN, uses QPU time
    python repeat_run.py resume <run directory> --live    continue an interrupted real run
    python repeat_run.py usage  <run directory>   correct the stored QPU seconds, no new jobs
    python repeat_run.py july   ibm_fez           save the calibration of 7 July 2026

Results go to qrng_output/repeat/<backend>_<timestamp>/. manifest.json records each job id
as soon as the job is submitted, so "resume" fetches submitted jobs instead of paying twice.
"""

import argparse
import json
import math
import os
import sys
import time
from datetime import datetime, timezone

from qiskit import QuantumCircuit
from qiskit.transpiler.preset_passmanagers import generate_preset_pass_manager
from qiskit_ibm_runtime import QiskitRuntimeService, SamplerV2 as Sampler

import qrng_bell_pairs as bell
import qrng_noise_hadamard as noise

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "qrng_output", "repeat")
ORDER = ["noise", "bell", "diag"]
SHOTS = {"noise": 85_000, "bell": 240_000, "diag": 50_000}      # diag: per circuit
SHOTS_PER_JOB = 50_000
DIAG = ["prep11", "prep11cz"]
JULY = datetime(2026, 7, 7, 11, 35, tzinfo=timezone.utc)

# Fit to the July jobs: 50,000 shots = 15-16 s, 30,000 = 10 s, 35,000 = 11 s
SEC_PER_SHOT, SEC_PER_JOB = 0.0003, 1.0


def write_json(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(obj, f, default=str)
    os.replace(tmp, path)


def diagnostic_circuit(n_pairs, with_cz):
    n = 2 * n_pairs
    qc = QuantumCircuit(n, n)
    qc.x(range(n))
    qc.barrier()                       # keeps the transpiler from merging or dropping the CZ
    if with_cz:
        for k in range(n_pairs):
            qc.cz(2 * k, 2 * k + 1)
        qc.barrier()
    qc.measure(range(n), range(n))
    return qc


def circuits(group, layout):
    """Logical circuits of a group. layout is a flat list of physical qubits."""
    if group == "noise":
        return [noise.build_circuit(layout)]
    pairs = list(zip(layout[::2], layout[1::2]))
    if group == "bell":
        return [bell.build_circuit(pairs)[0]]
    return [diagnostic_circuit(len(pairs), cz) for cz in (False, True)]


def transpile(group, layout, backend):
    pm = generate_preset_pass_manager(optimization_level=1, backend=backend,
                                      initial_layout=layout)
    isa = pm.run(circuits(group, layout))
    n_pairs = len(layout) // 2
    want_cz = {"noise": [0], "bell": [n_pairs], "diag": [0, n_pairs]}[group]
    for qc, want in zip(isa, want_cz):
        two_qubit = sum(1 for i in qc.data if i.operation.num_qubits == 2
                        and i.operation.name != "barrier")
        measured = [None] * len(layout)
        for i in qc.data:
            if i.operation.name == "measure":
                measured[qc.find_bit(i.clbits[0]).index] = qc.find_bit(i.qubits[0]).index
        if two_qubit != want or measured != list(layout):
            raise RuntimeError(f"{group}: unexpected circuit after transpilation "
                               f"({two_qubit} two-qubit gates, expected {want})")
    return isa


def select(group, backend, pairs):
    if group == "noise":
        return list(noise.select_qubits(backend))
    if group == "bell":
        return [q for p in bell.select_pairs(backend) for q in p]
    return pairs


def save_calibration(backend, path, when=None):
    """Complete IBM record: readout errors, T1, T2, gate errors, all with timestamps."""
    props = backend.properties(datetime=when) if when else backend.properties()
    if props is None:
        raise RuntimeError("no calibration data returned")
    write_json(path, {"fetched_utc": datetime.now(timezone.utc).isoformat(),
                      "requested_utc": when and when.isoformat(),
                      "properties": props.to_dict()})
    print(f"Calibration    : {props.last_update_date} -> {os.path.basename(path)}")


def refresh(backend, dry):
    if not dry:
        backend.properties(refresh=True)     # later properties() calls use this copy


def chunks(total):
    return [min(SHOTS_PER_JOB, total - s) for s in range(0, total, SHOTS_PER_JOB)]


def estimate(shots):
    n = {g: chunks(shots[g]) for g in ORDER}
    sec = {g: sum(s * SEC_PER_SHOT * (2 if g == "diag" else 1) + SEC_PER_JOB for s in n[g])
           for g in ORDER}
    for g in ORDER:
        print(f"  {g:6s} {len(n[g])} job(s)  ~{sec[g]:4.0f} s QPU")
    print(f"  total             ~{sum(sec.values()):4.0f} s QPU")
    return sum(sec.values())


def store(group, layout, jobs, results, manifest, out):
    """Write *_raw.json in the July format, so paper_analysis.py can read it."""
    names = DIAG if group == "diag" else [group]
    for i, name in enumerate(names):
        shots = [b for r in results for b in list(r[i].data.values())[0].get_bitstrings()]
        qs = sum(j["quantum_seconds"] for j in jobs)
        run = {"strategy": name, "backend": manifest["backend"],
               "processor_type": manifest["processor_type"], "timestamp": manifest["timestamp"],
               "dry_run": manifest["dry_run"], "shots": len(shots),
               "calibration_file": f"calibration_{group}.json",
               "quantum_seconds": qs / len(names)}
        if group == "noise":
            run.update(bits_per_shot=len(layout), qubits_used=layout, n_qubits_used=len(layout))
            stream = noise.process(shots)
        else:
            pairs = [list(p) for p in zip(layout[::2], layout[1::2])]
            run.update(bits_per_shot=len(pairs), pairs_used=pairs, n_pairs_used=len(pairs),
                       policy="discard")
            stream, bad, total = bell.process(shots, len(pairs), "discard")
            run.update(forbidden=bad, forbidden_rate=bad / total)
        run.update(total_bits=len(stream), bias=abs(stream.count("1") / len(stream) - 0.5))
        stem = os.path.join(out, f"{name}_{manifest['backend']}_{manifest['timestamp']}")
        write_json(stem + "_raw.json", {"run": run, "jobs": jobs, "raw_measurements": shots})
        if group != "diag":
            with open(stem + "_processed.txt", "w") as f:
                f.write("bits:" + stream + "\n")


def update_usage(service, manifest, out):
    """IBM finalises quantum_seconds some time after a job ends; until then it can read 0.
    Replace the stored values by the final ones, in the manifest and the *_raw.json files."""
    pending = 0
    for group, state in manifest["groups"].items():
        for entry in state["jobs"]:
            for _ in range(6):
                metrics = service.job(entry["job_id"]).metrics()
                usage = metrics.get("usage", {})
                if usage.get("status") == "complete" and usage.get("quantum_seconds"):
                    entry.update(quantum_seconds=float(usage["quantum_seconds"]), metrics=metrics)
                    break
                time.sleep(5)
            else:
                pending += 1
        names = DIAG if group == "diag" else [group]
        for name in names:
            path = os.path.join(out, f"{name}_{manifest['backend']}_{manifest['timestamp']}_raw.json")
            with open(path) as f:
                d = json.load(f)
            d["jobs"] = state["jobs"]
            d["run"]["quantum_seconds"] = sum(j["quantum_seconds"] for j in state["jobs"]) / len(names)
            write_json(path, d)
    write_json(os.path.join(out, "manifest.json"), manifest)
    if pending:
        print(f"WARNING: usage of {pending} job(s) is not final; run 'repeat_run.py usage' later")


def execute(backend, sampler, service, manifest, out):
    path = os.path.join(out, "manifest.json")
    dry = manifest["dry_run"]
    for group in ORDER:
        state = manifest["groups"].setdefault(group, {})
        if state.get("done"):
            continue
        print(f"\n[{group}]")
        if "layout" not in state:
            refresh(backend, dry)
            save_calibration(backend, os.path.join(out, f"calibration_{group}.json"))
            pairs = manifest["groups"].get("bell", {}).get("layout")
            state["layout"] = [int(q) for q in select(group, backend, pairs)]
            state["jobs"] = [{"shots": s, "job_id": None} for s in chunks(manifest["shots"][group])]
            write_json(path, manifest)
        if not state["layout"]:
            raise RuntimeError("no healthy qubits or couplers selected")
        isa = transpile(group, state["layout"], backend)
        results = []
        for n, entry in enumerate(state["jobs"], 1):
            job = service.job(entry["job_id"]) if entry["job_id"] and not dry else None
            if job is not None and str(job.status()) in ("ERROR", "CANCELLED"):
                entry.setdefault("failed_job_ids", []).append(entry["job_id"])
                job = None
            if job is None:
                job = sampler.run(isa, shots=entry["shots"])
                entry["job_id"] = job.job_id()
                write_json(path, manifest)
            print(f"  job {n}/{len(state['jobs'])}: {entry['job_id']} "
                  f"({entry['shots']:,} shots x {len(isa)}) ...", end="", flush=True)
            res = job.result()
            results.append(res)
            qs = 0.0 if dry else bell.qpu_seconds(job)
            entry.update(quantum_seconds=0.0 if math.isnan(qs) else qs,
                         metrics={} if dry else bell._safe(job.metrics),
                         result_metadata=bell._safe(lambda: res.metadata),
                         pub_metadata=[bell._safe(lambda r=r: r.metadata) for r in res])
            print(f" done (qpu {qs:.1f} s)")
        store(group, state["layout"], state["jobs"], results, manifest, out)
        state["done"] = True
        write_json(path, manifest)
    if not manifest.get("finished"):
        refresh(backend, dry)
        save_calibration(backend, os.path.join(out, "calibration_after.json"))
        manifest["finished"] = datetime.now(timezone.utc).isoformat()
        write_json(path, manifest)
    if not dry:
        update_usage(service, manifest, out)
    total = sum(j["quantum_seconds"] for g in manifest["groups"].values() for j in g["jobs"])
    print(f"\n--- DONE ---  QPU {total:.0f} s\nData -> {out}")
    print(f"Next: python repeat_analysis.py {os.path.relpath(out)}")


def new_manifest(backend, shots, dry):
    import qiskit
    import qiskit_ibm_runtime
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = os.path.join(ROOT, f"{'dry_' if dry else ''}{backend.name}_{ts}")
    os.makedirs(out)
    return {"backend": backend.name, "processor_type": str(getattr(backend, "processor_type", "")),
            "timestamp": ts, "dry_run": dry, "order": ORDER, "shots": shots,
            "started": datetime.now(timezone.utc).isoformat(),
            "versions": {"python": sys.version.split()[0], "qiskit": qiskit.__version__,
                         "qiskit_ibm_runtime": qiskit_ibm_runtime.__version__},
            "groups": {}}, out


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["plan", "dry", "run", "resume", "usage", "july"])
    ap.add_argument("target", nargs="?", help="backend name, or run directory for resume")
    ap.add_argument("--live", action="store_true", help="required for run and resume")
    for g in ORDER:
        ap.add_argument(f"--{g}-shots", type=int, default=None)
    a = ap.parse_args()
    if a.command != "dry" and not a.target:
        ap.error(f"{a.command} needs a target")
    if a.command in ("run", "resume") and not a.live:
        ap.error(f"{a.command} uses real QPU time; add --live to confirm")
    shots = {g: getattr(a, f"{g}_shots") or (2_000 if a.command == "dry" else SHOTS[g])
             for g in ORDER}

    if a.command == "dry":
        from qiskit_aer import AerSimulator
        from qiskit_ibm_runtime.fake_provider import FakeFez
        backend = FakeFez()
        sim = AerSimulator.from_backend(backend, method="matrix_product_state")
        manifest, out = new_manifest(backend, shots, True)
        return execute(backend, Sampler(mode=sim), None, manifest, out)

    service = QiskitRuntimeService()
    if a.command == "usage":
        out = os.path.abspath(a.target)
        with open(os.path.join(out, "manifest.json")) as f:
            manifest = json.load(f)
        update_usage(service, manifest, out)
        for g, state in manifest["groups"].items():
            print(f"{g:6s} {sum(j['quantum_seconds'] for j in state['jobs']):.0f} s")
        return
    if a.command == "resume":
        out = os.path.abspath(a.target)
        with open(os.path.join(out, "manifest.json")) as f:
            manifest = json.load(f)
        if manifest["dry_run"]:
            sys.exit("dry runs cannot be resumed")
        backend = service.backend(manifest["backend"])
        return execute(backend, Sampler(mode=backend), service, manifest, out)

    backend = service.backend(a.target)
    if a.command == "july":
        folder = os.path.join(ROOT, "july_calibration")
        os.makedirs(folder, exist_ok=True)
        return save_calibration(backend, os.path.join(folder, f"{backend.name}_20260707.json"), JULY)

    print(f"Backend : {backend.name}   pending jobs: {backend.status().pending_jobs}")
    need = estimate(shots)
    left = service.usage().get("usage_remaining_seconds")
    print(f"  quota left        {left} s")
    if left is not None and left < need:
        sys.exit("Not enough QPU quota for this round.")
    if a.command == "plan":
        layout = None
        for g in ORDER:
            layout = select(g, backend, layout)
            transpile(g, layout, backend)
        return print("Circuits transpile correctly. Nothing was submitted.")
    manifest, out = new_manifest(backend, shots, False)
    execute(backend, Sampler(mode=backend), service, manifest, out)


if __name__ == "__main__":
    main()
