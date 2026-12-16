# RapidFlow-APX native graph input v1

This interface belongs to IF-3 / Issue #42. Build from the repository root with the pinned RapidFlow checkout available at `baselines/rapidflow/source`.

```sh
cmake -S tests/native/rapidflow_apx_engines -B /tmp/rf42-native -DCMAKE_BUILD_TYPE=Release
cmake --build /tmp/rf42-native -j 2
/tmp/rf42-native/rapidflow_apx_native --engine m2 --workload workload.json --output legacy.json
/tmp/rf42-native/rapidflow_apx_native --engine m2 -d data.graph -q query.graph -u stream.update -k 1 --output raw.json
/tmp/rf42-native/rapidflow_apx_native --engine m1 --manifest dataset/runs/run/manifest.json --output managed.json
```

## Input selection

| Input | Requirements |
|---|---|
| Legacy JSON | `--workload` with the existing JSON contract and legacy CLI options |
| Explicit Graph | `-d/--data-graph`, `-q/--query-graph`, `-u/--stream`, `-k/--k` |
| Managed Graph | `--manifest` with `rf40-dataset-manifest-v1` and `rf40-codec-v1` |
| Registered G+S | `--manifest` plus explicit raw `-q` and `-k` when the manifest has no query. The external query gets its own observed digest. |

A complete manifest specifies Q and k. A redundant equal `--k` is accepted and a conflicting value is rejected. A registration without S cannot run matching. Lossless bundle metadata `rf40-meta-v2` and `if2-step2.2-v1` remain supported by the RF40 Python converter for archival restoration. They are outside this native interface.

## Text grammar and identity

A static graph uses `v ID LABEL` and `e U V LABEL`. An edge must follow its endpoint declarations. Isolated vertices are valid. The stream uses `e U V LABEL` for INSERT and `-e U V LABEL` for DELETE. LF, CRLF, a final line without LF, first-line UTF-8 BOM, blanks, spaces/tabs, and whole-line `#` or `c` comments are supported. The native text grammar is the RF40/NewSP form. The upstream header/degree graph format and stream vertex mutation records require a separate adapter.

Raw IDs and labels are signed decimal int64, including sparse/negative IDs and numeric labels. Integers are checked to the end of the token. Invalid records, duplicate vertex IDs or static undirected edges, static self-loops, and undeclared static edge endpoints are rejected. Stream order and endpoint orientation are retained. In raw matching, semantic update failures are reported per step. Managed intake checks the full stream before execution, including deletion labels and peak edge count. Raw `--validate-only` uses the same full-stream validation. A text parsing pass confirms grammar. In raw matching, duplicate static edges can be rejected later at `GRAPH_INIT`. Managed intake and raw `--validate-only` can reject them during pre-execution topology and stream validation. Historical JSON fault annotations apply only to legacy JSON. The raw test harness can inject an explicit test fault for rollback witnesses. Managed runtime consumes the declared edge operations and execution config. In the legacy test harness, an `AFTER_MUTATION` fault followed by an update without a fault field can persist into the second update in performance and diagnostic modes. Correctness mode clears the fault between those steps. This inherited difference concerns test-only fault annotations.

Managed label codes are nonnegative and at most `UINT32_MAX - 2`. Typed external labels decoded from a codec may still be negative integers. Registered text using out-of-profile numeric labels requires the explicit Graph mode. The loader maps encoded text IDs to external IDs before interning them. `identity` and `explicit_list` encode dense ID spaces. Registered `raw_identity_sparse` uses the actual text IDs as external IDs. Registered ID mappings must preserve each individual ID. Label codes go through namespace-specific lookup and then the typed codec. Integer `0` and string `"0"` are distinct. Unicode is kept without normalization. Query extensions may use unused numeric codes below the maximum base code. They cannot shadow codes or typed values, or supply G/S labels.

## Shared execution and order

The adapters provide compact vertex/edge vectors and native update records. The JSON adapter retains its original parse, schema validation timing, ID encounter order, and per-step input validation. Graph paths stream text into native containers and do not call Python. Both inputs use the same authoritative graph builder, query plan, M1/M2 dispatch, transaction flow, tuple sink, and reporting.

Graph defaults to `--ordering-policy input`, using vertex declaration order. `--ordering-policy canonical` orders native vertex intern IDs by ascending external ID. Converted RF40 files generally already use that order. The legacy JSON default follows its original declaration order. For controlled comparisons with Graph, supply a separately prepared JSON input with matching vertex order. Compare full tuple/state semantics on completed runs even when order differs. Exact counter and budget-boundary comparisons use equivalent ordering. Canonicalizing tuples means ordering query coordinates by ascending external query ID. The existing sink decodes the data vertex identities once, and automorphism-distinct ordered mappings remain separate.

## Integrity, limits and reporting

Graph hashes the same bytes it parses through open regular-file handles. Managed mode verifies required SHA-256 values for G/Q/S/codec, schema and namespace constraints, configuration, and declared runtime counts. Paths resolve relative to the manifest unless absolute. Managed JSON rejects duplicate keys at every depth. For manifest-declared components, the runtime compares G/Q/S and codec bytes against their required `file_sha256` entries. If supplied, the top-level `codec_sha256` must agree with `file_sha256.codec_json`. The codec byte digest binds the exact file used to decode IDs and labels. A separately supplied raw query for a G+S registration gets an observed digest, as does the manifest itself. Archival layout files, layout hashes and `codec_logical_sha256` are outside native runtime verification. RF40 Python dataset restoration checks `codec_logical_sha256`, when present, against the decoded codec structure and verifies applicable archival artifacts. SHA-256 checks consistency against the supplied manifest. It does not authenticate the manifest. Raw inputs should stay immutable during a run. Native output/profile paths use exclusive creation on Linux, protecting existing files, symlinks and hardlinks. Use fresh report paths for repeats.

Legacy output keeps `raw_input_sha256`. Native output includes format, ordering and component digests, plus applicable codec/manifest metadata. `--execution-purpose performance` keeps PROFILE_OFF and excludes full graph/codec diagnostics from the timed loop. With an explicit purpose, the existing measurement boundaries report parsing, initialization, streaming and reporting times. Native parsing includes file I/O, hashing, decoding and managed validation. Outer time and RSS come from the launching process.

The harness retains 512 MiB address space, a 1–60 second timeout (default 30), and an effective work limit equal to the minimum of 500000 and supplied workload/CLI requests. Graph admissions additionally bound record counts and bytes. `--max-input-bytes` (512 MiB), `--max-line-bytes` (16 MiB) and `--max-metadata-bytes` (64 MiB) default to their upper admission ceilings. Smaller positive overrides are accepted. Zero or a value above a ceiling returns `CLI_ARG_ERROR`. The metadata bound applies to managed metadata. Load-only validation initializes the authoritative graph and query plan under the same process limits and reports `MATCHING_NOT_RUN`. Raw intake reports no codec validation because it has no codec artifact. An input can pass text/stream validation yet exhaust resources in graph initialization.

| Exit | Meaning |
|---|---|
| 1 | CLI conflict or missing option |
| 2 | Input/schema/structure/integrity rejection |
| 3 | Query/domain rejection |
| 4 | Work-budget exhaustion |
| 5 | Admission, address-space limit or resource exhaustion |
| 6 | Step failure, with the specific prevalidation/transaction category in the report |
| 7 | I/O failure |
| 8, 9 | Uncaught failure or result-delivery failure |

A stream step with a configured resource limit failure or allocation failure terminates execution,
even when recovery is enabled and an earlier recoverable error exists. Remaining stream records are
reported as `UNATTEMPTED`. The root exit and error category continue to describe the first failure,
with the existing result-delivery precedence. When those root fields do not describe the resource
stop, `terminal_resource_failure` records its zero-based `step_index`, `error_category` and `reason`.
The reason is `CONFIGURED_RESOURCE_LIMIT` or `ALLOCATION_FAILURE`. A resource failure reported as
the first root failure retains its existing report shape. Pre-execution guard failures retain their
step identity and empty tuple arrays without a post-execution graph snapshot. Future Bare M2 V2 and E2 measurement consumers must account for `terminal_resource_failure` when an earlier error determines the root category or exit code. The frozen P4b classifier uses the root fields and retains its historical contract.

RF42's Ubuntu verification drivers are `scripts/verify_native_graph_input.py` and `scripts/verify_native_graph_controls.py`. They accept explicit base/candidate binaries and create a new evidence directory with per-attempt raw outputs and commands.
