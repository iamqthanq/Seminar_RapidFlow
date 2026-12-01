"""Bounded RF52 correctness comparison with independent M0 and frozen native binaries."""
import argparse
import csv
from itertools import combinations, product
import json
from pathlib import Path
import subprocess
import sys

from verify_native_graph_input import (
    apx_update, as_graph, historical_cases, load, m0_steps, normalize_timing,
    raw_args, run_attempt, save, sha, verify_m0,
)

ROOT = Path(__file__).resolve().parents[1]
TOPOLOGIES = {
    "K2": (2, [(0, 1)], 1),
    "T3": (3, list(combinations(range(3), 2)), 2),
    "C4": (4, [(0, 1), (0, 3), (1, 2), (2, 3)], 2),
    "D4": (4, [(0, 1), (0, 2), (0, 3), (1, 2), (2, 3)], 2),
    "K4": (4, list(combinations(range(4), 2)), 3),
    "K33": (6, list(product(range(3), range(3, 6))), 3),
}
DIAMOND_BLOCKS = [
    {(0, 1), (0, 3), (2, 1), (2, 3)},
    {(0, 2), (2, 0)},
    {(1, 0), (1, 2), (3, 0), (3, 2)},
]


def fixture(name, k, reverse=False, diagonal=False):
    n, edges, _ = TOPOLOGIES[name]
    ids = [-7, 10, 42, 900, 1201, 2002][:n] if name == "K4" else list(range(n))
    lead = (0, 2) if diagonal else edges[0]
    missing = [lead, *(edge for edge in edges if edge != lead)][: k + 1]
    x, y = (ids[i] for i in lead)
    if reverse:
        x, y = y, x
    suffix = ("_diag" if diagonal else "") + ("_rev" if reverse else "")
    return {
        "case_id": f"{name}_k{k}{suffix}", "k": k,
        "query": as_graph(((i, 0) for i in range(n)), [(u, v, 0) for u, v in edges]),
        "initial_graph": as_graph(((i, 0) for i in ids),
                                  [(ids[u], ids[v], 0) for u, v in edges if (u, v) not in missing]),
        "updates": [apx_update("+", x, y, 0), apx_update("-", y, x, 0)],
    }


def extra_fixtures():
    def make(name, vertices, edges, q_edges, update, k=0, q_vertices=None):
        x, y, label = update
        return {
            "case_id": name, "k": k,
            "query": as_graph(q_vertices if q_vertices is not None else vertices, q_edges),
            "initial_graph": as_graph(vertices, edges),
            "updates": [apx_update("+", x, y, label), apx_update("-", y, x, label)],
        }

    yield make("typed_zero", [(0, 0), (1, "0")], [], [(0, 1, "0")], (0, 1, "0"))
    yield make("typed_empty_unicode", [(-5, ""), (10, "é"), (42, "é"), (99, " ")],
               [(-5, 10, -3), (10, 42, ""), (42, 99, " ")],
               [(-5, 10, -3), (10, 42, ""), (42, 99, " "), (99, -5, "東京")],
               (99, -5, "東京"))
    triangle = [(0, 1, 0), (0, 2, 0), (1, 2, 0)]
    vertices = [(i, 0) for i in range(3)]
    yield make("unchanged_boundary", vertices, triangle[1:], triangle, triangle[0], 1)
    yield make("wrong_edge_label", vertices, [(0, 2, "0"), (1, 2, 0)], triangle, triangle[0], 1)
    yield make("no_match", vertices, [], triangle, triangle[0])
    yield make("too_small", vertices[:2], [], triangle, triangle[0], q_vertices=vertices)
    yield make("irrelevant", vertices[:2], [], [triangle[0]], (0, 1, 1))
    yield make("empty_triple", [(0, 0), (1, 1)], [], [triangle[0]], triangle[0], q_vertices=vertices[:2])
    asymmetric = [(0, 1, 0), (0, 3, 1), (1, 2, 2), (2, 3, 3)]
    yield make("asymmetric", [(i, 0) for i in (3, 0, 2, 1)],
               list(reversed(asymmetric[1:])), asymmetric, (1, 0, 0))


def raw_eligible(workload):
    return all(type(row["label"]) is int
               for graph in ("query", "initial_graph")
               for key in ("vertices", "edges") for row in workload[graph][key]) and all(
        type(update["label"]) is int for update in workload["updates"])


def diamond_distribution(tuples, x, y):
    counts = [0, 0, 0]
    for mapping in tuples:
        anchor = (mapping.index(x), mapping.index(y))
        counts[next(i for i, members in enumerate(DIAMOND_BLOCKS) if anchor in members)] += 1
    return counts


def check_control_counters(workload, report, truth):
    case = workload["case_id"]
    for step, (update, delta, _, _) in zip(report["steps"], truth[2], strict=True):
        data = step["dm_b"]
        expected = len(delta.entered) + len(delta.exited)
        if data["member_visits"] != expected or data["expanded_mappings_staged"] != expected:
            raise ValueError("visit/staging count disagrees with M0")
        if case.startswith("K4_k0"):
            got = [data[key] for key in ("compatible_directed_anchors", "representative_launches",
                                         "representative_leaves", "member_visits", "expanded_mappings_staged")]
            if got != [12, 1, 2, 24, 24]:
                raise ValueError(f"K4 witness counters: {got}")
            counters = step["step_counters"]
            if [counters[key] for key in ("raw_emissions", "unique_emissions", "committed_emissions",
                                           "discarded_emissions")] != [24, 24, 24, 0]:
                raise ValueError("K4 sink counter mismatch")
        if case.startswith("D4_"):
            forward = update["u"] == 0
            if "_diag" in case:
                want = [0, 4, 0] if workload["k"] == 0 else [0, 4, 4] if forward else [4, 4, 0]
            else:
                want = ([4, 0, 0] if forward else [0, 0, 4]) if workload["k"] == 0 else [4, 0, 4]
            expected_distribution = diamond_distribution(list(delta.entered) + list(delta.exited), update["u"], update["v"])
            actual = diamond_distribution(step["entered_tuples"] + step["exited_tuples"], update["u"], update["v"])
            if actual != want or expected_distribution != want or data["representative_launches"] != 3:
                raise ValueError(f"Diamond {case}: M0={expected_distribution}, runtime={actual}, required={want}")
            if "_diag" in case and workload["k"] == 0 and data["representative_leaves"] != 2:
                raise ValueError("Diamond diagonal representative leaves")


def check_raw_uniqueness(report):
    for step in report["steps"]:
        for key in ("entered_tuples", "exited_tuples"):
            tuples = step.get(key, [])
            if len(tuples) != len(set(map(tuple, tuples))):
                raise ValueError(f"duplicate {key}")
        if step["status"] == "SUCCESS":
            sink = step["step_counters"]
            count = len(step["entered_tuples"]) + len(step["exited_tuples"])
            if [sink[name] for name in ("raw_emissions", "unique_emissions", "committed_emissions",
                                         "discarded_emissions")] != [count, count, count, 0]:
                raise ValueError("successful step sink accounting mismatch")


def execute(folder, binary, label, cli, digest):
    output = folder / f"{label}.json"
    args = ["timeout", "--kill-after=2", "20", binary, *cli, "--output", output]
    code, seconds, rss = run_attempt(folder, label, args)
    save(folder / f"{label}.attempt.json", {
        "id": f"{folder.name}/{label}", "command": list(map(str, args)), "wall_s": seconds,
        "peak_rss_kib": rss, "exit": code, "binary_sha256": digest,
        "output_sha256": sha(output) if output.exists() else None,
    })
    return code, load(output) if output.exists() else None


def verify_case(folder, workload, opt, digests, control=False):
    folder.mkdir(parents=True)
    path = folder / "workload.json"
    save(path, workload)
    truth = None if workload.get("expected_error") else m0_steps(workload)
    if truth is not None:
        save(folder / "m0.json", [
            {"entered": sorted(delta.entered), "exited": sorted(delta.exited)}
            for _, delta, _, _ in truth[2]
        ])
    inputs = {"json": ["--workload", str(path)]}
    if control and raw_eligible(workload):
        inputs["raw"] = raw_args(folder, workload)
    if opt.managed and truth is not None:
        dataset = folder / "dataset"
        rc, _, _ = run_attempt(folder, "convert", [
            sys.executable, "-B", ROOT / "scripts/convert_graph_format.py", "json-to-graph",
            "--input", path, "--output-dir", dataset, "--mode", "dataset", "--dataset-id", "rf52_case",
        ])
        manifests = list(dataset.glob("runs/*/manifest.json"))
        if rc or len(manifests) != 1:
            raise ValueError("managed fixture conversion failed")
        inputs["managed"] = ["--manifest", str(manifests[0])]
    elif truth is None:
        inputs["raw"] = raw_args(folder, workload)
    save(folder / "input_hashes.json", {str(p.relative_to(folder)): sha(p)
         for p in folder.rglob("*") if p.is_file() and p.name != "input_hashes.json"})
    expected_exit = workload.get("expected_exit_code", 0)
    expected_category = workload.get("expected_error_category", "NONE")
    for fmt, flags in inputs.items():
        reports = {}
        for mode, binary in (("v2", opt.baseline), ("legacy", opt.candidate), ("dm-b", opt.candidate)):
            cli = ["--engine", "m2", "--nlf-mode", "none", "--neighbor-mode", "legacy",
                   "--wall-timeout-seconds", "10", *flags]
            if mode == "dm-b":
                cli += ["--anchor-mode", mode]
            reports[mode] = execute(folder, binary, f"{fmt}_{mode}", cli, digests[binary])
        for mode, (rc, report) in reports.items():
            if rc in (4, 5, 124, 137):
                raise ValueError(f"{fmt}/{mode}: resource-censored/timeout exit {rc}")
            if rc != expected_exit or not report or report["error_category"] != expected_category:
                raise ValueError(f"{fmt}/{mode}: unexpected lifecycle: exit {rc}")
            check_raw_uniqueness(report)
            if truth is not None:
                verify_m0(report, truth, workload["case_id"], "m2")
            if mode == "dm-b":
                dm = report["dm_b"]
                mode_ok = dm["effective_mode"] in ("dm-b", "legacy")
                if expected_exit and not report["configuration_initialized"]:
                    mode_ok = dm["effective_mode"] is None and dm["metadata_status"] == "NOT_ATTEMPTED"
                if not mode_ok:
                    raise ValueError("incorrect effective mode")
                if control and report["dm_b"]["effective_mode"] == "dm-b":
                    check_control_counters(workload, report, truth)
        frozen = reports["v2"][1]
        if normalize_timing(frozen) != normalize_timing(reports["legacy"][1]):
            raise ValueError(f"{fmt}: feature-off report differs from frozen V2")
        candidate = reports["dm-b"][1]
        for field in ("status", "execution", "error_category", "query_canonical_order"):
            if frozen.get(field) != candidate.get(field):
                raise ValueError(f"{fmt}: enabled lifecycle differs in {field}")
        for old, new in zip(frozen["steps"], candidate["steps"], strict=True):
            for field in ("status", "error_category", "commit_status", "graph_state", "codec_state", "op", "u", "v", "label"):
                if old.get(field) != new.get(field):
                    raise ValueError(f"{fmt}: enabled steps differ in {field}")
            for field in ("entered_tuples", "exited_tuples"):
                if sorted(old.get(field, [])) != sorted(new.get(field, [])):
                    raise ValueError(f"{fmt}: enabled tuples differ in {field}")
    return "EXPECTED_REJECTION" if expected_exit else "PASS"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate", "baseline", "evidence"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--cohort", action="append", choices=["tiny", "hand", "corpus", "stream"], required=True)
    parser.add_argument("--managed", action="store_true")
    opt = parser.parse_args()
    opt.candidate, opt.baseline = opt.candidate.resolve(), opt.baseline.resolve()
    digests = {binary: sha(binary) for binary in (opt.candidate, opt.baseline)}
    opt.evidence.mkdir(parents=True)
    cases = []
    if "tiny" in opt.cohort:
        cases.extend(("tiny", fixture(name, k, rev, diag))
                     for name, (_, _, lam) in TOPOLOGIES.items() for k in range(lam)
                     for rev in (False, True) for diag in ((False, True) if name == "D4" else (False,)))
        cases.extend(("tiny", work) for work in extra_fixtures())
    if set(opt.cohort) - {"tiny"}:
        cases.extend((cohort, work) for cohort, work, _ in historical_cases() if cohort in opt.cohort)
    failures = 0
    with (opt.evidence / "results.csv").open("w", newline="") as file:
        csv_out = csv.writer(file)
        csv_out.writerow(("cohort", "case", "updates", "status", "reason"))
        for cohort, workload in cases:
            folder = opt.evidence / cohort / workload["case_id"]
            reason = ""
            try:
                status = verify_case(folder, workload, opt, digests, control=cohort == "tiny")
            except (KeyError, ValueError, OSError, subprocess.SubprocessError) as error:
                reason = str(error)
                failures += 1
                status = "RESOURCE_CENSORED_OR_TIMEOUT" if "resource-censored/timeout" in reason else "FAIL"
            csv_out.writerow((cohort, workload["case_id"], len(workload["updates"]), status, reason))
            file.flush()
    print(f"workloads={len(cases)} nonpassing={failures}")
    return int(failures != 0)


if __name__ == "__main__":
    raise SystemExit(main())
