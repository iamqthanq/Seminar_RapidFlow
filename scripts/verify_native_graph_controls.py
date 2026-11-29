#!/usr/bin/env python3
"""Run RF42 input rejection controls and bounded order/performance witnesses."""

import argparse
import copy
from concurrent.futures import ThreadPoolExecutor
import csv
import itertools
import json
from pathlib import Path
import sys

from verify_native_graph_input import (
    ROOT, apx_update, as_graph, load, normalize_timing, raw_args, run_attempt, save, sha,
)


def convert(directory, workload):
    source = directory / "source.json"
    save(source, workload)
    exit_code, _, _ = run_attempt(directory, "convert", [
        sys.executable, "-B", ROOT / "scripts/convert_graph_format.py", "json-to-graph",
        "--mode", "dataset", "--input", source, "--output-dir", directory / "dataset",
        "--dataset-id", "controls",
    ])
    if exit_code:
        raise ValueError(f"RF40 conversion failed in {directory}")
    return next((directory / "dataset/runs").glob("*/manifest.json"))


def base_workload():
    return {
        "case_id": "rf42_control",
        "k": 0,
        "query": as_graph([(10, 0), (20, 0)], [(10, 20, 0)]),
        "initial_graph": as_graph([(11, 0), (25, 0), (57, 0)], [(11, 25, 0)]),
        "updates": [apx_update("+", 57, 25, 0), apx_update("-", 25, 57, 0)],
    }


def execute(directory, name, binary, args, output=None, **options):
    output = output or directory / f"{name}.json"
    cmd = [binary, "--engine", options.get("engine", "m2"), *args, "--output", output]
    keys = {"--workload", "--manifest", "-d", "-q", "-u"}
    hashes = {}
    for flag, path in zip(cmd, cmd[1:]):
        if flag in keys and Path(path).is_file():
            hashes[flag] = sha(Path(path))
    if "--manifest" in hashes:
        path = Path(cmd[cmd.index("--manifest") + 1])
        try:
            obj = load(path)
        except ValueError:
            obj = {}
        for name_key in ("codec_path", "data_graph_path", "query_graph_path", "stream_path"):
            if isinstance(obj.get(name_key), str):
                component = path.parent / obj[name_key]
                if component.is_file():
                    hashes[name_key] = sha(component)
    rc, elapsed, rss = run_attempt(directory, name, cmd)
    try:
        result = load(output) if output.exists() else {}
    except (OSError, ValueError):
        result = {}
    return result, {
        "case": name,
        "exit": rc,
        "actual_category": result.get("error_category", "CLI_ARG_ERROR" if rc == 1 else "NO_REPORT"),
        "wall_s": elapsed,
        "rss_kib": rss,
        "hashes": json.dumps(hashes, sort_keys=True),
        "output_sha256": sha(output) if output.exists() and output.is_file() else None,
    }


def write_rows(path, rows):
    fields = list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run_negatives(binary, directory):
    directory.mkdir()
    rows = []
    original = base_workload()

    def check(name, args, code, category, contains=None, output=None):
        result, row = execute(directory, name, binary, args, output=output)
        log = (directory / f"{name}.log").read_text()
        row.update(expected_category=category, expected_exit=code, expected_detail=contains,
                   observed_detail=result.get("error_message", log.strip()))
        row["status"] = "PASS" if (
            row["exit"] == code and row["actual_category"] == category
            and (contains is None or contains in log or contains in result.get("error_message", ""))
            and not any(step.get("commit_status") == "COMMITTED" for step in result.get("steps", ()))
        ) else "FAIL"
        rows.append(row)

    root = directory / "raw"
    root.mkdir()
    args = raw_args(root, original)
    original_files = {p.name: p.read_bytes() for p in root.iterdir()}
    check("duplicate_cli", args + ["--k", "0"], 1, "CLI_ARG_ERROR", "Duplicate")
    check("duplicate_profile", args + ["--profile", "--profile"], 1, "CLI_ARG_ERROR", "Duplicate --profile")
    check("duplicate_recovery", args + ["--continue-on-error", "--continue-on-error"],
          1, "CLI_ARG_ERROR", "Duplicate --continue-on-error")
    check("missing_component", args[:4], 1, "CLI_ARG_ERROR", "requires all")
    check("input_conflict", args + ["--workload", "x"], 1, "CLI_ARG_ERROR", "cannot be combined")
    check("negative_cli_k", args[:-1] + ["-1"], 1, "CLI_ARG_ERROR", "Invalid --k")
    check("domain_k", args[:-1] + ["1"], 3, "DOMAIN_ERROR")
    check("max_line", args + ["--max-line-bytes", "4"], 5, "RESOURCE_LIMIT_ERROR", "max_line_bytes")
    check("dynamic_edge_limit", args + ["--max-edges", "1", "--validate-only"],
          5, "RESOURCE_LIMIT_ERROR", "peak edge")
    check("file_alias", args, 1, "CLI_ARG_ERROR", "aliasing", output=root / "data.graph")
    assert (root / "data.graph").read_bytes() == original_files["data.graph"]
    alias = root / "hardlink"
    alias.hardlink_to(root / "data.graph")
    check("hardlink_alias", args, 1, "CLI_ARG_ERROR", "inode aliasing", output=alias)
    symlink = root / "symlink"
    symlink.symlink_to(root / "stream.update")
    check("symlink_alias", args, 1, "CLI_ARG_ERROR", "aliasing", output=symlink)
    for name, filename, text, detail, code, category in (
        ("vertex", "data.graph", "v 1\n", "vertex line", 2, "INPUT_SCHEMA_ERROR"),
        ("edge", "data.graph", "v 1 0\ne 1 0\n", "edge line", 2, "INPUT_SCHEMA_ERROR"),
        ("stream", "stream.update", "e 1 2 3 extra\n", "expected", 2, "INPUT_SCHEMA_ERROR"),
        ("duplicate_vertex", "data.graph", "v 1 0\nv 1 0\n", "duplicate vertex", 2, "INPUT_SCHEMA_ERROR"),
        ("duplicate_edge", "data.graph", "v 1 0\nv 2 0\ne 1 2 0\ne 2 1 0\n",
         "Duplicate undirected edge", 2, "INPUT_SCHEMA_ERROR"),
        ("loop", "data.graph", "v 1 0\ne 1 1 0\n", "self-loop", 2, "INPUT_SCHEMA_ERROR"),
        ("missing_endpoint", "data.graph", "v 1 0\ne 1 2 0\n", "undeclared edge", 2, "INPUT_SCHEMA_ERROR"),
        ("overflow", "data.graph", "v 9223372036854775808 0\n", "invalid integer", 2, "INPUT_SCHEMA_ERROR"),
        ("disconnected", "query.graph", "v 10 0\nv 20 0\n", None, 3, "DOMAIN_ERROR"),
    ):
        path = root / filename
        path.write_text(text)
        check(name, args, code, category, detail)
        path.write_bytes(original_files[filename])

    manifest = convert(directory, original)
    managed = ["--manifest", str(manifest)]
    clean_manifest_bytes = manifest.read_bytes()
    clean_manifest = load(manifest)
    codec = manifest.parent / clean_manifest["codec_path"]
    clean_codec_bytes = codec.read_bytes()
    clean_codec = load(codec)

    def manifest_mutation(name, mutate, expected=None):
        candidate = copy.deepcopy(clean_manifest)
        mutate(candidate)
        save(manifest, candidate)
        check(name, managed, 2, "INPUT_SCHEMA_ERROR", expected)
        manifest.write_bytes(clean_manifest_bytes)

    manifest_mutation("unsupported_manifest", lambda m: m.update(manifest_schema="rf40-meta-v2"), "unsupported manifest")
    manifest_mutation("missing_codec_sha", lambda m: m["file_sha256"].pop("codec_json"), "file_sha256.codec_json")
    for key in ("data_graph", "query_graph", "stream_update", "codec_json"):
        def wrong_digest(m):
            m["file_sha256"][key] = "0" * 64
            if key == "codec_json":
                m["codec_sha256"] = "0" * 64
        manifest_mutation(f"bad_sha_{key}", wrong_digest, "SHA-256 mismatch")
    manifest_mutation("dataset_identity", lambda m: m.update(dataset_id="wrong"), "dataset_id")
    manifest_mutation("codec_version", lambda m: m.update(codec_version=2), "codec_version")
    manifest_mutation("missing_query_mapping", lambda m: m.pop("query_vertex_mapping"), "query_vertex_mapping")
    manifest_mutation("missing_k", lambda m: m.pop("k"), "integer k")
    manifest_mutation("boolean_k", lambda m: m.update(k=True), "exact integer")
    manifest_mutation("invalid_max_work", lambda m: m["source_extra_fields"].update(max_work=True), "max_work")
    manifest_mutation("unexpected_exec_config", lambda m: m.update(execution_config={}), "execution field")
    manifest_mutation("ext_code_collision", lambda m: m["query_label_extensions"].update(
        edge={"kind": "compact_table", "entries": [[0, "str", "q"]]}), "duplicate label code")
    manifest_mutation("ext_value_collision", lambda m: m["query_label_extensions"].update(
        edge={"kind": "compact_table", "entries": [[9, "int", 0]]}), "duplicate typed")
    manifest.write_bytes(b'{"k": 0,' + clean_manifest_bytes.lstrip()[1:])
    check("duplicate_manifest_key", managed, 2, "INPUT_SCHEMA_ERROR", "duplicate JSON key")
    manifest.write_bytes(clean_manifest_bytes)

    def codec_mutation(name, mutate, expected=None, mutate_manifest=None):
        candidate = copy.deepcopy(clean_codec)
        changed = copy.deepcopy(clean_manifest)
        mutate(candidate)
        if mutate_manifest:
            mutate_manifest(changed)
        save(codec, candidate)
        changed["codec_sha256"] = changed["file_sha256"]["codec_json"] = sha(codec)
        save(manifest, changed)
        check(name, managed, 2, "INPUT_SCHEMA_ERROR", expected)
        manifest.write_bytes(clean_manifest_bytes)
        codec.write_bytes(clean_codec_bytes)

    codec_mutation("unsupported_codec", lambda c: c.update(codec_schema="unknown"), "unsupported codec")
    codec_mutation("non_bijective", lambda c: c["data_vertex_mapping"]["external_ids"].__setitem__(1, 11),
                   "duplicate external_id")
    codec_mutation("negative_code", lambda c: c["vertex_label_mapping"]["entries"].append([-1, "int", 2]),
                   "outside native uint32")
    codec_mutation("sentinel", lambda c: c["vertex_label_mapping"]["entries"].append([2**32-2, "int", 2]),
                   "outside native uint32")
    codec_mutation("typed_collision", lambda c: c["vertex_label_mapping"]["entries"].append([5, "int", 0]),
                   "duplicate typed")
    codec_mutation("missing_label", lambda c: c["vertex_label_mapping"]["entries"].clear(), "absent from codec")
    codec_mutation("extension_smuggling", lambda c: c["edge_label_mapping"]["entries"].clear(),
                   "absent from base codec", lambda m: m["query_label_extensions"].update(
                       edge={"kind": "compact_table", "entries": [[0, "int", 0]]}))
    codec.write_bytes(b'{"codec_version": 1,' + clean_codec_bytes.lstrip()[1:])
    changed = copy.deepcopy(clean_manifest)
    changed["codec_sha256"] = changed["file_sha256"]["codec_json"] = sha(codec)
    save(manifest, changed)
    check("duplicate_codec_key", managed, 2, "INPUT_SCHEMA_ERROR", "duplicate JSON key")
    manifest.write_bytes(clean_manifest_bytes)
    codec.write_bytes(clean_codec_bytes)

    stream = manifest.parent / clean_manifest["stream_path"]
    stream_bytes = stream.read_bytes()
    changed = copy.deepcopy(clean_manifest)
    candidate = stream_bytes.splitlines()
    # Observe a different known base label by adding it to the base codec.
    tokens = candidate[1].split()
    tokens[-1] = b"1"
    stream.write_bytes(candidate[0] + b"\n" + b" ".join(tokens) + b"\n")
    codec_mutation("managed_wrong_delete_label", lambda c: c["edge_label_mapping"]["entries"].append([1, "int", 1]),
                   "wrong-label delete", lambda m: (m["file_sha256"].update(stream_update=sha(stream)),
                                                    m["file_bytes"].update(stream_update=stream.stat().st_size)))
    stream.write_bytes(stream_bytes)

    manifest.rename(manifest.with_suffix(".backup"))
    check("incomplete", managed, 2, "INPUT_SCHEMA_ERROR", "Incomplete managed bundle")
    manifest.with_suffix(".backup").rename(manifest)
    lossless = directory / "archival.json"
    save(lossless, {"metadata_version": "rf40-meta-v2"})
    check("lossless_deferred", ["--manifest", str(lossless)], 2, "INPUT_SCHEMA_ERROR", "deferred")
    write_rows(directory / "negatives.csv", rows)
    return rows


def run_registered(binary, directory):
    directory.mkdir()
    rows = []
    workload = base_workload()
    paths = raw_args(directory, workload)
    registration = directory / "registered"
    rc, _, _ = run_attempt(directory, "register", [
        sys.executable, "-B", ROOT / "scripts/convert_graph_format.py", "register-dataset",
        "--data-graph", paths[1], "--query-graph", paths[3], "--stream", paths[5],
        "--k", "0", "--output-dir", registration, "--dataset-id", "raw_sparse",
    ])
    if rc:
        raise ValueError("Registration failed")
    manifest = registration / "manifest.json"
    args = ["--manifest", str(manifest)]
    actual, row = execute(directory, "registered_sparse", binary, args)
    raw, raw_row = execute(directory, "raw_sparse", binary, paths)
    raw_row["status"] = "PASS" if raw_row["exit"] == 0 else "FAIL"
    row["status"] = "PASS" if row["exit"] == 0 and actual.get("steps") == raw.get("steps") else "FAIL"
    rows.extend((row, raw_row))

    managed = load(manifest)
    codec_path = registration / "codec.json"
    codec_original = codec_path.read_bytes()
    manifest_original = manifest.read_bytes()

    def check(name, mutator, detail):
        manifest.write_bytes(manifest_original)
        codec_path.write_bytes(codec_original)
        changed = copy.deepcopy(managed)
        mutator(changed)
        save(manifest, changed)
        result, row = execute(directory, name, binary, args)
        row.update(expected_category="INPUT_SCHEMA_ERROR", expected_exit=2, expected_detail=detail,
                   observed_detail=result.get("error_message"))
        row["status"] = "PASS" if (row["actual_category"] == "INPUT_SCHEMA_ERROR" and row["exit"] == 2
                                   and detail in result.get("error_message", "") and result.get("steps") == []) else "FAIL"
        rows.append(row)

    def permute_data(m):
        codec = load(codec_path)
        codec["data_vertex_mapping"] = {"kind": "explicit_list", "external_ids": [25, 11, 57]}
        save(codec_path, codec)
        m["codec_sha256"] = m["file_sha256"]["codec_json"] = sha(codec_path)

    check("permuted_registered_data", permute_data, "identity")
    check("permuted_registered_query", lambda m: m.update(
        query_vertex_mapping={"kind": "explicit_list", "external_ids": [20, 10]}), "identity")
    check("registered_missing_count", lambda m: m["counts"].pop("stream_updates"), "count")
    check("registered_false_count", lambda m: m["counts"].update(stream_updates=0), "disagrees")
    check("registered_false_profile", lambda m: m.update(
        native_profile={"native_profile_compatible": True, "violations": []}), "native_profile")

    partial = directory / "registered_partial"
    rc, _, _ = run_attempt(directory, "register_partial", [
        sys.executable, "-B", ROOT / "scripts/convert_graph_format.py", "register-dataset",
        "--data-graph", paths[1], "--stream", paths[5], "--output-dir", partial, "--dataset-id", "partial",
    ])
    if rc:
        raise ValueError("Partial registration failed")
    partial_args = ["--manifest", str(partial / "manifest.json")]
    result, row = execute(directory, "registration_requires_query", binary, partial_args)
    row["status"] = "PASS" if row["exit"] == 2 and result.get("steps") == [] else "FAIL"
    rows.append(row)
    result, row = execute(directory, "registration_explicit_query", binary, [*partial_args, "-q", paths[3], "-k", "0"])
    row["status"] = "PASS" if row["exit"] == 0 and result.get("steps") == raw.get("steps") else "FAIL"
    rows.append(row)
    write_rows(directory / "registered.csv", rows)
    return rows


def run_raw_transactions(base, binary, directory):
    directory.mkdir()
    workload = base_workload()
    workload["continue_on_error"] = True
    workload["updates"] = [
        apx_update("+", 25, 11, 0), apx_update("-", 57, 11, 0),
        apx_update("-", 25, 11, 7), apx_update("+", 999, 11, 0),
        apx_update("+", 57, 11, 8), apx_update("-", 11, 57, 8),
        apx_update("+", 57, 11, 8),
    ]
    inp = directory / "input.json"
    save(inp, workload)
    args = raw_args(directory, workload)
    rows = []
    for engine in ("m1", "m2"):
        for recover in (False, True):
            workload["continue_on_error"] = recover
            inp = directory / f"input_{recover}.json"
            save(inp, workload)
            baseline, row = execute(directory, f"{engine}_{recover}_base", base,
                                    ["--workload", str(inp)], engine=engine)
            rows.append(row)
            graph, row = execute(directory, f"{engine}_{recover}_raw", binary,
                                 args + (["--continue-on-error"] if recover else []), engine=engine)
            rows.append(row)
            row["status"] = "PASS" if (
                row["exit"] == 6 and graph.get("error_category") == "PREVALIDATION_ERROR"
                and graph["steps"] == baseline.get("steps") and graph["execution"] == baseline.get("execution")
                and graph["work_budget"] == baseline.get("work_budget")
            ) else "FAIL"
    fault_workload = base_workload()
    fault_workload["continue_on_error"] = True
    fault_workload["updates"] = [apx_update("+", 57, 25, 0), apx_update("+", 57, 25, 0)]
    fault_workload["updates"][0]["fault"] = "AFTER_MUTATION"
    fault_input = directory / "fault.json"
    save(fault_input, fault_workload)
    fault_args = raw_args(directory, fault_workload)
    for engine in ("m1", "m2"):
        baseline, row = execute(directory, f"{engine}_fault_base", base,
                                ["--workload", str(fault_input)], engine=engine)
        rows.append(row)
        graph, row = execute(directory, f"{engine}_fault_graph", binary, [
            *fault_args, "--test-raw-update-fault", "0:AFTER_MUTATION", "--continue-on-error",
        ], engine=engine)
        rows.append(row)
        row["status"] = "PASS" if (
            row["exit"] == 6 and graph.get("error_category") == "FAULT_INJECTED"
            and baseline.get("steps") == graph.get("steps")
            and [step["commit_status"] for step in graph["steps"]] == ["NOT_COMMITTED", "COMMITTED"]
            and not graph["steps"][0]["entered_tuples"]
        ) else "FAIL"
    write_rows(directory / "transactions.csv", rows)
    return rows


def run_concurrent_reporting(binary, directory):
    directory.mkdir()
    workload = base_workload()
    manifest = convert(directory, workload)
    output = directory / "shared.json"
    manifest_doc = load(manifest)
    sources = [manifest, *(manifest.parent / manifest_doc[k] for k in
               ("codec_path", "data_graph_path", "query_graph_path", "stream_path"))]
    prior = {path: sha(path) for path in sources}

    def attempt(i):
        return execute(directory, f"concurrent_report_{i}", binary, ["--manifest", str(manifest)], output=output)[1]

    with ThreadPoolExecutor(max_workers=2) as workers:
        rows = list(workers.map(attempt, (1, 2)))
    result = load(output)
    valid = (sorted(row["exit"] for row in rows) == [0, 7] and result["status"] == "SUCCESS"
             and len(result["steps"]) == 2 and all(sha(path) == digest for path, digest in prior.items()))
    for row in rows:
        row["status"] = "PASS" if valid else "FAIL"
    write_rows(directory / "concurrent.csv", rows)
    return rows


def run_ordering(base, binary, directory):
    directory.mkdir()
    rows = []
    workload = base_workload()
    workload["query"] = as_graph(enumerate([0] * 4), [(0, 1, 0), (0, 2, 0), (1, 2, 0), (1, 3, 0), (2, 3, 0)])
    workload["k"] = 1
    workload["initial_graph"] = as_graph(enumerate([0] * 8), [
        (0, 1, 0), (0, 3, 0), (0, 4, 0), (0, 5, 0), (1, 2, 0), (1, 4, 0),
        (1, 6, 0), (1, 7, 0), (2, 3, 0), (2, 4, 0), (3, 4, 0), (5, 6, 0),
    ])
    workload["updates"] = [apx_update("+", 2, 0, 0), apx_update("-", 0, 2, 0)]
    inp = directory / "input.json"
    save(inp, workload)
    raw = raw_args(directory, workload)
    shuffled = directory / "shuffled"
    shuffled.mkdir()
    workload["initial_graph"]["vertices"].reverse()
    raw_shuffled = raw_args(shuffled, workload)

    modes = (
        ("legacy", base, ["--workload", str(inp)]),
        ("equivalent", binary, raw),
        ("shuffled", binary, raw_shuffled),
        ("canonical", binary, [*raw_shuffled, "--ordering-policy", "canonical"]),
    )

    def snapshot(result, *, counters):
        keys = ("entered_tuples", "exited_tuples", "graph_state", "status", "commit_status", "error_category")
        if counters:
            keys = (*keys, "step_counters")
        return [
            tuple(sorted(step.get(key, ())) if key.endswith("_tuples") and not counters else step.get(key)
                  for key in keys)
            for step in result.get("steps", ())
        ]

    divergence = False
    for cap in (2, 8, 16, 32, 64, 128, 256, 500000):
        reference = None
        for name, exe, args in modes:
            result, row = execute(directory, f"{name}_{cap}", exe, [*args, "--max-work", str(cap)])
            if reference is None:
                reference = result
                ref_exit = row["exit"]
            semantic_match = snapshot(result, counters=False) == snapshot(reference, counters=False)
            work_match = snapshot(result, counters=True) == snapshot(reference, counters=True)
            same_order = name != "shuffled"
            if not same_order and not work_match:
                divergence = True
            expected = row["exit"] == ref_exit and work_match if same_order else (semantic_match if cap == 500000 else row["exit"] in (0, 4))
            row.update(work_cap=cap, order=name, semantic_match=semantic_match, exact_work_match=work_match)
            row["status"] = "PASS" if expected else "FAIL"
            rows.append(row)
    rows.append({"case": "order_sensitive_witness", "status": "PASS" if divergence else "FAIL",
                 "exact_work_match": not divergence})
    write_rows(directory / "ordering.csv", rows)
    return rows


def run_measurements(base, binary, directory):
    directory.mkdir()
    rows = []
    for count in (8, 10_000, 100_000):
        case = directory / str(count)
        case.mkdir()
        workload = base_workload()
        # Keep the same active connected component and ordered output across sizes.
        workload["initial_graph"] = as_graph(enumerate(itertools.repeat(0, count)),
                                              [(i, i+1, 7) for i in range(3, count - 1)] + [(0, 1, 0)])
        workload["updates"] = [apx_update("+", 2, 1, 0), apx_update("-", 1, 2, 0)]
        path = case / "input.json"
        save(path, workload)
        raw = raw_args(case, workload)
        measurements = (
            ("base_json", base, ["--workload", str(path)], path.stat().st_size),
            ("new_json", binary, ["--workload", str(path)], path.stat().st_size),
            ("raw_graph", binary, raw, sum((case / f).stat().st_size for f in
                                           ("data.graph", "query.graph", "stream.update"))),
        )
        for rep in range(3):
            # Rotate first-run position across repeats.
            comparable = None
            for mode, exe, args, input_bytes in measurements[rep:] + measurements[:rep]:
                name = f"{mode}_{rep}"
                result, row = execute(case, name, exe, [*args, "--execution-purpose", "performance",
                                                       "--wall-timeout-seconds", "60"])
                row.update(vertices=count, repetition=rep + 1, mode=mode, input_bytes=input_bytes)
                row.update(result.get("macro_timing", {}))
                result_path = case / f"{name}.json"
                row["output_bytes"] = result_path.stat().st_size if result_path.exists() else 0
                identity = {key: result.get(key) for key in ("steps", "execution", "work_budget")}
                if comparable is None:
                    comparable = identity
                row["status"] = "PASS" if row["exit"] == 0 and normalize_timing(comparable) == normalize_timing(identity) else "FAIL"
                rows.append(row)
    write_rows(directory / "measurements.csv", rows)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--measure", action="store_true")
    options = parser.parse_args()
    root = options.evidence.resolve()
    root.mkdir(parents=True, exist_ok=False)
    rows = run_negatives(options.current.resolve(), root / "negatives")
    rows += run_registered(options.current.resolve(), root / "registered")
    rows += run_raw_transactions(options.base.resolve(), options.current.resolve(), root / "transactions")
    rows += run_ordering(options.base.resolve(), options.current.resolve(), root / "ordering")
    rows += run_concurrent_reporting(options.current.resolve(), root / "concurrent")
    if options.measure:
        rows += run_measurements(options.base.resolve(), options.current.resolve(), root / "measurements")
    failures = [row["case"] for row in rows if row.get("status") == "FAIL"]
    print(f"attempts={len(rows)} failures={failures}", flush=True)
    return int(bool(failures))


if __name__ == "__main__":
    sys.exit(main())
