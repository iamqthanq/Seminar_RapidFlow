# RF65 E2 release candidate

This Linux x86-64 candidate runs C1, M2 with active DM-B, legacy frontier and validation, no NLF and legacy neighbor retrieval. The IF-3 digest uses `if3-siphash24-le-v1`. RF65 covers E2 standalone and IF-4/IF-5 fixtures. Real E1, the production IF-2 namespace, Kaggle, common resource enforcement and official approval remain separate prerequisites.

## Run the extracted package

From the package root run these commands. Use a new output directory.

```bash
sha256sum -c SHA256SUMS
ldd bin/rapidflow_apx_native
bin/rapidflow_apx_native --help
python3 scripts/run_e2_rc_samples.py /tmp/e2-rf65-sample-results
```

The sample runner executes the following configuration on every sample. It verifies exact ordered coordinates, event sets, active DM-B and independently computed IF-3 digests. Its receipts record the exact command for each transport and for the deliberately exhausted work budget.

```bash
bin/rapidflow_apx_native --engine m2 --anchor-mode dm-b --frontier-order legacy \
  --candidate-validation legacy --nlf-mode none --neighbor-mode legacy \
  --execution-purpose correctness --resource-policy full --if3-digest \
  --workload examples/T3_k1_rev/workload.json --output /tmp/e2-rf65-triangle.json
```

The raw invocation uses `-d examples/SPARSE_RAW_rev/data.graph -q examples/SPARSE_RAW_rev/query.graph -u examples/SPARSE_RAW_rev/stream.update -k 0` in place of `--workload`. The managed invocation replaces it with `--manifest` and the single manifest under `examples/SPARSE_RAW_rev/dataset/runs/`. For a legacy comparison use `--anchor-mode legacy` and retain the other configuration flags. Keep result files outside inputs.

## Build from source

Use a separate worktree from repository commit `141b9e3d3b55db20b95070a88e543d3cb260baa4`. Supply the pristine RapidFlow checkout at `baselines/rapidflow/source`, pinned to `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1`. Check both commits before compilation. The local validation used GCC with C++17 support, CMake 3.28.3, GNU binutils and the system OpenSSL Crypto development library. Use CMake from PATH or the team's existing repository-local installation. Missing Crypto discovery usually requires the development headers and CMake configuration for the target environment.

```bash
cmake -S tests/native/rapidflow_apx_engines -B build-rf65-release \
  -DCMAKE_BUILD_TYPE=Release -DCMAKE_CXX_FLAGS=-fstack-usage \
  -DCMAKE_EXPORT_COMPILE_COMMANDS=ON
cmake --build build-rf65-release --target rapidflow_apx_native -j2
sha256sum build-rf65-release/rapidflow_apx_native
ldd build-rf65-release/rapidflow_apx_native
```

The prebuilt artifact uses system libraries. A fresh local extraction establishes portability within the tested Linux host. Run the sample verifier again after building on another target before relying on it. A binary hash can differ due to embedded absolute source paths or toolchain metadata.

## Input formats

| Transport | IDs and labels | Workload and ordering |
|---|---|---|
| JSON | Signed integer IDs, including sparse and negative IDs. Typed integer and UTF-8 string labels. | A workload contains `initial_graph`, `query`, `updates`, `k` and a case ID. Graphs contain `vertices` and `edges`. Vertices use `id,label`; edges use `u,v,label`. Updates use `op,u,v,label`. Read the complete samples. |
| Raw | Signed decimal int64 IDs and labels. String labels use JSON or managed codec transport. | Pass G, Q and stream directly via `-d -q -u -k`. Static records are `v ID LABEL` and `e U V LABEL`. Declare vertices before incident edges. No graph header is required. Stream records `e U V LABEL` and `-e U V LABEL` insert and delete. Upstream header/degree files and vertex mutation streams require separate adapters. |
| Managed | Text IDs and label codes are decoded with manifest-associated mapping and typed codec. | Supply the manifest with its dependency tree intact. Relative paths and hashes bind the original graph, query and stream. Update order and orientation are preserved. |

Undirected graph edges must be unique, endpoints declared, and self-loops excluded. A matching workload uses a connected original query and `0 <= k < lambda(Q)`. Integer `0` and string `"0"` are distinct. Unicode labels are compared without normalization. Within a transport, expected deterministic sequence depends on the selected search mode. Across transports the exact set retains original query coordinates even if internal enumeration order differs.

## Output and failure behavior

The native correctness report provides query coordinate order, per-step entered/exited tuples, graph and codec state, execution counts, counters, timing and resource-policy fields. Native performance reporting omits correctness-only snapshots. An IF-4 bound run uses its own schema and reporting boundaries. The reported native streaming-loop wall time and IF-4 completed-step aggregation have different boundaries.

Inspect `error_category`, `execution` and per-step `commit_status` on failures. An aborted precommit step leaves the committed graph intact and publishes no successful digest. Postcommit delivery failure can leave the graph committed with an undelivered result. A native CLI failure can occur before a report exists. The package work-limit sample expects exit 4 and zero committed steps. Native bounded mode can impose per-process virtual-address-space, wall-time and work limits. These are distinct from concurrent group RAM and cumulative IF-4 step time.

For IF-4 fixture reproduction use the repository verifier `scripts/verify_if4_provenance.py` with a verified extraction of the original handoff and the actual build commit/tree. The fixture driver generates test pins, verifies active C1 and checks the output with the original IF-4/IF-5 tools. In the RF65 worktree, run the repository fixture workflow with the new output directory shown below. Team-controlled enrollment and trusted official pins remain external.

```bash
bash scripts/reproduce_e2_final_qualification.sh interfaces "$E" NEW_IF4_FIXTURE_OUTPUT
```

Here `E` is the sealed RF65 evidence directory containing the clean executable and original handoff extraction. The command is part of the source-worktree workflow. Package-only samples need no repository checkout.
