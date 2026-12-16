#!/usr/bin/env python3
"""Counterfactual locality/read-reuse diagnostics on qualified native traces."""
import argparse
from collections import Counter, deque
from itertools import combinations
import json
from pathlib import Path

from check_rtt05_native_trace import trace_rows, verify
from e2_consolidation import ARMS, launch, load_plan, typed
from verify_native_graph_input import normalize_timing, save, sha

UNASSIGNED = (1 << 32) - 1
FOCUSED = ("diamond-approximate", "k33-adverse", "hub-rare-typed", "hub-single", "tombstone-churn",
           "dense-output", "typed-asymmetric-short")


def pair(u, v):
    return tuple(sorted((u, v)))


def adjacency(n, edges):
    out = [set() for _ in range(n)]
    for u, v in edges:
        out[u].add(v)
        out[v].add(u)
    return out


def bfs(adj, roots, limit):
    dist = dict.fromkeys(roots, 0)
    queue = deque(roots)
    scans = 0
    while queue:
        u = queue.popleft()
        if dist[u] >= limit:
            continue
        scans += len(adj[u])
        for v in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                queue.append(v)
    return dist, scans


def radii(n, edges, anchor, k):
    other = sorted(edges - {pair(*anchor)})
    result = [0] * n
    trials = scans = 0
    for size in range(k + 1):
        for deleted in combinations(other, size):
            distances, visits = bfs(adjacency(n, edges - set(deleted)), anchor, n)
            if len(distances) != n:
                raise ValueError("invalid k/anchor connectivity")
            trials += 1
            scans += visits
            result = [max(a, distances[v]) for v, a in enumerate(result)]
    return result, trials, scans


def snapshot_sequence(work):
    ids = {v["id"]: i for i, v in enumerate(work["initial_graph"]["vertices"])}
    base = {pair(ids[e["u"]], ids[e["v"]]): typed(e["label"]) for e in work["initial_graph"]["edges"]}
    overlay, tomb = {}, set()
    label_set = {typed(e["label"]) for e in work["query"]["edges"]}
    for upd in work["updates"]:
        a, b = ids[upd["u"]], ids[upd["v"]]
        edge = pair(a, b)
        lab = typed(upd["label"])
        ins = upd["op"] in ("+", "INSERT")
        if ins:
            assert edge not in overlay and (edge not in base or edge in tomb)
            overlay[edge] = lab
        if lab in label_set and len(ids) >= len(work["query"]["vertices"]):
            effective = {k: v for k, v in base.items() if k not in tomb} | overlay
            assert effective[edge] == lab
            dirty = {u for e in overlay.keys() | tomb for u in e}
            yield a, b, adjacency(len(ids), effective), dirty, adjacency(len(ids), overlay)
        if ins:
            tomb.discard(edge)
        else:
            effective_label = overlay.pop(edge) if edge in overlay else base[edge]
            assert effective_label == lab
            if edge in base:
                tomb.add(edge)


def screen(work, report, log, counters_only=False):
    if not counters_only:
        state = verify(work, trace_rows(log))
    source = log.read_text().splitlines()
    dense = {v["id"]: i for i, v in enumerate(work["query"]["vertices"])}
    qe = {pair(dense[e["u"]], dense[e["v"]]) for e in work["query"]["edges"]}
    snapshots = iter(snapshot_sequence(work))
    caches = {}
    counts = Counter()
    base = adjacency(len(work["initial_graph"]["vertices"]), {
        pair(*edge) for edge in _base_edges(work)})
    for line in source:
        if line.startswith("RF63 "):
            tag, *raw = line[5:].split()
            data = list(map(int, raw))
            if tag == "DEG":
                vertex, = data
                scans = len(base[vertex]) + len(overlay_adj[vertex])
                counts["degree_reads"] += 1
                counts["degree_physical_entries_model"] += scans
                scopes = [(update_reads, "update")]
                if not counters_only:
                    scopes.append((anchor_reads, "anchor"))
                for cache, key in scopes:
                    if vertex in cache:
                        counts[key + "_degree_repeats"] += 1
                        counts[key + "_degree_avoidable_entries"] += scans
                    cache.add(vertex)
                counts["max_unique_degree_vertices_per_update"] = max(
                    counts["max_unique_degree_vertices_per_update"], len(update_reads))
            elif tag == "NEIGH":
                vertex, neighbors, depth = data
                assert neighbors == len(adj[vertex])
                counts["neighbor_calls"] += 1
                counts["neighbor_entries"] += neighbors
                counts["materialized_nonempty_vectors"] += bool(neighbors)
                counts["neighbor_logical_payload_bytes"] += 4 * neighbors
                counts["max_neighbor_depth"] = max(counts["max_neighbor_depth"], depth)
                clean = vertex not in dirty
                counts["modeled_clean_calls"] += clean
                counts["modeled_clean_entries"] += neighbors if clean else 0
                counts["neighbor_base_entries_model"] += len(base[vertex])
                counts["neighbor_overlay_entries_model"] += len(overlay_adj[vertex])
            elif tag == "LABEL":
                edge, vertex, used = data
                counts["evaluations"] += 1
                counts["edge_compatible"] += edge
                counts["vertex_compatible"] += vertex
                counts["joint_compatible"] += edge and vertex
                counts["used_overlap"] += used
                counts["joint_unused"] += edge and vertex and not used
                counts["edge_first_reject"] += not edge
                counts["used_second_reject"] += edge and used
                counts["vertex_third_reject"] += edge and not used and not vertex
        if not line.startswith("RF60B "):
            continue
        row = line[6:]
        tag, *args = row.split()
        if tag == "U":
            a, b, adj, dirty, overlay_adj = next(snapshots)
            assert (a, b) == tuple(map(int, args))
            regions = {}
            update_reads = set()
        elif tag == "D":
            head, mapping, *_ = row.split("|")
            miss, assigned = map(int, head.split()[1:])
            if assigned == 2 and miss == 0:
                mapped = list(map(int, mapping.split()))
                anchor = tuple(i for i, value in enumerate(mapped) if value != UNASSIGNED)
                assert len(anchor) == 2 and {mapped[i] for i in anchor} == {a, b}
                if anchor not in caches:
                    d, trials, scans = radii(len(dense), qe, anchor, work["k"])
                    caches[anchor] = d
                    counts["query_missing_subsets"] += trials
                    counts["query_adjacency_scans"] += scans
                radius = caches[anchor]
                maximum = max(radius)
                if maximum not in regions:
                    dist, scans = bfs(adj, [a, b], maximum)
                    regions[maximum] = dist
                    counts["bfs_builds"] += 1
                    counts["bfs_visited"] += len(dist)
                    counts["bfs_neighbor_scans"] += scans
                anchor_reads = set()
                counts["anchor_launches"] += 1
        elif tag == "C":
            _, vertex, datum = map(int, args)
            hit = regions[max(radius)].get(datum, len(adj)) > radius[vertex]
            counts["admitted_candidates"] += 1
            counts["s2_candidate_rejects"] += hit
        elif tag == "L":
            counts["incident_lookups"] += 1
            counts["s2_avoided_incident_lookups"] += hit
        elif tag == "A":
            counts["accepted_extensions"] += 1
            counts["s2_rejects_legacy_accepted"] += hit
    assert next(snapshots, None) is None
    if not counters_only:
        assert counts["admitted_candidates"] == report["counters"]["candidate_extensions"]
        assert counts["anchor_launches"] == report["counters"]["anchors_started"]
        assert counts["accepted_extensions"] == state.get("accepted", 0)
        counts["derived_missing_descents"] = (report["counters"]["dfs_states"]
                                             - counts["anchor_launches"] - counts["accepted_extensions"])
    if "neighbor_calls" in counts:
        assert counts["evaluations"] == counts["neighbor_entries"] == report["counters"]["candidate_evaluations"]
    if report.get("frontier_order", {}).get("effective") == "order-c" and "degree_reads" in counts:
        f = report["frontier_order"]
        assert counts["degree_reads"] == f["degree_reads"]
        assert counts["degree_physical_entries_model"] == f["base_entries_scanned"] + f["overlay_entries_scanned"]
    return dict(counts)


def _base_edges(work):
    ids = {v["id"]: i for i, v in enumerate(work["initial_graph"]["vertices"])}
    return [(ids[e["u"]], ids[e["v"]]) for e in work["initial_graph"]["edges"]]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for flag in ("plan", "campaign", "original-trace", "preliminary", "observer", "output"):
        p.add_argument("--" + flag, type=Path, required=True)
    p.add_argument("--counters-only", action="store_true")
    a = p.parse_args()
    a.output.mkdir()
    preliminary = json.loads(a.preliminary.read_text())
    historical = []
    for expected in ([] if a.counters_only else preliminary["rows"]):
        case, arm = (expected[k] for k in ("case", "arm"))
        root = a.original_trace / case
        work = json.loads((root / "workload.json").read_text())
        report = json.loads((root / f"{arm}-release.json").read_text())
        measured = screen(work, report, root / f"{arm}-observed.log")
        for key in ("admitted_candidates", "s2_candidate_rejects", "accepted_extensions",
                    "s2_rejects_legacy_accepted", "bfs_builds", "bfs_neighbor_scans", "bfs_visited"):
            assert measured.get(key, 0) == expected.get(key, 0), (case, arm, key)
        historical.append(dict(case=case, arm=arm, **measured))
    save(a.output / "historical-s2.json", historical)

    plan = load_plan(a.plan)
    cases = {x["case"]: x for x in plan["cases"]}
    checks = {(r["case"], r["arm"]): r for r in map(json.loads,
              (a.campaign / "attempts.jsonl").read_text().splitlines()) if r["track"] == "check"}
    observer_hash = sha(a.observer)
    with (a.output / "observations.jsonl").open("w") as out:
        for name in (("hub-single", "hub-scale", "tombstone-churn") if a.counters_only else FOCUSED):
            item = cases[name]
            path = Path(item["path"])
            assert sha(path) == item["sha256"]
            for arm in ("C4", "C5", "C6"):
                folder = (a.output / f"{name}-{arm}").resolve()
                folder.mkdir()
                row, report = launch(dict(case=name, arm=arm, profile=False, track="check", round=0,
                                          input_sha256=item["sha256"], binary_sha256=observer_hash,
                                          resource="full+as768+timeout12"),
                                     item, a.observer, folder, dict(plan["limits"], file_bytes=32 * 1024**2))
                try:
                    reference = checks[name, arm]
                    assert reference["status"] == row["status"] == "PASS"
                    assert normalize_timing(report) == normalize_timing(json.loads(
                        Path(reference["report"]).read_text())), "observer report parity"
                    work = json.loads(path.read_text())
                    row["observed"] = screen(work, report, Path(row["log"]), a.counters_only)
                except Exception as error:
                    if row["status"] == "FAIL" and row["exit"] in (153, -25):
                        row.update(status="RESOURCE_LIMITED", reason="observer file-size guard")
                    elif row["status"] not in ("RESOURCE_LIMITED", "TIMEOUT"):
                        row.update(status="FAIL", reason=repr(error))
                out.write(json.dumps(row) + "\n")
                out.flush()


if __name__ == "__main__":
    main()
