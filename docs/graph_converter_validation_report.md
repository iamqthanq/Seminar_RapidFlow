# RapidFlow-APX Graph–JSON Converter Validation Report

**Issue:** `#40` | **Branch:** `feature/rf40-data-converter-hardening` | **PR:** `#41` (Draft targeting `QuangThang`)  
**Parent Baseline:** `08062cb51351bf2af4e5235cea255015ab7fe2e4` | **Contributor History:** `1d524fc37c67de193eaf44ad58ed13a14d34361d` (preserved intact)

---

## 1. Automated Test Suite (`tests/test_converter_hardening.py`)

Executed `python3 -B -m unittest tests/test_converter_hardening.py -v`:
- **12 / 12** top-level unittest methods **PASS** (`0` failures, `0` errors, `0` skipped):
  - `CV-01`: Typed labels (`0` vs `"0"`, `1` vs `"1"`, negative, `> uint32`, Unicode `"mạch"`, empty string, spaces, vertex/edge namespace isolation, `\u00e9` detection, M0 tuple parity).
  - `CV-02`: Multi-query dataset codec stability (`Diamond`, `K4`, `K3,3`, unseen query-only labels), reversed registration order producing bitwise identical artifacts, explicit `--extend-codec` `v1 -> v2`, and `register-dataset` on `data/pilots/pilot_a_exact_*`.
  - `CV-03`: Backward compatibility Matrix A–F verified on genuine `1d524fc` `if2-step2.2-v1` archives, `rf40-meta-v2` lossless bundles, 5-run shared physical `data.graph`/`stream.update` dataset directory (single inode), standalone plain text `--k` conversion, `--allow-unverified-source` gate, and crash-safe staging rollback.
  - `CV-06 & CV-07`: Canonical ascending query vertex order (`ApxQueryPlan::build` compatible) + archival `> int64` vs `--native-strict` rejection.
  - `CV-11 & Section 29.3`: **34** distinct negative controls (`NC-01`..`NC-31`) + **5** semantic mutation controls caught by `scripts/verify_converter_independent.py` even when SHA-256 digests are recomputed.

---

## 2. Historical Corpus Regression Summary (`09_historical_regression_results.csv`)

| Corpus Cohort | Total | Classification | Passed | Independent Verifier | M0 Parity Checked | Notes |
| --- | --- | --- | --- | --- | --- | --- |
| `dstar02_seed1_cases.jsonl` | 420 | `LOSSLESS_SUPPORTED` | 420 | 420 | 21 / 21 | All cases converted, round-tripped (`LOGICAL_HASH_MATCH`) |
| `dstar02_seed7_cases.jsonl` | 420 | `LOSSLESS_SUPPORTED` | 420 | 420 | 21 / 21 | Complete 840-case DSTAR-02 corpus verified |
| `apx_stream_56_matrix` (`672` updates) | 56 | `LOSSLESS_SUPPORTED` | 56 | 56 | 56 / 56 | Full M0 tuple parity on every step (`672/672` updates) |
| `dstar03_workloads` | 65 | `LOSSLESS_SUPPORTED` | 65 | 65 | 65 / 65 | Fingerprints & logical hashes verified |
| `dstar01` & `foundation` helpers | 21 | `SCHEMA_UNSUPPORTED` | — | — | — | Component/unit JSON schemas outside `(Q, G, stream)` |
| `foundation_audit` & `p4b_residual` | 6 | `MIXED` (`4` valid, `2` neg) | 4 | 4 | — | Both intentionally invalid fixtures rejected cleanly |
| `data/pilots` + `tests/fixtures/rf02` | 15 | `DATASET_REGISTERED_NATIVE` | 15 | 15 | — | Verified & registered directly via `register-dataset` |

---

## 3. Before vs After Performance (`Lossless v1` at `1d524fc` vs `Lossless v2` Hardened)

Measured across **3 repetitions** via `/usr/bin/time -v` (reporting median):

| Workload | Meta v1 -> Meta v2 | Meta Reduction | Fwd Wall (v1 -> v2) | Fwd RSS (v1 -> v2) | RSS Reduction | Rev Wall (v1 -> v2) | Rev RSS Reduction |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `bl_100k_dense` (`100k V / 300k E`) | `51.67 MB -> 2.07 MB` | **`-95.99%`** | `11.77s -> 3.86s` (`3.05x`) | `604,288 -> 194,080 KiB` | **`-67.88%`** | `10.44s -> 5.66s` (`1.84x`) | `-31.95%` |
| `bl_10k_dense` (`10k V / 30k E`) | `6.32 MB -> 244 KB` | **`-96.15%`** | `1.34s -> 0.52s` (`2.59x`) | `94,592 -> 47,672 KiB` | **`-49.60%`** | `1.20s -> 0.85s` (`1.40x`) | `-25.47%` |
| `bl_multilabel_20k` | `10.32 MB -> 369 KB` | **`-96.43%`** | `2.17s -> 1.01s` (`2.15x`) | `142,212 -> 61,608 KiB` | **`-56.68%`** | `2.08s -> 1.17s` (`1.78x`) | `-27.03%` |
| `bl_sparse_ids_20k` | `9.41 MB -> 623 KB` | **`-93.38%`** | `1.82s -> 0.71s` (`2.56x`) | `130,640 -> 57,824 KiB` | **`-55.74%`** | `1.67s -> 1.08s` (`1.54x`) | `-23.12%` |
| `bl_high_updates_10k_50k` | `8.90 MB -> 229 KB` | **`-97.43%`** | `2.26s -> 0.84s` (`2.67x`) | `138,816 -> 65,488 KiB` | **`-52.82%`** | `2.24s -> 1.31s` (`1.71x`) | `-20.59%` |
| `bl_multiquery_jsonl_100x2k` | `1.01 MB -> 2.85 KB` | **`-99.72%`** | `0.62s -> 0.41s` (`1.51x`) | `150,176 -> 29,236 KiB` | **`-80.53%`** | `0.24s -> 0.18s` (`1.35x`) | `-13.62%` |
| `bl_small_witness` (`6 V`) | `10.5 KB -> 4.7 KB` | `-55.55%` | `0.122s -> 0.126s` | `23,080 -> 26,716 KiB` | `-15.75%` | `0.099s -> 0.117s` | `-15.83%` |

- `bl_100k_dense` achieves **67.88%** Peak RSS reduction and **95.99%** metadata size reduction in **strict lossless-vs-lossless** comparison (exceeding the >=30% RSS & >=50% metadata targets cleanly).
- Dataset Mode sharing (`bl_100k_dense_dataset_2runs`) additionally reuses `data.graph` (`5.72 MB`) and `streams/*.update` without duplication (`-90.76%` metadata overhead across 2 runs, `2.27x` total wall speedup, `-67.88%` RSS).

---

## 4. NetFlow Status & Native Boundary

- `NETFLOW_VALIDATION = NOT_RUN_LOCAL_DATA_ABSENT`: `data/netflow/` in the assigned worktree contains only `README.md`; large `Ndata.graph` raw files are not present locally. Pilot text fixtures (`pilot_a_exact`, `pilot_b_nearonly`, `pilot_c_tiny_netflow`) and all `12` `rf02` suites validated and registered cleanly via `register-dataset`.
- Native C++ sources (`extensions/rapidflow_apx/`), M0 oracle (`scripts/dstar_oracle.py`), and upstream RapidFlow (`baselines/rapidflow/source/`) were not modified.
