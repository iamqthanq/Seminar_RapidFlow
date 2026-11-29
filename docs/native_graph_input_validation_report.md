# RF42 native Graph validation

Issue #42 adds a text and RF40 ingestion path to the existing native harness. The implementation leaves the production M1/M2 source, upstream RapidFlow, frozen protocols, and historical fixtures unchanged. The Graph path parses directly into compact native structures. The v1 contract and CLI are in [native_graph_input_contract.md](native_graph_input_contract.md). Both formats use the existing authoritative graph, query plan, transaction flow, tuple sink, and reporting implementation.

## Reviewed candidate

- Candidate source `bd29ef44f112016a032a1425ccde28e6299cb70e`
- Integration baseline `592f76b72b54b55b1336eee9b0e3744579c89331`
- Upstream `2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1`
- Candidate Release executable SHA-256 `5743ed3f27ec1ed9ed3ca70d23cacbd3a9fb7779ae0a3920e76b08cf6a0d55fd`
- Independently rebuilt baseline Release executable SHA-256 `18777b6952baa4d6e920c048f44b7151d0a17725a43fa67b8221c85d36d5ece2`
- External evidence `~/Desktop/RapidFlow_RF42_Evidence_20261129_124432_E0fM/`

## Correctness and evidence

| Cohort | Workloads | M1/M2 differential rows |
|---|---:|---:|
| Hand/adversarial | 25 | 50 |
| DSTAR-02 corpus | 840 | 1,680 |
| Locked streams | 56 | 112 |
| DSTAR-03 pilot | 65 | 130 |
| K3,3 and query-only label witnesses | 4 | 8 |
| Total | 990 | 1,980 |

All rows passed. 1,976 valid engine/workload rows and 4,136 steps were checked against independent M0. The two hand-negative cases per engine exercised raw expected rejection and were ineligible for managed conversion. The comparison checks every ordered external tuple, update identity, graph state, commit and error status, and reconstructs the active set. In 1,940 equivalent-order rows, step counters were also compared exactly. The baseline/candidate JSON check allows variation in recorded timing and peak-memory values.

The explicit order witness covers eight cap settings and four order choices. Equivalent encounter order reproduces the legacy counters and work-cap behavior. Reversing data declaration order changed partial counters at five capped settings. Both orders returned the same tuple sets on completion. Outer tuple collection order can vary with traversal. Tuple coordinates remain in ascending external query-ID order.

Standalone native suites ran the measurement seam, resource witness, JSON string tests, and existing engine, neighbor and residual modes. The managed-path controls additionally compared optional NLF and neighbor configurations with JSON, and verified component hashes, exact raw identity, alias rejection, fault rollback, recovery and incomplete publication. The concurrent replacement control confirmed that a run accepted only the expected G bytes. All attempted controls and retries remain in the external package.

## RF42-R1 resource termination

The historical JSON harness and the reviewed Graph harness both derived the resource stop from
the first aggregate failure. R1 uses the resource result of the current step in both reporting loops.
A later resource failure stops the stream and carries explicit root metadata, while the first-failure
category and exit code stay compatible. The configured capacity guard and allocation-failure witness
were checked with both engines and all three execution purposes. The R1 evidence contains 60 passing
targeted cases, 104 Graph control attempts and 58 passing hand/supplemental engine rows. NetFlow
feasibility remains as recorded below. R1 evidence and exact binary identity are linked in Draft PR #43.

## NetFlow and limits

Two raw and two RF40-registered NewSP NetFlow attempts used the documented query `Nquery150_6/Q_0` at `k=0`. All four passed text and stream validation. Both managed attempts passed codec validation. All four returned `RESOURCE_LIMIT_ERROR` during authoritative graph initialization at 512 MiB address space and a 60 s timeout. Query plan construction and matching were not reached. Peak RSS and elapsed times appear in the evidence. This result limits the freeze recommendation to workloads within the tested resource envelope.

The 27 paired input measurements used full output and matched order/configuration on 8, 10k and 100k vertices. The tested active component and two update steps were identical across formats. The graphs exercised ingestion and initialization. The table in the external evidence reports parser, initialization, search loop, reporting, outer wall and peak RSS separately. Native parser timing includes I/O, hashing and validation.

## Repository regression

The first full discovery reported 908 tests with 20 failures, eight errors and 31 skips. Its raw log stays in the evidence package. Targeted reruns passed the APX04 input tests (178), audit (33), comparator (9), clean-tree provenance (1), and P4a with its hash-verified historical artifacts (73). The P4b preregistration default-path probe reported `BINARY_HASH_MISMATCH` with both the rebuilt integration base and the RF42 binary. Dry-run inspection passed when given the hash-matching historical binary by explicit path and recorded zero launches. Historical archive/binary-dependent skips are itemized in the evidence. No approved benchmark session was opened.

## Reproduction

Use the candidate and baseline builds from the same Ubuntu host and record the inputs and digests from the evidence. Run these commands from the repository root with explicit binary paths and fresh evidence directories.

```sh
python3 -B scripts/verify_native_graph_input.py \
  --base /path/to/base/rapidflow_apx_native \
  --current /path/to/candidate/rapidflow_apx_native \
  --evidence /tmp/rf42-differential

python3 -B scripts/verify_native_graph_controls.py \
  --base /path/to/base/rapidflow_apx_native \
  --current /path/to/candidate/rapidflow_apx_native \
  --evidence /tmp/rf42-controls --measure
```

Draft PR #43 targets `QuangThang`. Bare M2 V2 is a freeze recommendation for independent review. Bare M2 V1 and the production matching algorithm remain pinned. The reviewer and manager retain the decisions on V2 acceptance and any future E2 scope.
