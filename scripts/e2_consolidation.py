#!/usr/bin/env python3
"""Sealed RF63 synthetic/native diagnostic plan, execution and reconciliation."""
import argparse
from collections import Counter
from itertools import combinations
from functools import lru_cache
import json
from pathlib import Path
import random
import resource
from statistics import median
import subprocess
import time

from dstar_oracle import DStarDynamicOracle, DStarGraph, DStarUpdate, ResourceLimitError
from verify_if3 import summarize
from verify_native_graph_input import save, sha, verify_m0

ARMS = dict(B0=("legacy", "legacy", "legacy"), B1=("legacy", "legacy", "legacy"),
            C1=("dm-b", "legacy", "legacy"), C2=("dm-b", "static", "legacy"),
            C3=("dm-b", "order-c", "legacy"), C4=("dm-b", "legacy", "fused"),
            C5=("dm-b", "static", "fused"), C6=("dm-b", "order-c", "fused"))
PAIRS = ("B0:B1", "B1:C1", "C1:C2", "C1:C3", "C1:C4", "C2:C5", "C3:C6",
         "C4:C5", "C4:C6", "C2:C3", "C5:C6", "B0:C1", "B0:C2", "B0:C3",
         "B0:C4", "B0:C5", "B0:C6")
SEED = 63005
LIMITS = dict(attempts=960, process_seconds=12, address_mib=768, campaign_seconds=1080,
              evidence_bytes=2 * 1024**3, retries=0)


def synthetic():
    diamond = [(0, 1), (0, 2), (0, 3), (1, 2), (1, 3)]
    cycle = [(0, 1), (0, 3), (1, 2), (2, 3)]
    specs = [
        ("symmetric-sparse", 128, diamond, 0, 96, 0, 0, False, False),
        ("typed-asymmetric-short", 192, diamond, 1, 4, 0, 0, True, False),
        ("dense-output", 128, list(combinations(range(4), 2)), 0, 96, 7, 0, False, False),
        ("hub-single", 512, diamond, 0, 96, 0, 120, False, False),
        ("hub-rare-typed", 1536, diamond, 1, 96, 0, 400, True, False),
        ("hub-scale", 4096, diamond, 0, 64, 0, 1200, True, False),
        ("tombstone-churn", 512, cycle, 1, 96, 0, 200, False, True),
        ("approximate-dense", 192, cycle, 1, 64, 6, 0, False, False),
        ("irrelevant-no-match", 256, diamond, 0, 96, 5, 100, True, False),
    ]
    for name, n, qedges, k, count, dense, hub, typed, churn in specs:
        qlabels = ["origin", 1, "1", "rare"] if typed else [0] * 4
        label = "target" if typed else 0
        q = dict(vertices=[dict(id=i, label=x) for i, x in enumerate(qlabels)],
                 edges=[dict(u=i, v=j, label=label) for i, j in qedges])
        ids = [i * 3 - 11 for i in range(n)]
        data_labels = qlabels + (["ordinary"] if typed else [0]) * (n - 4)
        if name == "irrelevant-no-match":
            data_labels[3] = "ordinary"
        relations = set(combinations(range(dense), 2)) if dense else set(qedges)
        relations.update((0, x) for x in range(4, 4 + hub))
        relations.update((x, x + 1) for x in range(max(4, dense), n - 1))
        anchor = qedges[0]
        relations.discard(anchor)
        edges = [dict(u=ids[x], v=ids[y], label=("background" if typed and x == 0 and y >= 4
                                                 and y % 3 else label))
                 for x, y in sorted(relations)]
        updates = []
        if churn:
            for (x, y) in sorted(relations):
                if x == 0 and y >= 4 and len(updates) < 24:
                    updates.append(dict(op="-", u=ids[y], v=ids[x], label=label))
        updates.extend(dict(op="+" if i % 2 == 0 else "-", u=ids[anchor[i % 2]],
                            v=ids[anchor[1 - i % 2]], label=label) for i in range(count - len(updates)))
        yield name, dict(case_id=name, k=k, query=q, updates=updates,
                         initial_graph=dict(vertices=[dict(id=i, label=l) for i, l in zip(ids, data_labels)],
                                            edges=edges))


def plan(args):
    args.output.mkdir()
    dest = args.output / "inputs"
    dest.mkdir()
    binaries = {name: [str(binary.resolve()), sha(binary)] for name, binary in
                (("frozen", args.frozen), ("current", args.current))}
    cases = []
    for item in json.loads(args.historical.read_text())["cases"]:
        original = Path(item["path"])
        if sha(original) != item["sha256"]:
            raise ValueError(f"historical input binding: {original}")
        target = dest / (item["case"] + ".json")
        target.write_bytes(original.read_bytes())
        cases.append((item["case"], target, "W-B", str(original)))
    for name, work in synthetic():
        target = dest / (name + ".json")
        save(target, work)
        cases.append((name, target, "W-C", "synthetic()"))
    manifest, attempts = [], []
    rng = random.Random(SEED)
    for name, path, cohort, source in cases:
        work = json.loads(path.read_text())
        n = len(work["initial_graph"]["vertices"])
        q = len(work["query"]["vertices"])
        degrees = Counter(v for edge in work["initial_graph"]["edges"] for v in (edge["u"], edge["v"]))
        item = dict(case=name, path=str(path.resolve()), sha256=sha(path), cohort=cohort, source=source,
                    query_vertices=q, data_vertices=n, edges=len(work["initial_graph"]["edges"]),
                    max_degree=max(degrees.values(), default=0), degree_histogram=dict(Counter(
                        degrees[v["id"]] for v in work["initial_graph"]["vertices"])),
                    data_labels=dict(Counter(f"{type(v['label']).__name__}:{v['label']}"
                                             for v in work["initial_graph"]["vertices"])),
                    k=work["k"], updates=len(work["updates"]),
                    oracle="M0_EXHAUSTIVE" if n <= 10 and q <= 6 else "REFERENCE_DIFFERENTIAL")
        manifest.append(item)
        order = rng.sample(list(ARMS), len(ARMS))
        rounds = [("check", 0, list(ARMS)), ("common", 0, order),
                  ("common", 1, list(reversed(order))), ("common", 2, order[1:] + order[:1]),
                  ("profile-if3", 0, [arm for arm in order if arm != "B0"])]
        for track, turn, arms in rounds:
            for arm in arms:
                binary = "frozen" if arm == "B0" else "current"
                attempts.append(dict(case=name, arm=arm, track=track, round=turn,
                                     input_sha256=item["sha256"], binary_sha256=binaries[binary][1],
                                     profile=track == "profile-if3", resource="full+as768+timeout12"))
    assert len(attempts) <= LIMITS["attempts"]
    save(args.output / "plan.json", dict(seed=SEED, limits=LIMITS, binaries=binaries, arms=ARMS,
                                        cases=manifest, attempts=attempts,
                                        protocol_sha256=sha(Path("docs/optimization/e2_consolidation_protocol.md"))))
    digest = sha(args.output / "plan.json")
    (args.output / "plan.sha256").write_text(digest + "\n")
    print(digest, len(attempts))


def attempt_key(row):
    return tuple(row[k] for k in ("case", "arm", "track", "round"))


def effective(report):
    def mode(field, key):
        return report.get(field, {}).get(key, "legacy")
    return (mode("dm_b", "effective_mode"), mode("frontier_order", "effective"),
            mode("candidate_validation", "effective"))


def typed(x):
    return type(x).__name__, x


def state_rows(work):
    q = DStarGraph.from_dict(work["query"])
    g = DStarGraph.from_dict(work["initial_graph"])
    oracle = None
    if len(g.vertices) <= 10 and len(q.vertices) <= 6:
        oracle = DStarDynamicOracle(q, g, work["k"], max_candidates=151200,
                                    max_data_vertices=10, max_query_vertices=6)
    truth, states = [], []
    initial = set(oracle.current_matches) if oracle else set()
    for upd in work["updates"]:
        u, v, lab = (upd[k] for k in ("u", "v", "label"))
        insert = upd["op"] in ("+", "INSERT")
        norm = dict(op="+" if insert else "-", u=u, v=v, label=lab)
        key = tuple(sorted((u, v)))
        before = g.edges.copy()
        if insert:
            if key in g.edges:
                raise ValueError("invalid INSERT")
            g.edges[key] = lab
        elif typed(g.edges.pop(key)) != typed(lab):
            raise ValueError("invalid DELETE")
        after = g.edges.copy()
        states.append((norm, after, after if insert else before, g.vertices))
        if oracle:
            delta = oracle.apply_update(DStarUpdate("INSERT" if insert else "DELETE", u, v, lab))
            truth.append((norm, delta, oracle.G, set(oracle.current_matches)))
    return (sorted(q.vertices), initial, truth) if oracle else None, states


@lru_cache(maxsize=512)
def cached_digest(events):
    return summarize(events)


def checked_output(report, work, oracle, states, track):
    q = DStarGraph.from_dict(work["query"])
    order = sorted(q.vertices)
    if report["query_canonical_order"] != order or len(report["steps"]) != len(states):
        raise ValueError("query coordinates or update count")
    if oracle and track == "check":
        verify_m0(report, oracle, work["case_id"], "m2")
    edge_positions = [(order.index(u), order.index(v), typed(label))
                      for (u, v), label in q.edges.items()]
    labels = [typed(q.vertices[u]) for u in order]
    rows = []
    for step, (update, graph, snap, vertices) in zip(report["steps"], states, strict=True):
        if (any(typed(step.get(k)) != typed(v) for k, v in update.items())
                or step["commit_status"] != "COMMITTED" or step["status"] != "SUCCESS"):
            raise ValueError("update identity/commit")
        if track == "check":
            state = step["graph_state"]
            if {tuple(sorted((x["u"], x["v"]))): typed(x["label"]) for x in state["edges"]} != {
                    key: typed(label) for key, label in graph.items()}:
                raise ValueError("independent graph state")
            if ({v["id"]: typed(v["label"]) for v in state["vertices"]} !=
                    {v: typed(lab) for v, lab in vertices.items()} or state["edges_count"] != len(graph)
                    or state["vertices_count"] != len(vertices)):
                raise ValueError("independent vertex state")
        events = []
        for kind, field in ((1, "entered_tuples"), (2, "exited_tuples")):
            tuples = [tuple(x) for x in step[field]]
            if len(tuples) != len(set(tuples)):
                raise ValueError("duplicate tuple")
            if tuples and (kind == 1) != (update["op"] == "+"):
                raise ValueError("event kind")
            for t in tuples:
                if len(t) != len(order) or len(set(t)) != len(order) or [
                        typed(vertices[x]) for x in t] != labels:
                    raise ValueError("tuple coordinates/vertex labels")
                present = [(t[u], t[v]) for u, v, label in edge_positions
                           if typed(snap.get(tuple(sorted((t[u], t[v]))))) == label]
                if (len(edge_positions) - len(present) != work["k"]
                        or not any({u, v} == {update["u"], update["v"]} for u, v in present)):
                    raise ValueError("tuple typed relation or strict boundary")
            events.extend((kind, t) for t in sorted(tuples))
        digest = cached_digest(tuple(events))
        if track == "profile-if3" and step["if3"] != digest:
            raise ValueError("independent IF3 mismatch")
        row = dict(events=events, digest=digest)
        if track == "check":
            row.update(graph=state, codec=step["codec_state"])
        rows.append(row)
    return rows


def load_plan(path):
    if sha(path) != path.with_name("plan.sha256").read_text().strip():
        raise ValueError("plan seal mismatch")
    return json.loads(path.read_text())


def launch(spec, item, binary, folder, limits):
    row = dict(spec, requested=list(ARMS[spec["arm"]]))
    report_path = folder / "report.json"
    stdout = folder / "stdout.log"
    path = Path(item["path"])
    prof = spec["profile"]
    command = [str(binary), "--engine", "m2", "--workload", str(path),
               "--resource-policy", "full", "--execution-purpose",
               "diagnostic" if prof else "correctness" if spec["track"] == "check" else "performance", "--output", str(report_path)]
    if spec["arm"] != "B0":
        anchor, frontier, validation = row["requested"]
        command.extend(["--anchor-mode", anchor, "--frontier-order", frontier,
                        "--candidate-validation", validation])
    if prof:
        command.extend(["--profile", "--if3-digest"])
    row["command"] = command
    row["report"] = str(report_path)
    time_limit = limits["process_seconds"]
    memory = limits["address_mib"] * 1024**2

    def cap_address_space():
        resource.setrlimit(resource.RLIMIT_AS, (memory, memory))
        if "file_bytes" in limits:
            cap = limits["file_bytes"]
            resource.setrlimit(resource.RLIMIT_FSIZE, (cap, cap))

    start = time.monotonic_ns()
    with stdout.open("w") as log:
        try:
            child = subprocess.run(["/usr/bin/time", "-f", "%M", "-o", str(folder / "rss"),
                                    "timeout", "--kill-after=1", str(time_limit), *command],
                                   stdout=log, stderr=subprocess.STDOUT, preexec_fn=cap_address_space,
                                   timeout=time_limit + 3, check=False)
            row["exit"] = child.returncode
        except subprocess.TimeoutExpired:
            row["exit"] = 124
    row["wall_ns"] = time.monotonic_ns() - start
    row["log"] = str(stdout)
    rss = folder / "rss"
    if rss.is_file() and rss.read_text().split():
        row["rss_kib"] = int(rss.read_text().split()[-1])
    report = None
    if report_path.is_file():
        row["report_sha256"] = sha(report_path)
        try:
            report = json.loads(report_path.read_text())
        except ValueError:
            pass
    if report:
        row.update(effective=list(effective(report)), execution=report.get("execution"),
                   failure=report.get("error_category"))
    if row["exit"] in (124, 137):
        row["status"] = "TIMEOUT"
    elif report and row["failure"] in ("RESOURCE_LIMIT_ERROR", "WORK_BUDGET_EXCEEDED",
                                        "RESOURCE_EXHAUSTED", "WALL_TIMEOUT"):
        row["status"] = "RESOURCE_LIMITED"
    elif row["exit"] or not report or report.get("status") != "SUCCESS":
        row["status"] = "FAIL"
    else:
        row["status"] = "PASS" if row["effective"] == row["requested"] else "FALLBACK"
    return row, report


def planned_attempts(plan, scope="full", cases=None):
    """The caller declares scope; the sealed plan alone supplies expected keys."""
    known = {item["case"] for item in plan["cases"]}
    if scope == "full":
        if cases is not None:
            raise ValueError("full scope does not accept a case list")
        return plan["attempts"]
    if scope != "focused":
        raise ValueError(f"unknown execution scope: {scope}")
    if not cases:
        raise ValueError("focused scope requires a nonempty case list")
    if len(cases) != len(set(cases)):
        raise ValueError("duplicate focused case")
    if unknown := set(cases) - known:
        raise ValueError(f"unknown focused case: {sorted(unknown)}")
    return [row for row in plan["attempts"] if row["case"] in cases]


def add_scope_arguments(parser):
    parser.add_argument("--scope", choices=("full", "focused"), default="full")
    parser.add_argument("--cases", nargs="+")


def run(args):
    p = load_plan(args.plan)
    plans = planned_attempts(p, args.scope, args.cases)
    campaign = args.output.resolve()
    campaign.mkdir()
    limits = p["limits"]
    selected = {row["case"] for row in plans}
    cases = {i["case"]: i for i in p["cases"] if i["case"] in selected}
    binaries = {role: Path(pair[0]) for role, pair in p["binaries"].items()}
    for role, binary in binaries.items():
        if sha(binary) != p["binaries"][role][1]:
            raise ValueError("binary pin")
    start, size = time.monotonic(), 0
    save(campaign / "inventory.json", plans)
    work_cache, refs, signatures, blocked = {}, {}, {}, {}
    with (campaign / "attempts.jsonl").open("w") as ledger:
        for pos, spec in enumerate(plans):
            case = spec["case"]
            arm = spec["arm"]
            item = cases[case]
            folder = campaign / f"{pos:04d}"
            folder.mkdir()
            row = dict(spec, status="UNATTEMPTED", exit=None)
            try:
                if time.monotonic() - start > limits["campaign_seconds"] or size > limits["evidence_bytes"]:
                    row["reason"] = "campaign budget"
                elif case in blocked:
                    row.update(reason=blocked[case])
                else:
                    if case not in work_cache:
                        path = Path(item["path"])
                        if sha(path) != item["sha256"]:
                            raise ValueError("workload hash")
                        work = json.loads(path.read_text())
                        work_cache.clear()
                        refs.clear()
                        signatures.clear()
                        cached_digest.cache_clear()
                        work_cache[case] = work, *state_rows(work)
                    work, truth, states = work_cache[case]
                    row, report = launch(spec, item, binaries["frozen" if arm == "B0" else "current"],
                                         folder, limits)
                    if row["status"] in ("PASS", "FALLBACK"):
                        if report.get("profiling_enabled", False) != spec["profile"]:
                            raise ValueError("profiling contract")
                        if report.get("raw_input_sha256") != spec["input_sha256"]:
                            raise ValueError("native input hash")
                        output = checked_output(report, work, truth, states, spec["track"])
                        if (case, "legacy") not in refs and arm == "B0":
                            refs[case, "legacy"] = output
                            save(folder / "independent.json", output)
                        reference = refs.get((case, "legacy"))
                        if spec["track"] != "check" and reference is not None:
                            reference = [{k: step[k] for k in ("events", "digest")} for step in reference]
                        if reference != output:
                            raise ValueError("reference tuples/graph/codec/digest")
                        seq = [(s["entered_tuples"], s["exited_tuples"]) for s in report["steps"]]
                        group = row["effective"][:2]
                        if signatures.setdefault((case, *group), seq) != seq:
                            raise ValueError("matched raw order")
                        row["events"] = sum(len(step["events"]) for step in output)
                        row["counters"] = report["counters"]
                        row["macro_timing"] = report.get("macro_timing", {})
                        row["profiling"] = report.get("profiling", {})
                        for key in ("dm_b", "frontier_order", "candidate_validation"):
                            row[key] = report.get(key)
                    elif spec["track"] == "check":
                        blocked[case] = f"correctness prerequisite {row['status']} at {arm}"
            except ResourceLimitError as error:
                row.update(status="ORACLE_BLOCKED", reason=str(error))
                blocked[case] = str(error)
            except Exception as error:
                row.update(status="FAIL", reason=repr(error))
                blocked[case] = repr(error)
            size += sum(f.stat().st_size for f in folder.iterdir())
            ledger.write(json.dumps(row) + "\n")
            ledger.flush()
            if pos % 39 == 38:
                print(pos + 1, case, row["status"], flush=True)
    return analyze(args.plan, campaign, args.scope, args.cases)


def check_inventory(expected, actual, check_files=False):
    plan = {attempt_key(r): r for r in expected}
    if len(plan) != len(expected):
        raise ValueError("duplicate plan key")
    rows = {}
    for row in actual:
        key = attempt_key(row)
        if key in rows:
            raise ValueError("duplicate attempt key")
        if key not in plan or any(row.get(k) != v for k, v in plan[key].items()):
            raise ValueError("attempt identity mismatch")
        status = row["status"]
        if status not in {"PASS", "FALLBACK", "FAIL", "UNATTEMPTED", "TIMEOUT", "RESOURCE_LIMITED",
                          "ORACLE_BLOCKED"}:
            raise ValueError("invalid status")
        if status in ("PASS", "FALLBACK"):
            if row["exit"] or not row.get("report_sha256") or row["execution"]["unattempted_steps"] or (
                    row["execution"]["completed_steps"] != row["execution"]["total_steps"]):
                raise ValueError("incomplete report classified as complete")
            active = row["effective"] == list(ARMS[row["arm"]])
            if active != (status == "PASS"):
                raise ValueError("effective fallback misclassified")
        if check_files and row.get("report_sha256") and sha(Path(row["report"])) != row["report_sha256"]:
            raise ValueError("report hash mismatch")
        rows[key] = row
    if rows.keys() != plan.keys():
        raise ValueError(f"missing planned keys: {sorted(plan.keys() - rows.keys())[:2]}")
    return rows


def distribution(values):
    center = median(values)
    return dict(median=center, min=min(values), max=max(values),
                mad=median(abs(x - center) for x in values))


def read_ledger(folder):
    return [json.loads(line) for line in (folder / "attempts.jsonl").read_text().splitlines()]


def verify_campaign(plan, folder, scope="full", cases=None):
    """Verify exact scoped coverage, including each source index and report path."""
    expected = planned_attempts(plan, scope, cases)
    folder = folder.resolve()
    inventory = json.loads((folder / "inventory.json").read_text())
    if inventory != expected:
        raise ValueError(f"execution inventory differs from sealed plan ({scope} scope)")
    table = check_inventory(expected, read_ledger(folder), check_files=True)
    specs = {attempt_key(spec): spec for spec in expected}
    provenance = folder / "sources.json"
    destinations = {}
    if provenance.exists():
        for source in json.loads(provenance.read_text()):
            root = Path(source["root"]).resolve()
            source_specs = json.loads((root / "inventory.json").read_text())
            source_rows = read_ledger(root)
            for pos in source["indices"]:
                if type(pos) is not int or not 0 <= pos < min(len(source_specs), len(source_rows)):
                    raise ValueError("invalid provenance index")
                spec = source_specs[pos]
                key = attempt_key(spec)
                if key in destinations:
                    raise ValueError(f"duplicate provenance attempt: {key}")
                if key not in specs or specs[key] != spec:
                    raise ValueError(f"unexpected provenance attempt: {key}")
                if source_rows[pos] != table[key]:
                    raise ValueError(f"provenance ledger binding: {key}")
                destinations[key] = root / f"{pos:04d}" / "report.json"
        if destinations.keys() != specs.keys():
            raise ValueError(f"missing provenance attempts: {sorted(specs.keys() - destinations.keys())[:2]}")
        reports = {path for path in destinations.values() if path.is_file()}
    else:
        destinations = {attempt_key(spec): folder / f"{pos:04d}" / "report.json"
                        for pos, spec in enumerate(expected)}
        reports = set(folder.glob("*/report.json"))
    for key, row in table.items():
        if "report" in row and Path(row["report"]) != destinations[key]:
            raise ValueError(f"unbound report path: {key}")
    if reports != {Path(row["report"]) for row in table.values() if row.get("report_sha256")}:
        raise ValueError("unexpected report")
    return table, destinations


def analyze(plan_path, folder, scope="full", cases=None, summary_output=None):
    p = load_plan(plan_path)
    table, _ = verify_campaign(p, folder, scope, cases)
    rows = table.values()
    selected = {spec["case"] for spec in planned_attempts(p, scope, cases)}
    pairs = []
    for name in sorted(selected):
        for pair in PAIRS:
            a, b = pair.split(":")
            common = [(table[name, a, "common", r], table[name, b, "common", r]) for r in range(3)]
            complete = [(x, y) for x, y in common if x["status"] == y["status"] == "PASS"]
            result = dict(case=name, pair=pair, complete=len(complete), excluded=3-len(complete))
            for key, get in (
                    ("stream", lambda r: r["macro_timing"].get("streaming_loop_wall_ns", 0)),
                    ("wall", lambda r: r["wall_ns"]),
                    ("prep", lambda r: r["macro_timing"].get("initialization_wall_ns", 0)),
                    ("rss", lambda r: r.get("rss_kib", 0))):
                x, y = ([get(pair[i]) for pair in complete] for i in (0, 1))
                ratios = [v/u for u, v in zip(x, y) if u and v]
                if ratios:
                    result[key] = dict(**distribution(ratios), baseline=distribution(x),
                                       candidate=distribution(y), faster=sum(z < 1 for z in ratios),
                                       slower=sum(z > 1 for z in ratios), equal=sum(z == 1 for z in ratios))
            stream, wall = result.get("stream"), result.get("wall")
            decision = "INCONCLUSIVE" if complete else "NOT_COMPARABLE"
            if any(r["status"] in ("TIMEOUT", "RESOURCE_LIMITED") for pair_rows in common for r in pair_rows):
                decision = "RESOURCE_LIMITED"
            if len(complete) == 3 and stream and wall and stream["baseline"]["median"] >= 1_000_000:
                if stream["max"] <= .90 and wall["median"] <= .90:
                    decision = "BENEFICIAL_IN_SCOPE"
                elif stream["min"] >= 1.10 and wall["median"] >= 1.10:
                    decision = "REGRESSION_IN_SCOPE"
            result["decision"] = decision
            pairs.append(result)
    counts = dict(Counter(r["status"] for r in rows))
    save(summary_output or folder / "summary.json", dict(statuses=counts, comparisons=pairs,
                                      decisions=dict(Counter(r["decision"] for r in pairs))))
    print(counts, flush=True)
    return int(any(r["status"] in ("FAIL", "ORACLE_BLOCKED", "UNATTEMPTED") for r in rows))


def combine(plan_path, prefix, suffix, output):
    p = load_plan(plan_path)
    output.mkdir()
    sources = []
    combined = []
    later = {"tombstone-churn", "approximate-dense", "irrelevant-no-match"}
    for root in (prefix.resolve(), suffix.resolve()):
        partial = "prefix" if root == prefix.resolve() else "suffix"
        inventory = json.loads((root / "inventory.json").read_text())
        original = list(map(json.loads, (root / "attempts.jsonl").read_text().splitlines()))
        selected = []
        indices = []
        for index, row in enumerate(original):
            if attempt_key(row) != attempt_key(inventory[index]):
                raise ValueError("unexpected continuation order")
            if (row["case"] not in later) == (partial == "prefix"):
                if "report" in row and row["report"] != str(root / f"{index:04d}/report.json"):
                    raise ValueError("continuation report binding")
                indices.append(index)
                selected.append(row)
        sources.append(dict(root=str(root), indices=indices))
        combined.extend(selected)
    expected = planned_attempts(p, "full")
    check_inventory(expected, combined, check_files=True)
    save(output / "inventory.json", expected)
    save(output / "sources.json", sources)
    (output / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in combined))
    return analyze(plan_path, output, scope="full")

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sp = p.add_subparsers(dest="op", required=True)
    a = sp.add_parser("plan")
    for key in ("current", "frozen", "historical", "output"):
        a.add_argument(key, type=Path)
    for key in ("run", "analyze"):
        a = sp.add_parser(key)
        a.add_argument("plan", type=Path)
        a.add_argument("output", type=Path)
        add_scope_arguments(a)
        if key == "analyze":
            a.add_argument("--summary-output", type=Path)
    a = sp.add_parser("combine")
    for key in ("plan", "prefix", "suffix", "output"):
        a.add_argument(key, type=Path)
    args = p.parse_args()
    if args.op == "combine":
        return combine(args.plan, args.prefix, args.suffix, args.output)
    if args.op == "plan":
        return plan(args)
    if args.op == "run":
        return run(args)
    return analyze(args.plan, args.output, args.scope, args.cases, args.summary_output)


if __name__ == "__main__":
    raise SystemExit(main())
