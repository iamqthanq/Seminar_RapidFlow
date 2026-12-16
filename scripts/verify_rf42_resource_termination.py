#!/usr/bin/env python3
"""Verify the RF42 harness resource stop and its first-failure reporting contract."""

import argparse
import csv
from itertools import product
import json
from pathlib import Path

from verify_native_graph_input import load, run_attempt, save, sha


PURPOSES = ("correctness", "performance", "diagnostic")
DUPLICATE = ("+", 0, 1)
NEW_EDGE = ("+", 1, 2)
DELETE_OLD = ("-", 0, 1)
DELETE_NEW = ("-", 1, 2)
ABSENT_DELETE = ("-", 0, 2)
INVALID = "PREVALIDATION_ERROR"
RESOURCE = "RESOURCE_LIMIT_ERROR"
UNATTEMPTED = "UNATTEMPTED"
SUCCESS = "SUCCESS"

# The final two cases reach the guard after a committed prefix, with and without an earlier error.
RAW_CASES = {
    "prior_error": ((DUPLICATE, NEW_EDGE, DELETE_OLD), (INVALID, RESOURCE, UNATTEMPTED), True),
    "resource_first": ((NEW_EDGE, DELETE_OLD), (RESOURCE, UNATTEMPTED), True),
    "recoverable_only": ((DUPLICATE, ABSENT_DELETE), (INVALID, INVALID), True),
    "valid_after_error": ((DUPLICATE, DELETE_OLD, NEW_EDGE), (INVALID, SUCCESS, SUCCESS), True),
    "committed_prefix": (
        (DELETE_OLD, NEW_EDGE, DUPLICATE, DELETE_NEW), (SUCCESS, SUCCESS, RESOURCE, UNATTEMPTED), True
    ),
    "committed_prefix_prior_error": (
        (DUPLICATE, DELETE_OLD, NEW_EDGE, DUPLICATE, DELETE_NEW),
        (INVALID, SUCCESS, SUCCESS, RESOURCE, UNATTEMPTED), True
    ),
    "resource_no_recovery": ((NEW_EDGE, DELETE_OLD), (RESOURCE, UNATTEMPTED), False),
    "recoverable_stop": ((DUPLICATE, DELETE_OLD), (INVALID, UNATTEMPTED), False),
}


def write_inputs(directory):
    query = {"vertices": [{"id": i, "label": 0} for i in range(2)],
             "edges": [{"u": 0, "v": 1, "label": 0}]}
    graph = {"vertices": [{"id": i, "label": 0} for i in range(3)], "edges": query["edges"]}
    data_path = directory / "data.graph"
    data_path.write_text("v 0 0\nv 1 0\nv 2 0\ne 0 1 0\n")
    query_path = directory / "query.graph"
    query_path.write_text("v 0 0\nv 1 0\ne 0 1 0\n")
    modes = {}
    for name, (updates, expected, recover) in RAW_CASES.items():
        stream = directory / f"{name}.update"
        stream.write_text("".join(f"{'e' if op == '+' else '-e'} {u} {v} 0\n" for op, u, v in updates))
        flags = ["-d", data_path, "-q", query_path, "-u", stream, "-k", "0", "--max-edges", "1"]
        if recover:
            flags.append("--continue-on-error")
        modes[name] = (updates, expected, flags, [data_path, query_path, stream], "ERROR", "CONFIGURED_RESOURCE_LIMIT")

    for name, updates, expected, index in (
        ("legacy_prior_error", (DUPLICATE, NEW_EDGE, DELETE_OLD), (INVALID, RESOURCE, UNATTEMPTED), 1),
        ("legacy_resource_first", (NEW_EDGE, DELETE_OLD), (RESOURCE, UNATTEMPTED), 0),
    ):
        path = directory / f"{name}.json"
        save(path, {"case_id": name, "continue_on_error": True, "k": 0, "query": query,
                    "initial_graph": graph,
                    "updates": [{"op": op, "u": u, "v": v, "label": 0} for op, u, v in updates]})
        modes[name] = (updates, expected, ["--workload", path, "--inject-oom-step", str(index),
                                           "--inject-oom-after", "15"], [path],
                       "RESOURCE_EXHAUSTED", "ALLOCATION_FAILURE")
    return modes


def check_output(report, rc, updates, expected, purpose, resource_status, reason, *, expect_marker=True):
    first_failure = next((i for i, cat in enumerate(expected) if cat in (INVALID, RESOURCE)), None)
    root_category = "NONE" if first_failure is None else expected[first_failure]
    assert report["error_category"] == root_category
    assert rc == {"NONE": 0, INVALID: 6, RESOURCE: 5}[root_category]
    if first_failure is not None:
        assert report["first_failing_step_index"] == first_failure
        assert report["first_failure_category"] == root_category
    terminal_step = expected.index(RESOURCE) if RESOURCE in expected else None
    if expect_marker and terminal_step is not None and terminal_step != first_failure:
        assert report["terminal_resource_failure"] == {
            "step_index": terminal_step, "reason": reason, "error_category": RESOURCE
        }
    else:
        assert "terminal_resource_failure" not in report

    attempted = len(expected) - expected.count(UNATTEMPTED)
    committed = expected.count(SUCCESS)
    assert report["execution"] == {
        "total_steps": len(expected), "attempted_steps": attempted, "committed_steps": committed,
        "completed_steps": committed, "failed_steps": attempted - committed,
        "unattempted_steps": len(expected) - attempted, "delivered_steps": attempted,
    }
    assert report["work_budget"]["effective_limit"] == 500000
    assert report["counters"]["committed_emissions"] == 2 * committed

    graph = {(0, 1)}
    statuses = {INVALID: "PREVALIDATION_FAILED", RESOURCE: resource_status,
                UNATTEMPTED: UNATTEMPTED, SUCCESS: SUCCESS}
    for index, (step, (op, u, v), expected_category) in enumerate(zip(report["steps"], updates, expected, strict=True)):
        assert (step["step_index"], step["op"], step["u"], step["v"], step["label"]) == (index, op, u, v, 0)
        assert step["status"] == statuses[expected_category]
        assert step["error_category"] == (expected_category if expected_category in (INVALID, RESOURCE) else "NONE")
        assert step["commit_status"] == ("COMMITTED" if expected_category == SUCCESS else "NOT_COMMITTED")
        entered, exited = [], []
        if expected_category == SUCCESS:
            tuples = sorted([[u, v], [v, u]])
            if op == "+":
                graph.add(tuple(sorted((u, v))))
                entered = tuples
            else:
                graph.remove(tuple(sorted((u, v))))
                exited = tuples
        assert sorted(step["entered_tuples"]) == entered
        assert sorted(step["exited_tuples"]) == exited
        if expected_category == RESOURCE:
            assert step["error"] == ("Update would exceed max_edges" if resource_status == "ERROR" else "std::bad_alloc")
        if expected_category == UNATTEMPTED or (expected_category == RESOURCE and resource_status == "ERROR"):
            # The configured guard is a pre-execution failure and keeps its existing record shape.
            assert "graph_state" not in step and "step_counters" not in step
        else:
            assert step["step_counters"]["committed_emissions"] == len(entered) + len(exited)
            if purpose == "correctness":
                assert {(min(e["u"], e["v"]), max(e["u"], e["v"]), e["label"])
                        for e in step["graph_state"]["edges"]} == {(u, v, 0) for u, v in graph}
            else:
                assert "graph_state" not in step and "codec_state" not in step


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", type=Path)
    parser.add_argument("--allocation-witness", type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--expect-red", action="store_true")
    args = parser.parse_args()
    root = args.evidence.resolve()
    root.mkdir(parents=True, exist_ok=False)
    inputs = write_inputs(root)
    rows = []
    for (name, case), engine, purpose in product(inputs.items(), ("m1", "m2"), PURPOSES):
        updates, expected, options, paths, resource_status, reason = case
        binary = args.allocation_witness if name.startswith("legacy_") else args.native
        if binary is None:
            continue
        tag = f"{name}_{engine}_{purpose}"
        output = root / f"{tag}.json"
        rc, elapsed, rss = run_attempt(root, tag, [binary.resolve(), "--engine", engine,
                                                  "--execution-purpose", purpose, *options, "--output", output])
        report = load(output) if output.exists() else {}
        red = args.expect_red and name in ("prior_error", "committed_prefix_prior_error", "legacy_prior_error")
        observed = tuple(SUCCESS if cat == UNATTEMPTED else cat for cat in expected) if red else expected
        detail = ""
        try:
            check_output(report, rc, updates, observed, purpose, resource_status, reason, expect_marker=not red)
            result = "RED_REPRODUCED" if red else "PASS"
        except (AssertionError, KeyError, ValueError) as exc:
            result, detail = "FAIL", repr(exc)
        rows.append({"scenario": name, "engine": engine, "purpose": purpose, "exit": rc,
                     "root_category": report.get("error_category"), "execution": json.dumps(report.get("execution")),
                     "steps": json.dumps([(s["status"], s["error_category"], s["commit_status"])
                                          for s in report.get("steps", [])]),
                     "terminal": json.dumps(report.get("terminal_resource_failure")), "binary_sha256": sha(binary),
                     "input_sha256": json.dumps({p.name: sha(p) for p in paths}), "elapsed_s": elapsed, "rss_kib": rss,
                     "output_sha256": sha(output) if output.is_file() else "", "verdict": result, "detail": detail})
    with (root / "results.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for row in rows:
        if row["verdict"] == "FAIL":
            print(row)
    print(f"rows={len(rows)} red={sum(r['verdict']=='RED_REPRODUCED' for r in rows)} "
          f"failures={sum(r['verdict']=='FAIL' for r in rows)}")
    return int(any(r["verdict"] == "FAIL" for r in rows))


if __name__ == "__main__":
    raise SystemExit(main())
