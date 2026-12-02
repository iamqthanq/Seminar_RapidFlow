"""Bounded RF52 correctness comparison with independent M0 and frozen native binaries."""
import argparse
import csv
from itertools import combinations, permutations, product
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



# Counts derived from the labeled query automorphisms and checked against
# both the native counters and the independent before/after M0 events.
REVIEW_COUNTS = {
    "TYPED_MIX": (4, 1, 1, 4, 4),
    "TYPED_UNICODE": (2, 1, 1, 2, 2),
    "UNICODE_EXACT": (2, 1, 1, 2, 2),
    "SPARSE_RAW": (12, 1, 2, 24, 24),
}


def review_fixtures():
    cycle = [(0, 1), (1, 2), (2, 3), (0, 3)]
    mixed = [(*edge, 0) for edge in cycle] + [(0, 2, "0"), (1, 3, "0")]
    sparse = [(*edge, 0) for edge in combinations(range(4), 2)]
    forms = [
        ("TYPED_MIX", (0, 1, 2, 3), (0, "0", 0, "0"), mixed),
        ("SPARSE_RAW", (-9, 8, 81, 1000), (0, 0, 0, 0), sparse),
    ]
    for name, near, far in (("TYPED_UNICODE", "東京", "京都"),
                            ("UNICODE_EXACT", "Å", "A\u030A")):
        forms.append((name, (-9, 8, 81, 1000), (near, near, far, far),
                      [(u, v, near if index % 2 == 0 else far)
                       for index, (u, v) in enumerate(cycle)]))
    data_ids = (-7, 10, 42, 900)
    for name, query_ids, labels, edges in forms:
        for reverse in (False, True):
            u, v = (10, -7) if reverse else (-7, 10)
            yield {
                "case_id": name + ("_rev" if reverse else ""),
                "k": 0,
                "query": as_graph([(query_ids[i], labels[i]) for i in (2, 0, 3, 1)],
                                  [(query_ids[b], query_ids[a], l) for a, b, l in reversed(edges)]),
                "initial_graph": as_graph([(data_ids[i], labels[i]) for i in (3, 1, 0, 2)],
                                          [(data_ids[b], data_ids[a], l) for a, b, l in reversed(edges[1:])]),
                "updates": [apx_update("+", u, v, edges[0][2]), apx_update("-", v, u, edges[0][2])],
            }


def invalid_delete_fixtures():
    for kind in ("absent", "wrong_label"):
        for reverse in (False, True):
            work = fixture("K4", 0)
            work["case_id"] = f"INVALID_DELETE_{kind}_{'rev' if reverse else 'fwd'}"
            work["initial_graph"]["vertices"] += [{"id": 1201, "label": 2}, {"id": 2002, "label": 2}]
            if kind == "absent":
                before = apx_update("+", 1201, 2002, 1)
                deleted = (-7, 10, 0)
                recovery = work["updates"][0]
            else:
                # Make the wrong label known without changing any K4 match.
                work["initial_graph"]["edges"].append({"u": 1201, "v": 2002, "label": 1})
                before, recovery = work["updates"]
                deleted = (-7, 42, 1)
            u, v, label = deleted
            if reverse:
                u, v = v, u
            work["updates"] = [before, apx_update("-", u, v, label), recovery]
            yield kind, work


def verify_invalid_delete(folder, kind, work, opt, digests):
    folder.mkdir(parents=True)
    save(folder / "workload.json", work)
    flags = raw_args(folder, work)
    save(folder / "input_hashes.json", {
        file.name: sha(file) for file in sorted(folder.iterdir()) if file.is_file()
    })
    # M0 executes only the verified legal substream. The rejected step is
    # checked separately in full, so projection cannot hide a lifecycle error.
    legal = dict(work, updates=[work["updates"][0], work["updates"][2]])
    truth = m0_steps(legal)
    save(folder / "m0_legal_steps.json", [
        {"entered": sorted(delta.entered), "exited": sorted(delta.exited)}
        for _, delta, _, _ in truth[2]
    ])
    reports = {}
    for mode, binary in (("v2", opt.baseline), ("legacy", opt.candidate), ("dm-b", opt.candidate)):
        args = ["--engine", "m2", "--continue-on-error", "--wall-timeout-seconds", "10", *flags]
        if mode == "dm-b":
            args += ["--anchor-mode", mode]
        reports[mode] = execute(folder, binary, mode, args, digests[binary])
    expected_execution = {
        "total_steps": 3, "attempted_steps": 3, "completed_steps": 2, "committed_steps": 2,
        "delivered_steps": 3, "failed_steps": 1, "unattempted_steps": 0,
    }
    for mode, (code, report) in reports.items():
        first, bad, last = report["steps"]
        message = ("Edge does not exist in graph" if kind == "absent" else "Edge label mismatch")
        if (code, report["status"], report["error_category"], report["execution"]) != (
                6, "FAIL", "PREVALIDATION_ERROR", expected_execution):
            raise ValueError(f"{mode}: invalid DELETE execution")
        if (bad["status"], bad["error_category"], bad["commit_status"]) != (
                "PREVALIDATION_FAILED", "PREVALIDATION_ERROR", "NOT_COMMITTED") or message not in bad["error"]:
            raise ValueError(f"{mode}: wrong DELETE rejection")
        if any(bad.get(key) != value for key, value in work["updates"][1].items()):
            raise ValueError(f"{mode}: rejected update identity")
        if any(bad[field] != first[field] for field in ("graph_state", "codec_state")):
            raise ValueError(f"{mode}: rejected DELETE changed graph or codec")
        if bad["entered_tuples"] or bad["exited_tuples"] or any(
                bad["step_counters"][field] != 0 for field in
                ("anchors_started", "work_units", "raw_emissions", "unique_emissions",
                 "committed_emissions", "discarded_emissions")):
            raise ValueError(f"{mode}: rejected DELETE performed search or emitted")
        if mode == "dm-b" and (report["dm_b"]["effective_mode"] != "dm-b" or any(bad["dm_b"].values())):
            raise ValueError("rejected DELETE executed DM-B or fell back")
        check_raw_uniqueness(report)
        verify_m0(dict(report, steps=[first, last]), truth, work["case_id"], "m2")
    frozen, legacy, dm = (reports[mode][1] for mode in ("v2", "legacy", "dm-b"))
    if normalize_timing(frozen) != normalize_timing(legacy):
        raise ValueError("invalid DELETE legacy report differs from V2")
    for expected, actual in zip(frozen["steps"], dm["steps"], strict=True):
        for key in ("status", "error_category", "commit_status", "graph_state", "codec_state", "op", "u", "v", "label"):
            if expected[key] != actual[key]:
                raise ValueError(f"invalid DELETE V2 mismatch: {key}")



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


def independent_directed_orbits(query):
    vertices = {v["id"]: (type(v["label"]), v["label"]) for v in query["vertices"]}
    edges = {frozenset((e["u"], e["v"])): (type(e["label"]), e["label"]) for e in query["edges"]}
    ids = sorted(vertices)
    automorphisms = []
    for values in permutations(ids):
        pi = dict(zip(ids, values, strict=True))
        if all(vertices[u] == vertices[pi[u]] for u in ids) and all(
            edges.get(frozenset((u, v))) == edges.get(frozenset((pi[u], pi[v])))
            for u, v in combinations(ids, 2)
        ):
            automorphisms.append(pi)
    remaining = {(u, v) for u, v in permutations(ids, 2) if frozenset((u, v)) in edges}
    orbits = []
    while remaining:
        u, v = min(remaining)
        members = {(pi[u], pi[v]) for pi in automorphisms}
        remaining -= members
        orbits.append((vertices[u], edges[frozenset((u, v))], vertices[v], members))
    return ids, orbits


def check_dispatch_counts(workload, report, truth):
    ids, orbits = independent_directed_orbits(workload["query"])
    data_labels = {v["id"]: (type(v["label"]), v["label"]) for v in workload["initial_graph"]["vertices"]}
    for step, (update, delta, _, _) in zip(report["steps"], truth[2], strict=True):
        x, y, label = update["u"], update["v"], update["label"]
        edge_label = (type(label), label)
        triple = (data_labels[x], edge_label, data_labels[y])
        relevant = any(orbit[1] == edge_label for orbit in orbits) and len(data_labels) >= len(ids)
        compatible = [members for *labels, members in orbits if relevant and tuple(labels) == triple]
        counts = {anchor: 0 for members in compatible for anchor in members}
        for mapping in list(delta.entered) + list(delta.exited):
            anchor = (ids[mapping.index(x)], ids[mapping.index(y)])
            counts[anchor] += 1
        leaves = 0
        for members in compatible:
            member_counts = {counts[member] for member in members}
            if len(member_counts) != 1:
                raise ValueError("independent oracle gives unequal event counts within an orbit")
            leaves += member_counts.pop()
        want = (len(counts), len(compatible), leaves, sum(counts.values()), sum(counts.values()))
        got = tuple(step["dm_b"][key] for key in ("compatible_directed_anchors", "representative_launches",
                                                  "representative_leaves", "member_visits",
                                                  "expanded_mappings_staged"))
        if got != want:
            raise ValueError(f"independent orbit dispatch counters differ: expected {want}, native {got}")
        if not compatible and step["step_counters"]["work_units"] != int(relevant):
            raise ValueError(f"unexpected work on empty dispatch, relevant={relevant}")


def check_control_counters(workload, report, truth):
    check_dispatch_counts(workload, report, truth)
    case = workload["case_id"]
    for step, (update, delta, _, _) in zip(report["steps"], truth[2], strict=True):
        data = step["dm_b"]
        expected = len(delta.entered) + len(delta.exited)
        if data["member_visits"] != expected or data["expanded_mappings_staged"] != expected:
            raise ValueError("visit/staging count disagrees with M0")
        review_counts = REVIEW_COUNTS.get(case.removesuffix("_rev"))
        if review_counts is not None:
            actual = tuple(data[key] for key in ("compatible_directed_anchors", "representative_launches",
                                                 "representative_leaves", "member_visits", "expanded_mappings_staged"))
            if actual != review_counts or expected != review_counts[-1]:
                raise ValueError(f"{case}: expected {review_counts}, native {actual}, M0 events {expected}")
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
                if workload["case_id"].removesuffix("_rev") in REVIEW_COUNTS:
                    mode_ok = dm["effective_mode"] == "dm-b" and dm["metadata_status"] == "COMPLETE"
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
    parser.add_argument("--cohort", action="append", choices=["tiny", "hand", "corpus", "stream", "review"], required=True)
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
    if "review" in opt.cohort:
        if not opt.managed:
            parser.error("the review cohort requires --managed to verify typed transport")
        cases.extend(("review", work) for work in review_fixtures())
        cases.extend((kind, work) for kind, work in invalid_delete_fixtures())
    if set(opt.cohort) & {"hand", "corpus", "stream"}:
        cases.extend((cohort, work) for cohort, work, _ in historical_cases() if cohort in opt.cohort)
    failures = 0
    with (opt.evidence / "results.csv").open("w", newline="") as file:
        csv_out = csv.writer(file)
        csv_out.writerow(("cohort", "case", "updates", "status", "reason"))
        for cohort, workload in cases:
            folder = opt.evidence / cohort / workload["case_id"]
            reason = ""
            try:
                if cohort in ("absent", "wrong_label"):
                    verify_invalid_delete(folder, cohort, workload, opt, digests)
                    status = "EXPECTED_REJECTION"
                else:
                    status = verify_case(folder, workload, opt, digests, control=cohort in ("tiny", "review"))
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
