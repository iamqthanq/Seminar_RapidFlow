#!/usr/bin/env python3
"""Run and verify RF65 RC samples using the precomputed independent M0 answers."""
import argparse
import json
from pathlib import Path
import shlex
import subprocess


def run_package(root, output):
    output.mkdir()
    binary = root / "bin/rapidflow_apx_native"
    c1 = [str(binary), "--engine", "m2", "--anchor-mode", "dm-b", "--nlf-mode", "none",
          "--neighbor-mode", "legacy", "--frontier-order", "legacy",
          "--candidate-validation", "legacy", "--execution-purpose", "correctness",
          "--resource-policy", "full", "--if3-digest"]
    receipts = []
    for case in ("SPARSE_RAW_rev", "T3_k1_rev", "UNICODE_EXACT", "unchanged_boundary"):
        folder = root / "examples" / case
        transports = {"json": ["--workload", str(folder / "workload.json")]}
        if case == "SPARSE_RAW_rev":
            manifests = list((folder / "dataset/runs").glob("*/manifest.json"))
            if len(manifests) != 1:
                raise ValueError("sample managed manifest cardinality")
            transports["managed"] = ["--manifest", str(manifests[0])]
            transports["raw"] = ["-d", str(folder / "data.graph"), "-q", str(folder / "query.graph"),
                                 "-u", str(folder / "stream.update"), "-k", "0"]
            transports["budget"] = transports["json"] + ["--max-work", "1"]
        expected = json.loads((root / "expected" / f"{case}.json").read_text())
        for name, flags in transports.items():
            report = output / f"{case}-{name}.json"
            cmd = [*c1, *flags, "--output", str(report)]
            print(shlex.join(cmd), flush=True)
            result = subprocess.run(cmd, timeout=15, capture_output=True, text=True)
            report.with_suffix(".log").write_text(result.stdout + result.stderr)
            native = json.loads(report.read_text())
            if native["dm_b"]["effective_mode"] != "dm-b":
                raise ValueError("C1 fallback")
            if name == "budget":
                if (result.returncode != 4 or native["error_category"] != "WORK_BUDGET_EXCEEDED"
                    or native["execution"]["committed_steps"] != 0
                    or any("if3" in step for step in native["steps"])):
                    raise ValueError("unexpected bounded failure behavior")
            else:
                actual = dict(query_canonical_order=native["query_canonical_order"],
                              steps=[dict(entered_tuples=sorted(s["entered_tuples"]),
                                          exited_tuples=sorted(s["exited_tuples"]), if3=s["if3"])
                                     for s in native["steps"]])
                if result.returncode != 0 or native["status"] != "SUCCESS" or actual != expected:
                    raise ValueError(f"M0/digest mismatch: {case}/{name}")
            receipts.append(dict(case=case, transport=name, exit=result.returncode, command=cmd))
    (output / "receipts.json").write_text(json.dumps(receipts, indent=2) + "\n")


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("output", type=lambda p: Path(p).resolve())
    cli.add_argument("--package", type=Path, default=Path(__file__).resolve().parents[1])
    args = cli.parse_args()
    run_package(args.package.resolve(), args.output)
