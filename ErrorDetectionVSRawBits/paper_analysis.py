#!/usr/bin/env python3
"""
paper_analysis.py  —  numbers and figures for the paper, from the stored raw data.

Reads the four *_raw.json files in qrng_output/FEZ and qrng_output/MARRAKESH and does
not use the QPU.

    python paper_analysis.py stream <noise|bell> <fez|marrakesh>   one stream -> JSON + bit files
    python paper_analysis.py seed                                  create the extractor seed (once)
    python paper_analysis.py figures                               all figures from the JSON files

Per stream: per-source bias, discard-versus-keep decoding (Bell), lag-1 and cross-source
correlation, drift, Toeplitz extraction, and next-bit / Markov tests on the raw and
extracted bits. The bit files are the input for the NIST SP 800-22 and SP 800-90B tools.

Toeplitz extractor: n = 10,000 input bits per block, m = floor(n*h - 2*log2(1/eps)) output
bits, eps = 2^-64 per block. h is the SP 800-90B non-IID estimate of the raw stream
(ea_non_iid -i -a, see H_90B). The seed comes from the operating system's CSPRNG, is
independent of the raw data, is stored next to the results, and is reused for all blocks.
"""

import glob
import json
import math
import os
import secrets
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "qrng_output", "paper_analysis")
SEED_FILE = os.path.join(OUT, "toeplitz_seed.hex")

H_90B = {"noise_fez": 0.918795, "bell_fez": 0.843680,
         "noise_marrakesh": 0.915628, "bell_marrakesh": 0.868498}
BLOCK_N = 10_000
LOG2_INV_EPS = 64


def min_entropy(p):
    return -np.log2(np.maximum(p, 1 - p))


def load(key):
    strategy, backend = key.split("_")
    path, = glob.glob(os.path.join(HERE, "qrng_output", backend.upper(),
                                   f"{strategy}_ibm_{backend}_*_raw.json"))
    with open(path) as f:
        d = json.load(f)
    shots = d["raw_measurements"]
    bits = np.frombuffer("".join(shots).encode(), dtype=np.uint8).reshape(len(shots), -1) - 48
    return d["run"], bits[:, ::-1]          # column i == classical bit i


def summary(per_source, pooled):
    bias = np.abs(per_source - 0.5)
    h = min_entropy(per_source)
    return {"pooled_p1": float(pooled), "pooled_bias": float(abs(pooled - 0.5)),
            "pooled_min_entropy": float(min_entropy(pooled)),
            "mean_bias": float(bias.mean()), "median_bias": float(np.median(bias)),
            "max_bias": float(bias.max()), "frac_below_half": float((per_source < 0.5).mean()),
            "mean_min_entropy": float(h.mean()), "min_min_entropy": float(h.min()),
            "per_source_p1": per_source.tolist()}


def correlations(x):
    """x: shots x sources, discarded entries set to NaN."""
    ok = ~np.isnan(x)
    y = np.where(ok, x - np.nanmean(x, axis=0), 0.0).astype(np.float32)
    ok = ok.astype(np.float32)

    def z_and_r(num, var_a, var_b):
        denom = np.sqrt(var_a * var_b)
        return num / denom

    lag = z_and_r((y[1:] * y[:-1]).sum(0), (y[1:] ** 2 * ok[:-1]).sum(0),
                  (y[:-1] ** 2 * ok[1:]).sum(0))
    n_lag = (ok[1:] * ok[:-1]).sum(0)
    var = (y ** 2).T @ ok
    cross = z_and_r(y.T @ y, var, var.T)
    n_cross = ok.T @ ok
    iu = np.triu_indices(x.shape[1], 1)
    drift = np.array([np.nanmean(b, axis=0) for b in np.array_split(x, 10)])
    return {"lag1_max_abs_r": float(np.abs(lag).max()),
            "lag1_above_5_sigma": int((np.abs(lag) * np.sqrt(n_lag) > 5).sum()),
            "cross_max_abs_r": float(np.abs(cross[iu]).max()),
            "cross_above_5_sigma": int((np.abs(cross[iu]) * np.sqrt(n_cross[iu]) > 5).sum()),
            "cross_pairs": int(len(iu[0])),
            "max_drift_10_blocks": float(np.ptp(drift, axis=0).max())}


def seed_bits(count):
    with open(SEED_FILE) as f:
        raw = bytes.fromhex(f.read().strip())
    bits = np.unpackbits(np.frombuffer(raw, dtype=np.uint8))
    if len(bits) < count:
        raise ValueError("Toeplitz seed too short")
    return bits[:count]


def toeplitz(bits, h):
    """y = T x (mod 2) per block, T[i, j] = seed[i - j + n - 1]."""
    n = BLOCK_N
    m = math.floor(n * h - 2 * LOG2_INV_EPS)
    seed = seed_bits(n + m - 1)
    size = 1 << math.ceil(math.log2(len(seed) + n))
    fs = np.fft.rfft(seed.astype(np.float64), size)
    blocks = bits[: len(bits) // n * n].reshape(-1, n)
    out = np.empty((len(blocks), m), dtype=np.uint8)
    for i, b in enumerate(blocks):
        conv = np.fft.irfft(fs * np.fft.rfft(b.astype(np.float64), size), size)[n - 1:n - 1 + m]
        r = np.rint(conv)
        if np.abs(conv - r).max() > 0.1:
            raise ArithmeticError("FFT rounding is not safe")
        out[i] = r.astype(np.int64) & 1
    return out.ravel(), m


def check_toeplitz():
    """Compare the FFT version with an explicit matrix product on one block."""
    x = np.random.default_rng(1).integers(0, 2, BLOCK_N).astype(np.uint8)
    y, m = toeplitz(x, 0.9)
    seed = seed_bits(BLOCK_N + m - 1).astype(np.int64)
    for i in (0, 1, m // 2, m - 1):
        row = seed[i + BLOCK_N - 1 - np.arange(BLOCK_N)]
        assert int(row @ x.astype(np.int64)) % 2 == y[i]


def tests(bits):
    import qrng_compare as q
    a = bits.astype(np.int8)
    nb, mk = q.strict_next_bit(a), q.markov_multi(a)
    return {"n_bits": int(len(a)), "p1": float(a.mean()),
            "segment_bias": [s["bias"] for s in q.bias_splits(a, 20)],
            "next_bit": {w: {k: v[k] for k in ("accuracy", "baseline", "auc", "auc_ci")}
                         for w, v in nb["per_window"].items()},
            "next_bit_verdict": nb["verdict"],
            "markov_excess": {o: v["accuracy"] - v["baseline"]
                              for o, v in mk["per_order"].items()},
            "markov_verdict": mk["verdict"]}


def run_stream(key):
    run, bits = load(key)
    if key.startswith("bell"):
        first, second = bits[:, ::2], bits[:, 1::2]
        ok = first == second
        x = np.where(ok, first, np.nan)
        stream = first[ok]
        res = {"sources": summary(np.nanmean(x, axis=0), stream.mean()),
               "keep_first": summary(first.mean(0), first.mean()),
               "keep_second": summary(second.mean(0), second.mean()),
               "p01": float(((first == 0) & (second == 1)).mean()),
               "p10": float(((first == 1) & (second == 0)).mean())}
    else:
        x, stream = bits.astype(np.float64), bits.ravel()
        res = {"sources": summary(bits.mean(0), stream.mean())}
    res.update(correlations(x))
    ext, m = toeplitz(stream, H_90B[key])
    qs = run["quantum_seconds"]
    res.update({"shots": run["shots"], "quantum_seconds": qs, "h_90b": H_90B[key],
                "toeplitz_n": BLOCK_N, "toeplitz_m": m, "raw_bits": int(len(stream)),
                "extracted_bits": int(len(ext)),
                "shots_per_extracted_mbit": run["shots"] / (len(stream) * m / BLOCK_N) * 1e6,
                "qpu_s_per_extracted_mbit": qs / (len(stream) * m / BLOCK_N) * 1e6,
                "raw": tests(stream), "extracted": tests(ext)})
    with open(os.path.join(OUT, key + ".json"), "w") as f:
        json.dump(res, f, indent=1)
    for name, b in (("raw", stream), ("extracted", ext)):
        with open(os.path.join(OUT, f"{key}_{name}.bits"), "wb") as f:
            f.write((b.astype(np.uint8) + 48).tobytes())
    print("done", key)


def figures():
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    res = {k: json.load(open(os.path.join(OUT, k + ".json"))) for k in H_90B}
    style = {"noise": ("#1f77b4", "#7fb8e6", "Hadamard"), "bell": ("#d62728", "#f4a3a3", "Bell")}
    paper = os.path.join(HERE, "paper")
    plt.rcParams.update({"font.size": 11})
    for backend in ("fez", "marrakesh"):
        fig, ax = plt.subplots(figsize=(6.4, 4.4))
        for s, (dark, light, name) in style.items():
            r = res[f"{s}_{backend}"]
            ax.plot(range(1, 21), r["raw"]["segment_bias"], "-o", ms=4, color=dark,
                    label=f"{name}, raw")
            ax.plot(range(1, 21), r["extracted"]["segment_bias"], "--o", ms=4, color=light,
                    label=f"{name}, extracted")
        ax.set(xlabel="Segment (1/20 of the stream)", ylabel=r"Bias $|p_1-0.5|$",
               xticks=range(1, 21), ylim=(-0.0005, 0.026))
        ax.tick_params(axis="x", labelsize=9)
        ax.grid(alpha=0.3)
        ax.legend(ncol=2, fontsize=9, loc="upper center")
        fig.tight_layout()
        fig.savefig(os.path.join(paper, f"fig_segbias_{backend}.png"), dpi=200)
        plt.close(fig)

        fig, ax = plt.subplots(figsize=(6.4, 4.4))
        ax.axhline(0.5, color="green", ls=":", label="Chance (0.5)")
        shift = -0.9
        for s, (dark, light, name) in style.items():
            for part, color, ls in (("raw", dark, "-"), ("extracted", light, "--")):
                nb = res[f"{s}_{backend}"][part]["next_bit"]
                w = [int(i) for i in nb]
                auc = [nb[i]["auc"] for i in nb]
                err = [[a - nb[i]["auc_ci"][0] for a, i in zip(auc, nb)],
                       [nb[i]["auc_ci"][1] - a for a, i in zip(auc, nb)]]
                ax.errorbar([i + shift for i in w], auc, yerr=err, color=color, ls=ls,
                            marker="o", ms=5, capsize=3, label=f"{name}, {part}")
                shift += 0.6
        ax.set(xlabel="Window size $W$ (previous bits)", ylabel="ROC-AUC (95% CI)",
               xticks=[8, 16, 24], ylim=(0.492, 0.511))
        ax.grid(alpha=0.3)
        ax.legend(ncol=2, fontsize=9, loc="upper center")
        fig.tight_layout()
        fig.savefig(os.path.join(paper, f"fig_nextbit_{backend}.png"), dpi=200)
        plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(6.4, 3.6), sharey=True)
    rng = np.random.default_rng(0)
    for ax, backend in zip(axes, ("fez", "marrakesh")):
        for i, (s, (dark, _, name)) in enumerate(style.items()):
            r = res[f"{s}_{backend}"]["sources"]
            p = np.array(r["per_source_p1"])
            ax.scatter(i + rng.uniform(-0.18, 0.18, len(p)), p - 0.5, s=12, color=dark, alpha=0.6)
            ax.hlines(r["pooled_p1"] - 0.5, i - 0.32, i + 0.32, color="black", lw=2,
                      label="Pooled stream" if i == 0 else None)
        ax.axhline(0, color="green", ls=":")
        ax.set(xticks=[0, 1], xticklabels=["Hadamard\n(per qubit)", "Bell\n(per pair)"],
               title=f"IBM {backend.capitalize()}", xlim=(-0.5, 1.5))
        ax.grid(alpha=0.3, axis="y")
    axes[0].set_ylabel(r"Signed bias $p_1-0.5$")
    axes[0].legend(fontsize=9, loc="lower left")
    fig.tight_layout()
    fig.savefig(os.path.join(paper, "fig_persource.png"), dpi=200)
    print("figures written")


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    if len(sys.argv) == 4 and sys.argv[1] == "stream":
        check_toeplitz()
        run_stream(f"{sys.argv[2]}_{sys.argv[3]}")
    elif sys.argv[1:] == ["seed"]:
        if os.path.exists(SEED_FILE):
            sys.exit("seed file already exists; not overwriting it")
        with open(SEED_FILE, "w") as f:
            f.write(secrets.token_hex(2 * BLOCK_N // 8) + "\n")
    elif sys.argv[1:] == ["figures"]:
        figures()
    else:
        sys.exit(__doc__)
