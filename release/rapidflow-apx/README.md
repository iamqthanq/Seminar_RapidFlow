# RapidFlow-APX v1.0.0-rc.1

RapidFlow-APX reports the ordered mappings that enter or leave the D-R threshold after each update to an undirected, labeled data graph. The fixed C1 configuration requests directed anchor orbits with exact legacy fallback when optional orbit preparation cannot complete.

## Build from the repository

Use a full Git checkout of the RF71 branch, a local RapidFlow upstream Git repository containing the pinned commit, CMake 3.16+, a C++17 compiler and OpenSSL libcrypto development files. The prepare step exports selected source files by Git object and creates a directory that builds independently of either checkout. Run these commands from the repository root.

```sh
bash release/rapidflow-apx/prepare-source.sh /path/to/rapidflow-git /path/to/new-rapidflow-apx-src
cd /path/to/new-rapidflow-apx-src
sha256sum -c SOURCE_SHA256SUMS
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release
cmake --build build --parallel 1
./build/rapidflow-apx --version
```

A prepared source archive starts at the checksum and CMake steps. The installation target installs the one executable, documents, examples and the pinned upstream MIT notice. The upstream header notices are preserved in the source archive.

## Run on a small typed workload

```sh
./build/rapidflow-apx --workload examples/triangle.json --if3-digest --output triangle-result.json
```

The insertion produces six `ENTERED` mappings and the deletion produces six `EXITED` mappings. JSON preserves signed external IDs and the distinction between integer and string labels. Raw mode uses `-d DATA -q QUERY -u STREAM -k K`. Its original-ID text format uses `v id label` and `e id id label` in graph files, and `e id id label` or `-e id id label` in streams. Managed mode uses `--manifest MANIFEST`, with query and k resolved through the existing manifest contract.

Normal correctness output carries ordered tuples. `--if3-digest` adds the versioned digest. For digest-only IF-4 use `--execution-purpose performance --resource-policy full --if4-run-id ID --if4-case-id CASE --if4-binding FILE --if4-binding-sha256 HASH --output ID.run.jsonl`. The binding certifies graph, query, coordinates and stream. Existing E2 owner adapters may pass the literal C1 flags for their receipts. The native observation retains `engine=E2`, effective mode and fallback reason for IF-5 verification.

The default bounded policy applies the original native resource limits. Use `--resource-policy full` for uncapped native operation or with explicitly requested native limits. IF-4 admission requires full policy and enforces its incompatibility rules. `--continue-on-error` applies to supported non-IF-4 runs. Inspect the report status, committed steps and exit status before consuming output.

Large symmetric queries can hit orbit metadata caps and fall back to legacy anchor dispatch. Degree skew can drive expensive search with zero events. Large genuine ordered output can exhaust time or memory even in digest-only mode because exact per-step duplicate checks retain keys. Those limitations apply to C1.

[Algorithm](ALGORITHM.md) · [Provenance](PROVENANCE.md)
