#!/usr/bin/env python3
"""Exercise ledger-only edits against a completed verify_if4_provenance fixture."""
import argparse
import copy
import difflib
import json
from pathlib import Path
import shutil
import subprocess
import time

from if4_provenance import plan_slots, save, sha
from verify_if3_interfaces import read_lines, write_lines

HERE = Path(__file__).resolve().parent


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("fixture", "evidence", "mutations"):
        parser.add_argument("--" + arg, type=lambda s: Path(s).resolve(), required=True)
    args = parser.parse_args()
    out = args.evidence
    out.mkdir()
    args.mutations.mkdir()
    baseline = json.loads((args.fixture / "positive.attempt.json").read_text())["command"]
    ledger_index = baseline.index("--ledger") + 1
    root = Path(baseline[baseline.index("--root") + 1])
    source_ledger = Path(baseline[ledger_index])
    manifest = Path(baseline[baseline.index("--manifest") + 1])
    inventory = Path(baseline[baseline.index("--executions") + 1])
    plan = Path(baseline[baseline.index("--plan") + 1])
    case = baseline[baseline.index("--case") + 1]
    expected_pins = {path: baseline[baseline.index("--" + key + "-sha256") + 1]
                     for path, key in ((manifest, "manifest"), (inventory, "executions"))}
    plan_sha = json.loads(manifest.read_text())["plan_sha256"]
    artifacts = dict(expected_pins)
    artifacts[plan] = plan_sha
    for receipt in json.loads(inventory.read_text())["records"].values():
        receipt_path = root / receipt["path"]
        artifacts[receipt_path] = receipt["sha256"]
        result = json.loads(receipt_path.read_text())["result"]
        artifacts[root / result["path"]] = result["sha256"]

    def check_artifacts():
        for path, expected in artifacts.items():
            assert sha(path) == expected, path

    check_artifacts()
    save(out / "fixed-artifacts.json", {str(path): value for path, value in artifacts.items()})
    rows = read_lines(source_ledger)
    e1 = next(i for i, row in enumerate(rows) if row["engine"] == "E1")
    e2 = next(i for i, row in enumerate(rows) if row["engine"] == "E2")

    def attempt(folder, name, ledger, expected_exit, reason="", qualifier=HERE / "qualify_if4_pair.py"):
        command = baseline.copy()
        command[2] = str(qualifier)
        command[ledger_index] = str(ledger)
        check_artifacts()
        start = time.monotonic_ns()
        result = subprocess.run(command, capture_output=True, text=True, timeout=30)
        elapsed = time.monotonic_ns() - start
        check_artifacts()
        save(folder / f"{name}.json", dict(command=command, elapsed_ns=elapsed, exit=result.returncode,
                                          expected_exit=expected_exit, expected_reason=reason,
                                          stdout=result.stdout, stderr=result.stderr, ledger_sha256=sha(ledger),
                                          qualifier_sha256=sha(qualifier)))
        assert result.returncode == expected_exit, (name, result.stderr, result.stdout)
        if expected_exit:
            assert not result.stdout and result.stderr.strip() == "BLOCKED_QUALIFICATION: " + reason
        else:
            verdict = json.loads(result.stdout)
            assert verdict["provenance_verified"] and verdict["complete_run"] and verdict["digest_parity"]
        print(name, result.returncode, result.stderr.strip())

    # Mutate one field on the first E2 row unless explicitly testing E1's copied optional peak.
    variations = {
        "L09": ("data_group", "PS", "LEDGER_CASE_METADATA_MISMATCH:data_group"),
        "L10": ("experiment_id", "pilot", "LEDGER_PLAN_METADATA_MISMATCH:experiment_id"),
        "L11": ("order_position", 1, "LEDGER_PLAN_METADATA_MISMATCH:order_position"),
        "L12": ("kaggle_account", "another-account", "LEDGER_PLAN_METADATA_MISMATCH:kaggle_account"),
        "L13": ("t_load_ns", rows[e2]["t_load_ns"] + 1, "LEDGER_SUMMARY_MISMATCH:t_load_ns"),
        "L14": ("t_init_ns", rows[e2]["t_init_ns"] + 1, "LEDGER_SUMMARY_MISMATCH:t_init_ns"),
        "L15": ("steps_with_exited", 0, "LEDGER_SUMMARY_MISMATCH:steps_with_exited"),
        "L17": ("steps_with_entered", True, "LEDGER_FIELD_TYPE_MISMATCH:steps_with_entered"),
        "L18": ("peak_rss_bytes", float(rows[e2]["peak_rss_bytes"]), "LEDGER_FIELD_TYPE_MISMATCH:peak_rss_bytes"),
        "L19": ("steps_with_entered", -1, "LEDGER_FIELD_TYPE_MISMATCH:steps_with_entered"),
        "L21": ("limits", dict(rows[e2]["limits"], step_limit=False), "LEDGER_FIELD_TYPE_MISMATCH:limits.step_limit"),
        "L22": ("peak_rss_max_process_bytes", 1, "LEDGER_SUMMARY_MISMATCH:peak_rss_max_process_bytes"),
        "L23": ("session_id", "wrong_session", "LEDGER_RUN_SCHEMA:session_id"),
        "L24": ("k", False, "LEDGER_FIELD_TYPE_MISMATCH:k"),
    }

    def edited(name, update):
        amended = copy.deepcopy(rows)
        update(amended)
        ledger = out / f"{name}.jsonl"
        write_lines(ledger, amended)
        return ledger

    cases = {}
    for name, (field, value, reason) in variations.items():
        index = e1 if name == "L22" else e2
        assert type(value) is not type(rows[index].get(field)) or value != rows[index].get(field), (name, field)
        cases[name] = edited(name, lambda rs: rs[index].update({field: value})), reason
    cases["L16"] = (edited("L16", lambda rs: rs[e2].pop("n_processes")),
                    "LEDGER_REQUIRED_FIELD_MISSING:n_processes")
    duplicate = out / "L20.jsonl"
    lines = source_ledger.read_text().splitlines()
    lines[e2] = lines[e2][:-1] + ', "dataset": "er_if3fixture"}'
    duplicate.write_text("\n".join(lines) + "\n")
    cases["L20"] = duplicate, "DUPLICATE_JSON_KEY"

    for name, (ledger, reason) in sorted(cases.items()):
        attempt(out, name, ledger, 1, reason)

    def normalize_optional(amended):
        for row in amended:
            for name in ("dataset", "data_group", "query_type", "k"):
                row.pop(name)
        assert "peak_rss_max_process_bytes" not in amended[e2]
        amended[e2]["peak_rss_max_process_bytes"] = None

    optional = edited("positive-optional", normalize_optional)
    for name, ledger in (("positive-original", source_ledger), ("positive-optional", optional)):
        attempt(out, name, ledger, 0)

    # Check blank account compatibility and invalid ABBA metadata without re-pinning any fixture.
    plan_bytes = plan.read_bytes()
    blank = plan_bytes.replace(b",fixture\r\n", b",\r\n")
    assert blank != plan_bytes
    assert all(not slot.account for slot in plan_slots(blank, case).values())
    wrong_pair_order = plan_bytes.replace(b",E1,1,1,1,", b",E1,1,2,1,", 1)
    assert wrong_pair_order != plan_bytes
    try:
        plan_slots(wrong_pair_order, case)
    except ValueError as error:
        assert str(error) == "PLAN_ABBA_ORDER"
    else:
        raise AssertionError("invalid ABBA plan accepted")
    save(out / "plan-parser.json", dict(blank_account="PASS", wrong_order="PLAN_ABBA_ORDER"))

    original = HERE / "qualify_if4_pair.py"
    source = original.read_text()
    for name, old, new, target in (
        ("L_IGNORE_CASE_RECONCILIATION", "        reconcile_case(row, layout)\n", "", "L09"),
        ("L_IGNORE_PLAN_RECONCILIATION", "        reconcile_plan(row, planned)\n", "", "L11"),
        ("L_IGNORE_SUMMARY_RECONCILIATION", "        reconcile_summary(row, summary)\n", "", "L13"),
        ("L_IGNORE_STRICT_INTEGER_TYPE", "return type(value) is int and value >= 0",
         "return isinstance(value, int) and value >= 0", "L17"),
    ):
        folder = args.mutations / name
        folder.mkdir()
        assert source.count(old) == 1
        variant = source.replace(old, new, 1)
        mutant = folder / original.name
        mutant.write_text(variant)
        shutil.copyfile(HERE / "if4_provenance.py", folder / "if4_provenance.py")
        (folder / "mutation.diff").write_text("".join(difflib.unified_diff(
            source.splitlines(keepends=True), variant.splitlines(keepends=True), original.name, name)))
        attempt(folder, "positive", source_ledger, 0, qualifier=mutant)
        attempt(folder, "incorrectly-admitted-" + target, cases[target][0], 0, qualifier=mutant)


if __name__ == "__main__":
    main()
