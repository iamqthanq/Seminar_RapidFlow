# RF67 bottleneck analysis

## Historical attribution verified before RF67 timing

| RF63 fixture | C1 neighbor retrieval / search | C1 neighbor retrieval / outer wall | C3 neighbor retrieval / outer wall |
|---|---:|---:|---:|
| Single-label hub | 19.01% | 4.71% | 0.46% |
| Rare typed hub | 54.33% | 8.72% | 5.57% |
| Hub scale, 4,096 vertices | 65.50% | 10.70% | 0.03% |
| K3,3 adverse | 4.86% | 0.50% | 0.70% |
| C5 MISSING deferral | 12.66% | 0.08% | 0.30% |
| K4 output-heavy | 8.05% | 0.05% | 0.03% |

These values reproduce RF63’s per-workload profile medians. Search and outer wall are different timer boundaries. The hub-scale C1 outer fraction gives an optimistic upper bound of about 1.12× if that whole measured interval vanished and every other cost stayed constant. C3 already avoids most of that workload's candidate probes. The equivalent C3 upper bound is about 1.0003×. Neither bound predicts the speed of a changed implementation.

The rare typed hub provides a reason to preserve selective-view diagnostics. It produced zero events, and Static lowered candidates from 116,640 to 77,952, with 78816 typed edge lookups from a C1 baseline of 117,600. These counts describe a choice of frontier, and do not measure the cost of maintaining a label index.

## Cost boundaries

- Harness input parsing and initialization precede the stream. The initialization aggregate contains graph, query and engine preparations. Those components must not be added to it.
- Search includes the timed neighbor retrieval interval. Profiled degree-row scans, score comparisons and Hybrid branch counters explain where selector work occurs, without identifying exclusive per-phase wall time.
- Native tuple sink time covers one composite path. It cannot separate witness reconstruction, uniqueness checks, staging and serialization. Report volume provides an independent measure of required output pressure.
- Macro reporting time and outer wall capture different work. An extreme file or wall limit remains a completion result. A partial output supplies no speedup observation.
- A1 scratch, rank and FCM staging are logical payload. Process peak RSS includes caching, host runtime, parser and reporting. Neither number measures individual allocator calls.

## RTT-06 and RTT-07 opportunity bounds

The verified RF63 S2 observer contributed 42 complete trace rows. Across those configured executions, 168 BFS builds scanned 1,734 neighbor entries and rejected 12 of 2,998 admitted candidates. The rejects avoided 12 incident lookups and zero accepted extensions. Three no-match records had no complete trace denominator. These counts come from RF63 diagnostics and do not establish a descendant-tree bound on a new population. S2 remains `NO_GO_CURRENT_SCOPE` in the observed scope.

Selective views remain `DEFER`. Evidence supports a typed rare-label opportunity, with no index maintenance or direct selective retrieval experiment. A list filtered after neighbor materialization still pays that materialization cost. RTT-07 remains `DEFER` unless a target deployment shows material outer-wall cost even after credible selector choices. Current and historical evidence distinguish a hot callback from the total process and leave physical copying, sorting and allocation attribution open.

The RF63 rare-typed C4 observer recorded 480 joint vertex/edge-label-compatible entries out of 116,640 returned entries (0.41%). All 480 calls were modeled dirty. The model counted 116,160 base-row and 480 overlay entries, including authoritative visibility checks. C5 returned 77,952 entries with 384 joint-compatible (0.49%). These are qualified historical observer counts for specific arms. They do not measure copy/sort time, hardware cache behavior or the lifetime cost of a clean-row borrowing API. A clean-only borrowing proposal misses this observed hotspot.

## Fresh native profiling

| Case | C1 neighbor/search | C1 neighbor/stream | C1 neighbor/wall | C1 tuple sink/stream |
|---|---:|---:|---:|---:|
| hub-single | 18.38% | 17.83% | 5.62% | 0.15% |
| hub-rare-typed | 48.41% | 47.24% | 12.98% | 0.03% |
| k4-output-heavy | 5.30% | 3.76% | 0.03% | 3.40% |
| c5-adverse | 15.19% | 12.12% | 0.10% | 3.35% |
| synth-development-03 | 44.62% | 42.22% | 8.04% | 0.07% |
| synth-development-05 | 39.43% | 36.29% | 0.19% | 0.22% |
| synth-development-07 | 28.85% | 8.76% | 0.13% | 0.97% |

The 21 completed T2 C1 on/off pairs had median stream ratio 0.994 and median outer-wall ratio 1.000. These diagnostic ratios aggregate per-pair observations and do not enter the primary ranking.

The 21 C1 preservation pairs had median candidate/accepted stream ratio 0.984 and outer-wall ratio 0.999. This is a small three-repetition comparison per stratum. It cannot exclude smaller overhead on untested workloads.

Among these seven C1 diagnostic cases, the largest observed retrieval share of outer wall was 12.98% for the rare typed hub. Under the optimistic assumption of removing that entire interval, the corresponding wall-time ceiling would be about 1.15×. Most observed strata have much smaller wall shares. Search ordering has a demonstrated effect on hub work without a new storage mechanism. For now, leave RTT-07 deferred and record parsing, selector and output costs separately if actual team data later changes the priority.
