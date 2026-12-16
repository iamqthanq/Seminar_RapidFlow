#!/usr/bin/env python3
"""Focused resource, admission, fault and compiled mutation checks for RF60."""
import argparse
import json
import os
from pathlib import Path
from unittest.mock import patch

from check_rtt05_native_trace import boundary, trace_rows, verify
from verify_dm_b import execute
from verify_if3 import check_steps
from verify_native_graph_input import m0_steps, save, sha
from verify_if3_transactions import check_rejected, rollback_workload


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("observer", "release", "output"):
        p.add_argument(key, type=Path)
    p.add_argument("--mutants", type=Path)
    p.add_argument("--mutation-workload", type=Path)
    a = p.parse_args()
    a.output.mkdir()
    work = boundary(3, False)
    workload = a.output / "triangle.json"
    save(workload, work)
    ledger = (a.output/"results.jsonl").open("w")
    binaries = {p: sha(p) for p in (a.observer, a.release)}

    def run(binary, name, flags=(), env=None, inp=workload):
        common = ["--workload", inp, "--engine", "m2", "--anchor-mode", "dm-b",
                  "--frontier-order", "order-c", "--resource-policy", "full",
                  "--candidate-validation", "fused"]
        with patch.dict(os.environ, env or {}):
            rc, report = execute(a.output, binary, name, [*common, *flags], binaries[binary])
        ledger.write(json.dumps(dict(case=name, rc=rc, env=env, sha256=sha(inp)))+"\n")
        ledger.flush()
        return rc, report

    truth = m0_steps(work)
    for profile in (False, True):
        flags = ["--if3-digest", *(["--profile"] if profile else [])]
        for limit in (0, 1, 3, 4, 12, 13, 14, (1 << 64) - 1):
            name = f"budget-{profile}-{limit}"
            rc, report = run(a.observer, name, flags, {"RF60_TEST_LIMIT": str(limit)})
            stats = report["candidate_validation"]
            if limit < 13:
                assert rc and report["error_category"] == "WORK_BUDGET_EXCEEDED", (rc, report)
                assert stats["work_exhausted_steps"] == 1
                assert stats["work_units"] == min(limit, 4)
                assert stats["reserved_units"] == stats["applied_units"] == stats["undone_units"] == 0
                assert report["steps"][0]["commit_status"] != "COMMITTED"
                assert "if3" not in report["steps"][0]
                assert report["steps"][1]["status"] == "UNATTEMPTED"
                assert not report["steps"][0]["entered_tuples"] and not report["steps"][0]["exited_tuples"]
            else:
                assert rc == 0 and stats["work_units"] == 26
                assert stats["reserved_units"] == stats["consumed_reservation"] == 18
                assert stats["unused_reservation"] == 0
                check_steps(report, truth, name)

    rc, report = run(a.observer, "post-apply-fault", ["--if3-digest"],
                     {"RF60_TEST_ASSIGNMENT_FAULT": "1"})
    stats = report["candidate_validation"]
    assert rc and stats["reserved_units"] == 9 and stats["applied_units"] == 5
    assert stats["unused_reservation"] == 4 and stats["undone_units"] == 0
    assert not report["steps"][0]["entered_tuples"]
    assert report["steps"][0]["commit_status"] != "COMMITTED"

    invalid = {
        "if4-fixture": ["--if4-run-id", "test", "--if4-case-id", "x__K3__k0"],
        "if4-bound": ["--if4-run-id", "test", "--if4-case-id", "x__K3__k0",
                      "--if4-binding", "unused", "--if4-binding-sha256", "a"*64],
        "if4-validate": ["--validate-only", "--if4-run-id", "test", "--if4-case-id", "x__K3__k0"],
        "repeated-mode": ["--candidate-validation", "legacy"],
        "nlf": ["--nlf-mode", "static"],
        "residual": ["--nlf-mode", "residual"],
        "buffer": ["--neighbor-mode", "buffer"],
        "m1": ["--engine", "m1"],
    }
    for name, flags in invalid.items():
        rc, _ = run(a.release, name, flags)
        assert rc == 1, (name, rc)

    for deleting in (False, True):
        for fault in ("AFTER_VERTEX_ASSIGNMENT", "AFTER_MISSING_COMMITMENT", "BEFORE_PUBLISH",
                      "DURING_CALLBACK", "BETWEEN_FORWARD_REVERSE_MUTATION", "REPORT_AFTER_COMMIT"):
            if deleting and fault == "BETWEEN_FORWARD_REVERSE_MUTATION":
                # A base-edge delete goes through tombstone publication, without the split overlay fault.
                continue
            work = rollback_workload(deleting)
            name = ("delete-" if deleting else "insert-") + fault
            inp = a.output / (name + ".input.json")
            if fault == "REPORT_AFTER_COMMIT":
                work["updates"].pop()
            truth = m0_steps(dict(work, updates=work["updates"][:1] + work["updates"][-1:]))
            work["updates"][1] = dict(work["updates"][1], fault=fault)
            save(inp, work)
            rc, report = run(a.release, name, ["--continue-on-error", "--if3-digest"], inp=inp)
            step = report["steps"][1]
            if fault == "REPORT_AFTER_COMMIT":
                assert rc == 9 and step["commit_status"] == "COMMITTED" and "if3" not in step
            else:
                assert rc == 6 and step["status"] == "FAULT_INJECTED", (name, rc, step)
                discard = step["step_counters"]["discarded_emissions"]
                if fault in ("AFTER_VERTEX_ASSIGNMENT", "AFTER_MISSING_COMMITMENT"):
                    assert fault in step["error"], step
                if fault in ("DURING_CALLBACK", "BEFORE_PUBLISH"):
                    assert discard == 24
                check_rejected(report, "FAULT_INJECTED", False, discard)
                check_steps(dict(report, steps=report["steps"][::2]), truth, name)

    if a.mutants:
        inp = a.mutation_workload
        if inp is None:
            p.error("--mutants requires --mutation-workload")
        work = json.loads(inp.read_text())
        for mutant, reason in (("M02", "successor state"), ("M06", "successor state"),
                               ("M11", "restore state")):
            for role, binary in (("positive", a.observer), ("mutant", a.mutants/mutant/"native")):
                binaries[binary] = sha(binary)
                name = mutant+"-"+role
                rc, _ = run(binary, name, ["--if3-digest"], inp=inp)
                try:
                    verify(work, trace_rows(a.output / (name + ".log")))
                except AssertionError as error:
                    assert role == "mutant" and str(error) == reason, (name, rc, error)
                    ledger.write(json.dumps(dict(case=name, status="DETECTED",
                                                 expected=reason, actual=str(error)))+"\n")
                else:
                    assert role == "positive" and rc == 0, (name, rc)
    ledger.close()


if __name__ == "__main__":
    main()
