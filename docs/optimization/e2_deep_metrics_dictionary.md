# RF67 data export dictionary

The CSVs use UTF-8 and preserve integral native nanoseconds. Empty cells record unavailable values, including ratios with zero denominators. Lists and nested dictionaries use JSON within a CSV field. Workload-level medians weight each completed repetition equally. Aggregate treatment and comparisons are documented with their respective populations.

| Export | Row identity | Content and unit |
|---|---|---|
| workload_catalog | case | Split, origin, graph and query sizes, typed label counts, degree percentiles, edge connectivity, k, automorphism and orbit counts, update counts and input SHA-256 |
| configuration_catalog | arm | Requested anchor/frontier/validation policies, NLF and neighbor flags |
| attempt_metrics | phase, case, arm, role, track, rep, digest | Sealed inputs and binary identity, launcher, host block metadata, effective mode, exit, native lifecycle counts, timers, counters, RSS and report hash |
| step_metrics | attempt and step_index | Input update identity and orientation, lifecycle, tuple counts, exposed step counters and T3 timers |
| rtt_metrics | attempt | Native `dm_b.*`, `frontier_order.*`, `candidate_validation.*` and `profile.*` counters |
| paired_comparisons | phase, case, baseline, arm, rep | Candidate/reference time and RSS ratios, reference/candidate speedup, logical reductions and eligibility |
| workload_summary | phase, case, arm | Count, minimum, median, mean, maximum, MAD, IQR, completion and throughput |
| interaction_analysis | phase, case, rep, interaction, metric | Log factorial contrast and descriptive threshold category |
| stratum_summary | phase, arm, axis, value | Equal-workload pools and decision counts per grouping |
| resource_failures | attempt | Explicit non-PASS outcomes and retained receipts |
| configuration_selection | candidate | Confirmation and holdout decisions, completion and rule outcomes |
| profile_latency | case, arm | T3 observed step timer distribution, linear interpolated percentiles, sample size |
| if3_pairs | case, rep | Matched T2 C1 digest-on/digest-off ratios |

`macro_timing.streaming_loop_wall_ns` is the harness streaming loop, measured before file delivery. Outer `wall_ns` includes process launch, initialization, streaming, report creation and delivery under the external launcher. RSS is the launcher-observed peak in KiB and the process address-space ceiling is in bytes. Throughput divides completed updates by the measured stream interval and is absent for incomplete runs. The `profile.*` names retain native timing boundaries and are separate T3 observations. Timers can be nested and should not be summed across parent and child. T1 has full ordered tuple output with native IF-3 disabled. T2 measures current C1's IF-3 overhead. T3 timers cannot be used to rank T1 arms. No actual allocation trace or hardware counters were collected.

`planned` counts sealed obligations. `launched` counts subprocess receipts. `precheck_output_censored` counts planned keys excluded under the pre-timing file-cap rule and bound to a previous report. It does not count those keys as fresh launches. An envelope completion proportion based on planned coverage keeps these exclusions in the denominator. Use completed divided by launched only when reporting observed launch completion, and carry the unlaunched count separately.

Outer `wall_ns` is stored in nanoseconds without implying nanosecond timer accuracy. Python's wrapper waits in polling intervals on this host. Compare `time_wall_s` (GNU time, centisecond precision) and the independent native streaming macro when interpreting small wall differences.

The additional `arm_summary.csv` reports descriptive arm medians and the number of eligible workloads per metric. Use the common-population table in the report for side-by-side descriptive totals. `pareto.csv` computes per-workload, comparator-bound dominance using stream, wall and peak RSS. `profile_attribution.csv` provides nested time ratios. `profile_latency_strata.csv` separates update operation and output-count buckets. `c1_preservation_pairs.csv` captures paired current versus accepted C1 performance outside selection.
