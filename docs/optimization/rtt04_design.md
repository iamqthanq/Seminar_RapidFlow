# RTT-04A effective degree and ORDER-C

Issue #58. Integration commit `00f1520c6b5f3856d04ebc29de2f447162a6f13d`,
tree `dc8e8659dddbaa69397804f4d44bfd9586b08163`. The accepted RF56
candidate has the same tree. Evidence classes in this report are
SOURCE_INSPECTION, PAPER_EVIDENCE, MATHEMATICAL_PROOF,
OFFLINE_PROTOTYPE and HISTORICAL_NATIVE_EVIDENCE. Runtime benefit remains
a HYPOTHESIS.

## Source audit

| Mechanism and source | Actual behavior and cost | RTT-04 implication |
|---|---|---|
| [APX degree and neighbors](../../extensions/rapidflow_apx/src/authoritative_graph.cpp#L139), degree at L520 | `get_degree(u)` materializes `get_neighbors(u)`. Scan CSR and forward overlay, test edge identities against tombstones/overlay and tentative deletion, grow a vector, sort and unique. Expected O(b+o+H log H) with O(H) temporary capacity for b base, o overlay entries and H survivors. Hash operations have their normal worst-case costs. | Correct snapshot baseline A0. No M2 search call sites. Harness degree path at L534 builds graph-state diagnostics. Foundation and engine tests also call it. The micro matcher computes query degree separately. |
| [Graph initialization](../../extensions/rapidflow_apx/src/authoritative_graph.cpp#L16) and pinned upstream `graph/graph.h:140,193` | Initialization checks dense IDs, unique undirected edges and no loops. The CSR degree is an offset difference, O(1). `getVertexNeighbors` returns count and pointer. Base CSR does not follow overlay edits. | CSR count is exact for the initial or otherwise proven unaffected row. An empty overlay is insufficient because a tombstone can still hide a base edge. |
| [Edge precedence](../../extensions/rapidflow_apx/src/authoritative_graph.cpp#L94), upstream `utility/relation/global_edge_view.h:24,57,64` | Each overlay row has unique ordered neighbors. Raw row size is a hash lookup and vector size. Tentative overlay DELETE leaves physical entries live until commit. Tombstones are global keys, with no endpoint incidence index. Overlay can shadow base with a different label on reinsertion. | Reuse CSR and forward incidence without adding an adjacency copy. Count disjoint surviving row subsets. Raw base and overlay size addition double counts. |
| [Graph mutation and checkpoints](../../extensions/rapidflow_apx/src/authoritative_graph.cpp#L536) | Single-update transaction records at L536–593, insertion at L596–647, deletion at L649–696, overlay checkpoint and restore at L698–715. Successful insertion publishes forward/reverse sides and label together to observers. Checkpoint copies overlays, labels, tombstones and counts. The public graph mutation calls also have nontransactional branches and real test callers. | A maintained degree index would have to enclose all callers, initialization/reset, exceptions and checkpoints. Read-only counting needs no changes to those surfaces. |
| [Transaction](../../extensions/rapidflow_apx/src/transaction_manager.cpp#L83) | `TransactionScope` starts graph/codec/sink state, rolls back in its noexcept destructor. INSERT graph mutation at L204/208 precedes the search callback at L251. DELETE graph mutation at L321/325 follows it. Commit at L363 precedes sink publication and harness delivery. `execute_step` borrows the callback snapshot. | Borrow only inside callback. Destroy optional memo before its lifetime ends. No sampling the prospective post-DELETE graph. |
| [M2 frontier](../../extensions/rapidflow_apx/src/m2_event_engine.cpp#L83), [DFS](../../extensions/rapidflow_apx/src/m2_event_engine.cpp#L508) and [static rank](../../extensions/rapidflow_apx/src/frontier_order.cpp#L55) | Legacy returns on first UNKNOWN crossing. Static scans the immutable rank and also stops at the first eligible edge. Candidates are fetched only after selection and checked for label, used vertex and commitments. Canonical query edge IDs come from endpoint normalization and sorting at `query_plan.cpp:147–177`. | ORDER-C changes the selector at the common DFS path. Preserve launch, candidate generation and witness expansion. Scan all ranks for a minimum. Reuse one degree per mapped endpoint and skip degree reads if only one edge is eligible. |
| [NLF counts](../../extensions/rapidflow_apx/include/rapidflow_apx/nlf_index.h#L81), BUFFER/MERGE in [neighbor access](../../extensions/rapidflow_apx/src/authoritative_graph.cpp#L173) | NLF has optional query-signature counts and transaction maintenance. Counts cover queried signatures, with a separate admission/rollback policy. Buffer modes retrieve actual candidates and have their own counters. | Neither supplies general authoritative total degree in the M2 NONE/LEGACY envelope. Keep all modes unchanged. |

The pinned upstream design uses exact matching and RI-style ordering
(`streaming/order_manager.cpp:285–402`, maximum degree of the query or its
reduced component at the start, then backward neighbors). Its compact graph
degree also picks the shorter row for edge lookup
(`graph/graph.h:168–172,239–243`). Candidate processing reads the live
labeled view counts and intersects required backward relations
(`streaming/search_engine.cpp:245–325`). Those lengths are local or global
index cardinalities, with different semantics from snapshot total degree.
The paper's Algorithm 2 and §5 use query reduction, exact local/global
indices and RI. Borrow the idea of reordering by selectivity. Exact
intersection and empty-candidate pruning require the original exact
premise. [RapidFlow paper](https://www.vldb.org/pvldb/vol15/p2415-sun.pdf) · [Pinned upstream](https://github.com/shixuansun/RapidFlow/tree/2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1)

The E2 design's §8 separates effective degree from zero-copy, proposes
dense or signed sparse delta as options, and specifies minimum degree
of the mapped endpoint with deterministic query order. Following source
inspection, A1 direct counting is the first option to test. This is an
alternative representation under the same snapshot and score contract.
The merged reconciliation already warns that `p>r` supplies an existential
constraint rather than a particular required PRESENT edge. [E2 design §8](https://docs.google.com/document/d/1pKphmnZmney9XUvPF6Bi-8yEfxmNfIvz4_1kGKq4lTk/edit) · [Merged reconciliation](e2_design_reconciliation.md)

## Authoritative degree and lifecycle proof

Take sets of normalized undirected identities. B is the immutable base,
O the physical overlay, T the tombstones and P the active tentative DELETE
identity or empty. Then

```text
E_eff = ((B \ (T ∪ O)) ∪ O) \ P
```

For a key in P, neither storage source contributes. Otherwise overlay wins
if the key is in O, tombstone hides a base key if in T, then base membership
decides. Overlay labels take precedence. In the current API a tentative
DELETE inserts its key into T before exposing the deletion, so P is already
excluded from the surviving **base** scan. It must still be excluded from
the overlay scan. On reinsertion O may overlap both B and T until commit.
Overlay wins during that phase. Base survivors exclude all O, so each
neighbor contributes at most one across the two already-unique rows.
A1 can increment for the exact two survivor predicates of
`get_neighbors`, with no representation spanning an observation boundary.
The proof covers admitted stable transaction observations. The private
single-direction partial INSERT has no search observer.

The neighborhood of x is the set of other endpoints of effective incident
edges, and the degree is its cardinality. Label-compatible degree restricts
both edge and neighbor-vertex labels. It has a finer key and higher scan or
index cost. Total degree is enough to test the proposed heuristic. Even
label-compatible degree may include used vertices and candidates that
conflict with other commitments.

In a simple undirected graph the sum of degrees is twice the effective edge
count. Check each vertex independently as well. A legal effective INSERT
adds 1 at each endpoint, DELETE subtracts 1 at each. Physical forward and
reverse edits do not change this identity-level accounting. No second
increment at tombstone cleanup and no second decrement at overlay removal.

| Boundary | Observed degree and failure behavior |
|---|---|
| Prevalidation and prepare | G_before. Invalid ID, self-loop, no-op, wrong-label DELETE or illegal operation publishes no degree. Reentrancy/admission guards must precede any cache creation. |
| Tentative INSERT | Callback uses G_after. On a partial forward insertion the graph undoes its private row edit before return. No visible degree change. Callback failure, work cap, duplicate, sink allocation or prepublication failure unwinds and restores G_before. |
| DELETE callback | G_before, even if the eventual deletion would select a different edge. Subsequent tentative deletion hides the key with tombstone and transaction shadow. |
| Commit | Final degree is the degree already represented by the effective edit. On abort, discard all callback-local scratch before reuse and observe restored graph on retry. |
| Postcommit delivery failure | Graph and degree remain on the committed snapshot. The delivery path reports failure using existing IF-3/harness semantics. |
| Checkpoint and reset | No degree state persists. Existing checkpoint may allocate and has its original contract. No memo survives restore, new query, initialization failure, stream end or destructor. |

If sparse or dense persistent state is investigated later, validate both
increments and both decrements before writes. Prepare any required sparse
entries before graph mutation and retain entries until commit or graph
rollback no longer needs them. Undo must restore previous values using
nonallocating operations, even after one write. Tie saved identity to
graph/codec checkpoint or invalidate/reconstruct at a quiescent boundary.
Observe only fully consistent snapshots. This proposal leaves existing graph
mutation and rollback unchanged.

## Strategy and complexity

Here b and o are a vertex's physical row sizes and N is the data vertex count.

| Strategy | Initialization | Lookup | Mutation/abort | Extra memory and allocation | Verdict |
|---|---|---|---|---|---|
| A0 existing | None | Expected O(b+o+H log H) | None | Materialized vector, O(H) payload/capacity | Reference control |
| A1 direct survivor count | None | Expected O(b+o) | None | O(1) scalar counter, read-only | First native candidate if authorized |
| A2 bounded callback memo over A1 | Empty bounded table and callback token | First miss A1 plus bounded probe, hit avoids scan | None; discard at end | Fixed entry cap and bounded probing; model uses Python dict with admission cap | Profile-gated experiment |
| A3 signed sparse delta | No entries, base offsets available | Expected O(1) hash, worst-case O(V_modified), signed addition checked | Prepare endpoints/rehash before mutation; retain zero entries for rollback | O(V_modified), container overhead and peak rehash | DEFER |
| A4 dense | O(N) base-degree initialization | O(1) | Two checked writes and undo; checkpoint policy needed | 4N logical bytes for uint32 degrees | DEFER |

A4 payload for 10,000 / 100,000 / 1,000,000 / 10,000,000 vertices is
40,000 / 400,000 / 4,000,000 / 40,000,000 bytes, before capacity,
allocator overhead or checkpoint copies. These sizes are hypothetical.
Widen accumulation and check representability, including dense ID limits,
before conversion. For A3 add signed delta in a widened signed type, avoid
unsigned wrap, and check `0 <= degree <= N-1`.

For each nonleaf state s, legacy can stop early, while ORDER-C makes m
eligibility probes and F_s−1 score comparisons when F_s>0. A first pass
with one eligible edge needs no degree lookup. Deduplication by mapped
query vertex or mapped data ID is equivalent by injectivity and reduces
lookup requests from F_s to D_s. An optional A2 memo reuses across states
within one callback. It is bounded independently from the number of touched
vertices, and full capacity keeps exact uncached reads. Any native prototype
must account for endpoint-dedup scratch, memo probing and table clearing.
A label-compatible variant would require query label pair in the cache key
and is a separate hypothesis.

A native break-even requires saved candidate/search work to cover
the additional eligible-edge scan, missed degree reads and their sampled
physical rows, any memo preparation and output-independent overhead.
High-degree rows amplify the A1 cost. Very small queries or mostly irrelevant
streams have little work to recover. Long streams can amplify both costs
and candidate savings. Output-heavy cases still pay for all tuple expansion,
exact duplicate checks and IF-3 digest. Active DM-B reduces the number of
searches available to amortize preparation. DM-B fallback may widen that
cost. Sparse or dense maintenance would charge every affected update,
including when it produces no search. Python counts are separate units
with no assumed common runtime weight.

## Ordering proof

State consists of the sealed typed query and fixed graph snapshot, actual
directed anchor, partial injective label-compatible mapping, used data IDs,
edge commitments, and global missing budget. Choose lexicographic minimum
`(d_eff(mapping(mapped endpoint)), original canonical edge ID)` among
UNKNOWN edges crossing the assigned/unassigned cut. Preserve the native
empty-frontier invariant when vertices remain unassigned.

**Soundness.** Anchor goes to the updated edge and is PRESENT. PRESENT
enumerates authoritative neighbors and tests labels and injectivity, then
resolves incident commitments to assigned vertices. MISSING charges the
global budget and does not assign. Backtracking restores both mapping and
commitments. At a leaf the current defensive validation checks commitments
and emits only at `missing == k`. A single legal edge change affects a
mapping containing that edge at most once, by injectivity and simplicity.
The strict boundary on the graph side containing the updated edge gives
exactly ENTERED on INSERT and EXITED on DELETE.

**Completeness.** Fix a full target embedding with exactly k misses on the
selected snapshot and a compatible anchor. Follow its unique PRESENT
neighbor if the selected crossing relation is present, or its MISSING
commitment otherwise. Incident resolution stays compatible and cannot exceed
the target's total misses. Every nontrivial query cut has at least lambda
edges. If no eligible crossing exists with vertices left and budget legal,
every crossing is committed MISSING under the native state invariant, an
impossibility when `k < lambda`. The compatible target can be completed
even when a preferred edge is MISSING, by assigning through another edge.

**Uniqueness and termination.** Each target belongs to one compatible child
on the chosen edge. Candidate neighbor IDs are unique. An eligible edge
is UNKNOWN, so either branch reduces the number of UNKNOWN commitments in
its child. The lexicographic pair of unassigned vertices and UNKNOWN
commitments also strictly decreases, including in incident-resolution
descents, and both terms are nonnegative. Backtracking explores siblings
without duplicating target paths. Each emitted embedding uniquely assigns
the update endpoints to a directed query edge. For DM-B the certified
inverse witness maps each representative occurrence bijectively to its
member's anchor fiber with the same label-preserving missing cardinality.
Search order need not be preserved by the automorphism. No digest or
dedup step substitutes for exact uniqueness.

**Unsafe counterexamples.** U01/U02 follow from DG05/DG08. U03 occurs in the
W12 adverse trace. U04/U06 occur at W05 where fewer total neighbors can leave
more label-compatible candidates, which still need injection and commitment
tests. U05 is an invalid prune. A mapped vertex on a reachable native state
is incident to a PRESENT edge, so zero degree is impossible there. A
zero-degree hypothetical endpoint cannot justify a generic approximate
prune. U07 is contradicted by W11 with an actual tuple after a MISSING
deferral. U08/U09 have different selected edges in W08/W09 and exact
snapshot-degree differences in DG04/DG06. Wrong scores may preserve output
when eligibility and branch rules still hold, so the degree and scoring
oracles are independent acceptance requirements.
