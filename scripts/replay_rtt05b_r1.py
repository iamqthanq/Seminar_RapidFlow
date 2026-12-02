#!/usr/bin/env python3
"""Verify sealed Stage B bindings and close the RF60 differential inventory."""
import argparse
from collections import Counter
import json
from pathlib import Path
import shutil
import subprocess

from verify_rtt05_native import (
    HUB_LONG_SHA256, audit_inventory, check_keys, compare, comparison_key,
    expected_rows, input_flags, m0_steps, read_rows, run_inventory, semantic_steps,
    verified_binaries,
)
from verify_native_graph_input import normalize_timing, save, sha
from verify_rtt04_native import MODES

ORIGINAL_SEAL = "b60b84304c33626179edd644b5531930146fb309419d2359712e5951c06d03fa"


def correct_transports(workloads, original, original_rows, corrections, binaries, output):
    indices = [i for i, entry in enumerate(workloads)
               if entry["work"]["case_id"] in ("SPARSE_RAW", "SPARSE_RAW_rev")]
    affected = {(i, mode) for i in indices for mode in MODES}
    failures = {(row["index"], row["mode"]): row for row in original_rows if row["status"] == "FAIL"}
    if set(failures) != affected or any(row["transport"] != "managed" for row in failures.values()):
        raise ValueError("sealed failures differ from the intended transport corrections")
    replacement = check_keys(failures.values(), corrections)
    def archived(folder, _binary, label, _args, _hash):
        receipt = json.loads((folder / f"{label}.attempt.json").read_text())
        return receipt["exit"], json.loads((folder / f"{label}.json").read_text())

    checked = []
    for index in indices:
        entry = workloads[index]
        work = entry["work"]
        folder = original / f"{index:05d}"
        flags = input_flags(folder, entry)
        truth = m0_steps(work)
        for mode in MODES:
            old = failures[index, mode]
            corrected = replacement[comparison_key(old)]
            if corrected["status"] != "PASS" or corrected["original_reason"] != old["reason"]:
                raise ValueError(f"transport correction does not bind to original: {old}")
            json_report = compare(folder, work, mode, binaries, "json", flags["json"], truth, archived)
            managed = compare(folder, work, mode, binaries, "managed", flags["managed"], truth, archived)
            pre_json = archived(folder, None, f"json-{mode}-pre", None, None)[1]
            pre_managed = archived(folder, None, f"managed-{mode}-pre", None, None)[1]
            if (normalize_timing(pre_json["steps"]) == normalize_timing(pre_managed["steps"])
                    or semantic_steps(json_report) != semantic_steps(managed)):
                raise ValueError(f"transport correction not reproduced: {index}/{mode}")
            checked.append(dict(corrected, original_status=old["status"],
                                verified_original_sequence_difference=True))
    save(output / "transport-adjudication.json", checked)
    return indices, {comparison_key(row): row for row in checked}


def control_inventory(workloads, hub, supplemental, binaries, output):
    output.mkdir()
    rows = read_rows(supplemental / "results.jsonl")
    other = (hub + 1) % len(workloads)
    plan = list(expected_rows(workloads, [hub, other]))
    valid = [dict(row) for row in plan]
    observations = []

    def expect_error(name, reason, check, *args):
        try:
            check(*args)
        except ValueError as exc:
            if reason not in str(exc):
                raise
            observations.append(dict(control=name, status="DETECTED", reason=str(exc)))
        else:
            raise ValueError(f"negative control accepted: {name}")

    expect_error("missing-workload", "missing comparison", check_keys, plan,
                 [row for row in valid if row["index"] != hub])
    expect_error("missing-mode", "missing comparison", check_keys, plan, valid[1:])
    expect_error("duplicate-mode", "duplicate comparison", check_keys, plan, [*valid, valid[0]])
    expect_error("wrong-input-hash", "unexpected comparison binding", check_keys, plan,
                 [dict(valid[0], input_sha256="0" * 64), *valid[1:]])
    expect_error("wrong-rejection-classification", "unresolved comparison", audit_inventory,
                 workloads, [hub], [dict(rows[0], status="EXPECTED_REJECTION"), *rows[1:]],
                 {hub: supplemental}, binaries)

    for name, target, reason in (
            ("missing-attempt", "json-F00-pre.attempt.json", "missing required native attempt/report"),
            ("missing-report", "json-F00-pre.json", "missing required native attempt/report"),
            ("wrong-binary", "json-F00-pre.attempt.json", "native binary hash"),
            ("unmatched-attempt", "unexpected.attempt.json", "unmatched native attempts")):
        root = output / name
        folder = root / f"{hub:05d}"
        source = supplemental / folder.name
        shutil.copytree(source, folder)
        for receipt in folder.glob("*.attempt.json"):
            data = json.loads(receipt.read_text())
            data["command"] = [str(folder / Path(arg).name) if Path(arg).parent == source else arg
                               for arg in data["command"]]
            save(receipt, data)
        path = folder / target
        if name.startswith("missing-"):
            path.unlink()
        elif name == "wrong-binary":
            save(path, dict(json.loads(path.read_text()), binary_sha256="0" * 64))
        else:
            save(path, {})
        expect_error(name, reason, audit_inventory, workloads, [hub], rows, {hub: root}, binaries)

    def default_oracle(work, _input_hash):
        return m0_steps(work)

    blocked = output / "oracle-blocked"
    rc = run_inventory(workloads, [hub], blocked, binaries, oracle=default_oracle)
    outcomes = read_rows(blocked / "results.jsonl")
    check_keys(expected_rows(workloads, [hub]), outcomes)
    closure = json.loads((blocked / "closure.json").read_text())
    if (rc == 0 or closure["complete"] or len(outcomes) != len(MODES)
            or any(row["status"] != "ORACLE_BLOCKED" or "ResourceLimitError" not in row["reason"]
                   for row in outcomes) or list(blocked.rglob("*.attempt.json"))):
        raise ValueError("oracle-blocked control was not recorded completely")
    observations.append(dict(control="oracle-resource-limit", status="DETECTED",
                             comparison_rows=len(outcomes), exit=rc))
    primary = audit_inventory(workloads, [hub], rows, {hub: supplemental}, binaries)
    observations.append(dict(control="valid-inventory", status="PASS", **primary))
    save(output / "controls.json", observations)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "frozen", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    original, output = args.original.resolve(), args.output.resolve()
    output.mkdir()
    if sha(original / "SHA256SUMS") != ORIGINAL_SEAL:
        raise ValueError("unexpected original Stage B seal")
    with (output / "archive-verification.log").open("w") as log:
        subprocess.run(["sha256sum", "-c", "--quiet", "SHA256SUMS"], cwd=original,
                       stdout=log, stderr=subprocess.STDOUT, check=True)
        log.write("PASS\n")
    path = original / "11_NATIVE_DIFFERENTIAL/full"
    binaries = verified_binaries({"pre": original / "04_BUILD/base/rapidflow_apx_native",
                                  "candidate": original / "04_BUILD/release/rapidflow_apx_native",
                                  "frozen": args.frozen}, require_sealed=True)
    save(output / "binaries.json", {role: [str(binary), digest] for role, (binary, digest) in binaries.items()})
    workloads = json.loads((path / "manifest.json").read_text())
    original_rows = read_rows(path / "results.jsonl")
    found = {row["index"] for row in original_rows}
    missing = set(range(len(workloads))) - found
    if len(missing) != 1:
        raise ValueError(f"unexpected missing workload set: {missing}")
    hub, = missing
    if sha(path / f"{hub:05d}/workload.json") != HUB_LONG_SHA256:
        raise ValueError("missing input does not match sealed hub-long")
    supplement = output / "supplement"
    rc = run_inventory(workloads, [hub], supplement, binaries, sealed_inputs=path)
    if rc:
        return rc
    fresh_rows = read_rows(supplement / "results.jsonl")
    hub_truth = json.loads((supplement / f"{hub:05d}/m0.json").read_text())
    save(output / "hub-counts.json", dict(updates=len(hub_truth),
                                         tuples=sum(len(step[k]) for step in hub_truth for k in ("entered", "exited"))))

    corrections = read_rows(original / "11_NATIVE_DIFFERENTIAL/transport-recheck.jsonl")
    indices, verified = correct_transports(workloads, path, original_rows, corrections, binaries, output)
    transport_replay = output / "fresh-transport"
    if run_inventory(workloads, indices, transport_replay, binaries, sealed_inputs=path):
        return 1
    control_inventory(workloads, hub, supplement, binaries, output / "controls")

    adjusted = [verified.get(comparison_key(row), row) for row in original_rows]
    old = audit_inventory(workloads, sorted(found), adjusted, dict.fromkeys(found, path), binaries)
    new = audit_inventory(workloads, [hub], fresh_rows, {hub: supplement}, binaries)
    combined = [*(dict(row, source="original") for row in adjusted),
                *(dict(row, source="r1-supplement") for row in fresh_rows)]
    roots = dict.fromkeys(found, path)
    roots[hub] = supplement
    all_rows = audit_inventory(workloads, list(range(len(workloads))), combined, roots, binaries)
    assert all_rows == dict(Counter(old) + Counter(new))
    with (output / "consolidated.jsonl").open("w") as ledger:
        for row in combined:
            ledger.write(json.dumps(row) + "\n")
    summary = dict(complete=True, original=old, supplement=new, consolidated=all_rows,
                   missing_workloads=0, missing_comparison_keys=0, duplicate_keys=0,
                   unresolved_failures=0, transport_corrections=len(verified))
    save(output / "summary.json", summary)
    print(json.dumps(summary), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
