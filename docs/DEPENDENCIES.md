# Build dependencies

The root CMake build compiles one executable, `rapidflow-apx`. The C1 source is included in this tree. CMake configures and builds without network access after dependency setup.

| Path | Role |
|---|---|
| `src/cli` | Native JSON, raw and managed inputs, public CLI, update harness and bound IF-4 reports |
| `src` and `include/rapidflow_apx` | Query and orbit planning, authoritative graph, anchored DFS, transaction state, ordered tuple emission and shared runtime |
| `src/if3` and `include/if3` | Result processing and versioned IF-3 digest |
| `deps/rapidflow` | Verified graph and utility subset from [RapidFlow](https://github.com/shixuansun/RapidFlow) at `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1` |
| `OpenSSL::Crypto` | System `libcrypto` for SHA-256 provenance and input binding |
| `tests/smoke.py` | Optional test with the distributed triangle example and fixed expected results |

The qualified source has references from its streaming and query runtime to frontier, NLF state, neighbor and profiling helpers, so the build retains those helpers. The public C1 configuration fixes NLF to `none`, selects the legacy frontier and candidate validation policy and permits legacy anchor search through automatic fallback. Only the C1 settings are available through the CLI.

## Pinned setup

From the repository or extracted source archive, use `bash scripts/setup-upstream.sh` for a one-time fetch of the exact upstream object. The script stages the paths in the [dependency checksum file](../cmake/rapidflow-upstream.sha256) and verifies their bytes. CMake checks the same file hashes during configuration.

For offline setup, supply a local upstream Git repository containing the pinned object.

```sh
bash scripts/setup-upstream.sh /path/to/RapidFlow
```

An upstream directory already staged on a connected machine can also be transferred. Configure with `-DRAPIDFLOW_UPSTREAM_DIR=/path/to/staged/rapidflow` to use it. The staged source and the [upstream MIT notice](RAPIDFLOW_LICENSE.txt) should travel together. Notices in the upstream headers remain in place.

On the triangle fixture, LeakSanitizer reported 56 bytes leaked in two allocations from `Graph::buildEdgeIndex()` in both the release candidate and an instrumented build of the reference source. The upstream source and pin are unchanged.
