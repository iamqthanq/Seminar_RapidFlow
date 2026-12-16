#!/usr/bin/env python3
"""Verify RF44 using exact baseline/candidate binaries and fresh evidence paths."""

import argparse
import errno
import json
import os
from pathlib import Path
import resource
import shlex
import signal
import subprocess
import sys
import time

from verify_native_graph_controls import base_workload, convert, execute, write_rows
from verify_native_graph_input import (
    ROOT, apx_update, as_graph, build_hand_workloads, m0_steps, normalize_timing,
    raw_args, run_attempt, save, sha, verify_m0,
)

FULL = ["--resource-policy", "full"]
BOUNDED = ["--resource-policy", "bounded"]
FINITE = ["--memory-limit-mib", "1024", "--wall-timeout-seconds", "3600", "--max-work", "10000000"]
UNLIMITED = ["--memory-limit-mib", "unlimited", "--wall-timeout-seconds", "none", "--max-work", "unlimited"]
MIB = 1024 * 1024


def record(rows, row, passed, **facts):
    row.update(status="PASS" if passed else "FAIL", **facts)
    rows.append(row)


def cli_matrix(base, native, directory, rows):
    args = raw_args(directory, base_workload())
    switches = [
        ("omitted", [], 0), ("explicit_bounded", BOUNDED, 0),
        ("full_defaults", FULL, 0), ("full_defaults_baseline_red", FULL, 1),
        ("invalid_policy", ["--resource-policy", "other"], 1),
        ("duplicate_policy", FULL + BOUNDED, 1), ("missing_policy", ["--resource-policy"], 1),
        ("memory_only", FULL + FINITE[:2], 0), ("timeout_only", FULL + FINITE[2:4], 0),
        ("work_only", FULL + FINITE[4:], 0), ("combined", FULL + FINITE, 0),
        ("memory_unlimited", FULL + UNLIMITED[:2], 0), ("timeout_none", FULL + UNLIMITED[2:4], 0),
        ("work_unlimited", FULL + UNLIMITED[4:], 0), ("all_unlimited", FULL + UNLIMITED, 0),
        ("bounded_memory", BOUNDED + FINITE[:2], 1),
        ("bounded_memory_unlimited", BOUNDED + UNLIMITED[:2], 1),
        ("bounded_timeout_none", BOUNDED + UNLIMITED[2:4], 1),
        ("bounded_timeout_61", BOUNDED + ["--wall-timeout-seconds", "61"], 1),
        ("bounded_timeout_60", BOUNDED + ["--wall-timeout-seconds", "60"], 0),
        ("bounded_work_unlimited", BOUNDED + UNLIMITED[4:], 1),
        ("bounded_large_work", BOUNDED + FINITE[4:], 0),
        ("work_uint64_max", FULL + ["--max-work", str(2**64 - 1)], 0),
        ("timeout_unrepresentable", FULL + ["--wall-timeout-seconds", str(2**32)], 1),
        ("memory_unrepresentable", FULL + ["--memory-limit-mib", str(2**64 - 1)], 1),
        ("flags_before_policy", FINITE + FULL, 0),
        ("performance_full", FULL + ["--execution-purpose", "performance"], 0),
        ("performance_bounded", ["--execution-purpose", "performance"], 0),
        ("performance_profile_rejected", FULL + ["--execution-purpose", "performance", "--profile"], 1),
    ]
    for flag, value in zip(FINITE[::2], FINITE[1::2], strict=True):
        switches.extend([(f"duplicate_{flag}", FULL + [flag, value, flag, value], 1),
                         (f"missing_{flag}", FULL + [flag], 1)])
        for invalid in ("0", "-1", "1.5", "5x", str(2**64)):
            switches.append((f"{flag}_{invalid}", FULL + [flag, invalid], 1))
    for flag, above in (("--max-input-bytes", str(512 * MIB + 1)),
                        ("--max-line-bytes", str(16 * MIB + 1)),
                        ("--max-updates", "20000001")):
        switches.extend([(f"full_raise_{flag}", FULL + [flag, above], 0),
                         (f"bounded_raise_{flag}", BOUNDED + [flag, above], 1)])
    for flag, too_large in (("--max-input-bytes", str(2**61)), ("--max-line-bytes", str(2**61)),
                            ("--max-metadata-bytes", str(2**61)), ("--max-updates", str(2**32)),
                            ("--max-vertices", str(2**32-1)), ("--max-edges", str(2**31)),
                            ("--max-query-vertices", "257")):
        switches.append((f"representation_{flag}", FULL + [flag, too_large], 1))
    for name, flags, expected in switches:
        binary = base if name.endswith("baseline_red") else native
        result, row = execute(directory, name, binary, [*args, *flags])
        full = FULL[1] in flags and expected == 0
        good_report = (result.get("resource_policy", {}).get("name") == "full") == full
        if expected == 0:
            good_report &= result.get("status") == "SUCCESS" and result["execution"]["committed_steps"] == 2
        else:
            good_report &= row["output_sha256"] is None and row["actual_category"] == "CLI_ARG_ERROR"
        if name == "work_uint64_max":
            good_report &= result["work_budget"]["effective_limit"] == str(2**64 - 1)
            good_report &= result["steps"][0]["step_counters"]["max_work"] == str(2**64 - 1)
        if name.startswith("performance_") and expected == 0:
            # Preserve the existing performance profile contract.
            good_report &= result["profiling_enabled"] is False and result["deep_diagnostics_enabled"] is False
        record(rows, row, row["exit"] == expected and good_report, expected_exit=expected, binary_sha256=sha(binary))

    managed = directory / "managed"
    managed.mkdir()
    manifest = convert(managed, base_workload())
    for name, flags, expected in (
        ("managed_metadata_raise", FULL + ["--max-metadata-bytes", str(64 * MIB + 1)], 0),
        ("managed_metadata_bounded", ["--max-metadata-bytes", str(64 * MIB + 1)], 1),
        ("managed_metadata_tiny", FULL + ["--max-metadata-bytes", "1"], 5),
        ("raw_tiny_file", FULL + ["--max-input-bytes", "1"], 5),
        ("raw_tiny_line", FULL + ["--max-line-bytes", "1"], 5),
        ("raw_tiny_updates", FULL + ["--max-updates", "1"], 5),
    ):
        source = ["--manifest", str(manifest)] if name.startswith("managed") else args
        result, row = execute(directory, name, native, [*source, *flags])
        good = row["exit"] == expected
        if expected == 5:
            good &= result["steps"] == [] and result["execution"]["attempted_steps"] == 0
            good &= result["error_category"] == "RESOURCE_LIMIT_ERROR"
        if expected == 1:
            good &= row["output_sha256"] is None
        record(rows, row, good, expected_exit=expected, binary_sha256=sha(native))


def proc_limits(pid):
    line = next(line for line in Path(f"/proc/{pid}/limits").read_text().splitlines()
                if line.startswith("Max address space"))
    return line.split()[3:5]


def process_case(directory, name, binary, probe, flags, inherited, alarm_seconds, observed, expires=False):
    fifo = directory / f"{name}.fifo"
    output = directory / f"{name}.json"
    os.mkfifo(fifo)
    cmd = [binary, "--workload", fifo, "--output", output, *flags]
    limiter = ["prlimit", f"--as={inherited[0]}:{inherited[1]}", "--"]
    args = [*limiter, "env", f"LD_PRELOAD={probe}", *map(str, cmd)]
    (directory / f"{name}.sh").write_text(shlex.join(["mkfifo", str(fifo)]) + "\n"
        + shlex.join(args) + " &\n" + shlex.join(["cat", str(directory / "process_workload.json")])
        + " > " + shlex.quote(str(fifo)) + "\nwait\n")
    t0 = time.monotonic()
    actual = []
    rss = None
    with (directory / f"{name}.log").open("w") as log:
        with subprocess.Popen(args, stdout=log, stderr=log) as child:
            try:
                # Open the FIFO's writing side as a readiness handshake. The read
                # then blocks until we send bytes or a real SIGALRM kills the child.
                writer = None
                try:
                    while writer is None:
                        try:
                            writer = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                        except OSError as exc:
                            if exc.errno != errno.ENXIO or child.poll() is not None or time.monotonic() - t0 > 3:
                                raise
                            time.sleep(0.01)
                    actual = proc_limits(child.pid)
                    rss_line = next(line for line in Path(f"/proc/{child.pid}/status").read_text().splitlines()
                                    if line.startswith("VmHWM:"))
                    rss = int(rss_line.split()[1])
                    if not expires:
                        if alarm_seconds is None:
                            time.sleep(1.15)
                            assert child.poll() is None
                        os.write(writer, (directory / "process_workload.json").read_bytes())
                        os.close(writer)
                        writer = None
                    rc = child.wait(timeout=5)
                finally:
                    if writer is not None:
                        os.close(writer)
            finally:
                if child.poll() is None:
                    child.kill()
    fifo.unlink()
    text = (directory / f"{name}.log").read_text()
    settings = [line for line in text.splitlines() if line.startswith("probe: setrlimit")]
    alarms = [line for line in text.splitlines() if line.startswith("probe: alarm")]
    expect_setrlimit = FULL[1] not in flags or actual[0] != str(inherited[0])
    ok = (rc == (-signal.SIGALRM if expires else 0) and list(observed) == actual
          and alarms == ([] if alarm_seconds is None else [f"probe: alarm {alarm_seconds}"])
          and len(settings) == int(expect_setrlimit) and (not settings or settings[0].endswith(" 0"))
          and output.exists() != expires)
    if FULL[1] in flags and not expires and output.exists():
        resource_report = json.loads(output.read_text())["resource_policy"]
        expected = "unlimited" if actual[0] == "unlimited" else int(actual[0])
        ok &= resource_report["effective_address_space_limit_bytes"] == expected
        ok &= resource_report["inherited_address_space_soft_limit_bytes"] == inherited[0]
        ok &= resource_report["inherited_address_space_hard_limit_bytes"] == inherited[1]
        ok &= resource_report["effective_wall_timeout_seconds"] == ("none" if alarm_seconds is None else alarm_seconds)
    return {
        "case": name, "exit": rc, "wall_s": time.monotonic() - t0, "observed_vm_hwm_kib_at_intake": rss,
        "observed_soft_and_hard": json.dumps(actual), "expected_soft_and_hard": json.dumps(observed),
        "actual_alarm_calls": json.dumps(alarms), "actual_setrlimit_calls": json.dumps(settings),
        "cmd": shlex.join(args), "binary_sha256": sha(binary),
        "input_sha256": sha(directory / "process_workload.json"),
        "output_sha256": sha(output) if output.exists() else None,
        "status": "PASS" if ok else "FAIL",
    }


def process_matrix(base, native, probe, directory, rows):
    save(directory / "process_workload.json", base_workload())
    inherited = (768 * MIB, 1024 * MIB)
    old = (str(512 * MIB),) * 2
    untouched = tuple(map(str, inherited))
    limited = (str(256 * MIB), str(inherited[1]))
    cases = (
        ("base_bounded", base, [], 30, old, False),
        ("omitted", native, [], 30, old, False),
        ("bounded", native, BOUNDED, 30, old, False),
        ("full_defaults", native, FULL, None, untouched, False),
        ("full_unlimited", native, FULL + UNLIMITED, None, untouched, False),
        ("full_memory_only", native, FULL + ["--memory-limit-mib", "256"], None, limited, False),
        ("full_inherited_lower", native, FULL + ["--memory-limit-mib", "2048"], None, untouched, False),
        ("full_timeout_only", native, FULL + FINITE[2:4], 3600, untouched, False),
        ("full_timeout_max", native, FULL + ["--wall-timeout-seconds", str(2**32 - 1)], 2**32 - 1, untouched, False),
        ("full_work_only", native, FULL + FINITE[4:], None, untouched, False),
        ("full_combined", native, FULL + ["--memory-limit-mib", "256"] + FINITE[2:], 3600, limited, False),
        ("bounded_alarm_expiration", native, ["--wall-timeout-seconds", "1"], 1, old, True),
        ("full_alarm_expiration", native, FULL + ["--wall-timeout-seconds", "1"], 1, untouched, True),
    )
    for name, binary, flags, seconds, limits, expires in cases:
        rows.append(process_case(directory, name, binary, probe, flags, inherited, seconds, limits, expires))


def work_matrix(base, native, directory, rows):
    # A--C and B--D are stars. Closing A--B leaves a large candidate cross
    # product but exactly one valid C--D connection and hence one ordered tuple.
    width = 720
    d_start = 2 + width
    graph = as_graph([(0, 0), (1, 1), *((i, 2) for i in range(2, d_start)),
                      *((i, 3) for i in range(d_start, d_start + width))],
                     [(0, i, 11) for i in range(2, d_start)]
                     + [(1, i, 12) for i in range(d_start, d_start + width)]
                     + [(2, d_start, 13)])
    workload = {"case_id": "charge_cross_product", "k": 0, "initial_graph": graph,
                "query": as_graph(enumerate(range(4)), [(0, 1, 10), (0, 2, 11), (1, 3, 12), (2, 3, 13)]),
                "updates": [apx_update("+", 0, 1, 10), apx_update("-", 0, 1, 10)]}
    options = raw_args(directory, workload)
    for engine in ("m1", "m2"):
        successful = None
        for name, binary, flags, expected, effective in (
            ("base_capped", base, ["--max-work", "10000000"], 4, 500000),
            ("bounded_capped", native, BOUNDED + ["--max-work", "10000000"], 4, 500000),
            ("full_finite_boundary", native, FULL + ["--max-work", "500001"], 4, 500001),
            ("full_finite", native, FULL + FINITE[4:], 0, 10000000),
            ("full_unlimited", native, FULL + UNLIMITED[4:], 0, "unlimited"),
            ("full_default", native, FULL, 0, "unlimited"),
        ):
            result, row = execute(directory, f"{engine}_{name}", binary, [*options, *flags], engine=engine)
            step = result["steps"][0]
            work = step["step_counters"]["work_units"]
            good = row["exit"] == expected and result["work_budget"]["effective_limit"] == effective
            good &= work > 500000
            if expected == 4:
                good &= result["error_category"] == "WORK_BUDGET_EXCEEDED" and work == effective + 1
                good &= result["execution"]["committed_steps"] == 0 and result["execution"]["unattempted_steps"] == 1
                good &= step["commit_status"] == "NOT_COMMITTED" and not step["entered_tuples"] and not step["exited_tuples"]
                good &= step["graph_state"]["edges_count"] == len(graph["edges"])
            else:
                tuple_expected = [[0, 1, 2, d_start]]
                good &= step["entered_tuples"] == tuple_expected and result["steps"][1]["exited_tuples"] == tuple_expected
                good &= result["execution"]["committed_steps"] == 2
                comparison = normalize_full_result(result)
                if successful is None:
                    successful = comparison
                good &= comparison == successful
            record(rows, row, good, expected_exit=expected, engine=engine, charged_units=work,
                   effective_limit=effective, binary_sha256=sha(binary))

    tiny = dict(base_workload(), max_work=5)
    legacy = directory / "budget.json"
    save(legacy, tiny)
    managed = directory / "budget_managed"
    managed.mkdir()
    manifest = convert(managed, tiny)
    for mode, path in (("--workload", legacy), ("--manifest", manifest)):
        for name, flags, expected_exit, limit in (
            ("workload_only", FULL, 0, 5),
            ("workload_stricter", FULL + ["--max-work", "1000000"], 0, 5),
            ("cli_stricter", FULL + ["--max-work", "1"], 4, 1),
            ("unlimited_conflict", FULL + ["--max-work", "unlimited"], 1, None),
        ):
            label = f"{mode[2:]}_{name}"
            result, row = execute(directory, label, native, [mode, str(path), *flags])
            good = row["exit"] == expected_exit
            if expected_exit == 1:
                good &= row["output_sha256"] is None
                good &= "conflicts with the workload's finite max_work" in (directory / f"{label}.log").read_text()
            else:
                good &= result["work_budget"]["effective_limit"] == limit
                good &= result["work_budget"]["workload_requested_limit"] == 5
            record(rows, row, good, expected_exit=expected_exit, effective_limit=limit, binary_sha256=sha(native))


def normalize_full_result(report):
    result = normalize_timing(report)
    result.pop("resource_policy", None)
    result.pop("work_budget", None)
    for step in result["steps"]:
        step.get("step_counters", {}).pop("max_work", None)
    result.get("counters", {}).pop("max_work", None)
    return result


def parity_matrix(base, native, directory, compatibility, parity):
    cases = {w["case_id"]: w for w in build_hand_workloads()}
    cases = [(cases[name], name != "CASE_HAND_11", True) for name in
             ("CASE_HAND_02", "CASE_HAND_03", "CASE_HAND_04", "CASE_HAND_14", "CASE_HAND_15", "CASE_HAND_11")]
    invalid = base_workload()
    invalid["case_id"] = "invalid_raw_and_legacy"
    invalid["updates"].insert(0, apx_update("+", 11, 25, 0))
    invalid["continue_on_error"] = True
    rollback = base_workload()
    rollback["case_id"] = "rollback_raw_and_legacy"
    rollback["updates"][0]["fault"] = "AFTER_MUTATION"
    cases.extend([(invalid, True, False), (rollback, True, False)])
    for workload, raw_ok, valid in cases:
        case = workload["case_id"]
        folder = directory / case
        folder.mkdir()
        source = folder / "legacy.json"
        save(source, workload)
        modes = {"legacy": ["--workload", str(source)]}
        if raw_ok:
            modes["raw"] = raw_args(folder, workload)
        if valid:
            modes["managed"] = ["--manifest", str(convert(folder, workload))]
        if case == "CASE_HAND_02":
            paths = modes["raw"]
            reg = folder / "registration"
            code, _, _ = run_attempt(folder, "register", [
                sys.executable, "-B", ROOT / "scripts/convert_graph_format.py", "register-dataset",
                "--data-graph", paths[1], "--stream", paths[5], "--output-dir", reg, "--dataset-id", "registered",
            ])
            if code != 0:
                raise RuntimeError("registered G+S fixture conversion failed")
            modes["registered"] = ["--manifest", str(reg / "manifest.json"), "-q", paths[3], "-k", paths[7]]
        for mode, mode_args in modes.items():
            common = list(mode_args)
            if not valid and mode == "raw":
                if case.startswith("invalid"):
                    common += ["--continue-on-error"]
                else:
                    common += ["--test-raw-update-fault", "0:AFTER_MUTATION"]
            for engine in ("m1", "m2"):
                reference = None
                for policy, binary, extra in (
                    ("base", base, []), ("implicit", native, []), ("bounded", native, BOUNDED),
                    ("full", native, FULL), ("full_finite", native, FULL + FINITE),
                ):
                    name = f"{mode}_{engine}_{policy}"
                    result, row = execute(folder, name, binary, [*common, *extra], engine=engine)
                    expected_exit = 0 if valid else 6
                    good = row["exit"] == expected_exit
                    m0 = False
                    reason = ""
                    if policy == "base":
                        reference = result
                    elif policy in ("implicit", "bounded"):
                        good &= normalize_timing(result) == normalize_timing(reference)
                    else:
                        good &= normalize_full_result(result) == normalize_full_result(reference)
                    if valid and good:
                        try:
                            verify_m0(result, m0_steps(workload), case, engine)
                            m0 = True
                        except (ValueError, KeyError) as exc:
                            reason = str(exc)
                            good = False
                    record(parity if policy.startswith("full") else compatibility, row, good,
                           fixture=case, engine=engine, mode=mode, policy=policy, expected_exit=expected_exit,
                           m0_verified=m0, reason=reason, binary_sha256=sha(binary))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--native", type=Path, required=True)
    parser.add_argument("--probe", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    args = parser.parse_args()
    targets = (
        ("cli", "04_cli_validation.csv", cli_matrix),
        ("process", "05_resource_enforcement.csv", process_matrix),
        ("work", "05_work_budget_enforcement.csv", work_matrix),
        ("parity", "06_bounded_compatibility.csv", parity_matrix),
    )
    failures = 0
    for name, output_file, verify in targets:
        directory = args.evidence / name
        directory.mkdir()
        rows, parity = [], []
        binaries = [args.base.resolve(), args.native.resolve()]
        if name == "process":
            binaries.append(args.probe.resolve())
        try:
            if name == "parity":
                verify(*binaries, directory, rows, parity)
            else:
                verify(*binaries, directory, rows)
        finally:
            if rows:
                write_rows(args.evidence / output_file, rows)
            if parity:
                write_rows(args.evidence / "07_matching_semantic_parity.csv", parity)
        failed = [row["case"] for row in rows + parity if row["status"] == "FAIL"]
        failures += len(failed)
        print(f"{name}: {len(rows) + len(parity)} attempts, {len(failed)} failures {failed}", flush=True)
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
