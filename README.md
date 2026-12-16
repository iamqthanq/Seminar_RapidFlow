# RapidFlow-APX

RapidFlow-APX implements **Approximate Continuous Subgraph Matching** on undirected, labeled graphs. Given a query, an initial data graph, and an ordered stream of edge updates, it reports the mappings that enter or leave the match set after each update.

An injective mapping must preserve vertex labels. A query edge counts toward Edge Recall when the corresponding data edge has the same label. The integer budget `k` allows up to `k` absent or differently labeled query edges, with `0 <= k < λ(Q)`, the edge connectivity of the query. Extra data edges are allowed.

The native C++ implementation uses Event Boundary Search and directed anchor orbit reduction (DM-B). It emits every distinct ordered mapping, including symmetric mappings. If optional orbit preparation hits its cap, it uses exact legacy anchor search and reports that fallback.

## Requirements

- Linux, a C++17-capable compiler, CMake 3.16 or newer, and OpenSSL development headers and `libcrypto`.
- Bash, Git and GNU core utilities for dependency setup. The dependency script retrieves a checksum-verified subset of RapidFlow at the pinned commit. An [offline setup](docs/DEPENDENCIES.md) is also available.
- Python 3.8 or newer to run the optional smoke test.

The release was checked on Linux x86-64 with GCC 13.3, CMake 3.28 and OpenSSL 3.

## Installation

```sh
git clone https://github.com/iamqthanq/Seminar_RapidFlow.git RapidFlow-APX
cd RapidFlow-APX
bash scripts/setup-upstream.sh
cmake -S . -B build -DCMAKE_BUILD_TYPE=Release -DBUILD_TESTING=ON
cmake --build build --parallel 1
cmake --install build --prefix install
./install/bin/rapidflow-apx --version
```

Use `-DBUILD_TESTING=OFF` for a build without Python. The installation includes the executable, example and documentation.

## Quick start

```sh
./install/bin/rapidflow-apx --workload examples/triangle.json --if3-digest --output triangle-result.json
```

The [example](examples/triangle.json) uses a triangle query with `k=1`. Inserting an edge yields six `ENTERED` mappings. Deleting that edge yields six `EXITED` mappings. The report includes ordered tuples, counts and an IF-3 digest for each update.

## Input and output

- **Workload JSON** uses `initial_graph`, `query`, `k` and `updates`. Vertices have `id` and `label`. Edges have `u`, `v` and `label`. Updates add an `op` of `+` or `-`. JSON supports signed external IDs and distinguishes numeric labels from string labels.
- **Raw text** uses `-d` for the initial graph, `-q` for the query, `-u` for the stream and `-k` for the budget. Graph records are `v id label` and `e u v label`. Stream records are `e u v label` for insertion and `-e u v label` for deletion. Raw IDs and label tokens are unsigned integers.
- **Managed input** uses `--manifest` with an `rf40-dataset-manifest-v1` package. Its codec and registered input hashes bind the data, query and stream. Query and budget come from the manifest or the applicable CLI options.

In correctness mode, `entered_tuples` and `exited_tuples` hold data vertex IDs in the original query's reported canonical order. Read `status`, `execution.completed_steps` and per-step commit states before consuming results. `--if3-digest` adds the digest to explicit output. The [algorithm guide](docs/ALGORITHM.md) describes bound IF-4 digest-only mode and the observation used by IF-5.

## Algorithm

For an insertion, Event Boundary Search inspects the graph with the edge present. For a deletion, it inspects the graph before removing the edge. The anchored DFS assigns vertices and tracks PRESENT and MISSING query edges using the fixed C1 frontier and validation policy. DM-B searches one representative per applicable directed anchor orbit and reconstructs the other ordered mappings with inverse witnesses. The transaction publishes an update's events after commit. See the [algorithm guide](docs/ALGORITHM.md).

## Testing and reproducibility

```sh
(cd build && ctest --output-on-failure)
sha256sum -c docs/SOURCE_SHA256SUMS
```

The smoke test checks both event sets, commit status and the expected IF-3 digest. The [provenance record](docs/PROVENANCE.md) identifies the tested C1 source, the reference executable and the checksum inventory. Each local rebuild has its own build identity.

## Known limitations

- The search can grow combinatorially, even on an update that produces zero events. High-degree vertices can amplify this cost.
- Large ordered event sets can require substantial time and memory. Digest-only mode still enumerates event keys for duplicate protection.
- Large query automorphism groups can exceed the orbit metadata cap. Legacy fallback may start more anchor searches.
- LeakSanitizer found a graph-index allocation leak in the pinned upstream on a small fixture. See the [dependency notes](docs/DEPENDENCIES.md).

## Attribution and license

RapidFlow-APX uses graph and utility code from [RapidFlow](https://github.com/shixuansun/RapidFlow). Cite the upstream work as Shixuan Sun, Xibo Sun, Bingsheng He and Qiong Luo, *RapidFlow: An Efficient Approach to Continuous Subgraph Matching*, PVLDB 15(11), 2415–2427, 2022. [Publication record](https://dblp.org/rec/journals/pvldb/SunSHL22.html)

The [upstream MIT notice](docs/RAPIDFLOW_LICENSE.txt) applies to the upstream code. RapidFlow-APX's project-wide license remains pending a decision by the repository owner.
