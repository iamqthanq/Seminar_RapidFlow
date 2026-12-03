# RF63 E2 configuration consolidation

## Historical reconstruction

The accepted historical inventories overlap and are reported separately. RTT-01 certifies typed query anchor metadata. RTT-02 spends it on representative search and inverse-witness expansion. The RF52 R1 report records 76 focused workload rows and 558 attempts, including typed/sparse expansion, invalid DELETE recovery and fail-closed controls. RTT-03 and RTT-04 select alternate eligible frontier edges. RTT-05 preserves the chosen tree and reduces speculative branch state work. The prior-art review covers the anchor/search ideas inherited from RapidFlow and their adaptation to D-R. RF63 is native evidence and an engineering analysis; it provides no global novelty proof.

| RF58 historical mode | Anchors | DFS | Candidate evaluations | Extensions | Edge lookups | Events |
|---|---:|---:|---:|---:|---:|---:|
| F00 | 14,105 | 153,960 | 426,335 | 170,216 | 842,242 | 27,784 |
| F10 | 3,619 | 22,002 | 56,439 | 21,494 | 106,058 | 27,784 |
| F11 | 3,619 | 21,295 | 54,407 | 20,650 | 102,870 | 27,784 |
| F12 | 3,619 | 19,897 | 46,218 | 16,300 | 90,274 | 27,784 |

These totals reconstruct 1,595 legal RF58 workloads and 2,515 updates from archived attempts. RF60 R1 closes 1,761 workloads, 1,757 legal workloads, 2,857 legal updates, 11,052 PASS, 24 expected-rejection comparison rows and 34,985 attempts. The production source/build inputs are unchanged between the accepted candidate, R1 and integration. Historical rollback, retry, digest publication, postcommit delivery, caps and fallback observations remain accepted historical regression evidence rather than fresh RF63 attempts.

RF60 F10 mapping writes were 2,500→1,132, commitment undos 2,286→1,052, with 537 stage records and 51 of those on rejected paths. F12 observed 67 incident rejects in 550 extensions versus F10's 684 in 1,250. That suggests ordering can shrink FCM's opportunity without producing additive benefits. RF60 F10 stream and wall ratios were 0.989 and 1.002. The historical neighboring getter medians for F00/F10/F11/F12 were 20.61/13.76/11.86/11.00% of PROFILE_ON callback search time in ten matched historical fixtures. The ratios are independent per-workload timer divisions, not whole-program fractions. See the new archived recomputation under `history/`.

## Fresh diagnostic protocol and evidence

Frozen V2 and a clean integration Release build use the same workload bytes and explicit full ordered tuples. Within current configurations the same executable serves all seven arms. Frozen V2 keeps its original build identity. Different integration build paths are embedded in harness test strings, so clean binary SHA equality is not required. Current and frozen correctness reports bind the same graph and codec state under correctness purpose. The common PROFILE_OFF track checks exact per-step output, and current-only PROFILE_ON also checks independent IF-3 digest. Cross-selector comparisons canonicalize tuple-list order, preserving coordinates inside each tuple. Same anchor/selector traversal uses exact raw sequence across validation arms and profiling tracks.

The base plan seal is `3c40daaf25aefde71da2ba2ce22dd56a15a78cdd14c449b2ae95f1bce2a129b0`. Amendment 01 corrected the purpose of check rows when the first attempt series produced no graph/codec fields. Amendment 02 memoized independent digest over exact event sets and resumed the final three preregistered workloads before their primary timing. All earlier primary rounds are retained. The original attempts, interrupted correctness prefix, amended suffix, source and raw report bindings remain in separate archived paths.

The RF63 campaign ledgers record 24 initial failed native checks, 822 verified prefix launches and 117 continuation launches. This gives 963 ledger-recorded launches and 27 amendment launches outside the 936 consolidated attempts. The seal also retains one unindexed native receipt at `campaign-verified/0822`. Native produced its report before the driver was interrupted in oracle verification. Including that receipt gives 964 observed native executions and 28 executions outside consolidation. Both counts exclude the full and reduced observer runs (21 and 9), the reviewer's 195 focused launches and the 39 focused R1 launches.

See [protocol](e2_consolidation_protocol.md), [cost and timer definitions](e2_bottleneck_analysis.md) and [qualification gap](e2_next_optimization_gate.md).

The sealed matrix closes **24 workloads, 757 legal updates, 936/936 passing native attempts**, comprising 192 correctness runs, 576 common PROFILE_OFF samples and 168 IF-3 PROFILE_ON observations. Every one of the 15 historical diagnostic cases uses fresh exhaustive M0 and each of the nine larger cases uses independently reconstructed graph state, per-event checks and exact tuple-set differential to both legacy binaries. No native mismatch, missing key, duplicate attempt or censoring in the consolidated primary inventory. Typed int/string, Unicode, sparse IDs, reversed endpoints and both k strata are included. Larger differential cannot independently prove completeness of the reference. Negative controls detect missing rows/configurations/repetitions, binding or mode errors, missing reports, censored-as-complete, output/IF-3 errors and explicit oracle blocking.

R1 closes RF63-FIND-01 by deriving the expected inventory from the sealed plan for FULL and from caller-declared case IDs against that plan for FOCUSED. Both audit and analysis reject the review witness with 897 rows after removal of `irrelevant-no-match`. R1 reverified all 936 archived keys, provenance, and report bindings. Regenerated comparison, workload, interaction and aggregate summaries matched byte for byte.

Work counters below are sums over the same 24 workloads. Times and RSS are unweighted medians of the per-workload medians in the three balanced rounds. Preparation is harness initialization; stream is the common PROFILE_OFF loop. No ratio is derived by dividing aggregate medians.

| Arm | Anchors | DFS | Candidates | Edge lookups | Prep ms | Stream ms | Outer wall ms | RSS MiB |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B0 | 5,048 | 719,252 | 1,342,878 | 3,987,496 | 0.048 | 0.142 | 14.25 | 8.11 |
| B1 | 5,048 | 719,252 | 1,342,878 | 3,987,496 | 0.069 | 0.147 | 14.21 | 8.19 |
| C1 | 1,198 | 88,085 | 455,785 | 817,006 | 0.077 | 0.072 | 10.23 | 8.24 |
| C2 | 1,198 | 92,414 | 421,438 | 782,435 | 0.099 | 0.073 | 10.23 | 8.18 |
| C3 | 1,198 | 81,559 | 184,727 | 492,526 | 0.085 | 0.071 | 10.30 | 8.22 |
| C4 | 1,198 | 88,085 | 455,785 | 817,006 | 0.094 | 0.074 | 10.36 | 8.20 |
| C5 | 1,198 | 92,414 | 421,438 | 782,435 | 0.094 | 0.072 | 10.50 | 8.17 |
| C6 | 1,198 | 81,559 | 184,727 | 492,526 | 0.099 | 0.077 | 10.24 | 8.19 |

## Matched runtime and interaction

Of 408 workload/comparison evaluations, 45 meet the preregistered benefit margin and 363 remain inconclusive. None meets the symmetric regression rule. The 45 include overall comparisons to B0 and share the same native rounds. They are not independent wins. See `consolidated/summary.json` for each paired ratio, min/max/MAD, direction counts and censoring. `derived/workloads.json` separates graph, query, engine, report and stream fields. `derived/interactions.json` gives per-workload causal ablations with only one switch changed.

| Stratum / witness | Supported preference | Alternative or limitation |
|---|---|---|
| Symmetric approximate dense, dense K4 output, K3,3 adverse | C1 over B1 | C2/C3/C4–C6 do not establish additional benefit on these witnesses |
| Tombstone churn | C1 over B1 | 446,512 events in each arm. C1→C4 stream/wall ratios 1.133/1.112 do not clear the consistent paired regression rule |
| Single-label hub | C3 over C1 | Stream 0.194 and wall 0.610. C1 itself improves over B1 |
| 4,096-vertex planted hub | C3 over C1 | Stream 0.121 and wall 0.725. A synthetic local structure, not an automatic runtime policy |
| Rare typed hub | C2 over C1 | Stream 0.599 and wall 0.620; C1→C3 remains inconclusive under the pairing rule |
| Tiny, no-event and short asymmetric | Inconclusive | Overhead and timer resolution limit ranking. Keep simple mode for reference |

DM-B reduces the same 5,048 eligible anchor launches to 1,198 and leaves output volume unchanged. In C1, DFS decreases by about 88% on this population. Static after DM-B actually increases total DFS relative to C1, while reducing candidates and lookups. ORDER-C reduces candidates far more, but charges selector probes, scratch clearing and physical degree scans. FCM leaves every reported search count unchanged in each matched arm. Its payoff depends on the candidates the current selector exposes. Output-heavy comparisons still spend time expanding, validating, retaining and serializing each full mapping. The observed changes preserve that lower bound.

Optional preparation adds work for DM-B, frontier and FCM validation. The shortest runs cannot reliably amortize or resolve it. There is no stable fitted break-even update count. Within a stratum one may estimate optional prep difference divided by a stable positive per-update saving; these blocks do not justify extrapolating that ratio to an unrelated workload.

## Remaining costs and decision

| Cost | Measured contribution | Interpretation |
|---|---|---|
| Candidate discovery and search | C1 reduces DFS from 719,252 to 88,085 and evaluations from 1,342,878 to 455,785 compared with B1. C3 lowers evaluations further to 184,727 | Dominant avoidable structural work on this matrix. SELECTOR and FCM work units have different definitions. |
| Neighbor retrieval | C1 median 11.62% of PROFILE_ON search, 8.06% of stream, 0.08% of outer wall. In C1 hub-scale, 65.50% of search and 10.70% of outer wall | The ideal removal ceiling on that specific hub search is about 2.90× within search and 1.12× relative to the measured outer wall. Both are optimistic bounds on that observation, not expected RTT-07 gains. The median end-to-end opportunity is small. |
| Degree re-reads | In full C6 observer hub-single, 72,960 of 85,440 physically scanned entries are from repeated vertices within an update | An upper bound on A2's potential scan savings. Extra lookup, initialization and cache memory remain unmeasured. No change to the selector or graph lifecycle. |
| State work | FCM matches all observed search paths. Archived F10 state savings were large, but all 72 fresh within-selector timing comparisons are inconclusive | Retain as opt-in. No timing evidence motivates FCM-3. |
| Output and reporting | Tombstone-churn emits 446,512 events per arm. Preparation and startup dominate many small cases. Exclusive output/digest/allocation timings are unavailable | Attribution is incomplete. Replacing full output or removing duplicate checks would change the task. |

The isolated observer is linked separately and compares exact normalized reports against the clean Release binary before any counter is used. Sixteen of 21 state-trace attempts qualified; five timed out because the instrumented trace was expensive. These are observer censors and do not affect the 936 primary/check/profile attempts. The separate reduced observer measures row and degree counters only. In the nine reduced-observer attempts, six qualified and three hub-scale runs hit a 32 MiB per-file cap. The primary hub-scale rows are unaffected. In hub-single C4/C5 all 864 retrieved rows were modeled dirty. In churn C4, 17,390/24,034 rows were clean, but only 52,397/97,595 returned entries were in those rows. This distinction matters for borrowable work. All degree/adjacency bytes are logical or modeled where labeled. Actual allocator calls, exclusive copies/sort timings and exclusive graph mutation attribution are NOT_COLLECTED.

The historical S2 screen reproduced 8/0/4 rejects across 1,250/1,198/550 admitted candidates with zero accepted descents removed, 56 BFS builds and 578 adjacency scans per arm. This can avoid only 8/0/4 historical incident lookups on the traced paths. In the new full traces that qualified, C4/C5/C6 respectively screened 3,611/3,467/4,013 candidates and rejected none. They require modeled 40,236/40,236/52,332 BFS adjacency scans, on different successfully traced populations. These are offline counterfactuals, not native S2 runtime. Descendant savings are not inferred. Full-logger censors constrain the conclusion on tombstone-churn and two single-label hub arms.

On the rare typed hub, C4 observed 480 jointly compatible candidates out of 116,640 evaluated. On dense single-label or K3,3 witnesses the same typed filter retains the entire neighbor list before injectivity. A selective view may help a label-selective workload when it avoids both materialization and rejected probes. This synthetic result does not pay for a general persistent index, and stage admission remains unchanged.

Recommend C1 as the qualification reference, retain optional ordering/FCM modes and stop additional optimization for now. The structural engine is already substantially leaner; scoped synthetic wins do not justify another default or increasing maintenance and correctness surface. See the [decision matrix](e2_next_optimization_gate.md) for IF-4 qualification gaps and evidence conditions for revisiting each direction.

## Reproduce

From the RF63 worktree use `bash scripts/reproduce_e2_consolidation.sh minimal EVIDENCE NEW_OUTPUT` for seals, exact coverage and summary regeneration. For a focused workflow use `bash scripts/reproduce_e2_consolidation.sh focused EVIDENCE NEW_OUTPUT diamond-short` with explicit case IDs. For the full workflow use `bash scripts/reproduce_e2_consolidation.sh full EVIDENCE NEW_OUTPUT`. Both fresh workflows use the same sealed inputs and binary identities. The full command is supplied for reproduction and does not imply bit-identical fresh timings. The evidence archive contains exact commands, seed, amendments, raw reports, timed attempts, host snapshots, standalone observer patches and both old/new ledgers.

The clean build and the archived accepted source agree on 105 matched correctness reports across all 15 W-B cases and seven current arms for tuple sequence, graph/codec state and deterministic counters. The explicit-output check omits the archived independent digest field, which is verified separately in the current IF-3 profile track. Build identities and the matched archive comparison are recorded under `identity/` and `history/rebuild-parity.json`.
