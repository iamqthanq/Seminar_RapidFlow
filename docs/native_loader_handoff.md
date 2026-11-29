# Native Loader Handoff Specification (`RF-40 -> Future Native Loader`)

**Status:** Design & Data Contract Only (`E2_IMPLEMENTATION_AUTHORIZED = false`, `GRAPH_INPUT_BASELINE_ACCEPTED = false`)
**Scope:** Exact technical specification for any future native C++ `.graph`/`.update`/`codec.json`/`manifest.json` loader integrating with RapidFlow-APX. Does **not** touch `extensions/rapidflow_apx/`.

---

## 1. Twenty-Four Point Native Loader Contract

1. **Accepted Input Modes:**
   - **Dataset Mode (`manifest.json` `rf40-dataset-manifest-v1` + `codec.json` `rf40-codec-v1`):** Recommended for large datasets and multi-`(Q, k)` evaluation. Paths `data_graph_path`, `query_graph_path`, `stream_path`, `codec_path` resolve relative to the run directory.
   - **Lossless Bundle Mode (`metadata.json` `rf40-meta-v2` or legacy `if2-step2.2-v1`):** Single self-contained directory containing `data.graph`, `query.graph`, `stream.update`, `metadata.json`.
   - **Raw Native Pair + `--k`:** Direct `.graph` + `.update` verified via `register-dataset` (`preserve_numeric_codes=true`).

2. **`.graph` Text Grammar (`data.graph`, `query.graph`):**
   - ASCII / UTF-8 without BOM required by converter output (`\n` terminated lines; `utf-8-sig` tolerated when reading raw native files).
   - Blank lines and comment lines (`# ...`, `c`, `c ...`) are skipped safely during parsing.
   - **Vertex record:** `v <dense_vid> <label_code>` (`dense_vid`, `label_code` are decimal integers in signed `int64` / encoded `uint32`).
   - **Edge record:** `e <u_id> <v_id> <label_code>`.

3. **`.update` Text Grammar (`stream.update`):**
   - Exact sequential dynamic stream order (`t = 1..T`).
   - **Insert record:** `e <u_id> <v_id> <label_code>`
   - **Delete record:** `-e <u_id> <v_id> <label_code>`

4. **Vertex ID Universe & Reserved Sentinels:**
   - Encoded text `G` and `Q` vertex IDs are **dense contiguous `uint32`**: `0 .. N - 1`.
   - Reserved APX sentinel guard: `MAX_NATIVE_COUNT = UINT32_MAX - 2` (`4294967293`). Both `UINT32_MAX` (`INVALID_VERTEX`) and `UINT32_MAX - 1` are strictly forbidden as vertex IDs or label codes.
   - Maximum undirected edges guard: `MAX_NATIVE_EDGES = UINT32_MAX // 2` (`2147483647`), ensuring symmetric CSR neighbor buffer length `2 * E <= UINT32_MAX`.

5. **Static vs Stream Edge Endpoint Ordering:**
   - Static `.graph` files (`data.graph`, `query.graph`) ALWAYS canonicalize undirected endpoints to `u < v` and sort edges lexicographically by `(u, v)`.
   - `stream.update` preserves source endpoint ordering (`u`, `v`) while representing the same undirected edge `{min(u, v), max(u, v)}` (native loader must insert symmetric undirected adjacency `{u <-> v}`).

6. **Query Vertex Ordering & `ApxQueryPlan::build` Alignment (`CV-06`):**
   - `query.graph` dense vertex IDs `0..|V(Q)|-1` are ALWAYS ordered by **strictly ascending external query vertex ID**.
   - Query edges are sorted ascending by `(u_dense, v_dense)` with `u_dense < v_dense`.
   - This directly matches `TypedCodec::get_query_canonical_order` and `ApxQueryPlan::build` (`vertex_rank[lo], vertex_rank[hi]`) in `extensions/rapidflow_apx/src/`. The native loader can assign query vertex positions directly from dense IDs `0..|V(Q)|-1` **without** hidden re-indexing surprises.

7. **Graph Connectivity & Threshold `k` Semantics:**
   - Query graph must have `|V(Q)| >= 2` and be edge-connected (`lambda(Q) >= 1` via exact Stoer-Wagner global min-cut).
   - Defect threshold `k` satisfies `0 <= k < lambda(Q)`. Native loader obtains `k` from `manifest.json["k"]` or `metadata.json["k"]` (never inferred blindly from `.graph`).

8. **Four Disjoint Encoding Namespaces:**
   - `data_vertex`, `query_vertex`, `vertex_label`, `edge_label` are isolated. Identical values across vertex labels vs edge labels (e.g. `v 0 0` vs `e 0 1 0`) NEVER collide or share a counter.

9. **Typed Label Policy & Unicode Preservation:**
   - Distinct JSON types `int` (`0`) vs `str` (`"0"`) remain strictly distinct codes (`("int", 0)` vs `("str", "0")`).
   - Strings undergo NO Unicode NFC/NFKC normalization and NO whitespace trimming. All text files emitted by converter contain purely numeric integer codes, shifting UTF-8 string storage exclusively into JSON metadata/codec tables.

10. **Immutable Dataset Codec Structure (`rf40-codec-v1`):**
    - Stores `dataset_id`, `codec_version`, `numeric_preserved`, optional `numeric_prefix_preserved`, `data_vertex_mapping`, `vertex_label_mapping`, `edge_label_mapping`, and optional `parent_codec_sha256`.
    - `data_vertex_mapping` uses `{"kind": "identity", "count": N}` for dense `0..N-1` datasets, `{"kind": "explicit_list", "external_ids": [...]}` for sparse JSON remapped to dense text, or `{"kind": "raw_identity_sparse", "vertex_ids": [...]}` strictly for unremapped sparse native registrations (rejected in dense conversion modes).

11. **Cross-Query Stability & Query-Local Extensions:**
    - `codec.json` and shared `data.graph` / `streams/<id>.update` remain **byte-identical** regardless of query order or addition of new `(Q, k)` workloads.
    - Query-only unseen labels are mapped inside `manifest.json["query_label_extensions"]` starting above `max(base_codes)` so the native loader merges `codec.json` + `query_label_extensions` per run without touching dataset label arrays on shared `G/S`. Data and stream labels must strictly resolve inside base `codec.json`.

12. **Explicit Append-Only Codec Extension (`--extend-codec`):**
    - If a new data/stream/global label set must be persisted, `codec_v<N+1>.json` appends new entries at the tail and records `parent_codec_sha256`, preserving all earlier codes verbatim.
    - When extending a `numeric_preserved=true` codec with non-integer or non-identity entries, `numeric_preserved` flips to `false` and `numeric_prefix_preserved` is set to `true` so earlier numeric codes stay valid without reader rejection.

13. **`rf40-dataset-manifest-v1` Ingestion & Schema Gate:**
    - Native loader MUST validate BEFORE opening `.graph`/`.update` paths: `manifest_schema == "rf40-dataset-manifest-v1"`, `codec_schema == "rf40-codec-v1"`, `dataset_id` and `codec_version >= 1` match between manifest & codec, strict duplicate-key JSON rejection on both, and **mandatory** presence of `file_sha256.codec_json` + `data_graph` + `query_graph` + `stream_update`. Runtime manifests store lightweight `O(|Q|)` fields (`layout.initial_graph`/`updates` are externalized to content-addressed `layouts/<d12>_<s12>_<l16>_layout.json`).

14. **`rf40-meta-v2` & Legacy `if2-step2.2-v1` Support:**
    - Tools decoding results back into external IDs/labels support `rf40-meta-v2`, legacy `if2-step2.2-v1`, and `rf40-dataset-manifest-v1`. Native C++ engines still do **not** ingest `.graph` directly in Issue #40 scope (`E2_IMPLEMENTATION_AUTHORIZED = false`).

15. **Reverse Tuple Output Decoding Rule:**
    - Native M0/M2 engine emits dense vertex tuples `(g_d0, g_d1, ..., g_d(|Q|-1))` indexed by dense `Q` vertex ID `0..|V(Q)|-1`.
    - Result post-processors map each position `q_d` back via `query_vertex_mapping` if query vertices need external order, and each `g_di` back via `data_vertex_mapping` (`to_external(g_di)`) to recover exact external DSTAR/APX tuples!

16. **SHA-256 Integrity Verification Protocol:**
    - Before trusting a run directory, the loader/runner MUST verify:
      - `sha256(data.graph) == file_sha256.data_graph`
      - `sha256(query.graph) == file_sha256.query_graph`
      - `sha256(stream.update) == file_sha256.stream_update`
      - `sha256(codec.json) == file_sha256.codec_json`
    - Note: unkeyed digests detect accidental corruption/truncation/stale file mismatches, not adversarial key-authenticated forgery.

17. **Crash-Safe Publication Barrier & Managed Marker Detection:**
    - Any directory containing `.rf40-managed`, `codec.json`, `runs/`, or `.rf40-stage-*` WITHOUT a completion marker (`manifest.json` / `metadata.json`) MUST be rejected as an incomplete managed bundle (never silently converted as raw text).

18. **Loader Structural, Stream & Execution Config Error Handling:**
    - Readers MUST reject:
      - Non-contiguous dense IDs when dense mode is expected (`explicit_list`/`identity`), or use `raw_identity_sparse` strictly for unremapped archival `.graph` references (`--native-strict` rejects sparse vertex IDs).
      - Self-loops (`u == v`), duplicate undirected edges in initial graph, undeclared endpoints, duplicate edge insertions, invalid deletions/label mismatches.
      - Any negative label (`< 0`), reserved sentinel (`UINT32_MAX - 1`, `UINT32_MAX`), or `> uint32` value across `G`, `Q`, and `S` (including stream-only edge labels).
      - Execution configs incompatible with `harness_runner.cpp`: non-int / `<= 0` / `> INT64_MAX` `max_work`, non-boolean `continue_on_error`/`allow_recovery`, out-of-range `k`.

19. **Bounded Resource & Capacity Guardrails:**
    - All CLI modes (`json-to-graph`, `graph-to-json`, `register-dataset`) validate positive limits (`max_input_bytes`, `max_line_bytes` via chunked bounded reader, `max_vertices`, `max_edges` including dynamic peak, `max_updates`, `max_query_vertices` prior to Stoer-Wagner, `max_metadata_bytes` prior to reading metadata/codec JSONs). Note: Python admission checks do not replace OS `RLIMIT_AS` caps during single stdlib `json.loads()` AST builds.

20. **Numeric-Preserving By-Reference Registration & Semantic Validation (`register-dataset`):**
    - Clean native `.graph`/`.update` files skip JSON conversion via `register-dataset`. Because files are referenced unchanged, `--no-preserve-numeric-codes` is rejected and concurrent registrations synchronize via `.rf40-register.lock` (`O_CREAT | O_EXCL`).
    - Readers MUST validate on `registered_native_dataset`: `numeric_preserved=true`, `preserve_numeric_codes=true`, exact vertex universe & label coverage (`code == val`), exact `counts` (`data_vertices`, `data_initial_edges`, `stream_updates`, `peak_data_edges`, `query_vertices`, `lambda_q`), `file_bytes`, and `native_profile`.

21. **Strict vs Archival Mode Boundary (`--native-strict`):**
    - Archival JSON (`int > int64`, sparse/negative external IDs, string labels, invalid `max_work` extras) is preserved cleanly in lossless/dataset modes while reporting exact flags (`execution_config_valid`, `external_integers_fit_int64`).
    - `--native-strict` rejects external integers exceeding signed `int64`, invalid execution configs, non-`uint32` codes, sentinels, and non-dense raw vertex profiles.

22. **`json_mini.h` vs Converter UTF-8 Escape Fact (`08062cb`):**
    - Verified in `extensions/rapidflow_apx/include/rapidflow_apx/json_mini.h:214-243,310`: current APX `json_mini.h` decodes JSON `\uXXXX` and surrogate pairs to UTF-8. Converter emits pure ASCII numeric codes in `.graph`/`.update` while retaining typed UTF-8 strings cleanly inside metadata/codec JSON.

23. **Memory & CSR Sizing Implications:**
    - Native CSR pre-allocation / peak sizing should read `counts.peak_data_edges` / `validation.peak_data_edges` from `manifest.json`/`metadata.json` so dynamic edge insertions never trigger naive reallocation surprises.

24. **Strict Decoupling & Raw NetFlow Validation Provenance:**
    - Converter + handoff remain storage-agnostic (never assume hard-coded local paths). Bounded `register-dataset` has been validated read-only against actual NetFlow `Ndata.graph` (`3,114,895` V, `2,849,732` E) + `Ninsertion.graph` / `Ndeletion10.graph`, producing an `847 B` `identity` `codec.json` and `1.5 KB` `manifest.json` without duplicating raw files into Git.

---

## 2. Worked Small Example Bundle (Verified Live Against `convert_graph_format.py` & `dstar_oracle.py`)

This compact dataset example exercises sparse negative/positive vertex IDs, mixed typed & Unicode labels (`0`, `"0"`, `-7`, `"mạch"`), unordered query IDs `[42, 7, 19, 10]`, dynamic `INSERT`/`DELETE`, and exact `M0` tuple equivalence at `k = 1 < lambda(Q) = 2`.

### Source Workload Input
- `k = 1`
- `Q`: vertices `[{42,"0"}, {7,0}, {19,"mạch"}, {10,-7}]`; edges `[(42,7,0), (7,19,"0"), (19,10,0), (10,42,"0"), (42,19,0)]`
- `G0`: vertices `[{900,"0"}, {-5,0}, {42,"mạch"}, {100,-7}, {200,0}]`; edges `[(900,-5,0), (-5,42,"0"), (100,900,"0"), (200,-5,0)]`
- `stream`: Step 0 `+ (900, 42, label=0)`, Step 1 `- (900, 42, label=0)`

### Generated `codec.json` (`sha256: 41604a221064f3cf3e4b170bd61c66aea003a6e2be08881aa1374533749affd5`)
```json
{
  "codec_schema": "rf40-codec-v1",
  "codec_version": 1,
  "data_vertex_mapping": {
    "external_ids": [-5, 42, 100, 200, 900],
    "kind": "explicit_list"
  },
  "dataset_id": "handoff_ex",
  "edge_label_mapping": {
    "entries": [[0, "int", 0], [1, "str", "0"]],
    "kind": "compact_table"
  },
  "numeric_preserved": false,
  "vertex_label_mapping": {
    "entries": [[0, "int", -7], [1, "int", 0], [2, "str", "0"], [3, "str", "mạch"]],
    "kind": "compact_table"
  }
}
```

### Generated `data.graph` (`sha256: 6b933ce447e86b27f35c809ddb264dcd3c3ed492a04b3dd17e0a85f9ee1319d0`)
```text
v 0 1
v 1 3
v 2 0
v 3 1
v 4 2
e 0 1 1
e 0 3 0
e 0 4 0
e 2 4 1
```

### Generated `queries/q_diamond/query.graph` (`sha256: ff213cefb9ae0131381b0cb0026b20a2816abb5e5480ea0865a82c7c62c9a27c`)
Notice query dense vertices `0..3` follow strictly ascending external order `[7, 10, 19, 42]`, and all edge lines are sorted `u < v`:
```text
v 0 1
v 1 0
v 2 3
v 3 2
e 0 2 1
e 0 3 0
e 1 2 0
e 1 3 1
e 2 3 0
```

### Generated `streams/s1.update` (`sha256: 49492e7152b83b7e6dfcc88792ca1d398b757fb1c6a5502f6e31ea989f555c69`)
```text
e 4 1 0
-e 4 1 0
```

### Verified `M0` Exact Dynamic Output (`scripts/dstar_oracle.py`, `k = 1`)
- **Step 0** (`e 4 1 0` $\leftrightarrow$ `+ (900, 42, 0)`):
  - Dense `G` vertices `(0, 2, 1, 4)` enter subgraph embedding `{q0(7)->-5, q1(10)->100, q2(19)->42, q3(42)->900}` (missing edge `(10, 19) -> (100, 42)`, defect = `1 <= k=1`).
  - `entered = [(-5, 100, 42, 900)]`, `exited = []`.
- **Step 1** (`-e 4 1 0` $\leftrightarrow$ `- (900, 42, 0)`):
  - `entered = []`, `exited = [(-5, 100, 42, 900)]`.
