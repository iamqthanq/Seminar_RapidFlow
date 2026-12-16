# E2 integration and report adapter

The M2 and DM-B search sources are unchanged. `emit_mapping` reorders dense query coordinates using the codec's canonical order. `ApxTupleSink` checks injectivity, decodes signed external data IDs, and detects duplicate full tuples with its existing exact set. All inverse-witness expansions take this path. A transaction contains only ENTERED or only EXITED, which is set at transaction start. The tuple alone is sufficient as the exact key within that scope. The staged digest uses the event kind in its wire encoding.

The sink hashes accepted tuples using a temporary accumulator. For explicit mode it advances the accumulator only after successful tuple staging. Any exception during the callback reaches existing rollback. Abort clears exact duplicate keys, pending tuples, and digest statistics. Commit retains the existing graph first, sink second order. The sink commit and digest snapshot transfer are non-throwing. The stream exposes the digest only on successful commit. Prevalidation and a failed callback provide no empty substitute. An output write failure after commit reports delivery failure and can leave the file missing or torn. The engine does not retry or roll back an already committed graph mutation to simulate delivery.

## Correctness

Run the existing native executable with its normal flags and append `--if3-digest`. This adds root `if3_digest_version` and `steps[].if3` with `n_entered`, `n_exited` and `digest` only for successful delivered steps. Full ordered tuples, graph/codec diagnostics and counters are available through normal correctness mode. Without opt-in there are no IF-3 report fields and no hashing. Neither legacy PROFILE_OFF nor the frozen Bare M2 binary changes its report contract.

## IF-4 v2 diagnostic measurement

```bash
rapidflow_apx_native --engine m2 --anchor-mode dm-b --resource-policy full \
    --workload /path/to/small-case.json \
    --if4-run-id demo-0001 --if4-case-id er_demo__k4__k0 \
    --output /new/path/demo-0001.run.jsonl
python3 -B /path/to/check_if4.py /new/path/demo-0001.run.jsonl
```

Use an IF-4 case ID that names the actual workload. The input can also be raw Graph or a registered managed input. Digest-only output requires an active DM-B plan, unlimited native work and no finite process address-space or wall caps. Native metadata fallback is rejected for this IF-4 E2 mode. Optional `--step-limit` records a completed prefix and `STEP_LIMIT` if input remains. Correctness-mode recovery is incompatible with the IF-4 contiguous-prefix contract. Before a valid stream is initialized, native failure may leave no summary. Postcommit report failure is a delivery error, and the runner must reject a damaged or missing file.

`t_load_ns` covers intake, `t_init_ns` covers graph and query setup, digest setup, DM-B preparation and report record reservation. `t_step_ns` covers in-memory update handling, graph maintenance, search, expanded mappings, exact duplicate detection, hashing, staging and commit. `t_stream_ns` is the sum of completed step intervals. File serialization, file writes and ledger verification are outside those intervals. RSS is the process high-water mark captured before output. Measurement mode holds exact duplicate keys only for the active step, with memory proportional to that step's result set plus compact summaries proportional to update count. Search, work units and resource policy retain their existing definitions.

The IF-4 combined RAM and cumulative step-time limit semantics differ from native RF44 virtual-address-space and whole-process alarm semantics. This adapter reports those two IF-4 limits as null and supports only their uncapped configuration. Applied capped execution and the final comparable E1/E2 orchestration need owner verification before an official measurement.
