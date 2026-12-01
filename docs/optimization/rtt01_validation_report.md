# RTT-01 validation

Issue #50 starts from `0435e280a738c73ac15925a05d5bb71dddd9dc4a`. Frozen V2 is `4b3f09545b8475b74c1ea145fa85c05313a1e36c`, tree `441c76110a2f2ecc7b5ea47f08428146d82fb969`, executable SHA-256 `af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223`. Its local tag, detached worktree, and artifact identities were verified. The manager-supplied specification was read from the read-only copy in the desktop trash. The SHA-256 matched the supplied digest and the contents matched GitHub Issue #50 byte for byte. A reproducible external bundle is available at `~/Desktop/RapidFlow_RF50_Evidence_20261201_134105_M0qs/`.

| Gate | Result | Verification |
| --- | --- | --- |
| G01 identity and preservation | PASS | V1 and V2, pinned upstream, preflight history and checksums of all five required archives. |
| G02 directed anchors and triples | PASS | Exact typed anchor and bucket membership, including diamond's three separate orbits in one triple. |
| G03 automorphisms and witnesses | PASS | Independent full-group count, exact membership, canonical representative, each selected witness and inverse. |
| G04 determinism | PASS | Repeat output byte equality, translated shuffled/reversed inputs, sparse and negative IDs, mixed integer/string labels and all legal k. |
| G05 bounded preprocessing | PASS | Six configurable caps at zero, exact and one below completion, checked multiplication, stage stops, high-symmetry fallback and native query-size boundary. |
| G06 failure handling | PASS | Four isolated allocation faults and successful retries, exact implicit-legacy coverage, absent partial results and fail-closed certificates. |
| G07 oracle and controls | PASS | 216 oracle executions over 40 queries and 72 distinct query/threshold combinations. Twenty-one corruption or stale-key controls. A separate valid split demonstrates the safety certificate's maximality limitation. |
| G08 runtime preservation | PASS | Twelve binary parity configurations, 42 M0 update checks across both binaries, two inert integration comparisons. |
| G09 scope | PASS | Optional query-only library, isolated tests and documentation. Existing native executable has no orbit-builder symbol. |
| G10 evidence | PASS | Final manifest and reproduction commands in the external bundle. |

The six required uniform families produced K2 2/[2], triangle 6/[6], C4 8/[8], diamond 4/[2,4,4], K4 24/[12] and K3,3 72/[18], shown as automorphism count followed by orbit sizes. The oracle verified full membership and every forward and inverse witness. Thirty generated connected graphs used Python seeds 271 and 314. Each case ran in original, shuffled and repeated form at every legal threshold. The isolated C++ target reports 58 successful Release checks, including two inert comparisons. On K8 the default caps stop after 56,316 attempts and 4,096 accepted permutations with no plan. A 256-vertex path with unique labels completes under explicitly larger pair and work limits. A 257-vertex query falls back before allocating the matrix.

The native comparison ran sealed V2 and a fresh Release binary in each configuration. It covered legacy JSON, raw Graph, managed Graph and registered G+S with an explicit query. It included Bare M2 in BOUNDED and finite FULL, performance with PROFILE_OFF, failure rollback, invalid input after a commit, and one M1 smoke case. Comparison excluded only `*_ns` timing and the two child VM peak fields. It preserved tuple order including outer presentation, all retained report fields, lifecycle, counters, graphs, rollback, and delivery. M0 independently verified each valid execution's ordered tuple sets and coordinate meaning. For performance reports it verified update identity and tuples, since graph snapshots are omitted by that purpose. The first parity script incorrectly treated delivered failure records as undelivered. Both binaries agreed in those two cases. The rerun explicitly checked the prior committed prefix, delivered failure record and unattempted suffix. The raw first attempt remains in evidence.

The inert integration directly passed the same original C4 query to the unchanged streaming engine after computing complete metadata or exercising the cap fallback. Each result matched disabled metadata across four updates: insert, duplicate insert, delete and fault-injected insert rollback. Matching tuples, status, graph neighbors and representative search and emission counters agreed. The separate feature-off report comparison covers the full counter payload.

The final isolated metadata suite and all 216 oracle cases passed GCC AddressSanitizer, UndefinedBehaviorSanitizer and LeakSanitizer. The integrated run passes ASan/UBSan with leak detection disabled. With leak detection enabled it reports an existing upstream allocation from `Graph::buildEdgeIndex`, reproduced with metadata explicitly disabled (88 bytes in two allocations). Both logs are retained, and upstream was preserved. Thirteen targeted native and foundation regression invocations passed.

Toolchain and flags are recorded with hashes in the external build provenance. The accepted D-R domain and existing search, reporting and resource semantics remain in force. No runtime gain or novelty result was measured or established.

## RF50-R1 post-review validation

The original RF50 results above apply to pre-R1 commit `8f31dc17d4967f1430aa606de086cf3f50ad816b`. The R1 bundle `~/Desktop/RapidFlow_RF50_R1_Evidence_20261201_155400_omSt/` records the current source, clean builds, linker evidence and RED-to-GREEN results. All R1 executions were performed by the contributor.

| Finding | R1 result |
| --- | --- |
| F-01 move state | The pre-R1 public plan reported 4 vertices, 12 anchors and 24 automorphisms after its arrays had moved. Direct, result, contained-optional and repeated moves now leave empty sources, reject invalid access and verify valid destinations. |
| F-02 count consistency | K4's block of 12 had accepted a reported count of 1. Counts 0, 1 and 11 now fail. A valid finer partition containing a block of 2 and reporting count 25 still passes the safety check, whose scope excludes maximality and exact group size. |
| F-03 build separation | Public tests link the production archive with no test macro and no local orbit object. Fault tests link the shared runtime objects and exactly one private orbit variant. Both Release and sanitizer configurations were audited by compile commands, link commands, link maps and symbols. The native matching executable contains no orbit builder or verifier. |
| F-04 representative identity | P256 moved from a certificate fallback at 8,000,000 pair checks to COMPLETE under the same defaults. It reports 65,280 pair checks, 870,329 work units, one automorphism and 510 singleton directed anchors. Standalone verification performs zero pair checks for P256. P257 still falls back. |
| F-05 typed oracle | 249/249 Release runs on the production-linked target, including the original 216 and 33 new runs across five additional labeled cases. The original 40 fixtures already contained mixed integer 0 and string "0" in 14 vertex-label and 16 edge-label fixtures. The extended transport preserves signed integers and exact UTF‑8 bytes, including different strings that look similar. |
| F-05 rebuild and sanitizer | New external build directories used GCC 13.3.0 and CMake 3.28.3, with two jobs. Isolated production and fault verification and all 249 oracle runs passed with ASan, UBSan and LSan enabled. |

The Release production and fault targets passed 29 and 65 controls respectively, with public coverage shared between targets. The fault target includes 25 deliberately corrupt or stale-certificate controls and four injected optional allocation failures. Both targets passed the two inert comparisons. Twelve native parity pairs and 42 independent M0 update checks passed, and all 13 targeted regression invocations were repeated. The original parity scripts and exact historical correction are preserved. A committed update contributes to completed and delivered totals. A rolled-back update contributes a delivered failure record without a commit, and a stopped suffix remains unattempted.

The unsuppressed integration control reproduced the pinned upstream leak with metadata disabled (88 bytes, two allocations). Each fully integrated sanitizer target passed with leak detection enabled and the single `leak:Graph::buildEdgeIndex()` suppression (264 bytes, six allocations per target across three graph constructions). The suppression excludes matching allocation stacks from leak detection. An unrelated 37-byte leak still triggered a nonzero exit with that suppression loaded.

Runtime orbit dispatch, degree-based pruning and other F-06 proposals remain deferred to later review. The literature assessment remains inconclusive.

## RF50-R1.1 — Negative-control integrity closure

The R1 certificate correctly checks representative witnesses for forward and inverse identity in O(n), because identity preserves every relation of the validated query. Three existing negative controls mutated anchor index 0, which is necessarily its own representative. Their failures therefore exercised the identity guard and left the intended nonrepresentative guards untested.

The corrected controls independently check the selected member, representative, orientation, LabelTriple, bijection and inverse against the fixture. A direct scan of all query pairs and vertex labels checks that only the intended semantic relation fails.

| Control | Representative → member | Isolated violation | Normal verifier | Targeted verifier mutant |
| --- | --- | --- | --- | --- |
| `wrong_vertex_label` | 1 → 2, (0,2) → (0,3) | Vertices 1 → 2 and 3 → 1 cross label classes | INTEGRITY_FAILURE | COMPLETE, exact named control failed |
| `wrong_edge_label` | 1 → 2, (0,2) → (0,3) | Edge (2,3) with label 1 maps to edge (3,1) with label 0 | INTEGRITY_FAILURE | COMPLETE, exact named control failed |
| `edge_nonedge_mismatch` | 0 → 1, (0,1) → (0,3) | Edge (1,2) maps to nonedge (3,1) | INTEGRITY_FAILURE | COMPLETE, exact named control failed |

Each test-only mutant relaxed just its target guard at the certificate stage in an external build. Normal execution certified the original plan, rejected the corrupt witness and built a fresh plan successfully for each fixture. Mutant evidence establishes sensitivity for these three guards on the recorded controls.

The Unicode C4 now uses paired 東京 and 京都 edge labels. Independent enumeration found identity and `[1,0,3,2]`, with four directed orbits of size two. The previous fixture had only identity and eight singleton orbits. The original 40 fixtures and the other extended fixtures are unchanged. All 249 executions per build passed across 45 fixtures, 83 query/threshold combinations and three declaration variants. That includes the 216 original executions. Full orbit membership, the forward/inverse witnesses and repeat/shuffle consistency were checked.

Fresh Release results were 29/29 production controls and 65/65 fault controls. Fresh ASan/UBSan/LSan runs without suppression passed 27/27 metadata controls, 63/63 fault controls and the complete 249/249 oracle. Two inert comparisons passed per integrated target. The integrated sanitizer targets passed 29/29 and 65/65 controls with leak detection active and the existing `Graph::buildEdgeIndex()` suppression. Each suppressed six allocations totaling 264 bytes. The R1 unsuppressed upstream leak characterization is inherited. The 12 feature-off native configurations, 42 M0 update comparisons and 13 targeted regression invocations are inherited from R1.

Only the two test files and this appended section change. Production and CMake files are byte-identical to R1. The production archive/fault-object link separation and absence of orbit symbols from the native matching executable were rechecked. The fresh native executable matches the R1 executable digest. Bare M2 V1/V2, protected refs, pinned upstream and historical evidence were preserved.

The external package is `~/Desktop/RapidFlow_RF50_R1_1_Evidence_20261201_170044_aDVz/`. It includes the guard-sensitivity matrix, exact commands, raw logs and checksums. These contributor results are ready for independent recheck. Merge and any RTT-02 authorization remain pending. The RF48 literature status remains inconclusive.
