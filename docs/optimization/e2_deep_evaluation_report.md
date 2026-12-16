# RF67 deep configuration evaluation

## Scope

RF67 compares existing E2 matchers and one bounded native Hybrid selector using the same ordered occurrence contract. The research recommendation is a configuration decision for the evaluated scope. Any change to an official admission or freeze requires a separate manager decision.

## Executive summary

Keep C1 DM-B Legacy as the proposed freeze reference for manager review. RF67 did not establish a universal performance winner. ORDER-C alone and ORDER-C plus FCM showed repeatable improvements on specific hub or synthetic workloads and a confirmed held-out regression. H3 passed its offline gate and native correctness, then missed the screening selection threshold. Its full combination with DM-B and FCM was tested as C8. The results support scoped research alternatives and leave real IF-2 target data and real E1/E2 qualification open.

## Historical evidence

RF63 and RF65 retain their scopes. RF63 establishes strong anchor-search reduction on symmetric queries and useful ORDER-C behavior on two hub witnesses. Its 408 comparisons included 45 beneficial and 363 inconclusive observations. RF65 supplies the accepted standalone C1, IF-3 and fixture-only IF-4/IF-5 evidence. RF67 rechecked historical manifests, reconstructed RF63 derived evidence, and retained frozen Bare M2 V2 and the RF65 release artifacts.

## Native configurations

The primary matrix uses B0 (frozen Bare M2 V2) plus 16 candidate arms. B1–B8 use Legacy anchors and C1–C8 use DM-B. Within each row family the suffixes 1–8 represent Legacy/Legacy, Static/Legacy, ORDER-C/Legacy, Legacy/Fused, Static/Fused, ORDER-C/Fused, ORDER-H/Legacy and ORDER-H/Fused. Every arm uses NLF None and Legacy neighbors. C1 from RF65 is a preservation comparator outside the 17-arm matrix.

H3 alone met the offline trial gate. The independent replay reconstructed the descendant tree for each selector. Native H3 uses Static on one or two eligible edges and A1 degree followed by Static rank on three or more. It is opt-in, preserves candidate and MISSING rules, and remains inadmissible to bound IF-4. [Offline evaluation](e2_hybrid_offline_evaluation.md) · [Native validation](e2_hybrid_native_validation.md)

## Workload and methodological design

There are 24 development cases and 16 native held-out cases. Development includes six accepted RF63 fixtures, fourteen new synthetic workloads and four public NewSP samples. Holdout includes twelve new synthetic workloads and four NewSP samples on the other induced partition. The NewSP check verifies source graph and stream bytes. It uses exact seeded, legal insertion prefixes on the induced samples. No IF-2 handoff or production namespace was supplied or inferred. The samples share one public parent dataset and cannot establish target-dataset generalization.

The performance catalogue spans 4 to 100,000 data vertices, 3 to 10 query vertices and 2 to 10,000 updates. It uses exact and approximate queries, both low and high symmetry, skewed hubs and local density, typed and single-label relations, absence of events, high-output streams, and seeded insert/delete churn. The synthetic size and stream changes are stratified coverage. Many cases change several axes together, which limits causal scaling curves.

The reference and all candidate arms use the same output and launcher in T1. T2 pairs the current C1 with and without IF-3 under performance purpose to keep PROFILE_OFF. T3 is separate PROFILE_ON with IF-3 and can diagnose nested costs. Actual allocations, exclusive phase timings and hardware cycles/cache misses require separate representative instrumentation. The local kernel did not provide usable perf collection.

The plan uses seeded arm assignment with rotation and reversal across blocks, fresh serialized process executions, one common 30 s / 1 GiB per-process envelope and a 48 MiB per-file ceiling. No warmups enter T1. The process wall limit includes result delivery. The OS address-space ceiling does not measure RSS or simultaneous multi-process RAM. The process-wide and native boundaries are documented in the metrics dictionary. Host load and available RAM were recorded at block boundaries while other workstreams remained free to run. Below a 1 ms C1 stream or with an unbound reference, the corresponding ranking is inconclusive.

Independent M0 and native transaction/fault controls gate the bounded correctness cases. Larger prechecks validate individual emitted tuples against typed D-R and authoritative snapshots and compare complete tuple sets with frozen B0 where B0 completes. Resource-censored cases retain their failure receipts and lack a completeness comparator where applicable. No censored observation is assigned the timeout as elapsed successful runtime.

## Limits and next gates

The package and fixed official admission remain tied to the RF65 candidate. A non-C1 contender would need further qualification for bound IF-4. Even C1 requires actual registered E1/E2 cases, E1 pair parity under the common report schema, resources of the actual harness and target environment validation before official measurements. NewSP samples and synthetic data do not stand in for actual team data.

## Reproduction entry points

Run from the RF67 worktree with the external evidence path in `E`. Use new output directories outside the sealed evidence root. `minimal` audits archived reports and regenerates tables. `focused`, `screening`, `confirmation`, `holdout` and `full` start fresh native processes. Replaying the sealed campaign uses the original development-selected arms and archived reference receipts for the same workload identities. Recomputed timings will vary.

```bash
bash scripts/reproduce_rf67.sh minimal "$E" NEW_MINIMAL
bash scripts/reproduce_rf67.sh focused "$E" NEW_FOCUSED correct correct-K2_k0
bash scripts/reproduce_rf67.sh hybrid "$E" NEW_OFFLINE
bash scripts/reproduce_rf67.sh screening "$E" NEW_SCREEN
bash scripts/reproduce_rf67.sh confirmation "$E" NEW_CONFIRM
bash scripts/reproduce_rf67.sh holdout "$E" NEW_HOLDOUT
bash scripts/reproduce_rf67.sh full "$E" NEW_FULL
bash scripts/reproduce_rf67.sh export "$E" NEW_EXPORT
```

The separate `build` workflow takes the path of the approved CMake executable. `native-controls` takes the original verified RF65 evidence root. The source diff pin is checked before each workflow. Binary and input identity pins point to their original local storage locations.

The external nanosecond receipt surrounds Python's timed wait on the launcher. On this interpreter the wait polls with increasing intervals, producing visible plateaus around short process boundaries. GNU time receipts supply a separate centisecond-resolution cross-check. Neither is a high-resolution child-only wall measurement for small cases. The preregistered stream threshold still applies, and wall evidence on a plateau has limited ability to distinguish arms. Throughput uses the native stream timer. Independent reproduction should anticipate ordinary timing deviations.

The screening and precheck drivers preserved their earlier ledgers after corrections to operation-alias and resource-receipt classification. The screening runner resumed from the first unattempted record. In T2, the first attempt showed that the native diagnostic purpose activates profiling even without the profile flag. The entire on/off track was rerun under explicit performance purpose, with both legs PROFILE_OFF. That correction only affects T2.

The largest data graph (100,000 vertices) and the longest stream (10,000 updates) are distinct workloads. For the single-label (k>0) development stressors, all four eventual finalists failed to complete `synth-development-02`, `-04`, `-06` and `-10` in screening. A separate 10,000-update case, `synth-development-13`, completed. The censored cases exhibit output pressure, address-space pressure or bounded selector/search work. Graph scale or stream length alone does not explain completion.

## Primary screening results

Median workload observations over the **same 19 complete, comparator-bound workloads** for each arm. Each workload contributes its median across five repetitions. Completion uses the full 24-workload schedule per arm. These statistics describe the screened population and do not rank heterogeneous unpaired work.

| Arm | DFS | Candidates | Lookups | Stream ms | Wall ms | RSS MiB | Updates/s | Completed / planned |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| B0 | 720 | 2.85e+04 | 5.94e+04 | 6.2 | 64.2 | 15.8 | 2.34e+04 | 95/120 |
| B1 | 720 | 2.85e+04 | 5.94e+04 | 5.73 | 64.2 | 15.9 | 2.38e+04 | 95/120 |
| B2 | 720 | 2.8e+04 | 5.92e+04 | 5.74 | 64.3 | 15.9 | 2.6e+04 | 100/120 |
| B3 | 720 | 1.2e+03 | 3.6e+03 | 2.18 | 64.1 | 15.9 | 3.25e+04 | 100/120 |
| B4 | 720 | 2.85e+04 | 5.94e+04 | 5.46 | 64.2 | 15.9 | 2.24e+04 | 95/120 |
| B5 | 720 | 2.8e+04 | 5.92e+04 | 5.9 | 64.1 | 15.9 | 2.4e+04 | 100/120 |
| B6 | 720 | 1.2e+03 | 3.6e+03 | 2.19 | 64.2 | 15.9 | 3.27e+04 | 100/120 |
| B7 | 720 | 2.62e+04 | 5.07e+04 | 5.45 | 64.2 | 15.9 | 1.97e+04 | 100/120 |
| B8 | 720 | 2.62e+04 | 5.07e+04 | 5.33 | 64.1 | 15.9 | 1.98e+04 | 100/120 |
| C1 | 576 | 2.62e+04 | 2.71e+04 | 2.37 | 64.2 | 15.9 | 3.16e+04 | 95/120 |
| C2 | 491 | 2.62e+04 | 2.71e+04 | 2.49 | 64.2 | 15.9 | 3.15e+04 | 100/120 |
| C3 | 576 | 1.2e+03 | 2.1e+03 | 1.72 | 64.1 | 15.9 | 4.48e+04 | 100/120 |
| C4 | 576 | 2.62e+04 | 2.71e+04 | 2.64 | 64.1 | 15.9 | 3.6e+04 | 95/120 |
| C5 | 491 | 2.62e+04 | 2.71e+04 | 2.65 | 64.2 | 15.9 | 3.59e+04 | 100/120 |
| C6 | 576 | 1.2e+03 | 2.1e+03 | 1.95 | 64.2 | 16 | 4.53e+04 | 100/120 |
| C7 | 576 | 2.12e+04 | 2.71e+04 | 2.38 | 64.2 | 15.9 | 3.5e+04 | 100/120 |
| C8 | 576 | 2.12e+04 | 2.71e+04 | 2.24 | 64.2 | 15.9 | 3.55e+04 | 100/120 |

`exports/workload_summary.csv` and `exports/attempt_metrics.csv` retain every workload and repetition. The following accounting excludes inherited RF63 and RF65 launches.

| Scope | Obligations | Launched | Outcomes |
|---|---:|---:|---|
| correct | 727 | 727 | PASS 727 |
| development-check | 408 | 408 | PASS 335, RESOURCE_LIMITED 55, TIMEOUT 18 |
| screen | 2,040 | 1,865 | PASS 1,675, PRECHECK_OUTPUT_CENSORED 175, TIMEOUT 90, RESOURCE_LIMITED 100 |
| confirm | 320 | 280 | PASS 260, PRECHECK_OUTPUT_CENSORED 40, TIMEOUT 20 |
| holdout-check | 64 | 64 | PASS 55, TIMEOUT 3, RESOURCE_LIMITED 6 |
| holdout | 640 | 580 | PASS 550, TIMEOUT 30, PRECHECK_OUTPUT_CENSORED 60 |
| if3 | 42 | 42 | PASS 42 |
| profile | 84 | 84 | PASS 84 |
| preservation | 42 | 42 | PASS 42 |
| Main ledger total | 4,367 | 4,092 | No warmups |

Separate diagnostic launch accounting includes 11 native controls (3 under ASan/UBSan), 30 focused-replay attempts, and 139 launches in superseded attempts (138 precheck and one T2). The two resumed ledgers retain previously launched receipts at the same ordinals, which are counted once. Total fresh native launches including these separately scoped runs were 4,272. No campaign timings were imported from RF63. Independent M0 covered 42 distinct bounded cases and 84 updates with 307 ENTERED and 307 EXITED occurrences across distinct workloads.

## RF67-R1 verification

The original timing and research tables above retain their original provenance. The [R1 closure](e2_deep_evaluation_r1_closure.md) records stricter timing, native-context and committed-prefix verification, the red/green reviewer witnesses and decision recomputation.
