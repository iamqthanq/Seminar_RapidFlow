# RapidFlow-APX Graph–JSON Converter Validation Report (R2 Cross-Component Consistency & Hardening)

**Issue:** `#40` | **Branch:** `feature/rf40-data-converter-hardening` | **PR:** `#41` (Draft targeting `QuangThang`)
**Parent Baseline:** `08062cb51351bf2af4e5235cea255015ab7fe2e4` | **Contributor History:** `1d524fc37c67de193eaf44ad58ed13a14d34361d` (preserved intact)
**R2 Remediates Reviewed Commit:** `7d75af1597e554de8677bd141f42a4154cef6071` (`RF40-R1`)

---

## 1. RF40-R2 Findings Remediation (RED -> GREEN Verified)

All 7 review findings (`R1-F01 .. R1-F07`) were first reproduced as failing tests on reviewed commit `7d75af1` (`7/7 FAIL` in `tests/test_rf40_r2_red_green.py`), fixed cleanly across `scripts/converter_codec.py`, `scripts/converter_dataset.py`, `scripts/convert_graph_format.py`, and `scripts/verify_converter_independent.py`, and verified passing alongside 5 additional cross-component matrix tests (`tests/test_rf40_r2_matrix.py`), all 8 R1 RED->GREEN tests (`tests/test_rf40_r1_red_green.py`), 12 hardening tests (`tests/test_converter_hardening.py`), and 11 DSTAR-03 tests (`tests/test_dstar03_workloads.py`):

- **`R1-F01` (HIGH):** `--max-metadata-bytes` is enforced consistently across `DatasetCodec` (`serialize_json_bytes`, `write_exclusive_new_or_verify`), `--extend-codec`, shared `layouts/`, `manifest.json`, and lossless `metadata.json` BEFORE publication; oversized writes abort at `actual_bytes - 1` without leaving partial artifacts.
- **`R1-F02` (HIGH):** `write_dataset_mode()` enforces exact `dataset_id` agreement against existing/supplied codecs; `IdMap.contains_external()` validates full external vertex membership (rejecting equal-cardinality non-member ID sets); `raw_identity_sparse` codecs are rejected in dense `--mode lossless --codec` and `--mode dataset --codec`.
- **`R1-F03` (HIGH):** Typed codec lifecycle distinguishes strict `numeric_preserved=true` (`code == val` for all entries) from append-only mixed extensions (`numeric_preserved=false`, `numeric_prefix_preserved=true`), keeping previously frozen numeric codes intact without breaking downstream readers/extenders.
- **`R1-F04` (HIGH):** `read_rapidflow()` on `registered_native_dataset` now invokes `_verify_registered_dataset_semantics()` to enforce `numeric_preserved`, exact vertex universe & label coverage (`code == val`), query mappings, `manifest.counts`, `manifest.file_bytes`, and `native_profile` consistency. Both `_restore_verified_bundle()` and `verify_converter_independent.py` enforce base-codec coverage of data/stream labels (blocking `query_label_extensions` smuggling).
- **`R1-F05` (HIGH):** `verify_converter_independent.py` (`_verify_exec_cfg_and_case_id`) enforces **bidirectional** key/type/value parity across `("max_work", "continue_on_error", "allow_recovery")` plus `case_id` on both dataset manifests and lossless `metadata.json`.
- **`R1-F06` (HIGH):** `register_existing_graph_dataset()` uses invocation-unique staging (`tempfile.mkdtemp`) + exclusive `.rf40-register.lock` (`O_CREAT | O_EXCL`) + in-lock existence check + symlink refusal. Shared artifact/layout writers perform lock-free read-only SHA-256 verification when an immutable target already exists and synchronized exclusive locking on creation.
- **`R1-F07` (MEDIUM):** Archival dataset layouts are content-addressed under `layouts/<d12>_<s12>_<l16>_layout.json`, cleanly sharing `data.graph`/`streams/<id>.update` across differing source vertex/edge orders without layout filename collisions.

---

## 2. Final Regression Summary (Reported Separately Without Conflation)

| Cohort | Test Methods | Individual Records / Cases | M0 Parity Checked | Expected Negative / Rejections | Result |
| --- | --- | --- | --- | --- | --- |
| `unit_suites_r2_r1_hardening_dstar03_matrix` | `43` | `74` (incl. subtests) | `4` | `45` | **43/43 PASS** (`0` fail, `0` skip) |
| `dstar02_seed1_cases.jsonl` | — | `420` | `21 / 21` | `0` | **420/420 PASS** |
| `dstar02_seed7_cases.jsonl` | — | `420` | `21 / 21` | `0` | **420/420 PASS** |
| `apx_56_streams_672_updates` | — | `56` (`672` updates) | `56 / 56` | `0` | **56/56 PASS** |
| `dstar03_workloads` | — | `65` | `65 / 65` | `0` | **65/65 PASS** |
| `native_pilots_and_rf02` (`register-dataset` + `graph-to-json`) | — | `15` (3 pilots + 12 `rf02`) | — | — | **15/15 PASS** |
| `legacy_v1_bundles_from_1d524fc` | — | `2` (`small`, `10k`) | `1` | `0` | **2/2 PASS (`LOGICAL_HASH_MATCH`)** |
| `actual_netflow_register_dataset` (read-only bounded CLI) | — | `2` (`Ninsertion`, `Ndeletion10` on `Ndata.graph`) | — | — | **2/2 PASS** |

---

## 3. Matched 3×3 Performance Preservation (`1d524fc` vs R2 `lossless_v2`)

| Workload | Meta (`1d524fc` -> R2) | Meta Reduction | Fwd Wall Median (`1d524fc` -> R2) | Fwd RSS Median (`1d524fc` -> R2) | Fwd RSS Reduction | Rev Wall Median (`1d524fc` -> R2) | Rev RSS Reduction |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `bl_100k_dense` (`100k V / 300k E`) | `51.67 MB -> 2.07 MB` | **`-95.99%`** | `12.82s -> 3.79s` (`3.38x`) | `604,276 -> 192,564 KiB` | **`-68.13%`** | `10.10s -> 5.69s` (`1.78x`) | `-32.53%` |
| `bl_10k_dense` (`10k V / 30k E`) | `6.32 MB -> 244 KB` | **`-96.14%`** | `1.69s -> 0.63s` (`2.67x`) | `94,508 -> 46,220 KiB` | **`-51.09%`** | `1.52s -> 0.99s` (`1.53x`) | `-26.30%` |
| `bl_multiquery_jsonl_100x2k` | `1.01 MB -> 2.91 KB` | **`-99.71%`** | `0.62s -> 0.40s` (`1.55x`) | `150,140 -> 28,860 KiB` | **`-80.78%`** | `0.22s -> 0.17s` (`1.26x`) | `-15.24%` |
| `bl_small_witness` (6 V, startup overhead) | `10.5 KB -> 4.7 KB` | `-54.95%` | `0.114s -> 0.130s` (`0.88x`) | `23,044 -> 24,764 KiB` | `-7.46%` | `0.102s -> 0.120s` | `-8.47%` |

---

## 4. Actual NetFlow Registration Validation
- **`NETFLOW_VALIDATION = PASS`** (read-only bounded `register-dataset` against `/home/iamqthanq/Desktop/Seminar_RapidFlow/data/netflow/release_newsp/netflow/data_graph/Ndata.graph`, `87,516,916` B, SHA-256 `bfedd2ca...`, `3,114,895` vertices, `2,849,732` initial edges):
  - `Ninsertion.graph` (`10,000` updates, `peak_data_edges = 2,859,732`): **`30.30s`**, Peak RSS **`1,255,408 KiB`**, `codec.json = 847 B`, `manifest.json = 1.5 KB`, `native_profile_compatible = true`.
  - `Ndeletion10.graph` (`10,000` updates, `peak_data_edges = 2,857,732`): **`30.83s`**, Peak RSS **`1,244,108 KiB`**, `native_profile_compatible = true`.
- Raw NetFlow files remain external and unmodified; no binary or raw `.graph` data was copied into Git.

---

## 5. RF40-R2.1 Targeted Correctness Closure (`RF40-R2-F01`)
- Closed remaining HIGH finding on `8d7f23a` in `_verify_registered_dataset_semantics()` (`scripts/convert_graph_format.py`): registered datasets now enforce exact `key == value` identity across `data_vertex_mapping` (`to_dense(v.id) == v.id == to_external(v.id)`), reject missing/null `query_vertex_mapping` when a query graph is present, and reject permuted `explicit_list` query mappings while preserving `identity`, `raw_identity_sparse`, and valid data-plus-stream registrations without query.
- **RED -> GREEN Verified (`tests/test_rf40_r2_1_red_green.py`):** `3/3` targeted failure modes reproduced on `8d7f23a` (`NC1`, `NC2`, `NC3` FAIL) -> `9/9 PASS` post-fix; full unit suite **`52/52 PASS`**; **`15/15`** pilot & RF-02 readbacks and historical NetFlow manifest/codec/source digests verified intact (`CV-01 .. CV-16` reconciled verbatim against Section 38).
