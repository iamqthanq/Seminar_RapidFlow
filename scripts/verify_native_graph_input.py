#!/usr/bin/env python3
"""Compare frozen JSON, candidate JSON, managed Graph and the independent M0 oracle."""

import argparse
import csv
import hashlib
import itertools
import json
from pathlib import Path
import re
import shlex
import subprocess
import sys
import time

from dstar_oracle import DStarDynamicOracle, DStarError, DStarGraph, DStarUpdate
from run_rapidflow_apx_engines import (
    CORPUS_840_SEED1_PATH,
    CORPUS_840_SEED1_SHA256,
    CORPUS_840_SEED7_PATH,
    CORPUS_840_SEED7_SHA256,
    REQUIRED_HAND_CASES_PATH,
    compute_canonical_workload_sha256,
    generate_stream_workload,
    build_hand_workloads,
    validate_graph_state,
    validate_required_hand_cases,
)

ROOT = Path(__file__).resolve().parents[1]


def sha(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def as_graph(vertices, edges):
    return {
        "vertices": [{"id": i, "label": label} for i, label in vertices],
        "edges": [{"u": u, "v": v, "label": label} for u, v, label in edges],
    }


def apx_update(op, u, v, label):
    return {"op": "+" if op in ("+", "INS", "INSERT") else "-", "u": u, "v": v, "label": label}


def from_corpus(row):
    u, v = row["update"]["edge"]
    return {
        "case_id": f"corpus_s{row['seed']}_c{row['case']}",
        "k": int(re.search(r"\bk=(\d+)", row["config"])[1]),
        "query": as_graph(enumerate(row["query_vlabels"]), (
            (u, v, label) for (u, v), label in zip(row["query_edges"], row["query_elabels"], strict=True)
        )),
        "initial_graph": as_graph(enumerate(row["data_vlabels"]), row["G_before"]),
        "updates": [apx_update(row["update"]["kind"], u, v, row["update"]["label"])],
    }


def from_pilot(row):
    def graph(key):
        source = row[key]
        return as_graph(((int(i), label) for i, label in source["vertices"].items()), source["edges"])

    return {
        "case_id": row["workload_id"],
        "k": row["k"],
        "query": graph("query"),
        "initial_graph": graph("initial_graph"),
        "updates": [apx_update(u["operation"], *u["edge"], u["label"]) for u in row["stream"]],
    }


def historical_cases():
    hands = build_hand_workloads()
    ok, message = validate_required_hand_cases(hands, REQUIRED_HAND_CASES_PATH)
    if not ok:
        raise ValueError(message)
    for w in hands:
        yield "hand", w, None
    for path, digest in ((CORPUS_840_SEED1_PATH, CORPUS_840_SEED1_SHA256),
                         (CORPUS_840_SEED7_PATH, CORPUS_840_SEED7_SHA256)):
        if sha(path) != digest:
            raise ValueError(f"Corpus digest disagrees with registry for {path}")
        for line in path.read_text().splitlines():
            yield "corpus", from_corpus(json.loads(line)), None
    lock = load(ROOT / "configs/rapidflow_apx_stream_56_lock.json")
    for row in lock["streams"]:
        w = generate_stream_workload(row["seed"], row["q_type"], row["k"], row["lambda"], row["label_mode"])
        if compute_canonical_workload_sha256(w) != row["canonical_input_sha256"]:
            raise ValueError(f"Stream digest disagrees with lock for {w['case_id']}")
        yield "stream", w, None
    for row in load(ROOT / "configs/dstar03_pilot_manifest.json")["workloads"]:
        path = ROOT / row["relative_path"]
        source = load(path)
        expected = source.pop("sha256_workload")
        data = json.dumps(source, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()
        if hashlib.sha256(data).hexdigest() != expected or expected != row["sha256_workload"]:
            raise ValueError(f"Pilot fingerprint disagrees with manifest for {path}")
        source["sha256_workload"] = expected
        yield "pilot", from_pilot(source), path


def supplemental_cases():
    for k in (0, 1, 2):
        edges = [(u, v, "0") for u, v in itertools.product(range(3), range(3, 6))]
        ids = [-5, 70, 12, 900, -17, 30]
        labels = [0, "0", "mạch 🧪", 0, "0", "mạch 🧪"]
        w = {
            "case_id": f"k33_typed_k{k}",
            "k": k,
            "query": as_graph(enumerate(labels), edges),
            "initial_graph": as_graph(zip(ids, labels, strict=True), (
                (ids[u], ids[v], label) for u, v, label in edges[k + 1:]
            )),
            "updates": [
                apx_update("+", ids[3], ids[0], "0"),
                apx_update("+", ids[1], ids[2], "stream-only"),
                apx_update("-", ids[0], ids[3], "0"),
            ],
        }
        yield "supplement", w, None
    yield "supplement", {
        "case_id": "query_only_typed_extension",
        "k": 0,
        "query": as_graph([(20, "query-only"), (-1, 0)], [(20, -1, "query-only")]),
        "initial_graph": as_graph([(70, 0), (-5, 0)], []),
        "updates": [apx_update("+", 70, -5, 0), apx_update("-", -5, 70, 0)],
    }, None


def normalize_timing(value):
    if isinstance(value, list):
        return [normalize_timing(x) for x in value]
    if isinstance(value, dict):
        return {k: normalize_timing(v) for k, v in value.items() if not k.endswith("_ns") and k not in ("child_vm_hwm_kib", "child_vm_hwm_bytes")}
    return value


def m0_steps(workload):
    q = DStarGraph.from_dict(workload["query"])
    g = DStarGraph.from_dict(workload["initial_graph"])
    oracle = DStarDynamicOracle(q, g, workload["k"])
    steps = []
    initial_matches = set(oracle.current_matches)
    for update in workload["updates"]:
        up = apx_update(update["op"], update["u"], update["v"], update["label"])
        operation = "INSERT" if up["op"] == "+" else "DELETE"
        delta = oracle.apply_update(DStarUpdate(operation, up["u"], up["v"], up["label"]))
        steps.append((up, delta, oracle.G.clone(), set(oracle.current_matches)))
    return sorted(q.vertices), initial_matches, steps


def verify_m0(result, truth, case_id, engine):
    order, initial_matches, expected = truth
    active = set(initial_matches)
    if result["query_canonical_order"] != order or len(result["steps"]) != len(expected):
        raise ValueError("query coordinates or step count mismatch")
    for i, (actual, (update, delta, graph, expected_active)) in enumerate(zip(result["steps"], expected, strict=True)):
        if any(actual.get(key) != val or type(actual.get(key)) is not type(val) for key, val in update.items()):
            raise ValueError(f"update identity mismatch at {i}")
        if actual["status"] != "SUCCESS" or actual["commit_status"] != "COMMITTED":
            raise ValueError(f"update commit/status mismatch at {i}")
        for event in ("entered", "exited"):
            tuples = actual[f"{event}_tuples"]
            if sorted(tuples) != sorted(map(list, getattr(delta, event))):
                raise ValueError(f"{event} ordered tuple mismatch at {i}")
        active.difference_update(map(tuple, actual["exited_tuples"]))
        active.update(map(tuple, actual["entered_tuples"]))
        if active != expected_active:
            raise ValueError(f"active-set reconstruction mismatch at {i}")
        ok, message = validate_graph_state(actual["graph_state"], graph, case_id, engine, i)
        if not ok:
            raise ValueError(message)


def raw_args(directory, workload):
    for key, filename in (("initial_graph", "data.graph"), ("query", "query.graph")):
        graph = workload[key]
        lines = [f"v {v['id']} {v['label']}\n" for v in graph["vertices"]]
        lines.extend(f"e {e['u']} {e['v']} {e['label']}\n" for e in graph["edges"])
        (directory / filename).write_text("".join(lines))
    (directory / "stream.update").write_text("".join(
        f"{'e' if u['op'] == '+' else '-e'} {u['u']} {u['v']} {u['label']}\n" for u in workload["updates"]
    ))
    return ["-d", str(directory / "data.graph"), "-q", str(directory / "query.graph"),
            "-u", str(directory / "stream.update"), "-k", str(workload["k"])]


def run_attempt(directory, name, args):
    log = directory / f"{name}.log"
    clock = directory / f"{name}.time"
    cmd = ["/usr/bin/time", "-f", "%e %M", "-o", str(clock), *map(str, args)]
    (directory / f"{name}.sh").write_text(shlex.join(cmd) + "\n")
    start = time.monotonic()
    with log.open("w") as out:
        p = subprocess.run(cmd, cwd=ROOT, stdout=out, stderr=subprocess.STDOUT, check=False)
    return p.returncode, time.monotonic() - start, clock.read_text().splitlines()[-1].split()[-1]


def verify_case(base, current, directory, workload, converter_source, truth, writer):
    case_id = workload["case_id"]
    input_path = directory / "input.json"
    save(input_path, workload)
    statuses = []
    if truth is not None:
        convert_cmd = [
            sys.executable, "-B", ROOT / "scripts/convert_graph_format.py", "json-to-graph",
            "--input", converter_source or input_path, "--output-dir", directory / "dataset",
            "--mode", "dataset", "--dataset-id", "case",
        ]
        rc, _, _ = run_attempt(directory, "convert", convert_cmd)
        manifests = list((directory / "dataset").glob("runs/*/manifest.json"))
        if rc != 0 or len(manifests) != 1:
            raise ValueError("RF40 conversion failed")
        manifest = manifests[0]
        graph_args = ["--manifest", str(manifest)]
        graph_hashes = load(manifest)["file_sha256"]
        graph_hashes["manifest"] = sha(manifest)
        order_equivalent = all(
            [v["id"] for v in workload[key]["vertices"]] == sorted(v["id"] for v in workload[key]["vertices"])
            for key in ("initial_graph", "query")
        )
        eligibility = "VALID_MANAGED"
    else:
        graph_args = raw_args(directory, workload)
        graph_hashes = {filename: sha(directory / filename) for filename in ("data.graph", "query.graph", "stream.update")}
        order_equivalent = True
        eligibility = "ENGINE_NEGATIVE_RAW"

    for engine in ("m1", "m2"):
        observed = {}
        attempts = []
        for name, binary, opts in (("base_json", base, ["--workload", str(input_path)]),
                                   ("new_json", current, ["--workload", str(input_path)]),
                                   ("graph", current, graph_args)):
            output_path = directory / f"{engine}_{name}.json"
            rc, elapsed, rss = run_attempt(directory, f"{engine}_{name}", [
                binary, "--engine", engine, *opts, "--output", output_path,
            ])
            observed[name] = (rc, load(output_path) if output_path.exists() else {})
            attempts.append({"mode": name, "exit": rc, "wall_s": elapsed, "rss_kib": rss,
                             "output_sha256": sha(output_path) if output_path.exists() else None})
        reason = ""
        try:
            old_exit, old_result = observed["base_json"]
            new_exit, new_result = observed["new_json"]
            graph_exit, graph_result = observed["graph"]
            expected_rc = workload.get("expected_exit_code", 0)
            if old_exit != expected_rc or new_exit != expected_rc or graph_exit != expected_rc:
                raise ValueError(f"exit mismatch, expected {expected_rc}")
            expected_category = workload.get("expected_error_category", "NONE")
            if any(result.get("error_category") != expected_category for _, result in observed.values()):
                raise ValueError(f"error category mismatch, expected {expected_category}")
            if normalize_timing(old_result) != normalize_timing(new_result):
                raise ValueError("frozen and current JSON differ")
            for key in ("error_category", "execution", "query_canonical_order", "work_budget"):
                if new_result.get(key) != graph_result.get(key):
                    raise ValueError(f"JSON/Graph mismatch in {key}")
            keys = ("status", "commit_status", "error_category", "op", "u", "v", "label", "graph_state")
            for js, native in zip(new_result["steps"], graph_result["steps"], strict=True):
                if any(js.get(key) != native.get(key) for key in keys):
                    raise ValueError(f"JSON/Graph step mismatch at {js['step_index']}")
                for event in ("entered_tuples", "exited_tuples"):
                    if sorted(js.get(event, ())) != sorted(native.get(event, ())):
                        raise ValueError(f"JSON/Graph {event} mismatch at {js['step_index']}")
                if order_equivalent and js.get("step_counters") != native.get("step_counters"):
                    raise ValueError(f"counters differ with equivalent input order at {js['step_index']}")
            if truth is not None:
                verify_m0(new_result, truth, case_id, engine)
                verify_m0(graph_result, truth, case_id, engine)
        except (KeyError, ValueError) as exc:
            reason = str(exc)
        statuses.append(not reason)
        writer.writerow({"case_id": case_id, "engine": engine, "eligibility": eligibility,
                         "steps": len(workload["updates"]), "order_equivalent": order_equivalent,
                         "m0_compared": truth is not None, "input_sha256": sha(input_path),
                         "graph_hashes": json.dumps(graph_hashes, sort_keys=True),
                         "attempts": json.dumps(attempts), "status": "FAIL" if reason else "PASS",
                         "reason": reason})
    return all(statuses)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--current", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    parser.add_argument("--cohort", action="append", choices=("hand", "corpus", "stream", "pilot", "supplement"))
    options = parser.parse_args()
    out = options.evidence.resolve()
    out.mkdir(parents=True, exist_ok=False)
    save(out / "run_identity.json", {
        "source_revision": subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "base_sha256": sha(options.base.resolve()),
        "candidate_sha256": sha(options.current.resolve()),
        "argv": sys.argv,
    })
    cases = [(group, w, src) for group, w, src in itertools.chain(historical_cases(), supplemental_cases())
             if options.cohort is None or group in options.cohort]
    save(out / "inventory.json", [
        {"cohort": group, "case_id": w["case_id"], "steps": len(w["updates"]),
         "expected_exit": w.get("expected_exit_code", 0),
         "input_mode": "raw engine negative" if w.get("expected_error") else "managed",
         "source": str(src) if src else None} for group, w, src in cases
    ])
    fields = ("case_id", "engine", "eligibility", "steps", "order_equivalent", "m0_compared",
              "input_sha256", "graph_hashes", "attempts", "status", "reason")
    failures = 0
    with (out / "differential.csv").open("w", newline="", encoding="utf-8") as report:
        writer = csv.DictWriter(report, fieldnames=fields)
        writer.writeheader()
        for group, workload, source in cases:
            case_id = workload["case_id"]
            directory = out / group / case_id
            directory.mkdir(parents=True)
            try:
                truth = None if workload.get("expected_error") else m0_steps(workload)
                ok = verify_case(options.base.resolve(), options.current.resolve(), directory, workload,
                                 source, truth, writer)
                failures += not ok
            except (DStarError, KeyError, OSError, ValueError) as exc:
                writer.writerow({"case_id": case_id, "status": "FAIL", "reason": str(exc)})
                failures += 1
            report.flush()
    print(f"cases={len(cases)} failures={failures}")
    return int(failures != 0)


if __name__ == "__main__":
    sys.exit(main())
