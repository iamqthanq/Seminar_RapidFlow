# RTT-03A metadata and static frontier decision

**H03-A = DEFER.** Reuse `ApxQueryPlan` for incidence and original IDs. The isolated QR-L1 view skips one anchor status probe when scanning reaches it. A new reduced plan would repeat the incident structure. Reconsider the view only if native profiling identifies selector cost.

**H03-B = GO for a small opt-in native experiment after approval.** Static rank changes the searched neighbor list and the order of commitment resolution. Offline results support testing native cost. They show both improvements and regressions. [Offline report](rtt03_offline_evaluation.md)

| Option | Construction and storage | Assessment |
|---|---|---|
| Shared query metadata | Reuse canonical edges and incidence at zero new payload. Packing typed edge labels into incident records adds O(m) storage and can eliminate one edge-record lookup for an eligible incidence. | Reuse the existing tables. Defer label packing pending native lookup measurements. |
| Per-directed anchor metadata | Copy AA/AU/UU, adjacency, components and ranks. At d=2m this costs at least O(d(n+m)) prep and payload. | Dynamic eligibility still needs mapping and statuses. Both directions have the same A. Reject duplicated incidence and per-direction copies. |
| Representative-only rank | At active DM-B build for distinct original undirected edge IDs of certified reps. A member uses only its existing inverse witness. | Viable after DM-B initialization. If DM-B fell back, size for all legacy edges or select the canonical selector. |
| No new reduced query | For metadata-only, launch lends its anchor edge ID and selector scans [0,e), then (e,m). Static-only uses a full priority list. | Preferred. Combined mode can omit the certified first ranked entry, which is the anchor. |

AA/AU/UU remain proof and fixture partitions. The implicit QR-L1 skip leaves incident work and defensive leaf checks unchanged. Repeated incident metadata could reduce constant factors only if it eliminates an actual lookup after the dynamic check.

## Deterministic static rank

Start the placed set with the two anchor endpoints in ascending canonical rank. Repeatedly choose the unplaced vertex with least lexicographic key `(-number of neighbors already placed, -query degree, canonical rank)`. Rank every edge by `(later endpoint placement index, earlier endpoint placement index, original edge ID)`. This RI-inspired rule depends only on Q and the unordered anchor. Reversing the anchor directions does not change it. Typed labels remain mandatory at candidate and commitment checks. Ties are fixed by original canonical rank. Earlier placement may expose more already mapped incident constraints or select a larger data neighbor list.

The baseline scans ascending canonical edge IDs. Both selectors check `status[id] == UNKNOWN` and exclusive-or assignment of endpoints at every state. On MISSING, rescan from the start with unchanged mapping and skip the newly decided edge. Keep the empty-frontier invariant.

## Ownership, certificate and caps

Build after native query sealing and DM-B effective-mode selection, before streaming. The engine owns immutable rank offsets and original edge IDs for the sealed query lifetime. Pass a borrowed const launch-local view through recursion. No graph, mutable mapping, snapshot or transaction pointers survive a call. Rebuilding a query requires a new execution or a new immutable rank plan. Certify that every needed ID has one row, each row is a complete permutation of original IDs, the anchor is first, and offsets/bounds are valid. Independent tests compare the exact expected rank. Verify row identity before borrowing.

With s=m for legacy, or s distinct representative edge IDs for active DM-B, final storage is O(sm+m) using u32 ranks and a query-edge-to-row table with a sentinel. Both orientations share a row. The prototype recomputes backward counts and costs O(s·[n(n+m)+m log m]). A proposed native builder updates backward counts via incidence and scans the unplaced set once per placement step, giving O(s·[n²+m log m]) plus O(sm) certification. The final plan and one reused O(n+m) scratch region coexist at peak. A diagnostic must report both and measure actual allocation separately.

Provisional Stage B caps for review are n ≤ 64, m ≤ 512, at most 1 MiB logical peak for rank state plus scratch, and 1,000,000 logical prep operations. Compute dimensions and bytes with checked products before allocating. Include capacities, offsets and scratch. Bound sorting comparisons and certificate work explicitly. These caps restrict the optional build even under FULL.

Publish only a complete certified plan. DISABLED, COMPLETE, CAP, OPTIONAL_ALLOC, INTEGRITY and BASELINE_FAILURE are distinct outcomes. Pre-stream cap or recoverable optional allocation failure discards scratch and chooses the complete canonical selector for the effective anchor mode. Integrity failure surfaces before the first update. Online allocation or baseline errors retain their current classifications. Expose requested and effective anchor and order modes independently. No partial rank, early pruning or online mode switch.

## Cost and break-even

Let n be query vertices, m edges, d=2m directed anchors, r representatives, S DFS states, C candidate evaluations and T full outputs. Query validation still uses rooted unit-capacity flows for lambda, then canonical order and incidence construction. Rank lookup can be O(1) at launch. Both selectors have up to m probes per call and total O(mS); omission removes at most one probe. Two-endpoint resolution visits O(deg(v)) per tentative assignment, with graph lookups only for mapped opposite endpoints and possible early rejection. Neighbor retrieval/sort, candidate checks, status resolution/undo, and O(m) defensive leaf checks remain. The new rank can change S, C and neighbor sizes without changing T.

Legacy and DM-B dispatch remain unchanged. DM-B gather costs Θ(Tn). Injectivity/decoding, exact tuple keys, hash and explicit delivery still process full coordinates and require Ω(Tn) for full output. Hashing is linear in encoded coordinates. Set comparison and allocation add costs. Initialization, per-step mutation/search/output staging, and report delivery remain separate.

Break-even requires aggregate native savings in retrieval, candidate/incident checks and DFS to exceed prep plus extra rank lookup/probe/cache costs. Short streams have little amortization. K2 has no frontier. No-match and small queries may save little. Hubs can increase retrieval costs. Symmetric queries need fewer plans but also make fewer launches. Asymmetric queries have less orbit reuse although ordering still applies. Output-heavy runs retain their coordinate lower bound. A large query may choose complete fallback under the same resource envelope.

A shared degree-sum candidate would rank edges by `(-deg(u)-deg(v), edge_id)`. It needs O(m) storage and O(n+m log m) preparation with the existing incidence. Worst-case selection remains O(m). It could prioritize structurally constrained vertices on asymmetric queries, but it loses anchor-relative backward-neighbor information and can prefer expansions with large data neighborhoods. It is an untested alternative, excluded from the proposed Stage B initial comparison.
