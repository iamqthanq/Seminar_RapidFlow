# RF56 RTT-03A offline evaluation

**OFFLINE_PROTOTYPE.** The manifest lists 165 synthetic workloads from seed 56031, with signed/sparse original coordinates, typed integer/string labels, canonical renumbering, both update directions and every legal k for the included topologies. The invalid-k workload is an expected M0 admission rejection at k=lambda. The other 164 workloads perform 326 updates, including 2-step INSERT/DELETE streams, changing and unchanged boundaries, irrelevant edge labels, incompatible triples and insufficient data arity. Across eight modes there were **2,608 PASS**, zero failed, blocked, timed out or censored evaluations, and zero raw duplicate or tuple mismatches. Full before/after snapshot difference from repository M0 is independent of selector, orbit construction and the DFS implementation. Validation checks raw uniqueness, full ordered sets, event kind, directed anchor image and actual missing count.

## Method and bounds

Reproduce from the repository root with `timeout 75 /usr/bin/time -v python3 -B scripts/verify_rtt03_design.py --output <new-directory>`. Standard-library Python, fixed seed, at most 250 workloads, 6 query and 8 data vertices, 20,160 injections per snapshot, 720 permutations per orbit build and 100,000 DFS states per mode/update. A 60 s watchdog interrupts Python, with external 75 s timeout. Final run took 31.89 s and 24,448 KiB max RSS. These figures describe the verifier and its recorded raw outputs. No C++ candidate was built or run.

Canonical baseline models the first UNKNOWN XOR edge, fixed snapshots, sorted unique neighbor traversal, typed label checks, incident resolution/early rejection, deferral, undo, strict leaf check and guard. It does not model Linux resource admission, allocation, P4b filters, native work counters or delivery. Orbit construction is an independent bounded typed permutation search. It uses a single inverse witness per member and verifies anchor transport. Raw record order is retained; cross-order parity is a full tuple multiset check. Metadata-only comparisons additionally require byte-equivalent logical record sequence and matching counters except probe counts.

## Paired work in complete executions

| Mode | DFS states | Selector calls | Probes | Candidates | Edge lookups | Launches | Representative or legacy leaves | Expanded | Raw / unique |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---|
| C00 | 63,750 | 52,016 | 237,468 | 182,770 | 356,304 | 2,830 | 9,274 | 0 | 9,274 / 9,274 |
| C01 | 63,750 | 52,016 | 210,904 | 182,770 | 356,304 | 2,830 | 9,274 | 0 | 9,274 / 9,274 |
| C02 | 60,540 | 48,806 | 271,392 | 176,528 | 348,910 | 2,830 | 9,274 | 0 | 9,274 / 9,274 |
| C03 | 60,540 | 48,806 | 222,586 | 176,528 | 348,910 | 2,830 | 9,274 | 0 | 9,274 / 9,274 |
| C10 | 6,383 | 4,953 | 22,053 | 16,842 | 32,891 | 570 | 1,204 | 9,274 | 9,274 / 9,274 |
| C11 | 6,383 | 4,953 | 17,884 | 16,842 | 32,891 | 570 | 1,204 | 9,274 | 9,274 / 9,274 |
| C12 | 6,020 | 4,590 | 22,171 | 15,782 | 31,056 | 570 | 1,204 | 9,274 | 9,274 / 9,274 |
| C13 | 6,020 | 4,590 | 17,581 | 15,782 | 31,056 | 570 | 1,204 | 9,274 | 9,274 / 9,274 |

C00→C02 legacy DFS states fall on 120 steps, tie on 172 and rise on 34. Probes rise on 288 steps even though total candidates fall by 6,242. With DM-B C10→C12 DFS falls on 94, ties on 178 and rises on 54. For `K33-k2-03-r1-s3` DM-B static changes 180→304 DFS on INSERT and 361→187 on DELETE, both with 864 outputs. `K33-k2-03-r0-s2` DELETE increases legacy DFS 1,152→1,287 with no events. `K33-k2-03-r1-s2` INSERT reduces legacy DFS 3,042→2,754 and candidates 10,409→8,568 while increasing probes 12,853→13,707. These are directions of model work only.

The full per-undirected-anchor static ranks total 5,306 entries across case preparations, a maximum of 81 in one case. Representative-only deduplicated ranks would need 1,830 entries across the same cases, with maximum 54. At four bytes per entry those maxima are 324 and 216 bytes of rank payload, excluding descriptors, scratch and allocator overhead. Preprocessing tally is 22,015 versus 6,977 score/adjacency/key operations across cases, with per-case maxima 441 and 294. Sorting comparisons are excluded from this diagnostic tally and explicitly included in the Stage B cap design. Anchor omission has no persistent plan in the proposed implementation.

## Adversarial and mutation checks

| Witness | Actual control |
|---|---|
| First eligible edge has no PRESENT candidate, and later resolves by another relation | `triangle-k1-01-r0-s0` emits six events in C02, including emitting deferral paths. N04 and N09 lose events. |
| Eligible choice changes after commitments, so rank alone cannot select | N01–N03 and N22 fail the eligibility assertion. K4 tie control yields exact rank (0,1,3,2,4,5) with reversed declarations. |
| Disconnected U does not split budget or injectivity | Diamond diagonal exercises full matching. N07 and N08 construct invalid local products and verify they are absent from M0. N21 is equivalent to N08. |
| AU missing and wrong typed labels | N06, N10 and N11 produce tuple mismatches on triangle/diamond fixtures. |
| Asymmetry, separate same-triple orbits and full expansion | Asymmetric fixture has ten singleton directed orbits and one compatible launch. Diamond diagonal has three reps for ten compatible directed anchors and emits four valid tuples. Uniform K4 has one launch, two representative leaves and 24 expanded ordered tuples. |
| Fallback and anchor identity | N16 rejects incomplete plan publication in the isolated model. The full fallback case emits six raw unique tuples via all six triangle directed anchors. N17 fails exact rank anchor binding and N18 loses the reverse anchor. |
| Static ordering can worsen work | The K3,3 paired cases above retain exact output and show regressions in DFS/candidate/probe work. |

The DFS and output harness detected 18 targeted variants with matched full-mode positives. Three additional isolated controls detect N07, N08=N21 and N16. All 22 named obligations are covered by 21 distinct controls, with zero surviving variants after the full suite. Earlier attempts on individual fixtures can be insensitive, and their raw outcomes are retained. Negative controls include stale/invalid frontier, immediate assignment on MISSING, optional intersection, lost AU resolution, wrong typed labels, double count, missing undo, reordered coordinates, loose event boundary, omitted anchor, forward instead of inverse witness, and equal-count duplicate substitution. Stage B still needs native faults/delivery tests, cap/allocation injections and exact raw/managed/JSON parity.

Evidence has the manifest, raw results and mutation decisions, paired totals, commands, exit status, environment, source/script hashes and all preliminary attempts. An initial syntax error was preserved and corrected before bounded execution. [Source audit](rtt03_source_audit.md) · [Proof](rtt03_correctness_proof.md) · [Stage B proposal](rtt03b_implementation_plan.md)
