# RF67 configuration interactions

The causal pairs change one requested factor at a time and compare only completed active arms with the same input, repetition, output and resource policy. The four-arm log contrast in `interaction_analysis.csv` measures deviations from the multiplicative expectation. Contrasts below −0.1 and above +0.1 are descriptive. Statistical significance is outside the scope of those labels. A zero-work arm has no log contrast for that metric.

## Historical RF63 reconstruction

The re-analysis verified the 24-workload, 757-update corpus with 936 consolidated obligations and 408 workload comparisons. Forty-five comparisons were beneficial in scope, 363 inconclusive and none crossed the registered consistent-regression criterion. The observed launch count was 964, including the interrupted receipt that was outside the 963-launch ledger. `rf63-derived/workloads.csv`, `rf63-derived/interactions.csv` and `rf63-derived/witnesses.tsv` retain the detailed populations.

- In K3,3, B1 launched 36 anchors and visited 9,258 DFS states. C1 launched two anchors and visited 541 states while emitting 1,728 events. C3 reduced DFS to 360 and evaluations to 1,002. The stream medians of C1 and C3 were about 1.51 ms and 1.43 ms.
- In the single-label hub, C1 and C3 both visited 1,056 states. C3 reduced evaluations from 54,432 to 2,208 and lookups from 108,384 to 3,936. The 4,096-vertex hub showed 153,984 to 384 candidate evaluations, with identical DFS counts. Those examples isolate a reduction in local fanout.
- In the rare typed hub, Static reduced both DFS and candidates. Its DFS count was 480 compared with 576 at C1 and C3. Its 77,952 candidate evaluations were close to C3's 78,240. The choice of frontier changed which labels were tested early.
- In C5 MISSING deferral, C2 visited 20 states and evaluated 91 candidates, down from 24 and 116 at C1. The matched stream medians were below a tenth of a millisecond. This structural difference did not establish an operational benefit.
- FCM retained identical emitted occurrences and visitation in the admitted fixed-order comparisons. The historical F10 observer measured 2,500 to 1,132 mapping writes and 2,286 to 1,052 commitment undos. Its runtime verdict was INCONCLUSIVE, with allocator calls NOT_COLLECTED.

The historical FCM observer also bounds the overlap between early selector choices and speculative mutation. With DM-B Legacy, 684 incident rejections corresponded to 1,368 avoided mapping writes. With DM-B and ORDER-C, 67 rejections corresponded to 134 avoided writes on the same observed suite. This is evidence of reduced opportunity for FCM after ORDER-C on those fixtures. It does not determine the direction of a runtime interaction.

## RF67 development precheck structure

Nineteen development cases had completed, B0-bound outputs in each displayed comparison. These are single precheck executions used for deterministic counters. They are outside primary runtime ranking.

| Pair | DFS down / unchanged / up | Candidates down / unchanged / up | Typed lookups down / unchanged / up |
|---|---:|---:|---:|
| B1 → C1 | 9 / 10 / 0 | 9 / 10 / 0 | 9 / 10 / 0 |
| C1 → C2 | 6 / 13 / 0 | 6 / 13 / 0 | 6 / 13 / 0 |
| C1 → C3 | 4 / 14 / 1 | 13 / 6 / 0 | 13 / 5 / 1 |
| C3 → C7 | 2 / 15 / 2 | 1 / 7 / 11 | 2 / 6 / 11 |
| C6 → C8 | 2 / 15 / 2 | 1 / 7 / 11 | 2 / 6 / 11 |

The H3 opportunity gate allowed a native trial because modeled degree work also qualified. In native development prechecks, falling back to static choice for a small eligible set frequently led to more candidate evaluations than ORDER-C. The effect persisted with FCM. Whether selector savings repay the increased candidate work requires the separate paired runtime results. Every counted change is attached to the same complete output. The five excluded workloads did not have the required complete reference and comparison. See `development-precheck-structural.csv`.

## Native matched screening

| Pair | Beneficial | Regression | Inconclusive | Median per-case stream ratio | Median per-case wall ratio |
|---|---:|---:|---:|---:|---:|
| B1 → C1 | 3 | 0 | 21 | 0.932 | 1 |
| C1 → C2 | 0 | 0 | 24 | 0.991 | 0.999 |
| C1 → C3 | 3 | 0 | 21 | 0.788 | 1 |
| C1 → C4 | 0 | 0 | 24 | 0.988 | 1 |
| C2 → C5 | 0 | 0 | 24 | 0.982 | 1 |
| C3 → C6 | 0 | 0 | 24 | 0.995 | 1 |
| C1 → C7 | 0 | 0 | 24 | 0.88 | 1 |
| C2 → C7 | 0 | 0 | 24 | 0.997 | 1 |
| C3 → C7 | 0 | 3 | 21 | 1.28 | 1 |
| C5 → C8 | 0 | 0 | 24 | 0.985 | 1 |
| C6 → C8 | 0 | 2 | 22 | 1.27 | 1 |
| C7 → C8 | 0 | 0 | 24 | 0.961 | 1 |

Median ratios above are descriptive across workloads with at least one comparable pair. The benefit and regression classifications require every registered pair. See `comparison_classification.csv` for directions, individual coverage and strata.

| Runtime interaction | Median contrast < −0.1 | Within ±0.1 | > +0.1 |
|---|---:|---:|---:|
| dm-b-fcm | 3 | 13 | 3 |
| dm-b-order-c | 5 | 9 | 5 |
| dm-b-order-h | 4 | 12 | 3 |
| dm-b-static | 5 | 11 | 3 |
| order-c-fcm | 4 | 9 | 6 |
| order-h-fcm | 4 | 12 | 3 |
| static-fcm | 3 | 14 | 2 |
