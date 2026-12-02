#!/usr/bin/env python3
"""Bounded RTT-03A model of M2 NONE/LEGACY and independent D-R differential."""
import argparse
from dataclasses import dataclass
from collections import Counter
from itertools import permutations
import json
import math
from pathlib import Path
import random
import signal
import time

from dstar_oracle import DStarDynamicOracle, DStarGraph, DStarUpdate, InvalidThresholdError

MAX_QUERY = 6
MAX_DATA = 8
MAX_CASES = 250
MAX_INJECTIONS = 20_160
MAX_DFS = 100_000
WALL_SECONDS = 60
SEED = 56031

TOPOLOGIES = {
    "K2": (2, [(0, 1)], 1),
    "triangle": (3, [(0, 1), (0, 2), (1, 2)], 2),
    "C4": (4, [(0, 1), (0, 3), (1, 2), (2, 3)], 2),
    "diamond": (4, [(0, 1), (0, 2), (0, 3), (1, 2), (2, 3)], 2),
    "K4": (4, [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3), (2, 3)], 3),
    "K33": (6, [(a, b) for a in range(3) for b in range(3, 6)], 3),
    "asymmetric": (5, [(0, 1), (0, 2), (1, 2), (2, 3), (3, 4)], 1),
}
MODES = [(prefix + str(i), dm, meta, static) for prefix, dm in (("C0", False), ("C1", True))
         for i, (meta, static) in enumerate(((False, False), (True, False), (False, True), (True, True)))]
UNKNOWN, PRESENT, MISSING = range(3)


class Cap(Exception):
    pass


class Invariant(Exception):
    pass


def edge(u, v):
    return (min(u, v), max(u, v))


def graph(labels, edges):
    g = DStarGraph()
    for u, label in labels:
        g.add_vertex(u, label)
    for u, v, label in edges:
        g.add_edge(u, v, label)
    return g


def fixtures():
    rng = random.Random(SEED)
    ids = (-23, 0, 8, 19, 77, 101, 203, 800)
    for name, (n, pairs, lam) in TOPOLOGIES.items():
        for k in range(lam):
            for anchor in ([pairs[0], (0, 2)] if name == "diamond" else [pairs[0]]):
                for reverse in (False, True):
                    for sample in range(5):
                        qids = [20 * i - 30 for i in range(n)]
                        if sample == 4:
                            qids.reverse()
                        vl = ["0" if i % 3 == 0 else 0 for i in range(n)] if sample == 4 else [0] * n
                        q = graph(zip(qids, vl), [(qids[a], qids[b], (1 if i % 3 == 1 else "1")
                                                    if sample == 4 else 1) for i, (a, b) in enumerate(pairs)])
                        labels = [(i, vl[j] if j < n else 0)
                                  for j, i in enumerate(ids[:n + (0 if sample == 0 else 2)])]
                        q_edges = [(ids[a], ids[b], (1 if i % 3 == 1 else "1") if sample == 4 else 1)
                                   for i, (a, b) in enumerate(pairs)]
                        u, v = (ids[j] for j in anchor)
                        update_label = next(l for a, b, l in q_edges if edge(a, b) == edge(u, v))
                        near = [e for e in q_edges if edge(*e[:2]) != edge(u, v)]
                        if sample == 0:
                            # k deficits besides the updated edge, to hit the strict boundary.
                            initial = near[k:]
                        elif sample == 1:
                            initial = near
                        elif sample == 2:
                            initial = [(a, b, 1 if rng.random() < .86 else "1")
                                       for i, (a, _) in enumerate(labels) for b, _ in labels[i+1:]
                                       if edge(a, b) != edge(u, v) and rng.random() < .49]
                        elif sample == 3:
                            initial = [(a, b, 1) for i, (a, _) in enumerate(labels) for b, _ in labels[i+1:]
                                       if edge(a, b) != edge(u, v) and (a == ids[0] or rng.random() < .38)]
                        else:
                            initial = near[:]
                            if initial:
                                a, b, l = initial[-1]
                                initial[-1] = (a, b, "1" if l == 1 else 1)
                        g = graph(reversed(labels) if sample == 4 else labels, initial)
                        if reverse:
                            u, v = v, u
                        yield (f"{name}-k{k}-{anchor[0]}{anchor[1]}-r{int(reverse)}-s{sample}", q, g, k,
                               [DStarUpdate("INSERT", u, v, update_label),
                                DStarUpdate("DELETE", v, u, update_label)])
    # Distinct labels make every automorphism the identity, even if Q has symmetry.
    asymmetric = graph([(0, 2), (1, 3), (2, 4), (3, 0), (4, "0")],
                       [(0, 1, 1), (0, 2, 1), (1, 2, 1), (2, 3, 1), (3, 4, 1)])
    yield ("asymmetric-singletons", asymmetric,
           graph(asymmetric.vertices.items(), [(a, b, l) for (a, b), l in asymmetric.edges.items()
                                               if (a, b) != (0, 1)]), 0,
           [DStarUpdate("INSERT", 0, 1, 1), DStarUpdate("DELETE", 1, 0, 1)])
    q = graph([(0, 0), (1, 0)], [(0, 1, 1)])
    yield ("irrelevant", q, graph([(2, 0), (3, 0)], []), 0,
           [DStarUpdate("INSERT", 2, 3, "1"), DStarUpdate("DELETE", 3, 2, "1")])
    yield ("incompatible", q, graph([(2, 0), (3, "0")], []), 0,
           [DStarUpdate("INSERT", 2, 3, 1)])
    yield ("invalid-k", q, graph([(2, 0), (3, 0)], []), 1,
           [DStarUpdate("INSERT", 2, 3, 1)])
    q = graph([(0, 0), (1, 0), (2, 0)], [(0, 1, 1), (0, 2, 1), (1, 2, 1)])
    yield ("too-small", q, graph([(2, 0), (3, 0)], []), 1,
           [DStarUpdate("INSERT", 2, 3, 1)])


def prepare(q):
    qids = sorted(q.vertices)
    labels = [q.vertices[u] for u in qids]
    pos = {u: i for i, u in enumerate(qids)}
    edges = sorted((pos[u], pos[v], l) for (u, v), l in q.edges.items())
    incident = [[] for _ in qids]
    for j, (a, b, _) in enumerate(edges):
        incident[a].append((b, j))
        incident[b].append((a, j))
    return labels, edges, [sorted(row) for row in incident]


def directed(edges):
    return [(i, a, b) for i, (u, v, _) in enumerate(edges) for a, b in ((u, v), (v, u))]


def witnesses(labels, edges):
    # Independent bounded query permutation search for the prototype only.
    rel = {edge(a, b): l for a, b, l in edges}
    n = len(labels)
    if math.factorial(n) > 720:
        raise Cap("automorphism permutations")
    group = [p for p in permutations(range(n))
             if all(labels[i] == labels[p[i]] for i in range(n)) and
             all(rel.get(edge(p[a], p[b])) == l for a, b, l in edges)]
    # Same representative ordering as the native source: canonical directed (source,target).
    remaining = {(a, b): i for i, a, b in directed(edges)}
    orbits = {}
    while remaining:
        a, b = min(remaining)
        i = remaining[a, b]
        images = {}
        for p in group:
            member = (p[a], p[b])
            images.setdefault(member, p)
        orbits[i, a, b] = []
        for member, forward in sorted(images.items()):
            inverse = tuple(forward.index(j) for j in range(n))
            if tuple(inverse[j] for j in member) != (a, b):
                raise Invariant("inverse transports wrong anchor")
            orbits[i, a, b].append((member, forward, inverse))
            del remaining[member]
    return orbits


@dataclass(frozen=True)
class Rank:
    anchor: int
    edges: tuple
    operations: int


def static_order(i, a, b, edges, incident):
    """A query-only greedy backward-neighbor rank, with canonical ID tie breaks."""
    n = len(incident)
    placed = {a, b}
    vertices = [min(a, b), max(a, b)]
    operations = 0
    while len(placed) < n:
        scores = []
        for u in range(n):
            if u not in placed:
                operations += 1 + len(incident[u])
                scores.append((-sum(v in placed for v, _ in incident[u]), -len(incident[u]), u))
        _, _, u = min(scores)
        placed.add(u)
        vertices.append(u)
    rank = {u: p for p, u in enumerate(vertices)}
    order = sorted(range(len(edges)), key=lambda j: (
        max(rank[edges[j][0]], rank[edges[j][1]]),
        min(rank[edges[j][0]], rank[edges[j][1]]), j))
    if order[0] != i or set(order) != set(range(len(edges))):
        raise Invariant("static ranking certificate")
    return Rank(i, tuple(order), operations + len(edges))  # excludes sorting comparisons


def search(prepared, g, k, update, mode, plans, orbits, mutant=""):
    labels, edges, incident = prepared
    n, m = len(labels), len(edges)
    _, dm, meta, static = mode
    stats = Counter()
    raw = []

    def fail(kind, reason):
        error = kind(reason)
        error.raw, error.stats = raw, stats
        raise error

    if len(g.vertices) < n:
        return raw, stats
    rel = g.edges
    # Native legacy graph retrieves sorted unique dense IDs. Model declaration order as their dense ranks.
    nbrs = {a: [] for a in g.vertices}
    for a, b in rel:
        nbrs[a].append(b)
        nbrs[b].append(a)
    order = {a: j for j, a in enumerate(g.vertices)}
    for values in nbrs.values():
        values.sort(key=order.__getitem__)

    if dm:
        launches = [(anchor, update.u, update.v, members) for anchor, members in orbits.items()]
    else:
        launches = [((i, a, b), x, y, None) for i, (a, b, _) in enumerate(edges)
                    for x, y in ((update.u, update.v), (update.v, update.u))]
    if mutant == "N18":
        launches = [launch for j, launch in enumerate(launches) if j % 2 == 0]
    for (anchor, a, b), x, y, members in launches:
        if (edges[anchor][2] != update.label or labels[a] != g.vertices[x] or labels[b] != g.vertices[y]):
            continue
        mapping = [None] * n
        mapping[a], mapping[b] = x, y
        used = {x, y}
        status = [UNKNOWN] * m
        status[anchor] = PRESENT
        rank = None
        if static:
            rank = plans[anchor]
            if mutant == "N17" and members is not None and m > 1:
                rank = plans[(anchor + 1) % m]
            if rank.anchor != anchor:
                fail(Invariant, "ranking anchor identity")
        priorities = rank.edges if rank is not None else range(m)
        if meta:
            # Exclusion can be determined by two canonical ranges or skipping the first ranked edge.
            priorities = tuple(i for i in priorities if i != anchor)
        stats["launches"] += 1

        def emit(missing):
            stats["leaves"] += 1
            transports = members if members is not None else [((a, b), range(n), range(n))]
            for member, forward, inv in transports:
                perm = forward if mutant == "N19" else inv
                result = tuple(mapping[i] for i in perm)
                if (result[member[0]], result[member[1]]) != (x, y):
                    fail(Invariant, "member anchor image")
                if mutant == "N14":
                    result = tuple(sorted(result))
                raw.append({"tuple": result, "anchor": member if (x, y) == (update.u, update.v) else member[::-1],
                            "kind": "ENTERED" if update.op == "INSERT" else "EXITED", "missing": missing})
                if members is not None:
                    stats["expanded_tuples"] += 1

        def present(u, v, label):
            stats["edge_lookups"] += 1
            if mutant == "N11":
                return edge(u, v) in rel
            return rel.get(edge(u, v)) == label

        def visit(count, assigned):
            stats["dfs_states"] += 1
            if stats["dfs_states"] > MAX_DFS:
                fail(Cap, "DFS states per mode/step")
            if assigned == n:
                for j, (u, v, label) in enumerate(edges):
                    p = present(mapping[u], mapping[v], label)
                    if (status[j] == MISSING and p) or (status[j] == PRESENT and not p):
                        stats["rejected_leaves"] += 1
                        return
                if count == k or mutant == "N15":
                    emit(count)
                return

            stats["selector_calls"] += 1
            for j in priorities:
                stats["selector_probes"] += 1
                u, v, label = edges[j]
                crossing = (mapping[u] is None) != (mapping[v] is None)
                selectable = status[j] == UNKNOWN and crossing
                if mutant == "N01":
                    selectable = crossing
                if mutant == "N02":
                    selectable |= status[j] == UNKNOWN and mapping[u] is None and mapping[v] is None
                if mutant == "N03":
                    selectable |= mapping[u] is not None and mapping[v] is not None
                if mutant == "N22":
                    selectable = True
                if selectable:
                    break
            else:
                fail(Invariant, "empty frontier")
            if status[j] != UNKNOWN or not crossing:
                fail(Invariant, "selector eligibility")
            if mapping[u] is None:
                u, v = v, u
            if count < k:
                if g.vertices[mapping[u]] == labels[u] and not any(
                        w not in used and g.vertices[w] == labels[v] and rel.get(edge(mapping[u], w)) == label
                        for w in nbrs[mapping[u]]):
                    stats["eligible_without_present_candidate"] += 1

            for cand in nbrs[mapping[u]]:
                stats["candidate_evaluations"] += 1
                if not present(mapping[u], cand, label) or cand in used or (
                        mutant != "N10" and g.vertices[cand] != labels[v]):
                    stats["rejected_candidates"] += 1
                    continue
                if mutant == "N09" and any(other != u and mapping[other] is not None and
                        not present(mapping[other], cand, edges[h][2]) for other, h in incident[v]):
                    stats["rejected_candidates"] += 1
                    continue
                mapping[v] = cand
                used.add(cand)
                undo = [j]
                status[j] = PRESENT
                nxt = count
                ok = True
                for other, h in incident[v]:
                    stats["incident_visits"] += 1
                    if h == j or mapping[other] is None:
                        continue
                    if mutant == "N06" and other in (a, b):
                        continue
                    p = present(cand, mapping[other], edges[h][2])
                    if status[h] == UNKNOWN:
                        undo.append(h)
                        status[h] = PRESENT if p else MISSING
                        nxt += int(not p)
                    elif (status[h] == PRESENT) != p:
                        ok = False
                        break
                    elif mutant == "N12" and status[h] == MISSING:
                        nxt += 1
                    if nxt > k:
                        ok = False
                        break
                if ok:
                    stats["present_descents"] += 1
                    visit(nxt, assigned + 1)
                else:
                    stats["rejected_candidates"] += 1
                for h in reversed(undo):
                    if mutant != "N13":
                        status[h] = UNKNOWN
                used.remove(cand)
                mapping[v] = None

            # Preserve the native attempt even at count==k. Descend only within budget.
            stats["missing_branches"] += 1
            if mutant != "N04" and count < k:
                status[j] = MISSING
                stats["missing_descents"] += 1
                before = len(raw)
                if mutant == "N05":
                    # Incorrectly pick a value immediately after deciding MISSING.
                    arbitrary = next((w for w in nbrs if w not in used and g.vertices[w] == labels[v]), None)
                    if arbitrary is not None:
                        mapping[v] = arbitrary
                        used.add(arbitrary)
                        visit(count + 1, assigned + 1)
                        used.remove(arbitrary)
                        mapping[v] = None
                else:
                    visit(count + 1, assigned)
                if len(raw) != before:
                    stats["emitting_missing_descents"] += 1
                status[j] = UNKNOWN

        visit(0, 2)
    stats["raw_emissions"] = len(raw)
    stats["unique_emissions"] = len({item["tuple"] for item in raw})
    return raw, stats


def validate(raw, truth, q, g, update, k):
    expected = truth.entered if update.op == "INSERT" else truth.exited
    tupls = [x["tuple"] for x in raw]
    if len(tupls) != len(set(tupls)):
        return "RAW_DUPLICATE"
    if set(tupls) != set(expected):
        return "FULL_TUPLE_MISMATCH"
    ids = sorted(q.vertices)
    for record in raw:
        tup = record["tuple"]
        a, b = record["anchor"]
        if (tup[a], tup[b]) != (update.u, update.v):
            return "ANCHOR_IDENTITY"
        if record["kind"] != ("ENTERED" if update.op == "INSERT" else "EXITED"):
            return "EVENT_KIND"
        forward = dict(zip(ids, tup, strict=True))
        missing = sum(g.edges.get(edge(forward[u], forward[v])) != l for (u, v), l in q.edges.items())
        if missing != k or record["missing"] != missing:
            return "MISSING_COUNT"
    opposite = truth.exited if update.op == "INSERT" else truth.entered
    return "OPPOSITE_EVENT" if opposite else ""


def independent_controls(results, log):
    # At the diamond diagonal, U={2,3} with two singleton components.
    labels = [(0, "a"), (1, "b"), (2, "u"), (3, "u")]
    q_edges = [(0, 1, 1), (0, 2, 1), (1, 2, 1), (0, 3, 1), (1, 3, 1)]
    q = graph(labels, q_edges)
    edit = DStarUpdate("INSERT", 0, 1, 1)
    for name, edges, k, bad in (
        ("N07", [(0, 2, 1), (1, 3, 1)], 1, (0, 1, 2, 3)),
        ("N08", [(0, 2, 1), (1, 2, 1)], 0, (0, 1, 2, 2)),
    ):
        g = graph(labels, edges)
        truth = DStarDynamicOracle(q, g, k).apply_update(edit)
        deficits = [sum(g.edges.get(edge(u, bad[i])) != 1 for u in (0, 1)) for i in (2, 3)]
        assert all(d <= k for d in deficits) and bad not in truth.entered
        assert (sum(deficits) > k if name == "N07" else len(set(bad)) < len(bad))
        log(results, dict(mutant=name, case="diamond-singleton-components", verdict="DETECTED",
                          equivalent="N21" if name == "N08" else None, k=k, query=q.to_dict(), data=g.to_dict(),
                          wrong_tuple=bad, independent_component_deficits=deficits, expected=truth.entered,
                          reason="GLOBAL_MISSING_BUDGET" if name == "N07" else "GLOBAL_INJECTIVITY"))

    # With uniform K4, the two remaining equal-score vertices are ordered by external rank.
    edges = TOPOLOGIES["K4"][1]
    first = graph([(u, 0) for u in range(4)], [(a, b, 1) for a, b in edges])
    second = graph([(u, 0) for u in reversed(range(4))],
                   [(b, a, 1) for a, b in reversed(edges)])
    ranks = []
    for query in (first, second):
        _, canonical, incident = prepare(query)
        ranks.append(static_order(0, 0, 1, canonical, incident))
    assert ranks[0] == ranks[1] and ranks[0].edges == (0, 1, 3, 2, 4, 5)
    log(results, dict(case="canonical-tie-break", verdict="PASS", order=ranks[0].edges,
                      query_declarations=[first.to_dict(), second.to_dict()]))

    plans = [Rank(0, (0, 1, 2), 0), Rank(1, (1, 0, 2), 0)]
    cap = 1
    scratch = []
    for candidate in plans:
        if len(scratch) == cap:
            break
        scratch.append(candidate)
    normal_effective = () if len(scratch) != len(plans) else tuple(scratch)
    mutant_effective = tuple(scratch)
    assert len(scratch) == cap < len(plans) and not normal_effective and mutant_effective
    log(results, dict(mutant="N16", case="partial-plan-publication", verdict="DETECTED",
                      reason="PARTIAL_METADATA_PUBLICATION", cap=cap, expected=len(plans),
                      attempted=len(scratch), baseline_published=len(normal_effective),
                      mutant_published=len(mutant_effective)))
    q = graph([(i, 0) for i in range(3)], [(0, 1, 1), (0, 2, 1), (1, 2, 1)])
    g = graph([(i, 0) for i in range(3)], [(0, 2, 1), (1, 2, 1)])
    oracle = DStarDynamicOracle(q, g, 0)
    truth = oracle.apply_update(edit)
    # Simulate pre-stream fallback after optional orbit and rank preps both decline.
    effective = MODES[3] if normal_effective else MODES[0]
    raw, stats = search(prepare(q), oracle.G, 0, edit, effective, {}, {})
    assert not validate(raw, truth, q, oracle.G, edit, 0)
    assert stats["launches"] == 6 == len(raw)
    log(results, dict(case="full-fallback-coverage", verdict="PASS", effective=effective[0],
                      query=q.to_dict(), data=g.to_dict(), update=vars(edit), raw=raw, metrics=stats))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    opts = p.parse_args()
    opts.output.mkdir()
    start = time.monotonic()
    signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(TimeoutError("wall cap")))
    signal.alarm(WALL_SECONDS)
    cases = list(fixtures())
    if len(cases) > MAX_CASES:
        raise Cap("fixture count")
    manifest = {"seed": SEED, "caps": dict(query=MAX_QUERY, data=MAX_DATA, cases=MAX_CASES,
                                          injections=MAX_INJECTIONS, automorphisms=720, dfs=MAX_DFS,
                                          wall_seconds=WALL_SECONDS),
                "modes": MODES,
                "auxiliary_controls": ["diamond-singleton-components", "canonical-tie-break",
                                       "partial-plan-publication", "full-fallback-coverage"],
                "cases": [{"id": name, "query": q.to_dict(), "data": g.to_dict(),
                                           "k": k, "updates": [vars(u) for u in stream]}
                                          for name, q, g, k, stream in cases]}
    (opts.output / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    totals = Counter()
    detected = {}
    mutant_attempts = Counter()
    mutants = ("N01", "N02", "N03", "N04", "N05", "N06", "N09", "N10", "N11", "N12", "N13",
               "N14", "N15", "N17", "N18", "N19", "N20", "N22")
    targeted = dict.fromkeys(mutants, "FULL_TUPLE_MISMATCH")
    targeted.update(N01="selector eligibility", N02="selector eligibility", N03="selector eligibility",
                    N14="RAW_DUPLICATE", N17="ranking anchor identity", N19="member anchor image",
                    N20="COUNT_ONLY_FALSE_ACCEPTANCE", N22="selector eligibility")
    with (opts.output / "results.jsonl").open("w") as results, (opts.output / "mutations.jsonl").open("w") as changes:
        def log(file, record):
            file.write(json.dumps(record) + "\n")
            file.flush()

        independent_controls(changes, log)
        for name, q, g, k, stream in cases:
            try:
                oracle = DStarDynamicOracle(q, g, k, MAX_INJECTIONS, MAX_DATA, MAX_QUERY)
            except InvalidThresholdError:
                if name != "invalid-k":
                    raise
                totals["EXPECTED_REJECTION"] += 1
                log(results, dict(case=name, status="EXPECTED_REJECTION", authority="M0 admission"))
                continue
            prepared = prepare(q)
            labels, edges, incident = prepared
            plans = {j: static_order(j, a, b, edges, incident) for j, (a, b, _) in enumerate(edges)}
            orbits = witnesses(labels, edges)
            rep_edges = {i for i, _, _ in orbits}
            log(results, dict(case=name, setup=True, static_rank_entries=len(edges)**2,
                              static_representative_rank_entries=len(edges) * len(rep_edges),
                              static_preparation_ops=sum(rank.operations for rank in plans.values()),
                              static_representative_ops=sum(plans[i].operations for i in rep_edges),
                              anchors=2*len(edges), representatives=len(orbits),
                              orbit_sizes=[len(members) for members in orbits.values()]))
            for step, u in enumerate(stream):
                before = oracle.G
                truth = oracle.apply_update(u)
                snap = oracle.G if u.op == "INSERT" else before
                outcomes = {}
                raw_by_mode = {}
                stats_by_mode = {}
                for mode in MODES:
                    try:
                        raw, stats = search(prepared, snap, k, u, mode, plans, orbits)
                        reason = validate(raw, truth, q, snap, u, k)
                        if mode[2]:
                            prior_mode = mode[0][:-1] + str(int(mode[0][-1]) - 1)
                            if raw != raw_by_mode[prior_mode] or any(
                                stats[key] != stats_by_mode[prior_mode][key]
                                for key in stats.keys() | stats_by_mode[prior_mode].keys() if key != "selector_probes"
                            ):
                                reason = "METADATA_ONLY_TRACE_CHANGED"
                        status = "FAIL" if reason else "PASS"
                    except (Cap, Invariant) as ex:
                        raw, stats, reason = ex.raw, ex.stats, str(ex)
                        status = "CENSORED" if isinstance(ex, Cap) else "FAIL"
                    log(results, dict(case=name, step=step, mode=mode[0], status=status,
                                      reason=reason, metrics=dict(stats), raw=raw,
                                      expected_entered=truth.entered, expected_exited=truth.exited))
                    totals[status] += 1
                    outcomes[mode[0]] = status
                    raw_by_mode[mode[0]], stats_by_mode[mode[0]] = raw, Counter(stats)
                for mutant in mutants:
                    if mutant in detected:
                        continue
                    mode = MODES[6 if mutant in ("N17", "N19") else 2]
                    if outcomes[mode[0]] != "PASS":
                        continue
                    mutant_attempts[mutant] += 1
                    verdict = None
                    try:
                        raw, stats = search(prepared, snap, k, u, mode, plans, orbits, mutant)
                        if mutant == "N20" and len(raw) > 1:
                            raw[-1] = raw[0]
                            expected = truth.entered if u.op == "INSERT" else truth.exited
                            reason = ("COUNT_ONLY_FALSE_ACCEPTANCE" if len(raw) == len(expected) and
                                      validate(raw, truth, q, snap, u, k) == "RAW_DUPLICATE" else "UNEXPECTED")
                        else:
                            reason = validate(raw, truth, q, snap, u, k)
                    except Invariant as ex:
                        raw, stats, reason = ex.raw, ex.stats, str(ex)
                    except Cap as ex:
                        raw, stats, reason = ex.raw, ex.stats, str(ex)
                        verdict = "CENSORED"
                    if verdict != "CENSORED":
                        verdict = ("DETECTED" if reason == targeted[mutant] else
                                   "UNEXPECTED" if reason else "SURVIVED_CASE")
                    result = dict(mutant=mutant, case=name, step=step, mode=mode[0], verdict=verdict,
                                  reason=reason, raw=raw, metrics=stats)
                    log(changes, result)
                    if verdict == "DETECTED":
                        detected[mutant] = result
                    elif verdict in ("UNEXPECTED", "CENSORED"):
                        totals["MUTANT_" + verdict] += 1

    signal.alarm(0)
    result = dict(cases=len(cases), totals=totals, mutant_attempts=mutant_attempts,
                  detected={k: (v["case"], v["step"], v["reason"]) for k, v in detected.items()},
                  survived=sorted(set(mutants)-set(detected)), separate_controls=["N07", "N08=N21", "N16"],
                  elapsed_s=time.monotonic()-start)
    (opts.output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
    return int(bool(totals["FAIL"] or totals["CENSORED"] or totals["MUTANT_UNEXPECTED"] or
                    totals["MUTANT_CENSORED"] or result["survived"]))


if __name__ == "__main__":
    raise SystemExit(main())
