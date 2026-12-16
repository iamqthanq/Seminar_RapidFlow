# RF60 cost characterization and offline results

## Archived RF58 recomputation

**HISTORICAL_NATIVE_EVIDENCE.** Recomputed from archived candidate raw Release reports. The reconciliation covered 1,598 inventory rows including 1,595 admitted and 3 expected domain rejections. There were 2,515 legal update instances, of which 923 emitted events. Each arm produced 27,784 full tuples. The admitted strata are 739 k=0 and 856 k>0 workloads.

| Arm | Anchor launches | DFS states | Candidate evaluations | Candidate extensions | Edge lookups | k=0 extensions | k=0 rejected before descent |
|---|---:|---:|---:|---:|---:|---:|---:|
| F00 | 14,105 | 153,960 | 426,335 | 170,216 | 842,242 | 26,531 | 9,395 |
| F01 | 14,105 | 148,309 | 409,578 | 165,203 | 818,184 | 26,425 | 10,036 |
| F02 | 14,105 | 131,643 | 334,185 | 124,249 | 700,570 | 17,310 | 2,885 |
| F10 | 3,619 | 22,002 | 56,439 | 21,494 | 106,058 | 5,803 | 2,078 |
| F11 | 3,619 | 21,295 | 54,407 | 20,650 | 102,870 | 5,671 | 2,088 |
| F12 | 3,619 | 19,897 | 46,218 | 16,300 | 90,274 | 4,135 | 776 |

At k=0, DFS states minus started anchors equals PRESENT descents for complete reports. Thus F10 rejected 35.81% of admitted extensions before descent in that stratum. At k>0, MISSING descents prevent this calculation. The existing commitment counter cannot split those outcomes. F12 ORDER-C totals were 89,442 selector probes, 26,248 degree reads, 81,348 base entries, 13,324 overlay entries, 56,673 scratch entries cleared, 22,121 comparisons and 289,156 extra versioned work units. These units have distinct definitions from edge lookups.

The ten archived profile workload medians for neighbor retrieval/search are 20.61%, 20.81%, 15.70%, 13.76%, 11.86%, 11.00% in arm order. F10 search/step was 86.17% and step/stream 9.34%. The P4a median of 22.78% used a different implementation and inventory. Neither set of ratios isolates candidate validation. Multiplying independent medians does not estimate its end-to-end share.

## Baseline native observer

**ISOLATED_NATIVE_DIAGNOSTIC.** Instruments the baseline only, with one replacement M2 object derived outside the production worktree and built with the sealed RF58 Release flags. The other linked objects are the archived RF58 objects. The observer records first-failure reasons, incident scans, leaf and neighbor work, DFS descents, logical writes, record appends, growth and simultaneously live capacity. The preregistered 15 workloads include the ten RF58 diagnostic strata and five typed/topology/reverse fixtures. There are 49 legal update instances, 294 arm-update observations and 90 binary pairs (180 launches). All pairs passed normalized deterministic report comparison and ordered sequence parity, including recorded graph and codec state, event kind, exact IF-3 digest and raw uniqueness. All runs completed. No algorithm or report semantics were changed. The observer’s bounded qualification uses JSON and the admitted configurations. It did not inject failures. Counters are run-level. Archived replay evidence and hard gates for faulting flows are future obligations.

| F10 baseline metric | k=0 | k>0 |
|---|---:|---:|
| Update instances | 30 | 19 |
| Candidate evaluations | 798 | 1,972 |
| Rejected by frontier label / injectivity / vertex label | 38 / 268 / 16 | 0 / 1,110 / 88 |
| Candidate extensions | 476 | 774 |
| Successful PRESENT descents | 136 | 430 |
| Incident rejects | 340 | 344 |
| Existing PRESENT conflict / MISSING conflict / budget | 0 / 0 / 340 | 0 / 185 / 159 |
| MISSING attempts / descents | 180 / 0 | 543 / 213 |
| Incident visits / lookups | 1,004 / 444 | 1,847 / 989 |
| Leaf lookups | 172 | 1,050 |
| Mapping assignments / restores | 476 / 476 | 774 / 774 |
| Used-data sets / clears | 476 / 476 | 774 / 774 |
| Status writes / restores in PRESENT path | 920 / 920 | 1,366 / 1,366 |
| Undo vector constructions / appends | 476 / 920 | 774 / 1,366 |
| Capacity growths, accepted / rejected | 240 / 680 | 812 / 554 |
| Max sum of live vector capacities, bytes | 48 | 80 |

Thus F10 rejected 684 extensions after changing its DFS state. Those paths performed 684 mapping assignments and restores, 684 used-data sets and clears, and 1,234 commitment writes with as many restores. They account for 1,234 observed growth events. An additional 51 approximate cases failed with at least two new incident records already in the undo vector, possibly including the failing resolution. The observer counts same-value missing restores as assignments when the source writes them. The reported capacity bytes are logical vector payload, excluding allocator headers and possible old/new coexistence during growth. Allocator-call count, allocation time, allocator metadata, per-step rejection and write counts, and production fused runtime are NOT_COLLECTED. No optional NLF filter was enabled. Reconciliation uses DFS states = anchors + PRESENT descents + MISSING descents and extensions = PRESENT descents + incident rejects. All six arms and k strata are in the evidence.

## Paired offline results

**OFFLINE_PROTOTYPE.** Two separate candidate paths are paired inside a derived copy of the accepted offline traversal. The M0 oracle enumerates before/after full injective mappings independently. The candidate-state oracle walks original query edges and builds an expected successor functionally. The baseline and fused actual paths are checked against it for first failure, incident lookup sequence, exact successor and restoration. Reachable states drive the ablation. Injected present conflicts and invalid state witnesses are isolated. ORDER-C uses A1 on the immutable logical snapshot model. Graph storage and transaction failure are outside this model. The paired ordered raw results and DFS state/selector hashes complement exact candidate-state checks and focused detailed trace records.

236 workload rows gave 490 legal updates, one expected invalid-k rejection and 2,940 complete paired arm-steps (5,880 individual model steps). There were 621,448 candidate-state checks and as many restorations including rejected candidates, 119,715 fused rejects tested for unchanged parent, and 78,516 ordered raw tuple emissions across six arms per model. There were zero observed tuple, uniqueness, lookup, DFS sequence or emission-order mismatches and no timeout or censorship.

| Arm | DFS states | Evaluations / extensions | PRESENT descents / incident rejects | Incident lookups | Mapping and used-data writes, each B0 → B1 | Commitment writes and undo writes, each B0 → B1 | B1 staged records | Steps reducing mutation / equal / worse |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| F00 | 89,320 | 287,956 / 106,438 | 62,634 / 43,804 | 118,492 | 212,876 → 125,268 | 181,420 → 113,206 | 54,804 | 350 / 140 / 0 |
| F01 | 85,032 | 275,102 / 104,362 | 59,608 / 44,754 | 114,956 | 208,724 → 119,216 | 181,570 → 106,486 | 52,932 | 326 / 164 / 0 |
| F02 | 72,226 | 217,768 / 73,846 | 51,620 / 22,226 | 84,346 | 147,692 → 103,240 | 122,444 → 92,078 | 42,452 | 220 / 270 / 0 |
| F10 | 8,750 | 25,649 / 9,803 | 6,071 / 3,732 | 9,638 | 19,606 → 12,142 | 16,277 → 10,136 | 4,441 | 286 / 204 / 0 |
| F11 | 8,312 | 24,295 / 9,254 | 5,790 / 3,464 | 8,708 | 18,508 → 11,580 | 15,307 → 9,546 | 4,051 | 299 / 191 / 0 |
| F12 | 7,509 | 20,207 / 7,021 | 5,286 / 1,735 | 6,627 | 14,042 → 10,572 | 11,031 → 8,580 | 3,426 | 203 / 287 / 0 |

Every search-count and lookup comparison was equal within arm. Mutation directions describe writes in the PRESENT path only, not costs of allocating or running the Python model. Native fused allocation, growth, compiled stack and time need a Stage B measurement. No reusable scratch comparison was run. No-reject steps remain in the table and may still stage records on success. Named RF58 K3,3, C5 and persistent tombstone witnesses retain separate raw steps. High-incidence stress above the bounded offline query size is a future cap/control case. The low-rejection and output-heavy cases cannot be treated as a runtime win from the write counts.

CV01–06, CV17–18 and CV23–24 are covered by the admitted traversal, typed fixtures, original input IDs and/or independent incident checks. CV07–14 and CV19–22 exercise new and old missing commitments, exact and exceeded budgets, first-failure order and typed edges. CV15–16 and CV30 include injected existing PRESENT states. CV25–28 inspect mixed MISSING/PRESENT paths, siblings, nested branches and restoration; retry after native transaction faults remains a Stage B obligation. CV29 covers remaining budget boundaries in the model and a checked-size counterfactual; machine arithmetic and stack behavior remain native obligations. The isolated ledger tested 189 input states, including 117 with injected PRESENT commitments. It recorded 39 detected negative controls, including isolated transition transformations and contract counterfactuals. In addition, N33/N34/N35/N39 were exercised in traversal/output checks using the inherited mutations and fresh M0 matched positives. Non-triggering attempts remain in the ledger. No compiled fused mutants were run. Contract counterfactuals for arithmetic, resource, reporting and failed publication do not certify native runtime behavior.

**Decision.** The observed opportunity supports a native trial of combined FCM-1/2, with local bounded staging and FCM-3 deferred. Reject standby precheck plus repeat lookup. Legacy is the proposed default and the current production behavior. Native runtime benefit was not measured.
