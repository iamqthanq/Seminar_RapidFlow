# ORDER-H native validation

The only native Hybrid variant is H3. The requested opt-in is `--frontier-order order-h`. It is a frontier selector alternative. With fused candidate validation it runs as B8 or C8, depending on the anchor mode. Default M2 still selects Legacy. Bound IF-4 rejects requested ORDER-H even if a native preparation would fall back.

## Build lineage

| Role | SHA-256 |
|---|---|
| Clean integration Release | `25e322940bbba6a55e12784d70f634702f6482f9e905a6071301c358febe2fd9` |
| Candidate Release | `8311616fe966f3d9348fd3b4675a20adf682f71a25ee789903952d601328be48` |
| Candidate sanitizer | `6e157364997a22549c6c753596b7391d6d56dce7987a9c4bb50bd120265cde99` |
| Independently qualified RF65 C1 | `7881fecc37b99803765a2cf875c09c4e4e1c0f66688ba3102c32dd09913bfb29` |

The build source is integration `95da0cfb0a6df47e8382a58ddbd51965b948303c` plus the exact patch in `production.patch`. The qualification tooling and reports can be committed after the executable is built. The source binding is to the patch, not to an executable allegedly produced from the final documentation commit.

## Correctness

The independent exhaustive program enumerated valid mappings under the D-R contract across 42 bounded workloads. All 714 matrix attempts plus 13 preservation attempts passed. The verifier checked typed coordinates, step identities, full ordered tuples, duplicates, graph snapshots, required codec fields and independent IF-3 digest where the native interface enabled it. For each fixed anchor/selector, the FCM and Legacy traversal sequence and common deterministic counters agreed. The preservation workload compared all 12 existing combinations against the independently built integration binary, plus C1 against the accepted RF65 executable. This preservation comparison covers one small workload. Larger existing-mode comparisons against frozen B0 are in the development and holdout check ledgers.

The native controls cover both active Hybrid validation modes, canonical work failure, novel-label rollback, postcommit delivery, Hybrid preparation cap and two requested-mode rejections at bound IF-4. Three targeted variants also ran under ASan/UBSan, including the novel-label abort. Sanitizer evidence is tied to the local compiler, stack and inherited narrow upstream leak suppression. This is bounded regression coverage.

## Resource and fallback

H3 keeps the Static preparation caps and A1 scratch domain. The per-update H3 schedule caps charged work at 2,000,000 logical units. The canonical traversal guard remains separate. A preparation cap or eligible allocation failure releases unpublished selector state and falls back to Legacy before the stream. Integrity errors stop the run. The selector never changes mode within DFS. Work units from different schedules do not form a performance ratio.

The deterministic preparation-cap witness ran. We collected no fresh forced allocator failure or invalid in-memory rank mutation. No actual allocator count, sanitizer timing ranking or official measurement is implied.

`correct/attempts.jsonl`, `build-sha256.txt`, `production.patch`, `san-sha256.txt` and `native-controls/status.json` are the corresponding evidence.

GCC Release stack-use receipts show a 784-byte bounded dynamic `dfs_m2` frame in both builds. Fused descent was 656 bytes in both. H3 adds a separate 224-byte static selector frame at this build. These are compiler reports about individual frames, not whole-process stack high-water values.

The larger `synth-development-06/B7` precheck exhausted the actual ORDER-H mandatory guard. Native kept effective ORDER-H and returned a precommit abort for update 0, one delivered failure record, zero committed updates and 9,999 unattempted steps. The report cites the shared `ORDER_C_WORK_BUDGET_EXCEEDED` exception tag and declares `order-h-v1` as the charged schedule. The checker independently validates every suffix update against the sealed stream. This is an observed operating limit of the trial.
