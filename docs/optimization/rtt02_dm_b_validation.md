# RTT-02B contributor validation

Issue #52, base `d208af4f1ec1d924259e99976747daf45d213956`, base tree `8fadb21ab5fc115acb9ba6e0520580ec8d929365`. Implementation is confined to the authorized M2 and streaming interfaces and implementations, two CMake files, the native CLI and harness, two new test sources, a differential driver and two documents. The external source patch and tested-file SHA-256 inventory tie the exact candidate source to the build. The archived native Release SHA-256 is `f1dde26c50036f4b261741cc8e50dd6472761af0b224af700946326e9bdd561f`.

## Semantic execution

| Cohort | Workloads | Update records | PASS | Expected rejection |
|---|---:|---:|---:|---:|
| Targeted witnesses | 39 | 78 | 39 | 0 |
| Historical hand | 25 | 27 | 23 | 2 |
| Frozen corpus | 840 | 840 | 840 | 0 |
| Locked streams | 56 | 672 | 56 | 0 |

All 960 final rows were attempted. The 5,868 native attempts cover V2, candidate legacy and candidate requested DM-B. They include JSON, managed for convertible workloads and raw for eligible targeted workloads and the two rejected hand cases. Zero final failures, censored outcomes or unattempted rows. The two historical negative hand workloads account for 12 expected-rejection processes. The comparison checks raw tuple uniqueness before set operations, exact ordered coordinates, full M0 events, independently reconstructed active sets, graph state, and V2 tuple and lifecycle parity. Legacy reports compare recursively after excluding runtime fields ending in `_ns` and the RSS fields `child_vm_hwm_kib` and `child_vm_hwm_bytes`. User tuple coordinate order and deterministic counters are compared intact. The separate 18 successful legacy configuration comparisons also use the archived pre-RTT-02 candidate.

On the sparse-ID K4 INSERT and reversed DELETE at k=0, each update has 12 compatible anchors, one representative launch, two leaves and 24 visits and staged emissions. Raw, unique and committed each equal 24 and discarded equals zero. The independent permutation model produces 24 distinct inverse mappings, 14 distinct mappings from 24 forward-only attempts, and 24 distinct mappings from 48 whole-group attempts. Native mutants stop where the verifier or sink detects a violation. For Diamond the independent M0 distributions match every native side and diagonal case with both update directions, both orientations and k=0/1. A side-forward incorrect merge can agree with M0 on its INSERT alone. The targeted control also checks representative launches and the reversed or diagonal events, which discriminate that mutation.

The isolated mutations exercise nine variants in 12 controls. The altered expansion checks per-member image for M_FORWARD before duplicate handling. M_GROUP, M_BOTH and M_REPEAT exercise duplicate rejection. The other controls check missing or spurious tuples, an incompatible typed anchor or incorrect orbit selection. The positive runs and changed objects are archived alongside the named assertions.

## Configuration and failures

Final configuration ledger contains 36 checks plus a standalone missing-value invocation. Three additional checks cover registered G+S input and FULL with finite and unlimited work. Natural K8 falls back on AUTOMORPHISMS during ENUMERATION at 56,316 assignments, 4,096 accepted automorphisms and 181,515 pair checks. P256 completes with one automorphism, 510 singleton anchors and 1,024 bytes of scratch. P257 falls back on QUERY_VERTICES. Zero limits for all six configurable metadata caps, optional allocation at five stages and scratch allocation exercise intact legacy fallback. RTT-01 also checks exact and exceeded-by-one builder limits.

The native fault ledgers pass 64 Release and 60 integrated sanitizer controls. Release adds four actual output-collision cases to the sanitized driver. Both operations use prior commits and retry or sentinel suffixes. On the deterministic K2 budget fixture W=25. W admits all work, W−1 stages both members and fails on the final bucket entry, and W−2 rejects the last member's gather before staging it. Formula and accumulator overflow reach native exit 4 without a rejected gather reaching the sink. Direct zero-work INSERT and DELETE are separate from CLI/JSON/managed intake rejections. Init integrity and COMPLETE-without-usable-plan exercise native exit 6, preserved builder diagnostics, and zero attempted steps in all three input modes.

Graph/sink rollback, codec checkpoint evidence, poisoned suffix, recovery, exact staged/discarded outcomes and earlier-error precedence are checked at specific fault points. The gather OOM hook throws in containment testing. The sink OOM test uses a one-shot allocator failure during real sink execution in the isolated fault binary. Report-phase tests exercise both immediate and deferred serialization. Four further tests produce torn files with a 1,024-byte file limit and two commits recorded in stderr. Those tests establish the recorded commit count and output error, while the torn files provide no durable-report guarantee.

## Builds and regressions

The clean Release build used GCC 13.3.0 and CMake 3.28.3 with two jobs. The archived five core executables compare byte-for-byte with their tested Release counterparts. Build logs, compiler commands, target graph, link maps, object hashes and symbol tables show one M2, streaming and orbit implementation per executable. Normal native and production-linked test executables exclude the new fault hooks. The independent fault binary uses the shared core objects and exactly one instrumented M2, streaming and orbit object. RTT-01 fault continues to use its own orbit object and production engine objects.

RTT-01 Release production/fault controls pass 29/65 and sanitizer metadata-only controls pass 27/63 without suppression. Both builds pass 249 independent oracle runs over 45 fixtures, 83 query/threshold combinations and three variants. Integrated RTT-01 runs use the scoped `Graph::buildEdgeIndex()` leak suppression with leak detection enabled. The integrated DM-B fault suite uses the same rule. Unsuppressed metadata and production-linked controls pass. The suppression covers historically known allocations along that upstream stack. Thirteen extra native/foundation regression executables or subcommands pass.

The preserved retry records include the early missing native harness link dependency, initial mutation object-link invocation from the wrong directory, an overly strong assertion on the K2 final-work operation and two driver mistakes on the historical domain rejection. The native oracle comparisons above are final executions; earlier logs were retained in their own directories.

## Evidence and boundaries

Evidence directory `/home/iamqthanq/Desktop/RapidFlow_RF52_RTT02B_Evidence_20261201_185354_taST/`. See `gate_matrix.md`, `contract/stage_b_matrix.csv`, `final_differential/results.csv`, `mutations_final/results.csv`, `faults_caps_release/results.csv`, `faults_caps_sanitizer/results.csv`, `core_final/` and `reproduction_commands/rebuild_and_verify.md`. The external `SHA256SUMS` provides the package digest for the Draft PR and independent recheck. Storing that digest in this tracked document would couple the patch and package digest. Legacy historical process logs from the shared native driver combine stdout and stderr.

DM-B is opt-in for M2/NONE/LEGACY, with independent RTT-01 preprocessing caps and logical expansion charges. The correctness experiments establish structural search reduction on specific fixtures. This gate has no measured performance or novelty result. Frozen V1, V2, RTT-01, upstream, E1, correctness registries and official benchmark authorization are preserved. Official benchmarking and NetFlow matching were outside this execution. Independent technical review remains pending.
