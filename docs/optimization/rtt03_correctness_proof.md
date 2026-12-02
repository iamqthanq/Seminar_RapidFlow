# RTT-03A edge-commitment correctness

**MATHEMATICAL_PROOF.** Assume a finite simple undirected query and data graph, an admitted single-edge update, the same typed-label namespace and a connected query with $0 \le k < \lambda(Q)$. A mapping is injective, matches typed vertex labels and uses original-Q coordinates. Let $R_S(f)$ be query edges absent or present with the wrong label under $f$ on snapshot $S$. Extra data edges have no effect. [D-R contract](../dstar_problem_contract_v1.md)

For directed anchor $a\to b$, the assigned set initially is $A=\{a,b\}$ and $U=V(Q)\setminus A$. The three edge sets AA, AU and UU partition query edges. AA consists of the single simple anchor, matched by the update on the chosen snapshot. The deficit is `missing_AU + missing_UU`, and the boundary is exactly $k$. Every nonempty proper cut has at least $\lambda(Q)$ edges, so an all-MISSING cut already exceeds budget. This gives the frontier invariant below. No extra production bridge test is needed.

## State and transitions

A state has fixed search snapshot, fixed original query/anchor and update images, partial mapping $p$, precisely its used data vertices, assigned count $|\operatorname{dom}p|$, commitments UNKNOWN/PRESENT/MISSING per original edge ID, and `missing_count` equal to the number of MISSING commitments. At entry to a feasible child:

- PRESENT has two assigned endpoints with the prescribed typed edge.
- For an edge with two assigned endpoints, the commitment is resolved and agrees with their relation. A deferred MISSING can still cross the assigned/unassigned cut.
- Every assigned vertex has the required typed label and image distinct from all other assigned images.
- The active path preserves the anchor PRESENT and the missing budget.

Anchor initialization satisfies the invariant by update prevalidation and typed anchor binding. At a non-leaf the selector returns the first eligible UNKNOWN crossing edge in a total order. A PRESENT branch looks up effective neighbors, filters wrong edge/vertex labels and used vertices, and assigns one new image. For each incident edge to an already assigned vertex it validates a prior commitment or resolves an UNKNOWN. A previously committed MISSING contributes zero new missing units. An UNKNOWN resolved MISSING contributes one. The tentative child is admitted only if these checks and budget hold. The MISSING branch commits the selected edge but leaves the mapping and assigned count alone. When the other endpoint is eventually assigned, the old commitment is tested against the actual typed relation. Undo returns the parent partial mapping, used set, count and status before the next branch.

## Soundness and event boundary

At a full assignment every edge has been resolved, including an earlier deferred commitment when its second endpoint was assigned. Retain the production leaf's defensive all-edge check and strict count equality. The resulting ordered tuple is injective, vertex-label compatible, and has exactly $k$ deficits on the search snapshot. INSERT uses $G_\mathrm{after}$, DELETE uses $G_\mathrm{before}$. On the other snapshot only the update relation changes and this mapping loses exactly one matching query edge. Injectivity and graph simplicity prevent two query edges from using the same data relation. The other deficit count is $k+1$. This proves ENTERED or EXITED, and excludes mappings that remain valid on both snapshots.

## Completeness

Take a target event $f$. Injectivity determines the only directed query edge mapping to the update orientation, so the legacy dispatch or its DM-B orbit includes that anchor. At a target-compatible partial state, all chosen values and commitments agree with $f$. A crossing PRESENT commitment is impossible because PRESENT requires both endpoints assigned. If there were no eligible UNKNOWN crossing edge, every cut edge would be MISSING. The cut has at least $\lambda(Q)>k$ edges, contradicting the target-compatible budget. For the selected edge, a PRESENT relation in $f$ makes its exact target image an available neighbor. Incident resolution agrees with $f$ and extends the path. A MISSING relation in $f$ admits the deferred branch and stays within budget. This argument works when a preferred edge becomes ineligible or a higher-priority MISSING constraint is encountered. The maximum number of UNKNOWN edges strictly decreases on each recursion, including a deferred MISSING branch and a PRESENT branch resolving several constraints. The state must reach a valid leaf.

## Non-duplication and orbit transport

Within an anchored search, each full $f$ can follow only one commitment decision at each state. A PRESENT branch fixes its one image and candidates are unique. A conflicting deferred MISSING cannot later emit $f$, even if a later edge maps its endpoint. At first divergence, the other branch therefore cannot produce the same tuple. Across anchors, the ordered preimages of the data update uniquely determine query anchor and orientation.

With DM-B the chosen representative searches exactly the representative event set. For witness $\pi$ from representative anchor to a member, $f=g\circ\pi^{-1}$ transports the binding and $R_S(f)=\pi(R_S(g))$ separately on both snapshots. It preserves labels and injectivity. One fixed bijection per member preserves distinct representative leaves. Different members remain disjoint by their anchor images. Inverse expansion still emits full original-coordinate tuples, including distinct stabilizer-related mappings. Reduced metadata only affects finding $g$. Retain the existing exact sink guard.

## Why components cannot be solved independently

On the diamond diagonal, the two remaining degree-two vertices lie in separate singleton components. Give each singleton a candidate with one missing AU edge and $k=1$. Each fits a local budget but together they exceed the global budget. Give both singletons the same only fully adjacent candidate and $k=0$. Each local result is valid but reuse violates injectivity. The independent N07/N08 controls construct these cases, check the contaminated mapping against M0, and identify N21 as the same cross-component containment obligation as N08. Neither component-wise products nor exact distance, intersection or NLF on optional relations follow from the proof.

This proof addresses complete semantics. An ordering can change the point at which a finite budget or allocation failure stops enumeration. The transaction must discard the failed step's pending tuples and retain the same policy for recovery and completed prefixes.
