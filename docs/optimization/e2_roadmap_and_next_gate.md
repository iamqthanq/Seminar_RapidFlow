# Recommended E2 scope and proposed RTT-01 gate

**Direction B.** Retain the edge-commitment DFS and first evaluate directed-anchor orbit transfer for full D-R events. The finite uncensored transfer is proved under stated assumptions. Native expansion, rollback, accounting and benefit remain open. RTT-01 metadata is GO for a separate review. RTT-02 DM-B runtime is GO for design review and depends on RTT-01 acceptance. Neither is authorized here.

Defer RTT-03 reduced metadata and static priority, RTT-04 effective degree and ORDER-C, and RTT-05 fused check-first. They are independent hypotheses. Effective degree is a possible dependency only of ORDER-C. QR-L3 and budget-aware candidate generation need separate proofs. RTT-06 per-vertex S2 and selective views and RTT-07 zero-copy, intersections, scratch and iterative DFS remain conditional. Reject component bridge pruning, global n−2 ball, LV-A prepass, direct exact NLF/intersections, and count-only or target-count shortcuts. Preserve optional P4b configurations.

## RF63 consolidation recommendation

RTT-01 through RTT-05 have completed their accepted scopes. The historical RTT-01 design below remains for provenance. RF63 supports DM-B Legacy as the structural reference for a separately authorized qualification gate. Static and ORDER-C have workload-specific diagnostic benefits. FCM remains optional. See the [consolidation report](e2_consolidation_report.md) and [next-gate decision](e2_next_optimization_gate.md). The current recommendation is to stop adding optimizations and prepare qualification. Production defaults, IF-4 admission and formal authorization are unchanged.

## RTT-01 proposal

**Objective.** Build deterministic query-only LabelTriple and directed-orbit metadata. Leave DFS dispatch unchanged even when test code explicitly builds the metadata. No representative search, witness expansion, input parser, graph, transaction, policy or profiling changes.

**Source surface.** Work in `extensions/rapidflow_apx/include/rapidflow_apx/query_plan.h` and `extensions/rapidflow_apx/src/query_plan.cpp` or one adjacent module if justified. Use `ApxQueryPlan::build`, `get_vertices_count`, `get_edges_count`, `get_vertex_label` and `get_edge`. Canonical ranks come from codec ordering. A standalone native test may call an optional builder. Feature-off keeps the original path with no new plan allocation.

**Metadata.** Proposed fields are `DirectedAnchor{edge_idx,src_dense,dst_dense}`, `LabelTriple{src_vertex_code,edge_code,dst_vertex_code}` and immutable records containing a representative, triple, member list and inverse witness per member. Verify forward and inverse directions. Choose deterministic reps, members and witnesses by canonical ranks. Use identity on the representative and identify complete, optional fallback and integrity failure statuses.

```text
build_optional_metadata(valid_plan, caps, enabled):
    if disabled: return absent plan
    check directed count and byte arithmetic before allocating
    build both directions for each query edge; bucket by typed triple
    enumerate all label-preserving permutations in deterministic order
        charge attempted extensions and verifier work to query-only caps
        validate bijection and the absent-or-exact-labeled pair relation
    on cap or recoverable optional allocation failure:
        release scratch and select allocation-free legacy path
    partition directed anchors from the completed enumeration
    choose one validated forward/inverse witness per member
    check exact 2m coverage, disjointness, inverses and triple invariance
    atomically publish the complete immutable plan
```

Legacy dispatch has complete coverage without allocating singletons. A genuine failure preventing baseline execution keeps its original classification. A failed certificate blocks publication and surfaces an integrity failure. Verified subgroup plans remain outside this specification.

**Bounds.** Independently cap attempted assignments, automorphism count, checked bytes, pair validation and anchor-image work. FULL leaves these guards active. The team values 100,000 states and 4,096 permutations are provisional. Preprocessing is factorial without caps, with O(n²) validation per accepted permutation and O(A·m) scans for A automorphisms. Plan memory is O(mn), scratch O(An) when permutations are retained, plus candidate/adjacency storage. Bound both scratch and plan. Metadata incurs zero dynamic graph maintenance.

**Acceptance.** Compare against an independent brute permutation oracle. Verify uniform C4 (8 automorphisms, orbit sizes [8]), diamond (4, [2,4,4]), K4 (24, [12]) and K3,3 (72, [18]). Include mixed typed vertex/edge labels, asymmetric same-triple anchors, sparse query IDs and a noninvolutory inverse. Negative cases include nonbijections, changed adjacency and labels, omitted/repeated anchors, inverse mismatch, missing identity witness, arithmetic overflow and each cap/allocation fallback. Check determinism and total fallback coverage for both equal and distinct endpoint labels. Confirm feature-off and inert metadata on compact legacy/raw/managed workloads using exact V2 modes, complete output, counters and lifecycle. Preserve exact binary/source/input hashes, cap and witness ledgers, commands and raw diagnostics. Stop at independent review before modifying runtime dispatch.

## Future evaluation

Use frozen V2, feature off, triple-only and DM-B with full expansion. Start with tiny independent M0 and negative fixtures, then approved historical coverage and controlled query families. Real data starts with authorized capped prefixes. NetFlow search throughput remains unmeasured.

Hold input identity/order, k, updates, effective resources, build, purpose and complete output constant. Record anchor and DFS/candidate work, probes, automorphism states, orbit count, witness expansions, output bytes, outer wall and peak RSS. Separate prep, maintenance, search, expansion and delivery where instrumented. Use PROFILE_OFF for primary runs. Include asymmetric, short-stream, hub, no-match and output-heavy cases. Keep all censoring and committed/delivered prefix statuses. Compare direct speedup only on completed equivalent work; document differences in work units. Choose strata, repeats and acceptance criteria before future measurement under RF46.

## RF65 standalone qualification

C1 DM-B Legacy is the proposed standalone freeze configuration, pending independent review and manager approval. The RF65 report records the clean build, full ordered tuple verification, JSON/raw/managed intake, IF-3 and existing IF-4/IF-5 fixture workflow. The next external gate remains real E1/E2 qualification with trusted case and execution pins, IF-2 namespace, common resource enforcement and target-environment verification. The RF63 decisions on optional optimizations remain in force.

## RF67 configuration research

RF65/R1 accepted the C1 standalone qualification. RF67 separately compares the full research matrix and trials the preregistered H3 selector as opt-in ORDER-H after its offline gate. The [deep evaluation report](e2_deep_evaluation_report.md) tracks research scope and results. C1 remains the previously qualified reference. Official comparison still requires the real pair and manager authorization.
