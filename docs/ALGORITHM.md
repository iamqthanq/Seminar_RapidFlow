# RapidFlow-APX algorithm

An embedding is an ordered injective map from the original query coordinates into data vertices with identical vertex labels. Every query edge whose corresponding data edge is absent or has a different label consumes one unit of the budget. Extra data edges are permitted. The query must satisfy `0 <= k < λ(Q)`. For each valid edge update the engine reports membership transitions `ENTERED` and `EXITED`.

Event Boundary Search considers embeddings anchored to the updated edge. For insertion it searches the state with the inserted edge present. For deletion it searches the state immediately before the edge is removed. Anchored DFS uses PRESENT and MISSING commitments, legacy canonical frontier selection and legacy candidate validation. It checks labels, injectivity, mapped incident edges and the threshold boundary. The transaction publishes output for a committed update. Failure before commit rolls the graph and staged output back.

DM-B partitions compatible directed query anchors by labeled query automorphisms, searches the representatives and reconstructs the full ordered output using inverse witnesses. Query metadata caps and optional allocation failures select the established legacy path, which tries compatible directed anchors individually. Integrity faults fail closed. Orbit reduction preserves the distinct ordered tuples represented by automorphisms.

IF-3 uses the historical `if3-siphash24-le-v1` contract, including digest count and both hash accumulators. IF-4 digest-only reports and native binding observations carry the identities required by the E2 owner adapter. The standalone product uses the source-proven C1 search and IF-4 fallback path.

The source inventory selects the M2 runtime, graph and transaction code, input harness, IF-3 and the upstream graph dependencies. The CMake link target excludes the M1 enumerator and native research test executables. Shared runtime still links NLF state and frontier support because the preserved implementation references them. Public options only admit the C1 configuration.

## Digest-only runs

The native IF-4 path requires `--execution-purpose performance` and `--resource-policy full`. Supply `--if4-run-id`, `--if4-case-id`, `--if4-binding` and `--if4-binding-sha256`, and choose `<run-id>.run.jsonl` as the output filename. The binding covers the graph, query, coordinates and update sequence. The report carries counts and digests for each step and a final summary. Bound runs emit a native observation with identity, effective mode and fallback reason for an IF-5 verifier. The external owner adapter and verifier provide receipts and the IF-5 ledger.

The default bounded correctness policy is the qualified native policy. Its per-process limits differ from an external supervisor's process-tree measurements. An interrupted or failed run can contain a committed prefix. Inspect the per-step and final statuses before consuming the result.
