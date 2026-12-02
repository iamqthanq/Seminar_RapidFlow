# E1 adapter handoff

The standalone C++ library, runnable integration example and wire vectors are ready for the E1 developer. Real E1 source, variant coordinate mappings and the implemented ownership rule were unavailable to this task. Real E1 integration and real E1/E2 parity remain blocked until those owner inputs are available.

## Convert worker output to global events

1. Identify each original query vertex, then invert every variant-local permutation or query renumbering. Expand symmetry to every ordered mapping required by D-R. Decode original data IDs from the common IF-2 identity mapping. Any numbering shared by E1 and E2 needs explicit provenance.
2. Assemble the full original-Q tuple in ascending external query ID order. The order applies to the query coordinates. Keep the mapped data IDs in their respective positions.
3. Treat variant-local events as hints. Compare exact vertex/edge labels and count missing or wrong-label edges for the full mapping on both snapshots. Emit ENTERED only when the mapping crosses from invalid to valid and EXITED for the opposite transition. A change in which variant witnesses a mapping can leave it valid in both snapshots.
4. Prove hint coverage for every global transition. If workers can overlap, collect exact full tuples, reconcile on the coordinator and hash only the exact event union. The [threshold witness](../../scripts/if3_e1_reconciliation_example.py) checks repeated hints, both transition directions and no event when one variant appears or disappears while the global embedding stays valid.

## Merge and measure

For disjoint mode, document a single exclusive owner for every globally valid event and check that the owner's worker can discover it. Pin case, update number, original query identity, data namespace, arity and digest version. Every planned worker emits a completed envelope, including a completed empty worker when applicable. The coordinator validates all worker identities, no repeated partition, no omissions and the agreed ownership contract ID. It measures per-update merge in addition to the sum of worker per-update times. A failed worker does not contribute a completed zero digest. Summary count and hash words alone cannot remove overlap or prove workers obeyed the rule.

Count one-time Q′ preparation in `t_init_ns`; count per-step filtering, symmetry expansion, result handling, decoding, exact duplicate policy, digest and merge in `t_step_ns`. Write the single final IF-4 JSONL file after timing. Before accepting a full-run IF-5 verdict, apply the original IF-4 checker and the repository's `qualify_if4_pair.py` completeness guard, then run the original IF-5 verifier. This validates a file pair's completeness, with shared input provenance, true engine identities and M0 qualification required from the orchestrator. See [core integration and build](IF3_API_GUIDE.md).
