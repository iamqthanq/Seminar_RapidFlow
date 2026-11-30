# RF44 targeted validation

Integration baseline `acead54390e7997eb3aa640e55fc2cdcca47de6e`, candidate source `01d2064a8577bc82ca8e05a1af5d3cb070edac42`, and pinned upstream `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1`. Both Release executables were built separately on Ubuntu with GNU C++ 13.3.0 and CMake 3.28.3. Candidate executable SHA-256 `dfee0b8fdfa89c00860a9f02c8db040b5db983d57af782caa083515bbb6bd844`. Baseline executable SHA-256 `157ea676527d5fe587e214f4be2bfb24cde3694937783da692be90d7b84fe3ee`.

| Verification | Result |
| --- | --- |
| CLI policy, invalid requests and admission | 69/69 |
| Actual address space and timer | 13/13 |
| Work behavior and precedence | 20/20, plus counter overflow witness |
| BOUNDED / FULL semantic comparison | 220/220 executions across 44 engine/input/fixture combinations |
| Retained RF42 byte and terminal resource controls | 33/33 and 60/60 |
| Retained RF42 native Graph and hand/supplemental | 104/104 controls and 58/58 engine rows |
| Legacy and native seams | Eight snapshots, four native entry points and four foundation audit methods |

The process test samples the child's address-space soft and hard limits through procfs and observes actual calls to the kernel-backed timer function. Both one-second alarm cases terminated by SIGALRM with no finalized report. FULL omitted its timer and extra address-space restriction. Inherited limits and an independently requested stricter limit were observed directly. The combined test observed both the requested timer and the stricter soft cap.

On the C4 charged-work witness, BOUNDED failed at 500,001 units, rolled back the insertion and left the suffix unattempted. FULL with a limit of 500,001 failed at 500,002. Each sufficient finite and unlimited FULL run completed the two steps and emitted the exact single ordered tuple for each relevant event. M1 charged 519,842 units on each update and M2 charged 521,284. The counter witness tested zero, the exact uint64 boundary, overflow detection and diagnostic accumulation. Legacy and managed inputs both rejected attempts to bypass a finite workload budget with explicit unlimited.

The semantic comparison used C4, diamond, K4, mixed typed labels, INSERT, DELETE, k=0 and k>0, invalid updates and injected rollback. It compared baseline, implicit BOUNDED, explicit BOUNDED, FULL defaults and FULL finite requests within each input mode. Complete tuple arrays, graph state, update identities, lifecycle and counters were compared after normalizing resource metadata and timing. Independent M0 checked the valid representative workloads. The engine search files, graph storage, converter and historical experiment controls were outside the production diff.

## Optional NetFlow smoke

One NewSP NetFlow raw load-only attempt at 2 GiB RLIMIT_AS and 180-second harness timeout (240-second external watchdog) passed text intake, stream validation, graph initialization and query planning using `Nquery150_6/Q_0`, `Ninsertion.graph` and k=0. It returned exit 0 and `MATCHING_NOT_RUN`. External peak RSS was 606,900 KiB. This is evidence for load-only feasibility at that envelope. RF42's historical 512 MiB result remains separate.

The external review package is `~/Desktop/RapidFlow_RF44_Evidence_20261130_233042_BV5C/`. It contains exact commands, digests, raw logs and bounded and FULL comparisons. RF44 ran targeted tests. Historical full replay and official benchmarks were outside this campaign. Bare M2 V2 freeze and E2 authorization remain pending and false, respectively.
