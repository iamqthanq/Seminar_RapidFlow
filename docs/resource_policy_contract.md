# RapidFlow-APX execution resource policy

`rapidflow_apx_native` supports `--resource-policy bounded|full` on Linux. The default is `bounded`. Both policies use the same M1/M2 execution path across legacy JSON, raw Graph, complete managed manifests, and registered G+S with an explicit Q and k. Resource policy is independent of execution purpose and profiling.

| Restriction | BOUNDED | FULL without extra flags |
| --- | --- | --- |
| Address space | Historical 512 MiB RLIMIT_AS soft and hard settings | Inherited OS limits |
| Wall timeout | 30 seconds by default. A positive override from 1 through 60 is accepted. | No harness alarm |
| Logical work per update | Minimum of 500,000, the explicit workload limit and the explicit CLI limit | The explicit workload limit, or unlimited when absent |
| Native Graph admission | Historical byte and count ceilings | Representation and parser bounds, with optional smaller CLI limits |

## Terminal usage

Use the existing binary for each of the following Bash commands. Use fresh output paths for Graph mode.

```bash
# Existing command and equivalent explicit BOUNDED
./rapidflow_apx_native --engine m2 --workload workload.json --output bounded.json
./rapidflow_apx_native --engine m2 --workload workload.json --resource-policy bounded --output explicit.json

# Raw Graph arguments shared by all FULL examples
graph=(--engine m2 -d data.graph -q query.graph -u stream.update -k 1 --resource-policy full)
./rapidflow_apx_native "${graph[@]}" --output full.json
./rapidflow_apx_native "${graph[@]}" --memory-limit-mib 4096 --output memory.json
./rapidflow_apx_native "${graph[@]}" --wall-timeout-seconds 3600 --output timeout.json
./rapidflow_apx_native "${graph[@]}" --max-work 10000000 --output work.json
./rapidflow_apx_native "${graph[@]}" --memory-limit-mib 4096 --wall-timeout-seconds 3600 --max-work 10000000 --output combined.json
./rapidflow_apx_native "${graph[@]}" --memory-limit-mib unlimited --wall-timeout-seconds none --max-work unlimited --output unlimited.json
./rapidflow_apx_native "${graph[@]}" --execution-purpose performance --output performance.json
./rapidflow_apx_native "${graph[@]}" --max-input-bytes 1073741824 --max-updates 30000000 --output admission.json

# Managed examples
./rapidflow_apx_native --engine m1 --manifest /path/to/run/manifest.json --resource-policy full --output managed.json
./rapidflow_apx_native --engine m2 --manifest /path/to/registration/manifest.json -q query.graph -k 1 --resource-policy full --output registered.json
```

## Independent restrictions and precedence

- `--memory-limit-mib N|unlimited` is FULL-only. A positive finite N is checked before converting MiB to bytes and passing the value to `setrlimit`. The effective soft limit is the lower of the inherited soft limit and the request. FULL preserves the inherited hard limit. With an omitted or unlimited request it leaves both OS settings alone. This limit measures virtual address space. Use an external process measurement for peak RSS.
- `--wall-timeout-seconds N|none` accepts positive N up to the platform's `unsigned int` alarm range in FULL (4,294,967,295 on the tested Linux host). Omission and `none` leave the harness alarm disabled. The timer starts at the historical point before input reading. A signal can terminate the process without a finalized report. BOUNDED accepts 1–60 only.
- `--max-work N|unlimited` accepts positive unsigned 64-bit N. BOUNDED keeps the canonical cap. FULL uses the smaller of the finite workload and CLI limits when both exist. When only one exists it uses that one. Omission uses no additional CLI cap. Explicit `unlimited` conflicts with a finite workload `max_work` and returns CLI exit 1 before matching. JSON and managed workload limits retain their positive signed-64-bit input format. A finite limit permits exactly N charged units. The first charge past it fails the step and triggers the existing rollback behavior. Unlimited execution still charges and reports work. Zero is rejected by the CLI and workload validators.

## Admission and reporting

Graph-specific switches are `--max-input-bytes`, `--max-line-bytes`, `--max-metadata-bytes`, `--max-vertices`, `--max-edges`, `--max-updates` and `--max-query-vertices`. Limits are positive. In BOUNDED the defaults also cap overrides at 512 MiB per input file, 16 MiB per line, 64 MiB per metadata file, 20 million updates and the existing graph/query count guards.

In FULL, omitted file, line, metadata and update limits use representation bounds. File bytes are limited by the file offset type, line-number storage and SHA-256 bit length. Line and metadata limits also respect string capacity. Update count must fit the 32-bit step index domain and native input vector. The ceilings of 4,294,967,293 vertices, 2,147,483,647 undirected edges and 256 Graph query vertices remain. They reflect reserved IDs, 32-bit CSR offsets and the existing query planning guard. Available allocation capacity can be lower. Existing checks for graph structure, managed JSON depth, typed IDs, manifest hashes and the D-R domain continue to apply. Legacy JSON uses its existing parser and accepts no Graph admission flags. FULL retains representation guards on its step and graph sizes. The optional NLF index keeps its own existing memory policy.

FULL reports include `resource_policy` for requested, inherited and effective process settings and the applicable Graph admission configuration. `work_budget` records the CLI request, workload constraint and effective budget. A null request means omitted. Disabled limits use `unlimited` for address space/work or `none` for timeout. If intake fails before the workload limit is known, the effective work limit is null and `workload_constraint_known` is false. Integer counters fit through signed 64-bit JSON directly. Larger unsigned values are exact decimal strings. This also prevents a negative BOUNDED request field for an extreme unsigned CLI value while preserving its 500,000 effective cap. A diagnostic total beyond uint64 is reported as `overflow`; if charged step work would exceed uint64 representation, the step fails through the existing work-budget error path. Neither report representation substitutes for occurrences or limits their count.

Exit 1 identifies invalid options or conflicts, 4 a work-budget error, and 5 resource/admission failure. RF42's first-error reporting and terminal resource metadata still apply. External timeout, process termination or failure to deliver a complete report must be evaluated from process status and output availability. FULL remains subject to operating-system limits, host resources, representation and output capacity.
