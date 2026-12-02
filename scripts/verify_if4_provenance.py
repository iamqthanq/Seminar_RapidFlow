#!/usr/bin/env python3
"""Build and verify tiny, explicitly fixture-only IF-4 provenance attempts."""
import argparse
from contextlib import chdir
import copy
import difflib
import csv
import json
from pathlib import Path
import shutil
import subprocess
import sys

from if4_provenance import (E2_MODE, RESOURCE, VERSION, binding_for, registration,
                            run_slot, save, sha)
from verify_if3_interfaces import CASE, fixture, m0_steps, raw_args, read_lines, run, summarize, write_lines
from verify_native_graph_controls import convert

HERE = Path(__file__).resolve().parent


def record(root, path):
    return dict(path=path.relative_to(root).as_posix(), sha256=sha(path))


def native_args(binary, path, case, out, binding=None, pin=None):
    args = [binary, "--engine", "m2", "--anchor-mode", "dm-b", "--resource-policy", "full",
            "--if4-case-id", case, "--if4-run-id", out.name.removesuffix(".run.jsonl"),
            "--workload", path, "--output", out]
    if binding:
        args.extend(("--if4-binding", binding, "--if4-binding-sha256", pin or sha(binding)))
    return args


def native_controls(root, binary, work, binding_path):
    def exercise(name, data, case, reason=None, binding=binding_path, pin=None):
        inp, out = root / f"{name}.json", root / f"{name}.run.jsonl"
        save(inp, data)
        actual = run(root, name, native_args(binary, inp, case, out, binding, pin), 1 if reason else 0)
        if reason:
            assert reason in actual.stderr and not out.exists(), (name, actual.stderr)
        return out

    exercise("A01", work, CASE, binding=None)
    exercise("A02", work, "er_if3fixture__diamond__k0", "IF4_QUERY_TOPOLOGY_MISMATCH", None)
    exercise("A03", fixture("D4", 0), CASE, "IF4_QUERY_TOPOLOGY_MISMATCH", None)
    exercise("A04", work, CASE[:-1] + "1", "case", None)
    exercise("A05", work, CASE.replace("if3fixture", "wrong"), "IF4_CASE_BINDING_MISMATCH")
    exercise("A07", work, "malformed", "case", None)
    exercise("B01", work, CASE)
    def reorder_inserts(data):
        data["updates"][0], data["updates"][-1] = data["updates"][-1], data["updates"][0]

    for name, modify, reason in (
        ("A08", lambda x: x["query"]["vertices"][0].update(label="0"), "QUERY_CONTENT"),
        ("B02", lambda x: x["initial_graph"]["edges"][0].update(label=2), "GRAPH_CONTENT"),
        ("B04", lambda x: x["query"]["vertices"][0].update(label=2), "QUERY_CONTENT"),
        ("B05", lambda x: x["query"]["edges"][0].update(label=2), "QUERY_CONTENT"),
        ("B06", lambda x: x["updates"][-1].update(v=x["initial_graph"]["vertices"][-1]["id"]), "STREAM_CONTENT"),
        ("B07", lambda x: x["updates"][-1].update(label=7), "STREAM_CONTENT"),
        ("B08", reorder_inserts, "STREAM_CONTENT"),
    ):
        data = copy.deepcopy(work)
        modify(data)
        exercise(name, data, CASE, f"IF4_{reason}_MISMATCH")
    # Same label inventory, four vertices and four edges, different incidence.
    cycle = fixture("C4", 0)
    other = copy.deepcopy(cycle)
    edges = other["query"]["edges"]
    a, b, c, d = sorted(v["id"] for v in other["query"]["vertices"])
    assert {tuple(sorted((edge["u"], edge["v"]))) for edge in edges} == {(a, b), (b, c), (c, d), (a, d)}
    next(edge for edge in edges if set((edge["u"], edge["v"])) == {a, d}).update(v=c, u=a)
    shape_case = "er_if3fixture__shape__k0"
    shape_binding = root / "A09-binding.json"
    save(shape_binding, binding_for(shape_case, "fixture:rf54-r1", cycle))
    exercise("A09-positive", cycle, shape_case, binding=shape_binding)
    exercise("A09-B03", other, shape_case, "IF4_QUERY_CONTENT_MISMATCH", shape_binding)

    reordered = copy.deepcopy(work)
    for key in ("query", "initial_graph"):
        reordered[key]["vertices"].reverse()
        reordered[key]["edges"].reverse()
        for edge in reordered[key]["edges"]:
            edge["u"], edge["v"] = edge["v"], edge["u"]
    exercise("B13-reordered", reordered, CASE)
    bad_layout = json.loads(binding_path.read_text())
    bad_layout["coordinates_sha256"] = "e" * 64
    path = root / "B12-binding.json"
    save(path, bad_layout)
    exercise("B12", work, CASE, "IF4_COORDINATE_MISMATCH", path)
    exercise("B10", work, CASE, "IF4_BINDING_HASH_MISMATCH", path, sha(binding_path))
    # Large uniform K8 declines DM-B metadata. A request must not stand in for the effective mode.
    k8 = copy.deepcopy(work)
    k8["query"] = {
        "vertices": [{"id": i, "label": 0} for i in range(8)],
        "edges": [{"u": i, "v": j, "label": 0} for i in range(8) for j in range(i + 1, 8)],
    }
    k8_case = "er_if3fixture__k8__k0"
    k8_binding = root / "C06-k8-binding.json"
    save(k8_binding, binding_for(k8_case, "fixture:rf54-r1", k8))
    exercise("C06-native-fallback", k8, k8_case, "IF4 requires active DM-B", k8_binding)
    for name, extra in (("RAM", ("--memory-limit-mib", "100")), ("time", ("--wall-timeout-seconds", "5"))):
        out = root / f"resource-{name}.run.jsonl"
        result = run(root, f"resource-{name}", native_args(binary, root / "A01.json", CASE, out, binding_path) +
                     list(extra), 1)
        assert "no finite RF44 limits" in result.stderr and not out.exists()
    # Identical empty events cannot stand for identical updates.
    empty = copy.deepcopy(work)
    empty["updates"] = [copy.deepcopy(work["updates"][-1])]
    other_empty = copy.deepcopy(empty)
    other_empty["updates"][0]["label"] = 8
    empty_binding = root / "B09-empty-binding.json"
    save(empty_binding, binding_for(CASE, "fixture:rf54-r1", empty))
    a = exercise("B09-control", empty, CASE, binding=empty_binding)
    b = exercise("B09-other", other_empty, CASE, binding=None)
    assert read_lines(a)[0]["digest"] == read_lines(b)[0]["digest"] == summarize([])["digest"]
    exercise("B09", other_empty, CASE, "IF4_STREAM_CONTENT_MISMATCH", empty_binding)


def prepare(args):
    root = args.evidence
    root.mkdir()
    checker, ledger_tool = args.handoff / "if4/check_if4.py", args.handoff / "if5/ledger.py"
    work = fixture("K4", 0)
    work["updates"].append(dict(work["updates"][0], label=1))
    workload, binding = root / "canonical.json", root / "binding.json"
    save(workload, work)
    save(binding, binding_for(CASE, "fixture:rf54-r1", work))
    reference = root / "reference.json"
    expected = [summarize([(1, t) for t in delta.entered] + [(2, t) for t in delta.exited])
                for _, delta, _, _ in m0_steps(work)[2]]
    save(reference, dict(schema="if4-m0-reference-v1", binding_sha256=sha(binding), steps=expected))
    raw = root / "raw"
    raw.mkdir()
    raw_args(raw, work)
    managed = root / "managed"
    managed.mkdir()
    managed_manifest = convert(managed, work)
    raw_inputs = {k: f"raw/{name}" for k, name in
                  (("data", "data.graph"), ("query", "query.graph"), ("stream", "stream.update"))}
    transports = {
        "json": dict(inputs={"workload": workload.name}, files={workload.name: sha(workload)}),
        "raw": dict(inputs=raw_inputs, files={p: sha(root / p) for p in raw_inputs.values()}),
        "managed": dict(inputs={"manifest": managed_manifest.relative_to(root).as_posix()},
                        files={p.relative_to(root).as_posix(): sha(p)
                               for p in (managed / "dataset").rglob("*") if p.is_file()}),
    }
    plan = root / "plan.csv"
    with plan.open("x", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(("case_id", "experiment_id", "engine", "repetition", "order_in_pair",
                         "position_in_case", "slot_key", "kaggle_account"))
        for pos, (rep, engine) in enumerate(
                ((rep, engine) for rep in range(1, 6)
                 for engine in (("E1", "E2") if rep % 2 else ("E2", "E1"))), 1):
            writer.writerow((CASE, "main", engine, rep, (pos - 1) % 2 + 1, pos,
                             f"{CASE}_rep{rep}_{engine}", "fixture"))
    fake, native = root / "e1-fixture", root / "native"
    # This executable is an M0 report fixture. No RapidFlow E1 process was executed.
    fake.write_text(f"""#!/usr/bin/env python3
import json
from pathlib import Path
import sys
inp, layout, out = map(Path, sys.argv[1:4])
assert json.loads(inp.read_text()) == {work!r}
run_id = sys.argv[4]
results = {expected!r}
summary = {dict(schema='if4-v2', type='summary', engine='E1', case_id=CASE, status='PASS',
                 steps_total=len(expected), steps_done=len(expected), t_load_ns=0,
                 t_prepare_ns=0, t_init_ns=0, t_stream_ns=0, t_end_to_end_ns=0, peak_rss_bytes=0, peak_rss_max_process_bytes=0, n_processes=1,
                 steps_with_entered=sum(r['n_entered'] > 0 for r in expected),
                 steps_with_exited=sum(r['n_exited'] > 0 for r in expected),
                 limits=dict(ram_limit_bytes=None, time_limit_s=None, step_limit=None))!r}
summary['run_id'] = run_id
steps = [dict(r, type='step', step_index=i, op=op, t_step_ns=0)
         for i, (r, op) in enumerate(zip(results, {list(u['op'] for u in work['updates'])!r}))]
out.write_text(''.join(json.dumps(row) + chr(10) for row in steps + [summary]))
observation = dict(json.loads(layout.read_text()), binding_sha256={sha(binding)!r},
                   digest_version={VERSION!r}, engine='E1', effective_mode='fixture-m0',
                   resource_policy={RESOURCE!r}, run_id=run_id)
print(json.dumps(observation))
""")
    shutil.copyfile(args.native, native)
    manifest_path = root / "registration.json"
    save(manifest_path, dict(schema="if4-registration-v1", scope="fixture-diagnostic", binding=record(root, binding),
                            canonical=record(root, workload), plan_sha256=sha(plan), checker_sha256=sha(checker),
                            ledger_sha256=sha(ledger_tool), transports=transports, reference=record(root, reference),
                            digest_version=VERSION, resource_policy=RESOURCE,
                            engines={
                                "E1": dict(artifact=record(root, fake), kind="fixture-generator", mode="fixture-m0",
                                           source_commit="fixture-only", source_tree="fixture-only"),
                                "E2": dict(artifact=record(root, native), kind="native", mode=E2_MODE,
                                           source_commit=args.commit, source_tree=args.tree)}))
    manifest, layout, _, slots, _ = registration(root, manifest_path, sha(manifest_path), CASE, plan, checker, ledger_tool)
    journal, inventory = root / "ledger.jsonl", root / "executions.json"
    receipts = {}
    for i, (slot, planned) in enumerate(slots.items(), 1):
        engine, rep = planned.engine, planned.repetition
        run_id = f"a1s01-{i:04d}"
        transport = ("json", "raw", "managed")[(rep - 1) % 3] if engine == "E2" else "json"
        attempt = root / run_id
        receipt = run_slot(root, attempt, manifest, layout, slots, slot, 1, run_id, transport)
        rec = attempt / "receipt.json"
        save(rec, receipt)
        receipts[slot] = record(root, rec)
        with chdir(root):
            run(attempt, "ledger-append", [sys.executable, "-B", ledger_tool, "append-from-if4",
                                           "--if4", receipt["result"]["path"], "--file", journal,
                                           "--plan", plan, "--run-id", run_id, "--session", "a1s01", "--account", "fixture",
                                           "--attempt", "1", "--repetition", rep, "--case-id", CASE, "--engine", engine,
                                           "--exit-code", "0", "--source-commit", receipt["source_commit"],
                                           "--binary-sha256", receipt["binary_sha256"]])
    save(inventory, dict(schema="if4-execution-inventory-v1", registration_sha256=sha(manifest_path), case_id=CASE,
                         attempt=1, records=receipts))
    return checker, ledger_tool, plan, manifest_path, journal, inventory, work, binding


def qualification_controls(root, command, manifest, journal, inventory):
    base_inventory = json.loads(inventory.read_text())
    base_manifest = json.loads(manifest.read_text())
    base_rows = read_lines(journal)
    e2 = next(r for r in base_rows if r["engine"] == "E2")
    slot = e2["slot_key"]
    base_receipt = json.loads((root / base_inventory["records"][slot]["path"]).read_text())
    base_obs = json.loads((root / base_receipt["observation"]["path"]).read_text())
    negatives = {}

    def args_with(**changes):
        cmd = list(command)
        for flag, value in changes.items():
            option = "--" + flag.replace("_", "-")
            i = cmd.index(option)
            cmd[i + 1] = value
        return cmd

    def reject(name, cmd, reason):
        result = run(root, name, cmd, 1)
        assert reason in result.stderr, (name, reason, result.stderr)
        negatives[name] = cmd

    def new_inventory(name, content):
        dest = root / f"{name}-executions.json"
        save(dest, content)
        return args_with(executions=dest, executions_sha256=sha(dest))

    def changed_manifest(name, obj, allow_new_pin=True):
        dest = root / f"{name}-registration.json"
        save(dest, obj)
        return args_with(manifest=dest, manifest_sha256=sha(dest) if allow_new_pin else sha(manifest))

    def changed_receipt(name, rec):
        dest = root / f"{name}-receipt.json"
        save(dest, rec)
        obj = copy.deepcopy(base_inventory)
        obj["records"][slot] = record(root, dest)
        return new_inventory(name, obj)

    def changed_rows(name, rows, cmd=command):
        path = root / f"{name}-ledger.jsonl"
        write_lines(path, rows)
        cmd = list(cmd)
        cmd[cmd.index("--ledger") + 1] = path
        return cmd

    reject("A06", args_with(case=CASE.replace("if3fixture", "unregistered")), "CASE_NOT_REGISTERED")
    reject("B15", command[:-2], "MISSING_PROVENANCE_PIN")
    other_stage = root / "C02-stage"
    shutil.copytree(root / base_receipt["stage"], other_stage)
    swapped = other_stage / "engine"
    swapped.chmod(0o700)
    shutil.copyfile(root / base_manifest["engines"]["E1"]["artifact"]["path"], swapped)
    invocation = json.loads((root / base_receipt["invocation"]["path"]).read_text())
    old_stage = root / base_receipt["stage"]
    invocation["command"] = [x.replace(str(old_stage) + "/", str(other_stage) + "/") for x in invocation["command"]]
    invocation_path = root / "C02-invocation.json"
    save(invocation_path, invocation)
    reject("C02", changed_receipt("C02", dict(base_receipt, stage=other_stage.name,
                                             invocation=record(root, invocation_path))), "EXECUTED_BINARY_HASH")
    for name, key, altered, reason in (
        ("C03", "binary_sha256", "e" * 64, "BINARY_IDENTITY"),
        ("C04", "engine", "E1", "ENGINE_IDENTITY"),
        ("C09", "source_commit", "e" * 40, "SOURCE_IDENTITY"),
        ("C10", "attempt", 2, "ATTEMPT_IDENTITY"),
        ("D03", "repetition", e2["repetition"] % 5 + 1, "REPETITION_IDENTITY"),
        ("D09", "binding_sha256", "e" * 64, "BINDING_IDENTITY"),
    ):
        reject(name, changed_receipt(name, dict(base_receipt, **{key: altered})), reason)
    for name, field, value in (
        ("P-query", "query", "diamond"), ("P-dataset", "dataset", "other"),
        ("P-stream", "stream_sha256", "e" * 64), ("B11", "namespace", "fixture:other"),
        ("C05", "effective_mode", "m2/legacy/none/legacy"), ("C06", "effective_mode", "fallback-cap"),
        ("C07", "digest_version", "wrong-digest"),
    ):
        path = root / f"{name}-observation.json"
        save(path, dict(base_obs, **{field: value}))
        reject(name, changed_receipt(name, dict(base_receipt, observation=record(root, path))),
               f"OBSERVATION_MISMATCH:{field}")
    path = root / "C08-observation.json"
    save(path, {key: val for key, val in base_obs.items() if key != "digest_version"})
    reject("C08", changed_receipt("C08", dict(base_receipt, observation=record(root, path))), "OBSERVATION_FIELDS")
    reject("C11", changed_receipt("C11", dict(base_receipt, result=dict(base_receipt["result"], sha256="e" * 64))),
           "ARTIFACT_HASH_MISMATCH")
    for name, modify, reason in (
        ("D01", lambda rs: rs + [rs[0]], "LEDGER_SLOT_INVENTORY"),
        ("D02", lambda rs: [dict(rs[0], slot_key="unexpected"), *rs[1:]], "LEDGER_SLOT_INVENTORY"),
        ("D04", lambda rs: [dict(rs[0], limits=dict(step_limit=1)), *rs[1:]], "LIMITS_MISMATCH"),
        ("D05", lambda rs: [dict(rs[0], steps_done=2), *rs[1:]], "LEDGER_SUMMARY_MISMATCH:steps_done"),
        ("D06", lambda rs: rs[:-1], "LEDGER_SLOT_INVENTORY"),
    ):
        reject(name, changed_rows(name, modify(base_rows)), reason)

    def redeliver(name, transform, expected_exit, reason=None):
        original = root / base_receipt["result"]["path"]
        dest = root / name
        dest.mkdir()
        path = dest / original.name
        *steps, summary = read_lines(original)
        write_lines(path, transform(steps, summary))
        invocation = json.loads((root / base_receipt["invocation"]["path"]).read_text())
        invocation["command"] = [str(path) if arg == str(original) else arg for arg in invocation["command"]]
        invocation_path = dest / "invocation.json"
        save(invocation_path, invocation)
        rec = dict(base_receipt, result=record(root, path), invocation=record(root, invocation_path))
        rows = copy.deepcopy(base_rows)
        next(r for r in rows if r["slot_key"] == slot).update(
            result_file=rec["result"]["path"], result_sha256=rec["result"]["sha256"])
        cmd = changed_rows(name, rows, changed_receipt(name, rec))
        if reason:
            reject(name, cmd, reason)
        else:
            result = run(root, name, cmd, expected_exit)
            result = json.loads(result.stdout)
            assert result["complete_run"] and result["provenance_verified"] and not result["digest_parity"]

    redeliver("D07-complete-incorrect", lambda s, t: [dict(s[0], digest=dict(s[0]["digest"], xor_h2="0" * 16)),
                                                    *s[1:], t], 2)

    def prefix(steps, summary):
        last = steps.pop()
        return [*steps, dict(summary, steps_done=len(steps), status="STEP_LIMIT",
                             t_stream_ns=summary["t_stream_ns"] - last["t_step_ns"],
                             limits=dict(summary["limits"], step_limit=len(steps)))]

    redeliver("D08-prefix", prefix, 1, "RESULT_STEP_COUNT")
    inv = copy.deepcopy(base_inventory)
    inv["records"].pop(slot)
    reject("D10-missing-sidecar-slot", new_inventory("D10-missing-sidecar-slot", inv), "EXECUTION_SLOT_INVENTORY")
    reformatted = root / "E01-reformatted.json"
    reformatted.write_bytes(manifest.read_bytes() + b" ")
    reject("E01-reformatted", args_with(manifest=reformatted), "UNPINNED_MANIFEST")
    bad_transport = copy.deepcopy(base_manifest)
    raw = bad_transport["transports"]["raw"]
    changed_input = root / "B14-stream.update"
    original_input = root / raw["inputs"]["stream"]
    changed_input.write_bytes(original_input.read_bytes() + b"\n")
    raw["files"][changed_input.name] = raw["files"].pop(raw["inputs"]["stream"])
    raw["inputs"]["stream"] = changed_input.name
    reject("B14", changed_manifest("B14", bad_transport), "ARTIFACT_HASH_MISMATCH")
    reject("E01", changed_manifest("E01", dict(base_manifest, scope="official"), False), "UNPINNED_MANIFEST")
    reject("E02", changed_manifest("E02", dict(base_manifest, digest_version="wrong"), False), "UNPINNED_MANIFEST")
    reject("E03", changed_manifest("E03", {k: v for k, v in base_manifest.items() if k != "binding"}), "MANIFEST_FIELDS")
    reject("E04", changed_manifest("E04", dict(base_manifest, transports=[])), "TRANSPORT_REGISTRATION")
    reject("E05", changed_manifest("E05", dict(base_manifest, schema="if4-registration-v99")), "MANIFEST_SCHEMA")
    reject("E06", changed_manifest("E06", dict(base_manifest, scope="official")), "UNAPPROVED_SCOPE")
    reject("E07-RAM", changed_manifest("E07-RAM", dict(base_manifest, resource_policy="rlimit-as")), "UNAPPROVED_RESOURCE_POLICY")
    reject("E07-time", changed_manifest("E07-time", dict(base_manifest, resource_policy="process-wall-time")), "UNAPPROVED_RESOURCE_POLICY")
    oldref = json.loads((root / base_manifest["reference"]["path"]).read_text())
    ref = root / "E08-bad-reference.json"
    save(ref, dict(oldref, binding_sha256="e" * 64))
    reject("E08", changed_manifest("E08", dict(base_manifest, reference=record(root, ref))),
           "REFERENCE_QUALIFICATION_MISSING")
    engines = copy.deepcopy(base_manifest["engines"])
    engines["E1"]["kind"] = "real"
    reject("C12", changed_manifest("C12", dict(base_manifest, engines=engines)), "E1_FIXTURE_SCOPE")
    reject("E09", changed_manifest("E09", {k: v for k, v in base_manifest.items() if k != "resource_policy"}),
           "MANIFEST_FIELDS")
    official = run(root, "official", args_with(scope="official"), 1)
    blocked = json.loads(official.stdout)
    assert not blocked["official_measurement_authorized"] and len(blocked["blocked"]) == 9
    return negatives


def mutations(root, command, negatives):
    include, guard = (HERE / k for k in ("if4_provenance.py", "qualify_if4_pair.py"))
    control = guard.read_text()
    for name, marker, change, target in (
        ("P_IGNORE_QUERY_ID", "for field, value in expected.items():", 'if field == "query": continue', "P-query"),
        ("P_IGNORE_DATASET_ID", "for field, value in expected.items():", 'if field == "dataset": continue', "P-dataset"),
        ("P_IGNORE_STREAM_HASH", "for field, value in expected.items():", 'if field == "stream_sha256": continue', "P-stream"),
        ("P_IGNORE_INPUT_NAMESPACE", "for field, value in expected.items():", 'if field == "namespace": continue', "B11"),
        ("P_IGNORE_DIGEST_VERSION", "for field, value in expected.items():", 'if field == "digest_version": continue', "C07"),
        ("P_IGNORE_BINARY_HASH", 'require(sha(stage / "engine") == rec["binary_sha256"], "EXECUTED_BINARY_HASH")',
         "pass", "C02"),
        ("P_ACCEPT_MISSING_PARTITION_OR_SLOT",
         'len(rows) == len(slots) and {r.get("slot_key") for r in rows} == set(slots)',
         'bool(rows) and {r.get("slot_key") for r in rows} <= set(slots)', "D06"),
        ("P_ACCEPT_UNPINNED_MANIFEST", 'hashlib.sha256(raw).hexdigest() == expected',
         'reason == "UNPINNED_MANIFEST" or hashlib.sha256(raw).hexdigest() == expected', "E01-reformatted"),
    ):
        directory = root / name
        directory.mkdir()
        is_pin = name == "P_ACCEPT_UNPINNED_MANIFEST"
        source = include.read_text() if is_pin else control
        if marker.startswith("for "):
            variant = source.replace(marker, marker + "\n        " + change, 1)
        else:
            variant = source.replace(marker, change, 1)
        assert variant != source
        path = directory / guard.name
        path.write_text(control if is_pin else variant)
        (directory / include.name).write_text(variant if is_pin else include.read_text())
        (directory / "mutation.diff").write_text("".join(difflib.unified_diff(
            source.splitlines(keepends=True), variant.splitlines(keepends=True), include.name if is_pin else guard.name, name)))
        for label, params in (("matched-positive", command), ("target-incorrectly-admitted", negatives[target])):
            argv = [path if arg == guard else arg for arg in params]
            result = run(directory, label, argv)
            assert json.loads(result.stdout)["provenance_verified"]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("native", "handoff", "evidence"):
        p.add_argument("--" + key, type=lambda s: Path(s).resolve(), required=True)
    for key in ("commit", "tree"):
        p.add_argument("--" + key, required=True)
    args = p.parse_args()
    checker, ledger_tool, plan, manifest, journal, inventory, work, binding = prepare(args)
    root = args.evidence
    command = [sys.executable, "-B", HERE / "qualify_if4_pair.py", "--scope", "provenance",
               "--case", CASE, "--total", len(work["updates"]), "--root", root, "--plan", plan,
               "--checker", checker, "--ledger-tool", ledger_tool, "--ledger", journal,
               "--manifest", manifest, "--manifest-sha256", sha(manifest),
               "--executions", inventory, "--executions-sha256", sha(inventory)]
    run(root, "positive", command)
    run(root, "original-ledger", [sys.executable, "-B", ledger_tool, "verify", "--ledger", journal,
                                 "--root", root, "--out-verdicts", root / "verdict.jsonl"])
    assert read_lines(root / "verdict.jsonl")[0]["status"] == "CORRECT"
    native_controls(root, args.native, work, binding)
    negatives = qualification_controls(root, command, manifest, journal, inventory)
    mutations(root, command, negatives)


if __name__ == "__main__":
    main()
