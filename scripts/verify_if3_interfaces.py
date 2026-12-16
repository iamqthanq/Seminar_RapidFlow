#!/usr/bin/env python3
"""IF-4 and IF-5 fixture checks using the unchanged external handoff tools."""
import argparse
import copy
import csv
import json
from pathlib import Path
import subprocess
import sys

from qualify_if4_pair import qualify
from verify_dm_b import ROOT, fixture
from verify_native_graph_controls import convert
from verify_native_graph_input import m0_steps, raw_args, save

sys.path.insert(0, str(ROOT / "shared/if3/tests"))
from reference import summarize

CASE = "er_if3fixture__k4__k0"


def run(dest, name, argv, expected=0):
    dest.mkdir(exist_ok=True, parents=True)
    command = list(map(str, argv))
    p = subprocess.run(command, capture_output=True, text=True, timeout=30)
    save(dest / f"{name}.attempt.json", {"command": command, "exit": p.returncode,
                                        "stdout": p.stdout, "stderr": p.stderr})
    if expected == "nonzero":
        assert p.returncode != 0, (name, p.stdout, p.stderr)
    else:
        assert p.returncode == expected, (name, p.stdout, p.stderr)
    return p


def write_lines(path, lines):
    path.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in lines))


def read_lines(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def check_native(binary, checker, out):
    work = fixture("K4", 0)
    empty_update = copy.deepcopy(work["updates"][0])
    empty_update["label"] = 1
    work["updates"].append(empty_update)
    truth = m0_steps(work)
    inp = out / "workload.json"
    save(inp, work)
    flags = ["--engine", "m2", "--anchor-mode", "dm-b", "--resource-policy", "full"]
    result = out / "rf54-native-0001.run.jsonl"
    base = [binary, *flags, "--if4-case-id", CASE]
    run(out, "native", [*base, "--workload", inp, "--if4-run-id", "rf54-native-0001", "--output", result])
    run(out, "schema", [sys.executable, "-B", checker, result])
    *steps, summary = read_lines(result)
    assert summary["status"] == "PASS" and summary["steps_done"] == len(steps) == 3
    assert summary["t_stream_ns"] == sum(x["t_step_ns"] for x in steps)
    assert all(set(x) == {"type", "step_index", "op", "n_entered", "n_exited", "digest", "t_step_ns"} for x in steps)
    actual_events = [[(1, tup) for tup in sorted(delta.entered)] + [(2, tup) for tup in sorted(delta.exited)]
                     for _, delta, _, _ in truth[2]]
    for step, events in zip(steps, actual_events, strict=True):
        assert summarize(events) == {key: step[key] for key in ("n_entered", "n_exited", "digest")}
    save(out / "m0-events.json", actual_events)
    limited = out / "rf54-step-0001.run.jsonl"
    run(out, "native_step_limit", [*base, "--workload", inp, "--if4-run-id", "rf54-step-0001",
                                   "--step-limit", "1", "--output", limited])
    run(out, "schema_step_limit", [sys.executable, "-B", checker, limited])
    first, partial = read_lines(limited)
    assert first["digest"] == steps[0]["digest"] and partial["status"] == "STEP_LIMIT" and partial["steps_done"] == 1
    faulty = copy.deepcopy(work)
    faulty["updates"][1]["fault"] = "BEFORE_PUBLISH"
    fault_input = out / "fault_workload.json"
    save(fault_input, faulty)
    failed = out / "rf54-fail-0001.run.jsonl"
    run(out, "native_fault", [*base, "--workload", fault_input, "--if4-run-id", "rf54-fail-0001",
                              "--output", failed], 6)
    run(out, "schema_fault", [sys.executable, "-B", checker, failed])
    first, crashed = read_lines(failed)
    assert first["digest"] == steps[0]["digest"] and crashed["status"] == "CRASH" and crashed["steps_done"] == 1
    deliver_fault = copy.deepcopy(work)
    deliver_fault["updates"][1]["fault"] = "REPORT_AFTER_COMMIT"
    fault_input = out / "delivery_workload.json"
    save(fault_input, deliver_fault)
    missing = out / "rf54-delivery-0001.run.jsonl"
    record = run(out, "native_delivery_fault", [*base, "--workload", fault_input, "--if4-run-id", "rf54-delivery-0001",
                                                "--output", missing], 9)
    assert not missing.exists() and "committed_steps=2" in record.stderr
    for name, expected_case, filename in (
        ("bad_filename", CASE, "wrong-name.run.jsonl"),
        ("wrong_case_k", "er_if3fixture__k4__k1", "rf54-bad.run.jsonl"),
    ):
        rejected = out / filename
        run(out, name, [binary, *flags, "--if4-case-id", expected_case, "--workload", inp,
                        "--if4-run-id", "rf54-bad", "--output", rejected], 1)
        assert not rejected.exists()

    transport = out / "transports"
    transport.mkdir()
    manifest = convert(transport, work)
    for kind, input_flags in (("raw", raw_args(transport, work)), ("managed", ["--manifest", manifest])):
        run_id = f"rf54-{kind}"
        path = transport / f"{run_id}.run.jsonl"
        run(transport, kind, [*base, *input_flags, "--if4-run-id", run_id, "--output", path])
        run(transport, f"{kind}-schema", [sys.executable, "-B", checker, path])
        *other, transport_summary = read_lines(path)
        assert transport_summary["status"] == "PASS" and len(other) == len(steps)
        for a, b in zip(other, steps, strict=True):
            assert {k: v for k, v in a.items() if k != "t_step_ns"} == {
                k: v for k, v in b.items() if k != "t_step_ns"}
    return steps, summary, actual_events


def check_ledger(ledger, checker, base, steps, summary, events):
    cases = {"same": "CORRECT", "drop": "INCORRECT", "replace": "INCORRECT", "kind": "INCORRECT",
             "missing_summary": "CORRECT", "incomplete": "CORRECT", "malformed": None, "missing_slot": None}
    for variant, verdict_expected in cases.items():
        out = base / variant
        out.mkdir()
        plan, matrix = out / "run_plan.csv", out / "matrix.csv"
        with matrix.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(("case_id", "experiment_id", "dataset", "data_group", "Q", "k", "n_runs"))
            writer.writerow((CASE, "main", "er_if3fixture", "ER", "k4", 0, 10))
        plan_rows = [(i, e) for i in range(1, 6) for e in (("E1", "E2") if i % 2 else ("E2", "E1"))]
        with plan.open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(("case_id", "experiment_id", "engine", "repetition", "order_in_pair",
                             "position_in_case", "slot_key", "kaggle_account"))
            for pos, (rep, engine) in enumerate(plan_rows, 1):
                writer.writerow((CASE, "main", engine, rep, 1 if pos % 2 else 2,
                                 pos, f"{CASE}_rep{rep}_{engine}", "fixture"))
        journal = out / "runs.jsonl"
        for pos, (rep, engine) in enumerate(plan_rows, 1):
            if variant == "missing_slot" and pos == len(plan_rows):
                continue
            run_id = f"a1s01-{pos:04d}"
            report = out / f"{run_id}.run.jsonl"
            fake_case = copy.deepcopy(steps)
            audit_summary = dict(summary, run_id=run_id, engine=engine)
            if engine == "E1":
                for target, truth in zip(fake_case, events, strict=True):
                    target.update(summarize(truth))
            if pos == 1:
                altered = copy.deepcopy(events[0])
                if variant == "drop":
                    altered.pop()
                elif variant == "replace":
                    altered[-1] = (1, (1, 2, 3, 4))
                elif variant == "kind":
                    altered[-1] = (2, altered[-1][1])
                fake_case[0].update(summarize(altered))
                if variant == "incomplete":
                    fake_case = fake_case[:-1]
                    audit_summary.update(status="CRASH", error="fixture incomplete",
                                         steps_done=len(fake_case), t_stream_ns=sum(r["t_step_ns"] for r in fake_case))
            for field in ("entered", "exited"):
                audit_summary[f"steps_with_{field}"] = sum(row[f"n_{field}"] > 0 for row in fake_case)
            records = fake_case + [audit_summary]
            if pos == 1 and variant == "missing_summary":
                records = fake_case[:-1]
            if pos == 1 and variant == "malformed":
                records[0]["digest"]["xor_h2"] = "not-hex"
            write_lines(report, records)
            malformed = pos == 1 and variant in ("missing_summary", "malformed")
            run(out, f"checker-{pos}", [sys.executable, "-B", checker, report], "nonzero" if malformed else 0)
            run(out, f"append-{pos}", [sys.executable, "-B", ledger, "append-from-if4", "--if4", report,
                                      "--file", journal, "--plan", plan, "--run-id", run_id, "--session",
                                      "a1s01", "--account", "fixture", "--attempt", "1", "--repetition",
                                      rep, "--case-id", CASE, "--engine", engine, "--exit-code",
                                      "6" if pos == 1 and variant in ("missing_summary", "incomplete") else "0"],
                "nonzero" if pos == 1 and variant == "malformed" else 0)
        verification = out / "verdicts.jsonl"
        run(out, "verify", [sys.executable, "-B", ledger, "verify", "--ledger", journal, "--root", out,
                            "--out-verdicts", verification])
        actual = read_lines(verification) if verification.exists() else []
        assert (actual[0]["status"] if actual else None) == verdict_expected, (variant, actual)
        if verdict_expected == "INCORRECT":
            assert actual[0]["first_mismatch_step"] == 0
        try:
            qualify(checker, journal, out, plan, CASE, 1, len(steps))
            qualification = "COMPLETE"
        except (ValueError, OSError, KeyError, subprocess.CalledProcessError):
            qualification = "BLOCKED"
        assert qualification == ("COMPLETE" if variant in ("same", "drop", "replace", "kind") else "BLOCKED")
        save(out / "verdict.json", {"fixture": variant, "ledger_raw": verdict_expected,
                                   "full_run_qualification": qualification})
        print(variant, verdict_expected, qualification)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("native", "handoff", "evidence"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    opts = parser.parse_args()
    checker = opts.handoff / "if4/check_if4.py"
    ledger = opts.handoff / "if5/ledger.py"
    opts.evidence.mkdir()
    steps, summary, events = check_native(opts.native, checker, opts.evidence)
    check_ledger(ledger, checker, opts.evidence, steps, summary, events)


if __name__ == "__main__":
    main()
