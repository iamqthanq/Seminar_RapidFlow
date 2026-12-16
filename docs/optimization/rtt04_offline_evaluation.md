# RTT-04A evaluation and design verdict

**H04-A = GO for A1 authoritative count-only access in a scoped native
experiment. H04-B = GO for an opt-in native measurement experiment.**
Persistent degree index is unnecessary. A2 bounded callback memo remains a
profile-gated alternative. A3/A4 and label-compatible scoring are deferred.
This decision supports requesting authorization for a native trial under
the companion proposal. No Stage B implementation grant or native benefit
claim follows from the offline results.

## What ran

The manifest fixes 236 workloads, including 165 accepted RTT-03A entries
and 71 added deterministic synthetic cases. The one invalid-k case was
rejected. The other 235 workloads yielded 490 legal updates, 4,900 mode-step
passes across ten modes, zero tuple or raw duplicate mismatches, and zero
censored outcomes. Ordinary bounds were six query vertices, eight data
vertices, 20,160 oracle injections, 100,000 DFS states per mode-step and a
180-second internal watchdog. DG32 uses a separate degree-only 64-vertex
hub. No wall time is used as evidence of runtime benefit.

Independent M0 recomputes before/after matches. The verifier checks full
ordered events, missing count, update anchor and kind. It also compares
each snapshot's degree, labels, exact adjacency and edge count to a logical
relation independent of the storage model. A second manifest-only
permutation replay compared all 4,900 result rows, 130,860 recorded
emissions and 184,305 unique selector-state records. Per-state optimum uses
a separate directed-incidence list and the oracle's snapshot degree. A0,
A1 and A2 selected identical edges in the same visitation sequence for
each anchor mode. Legacy/static runs call the unchanged RTT-03A model,
matching its archived raw output and metrics in 1,304 comparisons.

The lifecycle suite planned 34 cases, passed 33 and marked DG21
NOT_APPLICABLE because A1/A2 have no endpoint writes to fault. It made
599 stable phase observations and 5,157 per-vertex adjacency/degree
comparisons, plus 6,352 vertex observations during search and commit
across the search matrix. It recorded five illegal-update rejections and
two checked numeric-bound rejections. Native allocation, resource and
delivery fault semantics are represented by bounded lifecycle scenarios.
No new C++ execution was performed. Actual allocator, sink and supervisor
behavior are gates in the native proposal.

The derivative of the merged offline DFS adds an in-memory selector
splice and a MISSING-emission observer only. Its full generated source and
dependency hashes are in evidence. A0 models current materialization
and counts payload items. It uses the same singleton bypass as A1/A2 and
reads once per eligible edge when scores are needed. A1 reuses within a
state and directly counts two disjoint subsets. A2 adds a sequential-snapshot
memo capped at four entries. The cap is an offline experiment bound, not
a proposed native default. Strategy effects on repeated reads are distinct
from the mathematical equivalence of all three scores. No A3/A4 runtime
cost is estimated from these loops. Their maintenance trade-offs are
analytical and their prospective incorrect formulas were tested in isolation.

## Operation-count comparisons

Each pair below covers 490 updates. F00/F01/F02 use legacy anchors,
F10/F11/F12 use representative anchors. Columns are modeled counters
with different units.

| Pair | DFS states | DFS lower / equal / higher | Candidate evaluations | Edge lookups | Selector probes |
|---|---:|---:|---:|---:|---:|
| Legacy to Static | 89,320 → 85,032 | 142 / 300 / 48 | 287,956 → 275,102 | 533,486 → 517,096 | 330,656 → 377,698 |
| Legacy to ORDER-C | 89,320 → 72,226 | 186 / 280 / 24 | 287,956 → 217,768 | 533,486 → 429,152 | 330,656 → 451,280 |
| Static to ORDER-C | 85,032 → 72,226 | 164 / 238 / 88 | 275,102 → 217,768 | 517,096 → 429,152 | 377,698 → 451,280 |
| DM-B Legacy to ORDER-C | 8,750 → 7,509 | 124 / 354 / 12 | 25,649 → 20,207 | 47,001 → 38,548 | 30,248 → 38,635 |
| DM-B Static to ORDER-C | 8,312 → 7,509 | 130 / 289 / 71 | 24,295 → 20,207 | 44,717 → 38,548 | 30,554 → 38,635 |

| Access with same ORDER-C | Degree requests A0 / A1 / A2 | Physical CSR + overlay scans A0 / A1 / A2 | A2 hits / misses |
|---|---:|---:|---:|
| Legacy anchors | 146,870 / 119,174 / 119,174 | 664,782 / 537,664 / 115,951 | 91,644 / 27,530 |
| DM-B anchors | 13,041 / 10,323 / 10,323 | 53,534 / 42,485 / 12,168 | 7,117 / 3,206 |

A0 materialized 146,870 and 13,041 lists in those arms. A1 and A2
materialized zero neighbor lists for degree. No strategy maintained a
degree index at update time. A1/A2 preserve search work under identical
scores. Their modeled setup tracks query-only static rank preparations
and each attempted memo insertion in the raw ledger. The materialized
list observation counts payload items, not allocation calls or bytes.
Per-operation distributions, cache saturation and rank prep are in
`ablation.json`, `results.jsonl` and `selector.jsonl`.

### Adverse and favorable witnesses

| K33-k2-03-r1-s3 (DM-B) | Legacy | Static | ORDER-C |
|---|---:|---:|---:|
| INSERT states | 180 | 304 | 179 |
| INSERT candidate evaluations | 631 | 926 | 498 |
| INSERT probes | 841 | 1,643 | 1,143 |
| DELETE states | 361 | 187 | 181 |
| DELETE candidate evaluations | 1,046 | 632 | 504 |
| DELETE probes | 1,900 | 875 | 1,161 |

Each K3,3 step emits 864 raw unique ordered tuples in all three modes.
Static/legacy state counts reproduce the historical native witness.
ORDER-C read degree 246 and 249 times. Model counts carry no native timing
claim. At W12 (`RF58-C5-4` INSERT), the root choice reduces immediate
neighbors from six to five and total candidate evaluations from 486 to
465, while the overall tree grows from 104 to 105 states. At W18
(`C4-k0-01-r0-s2` INSERT), a root choice reduces immediate neighbors
from five to four. Candidate evaluations fall from 160 to 144 and states
from 92 to 88. Its probes increase from 75 to 128. W14 has the same DFS
state count despite new degree work. Every W01–W18 record is preserved.
W16 simulates unavailable DM-B and checks all planned directed anchors
and exact expansion coverage. W17 models cache saturation, keeping exact
uncached reads. Neither simulates a native allocator or orbit failure.

33 of 37 negative-control IDs were detected in at least one witness,
two have equivalent checks, N20 is inapplicable to the selected design,
and N35 effective-mode reporting awaits native admission testing. Four
mutants survived at least one attempted case, then were detected on
another fixture. All results survive in the ledger. The degree-side
negative formulas are isolated controls against independent logical
degree, the selector mutations reuse the established offline traversal
and wrong score witnesses exercise the scoring oracle. No compiled
native mutants were built. The initial lifecycle runner incorrectly sent
a deliberately invalid self-loop through the M0 typed constructor.
The first separate archive recheck assumed the wrong JSON vertex shape.
Both failing commands and corrections are retained.

## Reproduction

Run `PYTHONHASHSEED=0 python3 -B scripts/verify_rtt04_design.py --output NEW`
from the feature worktree, with a fresh output directory. Caps and complete
workload values are emitted before the proof runs. The companion Desktop
archive includes the read-only manifest-based replay, checksum verification,
all attempts, and workflow receipt. See [acceptance matrix](rtt04a_acceptance.csv)
and [native proposal](rtt04b_implementation_plan.md).
