# Proposed RTT-03B native experiment

**HYPOTHESIS.** Manager approval on Issue #56 is required before changing production. Implement the static priority experiment first. H03-A remains deferred as a standalone optimization. Keep the adverse witnesses in scope when evaluating native cost.

## Candidate source scope

| Path | Proposed Stage B change |
|---|---|
| `extensions/rapidflow_apx/include/rapidflow_apx/m2_event_engine.h`, `extensions/rapidflow_apx/src/m2_event_engine.cpp` | Add an internal const frontier view at the common anchor launch and thread it through `dfs_m2`. Preserve the public legacy selector and its off path. |
| `extensions/rapidflow_apx/include/rapidflow_apx/streaming_engine.h`, `extensions/rapidflow_apx/src/streaming_engine.cpp` | Own optional immutable rank state for the sealed query lifetime. Stream init sees effective DM-B and chooses representative or full legacy coverage. |
| Optional new internal `extensions/rapidflow_apx/src/frontier_order.cpp` and header | Build/certify ranks with checked bounds. An extra TU requires a reviewed extension CMake registration. Prefer a small existing TU if practical. |
| `tests/native/rapidflow_apx_engines/src/harness_runner.h`, `main.cpp`, `harness_runner.cpp` | Opt-in correctness config and initialization cost. Report requested/effective outcome outside step payload. Current IF-4 provenance cannot certify a new algorithm mode until separately scoped. |
| New focused tests and driver | Validate construction, dispatch, DFS behavior, non-default accounting and output parity. Extend test CMake only for a needed fault object. |
| `query_plan.h/.cpp`, `query_orbit_plan.h/.cpp`, graph, codec, transaction, sink, resource policy, IF-3, IF-4/5 and frozen registries | Preserve. Reuse canonical order and incidence exposed by `ApxQueryPlan`. Preserve DM-B inverse expansion and existing reporting. |

## Proposed inputs and effective modes

`--frontier-order legacy|static` is a proposal for explicit opt-in. Initially accept static only for M2 with NONE NLF and LEGACY neighbors. Reject unsupported explicit combinations at admission. Default stays legacy, with no optional allocation or traversal/counter/report changes. One shared DFS remains. Metadata-only omission is an offline ablation without a required production flag. Bound IF-4 qualification stays on its currently approved configuration. New exploratory reports use diagnostic fields or a separate offline sidecar.

| Mode | Anchor | QR-L1 omit anchor | Priority | Native proposal |
|---|---|---|---|---|
| C00 | legacy | off | canonical | Required comparison |
| C01 | legacy | on | canonical | Offline, defer production |
| C02 | legacy | off | static | First opt-in experiment |
| C03 | legacy | on | static | Offline, retain if separately useful |
| C10 | DM-B | off | canonical | Required current E2 comparison |
| C11 | DM-B | on | canonical | Offline, defer production |
| C12 | DM-B | off | static | Second opt-in after C02 |
| C13 | DM-B | on | static | Offline, retain if separately useful |

Static requires a rank permutation distinct from omission metadata. Track probes and preparation separately. Preserve `charge_work` at existing decisions. A finite budget measures admitted work in the selected traversal and may admit a different committed prefix.

## Integration sequence

```text
prepare(request, query, effective_anchor_mode, certified_orbits):
    if request is legacy: return DISABLED
    ids = distinct certified rep edge ids if DM-B active else all original edge ids
    check bounded dimensions and peak scratch plus final bytes
    allocate the temporary full result and reusable scratch
    for edge_id in ids:
        build the rank using original edge ids
    certify complete coverage, permutation per row and anchor identity
    publish COMPLETE immutable state
    on cap/optional alloc failure: release temporary state and use legacy frontier
    on integrity failure: propagate existing initialization error and publish no rank

launch(edge_id, qa, qb, da, db):
    use a null view when disabled or fell back
    otherwise validate row identity and borrow const view
    bind the existing anchor and mark PRESENT
    call shared dfs_m2 and restore existing anchor state

select_frontier(state, view):
    if no view: use unchanged find_frontier_edge
    for id in view:
        if status[id] == UNKNOWN and mapped(u(id)) xor mapped(v(id)): return id
    apply unchanged empty-frontier invariant and classification

dfs_m2:
    retain candidate search, incident resolution, undo, MISSING deferral and leaf checks
    emit through existing sink or inverse witness expansion
```

Preparation belongs in `t_init_ns` if a later approved IF-4 configuration supports it, and in native preprocessing instrumentation during a Stage B diagnostic. Lookup and search belong to step processing. On INSERT the graph is tentative at search, and DELETE searches the pre-delete snapshot. Query-only state contains no transactional pointers. Work exhaustion, allocation failures and injected search faults use the existing unwind path that discards pending tuples and digest. Preserve continue-on-error and terminal distinctions. Postcommit delivery failure leaves the mutation committed.

## Native gate proposal

| Gate | Planned test |
|---|---|
| Construction | K2, equal-rank ties, declaration reversal, same typed triple with distinct diamond orbits, asymmetric query. Check deterministic original edge IDs, bounds, exact coverage and permutation. |
| Correctness and traces | Compare frozen V2, feature-off legacy, C02, current C10 and C12. Require full ordered ENTERED/EXITED, raw uniqueness, strict threshold, graph and codec state. Feature-off must preserve counters and output order. New ordering may reorder the raw emission sequence without changing its tuple multiset. |
| Workload replay | Use locked 25 hand cases, 840 corpus cases and 56 streams/672 updates, plus typed/sparse/wrong-label topology cases. Inventory/runner helpers in `scripts/run_rapidflow_apx_engines.py`, `scripts/verify_native_graph_input.py` and `scripts/dstar_oracle.py`. Validate eligible raw, managed and JSON transports against the same input identity. Run because the search tree and failure profiles can change. |
| Faults and cap | Test exact cap, one-over, integer overflow, optional allocation, partial publication and corrupt identity separately. Force DM-B cap with complete legacy rank fallback, then both cap fallbacks. Exercise faults after vertex assignment/MISSING, sink allocation/duplicate, before publish and postcommit delivery for INSERT and DELETE. Verify rollback, committed prefixes, retry and finite work behavior. |
| Sensitivity | Port N01–N22 as isolated native or equivalent targeted controls. Share the N08/N21 test. Add a native test for the Stage A partial-plan model. Record actual assertion, fixture and matching positive. |
| IF integration | Check IF-3 digest against independent exact mappings and retain transactional rollback. Replay IF-4 fixture scripts `verify_if3_interfaces.py` and `verify_if4_provenance.py` with approved configuration and reject unsupported bound configuration. |
| Builds and observation | Release and ASan/UBSan, Debug if trace or certificate behavior differs. Freeze executable/input hashes and record config/caps, prep bytes/time, frontier probes/time, DFS, candidate/edge lookups, expansion, sink and output, overall wall and peak RSS. No official workload authorization. |

Hard gates are exact uncensored tuple/lifecycle parity, deterministic rank and safe failure/fallback. Native cost is a separate question. Keep static opt-in or defer if measured savings vanish after amortization or unfavorable strata dominate.
