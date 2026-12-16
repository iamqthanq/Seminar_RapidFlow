# Bare M2 V2 freeze validation

RF46 recommends the candidate for independent review. The final freeze is pending manager acceptance.

## Source and preservation

The assigned worktree started clean on `feature/rf46-bare-m2-v2-freeze` at integration `4b3f09545b8475b74c1ea145fa85c05313a1e36c`. PR #45 merged that revision into `QuangThang` and Issue #44 is closed. RF44 reviewed revision `71d0d0b7634035712f6e6ee8794e0e92db12ede9` and the selected source have the identical tree `441c76110a2f2ecc7b5ea47f08428146d82fb969`. From RF44 tested production revision `01d2064a8577bc82ca8e05a1af5d3cb070edac42`, the four added paths are two RF44 documents and two standalone witness sources. The native CMake configuration and production paths match.

Upstream `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1` was clean. V1's detached worktree and local tag both resolve to `08062cb51351bf2af4e5235cea255015ab7fe2e4`. The two corpus files counted 420 cases each and matched the historical SHA-256 values. The RF46 tracked delta consists only of two documents and one provenance configuration. The historical P4a/P4b registries, authorization, schedule, consumers, source and case inventory remain preserved. Older handoff documents describe their respective snapshots, including P3 and pre-native loader assumptions. The accepted D-R and RF40/RF42/RF44 contracts, source and current GitHub state govern this candidate.

## Fresh artifact

The clean selected source was built once with GNU C++ 13.3.0, CMake 3.28.3, Ubuntu Linux x86_64, Release and two jobs using the existing native target. Effective flags include `-O3 -DNDEBUG -std=gnu++17 -Wall -Wextra`. The tested sealed artifact is 1,326,312 bytes and its SHA-256 is `af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223`. The accepted RF44 executable was hash-verified as `dfee0b8fdfa89c00860a9f02c8db040b5db983d57af782caa083515bbb6bd844`.

The ELF digests and section digests differ. Both builds used the same optimization flags and link command and embedded distinct absolute worktree paths for `p4b_tests.cpp`. The ELF notes, section hashes, compiler and linker configurations and dependencies are captured in the external evidence. That establishes a concrete build-environment difference. The verification below tests behavior on selected cases, and the build investigation does not establish byte reproducibility or attribute every changed byte.

## Newly executed RF46 checks

| Check | Result |
| --- | --- |
| Binary launches with effective Bare M2 | 16/16, eight on each executable |
| Exact RF44/RF46 report pairs except timing/RSS | 8/8 |
| Correctness executions checked independently by M0 | 12/12, six on each executable covering 22 total step checks |
| Expected fault rollback | 2/2, included in the 16 launches |
| Fresh BOUNDED vs finite FULL and correctness vs performance comparisons | 2/2, derived from the same launches |

Six distinct fixtures form the matrix. Legacy diamond (k=0), raw C4 (k=1), and raw K4 (k=1) cover distinct motif topology and event boundaries. A managed sparse-ID diamond has mixed integer/string vertex and edge labels and emits both event types. The legacy rollback fault fixture checks `FAULT_INJECTED`, zero commits and emissions, and the restored graph. Raw triangle churn covers a nontrivial DELETE/INSERT/DELETE sequence, repeated under BOUNDED, finite FULL and performance purpose. All launches specify M2/none/legacy. FULL smoke used 512 MiB address space, 10 s and 1,000,000 work units. BOUNDED used its historical caps with 10 s specified. Each native smoke invocation had a 15-second watchdog.

Reports matched on update identities, effective modes, ordered tuple arrays, lifecycle, policy fields, counters and graph snapshots where present. M0 independently reconstructed the active set on successful correctness executions and checked external coordinates and graph state. The performance case emitted six ENTERED tuples and 12 EXITED tuples across three committed and delivered updates with profiling and deep diagnostics disabled. No timing improvement is inferred.

## Historical evidence reviewed

| Group | Recorded scope |
| --- | --- |
| DSTAR-02 Python | Execution HEAD `cbe95355192e6b00784875e8d19b3298af613de4`. Both engines and independent M0 agreed on 840 archived cases with 8,002 truth events, and 672 steps across 56 streams with active-set reconstruction. The input files and their hashes are available. The original random generator was not verified. |
| P3 native | Tracked execution provenance gives `dcba19e6e694fed19ae8cbce19dd4a39f3fdb56b`, binary SHA-256 `251024643a457bb03df659a5c6e3e61cfc168645d1582696244746492119fbbc`. The report lists the earlier logic revision separately. Historical coverage includes 25 hand cases, 840 per engine against M0 and 672 stream steps per engine. |
| RF40 R2.1 | Ten checksum entries and recorded converter controls, including 52 unit methods and targeted registration checks. |
| RF42 | R0 ledger has 990 workload IDs, 1,980 passing engine rows, and 1,976 M0 rows covering 4,136 steps. R1 targeted terminal resource behavior. R1.1 covered byte admission and sealed/default binary provenance. The R1 and R1.1 archives and R0 manifest were verified. The R1.1 independent ledgers were inspected directly. |
| RF44 implementation and independent review | Implementation archive has 3,812 verified entries. The implementation and the independent rerun each report 69 CLI, 13 process, 20 work and 220 parity executions. The 180 M0 executions are a subset of each parity matrix. The counter witness is separate. The implementation evidence also contains RF42 suites (33 byte, 60 resource, 104 Graph and 58 differential rows), eight legacy snapshots, four native entry points and four foundation methods. |

The two named independent review directories have raw ledgers and no archive-level SHA256SUMS. RF46 reconciled their recorded results directly. The detailed external inventory lists each source and binary identity where available. Historical campaigns remain evidence for their recorded artifacts. RF46 did not replay them.

The archived RF44 NewSP NetFlow run passed text intake, stream validation, authoritative graph initialization and query planning under 2 GiB RLIMIT_AS, a 180 s harness timeout and a 240 s watchdog. It took 5.62 s at 606,900 KiB peak RSS. Zero matching steps were attempted or committed. RF46 verified the recorded lifecycle and did not repeat the run. Matching feasibility at that scale and performance relative to V1 or future E2 remain unmeasured.

## Gate disposition

All ten RF46 scoped gates passed: exact identity, historical preservation, fresh build, effective Bare configuration, independent occurrence correctness, accepted-binary parity, resource and purpose parity, a fair comparison contract, scope compliance and evidence integrity. The review package is `~/Desktop/RapidFlow_RF46_Evidence_20261201_001423_0Cbf/`. Its ledgers, raw reports, build provenance and checksum manifest support independent verification. See the [reproduction and comparison contract](bare_m2_v2_freeze_contract.md). No official benchmark was activated. E2 implementation remains unauthorized.
