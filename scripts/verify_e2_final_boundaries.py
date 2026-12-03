#!/usr/bin/env python3
"""RF65 supplemental IF-4 admission and analytic FCM-cap witnesses."""
import argparse
from pathlib import Path

from check_rtt05_native_trace import boundary
from dstar_oracle import DStarGraph
from verify_dm_b import execute
from verify_if3 import summarize
from verify_if3_interfaces import run
from verify_if4_provenance import CASE, native_args
from verify_native_graph_input import as_graph, save, sha


def verify(binary, fixture, output):
    output.mkdir()
    cases = [
        ("fused", "--candidate-validation", "fused", "Fused validation requires"),
        ("static", "--frontier-order", "static", "Static frontier requires"),
        ("order-c", "--frontier-order", "order-c", "ORDER-C requires"),
        ("legacy-anchor", "--anchor-mode", "legacy", "active DM-B"),
        ("bounded", "--resource-policy", "bounded", "FULL"),
        ("nlf", "--nlf-mode", "static", "DM-B requires"),
        ("neighbor", "--neighbor-mode", "buffer", "DM-B requires"),
        ("profile", "--profile", None, "recovery or profile"),
        ("recovery", "--continue-on-error", None, "recovery or profile"),
    ]
    for name, flag, value, expected in cases:
        report = output / f"{name}.run.jsonl"
        command = native_args(binary, fixture / "canonical.json", CASE, report, fixture / "binding.json")
        if flag in command:
            command[command.index(flag) + 1] = value
        else:
            command += [flag] if value is None else [flag, value]
        proc = run(output, name, command, 1)
        if expected not in proc.stderr or report.exists():
            raise ValueError(f"unexpected IF-4 rejection boundary at {name}")

    # A connected 65-vertex query cannot match a 2-vertex data graph.
    query = as_graph([(i, i) for i in range(65)], [(i, i+1, 0) for i in range(64)])
    work = dict(case_id="rf65-fcm-cap", k=0, query=query, initial_graph=as_graph([(0, 0), (1, 1)], []),
                updates=[dict(op="+", u=0, v=1, label=0), dict(op="-", u=1, v=0, label=0)])
    path = output / "cap.json"
    save(path, work)
    common = ["--workload", path, "--engine", "m2", "--resource-policy", "full",
              "--execution-purpose", "correctness", "--if3-digest"]
    results = []
    for mode in ("legacy", "fused"):
        rc, report = execute(output, binary, f"fcm-cap-{mode}",
                             [*common, "--candidate-validation", mode], sha(binary))
        if rc or report["execution"]["committed_steps"] != 2:
            raise ValueError(f"cap execution failed: {mode}")
        if any(step["entered_tuples"] or step["exited_tuples"] for step in report["steps"]):
            raise ValueError("injective mapping unexpectedly exists")
        results.append([{k: s[k] for k in ("if3", "graph_state", "codec_state")} for s in report["steps"]])
    conf = report["candidate_validation"]
    if (conf["build_status"], conf["fallback_reason"], conf["effective"]) != (
            "CAP", "QUERY_VERTEX_CAP", "legacy") or results[0] != results[1]:
        raise ValueError("FCM cap fallback classification or semantic mismatch")
    save(output / "summary.json", dict(bound_if4_expected_rejections=len(cases), fcm_cap="PASS",
                                      oracle="ANALYTIC_EXPECTED", native_launches=11))


def verify_sanitized(binary, output):
    output.mkdir()
    results = []
    for late, cycle in ((False, False), (True, False), (False, True)):
        work = boundary(64, late, cycle)
        name = work["case_id"]
        path = output / f"{name}.input.json"
        save(path, work)
        # Unique vertex labels give just one possible injective mapping.
        graph = DStarGraph.from_dict(work["initial_graph"])
        query = DStarGraph.from_dict(work["query"])
        events = []
        for step in work["updates"]:
            before = len(query.edges.keys() - graph.edges.keys()) <= work["k"]
            change = graph.add_edge if step["op"] == "+" else graph.remove_edge
            change(step["u"], step["v"], step["label"])
            after = len(query.edges.keys() - graph.edges.keys()) <= work["k"]
            events.append([(1 if after else 2, tuple(range(64)))] if before != after else [])
        rc, report = execute(output, binary, name, [
            "--engine", "m2", "--workload", path, "--candidate-validation", "fused",
            "--resource-policy", "full", "--execution-purpose", "correctness", "--if3-digest"], sha(binary))
        if rc or report["candidate_validation"]["effective"] != "fused":
            raise ValueError(f"sanitized boundary failed: {name}")
        for actual, expected in zip(report["steps"], events, strict=True):
            if actual["if3"] != summarize(expected):
                raise ValueError(f"boundary digest mismatch: {name}")
            for kind, field in ((1, "entered_tuples"), (2, "exited_tuples")):
                if actual[field] != [list(t) for k, t in expected if k == kind]:
                    raise ValueError(f"boundary exact tuple mismatch: {name}")
        results.append(dict(case=name, oracle="ANALYTIC_EXPECTED", steps=len(events),
                            exact_events=sum(map(len, events)), exit=rc))
    save(output / "summary.json", results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("binary", "fixture", "output"):
        cli.add_argument(arg, type=lambda p: Path(p).resolve())
    cli.add_argument("--san", type=lambda p: Path(p).resolve())
    args = cli.parse_args()
    verify(args.binary, args.fixture, args.output)
    if args.san:
        verify_sanitized(args.san, args.output / "san")
