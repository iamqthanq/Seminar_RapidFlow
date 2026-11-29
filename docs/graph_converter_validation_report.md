# RapidFlow-APX Graph–JSON Converter Validation Report (R1 Remediation)

**Issue:** `#40` | **Branch:** `feature/rf40-data-converter-hardening` | **PR:** `#41` (Draft targeting `QuangThang`)
**Parent Baseline:** `08062cb51351bf2af4e5235cea255015ab7fe2e4` | **Contributor History:** `1d524fc37c67de193eaf44ad58ed13a14d34361d` (preserved intact)
**R1 Remediates Reviewed Commit:** `e0ea7e2abfbbdc7594646775865f46a5d1a35468`

---

## 1. RF40-R1 Findings Remediation (RED -> GREEN Verified)

All 8 review findings (`RF40-F01 .. F08`) were first reproduced as failing tests on reviewed commit `e0ea7e2` (`8/8 FAIL`), fixed cleanly, and verified passing (`31/31 PASS` across `tests/test_rf40_r1_red_green.py`, `tests/test_converter_hardening.py`, and `tests/test_dstar03_workloads.py`):

- **`RF40-F01` (HIGH):** `register-dataset` strictly rejects `--no-preserve-numeric-codes` (by-reference raw files cannot silently remap codes); uses `DatasetCodec.build_raw_identity` with `raw_identity_sparse` for non-contiguous raw datasets (`pilot_c_tiny_netflow`).
- **`RF40-F02` (HIGH):** Stream & raw graph parsers reject negative labels (`-5`), reserved sentinels (`4294967294`, `4294967295`), and `> uint32` overflow across `G`, `Q`, and `S` under `--native-strict` and identity codec registration.
- **`RF40-F03` (HIGH):** `_validate_native_execution_config` enforces exact `harness_runner.cpp:638-694` rules (`max_work` exact int `> 0 <= INT64_MAX`, boolean `continue_on_error`/`allow_recovery`, `uint32` `k`); rejected under `--native-strict`, flagged cleanly in archival JSON, and checked by independent verifier.
- **`RF40-F04` & `RF40-F05` (HIGH):** Unified `_validate_manifest_and_codec_strict` in both converter and `verify_converter_independent.py` rejects missing `file_sha256.codec_json`, unknown `manifest_schema`/`codec_schema`, `dataset_id`/`codec_version` mismatches, duplicate JSON keys in `codec.json`, and query-local value/code collisions BEFORE opening `.graph`/`.update` files.
- **`RF40-F06` (HIGH):** Enforces dynamic `len(edges_state) <= max_edges` in `register-dataset`, positive `--max-*` bounds across ALL 3 CLI subcommands (`json-to-graph`, `graph-to-json`, `register-dataset`), metadata/codec size pre-checks, and `iter_bounded_lines` chunked reading (`64 KiB`). *Honesty note:* admission limits do not substitute for OS `RLIMIT_AS` during stdlib `json.loads()` AST builds.
- **`RF40-F07` (MEDIUM):** Staged `.rf40-managed` markers block silent raw fallback when a managed bundle lacks `metadata.json`/`manifest.json` unless `--allow-incomplete-managed-fallback` is supplied, without breaking plain raw directories.
- **`RF40-F08` (MEDIUM):** Dataset mode externalizes `initial_graph` and `updates` layout into `layouts/<hash>_layout.json`, shrinking per-run `manifest.json` on `bl_100k_dense` from `~4.77 MB` down to **`3,756–3,772 bytes`**, and computes reuse hashes in streaming memory (`0 B` temp disk rewrites). *Deferred note:* passing a monolithic JSON containing `initial_graph` to a subsequent `--mode dataset` call still parses & hashes that JSON to confirm immutability.

---

## 2. Final Regression Summary (Reported Separately Without Conflation)

| Cohort | Test Methods | Individual Records / Cases | M0 Parity Checked | Expected Negative / Rejections | Result |
| --- | --- | --- | --- | --- | --- |
| `unit_suites_r1_hardening_dstar03` | `31` | `66` (incl. subtests) | `4` | `36` (`31 NC + 5 verifier mutations`) | **31/31 PASS** (`0` fail, `0` skip) |
| `dstar02_seed1_cases.jsonl` | — | `420` | `21 / 21` | `0` | **420/420 PASS** |
| `dstar02_seed7_cases.jsonl` | — | `420` | `21 / 21` | `0` | **420/420 PASS** |
| `apx_56_streams_672_updates` | — | `56` (`672` updates) | `56 / 56` | `0` | **56/56 PASS** |
| `dstar03_workloads` | — | `65` | `65 / 65` | `0` | **65/65 PASS** |
| `native_pilots_and_rf02` (`register-dataset` + `graph-to-json`) | — | `15` (3 pilots + 12 `rf02`) | — | — | **15/15 PASS** |
| `legacy_v1_bundles_from_1d524fc` | — | `2` (`small`, `10k`) | `1` | `0` | **2/2 PASS (`LOGICAL_HASH_MATCH`)** |

---

## 3. Matched 3×3 Performance Reconciliation (`1d524fc` vs R1 `lossless_v2`)

Every figure below compares **3 repetitions** of contributor `1d524fc` baseline vs **3 repetitions** of R1 hardened converter on identical host and inputs (`/usr/bin/time -v`, reporting median):

| Workload | Meta (`1d524fc` -> R1) | Meta Reduction | Fwd Wall Median (`1d524fc` -> R1) | Fwd RSS Median (`1d524fc` -> R1) | Fwd RSS Reduction | Rev Wall Median (`1d524fc` -> R1) | Rev RSS Reduction |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `bl_100k_dense` (`100k V / 300k E`) | `51.67 MB -> 2.07 MB` | **`-95.99%`** | `14.11s -> 4.60s` (`3.07x`) | `604,252 -> 194,560 KiB` | **`-67.80%`** | `12.78s -> 6.91s` (`1.85x`) | `-31.89%` |
| `bl_10k_dense` (`10k V / 30k E`) | `6.32 MB -> 244 KB` | **`-96.14%`** | `1.68s -> 0.68s` (`2.48x`) | `94,380 -> 47,888 KiB` | **`-49.26%`** | `1.69s -> 0.99s` (`1.70x`) | `-24.05%` |
| `bl_multiquery_jsonl_100x2k` | `1.01 MB -> 2.91 KB` | **`-99.71%`** | `0.76s -> 0.51s` (`1.49x`) | `150,164 -> 30,052 KiB` | **`-79.99%`** | `0.27s -> 0.22s` (`1.20x`) | `-11.89%` |
| `bl_small_witness` (6 V, startup overhead) | `10.5 KB -> 4.7 KB` | `-54.95%` | `0.115s -> 0.172s` (`0.67x`) | `22,952 -> 28,044 KiB` | `-22.19%` | `0.104s -> 0.147s` | `-22.49%` |

- `NETFLOW_VALIDATION = NOT_RUN_LOCAL_DATA_ABSENT` (`data/netflow/` contains `README.md` only).
- R1 security/validation hardenings preserve the full `~67.8%` Peak RSS reduction and `~96%` metadata reduction at `100k` scale.
