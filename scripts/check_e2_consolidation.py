#!/usr/bin/env python3
"""Independent replay of attempt bindings and negative inventory controls for RF63."""
import argparse
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from e2_consolidation import (
    ARMS, attempt_key, check_inventory, checked_output, effective, load_plan, run, state_rows,
)
from verify_native_graph_input import save, sha
from dstar_oracle import ResourceLimitError


def audit(plan, campaign):
    planned = json.loads((campaign / "inventory.json").read_text())
    rows = list(map(json.loads, (campaign / "attempts.jsonl").read_text().splitlines()))
    table = check_inventory(planned, rows, check_files=True)
    items = {item["case"]: item for item in plan["cases"]}
    for role, (path, digest) in plan["binaries"].items():
        if sha(Path(path)) != digest:
            raise ValueError(f"archive binary: {role}")
    provenance = campaign / "sources.json"
    destinations = {}
    if provenance.exists():
        for source in json.loads(provenance.read_text()):
            root = Path(source["root"])
            specs = json.loads((root / "inventory.json").read_text())
            for pos in source["indices"]:
                destinations[attempt_key(specs[pos])] = root / f"{pos:04d}" / "report.json"
    for pos, spec in enumerate(planned):
        row = table[attempt_key(spec)]
        item = items[spec["case"]]
        path = Path(item["path"])
        if sha(path) != row["input_sha256"]:
            raise ValueError("input file hash")
        if "command" not in row:
            if row["status"] not in ("UNATTEMPTED", "ORACLE_BLOCKED", "FAIL"):
                raise ValueError("missing command")
            continue
        binary = plan["binaries"]["frozen" if row["arm"] == "B0" else "current"][0]
        purpose = {"check": "correctness", "common": "performance", "profile-if3": "diagnostic"}[row["track"]]
        expected_report = str(destinations[attempt_key(spec)] if provenance.exists()
                              else campaign / f"{pos:04d}" / "report.json")
        cmd = [binary, "--engine", "m2", "--workload", str(path),
               "--resource-policy", "full", "--execution-purpose", purpose, "--output", expected_report]
        if row["arm"] != "B0":
            anchor, frontier, validation = ARMS[row["arm"]]
            cmd += ["--anchor-mode", anchor, "--frontier-order", frontier,
                    "--candidate-validation", validation]
        if row["profile"]:
            cmd += ["--profile", "--if3-digest"]
        if row["command"] != cmd or row["report"] != expected_report:
            raise ValueError("unbound execution command")
        if row["status"] in ("PASS", "FALLBACK"):
            report = json.loads(Path(expected_report).read_text())
            if (report["status"] != "SUCCESS" or effective(report) != tuple(row["effective"])
                    or report.get("profiling_enabled", False) != row["profile"]
                    or report["raw_input_sha256"] != row["input_sha256"]
                    or report["execution"] != row["execution"]
                    or any(("if3" in step) != row["profile"] for step in report["steps"])):
                raise ValueError("unbound report semantics")
            for field in ("counters", "macro_timing", "profiling", "dm_b", "frontier_order",
                          "candidate_validation"):
                if row[field] != report.get(field, {} if field in ("macro_timing", "profiling") else None):
                    raise ValueError(f"unbound report field: {field}")
    return table


def negative_controls(plan, plan_path, table):
    case = "diamond-short"
    keys = [(case, arm, "common", 0) for arm in ARMS]
    rows = [table[key] for key in keys]
    schedule = [{k: row[k] for k in plan["attempts"][0]} for row in rows]
    controls = []

    def reject(name, fn, *args):
        try:
            fn(*args)
        except (ValueError, KeyError, FileNotFoundError, ResourceLimitError) as error:
            controls.append(dict(control=name, status="DETECTED", reason=str(error)))
        else:
            raise ValueError(f"control missed: {name}")

    for name, candidate in (
        ("missing-workload", []), ("missing-configuration", rows[1:]),
        ("unmatched-round", rows[:-1]), ("duplicate-repetition", [*rows, rows[-1]]),
        ("wrong-binary", [dict(rows[0], binary_sha256="0"*64), *rows[1:]]),
        ("wrong-input", [dict(rows[0], input_sha256="0"*64), *rows[1:]]),
        ("wrong-resource", [dict(rows[0], resource="none"), *rows[1:]]),
        ("missing-report", [dict(rows[0], report_sha256=None), *rows[1:]]),
        ("profile-in-timing", [dict(rows[0], profile=True), *rows[1:]]),
        ("fallback-as-active", [*rows[:-1], dict(rows[-1], effective=list(ARMS["B1"]))]),
        ("censored-as-complete", [dict(rows[0], exit=124), *rows[1:]]),
    ):
        reject(name, check_inventory, schedule, candidate)

    item = next(x for x in plan["cases"] if x["case"] == case)
    work = json.loads(Path(item["path"]).read_text())
    truth, states = state_rows(work)
    valid = json.loads(Path(table[case, "C1", "profile-if3", 0]["report"]).read_text())

    def compare_modified(modify, name, profile="profile-if3"):
        altered = deepcopy(valid)
        modify(altered)
        reject(name, checked_output, altered, work, truth, states, profile)

    def first_tuple(report):
        for step in report["steps"]:
            for field in ("entered_tuples", "exited_tuples"):
                if step[field]:
                    return step[field]
        raise KeyError("fixture missing expected event")

    compare_modified(lambda r: r["query_canonical_order"].reverse(), "coordinate-order")
    compare_modified(lambda r: first_tuple(r).append(first_tuple(r)[0]), "duplicate-output")
    def missing(r):
        first_tuple(r).pop()
    compare_modified(missing, "missing-tuple")
    compare_modified(lambda r: r["steps"][0].pop("if3"), "wrong-output-contract")
    compare_modified(lambda r: r["steps"][0]["if3"]["digest"].update(count=-1), "wrong-digest")
    wider = deepcopy(work)
    wider["initial_graph"]["vertices"] += [dict(id=10000+i, label=0) for i in range(11)]
    from dstar_oracle import DStarDynamicOracle, DStarGraph
    q = DStarGraph.from_dict(wider["query"])
    g = DStarGraph.from_dict(wider["initial_graph"])
    try:
        DStarDynamicOracle(q, g, wider["k"])
    except ResourceLimitError as error:
        with TemporaryDirectory(prefix="rf63-oracle-control-") as tmp:
            dest = Path(tmp) / "blocked"
            with patch("e2_consolidation.state_rows", side_effect=error):
                rc = run(argparse.Namespace(plan=plan_path, output=dest, cases=[case]))
            results = [json.loads(line) for line in (dest / "attempts.jsonl").read_text().splitlines()]
            if (rc != 1 or results[0]["status"] != "ORACLE_BLOCKED"
                    or any(row["status"] != "UNATTEMPTED" for row in results[1:])
                    or any("command" in row for row in results)):
                raise ValueError("oracle failure did not close its unattempted rows")
            controls.append(dict(control="oracle-cap", status="DETECTED", exit=rc,
                                 reason=str(error), ledger=results))
    else:
        raise ValueError("oracle cap not reached")
    check_inventory(schedule, rows)
    controls.append(dict(control="valid-inventory", status="PASS"))
    return controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("plan", "campaign", "output"):
        parser.add_argument(field, type=Path)
    args = parser.parse_args()
    plan = load_plan(args.plan)
    table = audit(plan, args.campaign.resolve())
    save(args.output, dict(attempts=len(table), statuses=dict(Counter(r["status"] for r in table.values())),
                           controls=negative_controls(plan, args.plan, table)))


if __name__ == "__main__":
    main()
