# RF63 bottleneck attribution

## Source map

| Technique | Mechanism and source | Cost / limits / compatibility |
|---|---|---|
| RTT-01 orbit metadata | `query_orbit_plan.cpp` validates typed query automorphisms, directed anchor classes and forward/inverse witnesses | Query-only preparation and bounded tables, with integrity rejection or documented cap/allocation fallback. Supplies RTT-02; there is no additional DFS reduction to count here. |
| RTT-02 DM-B | `m2_event_engine.cpp` launches representative searches, applies inverse witnesses and emits full coordinates through the existing sink | Fewer anchor searches on symmetric queries. Orbit work and witness expansion cost remain. Compatible with one frontier selector and either candidate validation mode. |
| RTT-03 Static | `frontier_order.cpp`, `m2_event_engine.cpp` build canonical per-anchor ranking and use it to select an UNKNOWN crossing | Optional bounded rank preparation and storage, with cap/allocation fallback. Alternative to ORDER-C. Query order can favor a high-degree mapped data endpoint. |
| RTT-04 ORDER-C | `m2_event_engine.cpp` and count-only degree in `authoritative_graph.cpp` choose an eligible frontier by stable minimum effective degree | Scratch cap, one degree read per mapped endpoint inside a selector, singleton bypass and 2,000,000 units/update. Snapshot traversal still scans base/overlay rows. Counting saves materialization relative to the old degree helper; selector work is new. |
| RTT-05 FCM/S1 | `descend_fused` checks before mutation, stages resolutions, applies on accept and undoes after recursion | 64-vertex cap and 62 local packed records, 4,194,304 work units/update with reserve-before-apply, no reusable arena. Same traversal and exact emission sequence within each arm. |
| Shared support | `transaction_manager.cpp`, `tuple_sink.cpp`, `shared/if3` | INSERT-after / DELETE-before search, staged results, commit/abort and exact duplicate handling. Guard exhaustion, preparation fallback and delivery failure remain distinct. |

DM-B, Static and ORDER-C change search work; FCM changes the work per candidate. Neither ordering alternative is a new admissibility predicate. IF-3 and witness expansion must still process all emitted coordinates.

## Timer interpretation

| Field | Boundary and limitations |
|---|---|
| Outer wall | Launch through process exit measured by diagnostic orchestrator, including startup, report writing and process wrappers |
| graph_init_ns | Harness graph load/construction interval from GRAPH_INIT_START to GRAPH_INIT_END |
| query_prep_ns | Query-plan interval including dense query assembly, validation and plan construction; separate from optional engine init |
| engine_and_nlf_init_ns | Streaming engine construction and optional DM-B, frontier and FCM preparation |
| initialization_wall_ns | End-to-end harness initialization including the nested graph, query and engine timers |
| streaming_loop_wall_ns | Harness update loop, dependent on execution purpose; correctness snapshots and timed retained-result delivery use different paths |
| cumulative_step_total_ns | Nested native update timing under PROFILE_ON |
| cumulative_search_ns | Callback search interval including neighbor retrieval and some output staging; includes DM-B expansion |
| cumulative_neighbor_retrieval_ns | Around getter only; label admission, DFS and later output are outside this interval |
| cumulative_tuple_sink_ns | Reported transaction sink interval; cannot be interpreted as all result costs or added to a parent timer |
| reporting_wall_ns | Harness post-loop report assembly interval. Outer wall additionally reflects serialized report and launcher overhead. |

The diagnostic stream timer is not IF-4's qualified time boundary. Do not sum nested timers. PROFILE_ON includes IF-3 and instruments existing subphases, so ratios to common PROFILE_OFF are composite overhead diagnostics. Report bytes and emitted coordinate counts characterize output pressure; exclusive duplicate/serialization and allocator timings were not collected.

## Neighbor and degree paths

`ApxAuthoritativeGraph::get_neighbors` walks the immutable CSR row, checks tombstones and overlay replacements, adds authoritative forward-overlay entries except pending deletion, then sorts and deduplicates its local vector. Effective degree walks both physical rows with the same visibility logic, without building a vector. BUFFER reuses storage but still materializes; MERGE has clean/global-tombstone and compatible ordering requirements with existing admission restrictions. RF63 did not bypass those restrictions to combine either one with the primary optional modes.

Clean-row counts are a conservative snapshot-local estimate: the mapped vertex must have no incident tombstone or overlay entry on the searched snapshot. An INSERT-before-search may make formerly clean endpoints dirty. DELETE-search uses the graph before applying that DELETE; earlier tombstones are already visible. Borrowing a clean CSR row would additionally require proving exact iterator order against canonical sorting, stable lifetime through recursive DFS, typed lookup compatibility and complete fallback on dirty rows. A whole-process allocation profile would not attribute work to this path. Logical materialized payload is returned entries times sizeof(uint32_t), excluding capacity slack; actual allocator calls and allocated bytes are NOT_COLLECTED.

A2 potential hits use native data vertex IDs at the actual degree-read site. Within-selector reuse already happens. Within-anchor and within-update models reset at the corresponding trace events; within-update cache is snapshot-local only and would be dropped on abort, commit and next update. A dense cache would need initialization and memory proportional to data vertices; a sparse cache needs per-update keyed lookups and capacity policy. Cross-update reuse adds invalidation for endpoint mutations, all overlay/tombstone transitions and rollback. No cache was implemented.

## S2 safety and selectivity

For every full mapping with at most k missing typed query relations, remove exactly those edges D. The anchor remains PRESENT on the search snapshot. By k < lambda(Q), Q-D is connected. Its shortest path from v to either anchored endpoint maps to a data walk of that length. Thus the untyped snapshot distance is no larger than the maximum of these shortest lengths over allowed D. Maximize over subsets of non-anchor edges with cardinality <= k; the two endpoint distances are minimized inside each scenario. A bounded multi-source BFS truncated at the maximum per-anchor radius distinguishes every candidate queried at its per-vertex radius. Unknown membership in an interrupted or incomplete BFS cannot be treated as rejection.

RF63 separately bound original dense query order, data insertion order, typed oracle relations, search snapshot and anchor on each native trace. Only candidates after the existing frontier label, injectivity and target label checks enter the S2 denominator. The model counts candidate removals, incident lookups and would-have-descended cases. It does not infer descendant savings or double-count subtrees. Cache by query anchor for radii and by snapshot/root pair plus maximum radius for BFS. Untyped BFS can retain candidates ruled out by labels.

A typed label view on the PRESENT branch can discard neighbors whose authoritative edge label or target vertex label differs. Keep the original iteration sequence, injectivity filter and MISSING branch. Same-label rows are adverse. Filtered retrieval still scans unless a complete selective index/view exists. Maintaining such a view would have to handle all label encodings, update overlays, pending visibility, tombstones, commit/rollback and memory limits.
