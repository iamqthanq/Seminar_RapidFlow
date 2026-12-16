#!/usr/bin/env python3
"""Bind reviewer isolated states to admitted native queries and check transitions."""
import argparse
from collections import Counter
import json
from pathlib import Path
from unittest.mock import patch
import os

from check_rtt05_native_trace import UNASSIGNED, trace_rows, verify
from verify_dm_b import execute
from verify_native_graph_input import save, sha


def bind(row):
    mapping, used, commitments, missing = row["parent"]
    assert set(used) == {v for v in mapping if v is not None}
    candidate = row["candidate"]
    elements = sorted(set(used) | {candidate} | {x for u, v, _ in row["relation"] for x in (u, v)})
    sentinels = min(elements) - 2, min(elements) - 1
    data = elements + list(sentinels)
    data.extend(range(max(elements) + 1, max(elements) + 1 + max(0, row["n"] - len(data))))
    dense = {ext: i for i, ext in enumerate(data)}
    queries = [dict(id=i, label=0) for i in range(row["n"])]
    index = sorted(range(len(row["edges"])),
                   key=lambda i: sorted(row["edges"][i][:2]))
    frontier = index.index(row["frontier"])
    edge_label = row["edges"][row["frontier"]][2]
    edges = [dict(u=u, v=v, label=label) for u, v, label in row["edges"]]
    case_id = row["case"] if "case" in row else f"isolated-{row['n']}-{row['rep']}"
    work = dict(case_id=case_id, k=row["k"],
                query=dict(vertices=queries, edges=edges),
                initial_graph=dict(vertices=[dict(id=i, label=0) for i in data],
                                   edges=[dict(u=u,v=v,label=label) for u,v,label in row["relation"] if label is not None]),
                updates=[dict(op="+", u=sentinels[0], v=sentinels[1], label=edge_label)])
    seam = [frontier, row["target"], dense[candidate], missing, len(used),
            *(dense[x] if x is not None else UNASSIGNED for x in mapping),
            *(commitments[i] for i in index)]
    return work, seam


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("observer", "states", "output"):
        p.add_argument(key, type=Path)
    a = p.parse_args()
    a.output.mkdir()
    native_hash = sha(a.observer)
    records = [json.loads(x) for x in a.states.read_text().splitlines()]
    counts = Counter()
    with (a.output/"results.jsonl").open("w") as ledger:
        for row in records:
            work, seam = bind(row)
            directory = a.output / work["case_id"]
            directory.mkdir()
            inp, state = directory/"workload.json", directory/"state.txt"
            save(inp, work)
            state.write_text(" ".join(map(str, seam)) + "\n")
            with patch.dict(os.environ, {"RF60_TEST_ISOLATED_STATE": str(state)}):
                rc, report = execute(directory, a.observer, "observed", [
                    "--workload", inp, "--candidate-validation", "fused", "--resource-policy", "full",
                    "--engine", "m2"], native_hash)
            outcome = dict(case=work["case_id"], code=rc, state_sha256=sha(state),
                           workload_sha256=sha(inp), category=report and report["error_category"])
            if rc == 3 and outcome["category"] == "DOMAIN_ERROR":
                outcome["status"] = "QUERY_NOT_ADMITTED"
            else:
                try:
                    assert rc == 0, (rc, outcome["category"])
                    obs = verify(work, trace_rows(directory/"observed.log"))
                    accepted = row["expected"][0] is None
                    assert obs.get("accepted", 0) == int(accepted)
                    assert obs.get("rejected", 0) == int(not accepted)
                    outcome.update(status="PASS", **obs)
                    if 1 in row["parent"][2]:
                        counts["injected_present"] += 1
                except (AssertionError, ValueError, KeyError) as exc:
                    outcome.update(status="FAIL", reason=repr(exc))
            counts[outcome["status"]] += 1
            ledger.write(json.dumps(outcome) + "\n")
            ledger.flush()
    print(dict(counts))
    return int(bool(counts["FAIL"]))


if __name__ == "__main__":
    raise SystemExit(main())
