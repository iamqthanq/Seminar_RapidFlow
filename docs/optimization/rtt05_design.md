# RF60 RTT-05A design and correctness

## Source audit

**SOURCE_INSPECTION** at `871fb74216285248638679d23c7a42523fbc3fde`. In `extensions/rapidflow_apx/src/m2_event_engine.cpp:632–697`, neighbor retrieval and frontier edge label, used-data, target label and optional NLF checks precede extension. In `:699–814` the extension counter precedes mapping, used-data and frontier PRESENT writes. The assignment fault hook follows these writes and precedes construction of the undo vector. An ordinary extension appends at least the frontier record. The incident loop visits the query plan’s opposite-endpoint canonical order (`query_plan.cpp:181–198`), skips the frontier and unmapped endpoints, looks up the typed relation once, and compares existing commitments or records an UNKNOWN resolution. The first conflict or first budget exceedance ends validation. Existing commitments are not appended or changed. Rejected candidates restore the same fields as accepted ones. A successful descent is strictly narrower than a candidate extension. In `m2_event_engine.cpp:558–605` the defensive leaf checks query the graph again. The existing commitment rejection counter is a defensive leaf counter for MISSING contradicted by a present edge. Its historical zero does not cover incident conflict or budget rejections. The MISSING path at `:815–856` remains separate.

Each undirected query edge has a unique ID and appears once in each incident row. An eligible frontier and the new incident writes start UNKNOWN. A PRESENT commitment is established with both ends mapped in normal execution, so a PRESENT incident commitment with one endpoint unmapped is defensive. A MISSING commitment can cross the mapped cut and can conflict when its second endpoint is assigned. Residual NLF has mutable filter state and remains outside the proposed admission. Candidate enumeration and leaf verification stay unchanged. ORDER-C selection scratch is reused across selector calls. A branch trail must survive child calls and has a separate lifetime.

`transaction_manager.cpp:34–60, 184–283, 286–375` supplies graph/codec/sink rollback and a fixed callback snapshot. INSERT callback observes tentative G_after. DELETE callback observes G_before. Local DFS state unwinds out of a failed callback. A branch undo restores mapping, used-data, commitments and deficit on normal return. Transaction rollback handles graph effects and staged output. Delivery after commit has a different outcome from a failed search.

## Formal transition

**MATHEMATICAL_PROOF.** Let S=(f,U,C,r,a), with partial injective assignment f, used data set U, commitments C, missing count r and assigned count a. Start with an admitted candidate x for UNKNOWN crossing edge e=(u,v), with v unassigned. The snapshot G* is fixed for the callback. For each incident j=(v,w) other than e with w assigned, compute t(j) from the authoritative edge label between x and f(w). An absent edge or wrong typed label gives MISSING. Existing PRESENT/MISSING must agree with t(j). An existing MISSING is already in r. Only a new UNKNOWN resolved to MISSING spends budget. Use remaining budget k−r before decrementing it. Preserve the first failed incident and its reason.

```text
admit candidate with existing checks and ordering
remaining = k - parent.missing
for each incident of v in existing order:
    skip frontier and unmapped opposite endpoint
    actual = authoritative typed relation to candidate
    if commitment is known:
        reject if commitment disagrees
        continue
    if actual is MISSING:
        reject if remaining is zero
        decrement remaining
    append (original_edge_id, actual)
validate frame and reserve apply + undo work
apply mapping, used-data and frontier PRESENT
apply the staged resolutions
apply missing = k - remaining
descend with assigned + 1
on return restore staged edge IDs and frontier to UNKNOWN
restore parent missing, used-data and mapping
```

For each processed prefix the legacy mutated commitments equal parent commitments overlaid with the fused staged records, and legacy missing count equals parent r plus newly resolved misses. At the next lookup, both use the same x, same opposite endpoint already assigned in the parent and same snapshot. Because the incident row has unique edge IDs, an earlier write cannot change the current edge’s commitment. The same first failing relation is therefore found. The legacy over-budget path may write the failing resolution before rejecting. The fused path can reject before staging that record. Both read the same typed edge once. A rejection never changes S in the fused path. For success, overlaying the stage and frontier produces exactly the legacy successor including assigned count, and the stage contains every changed edge exactly once. All those prior statuses are UNKNOWN, so inverse restoration requires only their IDs and the saved missing count. Previously known commitments stay untouched.

Induct on the recursive calls. Equal states give equal selectors, candidate enumeration and acceptance decisions. The MISSING path is unmodified, so the children and leaves occur in the same order. The defensive leaf condition remains missing_count == k. Bare M2’s soundness, completeness and nonduplication transfer because the same ordered emissions occur. The D-R domain is 0 ≤ k < λ(Q); labels are typed, matching is injective and non-induced, and each result retains the original full coordinate order. A PRESENT descent assigns one vertex. A MISSING descent spends one missing unit. Both resolve a formerly UNKNOWN edge, including those resolved incidentally. Starting with two assigned vertices and one PRESENT anchor, descents are at most min(n−2+k, m−1), hence finite. For DM-B, representative leaves and their order are the same, so applying the unchanged certified inverse witness produces the same member tuples in the same sequence. The proof assumes fault-free uncensored traversal. Allocation reachability and resource interruption need separate native checks.

## Storage and cost

| Strategy | Reject path | Accepted path | Lifetime and bound | Verdict |
|---|---|---|---|---|
| S0 vector | Mapping, used and commitment mutations, trail growth and restore | Trail survives child | Up to m simultaneous changed-edge records, spare capacities and allocator costs additional | Baseline |
| S1 local fixed stage | Lookup and stage prefix, discard local frame on reject | Stage doubles as undo address list | Per call local records, independent of child and selector scratch | Propose |
| S2 reusable per depth | Reset offsets and stage prefix | Distinct frame until return | O(depth × maximum query degree) if rectangular, checked sizing and strict actual depth indexing | DEFER |
| S3 flat trail | Truncate rejected suffix | Child append after parent range | At most m simultaneous changed-edge records by uniqueness of active commitments, plus frame offsets; growth must preserve logical offsets | DEFER |

**HYPOTHESIS / FUTURE_NATIVE_OBLIGATION.** A bounded S1 candidate frame uses a fixed 63-element uint32_t array, initialized by writes to its used prefix only, and implicit frontier record. For n ≤ 64, a simple query has at most 2,016 edges. Check edge ID before packing ID and PRESENT/MISSING bit. A candidate has at most 62 non-frontier incident edges. Using k ≤ 62 is conservative under k < λ(Q) ≤ n−1. At most 125 DFS frames can be live by the bound above, so the proposed record payload is at most 31,500 bytes. This excludes frame metadata, compiler layout, alignment and existing recursive stack. Stage B must verify compiled stack usage and validate the cap before the stream starts. Candidate-local fixed storage belongs to S1, with no reusable branch arena, preparation allocation or global state.

Both algorithms inspect O(Σ p_i) incident records for C=A+R admitted candidates, where p_i is the visited prefix length and q_i is the number of new resolutions. Both do O(Σ q_i+C) branch bookkeeping in the worst case. Fused writes a stage prefix and applies and restores only on accepted branches. It keeps the current baseline’s necessary lookups. It avoids the second pass of a standalone precheck. Benefits depend on avoidable writes and allocation growth versus staging work, stack cost, and containment overhead. No weights or runtime extrapolation are used.

RF48 `micro_validation/review02_support_bound_ops.json` and `validate_r1_review02_support_and_fused_loop.py` tested LV-A as an independent precheck. Diamond hub k=1 reported 1,531 edge lookups in its baseline and 1,629 with precheck, with 310 DFS calls in both. A fused arm reported 1,519 in that model, whose counters and implementation are distinct from this proof. The accepted RF60 design keeps equal incident lookups and does not add pruning. The E2 design’s candidate checks and the RapidFlow paper’s exact local filters motivate examining the candidate pipeline. Their exact-match filtering cannot be transferred directly to approximate MISSING deferral. [E2 design notes](https://docs.google.com/document/d/1pKphmnZmney9XUvPF6Bi-8yEfxmNfIvz4_1kGKq4lTk/edit) · [RapidFlow paper, Algorithm 2](https://www.vldb.org/pvldb/vol15/p2415-sun.pdf)
