# Bare M2 V2 freeze contract

Bare M2 V2 is the algorithmic reference for future E2 evaluation on the accepted RF40 converter, RF42 native input and RF44 resource policy. Inputs and execution policies are common infrastructure in that comparison. The V1-to-V2 transition establishes separate artifact identities. Runtime, memory and algorithmic speedup across those identities have not been measured by RF46.

| Identity | Frozen candidate value |
| --- | --- |
| Repository | iamqthanq/Seminar_RapidFlow |
| Source revision | `4b3f09545b8475b74c1ea145fa85c05313a1e36c` |
| Source tree | `441c76110a2f2ecc7b5ea47f08428146d82fb969` |
| Upstream RapidFlow | `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1` |
| Tested Release executable SHA-256 | `af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223` |
| Runtime flags | `--engine m2 --nlf-mode none --neighbor-mode legacy` |
| Build | Linux Ubuntu, GNU C++ 13.3.0, CMake 3.28.3, Release, native CMake target `rapidflow_apx_native` |

Inspect the effective engine, NLF and neighbor modes in the result. Bare means the original direct event search with the original query plan, NLF disabled and legacy neighbors. The machine-readable record is a provenance artifact for reviewers. The source revision above remains the executable's source when later commits add documentation. Bare M2 V1 retains source `08062cb51351bf2af4e5235cea255015ab7fe2e4`, local tag `baseline-bare-m2-p4b` and its historical detached worktree and evidence.

## Mathematical and output contract

The query and data graphs are simple, undirected and labeled. The update stream operates on individual edges with a fixed data vertex universe and fixed vertex labels. An embedding is an injective query-to-data mapping with exact typed vertex-label compatibility. A query edge contributes one missing edge when its image is absent or has a different typed edge label. Integer labels and string labels remain distinct. For a query with $m$ edges, Edge Recall is $1-|R(f)|/m$. In domain D-R, $0 \le k < \lambda(Q)$, where $\lambda(Q)$ is the query edge connectivity. A mapping passes with $|R(f)|\le k$. The matched query edges therefore span a connected subgraph, and extra data edges are allowed.

ENTERED and EXITED are the differences between the valid embedding sets after and before each update. Bare M2 anchors on a query edge with a compatible update label. The Event Boundary Lemma identifies a transition at exactly $k$ missing edges in the after-insert or before-delete snapshot, where the anchor is present. M2 directly enumerates those boundary events.

Each output tuple lists external data IDs in ascending external query-ID coordinate order. Automorphism-distinct ordered mappings remain distinct. For semantic parity the outer collections may be compared as sets after checking uniqueness. Keep each tuple's coordinates fixed and compare the actual output arrays when verifying traversal parity. The output enumerates events completely for successful steps, separately from static embedding snapshots and event counts. Updates publish occurrences on commit. A failed rollback-capable step restores its pre-step graph and publishes no uncommitted occurrences. The earlier committed prefix remains. Terminal resource failure stops later steps and identifies the unattempted suffix, with `terminal_resource_failure` identifying a later resource stop when root reporting preserves an earlier error. Delivery status and commit status both matter. [D-R problem contract](dstar_problem_contract_v1.md), [engine contract](dstar02_engine_contract.md), [native system contract](rapidflow_apx_contract.md).

## Inputs, order and execution

Supported input modes are legacy JSON, raw Graph G/Q/S, complete managed Graph manifest, and registered G+S with explicit Q and k. Record input bytes and digests, decoded external IDs, typed label policy, update orientation and sequence. Legacy JSON uses encounter order. Graph `--ordering-policy input` uses file declaration order, while `canonical` interns by ascending external ID. The effective search order can change counters and censoring even with equivalent graph semantics. Query coordinates are always based on canonical external query ID. [Native input contract](native_graph_input_contract.md), [RF40 storage contract](data_storage_contract.md).

BOUNDED is the default and retains the historical 512 MiB process address-space limit, 30 s default with 1–60 s overrides, a canonical 500,000 work cap constrained by applicable CLI and workload limits, and historical admission and reporting. FULL is opt-in. Absent explicit memory and timer settings, it leaves inherited OS address space and uses no additional alarm. Work is unlimited when no applicable explicit limit exists. A finite workload budget is respected and explicit CLI unlimited conflicts with it. Independent memory, timeout and work options and the native representation guards are specified by RF44. RLIMIT_AS measures virtual address space. Peak RSS is a separate process measurement.

Correctness includes deep diagnostics, with profiling off by default. Performance enforces PROFILE_OFF and disables deep diagnostics, defers reporting outside the streaming loop and still delivers complete ordered occurrences. Diagnostic uses profiling without deep graph diagnostics. Report intake, overall and subphase initialization, streaming and reporting according to the existing timing boundaries. Final filesystem delivery is outside the internal reporting interval. RF44's optional logical budget compares charged work at the existing sites. Unlimited still accounts for work. Diagnostic counters detect overflow and serialize wide exact values without wrapping; step logical work overflow fails closed. These accounting changes are distinct from search decisions, and their overhead was not measured here. [RF44 policy contract](resource_policy_contract.md), [timing boundary map](rapidflow_apx_p4b_3b0_r1_timing_resource_map.md).

## Reproduction

From a clean checkout of the stated source revision with the pristine, pinned upstream under `baselines/rapidflow/source`, select the local CMake and C++ tools. Use a fresh build destination.

```bash
test "$(git rev-parse HEAD)" = 4b3f09545b8475b74c1ea145fa85c05313a1e36c
test -z "$(git status --porcelain)"
test "$(git -C baselines/rapidflow/source rev-parse HEAD)" = 2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1
test -z "$(git -C baselines/rapidflow/source status --porcelain)"
build="$(mktemp -d)"
"${CMAKE_BIN:-cmake}" -S tests/native/rapidflow_apx_engines -B "$build" -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_COMPILER=/usr/bin/c++
"${CMAKE_BIN:-cmake}" --build "$build" --target rapidflow_apx_native -j 2
sha256sum "$build/rapidflow_apx_native"
```

For the sealed RF46 artifact, run `sha256sum -c --quiet SHA256SUMS` from the evidence root, then use `artifacts/rapidflow_apx_native`. Rebuilds can have different executable digests. Use the digest of the actual artifact alongside source, toolchain and exact configuration. From the repository root, the external `reproduction_commands/smoke.sh` reproduces the compact checks with a fresh output directory, the sealed binary, archived RF44 executable and RF42 legacy fixtures.

```bash
exe=/path/to/evidence/artifacts/rapidflow_apx_native
bare=(--engine m2 --nlf-mode none --neighbor-mode legacy)
"$exe" "${bare[@]}" --workload workload.json --resource-policy bounded --output bounded.json
graph=(-d data.graph -q query.graph -u stream.update -k 1 --ordering-policy input)
"$exe" "${bare[@]}" "${graph[@]}" --resource-policy full --output full.json
"$exe" "${bare[@]}" "${graph[@]}" --resource-policy full --memory-limit-mib 4096 \
  --wall-timeout-seconds 3600 --max-work 10000000 --execution-purpose performance --output finite_full.json
```

## Future comparison

Hold input identities and ordering, effective resource constraints, purpose, profiling, accounting, output requirements, delivery, build and common infrastructure equivalent across V2 and E2. Record hashes, stream prefix, topology, typed labels, $k$, $\lambda(Q)$, requested updates and actual committed/delivered updates. Report algorithm-specific preprocessing and index costs. Compare like timing boundaries and record supervisor wall and peak RSS. Use independent correctness checks, controlled repetitions and execution order, explicit features and ablations, and include adverse cases. Classify work censoring, timeouts, resource failures, invalid input, delivery failures, partial prefixes and unattempted steps separately. Use comparable complete runs for direct speedup ratios. Document different work primitives before comparing counters. A later matched-infrastructure reference may be recorded separately if infrastructure changes.

The external evidence contains the detailed comparison contract, source and build provenance and exact smoke commands. [Validation report](bare_m2_v2_freeze_validation.md).

RF46 recommends a candidate pending independent review and manager acceptance. Historical NetFlow evidence supports load-only feasibility under its stated envelope. This gate establishes neither large-scale matching throughput nor E2 novelty or implementation authorization.
