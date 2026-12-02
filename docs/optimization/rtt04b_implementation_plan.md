# Conditional RTT-04B proposal

Issue #58. Manager authorization is required on the same Issue and PR.
Advance A1 and ORDER-C only as opt-in diagnostic experiments after review.
Profile before adding A2. Defer persistent A3/A4. Preserve legacy default
and the independently selectable static rank.

| Proposed surface | Change |
|---|---|
| `extensions/rapidflow_apx/include/rapidflow_apx/authoritative_graph.h`, `src/authoritative_graph.cpp` | Add an authoritative count-only method alongside `get_degree`. Reuse base CSR offsets/pointer and forward row count/pointer. Traverse identical survivor predicates. Keep original getter as independent reference through native qualification. |
| `include/rapidflow_apx/m2_event_engine.h`, `src/m2_event_engine.cpp` | Add optional selector configuration at `search_event_impl`/common anchor launch, pass const snapshot access and query-sized scratch to `dfs_m2`. Keep `find_frontier_edge` and the static branch. |
| `include/rapidflow_apx/streaming_engine.h`, `src/streaming_engine.cpp` | Admit supported M2/NONE/LEGACY and prepare query-sized scratch after graph/query and effective orbit initialization. Borrow the snapshot only inside the current callback. A2, if justified later, starts each callback empty. |
| `tests/native/rapidflow_apx_engines/src/main.cpp`, `harness_runner.h/.cpp` | Propose `--frontier-order legacy\|static\|order-c`. Reject explicit ORDER-C on unsupported engine/NLF/neighbor and all current IF-4 modes before execution. Report requested/effective frontier and anchor, prep status, CAP/ALLOC reason, mode-specific probes and read counters only when requested. |
| Focused test source / narrow CMake registration if justified | Independent neighbor/degree oracle, controlled selector seam and isolated allocation or mutation objects. Keep production linkage free of test faults. |

Keep `transaction_manager`, graph mutation methods and checkpoint format,
`query_plan`, `query_orbit_plan`, static rank and witness expansion
unchanged. Keep IF-3/4/5, codec, resources, raw/managed converters,
registries, legacy tests, frozen assets and upstream unchanged.
No new standalone translation unit is necessary for A1.

## Execution and cap outline

```text
init(request, sealed query, effective anchor mode):
    if request differs from order-c: use requested accepted path
    validate configuration; reject incompatible IF4
    checked size = query_vertices * sizeof(scratch entry)
    admit byte and clearing-work caps before allocation
    allocate full scratch locally
    on cap or recoverable allocation failure:
        publish effective legacy and original effective anchor mode
    on invalid identity, dimensions or overflow not attributable to cap:
        report integrity and stop before execution
    publish full scratch and COMPLETE as one session decision

count(snapshot, x):
    check dense data vertex precondition
    total = number of CSR entries with neither tombstone nor overlay key
    for neighbor in forward overlay row:
        count unless the normalized identity is the tentative DELETE
    return narrowed checked total

callback(const graph snapshot, update):
    enter with clean local degree state
    INSERT receives G_after; DELETE receives G_before
    run unchanged anchor dispatch; apply ORDER-C for each selected launch
    clear optional memo/scratch epoch on every callback exit

select(mapping, status):
    scan original edge IDs and retain only UNKNOWN xor-mapped edges
    if none: use existing invariant failure handling
    if one: select it without querying degree
    else: score by (authoritative count at mapped dense data vertex, edge ID)
    reuse degree within a call via query-sized marks over mapped coordinates
    return minimum; run existing PRESENT and MISSING branches

mutation/commit/abort:
    use current transaction paths
    no graph degree writes or undo journal
    no cache reuse on commit, abort, checkpoint restore or retry
    no selector change during a DFS on runtime failure
```

An allocation-free selector can defer scoring the first edge until a second
eligible edge appears, then score remaining edges as they arrive. No edge
candidate vector is required. One search-local array indexed by mapped query
coordinate is reusable over DFS calls because the selector finishes before
the next descent. A generation counter must handle wrap by a bounded clear,
or clear marks per call. Use checked sizes and report actual capacity.
A provisional native proposal allows at most 64 KiB for both arrays and
64K initialization touches, including simultaneous temporary storage.
Neither cap is related to a data graph size threshold. Derive final limits
from concrete layouts and native allocator tests. FULL retains those caps.
If an optional A2 table reaches capacity, continue exact reads with no more
entries. This keeps ORDER-C active. Track capped reads separately from
pre-execution CAP fallback. A1 scalar traversal needs no graph allocation.

Keep each historic logical work charge at its original decision. Report new
probes/degree rows separately. A bounded native trial needs explicit degree
read and scan containment. If separate deterministic accounting is used,
version it and test saturation, exact boundary, terminal censor and prefixes.
Both profile modes must perform mandatory accounting while the ordinary
legacy/static path remains unchanged. Resource failure aborts the affected
transaction. Do not resume the same DFS with a different selector. Count
optional initialization in preparation, and selector and counts in timed
search. Existing output delivery boundary stays in force.

## Native acceptance

| Gate | Scope and oracle |
|---|---|
| Degree | All DG01–DG34 applicable cases with independent labeled adjacency and each vertex count. Compare A0/A1 after tentative INSERT, on pre-DELETE callback, after tentative deletion, commit, abort, retry, delivery failure and checkpoint/restore. Add native allocator seams for optional scratch and invalid certificate/mode identity. Verify duplicate physical rows are excluded by admission, compare temporary coexistence of base/overlay/tombstone and a 70,000-degree hub without changing legacy tests. |
| Selection | Compare chosen original edge to independent directed-incidence score at sampled native states. Exercise W01–W18 and targeted N23–N37 including wrong configuration report. Assert singleton shortcut and per-mapped vertex reuse. |
| Exact events | M0 full ordered tuples, graph and codec state, native raw uniqueness and IF-3 parity. Matched frozen V2, separately built pre-B legacy/static with and without DM-B, and feature-off native comparisons. Include JSON/raw/managed, invalid input and typed coordinate reversals. |
| Inventory | Re-inventory RF56 archive manifests before running. Historical anchors are 25 hand, 840 corpus, 56 streams / 672 updates. Add typed and topology fixtures, the 165 Stage A entries and independent 394 update snapshots, plus new C5 and persistent tombstone streams. Deduplicate only identical normalized workload and mode identities with explicit provenance. Keep per-attempt evidence for rejections, interruptions and retries. |
| Rollback/resources | Graph/codec/sink ports, partial mutation, callback failure, search budget, sink and commit/publication failure, postcommit delivery, rollback, retry and unchanged order-off behavior. Compare committed prefixes to M0 and each failed step separately. |
| Interfaces/build | IF-3 known-answer/core and transactions. Reject ORDER-C in bound/unbound IF-4 including fallback, retain approved IF-4/IF-5/provenance/ledger fixtures. Clean Release and ASan/UBSan, scoped integration suppression only if previously authorized. Run protected rank/orbit/DM-B tests. |

## Native diagnostics after correctness

Preregister 3 interleaved AB/BA pairs per mode pair on seven small
RF56 synthetic strata plus RF58 C5 adverse, persistent tombstones and
a bounded degree-skew stress fixture. Include K3,3 s3 in both directions.
Use matched toolchain, flags, hardware, exact inputs, caps, output shape,
mode and digest. First capture independent, comparable PROFILE_OFF
timings, then PROFILE_ON counters separately. Report preprocessing, graph
mutation, stream, selector including degree scans, search, witness/sink,
delivery, end-to-end and RSS. Disaggregate legacy/static/ORDER-C under
each anchor mode and A0 versus A1 at identical ordering. A2 requires
profile evidence of repeated expensive scans worth the table overhead.
A3/A4 maintenance-only diagnostics would be mandatory before either
persistent proposal advances. Compare fully completed, equivalent pairs.
Retain censored and adverse runs. If savings vanish after selector and
degree costs, keep legacy default and defer ORDER-C deployment. A native
experiment grant, resource-accounting choice, raw exact parity and
sanitizer gates remain open after Stage A.
