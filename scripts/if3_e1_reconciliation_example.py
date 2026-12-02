#!/usr/bin/env python3
"""Small exact reconciliation witness for E1. It does not run E1."""
import json

from dstar_oracle import DStarGraph, evaluate_mapping


def threshold_events(query, before, after, k, candidates):
    """Inputs are complete candidate hints in original-Q coordinates."""
    entered, exited = [], []
    for mapping in sorted(set(candidates)):
        a = evaluate_mapping(query, before, mapping, k).accepted
        b = evaluate_mapping(query, after, mapping, k).accepted
        if b and not a:
            entered.append(mapping)
        if a and not b:
            exited.append(mapping)
    return {"entered": entered, "exited": exited}


def main():
    q = DStarGraph()
    for idx, label in enumerate(("one", "two", "three")):
        q.add_vertex(idx, label)
    for u, v in ((0, 1), (0, 2), (1, 2)):
        q.add_edge(u, v, 0)
    before = DStarGraph()
    event = (-7, 42, 900)
    for qid, did in enumerate(event):
        before.add_vertex(did, q.vertices[qid])
    before.add_edge(-7, 42, 0)
    after = before.clone()
    after.add_edge(-7, 900, 0)
    complete = after.clone()
    complete.add_edge(42, 900, 0)
    duplicated_hints = [event, event]
    rows = [
        (before, after, {"entered": [event], "exited": []}),
        (after, complete, {"entered": [], "exited": []}),
        (complete, after, {"entered": [], "exited": []}),
        (after, before, {"entered": [], "exited": [event]}),
    ]
    for graph0, graph1, expected in rows:
        result = threshold_events(q, graph0, graph1, 1, duplicated_hints)
        assert result == expected
        print(json.dumps(result))


if __name__ == "__main__":
    main()
