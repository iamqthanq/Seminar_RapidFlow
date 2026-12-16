# RTT-01 directed anchor orbit metadata

## Interface and lifetime

Include `rapidflow_apx/query_orbit_plan.h`. Call `build_query_orbit_plan(query, true, limits)` explicitly on a validated, unmodified `ApxQueryPlan`. The optional argument defaults to disabled. The function returns an `OrbitReport` by value and an optional, move-only `QueryOrbitPlan`. The plan owns its arrays and exposes read-only views. The views remain valid while their owning plan remains alive and unmoved. Keep the plan with the query snapshot it describes and discard it when rebuilding that query or replacing its codec. The snapshot key is the dense labeled relation and edge indices, the canonical order, and the D-R configuration. `verify_query_orbit_plan(query, plan, limits)` checks this key and the certificate. A rebuild requires a fresh builder result for that query and typed codec context. Numeric equality of two snapshots cannot establish that separately interned labels have the same meaning, so a verifier success alone cannot authorize cross-codec reuse.

After a move, the destination owns every array. The source plan is empty and invalid, with zero dimensions and counts, null arrays, an empty label range and witness access that throws `std::out_of_range`. Standalone verification rejects it. Moving a result or extracting its contained plan can leave the source optional engaged and its historical report set to `COMPLETE`. Use `result.usable_plan()` to check that the result still owns a usable plan. A consumer must retain the exact query and typed codec context and a valid plan from the full builder.

Anchor ID `i` indexes `anchors()[i]`, `representatives()[i]`, and `forward(i)` and `inverse(i)`. Anchors are ordered by canonical source rank and then target rank. Each stores the original query edge index, both dense endpoints, and the ordered vertex, edge, vertex label codes. `by_orbit()` groups these IDs by representative and orders members by anchor ID. `by_label_triple()` groups them by triple, then canonical anchor ID. `label_range(triple)` gives the half-open range in that order in O(log |D_Q|). Numeric bucket order is local to the codec. Declaring equivalent vertices and edges in a different order yields the same anchor and witness ordering after translating dense coordinates and typed labels to their canonical identities.

No current engine invokes the builder. The existing engine still consumes its original query plan and anchor dispatch. A future, separately approved consumer can use the representative IDs and pass dense coordinates through the stored inverse, using `f'(u) = f(inverse[u])`. This release establishes the metadata that such integration would need.

## Enumeration, orbits and certificate

The builder admits 2–256 vertices and checks `k < lambda` and a complete canonical rank permutation before indexing. A pair matrix records an edge index or absence. This preserves edge label zero and the separate vertex and edge label namespaces. The mathematical D-R and typed matching semantics are defined in the accepted [problem contract](../dstar_problem_contract_v1.md).

Enumeration assigns canonical source vertices to canonical target candidates. Each extension checks the target is unused, matches the source vertex label, and preserves the labeled edge or absence for every already assigned pair. Every true automorphism has exactly one path in this search. All its prefixes pass those tests, and terminal assignments enumerate all source vertices injectively. Each terminal permutation is then checked independently of partial decisions for range, bijectivity, vertex labels and every labeled pair. Exactly one identity is required.

Once all permutations have been enumerated, the first unassigned canonical anchor becomes the representative. Its images under the complete group give precisely its orbit. Group orbits are disjoint and each representative maps to itself. The minimum canonical anchor therefore represents each orbit. All images must identify valid anchors with matching triples. The first canonical permutation mapping a representative to each member becomes its witness. The representative explicitly uses identity. The builder stores the forward and inverse maps in dense coordinates.

The safety certificate reconstructs the directed domain, checks both index orders, and verifies representative ownership and representative-to-member images. It bounds each block's size by the reported automorphism count in one charged linear scan. Distinct members require distinct witness images. A representative's forward and inverse arrays must both be coordinate identity, which preserves every pair of the validated query. Each nonrepresentative witness undergoes full vertex, pair and inverse verification.

The builder certifies the exact maximal orbit partition by completing enumeration and constructing its group action. The standalone verifier certifies coverage, snapshot consistency, witnesses and necessary count bounds. It accepts valid finer partitions, so orbit sizes need not divide the reported count. It cannot establish the exact full-group count or maximality independently.

## Limits and fallback

| Cap | Default | Charged unit |
| --- | ---: | --- |
| Query vertices | 256 | Values above the native query envelope fall back before matrix creation. |
| Assignment attempts | 100,000 | Every examined target, including rejected targets. |
| Accepted automorphisms | 4,096 | Each complete candidate admitted for independent validation and storage. |
| Pair checks | 8,000,000 | Every labeled pair comparison in enumeration, full validation and certification. |
| Anchor images | 4,000,000 | Each representative image examined while grouping the completed group. |
| Total work | 20,000,000 | Logical bound for the above loops, array initialization and copying, scans, and merge output slots. |
| Peak accounted bytes | 24 MiB | Simultaneously live heap array payloads. |

The first two work limits use the research starting points. The remaining defaults separately bound pair verification, image scans and aggregate work. The byte limit allows typical small queries to build and bounds quadratic matrices and witness coordinates on larger ones. These are conservative starting limits for this optional builder; no calibration or runtime gain is inferred. Limits use inclusive completion semantics. A cap of zero admits zero of the associated operations. When the next operation would exceed its limit, it cannot execute. Bulk passes charge their full length before starting. Every capacity multiplication is checked before allocation, and subtraction against the remaining budget prevents combined-size overflow. Group storage grows geometrically as permutations are discovered, with temporary old and new capacities counted simultaneously. Scratch and final-plan arrays are included. Accounting excludes allocator overhead, stack objects and the pre-existing query. The vertex guard limits recursive depth to 257 frames including the leaf. The byte cap is an array-payload limit and does not measure RSS.

For n vertices, d directed anchors, A accepted automorphisms, r orbits, S attempted assignments and P partial pair checks, completed work is O(n² + S + P + A n² + Ar + dn + (d−r)n² + d log d). The certificate charges O(n) coordinate checks per representative and all unordered pair checks per nonrepresentative. The simultaneous heap bound before explicit caps is O(n² + An + dn + d). Vertex and stream sizes in the data graph do not participate. RF44 BOUNDED/FULL and live-stream accounting are independent of these limits.

| Status | Contract |
| --- | --- |
| `DISABLED` | No query inspection or heap allocation. |
| `COMPLETE` | Owner contains fully certified metadata. |
| `FALLBACK_CAP` | No plan, with the limiting cap and the stage recorded. |
| `FALLBACK_OPTIONAL_ALLOCATION` | No plan after `std::bad_alloc` confined to optional construction or verification. |
| `INTEGRITY_FAILURE` | No plan published by the builder. A corrupt candidate supplied for verification must be discarded by its caller. |

Ordinary scope unwinding releases all partial state. An absent plan represents the existing complete dispatch, with singleton coverage implicit rather than allocated. Standalone verification yields a report only. For that call, `COMPLETE` means the safety and snapshot check passed. Its other statuses do not certify the supplied plan.
