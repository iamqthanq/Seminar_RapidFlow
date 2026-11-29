# RapidFlow-APX Graph–JSON Converter Design (`RF-40 Hardened Architecture`)

**Status:** Issue #40 Engineering Deliverable (`feature/rf40-data-converter-hardening`)
**Supersedes:** Contributor prototype (`if2-step2.2-v1`, commit `1d524fc37c67de193eaf44ad58ed13a14d34361d`) — preserved cleanly in history.

---

## 1. Problems Diagnosed in the Contributor Baseline (`CV-00` Root Cause Audit)

The original single-file implementation (`scripts/convert_graph_format.py`, 1,224 lines at `1d524fc`) delivered strong foundational schema validation, Stoer-Wagner `lambda(Q)` checking, typed labels, and SHA-256 round-trip integrity. However, independent audit & `100k V / 300k E` stress testing identified four critical structural bottlenecks:

1. **Metadata Explosion (`51.67 MB` for a `14.27 MB` input JSON):**
   - `id_mapping` stored redundant `forward` + `inverse` arrays of `200,000` JSON dicts even when IDs were already contiguous `0..N-1`.
   - `layout.initial_graph.edge_records_in_source_order` emitted `300,000` per-edge dicts (`output_index`, `reversed`, `extra_fields`), pretty-printed with `indent=2`.
2. **Excessive Peak RSS & CPU Re-Parsing (`590.1 MiB` RSS / `11.77s` forward; `564.8 MiB` RSS / `10.44s` reverse):**
   - Retained full `workload.source_text` + parsed AST simultaneously while creating `empty extra={}` dicts on every vertex/edge/update object.
   - Re-parsed all generated output text files back into fresh Python ASTs just to run `validate_workload()` and `native_text_profile()` multiple times.
   - Multi-query `.jsonl` read and parsed every record into RAM even to convert 1 workload (`146.7 MiB` RSS on 100x2k JSONL).
3. **Lack of Cross-Query Dataset Codec Stability:**
   - Encoding coupled `G` labels and `Q` labels into one single-run mapping, causing renumbering when queries or query orders changed.
4. **Absence of Resource Admission & Dataset Separation:**
   - No caps before $O(|V(Q)|^3)$ `edge_connectivity(Q)` or giant AST construction, and no shared physical storage across multi-`(Q, k)` sweeps on the same `(G, S)`.

---

## 2. Hardened Modular Architecture

The refactored converter is cleanly separated into four focused modules:

1. **`scripts/converter_codec.py`**
   - Disjoint 4-namespace management (`data_vertex`, `query_vertex`, `vertex_label`, `edge_label`).
   - `IdMap` with dense `identity` fast path vs compact `explicit_list`.
   - `DatasetCodec` (`rf40-codec-v1`): immutable snapshot serializer with deterministic query-local ephemeral extension (`resolve_query_labels`), explicit append-only version bumps (`extend_append_only`) tracking `numeric_preserved` vs `numeric_prefix_preserved`, full external vertex membership validation (`IdMap.contains_external`), and `max_bytes` / `O_CREAT | O_EXCL` lock guards.
   - Strict decoders for both `rf40-meta-v2` and legacy `if2-step2.2-v1`.
2. **`scripts/converter_io.py`**
   - Pre-admission checks (`ResourceLimits`: `max_input_bytes`, `max_line_bytes`, `max_vertices`, `max_edges`, `max_updates`, `max_query_vertices`, `max_metadata_bytes`, disk headroom).
   - `stream_select_jsonl`: streams JSONL line-by-line computing raw SHA-256 without loading all cases into memory, detecting duplicate `case_id` matches and syntax errors on all lines.
   - `write_lines_hashed`: buffered streaming text writer calculating SHA-256 incrementally without building giant intermediate byte strings.
   - `publish_staged_bundle`: atomic directory publication placing graph/stream files first and the completion marker (`metadata.json` / `manifest.json`) strictly LAST.
3. **`scripts/converter_dataset.py`**
   - Ultra-compact `rf40-meta-v2` layout codecs (identity orders, bitset hex reversal masks, RLE/packed update tokens, sparse extra fields).
   - `--mode dataset` multi-`(Q, k)` manager with verified in-memory SHA-256 reuse checks (`0 B` temp disk rewrites for unchanged `data.graph`/`streams/*.update`), lock-free read-only verification when immutable targets already exist, exclusive `.lock` + invocation-unique staging on creation, and content-addressed `layouts/<d12>_<s12>_<l16>_layout.json` enforcing `--max-metadata-bytes`.
   - `register-dataset` strict by-reference registration (`DatasetCodec.build_raw_identity`, `raw_identity_sparse` support, full `G/Q/S` sentinel/negative checks, dynamic `peak_edges` enforcement, atomic `.rf40-register.lock` staged publication).
4. **`scripts/convert_graph_format.py`**
   - `slots=True` memory-light `Vertex`/`Edge`/`Update`/`Graph`/`Workload` models (`extra=None` when absent).
   - Unified strict schema boundary (`_validate_manifest_and_codec_strict`), registered dataset semantic verification (`_verify_registered_dataset_semantics`), execution config validation (`_validate_native_execution_config` aligned with `harness_runner.cpp`), bounded line reading & resource caps on all 3 CLI subcommands, and incomplete managed bundle guards (`.rf40-managed`).
5. **`scripts/verify_converter_independent.py`**
   - Zero-import-coupling independent semantic verifier validating `manifest_schema`/`codec_schema`, mandatory `codec_json`/`dataset_layout` SHA-256 digests, bidirectional `case_id` and execution config parity (`max_work`, `continue_on_error`, `allow_recovery`), base-codec coverage of data/stream labels, dynamic `G_0 .. G_t`, canonical `Q` order (`ApxQueryPlan::build`), and `DStarDynamicOracle` (M0) parity.
