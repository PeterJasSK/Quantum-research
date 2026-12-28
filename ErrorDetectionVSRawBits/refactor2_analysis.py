#!/usr/bin/env python3
"""
refactor2_analysis.py  —  recalculations requested in the second review round.

Uses stored data only, no QPU time.

    python refactor2_analysis.py bits              write the eight July *.bits files (raw, extracted)
    python refactor2_analysis.py nist <sts folder> NIST SP 800-22 with corrected parameters
    python refactor2_analysis.py qubits            Hadamard versus Bell bias on the same qubits
    python refactor2_analysis.py cost              QPU time per extracted Mbit, complete blocks only
    python refactor2_analysis.py depth             circuit depth after transpilation

<sts folder> is a compiled copy of the NIST reference suite 2.1.2 (the folder with "assess").
"nist" first repeats the old parameters (M = 128, m = 14) and stops if the result differs from
the stored reports, so old and new values are known to come from the same bits and the same code.

Writes to qrng_output/refactor2/.
"""

import glob
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

import numpy as np

import paper_analysis as pa
import repeat_analysis as ra

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "qrng_output", "refactor2")
REPORTS = os.path.join(pa.OUT, "nist_reports")
STREAMS = [f"{k}_{part}" for k in pa.H_90B for part in ("raw", "extracted")]


def save(name, obj):
    with open(os.path.join(OUT, name), "w") as f:
        json.dump(obj, f, indent=1)


def write_bits():
    for key in pa.H_90B:
        _, b = pa.load(key)
        if key.startswith("bell"):
            first, second = b[:, ::2], b[:, 1::2]
            b = first[first == second]
        b = b.ravel()
        ext, m = pa.toeplitz(b, pa.H_90B[key])
        for part, x in (("raw", b), ("extracted", ext)):
            with open(os.path.join(pa.OUT, f"{key}_{part}.bits"), "wb") as f:
                f.write((x + 48).astype(np.uint8).tobytes())
        print(key, len(b), len(ext), m)


# --------------------------------------------------------------------------- NIST SP 800-22

TESTS = {"BlockFrequency": 2, "FFT": 7, "Serial": 14}


def assess(sts, stream, n, tests, block=128, serial=16):
    """Run the reference suite in a private copy; returns the report text."""
    path = os.path.join(pa.OUT, stream + ".bits")
    count = os.path.getsize(path) // n
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, "sts")
        shutil.copytree(sts, work, ignore=shutil.ignore_patterns("data", "obj", "src"))
        os.symlink(path, os.path.join(work, "in.txt"))
        select = "".join("1" if i in [TESTS[t] for t in tests] else "0" for i in range(1, 16))
        answers = ["0", "in.txt", "0", select]
        menu = [(t, v) for t, v in (("BlockFrequency", block), ("Serial", serial)) if t in tests]
        for i, (_, value) in enumerate(menu, 1):
            answers += [str(i), str(value)]
        if menu:
            answers.append("0")
        answers += [str(count), "0"]
        r = subprocess.run(["./assess", str(n)], cwd=work, input="\n".join(answers) + "\n",
                           capture_output=True, text=True)
        with open(os.path.join(work, "experiments", "AlgorithmTesting",
                               "finalAnalysisReport.txt")) as f:
            report = f.read()
    if "Statistical Testing Complete" not in r.stdout:
        raise RuntimeError(f"{stream}: assess did not finish\n{r.stdout[-500:]}")
    return report


def parse(report):
    """Rows of the final report: test -> list of (histogram, uniformity p, passed, total)."""
    rows = {}
    for line in report.splitlines():
        m = re.match(r"\s*((?:\d+\s+){10})(\S+)\s+\*?\s*(\d+)/(\d+)\s+\*?\s*(\w+)\s*$", line)
        if m:
            p = None if m[2].startswith("-") else float(m[2])
            rows.setdefault(m[5], []).append((m[1].split(), p, int(m[3]), int(m[4])))
    return rows


def verdict(rows):
    k = rows[0][3]
    limit = 0.99 - 3 * math.sqrt(0.99 * 0.01 / k)
    fail = any(p / k < limit or (u is not None and u < 1e-4) for _, u, p, _ in rows)
    return {"passed": min(r[2] for r in rows), "total": k,
            "uniformity_p": [r[1] for r in rows], "passed_each": [r[2] for r in rows],
            "fail": fail}


def nist(sts):
    def job(stream):
        stored = {}
        for length in ("short", "long"):
            with open(os.path.join(REPORTS, f"sts_{stream}_{length}.txt")) as f:
                stored[length] = parse(f.read())
        old = parse(assess(sts, stream, 100_000, TESTS, 128, 14))
        for t in TESTS:
            if old[t] != stored["short"][t]:
                raise RuntimeError(f"{stream}/{t}: stored report is not reproduced")
        new = assess(sts, stream, 100_000, ["BlockFrequency", "Serial"], 2000, 13)
        fft = assess(sts, stream, 1_000_000, ["FFT"])
        if parse(fft)["FFT"] != stored["long"]["FFT"]:
            raise RuntimeError(f"{stream}/FFT long: stored report is not reproduced")
        for name, text in (("short_M2000_m13", new), ("long_fft", fft)):
            with open(os.path.join(OUT, "nist_reports", f"sts_{stream}_{name}.txt"), "w") as f:
                f.write(text)
        new = parse(new)
        return stream, {"BlockFrequency_M128": verdict(old["BlockFrequency"]),
                        "BlockFrequency_M2000": verdict(new["BlockFrequency"]),
                        "Serial_m14": verdict(old["Serial"]),
                        "Serial_m13": verdict(new["Serial"]),
                        "FFT_1e5": verdict(old["FFT"]),
                        "FFT_1e6": verdict(parse(fft)["FFT"])}

    os.makedirs(os.path.join(OUT, "nist_reports"), exist_ok=True)
    with ThreadPoolExecutor(6) as pool:
        res = dict(pool.map(job, STREAMS))
    save("nist.json", res)
    print("stored reports reproduced for all streams")
    for t in next(iter(res.values())):
        print(f"{t:22s}" + "".join(f"{r[t]['passed']:>5}/{r[t]['total']}{'*' if r[t]['fail'] else ' '}"
                                   for r in res.values()))


# --------------------------------------------------------------------------- same qubits

def same_qubits(noise, bell):
    """Hadamard p1 and Bell p1 on the qubits that belong to a Bell pair."""
    (nr, nb), (br, bb) = noise, bell
    column = {q: i for i, q in enumerate(nr["qubits_used"])}
    pairs = br["pairs_used"]
    h = nb.mean(0)
    paired = np.array([[h[column[a]], h[column[b]]] for a, b in pairs])
    others = np.array([h[i] for q, i in column.items() if q not in {x for p in pairs for x in p}])
    keep = bb.mean(0).reshape(-1, 2)
    ok = bb[:, ::2] == bb[:, 1::2]
    discard = np.array([bb[ok[:, k], 2 * k].mean() for k in range(len(pairs))])
    d = (keep - paired).ravel()
    by_pair = (keep - paired).mean(1)              # the two qubits of a pair are not independent
    return {"pairs": len(pairs), "qubits": 2 * len(pairs),
            "hadamard_mean_p1": paired.mean(), "hadamard_mean_bias": abs(paired - .5).mean(),
            "hadamard_median_bias": float(np.median(abs(paired - .5))),
            "hadamard_unpaired_qubits": len(others), "hadamard_unpaired_mean_p1": others.mean(),
            "hadamard_unpaired_mean_bias": abs(others - .5).mean(),
            "bell_qubit_mean_p1": keep.mean(), "bell_qubit_mean_bias": abs(keep - .5).mean(),
            "bell_discard_mean_p1": discard.mean(), "bell_discard_mean_bias": abs(discard - .5).mean(),
            "bias_ratio_bell_hadamard": abs(discard - .5).mean() / abs(paired - .5).mean(),
            "difference_mean": d.mean(), "difference_se": by_pair.std(ddof=1) / math.sqrt(len(pairs)),
            "qubits_lower_in_bell": int((d < 0).sum()),
            "correlation": float(np.corrcoef(paired.ravel(), keep.ravel())[0, 1])}


def qubits():
    res = {f"july_{b}": same_qubits(pa.load(f"noise_{b}"), pa.load(f"bell_{b}"))
           for b in ("fez", "marrakesh")}
    for d in sorted(glob.glob(os.path.join(HERE,
                                           "qrng_output", "repeat", "ibm_*"))):
        res["december_" + os.path.basename(d).split("_")[1]] = same_qubits(
            ra.load(d, "noise"), ra.load(d, "bell"))
    save("same_qubits.json", res)
    for k in next(iter(res.values())):
        print(f"{k:30s}" + "".join(f"{r[k]:12.4f}" if isinstance(r[k], float) else f"{r[k]:12d}"
                                   for r in res.values()))


# --------------------------------------------------------------------------- cost and depth

def cost():
    res = {}
    for key in pa.H_90B:
        with open(os.path.join(pa.OUT, key + ".json")) as f:
            r = json.load(f)
        blocks = r["raw_bits"] // pa.BLOCK_N
        bits = blocks * r["toeplitz_m"]
        assert bits == r["extracted_bits"]
        res[key] = {"blocks": blocks, "m": r["toeplitz_m"], "extracted_bits": bits,
                    "quantum_seconds": r["quantum_seconds"],
                    "shots_per_mbit": r["shots"] / bits * 1e6,
                    "qpu_s_per_mbit": r["quantum_seconds"] / bits * 1e6,
                    "usd_per_mbit": 1.6 * r["quantum_seconds"] / bits * 1e6,
                    "qpu_s_per_mbit_before": r["qpu_s_per_extracted_mbit"]}
    for b in ("fez", "marrakesh"):
        res[f"ratio_{b}"] = res[f"bell_{b}"]["qpu_s_per_mbit"] / res[f"noise_{b}"]["qpu_s_per_mbit"]
    save("cost.json", res)
    print(json.dumps(res, indent=1))


def depth():
    """July circuits rebuilt on the July qubits and transpiled for the same processor type."""
    from qiskit_ibm_runtime.fake_provider import FakeFez, FakeMarrakesh
    from repeat_run import transpile
    res = {}
    for b, backend in (("fez", FakeFez()), ("marrakesh", FakeMarrakesh())):
        for key in ("noise", "bell"):
            run, _ = pa.load(f"{key}_{b}")
            layout = run.get("qubits_used") or [q for p in run["pairs_used"] for q in p]
            qc, = transpile(key, layout, backend)

            def gate(i, skip=()):
                return i.operation.name not in ("measure", "barrier", *skip)
            res[f"{key}_{b}"] = {"depth_with_measurement": qc.depth(),
                                 "depth_gates": qc.depth(gate),
                                 "depth_physical_gates": qc.depth(lambda i: gate(i, ("rz",))),
                                 "depth_two_qubit": qc.depth(lambda i: i.operation.name == "cz"),
                                 "gates": dict(qc.count_ops())}
    save("depth.json", res)
    for k, v in res.items():
        print(k, v)


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    simple = {"bits": write_bits, "qubits": qubits, "cost": cost, "depth": depth}
    if len(sys.argv) == 2 and sys.argv[1] in simple:
        simple[sys.argv[1]]()
    elif len(sys.argv) == 3 and sys.argv[1] == "nist":
        nist(os.path.abspath(sys.argv[2]))
    else:
        sys.exit(__doc__)
