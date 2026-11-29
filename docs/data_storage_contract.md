# RapidFlow-APX Data Storage Contract (`rf40-codec-v1`, `rf40-meta-v2`, `rf40-dataset-manifest-v1`)

**Status:** Issue #40 Hardened Converter Specification (`feature/rf40-data-converter-hardening`)
**Scope:** On-disk schemas, codec stability rules, atomic publication, backward compatibility, and lossless vs dataset mode separation.
**Authorization Note:** Documents converter storage & native-loader contract only. Does **not** authorize `E2` implementation (`GRAPH_INPUT_BASELINE_ACCEPTED = false`).

---

## 1. Storage Modes Overview

The hardened converter separates **dataset-scale shared experiment storage** from **single-case lossless JSON archival**:

| Aspect | Lossless Mode (`--mode lossless`, default) | Dataset Mode (`--mode dataset`) |
| --- | --- | --- |
| Primary goal | Exact schema + extra-field JSON round-trip archival | Large-graph / multi-`(Q, k)` reuse with minimal disk & RAM |
| Metadata format | `rf40-meta-v2` (`metadata.json`) | `rf40-codec-v1` (`codec.json`) + `rf40-dataset-manifest-v1` (`manifest.json`) |
| `data.graph` & `stream.update` | Per-bundle copy under unique case directory | **Shared immutable single copy** per dataset/stream (`streams/<id>.update`) |
| Cross-query stability | Per-case standalone | Frozen `codec.json` fixes `G` IDs & `G/S` label codes across all `(Q, k)` |
| Metadata size on `100k V / 300k E` | Compact (`~1–2 MB`, >96% smaller than `v1`) | Constant `O(|Q| + |L|)` per run manifest |
| Round-trip support | Full (`DSTAR-02`, `DSTAR-03`, `APX`) | Full when converted from JSON; APX text export when registered directly |

---

## 2. Directory Layouts

### 2.1 Lossless Bundle Layout (`<output-dir>/<slug>_<hash10>/`)
```text
dstar03_witness_01_diamond_k1_2f6ba95e66/
  data.graph      # Dense uint32 vertex IDs 0..N-1 & typed-label integer codes
  query.graph     # Dense canonical vertex IDs sorted by ascending external ID
  stream.update   # Sequence of 'e u v label' (INSERT) and '-e u v label' (DELETE)
  metadata.json   # rf40-meta-v2 (or legacy if2-step2.2-v1); ALWAYS published LAST
```

### 2.2 Dataset Mode Layout (`<dataset-dir>/`)
```text
<dataset_dir>/
  codec.json                  # Immutable rf40-codec-v1 baseline snapshot
  codec_v2.json               # Optional explicit append-only snapshot (--extend-codec)
  data.graph                  # Shared immutable initial data graph G0
  streams/
    <stream_id>.update        # Shared immutable dynamic update stream S
  layouts/
    <d12>_<s12>_<l16>_layout.json   # Shared archival layout indexed by (data, stream, layout) SHA-256 prefixes (RF40-F08 / R1-F07)
  queries/
    <query_id>/
      query.graph             # Independent canonical query file for Q
  runs/
    <query_id>_k<k>_<stream_id>_<hash8>/
      .rf40-managed           # Managed bundle marker published prior to manifest
      manifest.json           # Lightweight O(|Q|) rf40-dataset-manifest-v1; published LAST
```

### 2.3 Registered Native Dataset (`register-dataset`)
For native `.graph`/`.update` datasets (e.g. `data/pilots/`, future NetFlow datasets) registered directly by-reference without JSON round-trip (`--no-preserve-numeric-codes` is rejected because unmodified text is referenced directly):
```text
<output_dir>/
  codec.json                  # rf40-codec-v1 (numeric_preserved=true, identity or raw_identity_sparse)
  .rf40-managed               # Managed dataset marker published prior to manifest
  manifest.json               # storage_mode="registered_native_dataset", mandatory SHA-256 & counts
```

---

## 3. Typed Namespace & ID Mapping Contracts

1. **Four Disjoint Namespaces:**
   - `data_vertex` (`G` vertex external IDs $\leftrightarrow$ dense `0..|V(G)|-1`)
   - `query_vertex` (`Q` vertex external IDs $\leftrightarrow$ dense `0..|V(Q)|-1` in **ascending external ID order**)
   - `vertex_label` (`("int", v)` / `("str", s)` $\leftrightarrow$ nonnegative uint32 code)
   - `edge_label` (`("int", v)` / `("str", s)` $\leftrightarrow$ nonnegative uint32 code)
2. **Strict Type Separation:** integer `0` (`["int", 0]`) and string `"0"` (`["str", "0"]`) receive distinct codes. Booleans, floats, `null`, lists, objects, and unpaired UTF-16 surrogates are strictly rejected. Strings undergo **zero** implicit Unicode NFC/NFKC normalization or whitespace stripping.
3. **Compact `IdMap` Representation:**
   - Dense `0..N-1` input IDs encode as `{"kind": "identity", "count": N}` (**32 bytes** regardless of `N`).
   - Remapped sparse/non-contiguous/negative JSON inputs emitted as dense `0..N-1` text encode as `{"kind": "explicit_list", "external_ids": [...]}` where dense index `d` maps to `external_ids[d]`.
   - Unremapped by-reference sparse native text files (`pilot_c`) encode as `{"kind": "raw_identity_sparse", "vertex_ids": [...]}` where text vertex ID `==` external ID.
4. **Compact Label Table Representation:**
   - `{"kind": "compact_table", "entries": [[code, "int"|"str", value], ...]}`.

---

## 4. Dataset Codec Stability & Extension Rules (`rf40-codec-v1`)

1. **Immutable Snapshot Principle:** Once `codec.json` is written (guarded by `O_CREAT | O_EXCL` `.lock` file + atomic `tempfile` + `fsync` + `rename`), it is **never overwritten or renumbered** by new queries or differing registration order.
2. **Order-Independent Query Additions:** Registering queries `[Diamond, K4, K3,3]` vs `[K3,3, K4, Diamond]` against the same `(G, S)` produces bitwise-identical `codec.json`, `data.graph`, `streams/<id>.update`, and per-query `queries/<qid>/query.graph`.
3. **Query-Local Ephemeral Extensions (Default):** When a query `Q` introduces vertex or edge labels absent from `codec.json`, `resolve_query_labels()` assigns deterministic sequential codes starting at `max(base_codes) + 1` and records ONLY the delta in that run's `manifest.json` under `query_label_extensions`. Data/stream labels must ALWAYS resolve against the base `codec.json` (`--extend-codec` if new data/stream labels appear; reader & verifier reject smuggling data/stream labels into `query_label_extensions`).
4. **Explicit Append-Only Codec Version Bump & `numeric_prefix_preserved` (`--extend-codec`):** Creates `codec_v<N+1>.json` containing `codec_version: N+1`, `parent_codec_sha256`, every existing code verbatim, and new labels appended deterministically at the tail. When extending a `numeric_preserved=true` codec with non-integer labels or non-identity integer codes, `numeric_preserved` flips cleanly to `false` while `numeric_prefix_preserved` becomes `true`, preserving every earlier code intact without breaking strict identity invariants.
5. **Dataset Identity & Vertex Universe Invariants:** A single `dataset_dir` binds strictly to its frozen `dataset_id` (mismatching `--dataset-id` is rejected on write). Codec lookup validates exact vertex universe membership (`contains_external`) and rejects `raw_identity_sparse` codecs when encoding dense lossless/dataset text graphs.
6. **Registered Native Dataset Semantic Contract:** `read_rapidflow` verifies on `registered_native_dataset` manifests that `numeric_preserved=true` and `preserve_numeric_codes=true`, `codec.data_vertex_mapping` matches `data.graph` vertices, all data/stream/query label codes exist and satisfy `code == val`, `counts` (`data_vertices`, `data_initial_edges`, `stream_updates`, `peak_data_edges`, `query_vertices`, `lambda_q`) and `file_bytes` match disk files, and `native_profile` agrees with text validation.

---

## 5. Compact `rf40-meta-v2` Lossless Layout

To avoid `O(V + E)` JSON AST bloat:
- `vertex_order`: `"identity"` when input order matches dense `0..N-1`, else list of dense IDs.
- `edge_order`: `"identity"` when input edge index `i` matches canonical sorted output index `i`, else permutation list `[output_index]`.
- `edge_reversed`: `{"kind": "none", "count": M}` or `{"kind": "bitset_hex", "count": M, "bits": "..."}` recording `ids[u] > ids[v]` in 1 bit per edge (~37.5 KB for 300k edges).
- `updates`: `{"count": T, "op_runs": [[token, count], ...]}` (or `op_table` + `op_packed` digit string for highly alternating tokens) plus sparse `extra_fields` list `[[index, dict], ...]`.
- `metadata.json` is serialized compactly (`separators=(",", ":")`, `sort_keys=True`, UTF-8).

---

## 6. Crash-Safe Publication & Integrity Contract

1. Writers refuse to overwrite existing bundle directories, files, or symlinks (`O_EXCL` / `os.path.lexists`).
2. Multi-file outputs are staged in `.rf40-stage-*` on the target filesystem, written with buffered `os.fsync`, moved into an exclusively created destination directory, with the **completion marker (`metadata.json` or `manifest.json`) moved LAST**.
3. On any error, cleanup removes **only** directories owned/created by the failing invocation via boundary-checked `remove_owned_directory`.
4. All unkeyed SHA-256 digests establish corruption/consistency detection only and do not authenticate adversarial metadata rewrites.

---

## 7. Legacy Backward Compatibility Policy (`if2-step2.2-v1`)

`graph-to-json` retains full strict decoding support for legacy `if2-step2.2-v1` bundles created before `rf40-meta-v2`:
- Verified `if2-step2.2-v1` bundles restore with `LOGICAL_HASH_MATCH`.
- Legacy bundles lacking `selected_object_logical_sha256` require `--allow-unverified-source` and report `UNVERIFIED_SOURCE_HASH_MISSING`.
- Tampered, asymmetric (`forward != inverse`), gapped, or `--k`-mismatched legacy bundles are unconditionally rejected.
