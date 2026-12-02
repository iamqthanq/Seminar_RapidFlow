# RF54-R1 IF-4 provenance and admission

IF-3 event encoding, fixed SipHash keys, digest version and event coordinates retain the [IF-3 contract](IF3_CONTRACT.md). Case identity belongs to the execution evidence. Equal digests are probabilistic comparisons. Full ordered occurrence comparisons against M0 remain the exact correctness test.

## Trust in three layers

| Layer | Verification |
|---|---|
| Semantic case | One externally pinned registration names the dataset, original query, k, identity namespace, canonical graph, coordinate order and ordered stream. The native executor recomputes the semantic hashes from the decoded workload. |
| Execution | One separately pinned inventory contains the supervisor records for a specific case and attempt. Each receipt binds a plan slot, repetition, run ID, registered source identity and executable, exact invocation, effective mode, input artifacts, digest version and output. |
| Qualification | Schema compatibility, completeness, provenance, digest parity and parity with the pinned M0 reference are separate results. Provenance qualification in this implementation is fixture-only. |

The registration and execution inventory SHA-256 values come from the reviewer or trusted supervisor over a separate trusted channel. The checker compares file bytes to those values. An author can always construct a new registration and claim a matching hash. That claim conveys no approval. The fixture driver constructs its own pins so that the protocol can be replayed in an isolated test. A real approval path needs separately governed pins and is currently blocked.

The supervisor stages copies in a fresh private attempt directory, verifies each copy, launches the copied executable directly, and rehashes the staged inventory after exit. The qualification tool rereads the staged copies and checks the captured command and native observation. Managed manifests and their dependency files are registered at the relative paths used by the native loader. Paths in artifact records remain within the fixture root. This handles accidental substitutions and observable mutations before, during or after a run. It assumes a trusted supervisor and exclusive access to its fixture files. It does not provide cryptographic attestation, pin dynamic dependencies, or stop same-user/root races that restore bytes between checks. Source commit/tree are trusted build metadata, bound to an independently checked binary SHA-256. An executable hash cannot establish the build provenance by itself.

## Schemas

Every envelope has an exact key set. Duplicate JSON keys, non-standard numeric values, incorrect versions, missing fields and mismatched identifiers fail verification. Hashes are 64 lowercase hexadecimal digits of exact file bytes unless the table specifies a semantic hash. Result JSONL continues to use unmodified `if4-v2`.

| Schema or object | Required fields |
|---|---|
| `if4-registration-v1` | `schema scope binding canonical plan_sha256 checker_sha256 ledger_sha256 transports engines reference digest_version resource_policy` |
| Artifact | `path sha256`. Paths are relative to the fixture root. |
| Transport | `inputs files`. The input keys are `workload` for JSON, `data query stream` for raw, and `manifest` for managed. The file map binds each path to its exact SHA-256. |
| Engine registration | `artifact kind mode source_commit source_tree`. E2 is `native` and `m2/dm-b/none/legacy`. E1 is `fixture-generator`, `fixture-m0`, with both source markers `fixture-only`. |
| `if4-case-binding-v1` | `schema case_id dataset query k namespace updates graph_sha256 query_sha256 coordinates_sha256 stream_sha256`. The registered case names dataset, query and threshold. |
| `if4-m0-reference-v1` | `schema binding_sha256 steps`. Steps are in order and contain `n_entered n_exited digest` generated from exact M0 occurrences with the separate IF-3 reference. |
| `if4-execution-inventory-v1` | `schema registration_sha256 case_id attempt records`. The map keys are the ten expected plan slots and the values are receipt artifacts. |
| `if4-execution-v1` | `schema slot attempt repetition engine run_id exit transport stage source_commit source_tree binary_sha256 binding_sha256 invocation observation result`. |
| Invocation | `command exit elapsed_ns slot run_id attempt resource_policy transport`. Elapsed time describes the fixture supervisor invocation and is not an IF-4 step timer. |
| Observation | Every binding field, plus `binding_sha256 digest_version engine effective_mode resource_policy run_id`. The native runner emits this only after all steps complete and the report closes successfully. |

`scope` is `fixture-diagnostic`, namespace begins with `fixture:`, digest version is `if3-siphash24-le-v1` and policy is `native-full-uncapped`. The ten slots cover five repetitions per engine. Qualifier admission checks zero exit, uniqueness of runs and staging directories, complete PASS summaries, exact update order, observed configuration and matching uncapped limits. A changed digest can produce a complete pair with exit 2 and a negative parity verdict.

## Ledger reconciliation (RF54-R1.1)

`provenance_verified` covers the selected complete fixture attempt, including
ledger fields that can be reconciled with pinned artifacts. The same two
pins authorize the source records for the checks below.

| Ledger fields | Authority and rule |
|---|---|
| `case_id, dataset, query_type, k, data_group` | Compare with the registered binding. As in IF-5, the four derived fields may be omitted. Their canonical values come from the registered case and the original group prefixes `er_` → `ER`, `erp_` → `ER_cay`, `ps_` → `PS`. A supplied value must match exactly and cannot be null. IF-5 run cases use `diamond`, `k4` or `k33`. |
| `slot_key, engine, repetition, experiment_id, order_position, kaggle_account` | Match the pinned run plan. For odd repetitions E1 precedes E2 within the pair. For even repetitions E2 precedes E1. The ledger position equals the plan's `position_in_case`, validated against repetition and `order_in_pair`. A nonempty planned account binds the ledger account. An unassigned plan account permits any nonempty ledger account. These checks verify declarations. Actual launch order and login identity require other evidence. |
| `status, steps_total, steps_done, t_load_ns, t_init_ns, t_stream_ns, peak_rss_bytes, n_processes, steps_with_entered, steps_with_exited, limits` | Required on a complete provenance-qualified run. The values match the pinned IF-4 summary after the original checker validates it. Integers reject booleans, floats, nulls and negatives. Limit keys are individually checked against the summary and the uncapped diagnostic policy. |
| `peak_rss_max_process_bytes, failure_category` | Copy the process peak if the summary supplies it and the failure category if the summary has a nonempty `error`. Without a source value the ledger can omit the field or use null. A supplied process peak is a nonnegative integer. |
| `run_id, attempt, source_commit, binary_sha256, exit_code, result_file, result_sha256` | Continue to match the execution inventory and its artifacts. |
| `session_id, timestamp, note, outer_wall_ns, steps_count, workload_sha256` | Apply the relevant IF-5 run-schema rules for selected runs. Session ID must match the receipt-bound run ID prefix. A timestamp is checked for UTC lexical form and a retry requires a note. The values of timestamps, notes, optional legacy counters, workload annotation hashes and other annotations such as `cpu_model` are outside the attested claims. In particular, `outer_wall_ns` has no reconciliation to `t_stream_ns` or to the supervisor's elapsed time. Transport identity still comes from staged artifacts. |

The qualifier uses the relevant rules from the original IF-5
`RUN_REQUIRED`, `PASS_REQUIRED`, `INT_OPTIONAL`, `SUMMARY_COPY` and
`append-from-if4`. The companion fixture runs the original IF-5 tool;
its digest verdict is independent of metadata reconciliation.
Rows must be JSON objects with a known record tag and no duplicate keys.
Qualification validates the selected run rows. Verdict rows add no evidence
to the result.

Given a fresh directory from `verify_if4_provenance.py`, run
`python3 -B scripts/verify_if4_ledger_reconciliation.py --fixture <fixture-dir>
--evidence <new-evidence-dir> --mutations <new-mutation-dir>` for field-level
checks and matched Python mutation controls. The checks edit only ledger
copies and retain both pins and all pinned results.

## Semantic bytes

Each numeric count is unsigned little-endian 64-bit. IDs and integer labels are signed 64-bit encoded as their two's-complement little-endian bytes. A typed label is ASCII `i` followed by one integer, or `s` followed by the byte length and exact UTF-8. No Unicode normalization is applied.

- `IF4G1` is followed by vertex count, `(id,label)` records sorted by signed external ID, edge count, and `(u,v,label)` records with the endpoints signed-ID normalized and sorted by that pair. The initial graph and original query are hashed separately.
- `IF4C1` is followed by arity and ordered original query external IDs. Current E2 canonical coordinates are in ascending signed external ID order.
- `IF4U1` is followed by the update count and the ordered records `(op,u,v,label)`. Each op is one ASCII byte, `+` or `-`. Endpoints preserve their input orientation.

JSON, raw and managed byte hashes may differ. They can be registered together only when the decoded semantic hashes match. Input raw IDs, converted dense IDs and external IDs cross the native codec before admission. This law does not define a production IF-2 namespace. The K4 and Diamond name checks use the simple four-vertex degree vectors `[3,3,3,3]` and `[2,2,3,3]`. In a simple graph those uniquely mean a complete K4 and a K4 missing one edge, respectively. The exact query-semantic hash closes collisions between other graphs with the same size or degree sequence. Bare unbound diagnostics accept these recognized topology names. Other fixture query names need registration. Production query inventory is external to this contract.

## Timing and resources

Copying, hashing files and pin validation in Python are preflight. Native loading remains input time. The native graph hash is built during graph initialization and other semantic checks occur once in initialization, before the first update. Per-leaf expansion, tuple validation and digest accumulation remain in step processing. Receipt serialization, result delivery and checker/ledger are outside step timing. A failed step retains the existing commit and rollback rules.

| Capability | Current evidence | Official enforcement |
|---|---|---|
| RF44 address space | `RLIMIT_AS` limits virtual address space for an individual process. A process RSS high-water mark is a diagnostic. | IF-4 needs a cap of concurrently used memory over the runner and all engine processes if RAM cap is enabled. |
| RF44 timeout and work | Process wall timeout includes setup and delivery. Logical work counts engine operations. | IF-4 cumulative `t_step_ns` excludes setup and file delivery. At E1, each step sums all applicable process durations and the merge. |
| Completed steps | E2 writes committed steps. The provenance qualifier requires a complete successful run. | E1 must count steps completed across all needed processes. An incomplete prefix is a separate outcome. |
| IF-4 peak RAM field | E2 reports one process high-water RSS. | E1 reports the sum of process peaks separately from simultaneous memory use; that reporting sum is not the enforcement metric. |

Official admission is closed. It requires owner-approved evidence for the real E1/E2 pair, IF-2 mappings, registered cases, executable build and effective configuration, digest version, exact reference qualification, RAM/time/censoring policy, measured enforcement on the intended environment, and manager authorization. Boolean values from a caller cannot supply these approvals. Thiện, Thịnh and the manager still need agreement on the concurrent RAM mechanism, E1 process accounting, cumulative-time stopping behavior and target environment. A possible follow-up is a verified isolated process-group memory controller with a linked per-step completion ledger. The owner must define a common memory metric before such a controller can enforce it.

## Reproduction and E1 handoff

Run `python3 -B scripts/verify_if4_provenance.py --native <release-binary> --handoff <verified-extract> --evidence <new-directory> --commit <built-source-commit> --tree <built-source-tree>`. It runs the bounded fixtures and saves literal invocations, sidecars and native reports. Use the ten slot supervisor records and two approved pins with `scripts/qualify_if4_pair.py --scope provenance`. With the old flags only, the guard returns `COMPLETE_DIAGNOSTIC_ONLY`. `--scope official` emits the unresolved gates.

The original standalone C++ archive is unchanged. E1 should continue to translate variant-local matches into the original-Q coordinate order and IF-2 verified data namespace, establish true before/after threshold transitions and reconcile overlaps exactly or prove disjointness before digest merge. A future real E1 adapter needs to emit the same case and execution evidence from its own verified input and process supervisor. This supplement requires no digest API change.
