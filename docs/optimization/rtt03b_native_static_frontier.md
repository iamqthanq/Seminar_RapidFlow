# RTT-03B native Static Frontier

Issue #56 and Draft PR #57. Implementation base is the accepted RTT-03A commit
`fb3f2e3b8317f178761d05103a8b0d4bfb9a7a0b`. The separate pre-B comparator was
built from integration commit `fec69772218bf189ddaf9c42af6c78f0c0277555`. QR-L1
remains deferred. The default selector remains legacy.

## Native path

`--frontier-order static` admits M2 with NLF NONE, neighbor LEGACY and either
legacy or DM-B anchoring. The harness rejects it before input execution for
unsupported options, validate-only and IF-4 binding/output, including requests
that could have fallen back. The legacy option and omitted option retain the
existing reporting shape.

`ApxStreamingEngine::initialize_static_frontier` runs after sealed query and
effective DM-B initialization. `FrontierOrder::build` takes the sealed query
and, when DM-B is active, its already certified orbit plan. Each required
undirected original edge ID has one offset into contiguous rank storage. An
invalid offset marks an absent row. The anchor endpoints occupy the first two
placements in canonical query order. Incidence updates placed-neighbor counts.
Selection breaks ties by descending total query degree and ascending canonical
rank. In-place heapsort ranks edges by the later placement, the earlier
placement and the original edge ID. Every row includes the anchor at index
zero. Legacy anchoring builds every row. DM-B builds for distinct representative
edge IDs. A DM-B initialization fallback therefore builds full legacy coverage.

The builder validates row identity, coverage, bounds, offsets and full
permutations before transferring ownership as a const plan. Native tests
independently recompute placement and ordering from original edges. The plan
holds the sealed query's identity and owns its arrays. It has session lifetime
and holds no graph, tuple or transaction references. The common anchor launch
borrows its row by original edge ID. The recursive selector still requires
UNKNOWN and exactly one mapped endpoint, including after MISSING deferral.
Leaf verification, commitment resolution, work charging, witness transport,
duplicate checks, publication and digest processing use their existing paths.

The optional builder admits at most 64 query vertices, 512 query edges, 1 MiB
of accounted payload and scratch, and 1,000,000 logical preparation units.
Limits also apply to FULL resource runs. The accounting includes fixed arrays
plus the exact allocated row/offset payload and plan object. Scalar temporaries,
allocator bookkeeping and the existing query/orbit storage are outside that
logical byte measure. The heap sort uses constant auxiliary storage.
Dimension bounds ensure offset arithmetic fits its index type and bound
the byte additions. Explicit multiplication and charge checks protect larger
arithmetic. With s distinct anchor edges, the time bound is
O(s(n² + m log m) + m), and plan storage is O(sm + m). Selector worst-case
scan length stays O(m). CAP and optional allocation failure discard every
unpublished row and keep the effective anchor mode with the legacy selector.
INTEGRITY stops initialization before any update. Diagnostic JSON distinguishes
these outcomes, the two effective modes and rank counters. The opt-in
preparation timer includes the diagnostic field setup immediately following
the builder. Preparation is part of engine initialization.

## Verification

The Release matrix ran 1,527 rows and 10,689 native executions across frozen V2,
separately built pre-B legacy and DM-B, and C00/C02/C10/C12. It included 25 hand,
840 corpus, 56 streams with 672 updates, 30 topology, 17 typed, 165 Stage A and
394 independent update-level rows. There were 1,524 successful rows, three
expected domain rejections, and zero tuple, raw uniqueness, digest or
feature-off report mismatches. Feature-off comparison kept existing logical
counters and emission order. A separate focused suite ran 74 rows and 1,028
executions in each build envelope, including 228 raw and 282 managed launches
per suite. The sanitizer focused suite used a FULL process resource envelope.
The isolated DM-B test binary also exercised duplicate, mid-expansion and
sink allocation faults under active static frontier for both operations and
both build envelopes. Integrated LeakSanitizer used the existing upstream
`Graph::buildEdgeIndex()` suppression. Rank-only sanitizer units ran without it.

Release and sanitizer cap, allocation and certificate controls cover active
and fallback anchor preparation. Allocation failure at the optional builder is
injected at its allocation boundary in the isolated native target. Disabling
the feature leaves this canary untouched. Transaction controls check retries,
work exhaustion, failed-step publication, graph/codec rollback and postcommit
delivery. The IF-4/IF-5 checker and ledger fixtures run only in the approved
legacy-frontier envelope. The external evidence contains raw attempts and the
gate matrix, including failures of earlier test-driver attempts.

The native selector mutation omitting UNKNOWN failed ordered-tuple checks and
triggered the existing duplicate guard on a separate witness. Removing the
crossing test initially survived four cases. The Stage A K3,3 stress witness
and a separate C5 MISSING-deferral fixture exposed ordered-tuple differences
with the same compiled mutant. Reversing equal-score canonical tie-breaking
failed the independent rank oracle. Structural certificate faults were also
injected in isolation. These cover identified selector and rank risks; the
archive distinguishes compiled mutants, fault seams and existing safeguards.

## Bounded diagnostics

Seven synthetic workloads were preregistered. The final timing sweep ran three
paired rounds in alternating order with the same execution purpose, explicit
event output and IF-3 digest configuration. A separate profile pass captured
static preparation. An isolated read-only legacy selector observer supplied
probe counts and was excluded from timing. It reproduced the normal legacy
reports modulo runtime measurements. Each paired output matched M0.

For C00 to C02, DFS states decreased on three workloads, stayed equal on
three and increased on one. For C10 to C12 the counts were one, five and one.
The adverse K3,3 case reproduced the Stage A DM-B state counts exactly.
INSERT increased from 180 to 304 and DELETE fell from 361 to 187, with 864
ordered events per step. On the final build its median stream time was nearly unchanged and its
median end-to-end time was higher. Static preparation
took microseconds on these small queries. Stream times and process overhead
varied across pairs. This diagnostic supports keeping the feature opt-in
with native benefit INCONCLUSIVE. The runs establish no official performance
or novelty claim.
