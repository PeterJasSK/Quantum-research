# Error detection vs raw bits: Bell-pair and Hadamard QRNG on IBM Heron

Code, raw data and paper. July 2026 data: `qrng_output/FEZ`, `qrng_output/MARRAKESH`.

| File | Purpose |
|---|---|
| `qrng_noise_hadamard.py`, `qrng_bell_pairs.py` | July data collection |
| `paper_analysis.py` | numbers and figures of the paper, from the stored raw data |
| `qrng_compare.py`, `nist_pure.py` | statistical tests |
| `repeat_run.py` | repeat in reversed order, diagnostic circuits, calibration records |
| `repeat_analysis.py` | analysis of a repeat round, next to the July values |
| `refactor2_analysis.py` | recalculations of the second review round: NIST parameters, same qubits, cost, depth |
| `followup_run.py` | one-job measurement that separates readout, parallel measurement and entangling step |
| `readout_pair_bias.py` | \|p1 - 0.5\| of Bell vs Hadamard in the same pair, measured and corrected for readout (Sec. 5.8) |
| `topology_figure.py` | map of the qubits and pairs used, `paper/fig_topology.pdf` |
| `REFACTOR_2.md` | points of the second review round and their status |
| `paper/bell_hadamard_qrng_iop.tex` | current paper (IOP template); `conference_101719.tex` is the older IEEE version |
| `make_package.sh` | zip of code and raw data for a co-author |

## Repeat experiment

July ran Bell first, then Hadamard. A repeat round runs, on one processor:

1. Hadamard, 85,000 shots
2. Bell pairs, 240,000 shots
3. Diagnostics on the same pairs as step 2, 50,000 shots each, in one job:
   `prep11` (prepare 11, measure) and `prep11cz` (prepare 11, CZ, measure)

Qubits and pairs are selected from the calibration of the day with the July rules, so they are
not necessarily the July pairs. The full IBM calibration record (readout errors, CZ errors, T1,
T2, with timestamps) is saved before each step and after the last one.

### QPU time

Estimated from the July jobs (about 0.3 ms per shot plus 1 s per job):

| | Hadamard | Bell | Diagnostics | Round |
|---|---|---|---|---|
| One processor | 27 s | 77 s | 31 s | **135 s** |
| Two processors | 54 s | 154 s | 62 s | **270 s** |

July used 199 s for both processors, without diagnostics.

### Processors

On 27 December 2026 the account could use `ibm_fez` and `ibm_kingston`; `ibm_marrakesh` was not
available. Fez can be repeated directly. Kingston is a new processor, not a repeat of Marrakesh.

### Steps

```bash
pip install -r requirements.txt
python repeat_run.py dry                    # local simulation, about 45 s, no QPU
python repeat_run.py plan ibm_fez           # selection, estimate, quota; submits nothing
python repeat_run.py run ibm_fez --live     # REAL RUN, about 135 s of QPU time
python repeat_run.py resume <run directory> --live    # only after an interruption
python repeat_analysis.py <run directory> --bits
./make_package.sh
```

For the min-entropy and extraction results, run the NIST SP 800-90B tool on the two `.bits` files
in `<run directory>/analysis`, as for the paper (`ea_non_iid -i -a`; the tool may need the bits
converted to one byte per symbol, 0 or 1). Then pass both estimates:
`python repeat_analysis.py <run directory> --h90b NOISE BELL`.

`qrng_output/repeat/july_calibration/ibm_fez_20260707.json` is the July calibration of Fez,
fetched later from IBM. The one for Marrakesh could not be fetched.
