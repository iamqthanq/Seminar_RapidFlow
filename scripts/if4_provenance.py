"""Hash-pinned IF4 diagnostic registration and controlled fixture execution."""
import csv
from dataclasses import dataclass
import hashlib
import io
import json
from pathlib import Path
import re
import shutil
import struct
import subprocess
import time

VERSION = "if3-siphash24-le-v1"
RESOURCE = "native-full-uncapped"
E2_MODE = "m2/dm-b/none/legacy"
LIMITS = dict(step_limit=None, ram_limit_bytes=None, time_limit_s=None)
HASH = re.compile(r"[a-f0-9]{64}")
CASE = re.compile(r"([A-Za-z0-9_-]+?)__([A-Za-z0-9_-]+?)__k(0|[1-9][0-9]*)")
ID = re.compile(r"[a-zA-Z0-9_-]+")


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def pinned(path, expected, reason):
    require(type(expected) is str and HASH.fullmatch(expected), reason)
    raw = path.read_bytes()
    require(hashlib.sha256(raw).hexdigest() == expected, reason)
    return raw


def decode(raw):
    def unique(pairs):
        result = dict(pairs)
        require(len(result) == len(pairs), "DUPLICATE_JSON_KEY")
        return result

    def bad_number(_):
        raise ValueError("INVALID_JSON_NUMBER")

    return json.loads(raw, object_pairs_hook=unique, parse_constant=bad_number)


def object_fields(obj, fields, reason="INVALID_FIELDS"):
    require(type(obj) is dict and set(obj) == set(fields.split()), reason)


def subpath(root, rel):
    require(type(rel) is str and bool(rel) and not Path(rel).is_absolute() and
            Path(rel).as_posix() == rel and ".." not in Path(rel).parts, "INVALID_ARTIFACT_PATH")
    path = root / rel
    require(path.resolve().is_relative_to(root.resolve()), "ARTIFACT_PATH_ESCAPE")
    return path


def text(value):
    return type(value) is str and bool(value)


def integer(value, minimum=0):
    return type(value) is int and value >= minimum


def artifact(root, record):
    object_fields(record, "path sha256")
    path = subpath(root, record["path"])
    require(type(record["sha256"]) is str and HASH.fullmatch(record["sha256"]) and
            sha(path) == record["sha256"], "ARTIFACT_HASH_MISMATCH")
    return path


def num(value):
    return struct.pack("<Q", value)


def signed(value):
    require(type(value) is int and -(1 << 63) <= value < (1 << 63), "INVALID_SIGNED_ID_OR_LABEL")
    return struct.pack("<q", value)


def label(value):
    if type(value) is int:
        return b"i" + signed(value)
    require(type(value) is str, "INVALID_TYPED_LABEL")
    data = value.encode("utf-8")
    return b"s" + num(len(data)) + data


def graph_identity(graph):
    vertices = sorted((r["id"], r["label"]) for r in graph["vertices"])
    edges = sorted((min(r["u"], r["v"]), max(r["u"], r["v"]), r["label"]) for r in graph["edges"])
    ids = {u for u, _ in vertices}
    require(len(ids) == len(vertices), "DUPLICATE_VERTEX")
    require(all(u in ids and v in ids and u != v for u, v, _ in edges), "INVALID_GRAPH_EDGE")
    require(len({(u, v) for u, v, _ in edges}) == len(edges), "DUPLICATE_EDGE")
    digest = hashlib.sha256(b"IF4G1" + num(len(vertices)))
    for u, value in vertices:
        digest.update(signed(u) + label(value))
    digest.update(num(len(edges)))
    for u, v, value in edges:
        digest.update(signed(u) + signed(v) + label(value))
    return digest.hexdigest()


def binding_for(case, namespace, work):
    match = CASE.fullmatch(case)
    require(match and integer(work["k"]) and int(match[3]) == work["k"], "CASE_IDENTITY_MISMATCH")
    coord = sorted(v["id"] for v in work["query"]["vertices"])
    stream = work["updates"]
    stream_hash = hashlib.sha256(b"IF4U1" + num(len(stream)))
    for u in stream:
        require(u["op"] in ("+", "-"), "INVALID_UPDATE_OPERATION")
        stream_hash.update(u["op"].encode("ascii") + signed(u["u"]) + signed(u["v"]) + label(u["label"]))
    return dict(schema="if4-case-binding-v1", case_id=case, dataset=match[1], query=match[2], k=work["k"],
                namespace=namespace, updates=len(stream), graph_sha256=graph_identity(work["initial_graph"]),
                query_sha256=graph_identity(work["query"]),
                coordinates_sha256=hashlib.sha256(b"IF4C1" + num(len(coord)) + b"".join(map(signed, coord))).hexdigest(),
                stream_sha256=stream_hash.hexdigest())


@dataclass(frozen=True)
class PlannedSlot:
    engine: str
    repetition: int
    experiment_id: str
    position: int
    account: str


def plan_slots(raw, case):
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8"), newline=""))
    fields = ("case_id", "engine", "repetition", "slot_key", "experiment_id",
              "order_in_pair", "position_in_case", "kaggle_account")
    require(reader.fieldnames and set(fields) <= set(reader.fieldnames) and
            len(reader.fieldnames) == len(set(reader.fieldnames)), "PLAN_SCHEMA")
    slots = {}
    for row in reader:
        require(None not in row and all(type(row[key]) is str for key in fields), "PLAN_SCHEMA")
        if row["case_id"] != case:
            continue
        engine, repetition, key = row["engine"], row["repetition"], row["slot_key"]
        require(engine in ("E1", "E2") and repetition in "12345" and len(repetition) == 1 and
                key == f"{case}_rep{repetition}_{engine}" and key not in slots, "PLAN_SLOT_IDENTITY")
        rep = int(repetition)
        first = "E1" if rep % 2 else "E2"
        order_in_pair = 1 if engine == first else 2
        position = (rep - 1) * 2 + order_in_pair
        require(row["order_in_pair"] == str(order_in_pair) and row["position_in_case"] == str(position),
                "PLAN_ABBA_ORDER")
        require(text(row["experiment_id"]), "PLAN_EXPERIMENT")
        slots[key] = PlannedSlot(engine, rep, row["experiment_id"], position, row["kaggle_account"])
    require(len(slots) == 10, "PLAN_SLOT_INVENTORY")
    require(len({slot.experiment_id for slot in slots.values()}) == 1, "PLAN_EXPERIMENT")
    return slots


def registration(root, manifest_path, pin, case, plan, checker, ledger_tool):
    manifest = decode(pinned(manifest_path, pin, "UNPINNED_MANIFEST"))
    object_fields(manifest, "schema scope binding canonical plan_sha256 checker_sha256 ledger_sha256 "
                             "transports engines reference digest_version resource_policy", "MANIFEST_FIELDS")
    require(manifest["schema"] == "if4-registration-v1", "MANIFEST_SCHEMA")
    require(manifest["scope"] == "fixture-diagnostic", "UNAPPROVED_SCOPE")
    require(manifest["digest_version"] == VERSION, "DIGEST_VERSION")
    require(manifest["resource_policy"] == RESOURCE, "UNAPPROVED_RESOURCE_POLICY")
    layout = decode(artifact(root, manifest["binding"]).read_bytes())
    work = decode(artifact(root, manifest["canonical"]).read_bytes())
    require(type(layout) is dict and layout.get("case_id") == case, "CASE_NOT_REGISTERED")
    require(text(layout.get("namespace")) and layout["namespace"].startswith("fixture:"), "NAMESPACE_SCOPE")
    require(layout == binding_for(case, layout["namespace"], work), "SEMANTIC_REGISTRATION_MISMATCH")
    slots = plan_slots(pinned(plan, manifest["plan_sha256"], "PLAN_HASH_MISMATCH"), case)
    pinned(checker, manifest["checker_sha256"], "CHECKER_HASH_MISMATCH")
    pinned(ledger_tool, manifest["ledger_sha256"], "LEDGER_TOOL_HASH_MISMATCH")
    reference = decode(artifact(root, manifest["reference"]).read_bytes())
    object_fields(reference, "schema binding_sha256 steps")
    require(reference["schema"] == "if4-m0-reference-v1" and
            reference["binding_sha256"] == manifest["binding"]["sha256"] and
            type(reference["steps"]) is list and len(reference["steps"]) == layout["updates"] > 0,
            "REFERENCE_QUALIFICATION_MISSING")
    for step in reference["steps"]:
        object_fields(step, "n_entered n_exited digest", "REFERENCE_STEP_FIELDS")
        digest = step["digest"]
        object_fields(digest, "count sum_h1 xor_h2", "REFERENCE_DIGEST_FIELDS")
        require(all(integer(step[k]) for k in ("n_entered", "n_exited")) and integer(digest["count"]) and
                digest["count"] == step["n_entered"] + step["n_exited"] < 1 << 64 and
                all(type(digest[k]) is str and re.fullmatch(r"[a-f0-9]{16}", digest[k])
                    for k in ("sum_h1", "xor_h2")), "REFERENCE_DIGEST_VALUE")
    object_fields(manifest["engines"], "E1 E2")
    for engine, worker in manifest["engines"].items():
        object_fields(worker, "artifact kind mode source_commit source_tree")
        artifact(root, worker["artifact"])
        if engine == "E1":
            require(worker["kind"] == "fixture-generator" and worker["mode"] == "fixture-m0" and
                    worker["source_commit"] == worker["source_tree"] == "fixture-only", "E1_FIXTURE_SCOPE")
        else:
            require(worker["kind"] == "native" and worker["mode"] == E2_MODE and
                    all(type(worker[f]) is str and re.fullmatch(r"[a-f0-9]{40}", worker[f])
                        for f in ("source_commit", "source_tree")), "E2_ENGINE_REGISTRATION")
    require(type(manifest["transports"]) is dict and bool(manifest["transports"]), "TRANSPORT_REGISTRATION")
    for name, transport in manifest["transports"].items():
        require(name in ("json", "raw", "managed"), "TRANSPORT_NAME")
        object_fields(transport, "files inputs")
        needed = {"json": {"workload"}, "raw": {"data", "query", "stream"}, "managed": {"manifest"}}[name]
        require(type(transport["inputs"]) is dict and set(transport["inputs"]) == needed, "TRANSPORT_INPUTS")
        require(type(transport["files"]) is dict and set(transport["inputs"].values()) <= set(transport["files"]),
                "TRANSPORT_INVENTORY")
        for path, digest in transport["files"].items():
            artifact(root, dict(path=path, sha256=digest))
    return manifest, layout, work, slots, reference


def expected_observation(manifest, binding, engine, run_id):
    return dict(binding, binding_sha256=manifest["binding"]["sha256"], digest_version=manifest["digest_version"],
                engine=engine, effective_mode=manifest["engines"][engine]["mode"],
                resource_policy=manifest["resource_policy"], run_id=run_id)


def save(path, payload):
    with path.open("x", encoding="utf-8") as file:
        json.dump(payload, file, sort_keys=True, ensure_ascii=False)
        file.write("\n")


def slot_command(stage, report, manifest, binding, engine, run_id, transport_name):
    registered = manifest["transports"][transport_name]
    binary = stage / "engine"
    inputs = {k: stage / "input" / path for k, path in registered["inputs"].items()}
    if engine == "E1":
        # This registered fixture generator accepts the same semantic input envelope.
        require(transport_name == "json", "FIXTURE_TRANSPORT")
        command = [binary, inputs["workload"], stage / "binding.json", report, run_id]
    else:
        command = [binary, "--engine", "m2", "--anchor-mode", "dm-b", "--resource-policy", "full",
                   "--if4-run-id", run_id, "--if4-case-id", binding["case_id"], "--output", report,
                   "--if4-binding", stage / "binding.json", "--if4-binding-sha256", manifest["binding"]["sha256"]]
        flags = {"workload": "--workload", "manifest": "--manifest", "data": "-d", "query": "-q", "stream": "-u"}
        for name, path in sorted(inputs.items()):
            command.extend((flags[name], path))
        if transport_name == "raw":
            command.extend(("-k", str(binding["k"])))
    return list(map(str, command))


def run_slot(root, dest, manifest, binding, slots, slot, attempt, run_id, transport_name):
    """Run approved, already-validated diagnostic registration; return a supervisor record."""
    require(integer(attempt, 1) and type(run_id) is str and ID.fullmatch(run_id), "INVALID_RUN_ID")
    engine, repetition = slots[slot].engine, slots[slot].repetition
    worker = manifest["engines"][engine]
    registered = manifest["transports"][transport_name]
    dest.mkdir(mode=0o700)
    stage = dest / "stage"
    stage.mkdir(mode=0o700)
    staged = {"engine": worker["artifact"], "binding.json": manifest["binding"]}
    staged.update({f"input/{path}": dict(path=path, sha256=digest) for path, digest in registered["files"].items()})
    for relative, spec in staged.items():
        target = stage / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(artifact(root, spec), target)
        target.chmod(0o500 if relative == "engine" else 0o400)
        require(sha(target) == spec["sha256"], "STAGED_ARTIFACT_MISMATCH")
    report = dest / f"{run_id}.run.jsonl"
    observation = expected_observation(manifest, binding, engine, run_id)
    command = slot_command(stage, report, manifest, binding, engine, run_id, transport_name)
    start = time.monotonic_ns()
    result = subprocess.run(command, capture_output=True, timeout=30)
    elapsed = time.monotonic_ns() - start
    stdout, stderr = dest / "stdout", dest / "stderr"
    stdout.write_bytes(result.stdout)
    stderr.write_bytes(result.stderr)
    attempt_log = dest / "attempt.json"
    save(attempt_log, {"command": list(map(str, command)), "exit": result.returncode,
                       "elapsed_ns": elapsed, "slot": slot, "run_id": run_id, "attempt": attempt,
                       "resource_policy": manifest["resource_policy"], "transport": transport_name})
    for relative, spec in staged.items():
        require(sha(stage / relative) == spec["sha256"], "POST_LAUNCH_ARTIFACT_MISMATCH")
    require(result.returncode == 0 and decode(result.stdout) == observation, "EXECUTION_OBSERVATION_MISMATCH")
    rel = lambda p: str(p.relative_to(root))
    return dict(schema="if4-execution-v1", slot=slot, attempt=attempt, repetition=repetition, engine=engine,
                run_id=run_id, exit=0, transport=transport_name, stage=rel(stage),
                source_commit=worker["source_commit"], source_tree=worker["source_tree"],
                binary_sha256=worker["artifact"]["sha256"], binding_sha256=manifest["binding"]["sha256"],
                invocation=dict(path=rel(attempt_log), sha256=sha(attempt_log)),
                observation=dict(path=rel(stdout), sha256=sha(stdout)), result=dict(path=rel(report), sha256=sha(report)))
