# RF60 RTT-05B-R1 evidence closure

B60-FIND-01 identified a gap in the original differential inventory. The driver constructed M0 before entering the comparison ledger. Manifest index 1760, hub-long, reached that construction with 10 data vertices, 4 query vertices, k=0 and 16 updates. The shared default cap of 8 data vertices raised `ResourceLimitError` before a row or native attempt was recorded. The original work file exists and its sealed bytes are retained. The independent reviewer subsequently executed 19 native executions across six comparisons and confirmed parity; those executions are distinct from contributor R1 evidence.

The repaired driver uses an explicit DStarDynamicOracle limit of 10 data vertices, 4 query vertices and 5,040 candidate injections per snapshot for the exact sealed hub-long SHA-256 `7ba660cb817e0b8029f24f95d6744aaae0395540b68a2576dfd746696ce5484b`. The oracle checks `math.perm(n_g, n_q)` before enumerating complete injective mappings, hence 10P4 = 5,040. Shared defaults and typed-label semantics are unchanged.

The driver saves planned keys before execution. Workload identity, serialized input SHA-256, transport, anchor and frontier determine each key. If M0 exceeds a limit, all affected comparisons receive `ORACLE_BLOCKED` reasons and the driver returns nonzero after reconciliation. Native expected rejections, resource censoring, timeouts, test failures and unattempted comparisons have separate outcomes. Closure checks exact key coverage, status, required comparator roles, recorded commands, binary hashes, output hashes and exits, and rejects missing or unmatched attempts and missing reports.

The contributor reran hub-long using the sealed pre-B, Stage B and frozen V2 binaries. Six comparison rows and 19 native executions passed, covering 16 updates with 64 exact event tuples per arm. M0, uniqueness, ordered emissions, graph/codec state, counters, IF-3, FCM accounting, feature-off and frozen parity passed. R1 separately rechecked the original 12 corrected managed comparison rows for SPARSE_RAW and SPARSE_RAW_rev. Pre-B already differs in emission order across JSON and managed. Within a transport the driver requires exact emission order against pre-B. Across transports it compares canonical tuple sets, digest, counters and graph/codec state. Fresh focused replay covered both fixtures across all three transports and six arms, with 36 passing comparisons and 110 native launches. These focused executions are outside the consolidated count.

| Metric | Original verified scope | R1 supplement | Consolidated |
|---|---:|---:|---:|
| Workloads | 1,760 | 1 | 1,761 |
| Legal workloads | 1,756 | 1 | 1,757 |
| Expected-rejection workloads | 4 | 0 | 4 |
| Legal updates | 2,841 | 16 | 2,857 |
| JSON PASS | 10,536 | 6 | 10,542 |
| Managed PASS | 282 | 0 | 282 |
| Raw PASS | 228 | 0 | 228 |
| Total PASS | 11,046 | 6 | 11,052 |
| Expected-rejection comparison rows | 24 | 0 | 24 |
| Required native attempts | 34,966 | 19 | 34,985 |

The consolidated ledger has zero missing workloads, missing comparison keys, duplicate keys, unresolved failures or unmatched attempts. The original failed rows remain sealed. The append-only reconciliation records their original status and transport recheck. Negative controls detect a missing workload, a missing or duplicate mode, a wrong input hash, wrong rejection classification, missing attempt/report, wrong binary hash, unmatched attempt and an M0 resource block. The valid ledger passes.

## Reproduce

Run from the RF60 worktree. `ORIGINAL` is the sealed RTT-05B evidence root, `FROZEN` is the pinned Bare M2 V2 executable, and `OUT` is a fresh directory.

```bash
python3 scripts/replay_rtt05b_r1.py --original "$ORIGINAL" --frozen "$FROZEN" --output "$OUT"
```

The minimal command verifies the Stage B seal, runs hub-long, rechecks the transport corrections, runs the ledger controls and produces the consolidated summary. Full replay uses the same manifest and workload bytes.

```bash
diff_root="$ORIGINAL/11_NATIVE_DIFFERENTIAL/full"
python3 scripts/verify_rtt05_native.py \
  --manifest "$diff_root/manifest.json" --sealed-inputs "$diff_root" \
  --pre "$ORIGINAL/04_BUILD/base/rapidflow_apx_native" \
  --candidate "$ORIGINAL/04_BUILD/release/rapidflow_apx_native" \
  --frozen "$FROZEN" --require-sealed-binaries --output "$OUT"
```

R1 reuses the verified complete original rows and replays the missing row plus targeted transport cases. Production source/build inputs, E1, shared contracts, frozen baselines and historical evidence were preserved. Runtime and cost ablation remain Stage B results. Runtime benefit remains INCONCLUSIVE and default validation remains LEGACY.
