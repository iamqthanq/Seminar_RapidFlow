#!/usr/bin/env python3
"""Check RF42 byte admission boundaries using tiny raw and managed inputs."""

import argparse
from pathlib import Path

from verify_native_graph_controls import base_workload, convert, execute, write_rows
from verify_native_graph_input import raw_args, save, sha

CEILINGS = {
    "--max-input-bytes": 512 * 1024**2,
    "--max-line-bytes": 16 * 1024**2,
    "--max-metadata-bytes": 64 * 1024**2,
}
FITTING = {"--max-input-bytes": 1024, "--max-line-bytes": 32, "--max-metadata-bytes": 16384}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", required=True, type=Path)
    parser.add_argument("--evidence", required=True, type=Path)
    parser.add_argument("--expect-red", action="store_true")
    args = parser.parse_args()
    root = args.evidence.resolve()
    root.mkdir(parents=True, exist_ok=False)
    native = args.native.resolve()
    binary_sha256 = sha(native)
    workload = base_workload()
    raw = root / "raw"
    raw.mkdir()
    raw_options = raw_args(raw, workload)
    managed = root / "managed"
    managed.mkdir()
    manifest = convert(managed, workload)
    legacy = root / "legacy.json"
    save(legacy, workload)

    rows = []
    for mode, directory, options in (("raw", raw, raw_options),
                                      ("managed", managed, ["--manifest", str(manifest)])):
        for flag, ceiling in CEILINGS.items():
            if mode == "raw" and flag == "--max-metadata-bytes":
                continue
            for label, value, expected in (
                ("default", ceiling, 0), ("lower_fits", FITTING[flag], 0),
                ("above", ceiling + 1, 1), ("very_large", 10_000_000_000, 1),
                ("zero", 0, 1), ("lower_blocks", 1, 5),
            ):
                name = f"{flag[2:]}_{label}"
                report, row = execute(directory, name, native, [*options, flag, str(value)])
                red = args.expect_red and label in ("above", "very_large")
                actual_expected = 0 if red else expected
                category = {0: "NONE", 1: "CLI_ARG_ERROR", 5: "RESOURCE_LIMIT_ERROR"}[actual_expected]
                valid = row["exit"] == actual_expected and row["actual_category"] == category
                if actual_expected == 0:
                    valid &= report.get("execution", {}).get("committed_steps") == 2
                elif actual_expected == 1:
                    valid &= row["output_sha256"] is None
                    if label != "zero":
                        valid &= flag in (directory / f"{name}.log").read_text()
                else:
                    valid &= report.get("execution", {}).get("attempted_steps") == 0
                    valid &= report.get("steps") == []
                row.update(mode=mode, option=flag, value=value, expected_exit=expected,
                           binary_sha256=binary_sha256,
                           verdict=("RED_REPRODUCED" if red else "PASS") if valid else "FAIL")
                rows.append(row)

    for flag, value in CEILINGS.items():
        name = f"legacy_{flag[2:]}"
        _, row = execute(root, name, native, ["--workload", str(legacy), flag, str(value)])
        valid = row["exit"] == 1 and row["actual_category"] == "CLI_ARG_ERROR" and row["output_sha256"] is None
        row.update(mode="legacy", option=flag, value=value, expected_exit=1, binary_sha256=binary_sha256,
                   verdict="PASS" if valid else "FAIL")
        rows.append(row)

    write_rows(root / "results.csv", rows)
    failures = [r for r in rows if r["verdict"] == "FAIL"]
    for row in failures:
        print(row)
    print(f"rows={len(rows)} red={sum(r['verdict'] == 'RED_REPRODUCED' for r in rows)} failures={len(failures)}")
    return int(bool(failures))


if __name__ == "__main__":
    raise SystemExit(main())
