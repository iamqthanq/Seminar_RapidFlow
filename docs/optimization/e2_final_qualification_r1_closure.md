# RF65-R1 evidence integrity closure

RF65-FIND-01 and RF65-FIND-02 were verifier false acceptances on candidate `7160bab54678e49bbc5a824e3ded3f2ee7f059b4`. The genuine native reports already satisfied the contract. R1 changes qualification tooling and documentation. The C1 configuration and the executable built from integration `141b9e3d3b55db20b95070a88e543d3cb260baa4` retain their identities.

| Finding | Prior check | R1 check |
|---|---|---|
| RF65-FIND-01 | Checked a subset of execution counters and nonempty publication on budget failure | Verifies every stream record by step index and typed, oriented update identity, all seven execution counters, failure metadata, exact rollback, and absence of publication for failed or unattempted steps |
| RF65-FIND-02 | Singleton reports could pass M0 with incorrect step indices or codec cardinalities | Verifies step identity, successful lifecycle and four independent codec cardinalities before the existing M0 and IF-3 checks |

Both `run()` and `audit()` use the same validation path. It derives expected state from sealed input with the existing independent M0 and strict graph-state helper. Committed-prefix codec cardinalities start with typed label sets from the initial graph and query. A committed update interns its edge label, and an edge deletion retains the existing codec entry. A precommit failure compares graph and codec with the **prior committed prefix**. This also covers a failure after a nonempty prefix. The frozen V2 reports in the sealed plan already include all four codec cardinalities and the correctness step fields. Digest-disabled reports use the historical no-IF-3 layout.

The sealed RF65 budget tests specify a first-update work-budget abort without recovery. The plan and CLI receipt bind the work limit. For both genuine reports, attempted/delivered are 1, completed/committed are 0, failed is 1 and one record is unattempted. The failure record was delivered. Its update did not commit. The checker verifies identities throughout the suffix and requires the schema's absence of a digest and execution snapshots there.

| Reviewer witness | Original FULL audit | R1 FULL audit |
|---|---|---|
| Failed graph edge count 5 → 6 | Accepted, exit 0 | Rejected, exact rollback edge count |
| Unattempted update endpoint → 123456 | Accepted, exit 0 | Rejected, suffix identity |
| Failed step marked COMMITTED | Accepted, exit 0 | Rejected, failed-step commit lifecycle |
| Singleton codec edge-label count 1 → 99 | Accepted, exit 0 | Rejected, independent codec cardinality |
| Singleton step index 0 → 99 | Accepted, exit 0 | Rejected, step identity |

All five mutations were replayed from copied reviewer reports with their updated hashes. The integrated checker detected 22 prior and 30 R1 negative controls and accepted both positive scopes. The genuine churn codec sequence is 1, 1, 2, 2, 2, 2 edge labels. A separate `AFTER_MUTATION` INSERT witness with novel label 1 checked a rollback after two committed steps. The failed record retained one edge label, and the three unattempted updates matched the sealed order. The independent successful variant would have had two codec labels at that step.

Original FULL re-audit is byte-identical to the original summary. It closes 79 obligations on 18 workloads with 73 PASS, four expected input/CLI rejections and two expected resource limits. The 15 distinct M0 fixtures retain 34 legal updates and 165 ENTERED plus 165 EXITED tuples. Focused replay of `K2_k0 churn SPARSE_RAW_rev` closes 32 fresh attempts with 29 PASS, one expected rejection and two expected resource limits. The separate fault witness adds one fresh launch. Minimal re-verification passes against the original evidence and package manifest.

Release A/B SHA-256 is `7881fecc37b99803765a2cf875c09c4e4e1c0f66688ba3102c32dd09913bfb29`. The original ZIP SHA-256 is `29b9deed67ca50e9b067751a33602d2db8320e0c7115f9d6964187665e9c7d25`. The 23-entry manifest was checked from a fresh extraction. R1 reused the original builds and package. Reviewer fixture/interface and package execution evidence remains applicable. The original 826 native launches were retained as historical accounting.

Use the original RF65 root as `E` when reproducing from the R1 worktree. Direct audit and minimal commands read the original archive. Focused and full commands run new native attempts.

```bash
python3 -B scripts/verify_e2_final_qualification.py audit "$E/plan" "$E/binaries.json" "$E/full" --scope full
python3 -B scripts/check_e2_final_qualification.py "$E/plan" "$E/binaries.json" "$E/full" NEW_CONTROLS.json --witnesses NEW_MUTATIONS
bash scripts/reproduce_e2_final_qualification.sh minimal "$E" NEW_MINIMAL
bash scripts/reproduce_e2_final_qualification.sh focused "$E" NEW_FOCUSED K2_k0 churn SPARSE_RAW_rev
bash scripts/reproduce_e2_final_qualification.sh full "$E" NEW_FULL
```

R1 scope is the correctness-report success path and the declared precommit, no-recovery budget lifecycle, with the supplemental novel-label rollback witness. IF-4/IF-5 remain fixture-only. Manager approval and real E1/E2 qualification and official measurement remain pending.
