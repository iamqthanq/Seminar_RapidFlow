#!/usr/bin/env python3
"""Separate IF-4 completeness from hash-pinned diagnostic qualification."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys

from if4_provenance import (LIMITS, artifact, decode, expected_observation, integer,
                            object_fields, pinned, registration, require, sha, slot_command, subpath, text)



def qualify(checker, ledger, root, plan, case, attempt, total):
    records = [json.loads(line) for line in ledger.read_text().splitlines() if line.strip()]
    rows = [row for row in records if row.get("record") == "run" and
            (row["case_id"], row["attempt"]) == (case, attempt)]
    with plan.open(newline="") as stream:
        expected = [row["slot_key"] for row in csv.DictReader(stream) if row["case_id"] == case]
    slots = {f"{case}_rep{i}_{engine}" for i in range(1, 6) for engine in ("E1", "E2")}
    if set(expected) != slots or len(expected) != len(slots) or len(rows) != len(slots) or {
        row["slot_key"] for row in rows
    } != slots:
        raise ValueError("incomplete or repeated planned slot inventory")
    reference_limits = None
    reference_operations = None
    for row in rows:
        path = root / row["result_file"]
        if row["status"] != "PASS" or row.get("exit_code") != 0:
            raise ValueError(f"{row['run_id']}: execution did not complete successfully")
        if hashlib.sha256(path.read_bytes()).hexdigest() != row.get("result_sha256"):
            raise ValueError(f"{path}: missing or changed recorded digest")
        subprocess.run([sys.executable, "-B", checker, path], check=True, capture_output=True)
        *steps, summary = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        if (summary["schema"], summary["status"], summary["steps_total"], summary["steps_done"],
            summary["run_id"], summary["case_id"], summary["engine"]) != (
                "if4-v2", "PASS", total, total, row["run_id"], case, row["engine"]) or len(steps) != total:
            raise ValueError(f"{path}: incomplete or mismatched result summary")
        operations = [s["op"] for s in steps]
        if reference_operations is None:
            reference_operations = operations
            reference_limits = summary["limits"]
        if operations != reference_operations or summary["limits"] != reference_limits:
            raise ValueError(f"{path}: differing limits or update order")

def records(path):
    return [decode(line) for line in path.read_bytes().splitlines() if line.strip()]


def check_observation(observation, expected):
    require(type(observation) is dict and set(observation) == set(expected), "OBSERVATION_FIELDS")
    for field, value in expected.items():
        require(type(observation[field]) is type(value) and observation[field] == value,
                f"OBSERVATION_MISMATCH:{field}")


def verify_slot(root, row, rec, manifest, layout, slots, case, attempt):
    object_fields(rec, "schema slot attempt repetition engine run_id exit transport stage source_commit "
                       "source_tree binary_sha256 binding_sha256 invocation observation result", "EXECUTION_FIELDS")
    slot = row["slot_key"]
    engine, repetition = slots[slot]
    require(rec["schema"] == "if4-execution-v1", "EXECUTION_SCHEMA")
    require(rec["engine"] == row.get("engine") == engine, "ENGINE_IDENTITY")
    require(integer(rec["repetition"], 1) and integer(row.get("repetition"), 1) and
            rec["repetition"] == row["repetition"] == repetition, "REPETITION_IDENTITY")
    require(text(rec["run_id"]) and rec["run_id"] == row.get("run_id") and rec["slot"] == slot and
            integer(rec["attempt"], 1) and rec["attempt"] == attempt, "ATTEMPT_IDENTITY")
    require(type(rec["exit"]) is int and rec["exit"] == 0 and type(row.get("exit_code")) is int and
            row["exit_code"] == 0 and row.get("status") == "PASS", "INCOMPLETE_EXECUTION")
    worker = manifest["engines"][engine]
    require(rec["source_commit"] == row.get("source_commit") == worker["source_commit"] and
            rec["source_tree"] == worker["source_tree"], "SOURCE_IDENTITY")
    require(rec["binary_sha256"] == row.get("binary_sha256") == worker["artifact"]["sha256"], "BINARY_IDENTITY")
    require(rec["binding_sha256"] == manifest["binding"]["sha256"], "BINDING_IDENTITY")
    stage = subpath(root, rec["stage"])
    require(sha(stage / "engine") == rec["binary_sha256"], "EXECUTED_BINARY_HASH")
    require(sha(stage / "binding.json") == rec["binding_sha256"], "EXECUTED_BINDING_HASH")
    require(type(rec["transport"]) is str and rec["transport"] in manifest["transports"], "EXECUTED_TRANSPORT")
    if engine == "E1":
        require(rec["transport"] == "json", "FIXTURE_TRANSPORT")
    transport = manifest["transports"][rec["transport"]]
    for path, digest in transport["files"].items():
        require(sha(subpath(stage / "input", path)) == digest, "EXECUTED_INPUT_HASH")
    report = artifact(root, rec["result"])
    invocation = decode(artifact(root, rec["invocation"]).read_bytes())
    object_fields(invocation, "command exit elapsed_ns slot run_id attempt resource_policy transport", "INVOCATION_FIELDS")
    require(type(invocation["exit"]) is int and invocation["exit"] == 0 and integer(invocation["elapsed_ns"]) and
            invocation["slot"] == slot and invocation["run_id"] == rec["run_id"] and
            type(invocation["attempt"]) is int and invocation["attempt"] == attempt and invocation["resource_policy"] == manifest["resource_policy"] and
            invocation["transport"] == rec["transport"] and
            invocation["command"] == slot_command(stage, report,
                                                  manifest, layout, engine, rec["run_id"], rec["transport"]),
            "INVOCATION_IDENTITY")
    observation = decode(artifact(root, rec["observation"]).read_bytes())
    check_observation(observation, expected_observation(manifest, layout, engine, rec["run_id"]))
    require(report.resolve() == subpath(root, row["result_file"]).resolve() and
            rec["result"]["sha256"] == row.get("result_sha256"), "RESULT_IDENTITY")
    return report


def qualify_provenance(args):
    manifest, layout, work, slots, reference = registration(
        args.root, args.manifest, args.manifest_sha256, args.case, args.plan, args.checker, args.ledger_tool)
    require(args.total == layout["updates"], "EXPECTED_STEP_COUNT")
    inventory = decode(pinned(args.executions, args.executions_sha256, "UNPINNED_EXECUTIONS"))
    object_fields(inventory, "schema registration_sha256 case_id attempt records", "EXECUTION_INVENTORY_FIELDS")
    require(inventory["schema"] == "if4-execution-inventory-v1" and
            inventory["registration_sha256"] == args.manifest_sha256 and inventory["case_id"] == args.case and
            integer(inventory["attempt"], 1) and inventory["attempt"] == args.attempt, "EXECUTION_INVENTORY_IDENTITY")
    require(type(inventory["records"]) is dict and set(inventory["records"]) == set(slots), "EXECUTION_SLOT_INVENTORY")
    rows = [r for r in records(args.ledger) if r.get("record") == "run" and
            r.get("case_id") == args.case and type(r.get("attempt")) is int and r["attempt"] == args.attempt]
    require(len(rows) == len(slots) and {r.get("slot_key") for r in rows} == set(slots), "LEDGER_SLOT_INVENTORY")
    require(len({r.get("run_id") for r in rows}) == len(rows), "REPEATED_RUN_ID")
    prior = None
    parity = reference_parity = True
    seen_stages = set()
    operations = [u["op"] for u in work["updates"]]
    for row in rows:
        receipt = decode(artifact(args.root, inventory["records"][row["slot_key"]]).read_bytes())
        report = verify_slot(args.root, row, receipt, manifest, layout, slots, args.case, args.attempt)
        stage = subpath(args.root, receipt["stage"]).resolve()
        require(stage not in seen_stages, "REPEATED_EXECUTION_STAGE")
        seen_stages.add(stage)
        subprocess.run([sys.executable, "-B", args.checker, report], check=True, capture_output=True)
        parsed = records(report)
        require(len(parsed) == layout["updates"] + 1, "RESULT_STEP_COUNT")
        *steps, summary = parsed
        require((summary["schema"], summary["status"], summary["steps_total"], summary["steps_done"],
                 summary["run_id"], summary["case_id"], summary["engine"]) ==
                ("if4-v2", "PASS", layout["updates"], layout["updates"], row["run_id"], args.case, row["engine"]),
                "RESULT_SUMMARY_IDENTITY")
        require(row.get("steps_total") == row.get("steps_done") == layout["updates"], "LEDGER_STEP_COUNT")
        require(summary["limits"] == row.get("limits") == LIMITS, "LIMITS_MISMATCH")
        require([s["op"] for s in steps] == operations, "RESULT_OPERATION_ORDER")
        actual = [{k: s[k] for k in ("n_entered", "n_exited", "digest")} for s in steps]
        reference_parity &= actual == reference["steps"]
        if prior is None:
            prior = actual
        parity &= prior == actual
    return dict(scope="fixture-diagnostic", schema_compatible=True, complete_run=True, provenance_verified=True,
                digest_parity=parity, reference_digest_qualified=reference_parity, resource_qualified=False,
                official_measurement_authorized=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scope", choices=("diagnostic", "provenance", "official"), default="diagnostic")
    # No official admission path exists until owners supply and verify the external prerequisites.
    for flag in ("checker", "ledger", "root", "plan", "ledger-tool", "manifest", "executions"):
        parser.add_argument(f"--{flag}", type=Path)
    for flag in ("case", "manifest-sha256", "executions-sha256"):
        parser.add_argument(f"--{flag}")
    parser.add_argument("--total", type=int)
    parser.add_argument("--attempt", default=1, type=int)
    args = parser.parse_args()
    if args.scope == "official":
        print(json.dumps({"scope": "official", "official_measurement_authorized": False,
                          "blocked": ["REAL_E1_E2_PAIR_VERIFIED", "IF2_NAMESPACE_VERIFIED",
                                      "CASE_MANIFEST_APPROVED", "ENGINE_ARTIFACTS_APPROVED",
                                      "DIGEST_VERSION_VERIFIED", "REFERENCE_QUALIFICATION_COMPLETE",
                                      "RESOURCE_POLICY_APPROVED", "RESOURCE_ENFORCEMENT_VERIFIED",
                                      "MANAGER_AUTHORIZATION_PRESENT"]}, sort_keys=True))
        return 1
    if not args.total or args.total < 0 or args.attempt < 1 or not all(
            getattr(args, k) for k in ("checker", "ledger", "root", "plan", "case")):
        parser.error("checker, ledger, root, plan, case, positive total and attempt are required")
    try:
        if args.scope == "provenance":
            require(all(getattr(args, k) for k in ("ledger_tool", "manifest", "executions",
                                                   "manifest_sha256", "executions_sha256")), "MISSING_PROVENANCE_PIN")
            verdict = qualify_provenance(args)
            print(json.dumps(verdict, sort_keys=True))
            return 0 if verdict["digest_parity"] and verdict["reference_digest_qualified"] else 2
        qualify(args.checker, args.ledger, args.root, args.plan, args.case, args.attempt, args.total)
    except (ValueError, OSError, KeyError, TypeError, AttributeError, subprocess.CalledProcessError) as error:
        print(f"BLOCKED_QUALIFICATION: {error}", file=sys.stderr)
        return 1
    print("COMPLETE_DIAGNOSTIC_ONLY: schema, plan and complete result files verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
