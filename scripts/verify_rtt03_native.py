#!/usr/bin/env python3
"""Compare native RTT-03 modes against pinned comparators and independent M0."""
import argparse
from collections import Counter
import json
from pathlib import Path

from verify_dm_b import TOPOLOGIES, check_raw_uniqueness, execute, extra_fixtures, fixture, raw_eligible, review_fixtures
from verify_if3 import check_steps, no_digest
from verify_native_graph_controls import convert
from verify_native_graph_input import as_graph, historical_cases, m0_steps, normalize_timing, raw_args, save, sha, verify_m0
from dstar_oracle import DStarGraph


def graph_from_archive(graph):
    value = DStarGraph.from_dict(graph)
    return as_graph(value.vertices.items(), [(*e, label) for e, label in value.edges.items()])


def cohorts(stage_a, independent):
    for name, (_, _, lam) in TOPOLOGIES.items():
        for k in range(lam):
            for rev in (False, True):
                for diag in ((False, True) if name == "D4" else (False,)):
                    yield "topology", fixture(name, k, rev, diag)
    for work in (*extra_fixtures(), *review_fixtures()):
        yield "typed", work
    for kind, work, _ in historical_cases():
        if kind in ("hand", "corpus", "stream"):
            yield kind, work
    for entry in json.loads(stage_a.read_text())["cases"]:
        yield "stage-a", dict(case_id=entry["id"], k=entry["k"], updates=entry["updates"],
                             query=graph_from_archive(entry["query"]), initial_graph=graph_from_archive(entry["data"]),
                             **({"expected_exit_code": 3, "expected_error_category": "DOMAIN_ERROR"}
                                if entry["id"] == "invalid-k" else {}))
    for line in independent.read_text().splitlines():
        row = json.loads(line)
        yield "independent", dict(case_id=f"ind-{row['case']}-{row['step']}", k=row["k"],
                                  updates=[row["update"]],
                                  query=as_graph([(int(k), l) for k, l in row["query_vertices"].items()],
                                                 row["query_edges"]),
                                  initial_graph=as_graph([(int(k), l) for k, l in row["data_vertices"].items()],
                                                         row["before_edges"]))


def verify_modes(folder, work, transport, flags, config, identities):
    expected_exit = work.get("expected_exit_code", 0)
    truth = None if expected_exit else m0_steps(work)
    reports = {}
    for name, binary, mode, digest in config:
        cli = ["--engine", "m2", *flags, *mode]
        if digest:
            cli.append("--if3-digest")
        rc, report = execute(folder, binary, f"{transport}-{name}", cli, identities[binary])
        if rc != expected_exit or not report or report["error_category"] != work.get("expected_error_category", "NONE"):
            raise ValueError((name, rc, expected_exit, report and report["error_category"]))
        if truth is not None:
            check_raw_uniqueness(report)
            if digest:
                check_steps(report, truth, work["case_id"])
            else:
                verify_m0(report, truth, work["case_id"], "m2")
            if name in ("C02", "C12"):
                rank = report["frontier_order"]
                assert rank["effective"] == "static" and rank["build_status"] == "COMPLETE"
                assert rank["effective_anchor"] == ("dm-b" if name == "C12" else "legacy")
        reports[name] = report
    for expected, actual in (("base00", "C00"), ("base10", "C10")):
        if normalize_timing(reports[expected]) != normalize_timing(reports[actual]):
            raise ValueError(f"feature-off report mismatch: {expected}/{actual}")
    if transport == "json":
        if no_digest(reports["base00"]) != normalize_timing(reports["v2"]):
            raise ValueError("frozen V2 comparator mismatch")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "pre-b", "v2", "stage-a", "independent", "evidence"):
        parser.add_argument("--" + name, type=lambda p: Path(p).resolve(), required=True)
    parser.add_argument("--focused", action="store_true")
    parser.add_argument("--full-resource", action="store_true", help="Disable process address limits for ASan")
    args = parser.parse_args()
    args.evidence.mkdir()
    work_items = [(kind, work) for kind, work in cohorts(args.stage_a, args.independent)
                  if not args.focused or kind not in ("corpus", "stream", "independent", "stage-a")
                  or work["case_id"] in ("K33-k2-03-r1-s3", "invalid-k")]
    save(args.evidence / "manifest.json", work_items)
    ids = {p: sha(p) for p in (args.candidate, args.pre_b, args.v2)}
    common = ["--anchor-mode", "dm-b"]
    static = ["--frontier-order", "static"]
    config = [("v2", args.v2, [], False), ("base00", args.pre_b, [], True),
              ("C00", args.candidate, ["--frontier-order", "legacy"], True),
              ("C02", args.candidate, static, True), ("base10", args.pre_b, common, True),
              ("C10", args.candidate, common, True), ("C12", args.candidate, common+static, True)]
    resource = ["--resource-policy", "full"] if args.full_resource else []
    tally = Counter()
    with (args.evidence / "results.jsonl").open("w") as log:
        for cohort, work in work_items:
            name = work["case_id"]
            folder = args.evidence / cohort / name
            folder.mkdir(parents=True)
            inp = folder / "workload.json"
            save(inp, work)
            fmt = "json"
            try:
                verify_modes(folder, work, fmt, [*resource, "--workload", inp], config, ids)
                if args.focused and cohort in ("typed", "topology") and not work.get("expected_exit_code"):
                    if raw_eligible(work):
                        fmt = "raw"
                        verify_modes(folder, work, fmt, [*resource, *raw_args(folder, work)], config[1:], ids)
                    fmt = "managed"
                    convert_dir = folder / "managed"
                    convert_dir.mkdir()
                    manifest = convert(convert_dir, work)
                    verify_modes(folder, work, fmt, [*resource, "--manifest", manifest], config[1:], ids)
                status = "EXPECTED_REJECTION" if work.get("expected_exit_code") else "PASS"
                reason = ""
            except Exception as exc:
                status, reason = "FAIL", repr(exc)
            log.write(json.dumps(dict(case=name, cohort=cohort, status=status, transport=fmt, reason=reason,
                                      input_sha256=sha(inp), attempts=len(list(folder.glob("*.attempt.json"))))) + "\n")
            log.flush()
            tally[status] += 1
    print(dict(tally))
    return int(tally["FAIL"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
