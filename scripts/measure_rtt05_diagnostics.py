#!/usr/bin/env python3
"""Bounded matched diagnostics. Run only after native correctness validation."""
import argparse
import csv
import json
from pathlib import Path

from verify_dm_b import execute
from verify_native_graph_input import normalize_timing, save, sha
from verify_rtt04_native import MODES


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("binary", "inventory", "output"):
        p.add_argument(key, type=Path)
    a = p.parse_args()
    a.output.mkdir()
    manifest = json.loads(a.inventory.read_text())["cases"]
    binary_hash = sha(a.binary)
    save(a.output/"manifest.json", dict(inputs=manifest, modes=MODES, binary_sha256=binary_hash,
                                      pair_order=["AB", "BA", "AB"], profile_pairs=["AB"]))
    metrics = ("graph_init_ns", "query_prep_ns", "engine_and_nlf_init_ns",
               "streaming_loop_wall_ns", "child_vm_hwm_kib")
    fields = ("case", "mode", "profiled", "pair", "order", "role", "status", "wall_s", *metrics)
    output = (a.output/"results.csv").open("w")
    rows = csv.DictWriter(output, fieldnames=fields)
    rows.writeheader()
    for case in manifest:
        name = case["case"]
        work = Path(case["path"])
        assert sha(work) == case["sha256"]
        folder = a.output/name
        folder.mkdir()
        for arm, (anchor, frontier) in MODES.items():
            for profiled, repeats in ((False, ("AB", "BA", "AB")), (True, ("AB",))):
                for turn, order in enumerate(repeats):
                    reports = {}
                    attempt_labels = {}
                    for role in order:
                        label = f"{arm}-{int(profiled)}-{turn}-{role}"
                        args = ["--workload", work, "--engine", "m2", "--anchor-mode", anchor,
                                "--frontier-order", frontier, "--resource-policy", "full", "--if3-digest",
                                "--execution-purpose", "diagnostic" if profiled else "performance",
                                "--candidate-validation", "fused" if role == "B" else "legacy"]
                        if profiled:
                            args.append("--profile")
                        rc, report = execute(folder, a.binary, label, args, binary_hash)
                        reports[role] = rc, report
                        attempt_labels[role] = label
                    attempts = {role: json.loads((folder/f"{label}.attempt.json").read_text())
                                for role, label in attempt_labels.items()}
                    fused = reports["B"][1]
                    ok = all(not rc and report for rc, report in reports.values())
                    if ok:
                        off, on = (reports[role][1] for role in "AB")
                        ok = (on["candidate_validation"]["effective"] == "fused" and
                              normalize_timing(off) == normalize_timing(
                                  {k: v for k, v in on.items() if k != "candidate_validation"}))
                    for role in order:
                        _, report = reports[role]
                        timing = report.get("macro_timing", {}) if report else {}
                        rows.writerow(dict(case=name, mode=arm, profiled=int(profiled), pair=turn,
                                           order=order, role=role, status="COMPLETE" if ok else "NOT_COMPARABLE",
                                           wall_s=attempts[role]["wall_s"],
                                           **{key: timing.get(key) for key in metrics}))
                    output.flush()
    output.close()


if __name__ == "__main__":
    main()
