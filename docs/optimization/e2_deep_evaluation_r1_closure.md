# RF67-R1 evidence integrity closure

The reviewed RF67 candidate was `913618f09e22404932fffc002cae8e1dfa33cbe5`, tree `1ec2b722c69bcf59b05d66b0bb1f4da7876fbb21`, parent `95da0cfb0a6df47e8382a58ddbd51965b948303c`. Independent review 6171729800 held Draft PR #68 for three verification findings. The mutated copies did not establish corruption of an original measurement or a native search defect.

## Finding closure

| Finding | Red witness | Green rejection |
|---|---|---|
| FIND-01 | Screening ordinal 12, C1 on k33-adverse, wall multiplied by 100 | Realtime interval is inconsistent with outer wall |
| FIND-02A | Same report, requested NLF changed to residual | Requested NLF differs from the plan |
| FIND-02B | Same report, SUCCESS with PROVENANCE_ERROR and failure index 0 | Contradictory success-root failure metadata |
| FIND-03 | Development-check ordinal 385, B4 on NewSP development 2, repeated IDs in committed step 0 | Tuple injectivity violation |

The witness runner applies the exact review mutations at their identified ordinals and recomputes report bytes, length and hash when needed. It also checks each original report. The red run used the original checker. The green run used the R1 checker. See `red.jsonl` and `green.jsonl`.

## Timing sources and limits

The recorded outer wall is the Python monotonic elapsed interval. On the original path, `time.time_ns()` reads bracket it. The outer interval starts before opening the redirected log and ends after the subprocess wait and log close. GNU time measures the supervised invocation inside that interval and reports two decimal digits. JSON parsing, compression and Python verification follow the recorded outer interval. Native steady-clock macro intervals cover parsing, initialization, streaming and reporting inside this process. The initialization subphases are nested inside initialization. Native T3 step totals are separately checked against the stream boundary.

For historical realtime-to-monotonic comparison, R1 allows 1 ms for call ordering and scheduling, plus 1,000 ppm for differential clock-rate adjustment. This rejects clock steps inconsistent with the paired interval and provides a bounded cross-check. GNU time allows 10 ms on the low side and 70 ms overhead on the high side, accounting for centisecond reporting, the timed wait polling interval up to 50 ms and an additional centisecond for launcher setup and close. Either discrepancy beyond its allowance stops evidence admission. GNU 0.00 is a valid display bucket. The original monotonic value remains the ranking input. Fresh receipts include versioned monotonic endpoints, with no inferred endpoints added to historical records.

The timing comparisons check types and finite values, realtime order, the external receipt, the native clock and disjoint macro intervals without counting nested initialization twice. Missing or inconsistent required receipts fail closed before selection and export. The boundaries establish consistency at the recorded resolution. They provide neither clock attestation nor nanosecond accuracy for short process timings.

## Native context

Frozen B0, base integration, accepted C1 and candidate reports all emit requested and effective NLF and neighbor, execution purpose, profiling status, configuration and resource metadata for the investigated workloads. Inactive Legacy sections for DM-B, frontier and FCM are absent by schema. An enabled section must match the requested arm, effective role, initialization status, fallback reason and the applicable work schedule. Loose defaults across all roles would conceal deletion of a required field. A successful root must have an empty error message, absence of first-failure metadata and a complete committed/delivered lifecycle.

The external envelope is 30 seconds, 1 GiB address space and 48 MiB per file. Native FULL has no additional wall or canonical work limit here. The applicable selector and FCM work guards are separate exact report bindings. Failure reports without a complete JSON receipt remain classified from their native or launcher evidence within those limits.

## Work-budget prefix

Every complete work-budget report is checked for identity, context, failure index, counts and full suffix. The validator replays only committed updates from the sealed input. On INSERT the checked snapshot is after the update, and on DELETE it is before the update. Injectivity guarantees that a changed data edge corresponds to at most one query relation. The validator requires that edge to match the typed query relation, with exactly k missing relations on the side where the edge is present. The other side therefore has k+1 missing relations. Event direction, typed vertices, coordinates, duplicate rejection and published counts are independently checked.

A failed step may count staged events as discarded. It has no committed tuples or digest. An unattempted suffix preserves the original update identities and has no committed result, failure or snapshot. T1 does not emit graph or codec snapshots. No graph state is synthesized as native output. Exact differential comparison is applied when a complete frozen reference is available. NewSP development 2 has no such reference, so the nonempty prefixes establish soundness within the report but leave completeness unavailable.

## Preserved science and reproduction

The preregistration, thresholds, schedules, resource limits, original ledgers, results, CSVs and 18 figures retain their original paths and checksums. Fresh focused runs exercise provenance and semantics separately from the original measurements. The `full` command replays the selected arms with the sealed historical reference/censor decisions. It is a fixed-schedule replay, and a fresh end-to-end re-selection was outside R1.

From the feature worktree set `E` to the original RF67 archive, `R` to the reviewer archive, and choose fresh output paths.

```bash
bash scripts/reproduce_rf67.sh review-witnesses "$E" NEW_GREEN_JSONL "$R"
bash scripts/reproduce_rf67.sh minimal "$E" NEW_MINIMAL
bash scripts/reproduce_rf67.sh focused "$E" NEW_FOCUSED correct correct-K2_k0
bash scripts/reproduce_rf67.sh focused "$E" NEW_PREFIX development-check newsp-development-2
bash scripts/reproduce_rf67.sh export "$E" NEW_EXPORT
```

For the red run, extract the original source separately with `git archive 913618f scripts shared/if3 | tar -x -C NEW_SOURCE` after creating `NEW_SOURCE`. Set `PYTHONPATH=NEW_SOURCE/scripts` and run `python3 -P -B scripts/rf67_review_witnesses.py "$E" "$R"` from the current worktree. Set an absolute path for `PYTHONPATH` if invoking from a different directory.

Production search, defaults, IF-4 admission and shared contracts are byte-equivalent to reviewed RF67. The candidate binary still denotes the integration plus sealed production patch. Frozen B0 and the RF65 binary and package remain pinned. Actual IF-2 data, real E1/E2 parity, Kaggle qualification, official authorization and freeze remain external decisions.

## Audit results

| Phase | Original obligations | Original launches | PASS | Resource-limited | Timeout | Precheck-censored |
|---|---:|---:|---:|---:|---:|---:|
| Correct | 727 | 727 | 727 | 0 | 0 | 0 |
| Development check | 408 | 408 | 335 | 55 | 18 | 0 |
| Screen | 2,040 | 1,865 | 1,675 | 100 | 90 | 175 |
| Confirm | 320 | 280 | 260 | 0 | 20 | 40 |
| Holdout check | 64 | 64 | 55 | 6 | 3 | 0 |
| Holdout | 640 | 580 | 550 | 0 | 30 | 60 |
| IF-3 | 42 | 42 | 42 | 0 | 0 | 0 |
| Profile | 84 | 84 | 84 | 0 | 0 | 0 |
| Preservation | 42 | 42 | 42 | 0 | 0 | 0 |
| Total | 4,367 | 4,092 | 3,770 | 161 | 161 | 275 |

The per-phase PASS expectations and original ledger sum to 3,770. The R1 request's separate aggregate of 3,775 differs by five. No original execution status was altered.

All main-ledger timing receipts were present and consistent. There were 828 GNU time displays of 0.00 s. No recorded host block failed the original host eligibility test. The full ranking protocol still excludes undersized streams, incomplete runs and unavailable reference pairs for the original reasons. R1 timing integrity adds zero exclusions.

| Delta in ns | Min | Median | P95 | P99 | Max |
|---|---:|---:|---:|---:|---:|
| Wall minus realtime interval | −49,393 | −2,829 | −2,276 | −2,116 | −1,819 |
| Wall minus GNU elapsed | 1,749,064 | 15,794,287.5 | 45,236,382.85 | 55,215,749.16 | 59,113,932 |

The per-phase distributions and largest absolute discrepancies are available in `reconciliation.json`. The 139 superseded original launches were checked for receipt consistency separately. The two continuation ledgers reuse previous launches and do not add a second execution count for those ordinals.

There were 60 zero-prefix work-budget reports and 12 reports with 32 committed steps. The latter contribute 384 independently checked committed steps, with no emitted events in those reported prefixes and no complete B0 reference. The 275 excluded keys bind to original SIGXFSZ and 48 MiB file receipts. The original and repaired successful cases and control outcomes are reported separately.

The fresh focused replay launched 111 processes. Results were 106 PASS, three TIMEOUT and two expected work-budget failures with 32 committed steps. All six focused ledgers passed audit under the current checker. They cover original mode preservation, C1, C3, C6, C7/C8, T1, T2, T3 and a committed-prefix resource failure.

## Recomputed decision

Screening selected B0, C1, C3 and C6 again. Each alternative confirmed a benefit on one of eight cases, with seven inconclusive. On held-out data each alternative had two benefits, thirteen inconclusive cases and one confirmed regression. Neither displaced C1. Confirmation on hub-scale gave stream ratios near 0.137 and 0.128 for C3 and C6. Holdout 02 gave roughly 0.015 for both, holdout 08 roughly 0.023 and 0.021, and adverse holdout 03 roughly 4.391 and 4.330. NewSP development 2 retained the 15/15 completion of both alternatives and 15/15 timeout of B0 and C1, with numerical speedup unavailable. `KEEP_C1` is the verified recommendation for the recorded experiment.
