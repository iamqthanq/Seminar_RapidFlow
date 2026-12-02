#!/usr/bin/env python3
"""Preregister and compare RF60 native configurations against independent M0."""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from verify_dm_b import execute, raw_eligible
from verify_if3 import check_steps, no_digest
from verify_native_graph_controls import convert
from verify_native_graph_input import m0_steps, normalize_timing, raw_args, save, sha, verify_m0
from verify_rtt03_native import graph_from_archive
from verify_rtt04_native import MODES


def inventory(rf58, stage_a, observer):
    entries = list(json.loads(rf58.read_text()))
    for row in json.loads(stage_a.read_text())["cases"]:
        invalid = {"expected_exit_code": 3, "expected_error_category": "DOMAIN_ERROR"}
        entries.append(("rf60-stage-a", dict(
            case_id=row["case"], k=row["k"], query=graph_from_archive(row["query"]),
            initial_graph=graph_from_archive(row["graph"]),
            updates=[dict(u, op="+" if u["op"] == "INSERT" else "-") for u in row["updates"]],
            **(invalid if row["case"] == "invalid-k" else {}))))
    for row in json.loads(observer.read_text())["cases"]:
        path = Path(row["path"])
        assert sha(path) == row["sha256"]
        work = json.loads(path.read_text())
        work["case_id"] = row["case"]
        entries.append(("rf60-observer", work))
    unique = {}
    for source, work in entries:
        semantic = {k: v for k, v in work.items() if k != "case_id"}
        digest = sha256(json.dumps(semantic, sort_keys=True).encode()).hexdigest()
        entry = unique.setdefault(digest, dict(work=work, sources=[]))
        entry["sources"].append([source, work["case_id"]])
    return list(unique.values())


def attempt(folder, binary, name, cli, identity, expected, category):
    code, report = execute(folder, binary, name, cli, identity)
    if code == 124:
        raise TimeoutError(name)
    assert report and code == expected and report["error_category"] == category, (
        name, code, expected, report and report["error_category"])
    return report


def compare(folder, work, config, binaries, transport, flags, truth):
    anchor, frontier = MODES[config]
    expected = work.get("expected_exit_code", 0)
    category = work.get("expected_error_category", "NONE")
    common = ["--engine", "m2", *flags, "--resource-policy", "full"]
    cli = [*common, "--anchor-mode", anchor, "--frontier-order", frontier, "--if3-digest"]
    results = {}
    for role in ("pre", "legacy", "fused"):
        binary, identity = binaries["pre" if role == "pre" else "candidate"]
        args = cli if role != "fused" else [*cli, "--candidate-validation", "fused"]
        results[role] = attempt(folder, binary, f"{transport}-{config}-{role}",
                                args, identity, expected, category)
    if truth is not None:
        for role, report in results.items():
            check_steps(report, truth, f"{work['case_id']}:{config}:{role}")
        stats = results["fused"]["candidate_validation"]
        assert stats["effective"] == "fused" and stats["work_exhausted_steps"] == 0
        assert stats["reserved_units"] == stats["consumed_reservation"]
        assert stats["unused_reservation"] == 0
        assert stats["work_units"] == (
            stats["incident_records"] + stats["staged_records"] + stats["reserved_units"]
            + results["fused"]["counters"]["candidate_extensions"])
    baseline = normalize_timing(results["pre"])
    assert baseline == normalize_timing(results["legacy"]), ("feature-off", config)
    candidate = normalize_timing(results["fused"])
    candidate.pop("candidate_validation", None)
    assert baseline == candidate, ("traversal/counters/sequence", config)
    if transport == "json" and config == "F00" and truth is not None:
        binary, identity = binaries["frozen"]
        frozen = attempt(folder, binary, "json-frozen", common, identity, expected, category)
        verify_m0(frozen, truth, work["case_id"], "m2")
        assert no_digest(deepcopy(results["pre"])) == normalize_timing(frozen), "frozen parity"
    return results["fused"]


def semantic_steps(report):
    # Input transports can assign different dense IDs, which can change the
    # enumeration sequence. Within each transport compare() checks full order.
    steps = normalize_timing(report["steps"])
    for step in steps:
        for field in ("entered_tuples", "exited_tuples"):
            step[field] = sorted(step[field])
    return steps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "pre", "frozen", "rf58", "stage-a", "observer", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--sample", type=int)
    args = parser.parse_args()
    args.output.mkdir()
    workloads = inventory(args.rf58, args.stage_a, args.observer)
    if args.sample:
        workloads = workloads[:args.sample]
    save(args.output / "manifest.json", workloads)
    binaries = {key: (getattr(args, key), sha(getattr(args, key)))
                for key in ("candidate", "pre", "frozen")}
    totals = Counter()
    with (args.output / "results.jsonl").open("w") as ledger:
        for index, entry in enumerate(workloads):
            work = entry["work"]
            folder = args.output / f"{index:05d}"
            folder.mkdir()
            inp = folder / "workload.json"
            save(inp, work)
            expected = work.get("expected_exit_code", 0)
            truth = None if expected else m0_steps(work)
            if truth is not None:
                save(folder / "m0.json", [{"entered": sorted(d.entered), "exited": sorted(d.exited)}
                                          for _, d, _, _ in truth[2]])
            inputs = {"json": ["--workload", inp]}
            if truth is not None and any(g in ("typed", "topology") for g, _ in entry["sources"]):
                if raw_eligible(work):
                    inputs["raw"] = raw_args(folder, work)
                managed = folder / "managed"
                managed.mkdir()
                inputs["managed"] = ["--manifest", convert(managed, work)]
            for mode in MODES:
                json_steps = None
                for transport, flags in inputs.items():
                    reason = None
                    try:
                        report = compare(folder, work, mode, binaries, transport, flags, truth)
                        if transport == "json":
                            json_steps = semantic_steps(report)
                        else:
                            assert semantic_steps(report) == json_steps, "transport semantics/counters"
                        status = "EXPECTED_REJECTION" if expected else "PASS"
                    except (AssertionError, ValueError, KeyError, TimeoutError) as error:
                        status = "TIMEOUT" if isinstance(error, TimeoutError) else "FAIL"
                        reason = repr(error)
                    row = dict(index=index, case=work["case_id"], mode=mode, transport=transport,
                               status=status, reason=reason, input_sha256=sha(inp),
                               update_count=len(work["updates"]))
                    ledger.write(json.dumps(row) + "\n")
                    ledger.flush()
                    totals[status] += 1
    print(dict(totals), flush=True)
    return int(bool(totals["FAIL"] or totals["TIMEOUT"]))


if __name__ == "__main__":
    raise SystemExit(main())
