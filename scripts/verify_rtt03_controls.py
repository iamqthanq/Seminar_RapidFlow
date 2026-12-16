#!/usr/bin/env python3
"""Native static frontier admission, fallback and transaction witnesses."""
import argparse
import copy
from itertools import combinations
from pathlib import Path

from verify_dm_b import execute
from verify_if3 import check_steps
from verify_if3_transactions import rollback_workload, check_rejected
from verify_native_graph_input import as_graph, m0_steps, save, sha


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("native", type=Path)
    p.add_argument("evidence", type=Path)
    a = p.parse_args()
    a.evidence.mkdir()
    binary_sha = sha(a.native)
    flags = ["--engine", "m2", "--frontier-order", "static", "--resource-policy", "full"]

    def run(name, work, extra=(), options=flags):
        path = a.evidence / f"{name}.workload.json"
        save(path, work)
        return execute(a.evidence, a.native, name, [*options, "--workload", path, *extra], binary_sha)

    for n, query_edges, want in (
        (8, list(combinations(range(8), 2)), "COMPLETE"),
        (65, [(u, u+1) for u in range(64)], "CAP"),
    ):
        labels = [(u, u if n == 65 else 0) for u in range(n)]
        work = dict(k=0, query=as_graph(labels, [(*e, 0) for e in query_edges]),
                    initial_graph=as_graph(labels, []),
                    updates=[dict(op="+", u=0, v=1, label=0), dict(op="-", u=1, v=0, label=0)])
        rc, report = run(f"cap-{n}", work, ["--anchor-mode", "dm-b"])
        rank = report["frontier_order"]
        assert rc == 0 and rank["effective_anchor"] == ("dm-b" if n == 65 else "legacy")
        assert rank["build_status"] == want
        assert rank["effective"] == ("static" if want == "COMPLETE" else "legacy")
        assert rank["rows"] == (len(query_edges) if want == "COMPLETE" else 0)
        assert all(not s["entered_tuples"] and not s["exited_tuples"] for s in report["steps"])
        if want == "CAP":
            assert rank["selector_probes"] == 0
            rc, fallback = run("dual-cap-legacy", dict(work, query=as_graph(
                [(u, 0) for u in range(n)], [(*e, 0) for e in combinations(range(9), 2)] +
                [(u, u+1, 0) for u in range(8, n-1)]),
                initial_graph=as_graph([(u, 0) for u in range(n)], [])), ["--anchor-mode", "dm-b"])
            assert rc == 0 and fallback["frontier_order"]["build_status"] == "CAP"
            assert fallback["frontier_order"]["effective_anchor"] == "legacy"

    # After committing 1--2 MISSING, the next ranked UNKNOWN edge can
    # have two unassigned endpoints. The selector must keep scanning.
    labels = [(u, 0) for u in range(5)]
    cycle = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 4)]
    witness = dict(case_id="C5_missing_frontier", k=1,
                   query=as_graph(labels, [(*edge, 0) for edge in cycle]),
                   initial_graph=as_graph(labels, [(*edge, 0) for edge in combinations(range(5), 2)
                                                   if edge not in ((0, 1), (1, 2))]),
                   updates=[dict(op="+", u=0, v=1, label=0)])
    truth = m0_steps(witness)
    for anchor in ("legacy", "dm-b"):
        rc, report = run("crossing-only-" + anchor, witness, ["--anchor-mode", anchor, "--if3-digest"])
        assert rc == 0 and report["frontier_order"]["effective"] == "static"
        check_steps(report, truth, witness["case_id"])

    for deleting in (False, True):
        prefix = "delete" if deleting else "insert"
        work = rollback_workload(deleting)
        truth = m0_steps(dict(work, updates=work["updates"][::2]))
        for anchor in ("legacy", "dm-b"):
            extra = ["--if3-digest", "--anchor-mode", anchor]
            name = f"{prefix}-{anchor}"
            rc, baseline = run(name+"-positive", dict(work, updates=work["updates"][::2]), extra)
            assert rc == 0
            check_steps(baseline, truth, name)
            for tag, discarded in (("AFTER_VERTEX_ASSIGNMENT", 0), ("AFTER_MISSING_COMMITMENT", None),
                                   ("BEFORE_PUBLISH", 24)):
                data = copy.deepcopy(work)
                data["updates"][1]["fault"] = tag
                rc, report = run(name+"-"+tag, data, extra)
                assert rc == 6
                actual_discarded = report["steps"][1]["step_counters"]["discarded_emissions"]
                check_rejected(report, "FAULT_INJECTED", False,
                               actual_discarded if discarded is None else discarded)
                check_steps(dict(report, steps=report["steps"][::2]), truth, name)
            rc, report = run(name+"-budget", work, [*extra, "--max-work", "1"])
            assert rc == 4 and report["steps"][0]["status"] == "SUCCESS"
            failure = report["steps"][1]
            assert failure["commit_status"] == "NOT_COMMITTED" and "if3" not in failure
            assert failure["graph_state"] == report["steps"][0]["graph_state"]
            assert failure["codec_state"] == report["steps"][0]["codec_state"]
            data = copy.deepcopy(work)
            data["updates"][1]["fault"] = "REPORT_AFTER_COMMIT"
            rc, report = run(name+"-postcommit", data, extra)
            assert rc == 9 and report["execution"]["committed_steps"] == 2
            assert report["execution"]["delivered_steps"] == 1
            assert report["steps"][1]["status"] == "DELIVERY_FAILED"
            assert report["steps"][1]["commit_status"] == "COMMITTED"
            assert "if3" not in report["steps"][1]

    combos = {
        "m1": ["--engine", "m1"], "nlf-static": ["--nlf-mode", "static"],
        "nlf-residual": ["--nlf-mode", "residual"], "buffer": ["--neighbor-mode", "buffer"],
        "merge": ["--neighbor-mode", "merge"],
        "if4": ["--if4-run-id", "ref", "--if4-case-id", "er_fixture__k4__k0", "--anchor-mode", "dm-b"],
        "if4-binding": ["--if4-binding", "missing.json", "--if4-binding-sha256", "e"*64],
        "unknown": ["--frontier-order", "other"],
    }
    for name, extra in combos.items():
        options = flags[2:] if name == "m1" else ["--engine", "m2"] if name == "unknown" else flags
        rc, _ = run("admission-"+name, {}, extra, options=options)
        assert rc == 1
        log = (a.evidence / f"admission-{name}.log").read_text()
        assert "Static frontier requires" in log or "--frontier-order" in log
    print("Native fallback, rollback, retry, work budget, delivery and admission controls PASS")


if __name__ == "__main__":
    main()
