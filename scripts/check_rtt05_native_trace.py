#!/usr/bin/env python3
"""Check native candidate transitions and DFS trace against an independent relation."""
import argparse
from collections import Counter
import json
from pathlib import Path

from verify_dm_b import execute
from verify_native_graph_input import normalize_timing, save, sha
from verify_rtt04_native import MODES

UNKNOWN, PRESENT, MISSING = range(3)
UNASSIGNED = (1 << 32) - 1


def typed(label):
    return type(label), label


def snapshots(work, data):
    idx = {ext: i for i, ext in enumerate(data)}
    key = lambda edge: tuple(sorted((idx[edge["u"]], idx[edge["v"]])))
    rel = {key(e): typed(e["label"]) for e in work["initial_graph"]["edges"]}
    relevant = {typed(e["label"]) for e in work["query"]["edges"]}
    for i, u in enumerate(work["updates"]):
        e = key(u)
        label = typed(u["label"])
        if u["op"] in ("INSERT", "+"):
            rel[e] = label
        if label in relevant and len(data) >= len(work["query"]["vertices"]):
            yield i, (idx[u["u"]], idx[u["v"]]), rel.copy()
        if u["op"] in ("DELETE", "-"):
            del rel[e]


def state(row):
    head, mapping, used, commitments, _ = row.split("|")
    missing, assigned = map(int, head.split()[1:])
    return tuple(map(int, mapping.split())), tuple(map(int, used.split())), tuple(
        map(int, commitments.split())), missing, assigned


def expected(qedges, graph, parent, candidate, k):
    frontier, target, datum = candidate
    mapping, used, status, missing, assigned = parent
    assert mapping[target] == UNASSIGNED and not used[datum] and status[frontier] == UNKNOWN
    incident = []
    for eid, (u, v, label) in enumerate(qedges):
        if eid != frontier and target in (u, v):
            other = v if u == target else u
            if mapping[other] != UNASSIGNED:
                incident.append((other, eid, label))
    stage, lookups = [], []
    for other, eid, label in sorted(incident):
        ends = tuple(sorted((datum, mapping[other])))
        present = graph.get(ends) == label
        lookups.append((eid, int(present)))
        if status[eid] == UNKNOWN:
            if not present and missing == k:
                return lookups, stage, (eid, "budget", len(stage)), None
            missing += not present
            stage.append(2 * eid + present)
        elif (status[eid] == PRESENT) != present:
            return lookups, stage, (eid, "present" if status[eid] == PRESENT else "missing",
                                    len(stage)), None
    child = (list(mapping), list(used), list(status), missing, assigned + 1)
    child[0][target] = datum
    child[1][datum] = 1
    child[2][frontier] = PRESENT
    for packed in stage:
        child[2][packed >> 1] = PRESENT if packed & 1 else MISSING
    return lookups, stage, None, (*map(tuple, child[:3]), *child[3:])


def verify(work, rows):
    query = [v["id"] for v in work["query"]["vertices"]]
    # Incident order is by canonical rank. Translate query endpoints to that rank
    # for the independent original-edge scan, keeping state vectors in dense order.
    data = [v["id"] for v in work["initial_graph"]["vertices"]]
    index = {ext: i for i, ext in enumerate(query)}
    edges = sorted((min(e["u"], e["v"]), max(e["u"], e["v"]), typed(e["label"]))
                   for e in work["query"]["edges"])
    canonical = [index[x] for x in sorted(query)]
    dense_to_canon = {dense: rank for rank, dense in enumerate(canonical)}
    qedges = [(dense_to_canon[index[u]], dense_to_canon[index[v]], l) for u, v, l in edges]
    streams = iter(snapshots(work, data))
    frames = []
    result = Counter()

    def reorient(s):
        mapping, used, status, missing, assigned = s
        return tuple(mapping[i] for i in canonical), used, status, missing, assigned

    for row in rows:
        event, *args = row.split()
        if event == "U":
            _, endpoints, graph = next(streams)
            assert endpoints == tuple(map(int, args)), ("snapshot identity", endpoints, args)
        elif event == "C":
            candidate = tuple(map(int, args))
        elif event == "P":
            parent = state(row)
            e, v, x = candidate
            frames.append(dict(parent=parent, truth=expected(qedges, graph, reorient(parent),
                                                             (e, dense_to_canon[v], x), work["k"]),
                               lookups=[], records=[], failure=None, applied=False))
        elif event == "L":
            frames[-1]["lookups"].append(tuple(map(int, args)))
        elif event == "S":
            frames[-1]["records"].append(int(args[0]))
        elif event == "X":
            frames[-1]["failure"] = (int(args[0]), args[1], int(args[2]))
        elif event == "A":
            assert reorient(state(row)) == frames[-1]["truth"][3], "successor state"
            frames[-1]["applied"] = True
        elif event == "R":
            assert state(row) == frames[-1]["parent"], "restore state"
            result["restored"] += 1
        elif event == "E":
            frame = frames.pop()
            lookups, stage, failure, child = frame["truth"]
            assert state(row) == frame["parent"], "parent changed"
            assert frame["applied"] == (child is not None), "unexpected apply"
            assert lookups == frame["lookups"], "lookup sequence"
            assert stage == frame["records"], "staged records"
            assert failure == frame["failure"], "first failure"
            result["accepted" if child is not None else "rejected"] += 1
            if failure is not None:
                result["reject_" + failure[1]] += 1
                result["max_rejected_stage"] = max(result["max_rejected_stage"], len(stage))
            else:
                result["max_accepted_stage"] = max(result["max_accepted_stage"], len(stage))
            result["lookups"] += len(lookups)
    assert not frames and next(streams, None) is None
    return dict(result)


def boundary(n, late, cycle=False):
    # Distinct vertex labels admit exactly one embedding at full assignment.
    vertices = [dict(id=i, label=i) for i in range(n)]
    pairs = ([(i, i + 1) for i in range(n - 1)] + [(0, n - 1)] if cycle else
             [(i, j) for i in range(n) for j in range(i + 1, n)])
    edges = [dict(u=i, v=j, label=1) for i, j in pairs]
    anchor = edges[0]
    omit = edges[-1] if late else None
    base = [e for e in edges if e != anchor and e != omit]
    return dict(case_id=f"{'cycle' if cycle else 'k'}{n}-{'late' if late else 'accept'}",
                initial_graph=dict(vertices=vertices, edges=base),
                query=dict(vertices=vertices, edges=edges),
                updates=[dict(anchor, op="+"), dict(anchor, op="-")], k=int(cycle))


def trace_rows(path):
    return [line.removeprefix("RF60B ") for line in path.read_text().splitlines()
            if line.startswith("RF60B ")]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("observer", "release", "workloads", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("--boundaries-only", action="store_true")
    p.add_argument("--primary-only", action="store_true")
    a = p.parse_args()
    a.output.mkdir()
    binaries = {x: sha(x) for x in (a.observer, a.release)}
    cases = []
    if not a.boundaries_only:
        for entry in json.loads(a.workloads.read_text())["cases"]:
            path = Path(entry["path"])
            assert sha(path) == entry["sha256"]
            cases.append((entry["case"], json.loads(path.read_text())))
    for work in (boundary(63, False), boundary(64, False), boundary(64, True),
                 boundary(65, False), boundary(64, True, True)):
        cases.append((work["case_id"], work))
    save(a.output/"manifest.json", cases)
    errors = 0
    with (a.output/"results.jsonl").open("w") as ledger:
        for name, work in cases:
            folder = a.output/name
            folder.mkdir()
            inp = folder/"workload.json"
            save(inp, work)
            for mode, (anchor, frontier) in MODES.items():
                if a.primary_only and mode != "F10":
                    continue
                common = ["--workload", inp, "--engine", "m2", "--anchor-mode", anchor,
                          "--frontier-order", frontier, "--if3-digest", "--resource-policy", "full"]
                row = dict(case=name, mode=mode, sha256=sha(inp))
                try:
                    reports = {}
                    for role, binary in (("baseline", a.observer), ("observed", a.observer),
                                         ("release", a.release)):
                        cli = common if role == "baseline" else [*common, "--candidate-validation", "fused"]
                        rc, reports[role] = execute(folder, binary, mode+"-"+role, cli, binaries[binary])
                        assert rc == 0, (role, rc)
                    observed = trace_rows(folder/f"{mode}-observed.log")
                    baseline = trace_rows(folder/f"{mode}-baseline.log")
                    assert normalize_timing(reports["observed"]) == normalize_timing(reports["release"]), "observer parity"
                    assert [r for r in observed if r[0] in "UCPLD"] == [
                        r for r in baseline if r[0] in "UCPLD"], "DFS/candidate/lookup trace parity"
                    if reports["release"]["candidate_validation"]["effective"] == "fused":
                        row.update(verify(work, observed))
                        if name == "k64-accept":
                            assert row["max_accepted_stage"] == 62
                        if name == "k64-late" and mode in ("F00", "F01", "F10", "F11"):
                            assert row["max_rejected_stage"] == 61
                    else:
                        assert name == "k65-accept" and not any(r[0] in "ASXRE" for r in observed)
                    row["status"] = "PASS"
                except (AssertionError, KeyError, ValueError) as error:
                    row.update(status="FAIL", reason=repr(error))
                    errors += 1
                ledger.write(json.dumps(row) + "\n")
                ledger.flush()
    return int(bool(errors))


if __name__ == "__main__":
    raise SystemExit(main())
