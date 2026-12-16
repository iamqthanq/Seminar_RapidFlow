# RF65 E2 standalone qualification

RF65 recommends **C1 DM-B Legacy** as the standalone freeze candidate after independent review and manager approval. The local release candidate is reproducible, and the completed scope found no standalone production blocker. Fixture qualification leaves the real E1/E2 comparison, production IF-2, target environment and official authorization open. C1 is the RF63 structural recommendation. RF65 did not rank configurations by performance.

## Build identity

The build inputs are from integration `141b9e3d3b55db20b95070a88e543d3cb260baa4`, tree `8194355b29d463c50a2d3b35d6d399122bbec701`. The diff from accepted production candidate `5357249a320e248a1e03eb8c5b3c3c7cab8a0f9f` contains diagnostic scripts and documentation. RF65 uses a separate worktree and the pristine pinned upstream. The two clean Release builds under GCC 13.3 and CMake 3.28.3 produced identical bytes on this host and equal normalized deterministic results on the seven matched obligations. The same seven comparisons passed against the distinct RF63 clean binary. Frozen Bare M2 V2 reference parity passed on explicit JSON and raw feature-off runs. This establishes bitwise reproducibility between the two RF65 build directories and semantic parity within the exercised scope. Absolute paths in the build inputs and toolchain metadata can affect cross-environment hashes.

[Release-candidate identity](e2_release_candidate_identity.md) records the build hashes and archive. The qualification branch adds tools and documentation. The build-source identity remains the pinned integration commit.

## Integration and invariants

| Boundary | Contract and ownership | Implementation and fresh evidence |
|---|---|---|
| Transport to decoded workload | JSON, RF40 text or registered managed files resolve original IDs, signed coordinates, typed labels and stream order before graph search. The loader owns decoded inputs. It rejects malformed fields and unbound dependencies. | `tests/native/rapidflow_apx_engines/src/native_input.cpp`, `harness_runner.cpp`. FULL, transport controls, package replay. |
| Load to graph and query | The session codec preserves typed-label identity. The graph owns base CSR plus overlay and tombstones. Query admission builds original coordinates and validates connectivity and k. | `authoritative_graph.cpp`, `query_plan.cpp`, `typed_codec.cpp` under `extensions/rapidflow_apx/src`. Per-step M0 graph comparisons and codec receipts. |
| Query preparation to search | Directed typed orbit preparation supplies complete partitions and inverse witnesses, or explicitly falls back. C1 selects the legacy frontier and validation. Static and ORDER-C change selection; FCM changes incident transition implementation and preserves traversal for the same selector. | `query_orbit_plan.cpp`, `m2_event_engine.cpp`, `frontier_order.cpp`, `streaming_engine.cpp`. Orbit, C1 and twelve-arm regressions, cap and fault witnesses. |
| Snapshot and occurrence expansion | INSERT searches after insertion; DELETE searches before deletion. Search verifies injectivity, labels and strict threshold crossing. Representative leaves expand as `g ∘ π⁻¹` into original-query coordinates, retaining ordered occurrences. | `m2_event_engine.cpp`, `transaction_manager.cpp`, `streaming_engine.cpp`. Exact M0, signed coordinates and repeated churn. |
| Tuple staging to publication | Sink and IF-3 stage exact typed events, reject duplicates and compute the digest. Precommit failure aborts result and graph effects. Commit changes state before delivery. Delivery failure can preserve the committed mutation and fail reporting. | `tuple_sink.cpp`, `streaming_engine.cpp`, `shared/if3/src/result_processor.cpp`, harness publication. Independent digest, rollback, retry and delivery witnesses. |
| Report to IF-5 | IF-4 binds decoded case identity, requested and active modes, invocation and provenance. Original checker validates stream and completed-step timing. Original IF-5 ingests result rows and its verdict is reconciled with provenance and completeness. | `harness_runner.cpp`, `scripts/verify_if4_provenance.py`, `scripts/qualify_if4_pair.py`. Ten fixture slots with five E2 launches and five fixture-generator rows. |

## Exact correctness and modes

D-R matches are injective, typed and non-induced on a connected simple undirected original query with `0 <= k < lambda(Q)`. Absent and wrong-labeled edges both contribute to the missing-relation set. The oracle computes full valid mapping sets before and after each update. ENTERED is after minus before, and EXITED is before minus after. Tuples retain the original query order.

| Scope | Workloads | Required/attempted | Pass | Expected reject | Expected resource | Unresolved |
|---|---:|---:|---:|---:|---:|---:|
| FULL | 18 | 79/79 | 73 | 4 | 2 | 0 |
| FOCUSED replay | 3 | 36/36 | 33 | 1 | 2 | 0 |
| Sanitizer analytic boundaries | 3 | 3/3 | 3 | 0 | 0 | 0 |

The FULL inventory contains 15 distinct exhaustive M0 workloads and 34 legal updates. Their independent union contains 165 ENTERED and 165 EXITED tuples. Each admitted execution checks its own exact tuple and graph-state results. The 65-vertex FCM cap witness is analytic. The sanitizer K64 and cycle64 witnesses use unique labels and independently compute the sole possible mapping. No tuple, duplicate, committed graph-state or digest mismatch remained in the final audits.

RTT-01/02 orbit and DM-B preparation, relation polarity and typed witness expansion passed integrated tests and isolated fault controls. RTT-03 Static and RTT-04 ORDER-C remain optional, with fresh cap, resource, canonical selector and rollback controls. RTT-05 FCM remains optional. All twelve compatible arms ran on C4, sparse signed K4 and approximate K4. Same-transport FCM pairs retained deterministic counters, output sequence and semantic results for each selector. Cap-caused fallback was reported distinctly. Bound IF-4 rejected unsupported requests and an inactive DM-B fallback.

## Transactions, interfaces and resources

IF-3 standalone CTest passed the core and example tests. Native reports matched the independent reference and rollback witnesses published no digest for aborted steps. Insert and delete retry restored exact M0 behavior. Postcommit delivery controls distinguished committed updates from delivered updates. Test hooks and fault-only builds were used in the existing isolated workflows.

The original IF-4/IF-5 handoff ZIP was verified and extracted separately. The fixture checker accepted complete bound C1 results and verified registered input identities, digest parity, timing aggregation and binary/source provenance. The original IF-5 ledger returned CORRECT on the ten-slot fixture, with provenance and completion checked separately. The incomplete-prefix, source/binary substitution, case identity, digest and ledger-field controls exercised the actual checkers. The fixture E1 records are not real E1 launches. The IF-4 fixture verdict reports resource qualification as false because the fixture policy is uncapped. Nine supplemental bound-mode rejections passed.

The core Release envelope was 768 MiB inherited `RLIMIT_AS`, 15 s external timeout and 16 MiB per file. Standalone RF44 controls replayed CLI, process limit, work guard and parity checks with no failure. `RLIMIT_AS` bounds virtual address space for one process. RSS is a high-water observation. Native wall time includes boundaries different from cumulative IF-4 step time. IF-4 `t_stream_ns` sums completed `t_step_ns`, and does not substitute native `streaming_loop_wall_ns` or outer wall time.

Release `dfs_m2` and `descend_fused` compiler reports are 784 B and 656 B respectively. The ASan/UBSan reports are 3,088 B and 1,232 B. Fused staging lives in its helper. These figures are individual build-specific frame observations, and do not estimate total process stack. Sanitized acceptance, late rejection, approximate long-cycle and two fault/retry cases passed. Unsuppressed LSan reproduced 40 bytes in two allocations in upstream `Graph::buildEdgeIndex()`; subsequent tests used the single accepted narrow suppression with leak checking active.

## Inherited evidence and execution accounting

Verified archives preserve RF63's 936 accepted synthetic diagnostic rows and RF60-B-R1's 34,985 consolidated attempts. These inventories overlap. RF63 retains 963 ledger-recorded launches and 964 observed executions, including one interrupted receipt. Its original 45 beneficial and 363 inconclusive comparisons and zero preregistered consistent regressions remain unchanged.

RF65 accounts for 826 native launches before the final archive reproduction, using separate workflow groups in `accounting.json`. The FULL and FOCUSED rows, sanitizer boundary and unsuppressed observations, fixture-only native launches, native suites and package launches are counted once. The initial driver recorded 73 launcher failures before native startup because util-linux required the option/value separator. Independently, M0 detected a duplicate insert in the first churn fixture. The records, original seals and amendment are retained. The repaired FULL matrix supplies all expected keys. A subsequent archive audit verifies the deliberately different sanitizer and Release resource envelopes before normalizing those fields for semantic comparison.

## Handoff, qualification and reproduction

The package includes four sample workloads with seven checked invocations, an explicit work-limit example, typed and signed-ID data, a build guide, independent expected event sets and digest values. Fresh extraction, package verification and execution from an unrelated current directory passed. The verified environment is local Linux x86-64 with system runtime libraries. Kaggle remains unqualified.

[Acceptance matrix](e2_final_qualification_acceptance.csv) and [traceability](e2_final_traceability.csv) link the tested obligations to source and evidence. [Handoff guide](e2_handoff_guide.md) documents the actual CLI. [Real-pair gaps](e2_real_pair_qualification_gap.md) describe the next external obligations.

From the RF65 worktree, set `E` to the sealed RF65 evidence directory. Use fresh destination directories for every workflow.

```bash
bash scripts/reproduce_e2_final_qualification.sh minimal "$E" NEW_MINIMAL
bash scripts/reproduce_e2_final_qualification.sh focused "$E" NEW_FOCUSED D4_k1_diag_rev SPARSE_RAW_rev UNICODE_EXACT
bash scripts/reproduce_e2_final_qualification.sh full "$E" NEW_FULL
bash scripts/reproduce_e2_final_qualification.sh interfaces "$E" NEW_INTERFACES
bash scripts/reproduce_e2_final_qualification.sh build "$E" NEW_RELEASE_BUILD
bash scripts/reproduce_e2_final_qualification.sh package "$E" NEW_EXTRACT
```

Minimal recomputes archive bindings, exact scope, summary and controls. Focused and full launch new native and M0 checks. Interfaces replays the approved fixture workflow with the verified original handoff. Build compiles from the pinned production inputs. Package extracts and executes the archived candidate. Historical seals are verified read-only. No freeze, default change, shared-contract change or official measurement is authorized.

## RF65-R1 evidence integrity

R1 resolves the two independent-review findings in the qualification checker. It independently verifies each successful record's step identity and codec cardinalities, and checks the expected resource reports against the precise lifecycle, prior committed graph/codec and complete unattempted suffix. The five formerly accepted invalid reports are rejected with the intended semantic errors. The original FULL summary is byte-identical, and fresh focused replay and a novel-label abort witness pass. Release binaries and the package are unchanged. See the [R1 closure](e2_final_qualification_r1_closure.md) for the witness results, limits and reproduction commands.
