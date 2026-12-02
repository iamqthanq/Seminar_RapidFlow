#!/usr/bin/env python3
"""Separate IF-4 completeness from hash-pinned diagnostic qualification."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

from if4_provenance import (HASH, LIMITS, artifact, decode, expected_observation, integer,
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



# These are the IF-5 RUN_REQUIRED and PASS_REQUIRED fields used by complete runs.
RUN_TEXT = ("record", "run_id", "experiment_id", "slot_key", "case_id", "engine",
            "session_id", "kaggle_account", "status", "timestamp")
PASS_COUNTS = ("steps_total", "steps_done", "t_load_ns", "t_init_ns", "t_stream_ns", "peak_rss_bytes",
               "steps_with_entered", "steps_with_exited")


def ledger_field(row, field, valid):
    require(field in row, f"LEDGER_REQUIRED_FIELD_MISSING:{field}")
    require(valid(row[field]), f"LEDGER_FIELD_TYPE_MISMATCH:{field}")
    return row[field]


def ledger_integer(value):
    return type(value) is int and value >= 0


def ledger_rows(path, case, attempt):
    raw = path.read_bytes()
    require(not raw or raw.endswith(b"\n"), "LEDGER_INCOMPLETE_LINE")
    rows = []
    for line in raw.splitlines():
        require(bool(line.strip()), "LEDGER_EMPTY_LINE")
        row = decode(line)
        require(type(row) is dict and row.get("record") in ("run", "verdict"), "LEDGER_RECORD_SCHEMA")
        if row["record"] == "run":
            case_id = ledger_field(row, "case_id", text)
            row_attempt = ledger_field(row, "attempt", lambda v: integer(v, 1))
            if case_id == case and row_attempt == attempt:
                rows.append(row)
    return rows


def check_run_schema(row):
    for field in RUN_TEXT:
        ledger_field(row, field, text)
    ledger_field(row, "order_position", ledger_integer)
    ledger_field(row, "repetition", ledger_integer)
    require(re.fullmatch(r"[A-Za-z0-9_]+", row["session_id"]) and
            re.fullmatch(re.escape(row["session_id"]) + r"-[0-9]{4,}", row["run_id"]),
            "LEDGER_RUN_SCHEMA:session_id")
    require(re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", row["timestamp"]),
            "LEDGER_RUN_SCHEMA:timestamp")
    if row["attempt"] > 1:
        require(type(row.get("note")) is str and row["note"].strip(), "LEDGER_RUN_SCHEMA:note")
    for field in ("outer_wall_ns", "steps_count"):
        require(row.get(field) is None or ledger_integer(row[field]), f"LEDGER_FIELD_TYPE_MISMATCH:{field}")
    if row.get("workload_sha256") not in (None, ""):
        ledger_field(row, "workload_sha256", lambda v: type(v) is str and HASH.fullmatch(v))


def reconcile_case(row, layout):
    dataset = layout["dataset"]
    # The case vocabulary and group derivation follow the original IF-5 ledger.
    require(re.fullmatch(r"[a-z0-9]+_[a-z0-9]+", dataset) and layout["query"] in ("diamond", "k4", "k33"),
            "LEDGER_CASE_SCHEMA")
    group = {"erp": "ER_cay", "er": "ER", "ps": "PS"}.get(dataset.split("_", 1)[0])
    require(group is not None, "LEDGER_CASE_SCHEMA")
    require(row["case_id"] == layout["case_id"], "LEDGER_CASE_METADATA_MISMATCH:case_id")
    # IF-5 fills omitted derived fields. Explicit nulls or conflicts are invalid.
    for field, expected in dict(dataset=dataset, query_type=layout["query"], k=layout["k"], data_group=group).items():
        if field in row:
            ledger_field(row, field, ledger_integer if field == "k" else text)
            require(row[field] == expected, f"LEDGER_CASE_METADATA_MISMATCH:{field}")


def reconcile_plan(row, planned):
    expected = dict(experiment_id=planned.experiment_id, order_position=planned.position)
    if planned.account:
        expected["kaggle_account"] = planned.account
    for field, planned_value in expected.items():
        require(row[field] == planned_value, f"LEDGER_PLAN_METADATA_MISMATCH:{field}")


def reconcile_summary(row, summary):
    require(row["status"] == summary["status"], "LEDGER_SUMMARY_MISMATCH:status")
    for field in (*PASS_COUNTS, "n_processes"):
        value = ledger_field(row, field, ledger_integer)
        require(value == summary[field], f"LEDGER_SUMMARY_MISMATCH:{field}")
    optional = "peak_rss_max_process_bytes"
    if optional in summary or row.get(optional) is not None:
        value = ledger_field(row, optional, ledger_integer)
        require(value == summary.get(optional), f"LEDGER_SUMMARY_MISMATCH:{optional}")
    # append-from-if4 copies a nonempty summary error into failure_category.
    if summary.get("error") or row.get("failure_category") is not None:
        require(row.get("failure_category") == (summary.get("error") or None),
                "LEDGER_SUMMARY_MISMATCH:failure_category")

    limits = ledger_field(row, "limits", lambda v: type(v) is dict)
    require(set(limits) == set(LIMITS), "LIMITS_MISMATCH")
    for field, expected in LIMITS.items():
        value = limits[field]
        if value is not None:
            valid = (type(value) in (int, float) and 0 < value < float("inf")
                     if field == "time_limit_s" else integer(value, 1))
            require(valid, f"LEDGER_FIELD_TYPE_MISMATCH:limits.{field}")
        require(value is expected and summary["limits"][field] is expected, f"LEDGER_SUMMARY_MISMATCH:limits.{field}")


def check_observation(observation, expected):
    require(type(observation) is dict and set(observation) == set(expected), "OBSERVATION_FIELDS")
    for field, value in expected.items():
        require(type(observation[field]) is type(value) and observation[field] == value,
                f"OBSERVATION_MISMATCH:{field}")


def verify_slot(root, row, rec, manifest, layout, planned, attempt):
    object_fields(rec, "schema slot attempt repetition engine run_id exit transport stage source_commit "
                       "source_tree binary_sha256 binding_sha256 invocation observation result", "EXECUTION_FIELDS")
    slot = row["slot_key"]
    engine, repetition = planned.engine, planned.repetition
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
    rows = ledger_rows(args.ledger, args.case, args.attempt)
    for row in rows:
        check_run_schema(row)
    require(len(rows) == len(slots) and {r.get("slot_key") for r in rows} == set(slots), "LEDGER_SLOT_INVENTORY")
    require(len({r.get("run_id") for r in rows}) == len(rows), "REPEATED_RUN_ID")
    prior = None
    parity = reference_parity = True
    seen_stages = set()
    operations = [u["op"] for u in work["updates"]]
    for row in rows:
        receipt = decode(artifact(args.root, inventory["records"][row["slot_key"]]).read_bytes())
        planned = slots[row["slot_key"]]
        reconcile_case(row, layout)
        reconcile_plan(row, planned)
        report = verify_slot(args.root, row, receipt, manifest, layout, planned, args.attempt)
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
        reconcile_summary(row, summary)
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
