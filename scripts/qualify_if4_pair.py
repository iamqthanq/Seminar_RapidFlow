#!/usr/bin/env python3
"""Require complete IF-4 v2 results before giving an IF-5 verdict full-run scope."""
import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys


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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("checker", "ledger", "root", "plan"):
        parser.add_argument(f"--{flag}", required=True, type=Path)
    parser.add_argument("--case", required=True)
    parser.add_argument("--total", required=True, type=int)
    parser.add_argument("--attempt", default=1, type=int)
    args = parser.parse_args()
    if args.total <= 0:
        parser.error("expected a nonempty full-run workload")
    try:
        qualify(args.checker, args.ledger, args.root, args.plan, args.case, args.attempt, args.total)
    except (ValueError, OSError, KeyError, subprocess.CalledProcessError) as error:
        print(f"BLOCKED_FULL_RUN_QUALIFICATION: {error}", file=sys.stderr)
        return 1
    print("IF4_COMPLETE_RUN_QUALIFIED: schema, plan and complete result files verified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
