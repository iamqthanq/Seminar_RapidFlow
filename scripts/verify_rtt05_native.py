#!/usr/bin/env python3
"""Preregister and compare RF60 native configurations against independent M0."""
import argparse
from collections import Counter
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path

from dstar_oracle import DStarDynamicOracle, DStarGraph, DStarUpdate, ResourceLimitError
from verify_dm_b import execute, raw_eligible
from verify_if3 import check_steps, no_digest
from verify_native_graph_controls import convert
from verify_native_graph_input import apx_update, m0_steps, normalize_timing, raw_args, save, sha, verify_m0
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


HUB_LONG_SHA256 = "7ba660cb817e0b8029f24f95d6744aaae0395540b68a2576dfd746696ce5484b"
SEALED_BINARIES = {
    "pre": "1a5614fbec06abf6a3ec5fecd345b52b594083ca5b35d5b47e8828848f3e6c07",
    "candidate": "94ab7bcc2ba878dde128a30ac3296d43cc3fe6443dbc850702f7369561ccfcc7",
    "frozen": "af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223",
}


class NativeCensored(RuntimeError):
    pass


def workload_bytes(work):
    return (json.dumps(work, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def oracle_steps(work, input_hash):
    if input_hash != HUB_LONG_SHA256:
        return m0_steps(work)
    q = DStarGraph.from_dict(work["query"])
    g = DStarGraph.from_dict(work["initial_graph"])
    if (len(q.vertices), len(g.vertices)) != (4, 10):
        raise ValueError("sealed hub-long dimensions do not match its oracle bound")
    # enumerate_snapshot checks math.perm(10, 4) before enumerating each snapshot.
    oracle = DStarDynamicOracle(q, g, work["k"], max_candidates=5040,
                                max_data_vertices=10, max_query_vertices=4)
    initial = set(oracle.current_matches)
    steps = []
    for update in work["updates"]:
        up = apx_update(update["op"], update["u"], update["v"], update["label"])
        op = "INSERT" if up["op"] == "+" else "DELETE"
        delta = oracle.apply_update(DStarUpdate(op, up["u"], up["v"], up["label"]))
        steps.append((up, delta, oracle.G.clone(), set(oracle.current_matches)))
    return sorted(q.vertices), initial, steps


def transports(entry):
    result = ["json"]
    work = entry["work"]
    if not work.get("expected_exit_code") and any(
            group in ("typed", "topology") for group, _ in entry["sources"]):
        if raw_eligible(work):
            result.append("raw")
        result.append("managed")
    return result


def attempt_plan(work, mode, transport, flags):
    anchor, frontier = MODES[mode]
    common = ["--engine", "m2", *flags, "--resource-policy", "full"]
    cli = [*common, "--anchor-mode", anchor, "--frontier-order", frontier, "--if3-digest"]
    for role in ("pre", "legacy", "fused"):
        yield role, f"{transport}-{mode}-{role}", "pre" if role == "pre" else "candidate", (
            [*cli, "--candidate-validation", "fused"] if role == "fused" else cli)
    if transport == "json" and mode == "F00" and not work.get("expected_exit_code"):
        yield "frozen", "json-frozen", "frozen", common


def compare(folder, work, config, binaries, transport, flags, truth, runner=execute):
    expected = work.get("expected_exit_code", 0)
    category = work.get("expected_error_category", "NONE")
    results = {}
    for role, label, binary_key, args in attempt_plan(work, config, transport, flags):
        binary, identity = binaries[binary_key]
        code, report = runner(folder, binary, label, args, identity)
        if code == 124:
            raise TimeoutError(label)
        if report and report.get("error_category") in ("WORK_BUDGET_EXCEEDED", "RESOURCE_LIMIT_ERROR"):
            raise NativeCensored(f"{label}: {report['error_category']}")
        if not report or code != expected or report["error_category"] != category:
            raise ValueError((label, code, expected, report and report["error_category"]))
        results[role] = report
    if truth is not None:
        for role, report in results.items():
            if role != "frozen":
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
    if "frozen" in results:
        frozen = results["frozen"]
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


def input_flags(folder, entry, prepare=False):
    work = entry["work"]
    flags = {"json": ["--workload", folder / "workload.json"]}
    if "raw" in transports(entry):
        flags["raw"] = (raw_args(folder, work) if prepare else [
            "-d", folder / "data.graph", "-q", folder / "query.graph",
            "-u", folder / "stream.update", "-k", str(work["k"])])
    if "managed" in transports(entry):
        managed = folder / "managed"
        if prepare:
            managed.mkdir()
            manifest = convert(managed, work)
        else:
            candidates = list((managed / "dataset/runs").glob("*/manifest.json"))
            if len(candidates) != 1 or (managed / "source.json").read_bytes() != workload_bytes(work):
                raise ValueError(f"managed input binding: {folder}")
            manifest = candidates[0]
        flags["managed"] = ["--manifest", manifest]
    return flags


def comparison_key(row):
    anchor, frontier = MODES[row["mode"]]
    if row.get("anchor", anchor) != anchor or row.get("frontier", frontier) != frontier:
        raise ValueError(f"mode metadata does not match comparison: {row}")
    return row["index"], row["case"], row["input_sha256"], row["transport"], anchor, frontier


def expected_rows(workloads, indices):
    for index in indices:
        entry = workloads[index]
        work = entry["work"]
        input_hash = sha256(workload_bytes(work)).hexdigest()
        for mode, (anchor, frontier) in MODES.items():
            for transport in transports(entry):
                yield dict(index=index, case=work["case_id"], input_sha256=input_hash,
                           mode=mode, transport=transport, anchor=anchor, frontier=frontier,
                           update_count=len(work["updates"]))


def check_keys(plan, rows):
    expected = {comparison_key(row): row for row in plan}
    actual = {}
    for row in rows:
        key = comparison_key(row)
        if key in actual:
            raise ValueError(f"duplicate comparison key: {key}")
        if key not in expected or row["update_count"] != expected[key]["update_count"]:
            raise ValueError(f"unexpected comparison binding: {key}")
        actual[key] = row
    missing = expected.keys() - actual.keys()
    if missing:
        raise ValueError(f"{len(missing)} missing comparison keys, first: {min(missing)}")
    return actual


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def verified_binaries(paths, require_sealed=False):
    result = {key: (path.resolve(), sha(path)) for key, path in paths.items()}
    if require_sealed and {key: digest for key, (_, digest) in result.items()} != SEALED_BINARIES:
        raise ValueError("binary SHA-256 does not match the Stage B seal")
    return result


def audit_inventory(workloads, indices, rows, roots, binaries):
    # Resolve planned guards independently of the ledger, including transport eligibility.
    actual = check_keys(expected_rows(workloads, indices), rows)
    for key, row in actual.items():
        expected = workloads[row["index"]]["work"].get("expected_exit_code")
        if row["status"] != ("EXPECTED_REJECTION" if expected else "PASS"):
            raise ValueError(f"unresolved comparison {key}: {row['status']} {row.get('reason')}")
    required_attempts = set()
    relevant_roots = set(roots.values())
    totals = Counter()
    for index in indices:
        entry = workloads[index]
        work = entry["work"]
        folder = roots[index] / f"{index:05d}"
        data = workload_bytes(work)
        if (folder / "workload.json").read_bytes() != data:
            raise ValueError(f"workload bytes differ from manifest: {index}")
        expected_rejection = bool(work.get("expected_exit_code"))
        flags = input_flags(folder, entry)
        input_hash = sha256(data).hexdigest()
        for mode in MODES:
            for transport in transports(entry):
                expected_status = "EXPECTED_REJECTION" if expected_rejection else "PASS"
                for _, label, binary_key, args in attempt_plan(work, mode, transport, flags[transport]):
                    result = folder / f"{label}.json"
                    path = folder / f"{label}.attempt.json"
                    if path in required_attempts:
                        raise ValueError(f"attempt matched twice: {path}")
                    required_attempts.add(path)
                    bind_attempt(path, result, binaries[binary_key], args, work, transport, input_hash)
                totals[f"{transport}/{expected_status}"] += 1
        totals["workloads"] += 1
        totals["expected_rejection_workloads" if expected_rejection else "legal_workloads"] += 1
        if not expected_rejection:
            totals["legal_updates"] += len(work["updates"])
    found = {path for root in relevant_roots for path in root.rglob("*.attempt.json")}
    if found != required_attempts:
        raise ValueError(f"unmatched native attempts: {sorted(found - required_attempts)[:3]}, "
                         f"missing: {sorted(required_attempts - found)[:3]}")
    totals["native_attempts"] = len(required_attempts)
    return dict(totals)


def bind_attempt(path, report, binary, flags, work, transport, input_hash):
    if not path.is_file() or not report.is_file():
        raise ValueError(f"missing required native attempt/report: {path}")
    attempt = json.loads(path.read_text())
    command = list(attempt["command"])
    executable, binary_hash = binary
    command[3] = Path(command[3]).resolve()
    expected = ["timeout", "--kill-after=2", "20", executable, *map(str, flags), "--output", str(report)]
    if command != expected or attempt["id"] != f"{path.parent.name}/{report.stem}":
        raise ValueError(f"native command binding: {path}")
    if any(not Path(command[command.index(flag) + 1]).is_file()
           for flag in ("--workload", "--manifest", "-d", "-q", "-u") if flag in command):
        raise ValueError(f"missing native input: {path}")
    if attempt["binary_sha256"] != binary_hash:
        raise ValueError(f"native binary hash: {path}")
    report_bytes = report.read_bytes()
    if (attempt["output_sha256"] != sha256(report_bytes).hexdigest()
            or attempt["exit"] != work.get("expected_exit_code", 0)):
        raise ValueError(f"native output/exit binding: {path}")
    value = json.loads(report_bytes)
    if (value["error_category"] != work.get("expected_error_category", "NONE")
            or (transport == "json" and value.get("raw_input_sha256") != input_hash)):
        raise ValueError(f"native report category/input binding: {report}")


def run_inventory(workloads, indices, output, binaries, sealed_inputs=None, oracle=oracle_steps):
    output = output.resolve()
    output.mkdir()
    save(output / "manifest.json", workloads)
    save(output / "selected-indices.json", indices)
    plan = list(expected_rows(workloads, indices))
    save(output / "comparison-plan.json", plan)
    grouped = {index: [] for index in indices}
    for row in plan:
        grouped[row["index"]].append(row)
    rows = []
    with (output / "results.jsonl").open("w") as ledger:
        for index in indices:
            entry = workloads[index]
            work = entry["work"]
            folder = output / f"{index:05d}"
            error, status = None, None
            try:
                folder.mkdir()
                path = folder / "workload.json"
                data = ((sealed_inputs / folder.name / path.name).read_bytes()
                        if sealed_inputs is not None else workload_bytes(work))
                if data != workload_bytes(work):
                    raise ValueError(f"workload bytes differ from manifest: {index}")
                path.write_bytes(data)
                truth = None if work.get("expected_exit_code") else oracle(work, sha(path))
                if truth is not None:
                    save(folder / "m0.json", [{"entered": sorted(d.entered), "exited": sorted(d.exited)}
                                              for _, d, _, _ in truth[2]])
                inputs = input_flags(folder, entry, prepare=True)
            except ResourceLimitError as exc:
                error, status = exc, "ORACLE_BLOCKED"
            except Exception as exc:
                error, status = exc, "UNATTEMPTED"
            json_steps = {}
            for spec in grouped[index]:
                mode, transport = spec["mode"], spec["transport"]
                reason, outcome = error, status
                if outcome is None:
                    try:
                        report = compare(folder, work, mode, binaries, transport, inputs[transport], truth)
                        if transport == "json":
                            json_steps[mode] = semantic_steps(report)
                        elif semantic_steps(report) != json_steps[mode]:
                            raise ValueError("transport semantics/counters")
                        outcome = "EXPECTED_REJECTION" if work.get("expected_exit_code") else "PASS"
                    except TimeoutError as exc:
                        reason, outcome = exc, "TIMEOUT"
                    except NativeCensored as exc:
                        reason, outcome = exc, "RESOURCE_CENSORED"
                    except Exception as exc:
                        reason, outcome = exc, "FAIL"
                row = dict(spec, status=outcome, reason=repr(reason) if reason else None)
                rows.append(row)
                ledger.write(json.dumps(row) + "\n")
                ledger.flush()
    try:
        summary = audit_inventory(workloads, indices, rows, dict.fromkeys(indices, output), binaries)
        result = dict(complete=True, **summary)
    except (OSError, ValueError, KeyError) as exc:
        result = dict(complete=False, reason=str(exc), statuses=dict(Counter(row["status"] for row in rows)))
    save(output / "closure.json", result)
    print(result, flush=True)
    return int(not result["complete"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "pre", "frozen", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    for name in ("rf58", "stage-a", "observer", "manifest", "sealed-inputs"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--indices", type=int, nargs="+")
    parser.add_argument("--sample", type=int)
    parser.add_argument("--require-sealed-binaries", action="store_true")
    args = parser.parse_args()
    if args.manifest:
        workloads = json.loads(args.manifest.read_text())
    elif args.rf58 and args.stage_a and args.observer:
        workloads = inventory(args.rf58, args.stage_a, args.observer)
    else:
        parser.error("provide --manifest or all three inventory sources")
    if args.indices is not None and args.sample is not None:
        parser.error("--indices and --sample are mutually exclusive")
    indices = args.indices if args.indices is not None else list(range(len(workloads)))[:args.sample]
    if not indices or len(set(indices)) != len(indices) or any(not 0 <= i < len(workloads) for i in indices):
        parser.error("select distinct workload indices within the manifest")
    paths = {key: getattr(args, key) for key in ("candidate", "pre", "frozen")}
    return run_inventory(workloads, indices, args.output, verified_binaries(paths, args.require_sealed_binaries),
                         args.sealed_inputs)


if __name__ == "__main__":
    raise SystemExit(main())
