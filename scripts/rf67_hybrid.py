#!/usr/bin/env python3
"""Offline full-tree ORDER-H variants using only the accepted RTT-03 search model."""
import argparse
from collections import Counter, defaultdict
import inspect
from pathlib import Path

from dstar_oracle import DStarDynamicOracle
import verify_rtt03_design as ref
from verify_native_graph_input import save

VARIANTS = ("legacy", "static", "order-c", "H1", "H2-L2", "H2-L4", "H3")


def frontier(edges, state, mapping, rank, mode, nbrs, stats, witness):
    ready = [(j, a if mapping[a] is not None else b)
             for j, (a, b, _) in enumerate(edges)
             if state[j] == ref.UNKNOWN and ((mapping[a] is None) != (mapping[b] is None))]
    if not ready:
        raise ref.Invariant("empty frontier")
    index = {j: i for i, j in enumerate(rank)}
    static = sorted(ready, key=lambda x: index[x[0]])
    best_c = min(ready, key=lambda x: (len(nbrs[mapping[x[1]]]), x[0]))[0]
    if mode == "legacy":
        chosen = ready[0][0]
    elif mode == "static" or mode == "H3" and len(ready) <= 2:
        chosen = static[0][0]
    else:
        scope = static[:int(mode[-1])] if mode.startswith("H2") else ready
        mapped = {mapping[source] for _, source in scope}
        stats["degree_reads"] += len(mapped) if len(scope) > 1 else 0
        stats["degree_entries"] += sum(len(nbrs[x]) for x in mapped) if len(scope) > 1 else 0
        scores = [(len(nbrs[mapping[source]]), j if mode == "order-c" else index[j], j)
                  for j, source in scope]
        chosen = min(scores)[2]
        stats["degree_ties"] += sum(s[0] == min(scores)[0] for s in scores) > 1
    stats["logical_eligible_frontiers"] += len(ready)
    if chosen != best_c:
        stats["differs_from_order_c_at_same_state"] += 1
        witness.setdefault("difference", dict(mode=mode, chosen=chosen, order_c=best_c,
            mapping=mapping[:], commitments=state[:], static_rank=list(rank),
            eligible=[(j, len(nbrs[mapping[src]])) for j, src in ready]))
    return chosen


def traversal():
    source = inspect.getsource(ref.search)
    start = source.index("            for j in priorities:")
    end = source.index("            if status[j] != UNKNOWN or not crossing:", start)
    source = source.replace('mutant=""):', 'mutant="", selector="legacy", witness=None):', 1)
    start = source.index("            for j in priorities:")
    end = source.index("            if status[j] != UNKNOWN or not crossing:", start)
    source = source[:start] + """            j = frontier(edges, status, mapping, plans[anchor].edges, selector, nbrs, stats, witness)
            u, v, label = edges[j]
            crossing = (mapping[u] is None) != (mapping[v] is None)
""" + source[end:]
    env = vars(ref) | {"frontier": frontier}
    exec(compile(source, "<RF67 offline selector>", "exec"), env)
    return env["search"], source


def run(output):
    output.mkdir()
    search, source = traversal()
    (output / "model.py.txt").write_text(source)
    rows, examples = [], {}
    for case, q, g, k, updates in ref.fixtures():
        if case == "invalid-k":
            continue
        split = "development" if case.endswith(("s0", "s1", "s2", "s3")) else "holdout"
        family = case.split("-")[0]
        oracle = DStarDynamicOracle(q, g, k)
        pq = ref.prepare(q)
        labels, edges, incident = pq
        ranks = {j: ref.static_order(j, a, b, edges, incident) for j, (a, b, _) in enumerate(edges)}
        orbits = ref.witnesses(labels, edges)
        for i, update in enumerate(updates):
            before = oracle.G
            truth = oracle.apply_update(update)
            snap = oracle.G if update.op == "INSERT" else before
            for dm in (False, True):
                for variant in VARIANTS:
                    witness = {}
                    row = dict(case=case, family=family, split=split, step=i, dm=dm, variant=variant,
                               rank_ops=sum(r.operations for r in ranks.values()), status="PASS")
                    try:
                        events, counts = search(pq, snap, k, update, ("", dm, False, False),
                                                ranks, orbits, selector=variant, witness=witness)
                        error = ref.validate(events, truth, q, snap, update, k)
                        if error:
                            row.update(status="FAIL", reason=error)
                        row["counts"] = dict(counts)
                        if witness and variant not in examples:
                            examples[variant] = dict(case=case, step=i, dm=dm, **witness)
                        if variant in ("legacy", "static"):
                            old, baseline = ref.search(pq, snap, k, update,
                                ("", dm, False, variant == "static"), ranks, orbits)
                            if old != events or any(baseline[k] != counts[k] for k in
                                    ("dfs_states", "candidate_evaluations", "edge_lookups")):
                                row.update(status="FAIL", reason="accepted offline traversal parity")
                    except ref.Cap as error:
                        row.update(status="CENSORED", reason=str(error))
                    rows.append(row)
    tables = defaultdict(Counter)
    for row in rows:
        if row["dm"] and row["status"] == "PASS":
            tables[row["split"], row["family"], row["variant"]].update(row["counts"])
    gate = {}
    for variant in VARIANTS[3:]:
        scope = {}
        for split in ("development", "holdout"):
            improvements, regressions = [], []
            for dataset, family, arm in list(tables):
                if dataset != split or arm != "order-c":
                    continue
                old, new = tables[split, family, arm], tables[split, family, variant]
                if any(old[m] and new[m] <= .9 * old[m] for m in ("degree_entries", "candidate_evaluations")):
                    improvements.append(family)
                if all(new[m] > 1.1 * old[m] for m in ("candidate_evaluations", "edge_lookups")):
                    regressions.append(family)
            scope[split] = dict(improvements=improvements, joint_regressions=regressions)
        gate[variant] = scope
    eligible = [v for v, blocks in gate.items() if v in examples
                and all(len(b["improvements"]) >= 2 and not b["joint_regressions"] for b in blocks.values())]
    status = Counter(r["status"] for r in rows)
    selected = max(eligible, key=lambda v: len(gate[v]["development"]["improvements"]), default=None)
    decision = "INCONCLUSIVE" if status.get("CENSORED") or status.get("FAIL") else (
        "GO_BOUNDED_NATIVE_TRIAL" if selected else "NO_GO_CURRENT_SCOPE")
    save(output / "rows.json", rows)
    save(output / "selector-witnesses.json", examples)
    save(output / "gate.json", dict(decision=decision, selected=selected if decision.startswith("GO") else None,
        statuses=dict(status), variants=gate))
    print(decision, status, gate)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    run(p.parse_args().output)
