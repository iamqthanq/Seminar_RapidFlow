"""Reproduce RF52-R1 sink-allocation and matched-observer controls."""
import argparse
import csv
import difflib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time

from verify_dm_b import ROOT, check_raw_uniqueness, fixture
from verify_native_graph_input import apx_update, load, m0_steps, save, sha, verify_m0


def run(folder, name, args, cwd=ROOT):
    args = list(map(str, args))
    rss = folder / f"{name}.time"
    command = ["/usr/bin/time", "-f", "%e %M", "-o", str(rss), *args]
    (folder / f"{name}.sh").write_text(f"cd {shlex.quote(str(cwd))}\n{shlex.join(command)}\n")
    started = time.monotonic()
    with (folder / f"{name}.stdout").open("w") as out, (folder / f"{name}.stderr").open("w") as err:
        code = subprocess.run(command, cwd=cwd, stdout=out, stderr=err, check=False).returncode
    save(folder / f"{name}.attempt.json", {
        "command": command, "cwd": str(cwd), "exit": code, "wall_s": time.monotonic() - started,
        "time_rss_file": rss.name,
    })
    return code


def native(folder, binary, name, args, report, inputs):
    code = run(folder, name, ["timeout", "--kill-after=2", "20", binary, *args])
    attempt = folder / f"{name}.attempt.json"
    save(attempt, dict(load(attempt), binary_sha256=sha(binary), report=report.name,
                       input_hashes={p.name: sha(p) for p in inputs},
                       report_sha256=sha(report) if report.exists() else None))
    return code, load(report) if report.exists() else None


def allocation_workload(deleting):
    work = fixture("K2", 0)
    work["initial_graph"]["vertices"] += [{"id": 2, "label": 0}, {"id": 3, "label": 0}]
    if deleting:
        work["initial_graph"]["edges"].append({"u": 0, "v": 1, "label": 0})
    work["continue_on_error"] = True
    work["updates"] = [
        apx_update("+", 2, 3, 0),
        apx_update("-" if deleting else "+", 0, 1, 0),
        apx_update("+" if deleting else "-", 1, 0, 0),
    ]
    return work


def allocation_phase(target, member):
    counters = target["step_counters"]
    raw, unique, staged, discarded, committed = (
        counters["raw_emissions"], counters["unique_emissions"],
        target["dm_b"]["expanded_mappings_staged"], counters["discarded_emissions"],
        counters["committed_emissions"],
    )
    assert staged == discarded == member and committed == 0
    pending = raw - member, unique - member
    phases = {(0, 0): "before_raw", (1, 0): "after_raw", (1, 1): "after_unique"}
    assert pending in phases, (raw, unique, staged, discarded, committed)
    return phases[pending], (raw, unique, staged, discarded, committed)


def verify_terminal_reason(folder, binary, work, member, ordinal, phase, positive):
    # Exercise the reporter branch that exposes the terminal cause as a field.
    # DELETE of the just-inserted unrelated edge with an unknown label is recoverable.
    prior_failure = apx_update("-", 2, 3, 9)
    tagged = dict(work, updates=[work["updates"][0], prior_failure, *work["updates"][1:]])
    inp = folder / "precedence.input.json"
    save(inp, tagged)
    name = f"precedence_m{member}_{phase}"
    out = folder / f"{name}.json"
    code, report = native(folder, binary, name,
                          ["sink", 2, inp, out, "json", "correctness", member, ordinal],
                          out, [inp])
    assert "sink_probe=FAULT_REACHED" in (folder / f"{name}.stdout").read_text()
    assert (code, report["error_category"], report["terminal_resource_failure"]) == (
        6, "PREVALIDATION_ERROR",
        {"step_index": 2, "error_category": "RESOURCE_LIMIT_ERROR", "reason": "ALLOCATION_FAILURE"},
    )
    first, earlier, target, suffix = report["steps"]
    assert (earlier["status"], target["status"], suffix["status"]) == (
        "PREVALIDATION_FAILED", "RESOURCE_EXHAUSTED", "UNATTEMPTED",
    )
    assert report["dm_b"]["effective_mode"] == "dm-b"
    assert report["execution"] == {
        "total_steps": 4, "attempted_steps": 3, "completed_steps": 1, "committed_steps": 1,
        "delivered_steps": 3, "failed_steps": 2, "unattempted_steps": 1,
    }
    assert first == positive["steps"][0]
    for field in ("graph_state", "codec_state"):
        assert first[field] == earlier[field] == target[field]
    assert target["commit_status"] == "NOT_COMMITTED"
    assert not target["entered_tuples"] and not target["exited_tuples"]
    assert allocation_phase(target, member)[0] == phase
    return str(out.relative_to(folder.parent))


def allocation_sweep(build, evidence):
    binary = build / "rapidflow_apx_dm_b_fault_tests"
    evidence.mkdir()
    completed = set()
    rows = []
    for deleting in (False, True):
        op = "DEL" if deleting else "INS"
        work = allocation_workload(deleting)
        truth = m0_steps(work)
        folder = evidence / op
        folder.mkdir()
        inp = folder / "workload.json"
        save(inp, work)
        positive_path = folder / "positive.json"
        code, positive = native(folder, binary, "positive", ["normal", 1, inp, positive_path],
                                positive_path, [inp])
        assert code == 0 and positive["dm_b"]["effective_mode"] == "dm-b"
        check_raw_uniqueness(positive)
        verify_m0(positive, truth, work["case_id"], "m2")
        assert positive["execution"]["committed_steps"] == 3
        for member in range(2):
            for ordinal in range(1, 13):
                name = f"m{member}_a{ordinal}"
                output = folder / f"{name}.json"
                args = ["sink", 1, inp, output, "json", "correctness", member, ordinal]
                verdict = "FAIL"
                probe, phase, error, counts = "UNEXPECTED_FAILURE", "", "", (None,) * 5
                code, hits, armed, reason_report = None, None, None, ""
                try:
                    code, report = native(folder, binary, name, args, output, [inp])
                    stdout = (folder / f"{name}.stdout").read_text()
                    match = re.search(r"actual_sink_allocation_failures=(\d+)\nsink_probe=(\w+) "
                                      r"target_member=(\d+) allocation_ordinal=(\d+) armed_calls=(\d+)", stdout)
                    assert match is not None, stdout
                    hits, probe, target_member, target_ordinal, armed = match.groups()
                    assert (int(target_member), int(target_ordinal), int(armed)) == (member, ordinal, 1)
                    if probe == "FAULT_NOT_REACHED":
                        assert code == 0 and int(hits) == 0
                        check_raw_uniqueness(report)
                        verify_m0(report, truth, work["case_id"], "m2")
                        assert report["execution"] == positive["execution"]
                        assert report["dm_b"] == positive["dm_b"]
                        verdict = "NO_HIT"
                    else:
                        assert probe == "FAULT_REACHED" and code == 5 and int(hits) == 1
                        assert report["status"] == "FAIL" and report["error_category"] == "RESOURCE_LIMIT_ERROR"
                        # The pinned reporter emits terminal_resource_failure only when a prior
                        # error has precedence. The primary-allocation path reports bad_alloc.
                        assert report["error_message"] == "std::bad_alloc"
                        assert report["dm_b"]["effective_mode"] == "dm-b"
                        assert report["execution"] == {
                            "total_steps": 3, "attempted_steps": 2, "completed_steps": 1, "committed_steps": 1,
                            "delivered_steps": 2, "failed_steps": 1, "unattempted_steps": 1,
                        }
                        first, target, suffix = report["steps"]
                        assert first == positive["steps"][0]
                        assert (target["status"], target["error_category"], target["commit_status"]) == (
                            "RESOURCE_EXHAUSTED", "RESOURCE_LIMIT_ERROR", "NOT_COMMITTED")
                        assert target["error"] == "std::bad_alloc"
                        assert not target["entered_tuples"] and not target["exited_tuples"]
                        for field in ("graph_state", "codec_state"):
                            assert target[field] == first[field]
                        assert suffix["status"] == "UNATTEMPTED" and "dm_b" not in suffix
                        assert target["dm_b"]["member_visits"] == member + 1
                        phase, counts = allocation_phase(target, member)
                        required_class = op, member, phase
                        if required_class not in completed:
                            reason_report = verify_terminal_reason(folder, binary, work, member, ordinal, phase, positive)
                            completed.add(required_class)
                        verdict = "PASS"
                except (AssertionError, KeyError, OSError, ValueError, TypeError) as exc:
                    error = repr(exc)
                rows.append((op, member, ordinal, code, hits, armed, probe, phase, *counts,
                             verdict, error, str(output.relative_to(evidence)), reason_report))
    with (evidence / "results.csv").open("w", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(("op", "member", "ordinal", "exit", "hits", "armed_calls", "probe", "phase",
                         "raw", "unique", "staged", "discarded", "committed", "verdict", "error", "report", "reason_report"))
        writer.writerows(rows)
    expected = {(op, member, phase) for op in ("INS", "DEL") for member in range(2)
                for phase in ("before_raw", "after_raw", "after_unique")}
    print(f"Allocation probes={len(rows)} required phases={len(completed)}/{len(expected)}")
    return int(completed != expected or any(row[-4] == "FAIL" for row in rows))


def patch(original, changed, before, after):
    return "".join(difflib.unified_diff(original.splitlines(keepends=True),
                                        changed.splitlines(keepends=True), before, after))


def observer_control(build, evidence):
    evidence.mkdir()
    production_path = ROOT / "extensions/rapidflow_apx/src/m2_event_engine.cpp"
    production = production_path.read_text()
    seam = "#ifdef APX_DM_B_TEST_ACCESS\n        dm_b_test::emit(sink, scratch);"
    observer = """        const auto& representative = orbit.plan.anchors()[orbit.representative];
        const auto& anchor = orbit.plan.anchors()[member];
        if (scratch[anchor.source] != mapping[representative.source] ||
            scratch[anchor.target] != mapping[representative.target]) {
            throw InvariantViolationException("M_FORWARD per-member anchor image");
        }
"""
    assert production.count(seam) == 1
    inverse = production.replace(seam, observer + seam)
    change = "inverse = orbit.plan.inverse(member);"
    assert inverse.count(change) == 1
    forward = inverse.replace(change, "inverse = orbit.plan.forward(member);")
    for name, changed in (("observer", inverse), ("inverse", inverse), ("forward", forward)):
        (evidence / f"{name}.patch").write_text(patch(production, changed, "production", name))
    (evidence / "variants.diff").write_text(patch(inverse, forward, "inverse", "forward"))
    (evidence / "production.sha256").write_text(f"{sha(production_path)}  {production_path}\n")
    entry = next(row for row in load(build / "compile_commands.json")
                 if "rapidflow_apx_engine_objects.dir/src/m2_event_engine.cpp.o" in row["command"])
    linker = shlex.split((build / "CMakeFiles/rapidflow_apx_native.dir/link.txt").read_text())
    work = fixture("K4", 0)
    truth = m0_steps(work)
    inp = evidence / "K4_k0.json"
    save(inp, work)
    for name, content in (("inverse", inverse), ("forward", forward)):
        folder = evidence / name
        folder.mkdir()
        src, obj, archive, binary = [folder / part for part in
                                     ("observer.cpp", "observer.o", "isolated.a", "observer")]
        src.write_text("// TEST_ONLY_MUTANT_NOT_FOR_PRODUCTION\n" + content)
        args = shlex.split(entry["command"])
        args[args.index("-o") + 1], args[-1] = str(obj), str(src)
        assert run(folder, "compile", ["timeout", "120", *args], Path(entry["directory"])) == 0
        base = build / "rapidflow_apx_lib/librapidflow_apx_foundation.a"
        assert run(folder, "copy", ["cp", base, archive]) == 0
        assert run(folder, "drop", ["ar", "d", archive, "m2_event_engine.cpp.o"]) == 0
        args = [str(archive) if arg.endswith("librapidflow_apx_foundation.a") else
                f"-Wl,-Map,{folder / 'observer.map'}" if arg.startswith("-Wl,-Map,") else arg
                for arg in linker]
        args[args.index("-o") + 1] = str(binary)
        args.insert(args.index(str(archive)), str(obj))
        assert run(folder, "link", ["timeout", "120", *args], build) == 0
        out = folder / "report.json"
        cli = ["--engine", "m2", "--anchor-mode", "dm-b", "--workload", inp, "--output", out]
        code, report = native(folder, binary, "run", cli, out, [inp])
        assert report["dm_b"]["effective_mode"] == "dm-b"
        if name == "inverse":
            assert code == 0
            check_raw_uniqueness(report)
            verify_m0(report, truth, work["case_id"], "m2")
            assert [len(step[key]) for step, key in zip(report["steps"], ("entered_tuples", "exited_tuples"),
                                                       strict=True)] == [24, 24]
            outcome = {"entered": 24, "exited": 24, "m0": "PASS", "raw_uniqueness": "PASS"}
        else:
            target, suffix = report["steps"]
            assert code == 6 and target["status"] == "INVARIANT_VIOLATION"
            assert "M_FORWARD per-member anchor image" in target["error"]
            assert target["dm_b"]["expanded_mappings_staged"] == 2 and target["dm_b"]["member_visits"] == 3
            assert [target["step_counters"][key] for key in (
                "raw_emissions", "unique_emissions", "committed_emissions", "discarded_emissions")] == [2, 2, 0, 2]
            assert target["commit_status"] == "NOT_COMMITTED" and not target["entered_tuples"]
            assert suffix["status"] == "UNATTEMPTED" and report["execution"]["committed_steps"] == 0
            assert [e for e in target["graph_state"]["edges"] if (e["u"], e["v"]) == (-7, 10)] == []
            outcome = {"staged_before_failure": 2, "failure": target["error"], "rollback": "PASS"}
        save(folder / "verdict.json", dict(outcome, exit=code, binary_sha256=sha(binary), verdict="PASS"))
    print("Matched inverse and forward observer controls PASS")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("control", choices=("allocation", "observer"))
    parser.add_argument("--build", type=Path, required=True)
    parser.add_argument("--evidence", type=Path, required=True)
    opts = parser.parse_args()
    run_control = allocation_sweep if opts.control == "allocation" else observer_control
    return run_control(opts.build.resolve(), opts.evidence.resolve())


if __name__ == "__main__":
    raise SystemExit(main())
