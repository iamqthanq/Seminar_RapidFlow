# RTT-04B native A1 and ORDER-C

Issue #58, Draft PR #59. Integration parent
`00f1520c6b5f3856d04ebc29de2f447162a6f13d` and accepted design
`a870d6c9ce6d23260b345fb5f84b0c8048f5710d`.

## Snapshot and selector

`ApxAuthoritativeGraph::get_effective_degree_count_only` reads the
authoritative graph at a stable observation. It scans the unique base row
and skips tombstone and overlay keys, then scans the unique forward overlay
row and skips the pending DELETE key. The base and overlay survivors are
disjoint. Base admission rejects repeated undirected edge identities.
Pinned upstream forward rows admit an endpoint only once. Tombstones and
overlay can coexist on tentative reinsertion. A pending deletion inserts
its tombstone before the graph exposes that phase. The accumulator widens
before checking the simple graph bound and narrowing. The existing
`get_degree` implementation remains the materializing reference.

`OrderCScratch::select` checks UNKNOWN and crossed mapping status while
scanning original edge IDs. On encountering a second eligible edge, it
clears one query-sized degree array, scores the first and second edges,
and continues in canonical order. For each mapped query coordinate,
only the first score in that selection reads the snapshot. Strictly
smaller degree replaces the incumbent. Ties keep the first edge ID.
Singleton states skip degree and scratch work. A multi-edge selection
always clears the array before its first read, including after an
exception. No generation counter, wrap protocol or cached value spans
selections.

The streaming engine prepares optional scratch after effective DM-B
initialization. It borrows the stable graph only inside the search
callback. INSERT therefore sees the tentative edge and DELETE sees the
edge before its removal. There are no degree writes in graph mutation,
checkpoint, abort or commit. The ordered candidate loop, MISSING
deferral, issue #52 inverse witness and leaf checks remain in place.
Only the eligible edge choice changes, so the Stage A soundness,
completeness, uniqueness and termination proof applies directly.

`--frontier-order order-c` requires M2, NLF NONE and legacy neighbor
retrieval, with either legacy or DM-B anchors. It rejects all IF-4
invocations before input execution. Legacy remains default, and
`--frontier-order static` retains its independent implementation.

## Preparation and resource contract

ORDER-C prepares one object and one exact query-sized allocation.
Its 64 KiB logical preparation cap includes the object, work accounting
and degree payload. The 65,536-touch cap bounds initialization of the
array. Scalar temporaries, allocator bookkeeping and earlier input/query
storage are outside these optional logical limits. Neither cap changes with
FULL. CAP or OPTIONAL_ALLOC discards unpublished preparation and retains
the effective anchor mode with legacy frontier. INTEGRITY stops before
execution and emits no effective frontier mode. When the feature is
disabled, its report is absent. A baseline failure before preparation
continues to use the existing failure category and phase.

The separately bounded per-update schedule `order-c-v1` uses a fixed
2,000,000 units on normal CLI paths, including FULL and PROFILE_OFF.
It charges one unit each before an edge probe, first degree read,
physical base or overlay entry, score comparison and scratch entry
clear. A bulk precharge covers exactly the array entries cleared before
the fill. Eligibility work is included in the edge probe and reuse
uses bounded constant work at each scored edge. The counter checks
`limit - used` before work. Saturating cumulative diagnostics record
accepted charges and exhaustion counts. Reported totals cover attempted
searches, including aborted searches. Existing M2 logical work charges
and limits keep their separate behavior. The existing callback work
failure rolls back and includes `ORDER_C_WORK_BUDGET_EXCEEDED` in the
error. Execution keeps its selected frontier mode for the entire
session. The cap can intentionally produce a different committed prefix
from an uncensored run.

## Validation and cost

The full Release differential ran 1,598 workload rows and 17,578 native
executions against independent M0, a separate pre-B build and frozen V2.
There were 1,595 passes, three correct rejections and no tuple, digest,
raw uniqueness or deterministic feature-off discrepancies. The focused
driver adds raw and managed input coverage. Native fixture groups compare
every degree, labeled edge, neighbor row and edge count against a separate
logical relation. The per-build randomized lifecycle test executes 2,560
attempts from fixed seed 58059 with native transaction mutations. The
independent selector fixture computes scores from the logical edge
relation and checks 360 decisions and 24 empty-frontier rejections.
The hub check tests 70,000 entries and exact budget boundaries. Reversed
queries, equal scores and sparse/typed coordinates are covered by unit
and differential arms. The allocation probe observed 18 allocations for
the existing getter and zero for A1 on the same hub row.

The same-session resource retry keeps a successful prefix, exhausts the
ORDER-C allowance on a padded overlay row, removes an irrelevant edge,
and successfully retries under the unchanged allowance. It proves
graph/codec rollback and absent failed-step digest. K8 with forced
orbit fallback emits 40,320 ENTERED and 40,320 EXITED tuples when tested
under an explicit harness-only ten-million-unit allowance. The original
run at two million units exhausted the budget and is retained. On the
normal CLI the cap stays two million.

Five compiled test variants expose missing tombstone and pending-DELETE
predicates, wrong degree direction and wrong tie break, and missing row
charge. Two additional test variants exercise pre-stream allocation and
integrity propagation. A link-time allocator control tests actual
scratch array allocation failure and subsequent preparation. The external
gate matrix separates these controls and the Release/ASan/UBSan results.

The bounded native diagnostic inventory contains ten synthetic workloads.
Three interleaved rounds per pair use matching score, output, work and
profiling envelopes. Profile-on observations and legacy probe instrumentation
are separate from timing. The diagnostic A0 binary materializes the same
rows while preserving the selector and charge schedule, singleton skip
and within-selection reuse. Its full normalized output and work counters
equal A1 in all matched pairs. A0 removes no search work under the same
score, and accessor attribution does not incorporate memoization.
K3,3 DM-B LEGACY/STATIC/ORDER-C states are 180/304/179 for INSERT and
361/187/181 for DELETE, with 864 ordered tuples each. On C5 under legacy
anchors, ORDER-C reduces candidate evaluations from 486 to 465 per step
while DFS states increase from 104 to 105. The ten-case timings vary by
anchor mode and workload, with no consistent end-to-end benefit. A1 and
ORDER-C native performance are INCONCLUSIVE. Legacy remains default.
