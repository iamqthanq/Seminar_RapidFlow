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
    ARMS, add_scope_arguments, analyze, check_inventory, checked_output, effective,
    load_plan, planned_attempts, read_ledger, run, state_rows, verify_campaign,
)
from verify_native_graph_input import save, sha
from dstar_oracle import ResourceLimitError


def audit(plan, campaign, scope="full", cases=None):
    table, destinations = verify_campaign(plan, campaign, scope, cases)
    items = {item["case"]: item for item in plan["cases"]}
    for role, (path, digest) in plan["binaries"].items():
        if sha(Path(path)) != digest:
            raise ValueError(f"archive binary: {role}")
    for key, row in table.items():
        item = items[row["case"]]
        path = Path(item["path"])
        if sha(path) != row["input_sha256"]:
            raise ValueError("input file hash")
        if "command" not in row:
            if row["status"] not in ("UNATTEMPTED", "ORACLE_BLOCKED", "FAIL"):
                raise ValueError("missing command")
            continue
        binary = plan["binaries"]["frozen" if row["arm"] == "B0" else "current"][0]
        purpose = {"check": "correctness", "common": "performance", "profile-if3": "diagnostic"}[row["track"]]
        expected_report = str(destinations[key])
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


def scope_controls(plan, plan_path, campaign, table):
    campaign = campaign.resolve()
    provenance = campaign / "sources.json"
    sources = (json.loads(provenance.read_text()) if provenance.exists() else
               [dict(root=str(campaign), indices=list(range(len(table))))])
    indexed = []
    for source in sources:
        root = Path(source["root"])
        inventory = json.loads((root / "inventory.json").read_text())
        indexed.append((str(root), [(pos, inventory[pos]["case"]) for pos in source["indices"]]))
    all_cases = {item["case"] for item in plan["cases"]}
    omitted = "irrelevant-no-match"
    focused = ["diamond-short", "diamond-approximate"]
    results = []

    with TemporaryDirectory(prefix="rf63-scope-control-") as tmp:
        tmp = Path(tmp)

        def view(name, inventory_cases, ledger_cases, include_sources=True):
            folder = tmp / name
            folder.mkdir()
            save(folder / "inventory.json",
                 [spec for spec in plan["attempts"] if spec["case"] in inventory_cases])
            rows = [row for row in table.values() if row["case"] in ledger_cases]
            (folder / "attempts.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
            if include_sources:
                save(folder / "sources.json", [
                    dict(root=root, indices=[pos for pos, case in indices if case in ledger_cases])
                    for root, indices in indexed
                ])
            return folder

        def check(name, folder, scope, cases, reason=None):
            observed = {}
            for label, invoke in (
                ("audit", lambda: len(audit(plan, folder, scope, cases))),
                ("analyze", lambda: analyze(plan_path, folder, scope, cases, tmp / "summary.json")),
            ):
                try:
                    result = invoke()
                except ValueError as error:
                    if reason is None or reason not in str(error):
                        raise
                    observed[label] = str(error)
                else:
                    if reason is not None:
                        raise ValueError(f"control missed: {name} ({label})")
                    expected = len(planned_attempts(plan, scope, cases)) if label == "audit" else 0
                    if result != expected:
                        raise ValueError(f"positive control failed: {name} ({label})")
                    observed[label] = result
            results.append(dict(control=name, scope=scope.upper(), cases=cases,
                                rows=len(read_ledger(folder)),
                                status="DETECTED" if reason else "PASS", observed=observed))

        subset = all_cases - {omitted}
        mismatch = "execution inventory differs from sealed plan"
        check("coupled-workload-omission", view("coupled", subset, subset), "full", None, mismatch)
        check("workload-omission-without-provenance", view("direct", subset, subset, False),
              "full", None, mismatch)
        check("897-of-936-ledger-only", view("ledger", all_cases, subset),
              "full", None, "missing planned keys")
        one = view("one", focused[:1], focused[:1])
        two = view("two", focused, focused)
        check("focused-missing-case", one, "focused", focused, mismatch)
        check("focused-extra-case", two, "focused", focused[:1], mismatch)
        check("focused-empty-selection", one, "focused", [], "nonempty case list")
        check("focused-duplicate-selection", one, "focused", focused[:1] * 2, "duplicate focused case")
        check("focused-unknown-selection", one, "focused", ["not-in-sealed-plan"], "unknown focused case")
        for action in ("missing", "duplicate"):
            folder = view(f"{action}-source", focused, focused)
            path = folder / "sources.json"
            mapping = json.loads(path.read_text())
            indices = next(source["indices"] for source in mapping if source["indices"])
            index = indices.pop()
            if action == "duplicate":
                indices.extend([index, index])
            save(path, mapping)
            check(f"provenance-{action}-key", folder, "focused", focused,
                  f"{action} provenance attempt")
        check("valid-explicit-focused-inventory", two, "focused", focused)
        check("valid-full-sealed-inventory", campaign, "full", None)
    return results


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
                rc = run(argparse.Namespace(plan=plan_path, output=dest, scope="focused", cases=[case]))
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
    add_scope_arguments(parser)
    args = parser.parse_args()
    plan = load_plan(args.plan)
    table = audit(plan, args.campaign.resolve(), args.scope, args.cases)
    controls = []
    if args.scope == "full":
        controls.extend(negative_controls(plan, args.plan, table))
        controls.extend(scope_controls(plan, args.plan, args.campaign, table))
    save(args.output, dict(scope=args.scope.upper(), workloads=len({row["case"] for row in table.values()}),
                           attempts=len(table), statuses=dict(Counter(r["status"] for r in table.values())),
                           controls=controls))


if __name__ == "__main__":
    main()
