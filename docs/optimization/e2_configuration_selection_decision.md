# RF67 configuration selection decision

The selection rule was registered before native timing. It requires complete, active and matched arms, at least 10% median improvement in both stream and wall time, at least 80% paired direction agreement and at most 25% median RSS increase. An alternative can displace C1 only after benefit on at least half the confirmation and holdout workloads, with no confirmed regression or completion loss. Sub-millisecond baseline streams and incomplete or unbound references yield inconclusive comparisons.

The two highest-ranked qualifying development alternatives are sealed together with B0 and C1 before opening the held-out workload runs. Fresh confirmation and holdout use those same exact configurations. T3, offline counts, NewSP subsampling and prior RF63 timing do not enter the selection rule. Pareto membership is reported per workload for complete and comparator-bound arms with stream, wall and RSS measurements.

B0 remains the frozen baseline. C1 retains its previous standalone qualification as a reference during this study. A worldwide optimum, IF-4 admission of new arms and any real E1/E2 parity claim require independent evidence.

## Completion signal on public-source data

On `newsp-development-2`, both ORDER-C finalists completed all 15 screening and confirmation repetitions, while B0 and C1 timed out on all 15. B0 did not provide a complete output set for this input. Checking that each returned occurrence was valid cannot establish completeness for the empty output on this sample. This is a repeatable completion signal under the common envelope, with no valid numerical speedup. On the four NewSP holdout samples, all four finalists completed all ten repetitions. These sampled partitions share a public parent dataset. Target team data remains a separate qualification gap.

## Sealed screening decision and native validation

Screening sealed B0, C1, C3 and C6.

- screen, C3 versus C1. BENEFICIAL 3, INCONCLUSIVE 21.
- screen, C6 versus C1. BENEFICIAL 2, INCONCLUSIVE 22.
- confirm, C3 versus C1. BENEFICIAL 1, INCONCLUSIVE 7.
- confirm, C6 versus C1. BENEFICIAL 1, INCONCLUSIVE 7.
- holdout, C3 versus C1. BENEFICIAL 2, INCONCLUSIVE 13, REGRESSION 1.
- holdout, C6 versus C1. BENEFICIAL 2, INCONCLUSIVE 13, REGRESSION 1.

**Recommendation `KEEP_C1`**.
- C3 had 0 confirmation/holdout repetitions with C1 complete and the alternative absent, censored or inactive.
- C6 had 0 confirmation/holdout repetitions with C1 complete and the alternative absent, censored or inactive.

No universal winner met the preregistered replacement criteria. C1 remains the only independently qualified freeze reference. This study does not establish C1 as fastest on every workload or on the team's target deployment.

| Scope | Case | Arm | Median paired stream ratio | Median paired wall ratio |
|---|---|---|---:|---:|
| confirm | hub-scale | C3 | 0.137 | 0.500 |
| confirm | hub-scale | C6 | 0.128 | 0.499 |
| holdout | synth-holdout-02 | C3 | 0.015 | 0.105 |
| holdout | synth-holdout-08 | C3 | 0.023 | 0.124 |
| holdout | synth-holdout-02 | C6 | 0.015 | 0.105 |
| holdout | synth-holdout-08 | C6 | 0.021 | 0.124 |

On synthetic holdout `synth-holdout-03`, the stream ratios were 4.391 for C3 and 4.330 for C6. Both measured wall ratios were about 2.00. Preserve that adverse case alongside the scoped wins. C3 remains an ordering-only candidate for a future targeted hub evaluation. C6 adds FCM without demonstrating a broader win in this campaign.
