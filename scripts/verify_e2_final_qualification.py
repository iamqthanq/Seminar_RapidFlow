#!/usr/bin/env python3
"""RF65 sealed-plan qualification for native E2 reports."""
import argparse
from collections import Counter
import json
import os
from pathlib import Path
import subprocess
import time

from dstar_oracle import DStarError, ResourceLimitError
from e2_consolidation import effective
from verify_dm_b import fixture, extra_fixtures, review_fixtures
from verify_if3 import check_steps
from verify_native_graph_controls import convert
from verify_native_graph_input import load, m0_steps, normalize_timing, raw_args, save, sha, verify_m0


SOURCE = ("141b9e3d3b55db20b95070a88e543d3cb260baa4",
          "8194355b29d463c50a2d3b35d6d399122bbec701")
UPSTREAM = "2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1"
HISTORICAL = {
    "rf63": ("7169af11637fa9c6300f9ed45196addcc48f72dd",
             "17f9c038f188b348f7270549001aec75a46da73c",
             "fd6605f8491a384063e43d2dd5d9aa069117dde7834948293b549256f8a787b3"),
    "frozen": ("4b3f09545b8475b74c1ea145fa85c05313a1e36c",
               "441c76110a2f2ecc7b5ea47f08428146d82fb969",
               "af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223"),
}
C1 = ["dm-b", "legacy", "legacy"]
LEGACY = ["legacy"] * 3
POLICY = dict(process_seconds=15, address_mib=768, campaign_seconds=180, file_mib=16)
ROLES = ("release-a", "release-b", "san", "rf63", "frozen")


def require(condition, message):
    if not condition:
        raise ValueError(message)


def file_hashes(root):
    return {str(p.relative_to(root)): sha(p) for p in sorted(root.rglob("*")) if p.is_file()}


def register(root):
    """Generate small original-query fixtures and bind transport dependency bytes."""
    root.mkdir()
    work = [fixture("K2", 0), fixture("T3", 1, True), fixture("C4", 0),
            fixture("D4", 1, True, True), fixture("K4", 2), fixture("K33", 2, True)]
    names = {"unchanged_boundary", "wrong_edge_label", "asymmetric", "no_match", "empty_triple"}
    work += [w for w in extra_fixtures() if w["case_id"] in names]
    work += [w for w in review_fixtures() if w["case_id"] in
             {"SPARSE_RAW_rev", "UNICODE_EXACT", "TYPED_MIX"}]
    churn = fixture("D4", 0)
    churn["case_id"] = "churn"
    churn["updates"] = [*churn["updates"], {"op": "+", "u": 1, "v": 3, "label": 1},
                        {"op": "-", "u": 3, "v": 1, "label": 1}, *churn["updates"]]
    work.append(churn)
    for name, mutate in [
        ("bad-budget", lambda w: w.update(k=1)),
        ("bad-disconnected", lambda w: w["query"]["edges"].clear()),
        ("bad-boolean-label", lambda w: w["initial_graph"]["vertices"][0].update(label=True)),
    ]:
        obj = fixture("K2", 0)
        obj["case_id"] = name
        mutate(obj)
        work.append(obj)

    cases, attempts = {}, []
    for obj in work:
        name = obj["case_id"]
        folder = root / name
        folder.mkdir()
        save(folder / "workload.json", obj)
        options = {"json": ["--workload", "workload.json"]}
        if name in {"SPARSE_RAW_rev", "UNICODE_EXACT"}:
            managed = folder / "managed"
            managed.mkdir()
            options["managed"] = ["--manifest", str(convert(managed, obj).relative_to(folder))]
        if name == "SPARSE_RAW_rev":
            options["raw"] = [Path(v).name if str(v).startswith(str(folder)) else v
                              for v in raw_args(folder, obj)]
        cases[name] = dict(k=obj["k"], query_vertices=len(obj["query"]["vertices"]),
                           data_vertices=len(obj["initial_graph"]["vertices"]),
                           updates=len(obj["updates"]), transports=options, files=file_hashes(folder))

        def add(role, transport="json", modes=C1, kind="exact", code=0, category="NONE",
                extra=(), digest=True):
            attempts.append(dict(case=name, id=f"{name}/{len(attempts):03d}", role=role,
                                 transport=transport, modes=modes, kind=kind, code=code,
                                 category=category, extra=list(extra), digest=digest))
        if name.startswith("bad-"):
            code, category = (2, "INPUT_SCHEMA_ERROR") if name == "bad-boolean-label" else (3, "DOMAIN_ERROR")
            add("release-a", kind="reject", code=code, category=category)
            continue
        for transport in options:
            add("release-a", transport)
        if name in {"SPARSE_RAW_rev", "T3_k1_rev", "UNICODE_EXACT", "churn"}:
            for transport in options:
                add("release-b", transport)
                add("rf63", transport)
        if name in {"SPARSE_RAW_rev", "T3_k1_rev", "D4_k1_diag_rev", "K4_k2"}:
            add("san", modes=["dm-b", "legacy", "fused"] if name == "D4_k1_diag_rev" else C1)
        if name in {"C4_k0", "SPARSE_RAW_rev", "K4_k2"}:
            for anchor in ("legacy", "dm-b"):
                for frontier in ("legacy", "static", "order-c"):
                    for validation in ("legacy", "fused"):
                        modes = [anchor, frontier, validation]
                        if modes != C1:
                            add("release-a", modes=modes)
        if name == "SPARSE_RAW_rev":
            for transport in ("json", "raw"):
                add("release-a", transport, LEGACY, digest=False)
                add("frozen", transport, LEGACY, digest=False)
            for modes in (C1, LEGACY):
                add("release-a", extra=("--max-work", "1"), modes=modes, kind="budget",
                    code=4, category="WORK_BUDGET_EXCEEDED")
            add("release-a", kind="reject", code=1, category="CLI_ARG_ERROR",
                extra=("--candidate-validation", "fused"))
    save(root / "plan.json", dict(source=list(SOURCE), upstream=UPSTREAM, policy=POLICY,
                                  scope="FULL", cases=cases, attempts=attempts,
                                  oracle={"type": "M0_EXHAUSTIVE", "max_query": 6, "max_data": 8,
                                          "max_snapshots": 7, "max_mappings_per_snapshot": 20160},
                                  external_suites=["if3-ctest", "if4-provenance", "if5-reconciliation",
                                                   "native-unit-and-fault", "package-replay"]))
    (root / "plan.sha256").write_text(sha(root / "plan.json") + "\n")
    (root / "lsan.supp").write_text("leak:Graph::buildEdgeIndex()\n")


def scoped(plan, scope, cases):
    known = set(plan["cases"])
    if scope == "full":
        require(cases is None, "FULL rejects a supplied case list")
        selected = known
    else:
        require(scope == "focused" and cases and len(cases) == len(set(cases))
                and set(cases) <= known, "FOCUSED requires distinct known case IDs")
        selected = set(cases)
    specs = [s for s in plan["attempts"] if s["case"] in selected]
    require({s["case"] for s in specs} == selected, "planned case coverage")
    require(len({s["id"] for s in specs}) == len(specs), "duplicate expected key")
    return specs


def make_pins(output, paths):
    pins = {}
    for role, path in zip(ROLES, paths, strict=True):
        path = path.resolve()
        digest = sha(path)
        source = SOURCE
        if role in HISTORICAL:
            commit, tree, expected = HISTORICAL[role]
            require(digest == expected, f"{role} archive SHA-256")
            source = (commit, tree)
        pins[role] = dict(path=str(path), sha256=digest, source=list(source))
    save(output, pins)
    output.with_suffix(".sha256").write_text(sha(output) + "\n")


def admit(args):
    require(sha(args.plan / "plan.json") == (args.plan / "plan.sha256").read_text().strip(), "plan seal")
    require(sha(args.pins) == args.pins.with_suffix(".sha256").read_text().strip(), "binary pin seal")
    plan, pins = load(args.plan / "plan.json"), load(args.pins)
    require(plan["source"] == list(SOURCE) and plan["policy"] == POLICY, "source/resource plan")
    require(set(pins) == set(ROLES), "binary roles")
    for role, pin in pins.items():
        require(pin["source"] == list(HISTORICAL[role][:2] if role in HISTORICAL else SOURCE),
                f"binary {role} source identity")
        require(sha(Path(pin["path"])) == pin["sha256"], f"binary {role} bytes")
        if role in HISTORICAL:
            require(pin["sha256"] == HISTORICAL[role][2], f"binary {role} historical pin")
    specs = scoped(plan, args.scope, args.cases)
    require((args.plan / "lsan.supp").read_text() == "leak:Graph::buildEdgeIndex()\n", "LSan scope")
    for name in {s["case"] for s in specs}:
        require(file_hashes(args.plan / name) == plan["cases"][name]["files"], f"input bytes: {name}")
    return plan, pins, specs


def invocation(root, plan, pin, spec, report):
    role, name = spec["role"], spec["case"]
    flags = plan["cases"][name]["transports"][spec["transport"]]
    transport = [str(root / name / v) if i % 2 and flags[i-1] != "-k" else v
                 for i, v in enumerate(flags)]
    cli = [pin["path"], "--engine", "m2", "--execution-purpose", "correctness",
           "--resource-policy", "full", *transport, "--output", str(report)]
    if role != "frozen":
        cli += [arg for flag, mode in zip(
            ("--anchor-mode", "--frontier-order", "--candidate-validation"), spec["modes"],
            strict=True) for arg in (flag, mode)]
        cli += ["--nlf-mode", "none", "--neighbor-mode", "legacy"]
    if spec["digest"]:
        cli += ["--if3-digest"]
    return [*cli, *spec["extra"]]


def launcher(pos, role, cli):
    cap = [f"--fsize={POLICY['file_mib'] * 1048576}"]
    if role != "san":
        cap += [f"--as={POLICY['address_mib'] * 1048576}"]
    return ["/usr/bin/time", "-f", "%e %M", "-o", str(pos / "time-rss.txt"),
            "timeout", "--kill-after=2", str(POLICY["process_seconds"]), "prlimit", *cap, "--", *cli]


def oracle(root, name, cache):
    if name not in cache:
        obj = load(root / name / "workload.json")
        require(len(obj["query"]["vertices"]) <= 6 and len(obj["initial_graph"]["vertices"]) <= 8
                and len(obj["updates"]) <= 6, "oracle effort bounds")
        cache[name] = m0_steps(obj)
    return cache[name]


def validate(spec, row, report, truth):
    name = spec["case"]
    seen = report.get("error_category", "CLI_ARG_ERROR" if row["exit"] == 1 else "NO_REPORT")
    require((row["exit"], seen) == (spec["code"], spec["category"]),
            f"exit/category {row['exit']}/{seen}, expected {spec['code']}/{spec['category']}")
    if spec["kind"] == "reject":
        require(not any(s.get("commit_status") == "COMMITTED" for s in report.get("steps", [])),
                "invalid workload unexpectedly committed")
        return "EXPECTED_REJECTION"
    execution = report["execution"]
    require(report["engine"] == "m2" and report["effective_nlf_mode"] == "none"
            and report["effective_neighbor_mode"] == "legacy", "effective engine/NLF/neighbor")
    requested = [report.get("dm_b", {}).get("requested_mode", "legacy"),
                 report.get("frontier_order", {}).get("requested", "legacy"),
                 report.get("candidate_validation", {}).get("requested", "legacy")]
    require(requested == spec["modes"], "requested report mode")
    resource = report["resource_policy"]
    expected_as = "unlimited" if spec["role"] == "san" else POLICY["address_mib"] * 1048576
    require(resource["name"] == "full" and all(resource[field] == expected_as for field in (
        "inherited_address_space_soft_limit_bytes", "inherited_address_space_hard_limit_bytes",
        "effective_address_space_limit_bytes")), "resource envelope")
    require(list(effective(report)) == spec["modes"], "effective mode or fallback")
    if spec["kind"] == "budget":
        require(execution["committed_steps"] == 0 and execution["completed_steps"] == 0
                and execution["failed_steps"] == 1 and execution["unattempted_steps"] > 0
                and not any(s.get("if3") or s.get("entered_tuples") or s.get("exited_tuples")
                            for s in report["steps"]), "censored prefix or result publication")
        return "EXPECTED_RESOURCE_LIMIT"
    size = len(truth[2])
    require(report["status"] == "SUCCESS" and all(execution[k] == size for k in
            ("total_steps", "attempted_steps", "completed_steps", "committed_steps", "delivered_steps"))
            and not execution["failed_steps"] and not execution["unattempted_steps"],
            "incomplete run promoted to complete")
    if spec["digest"]:
        check_steps(report, truth, name)
    else:
        verify_m0(report, truth, name, "m2")
    return "PASS"


def run(args):
    plan, pins, specs = admit(args)
    args.output.mkdir()
    save(args.output / "inventory.json", specs)
    cache, blocked = {}, {}
    start = time.monotonic()
    interrupted = False
    with (args.output / "attempts.jsonl").open("w") as ledger:
        for spec in specs:
            name, role = spec["case"], spec["role"]
            pos = args.output / spec["id"]
            pos.mkdir(parents=True)
            pin = pins[role]
            report = pos / "report.json"
            cli = invocation(args.plan, plan, pin, spec, report)
            row = dict(spec=spec, pin=pin, policy=POLICY, command=cli,
                       input_files=plan["cases"][name]["files"], report=None,
                       report_sha256=None, launch=False)
            try:
                if interrupted:
                    row.update(status="UNATTEMPTED", reason="operator interrupted")
                    ledger.write(json.dumps(row) + "\n")
                    ledger.flush()
                    continue
                if name in blocked:
                    raise ResourceLimitError(blocked[name])
                require(time.monotonic() - start <= POLICY["campaign_seconds"], "campaign time envelope")
                truth = oracle(args.plan, name, cache) if spec["kind"] == "exact" else None
                san = role == "san"
                env = os.environ.copy()
                if san:
                    env["LSAN_OPTIONS"] = f"suppressions={args.plan / 'lsan.supp'}"
                cmd = launcher(pos, role, cli)
                row["launcher"] = cmd
                row["lsan_options"] = env.get("LSAN_OPTIONS") if san else None
                with (pos / "native.log").open("w") as log:
                    row["launch"] = True
                    row["exit"] = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT,
                                                 env=env, timeout=20, check=False).returncode
                if report.is_file():
                    row.update(report=str(report.relative_to(args.output)), report_sha256=sha(report))
                payload = load(report) if report.is_file() else {}
                row["effective"] = list(effective(payload)) if "steps" in payload else None
                row["status"] = validate(spec, row, payload, truth)
            except KeyboardInterrupt:
                interrupted = True
                row.update(status="INTERRUPTED", reason="operator interrupted")
                if report.is_file():
                    row.update(report=str(report.relative_to(args.output)), report_sha256=sha(report))
            except DStarError as error:
                blocked[name] = str(error)
                row.update(status="ORACLE_BLOCKED", reason=str(error))
            except (ValueError, KeyError, OSError, subprocess.TimeoutExpired) as error:
                row.update(status="FAIL", reason=str(error))
            ledger.write(json.dumps(row) + "\n")
            ledger.flush()
    return audit(args)


def verify_rows(specs, inventory, rows):
    require(inventory == specs, "execution inventory differs from sealed scope")
    expected = {spec["id"]: spec for spec in specs}
    by_id = {}
    for row in rows:
        key = row["spec"]["id"]
        require(key not in by_id, "duplicate provenance/attempt key")
        require(expected.get(key) == row["spec"], "unexpected attempt key or binding")
        by_id[key] = row
    require(by_id.keys() == expected.keys(), "missing planned/provenance keys")
    return by_id


def audit(args):
    plan, pins, specs = admit(args)
    rows = [json.loads(line) for line in (args.output / "attempts.jsonl").read_text().splitlines()]
    table = verify_rows(specs, load(args.output / "inventory.json"), rows)
    recorded_paths = {row.get("report") for row in rows} - {None}
    actual_paths = {str(p.relative_to(args.output)) for p in args.output.glob("*/*/report.json")}
    require(recorded_paths == actual_paths, "report receipt inventory")
    cache, reports, errors, outcomes = {}, {}, {}, Counter()
    for key, row in table.items():
        spec = row["spec"]
        name = spec["case"]
        outcomes[row["status"]] += 1
        try:
            pin = pins[spec["role"]]
            require(row["pin"] == pin and row["policy"] == POLICY, "binary/source/resource receipt")
            require(row["input_files"] == plan["cases"][name]["files"], "attempt input receipt")
            report_path = args.output / key / "report.json"
            require(row["command"] == invocation(args.plan, plan, pin, spec, report_path), "command receipt")
            require(row["launch"], "unlaunched obligation: " + row.get("reason", "no reason"))
            require(row["launcher"] == launcher(report_path.parent, spec["role"], row["command"]),
                    "launcher resource receipt")
            require(row["lsan_options"] == (f"suppressions={args.plan / 'lsan.supp'}"
                    if spec["role"] == "san" else None), "sanitizer suppression receipt")
            require((report_path.parent / "time-rss.txt").is_file(), "missing time/RSS receipt")
            report = {}
            if row["report"] is not None:
                require(row["report"] == str(report_path.relative_to(args.output))
                        and row["report_sha256"] == sha(report_path), "report receipt")
                report = load(report_path)
                if spec["kind"] == "exact" and spec["transport"] == "json":
                    require(report["raw_input_sha256"] == row["input_files"]["workload.json"],
                            "native input hash")
            else:
                require(not report_path.exists(), "unbound report")
            truth = oracle(args.plan, name, cache) if spec["kind"] == "exact" else None
            require(validate(spec, row, report, truth) == row["status"], "classification")
            if spec["kind"] == "exact":
                reports[name, spec["role"], spec["transport"], tuple(spec["modes"]), spec["digest"]] = report
        except (ValueError, KeyError, OSError, ResourceLimitError) as error:
            errors[key] = str(error)
    groups = {}
    for key, report in reports.items():
        name, role, transport, modes, digest = key
        normalized = normalize_timing(report)
        normalized.pop("candidate_validation", None)
        # validate() already checks each role's address-space envelope.
        for field in ("inherited_address_space_soft_limit_bytes",
                      "inherited_address_space_hard_limit_bytes", "effective_address_space_limit_bytes"):
            normalized["resource_policy"].pop(field)
        # Exact traversal and deterministic counters within a transport.
        ref = groups.setdefault((name, transport, modes[:2], digest), normalized)
        if ref != normalized:
            errors["deterministic/" + "/".join((*key[:3], *modes))] = "normalized report differs"
    for name, role, transport, modes, digest in reports:
        if role != "release-a" or modes != tuple(C1) or not digest or transport == "json":
            continue
        left = reports.get((name, role, "json", modes, True))
        right = reports[name, role, transport, modes, True]
        if left:
            lsteps, rsteps = left["steps"], right["steps"]
            for lstep, rstep in zip(lsteps, rsteps, strict=True):
                for field in ("if3", "graph_state", "codec_state"):
                    if lstep[field] != rstep[field]:
                        errors[f"transport/{name}/{transport}/{field}"] = "semantic report differs"
    result = dict(scope=args.scope.upper(), attempts=len(specs), actual_launches=sum(r["launch"] for r in rows),
                  workloads=len({s["case"] for s in specs}), oracle_workloads=len(cache),
                  by_role=dict(Counter(r["spec"]["role"] for r in rows if r["launch"])),
                  statuses=dict(outcomes), errors=errors)
    print(json.dumps(result, indent=2))
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("register").add_argument("root", type=Path)
    pin = sub.add_parser("pins")
    pin.add_argument("output", type=Path)
    pin.add_argument("paths", nargs=len(ROLES), type=Path, metavar="BINARY")
    for name in ("run", "audit"):
        p = sub.add_parser(name)
        for field in ("plan", "pins", "output"):
            p.add_argument(field, type=lambda value: Path(value).resolve())
        p.add_argument("--scope", default="full", choices=("full", "focused"))
        p.add_argument("--cases", nargs="+")
    args = parser.parse_args()
    if args.op == "register":
        register(args.root.resolve())
    elif args.op == "pins":
        make_pins(args.output, args.paths)
    else:
        return (run if args.op == "run" else audit)(args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
