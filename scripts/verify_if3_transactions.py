#!/usr/bin/env python3
"""RF54 rollback, duplicate, actual allocator and adapter transport checks."""
from argparse import ArgumentParser
import copy
import os
from pathlib import Path
import sys

from verify_dm_b import fixture
from verify_dm_b_review import native
from verify_if3 import check_steps
from verify_native_graph_controls import convert
from verify_native_graph_input import m0_steps, raw_args, save


def rollback_workload(deleting):
    work = fixture("K4", 0)
    ins, delete = work["updates"]
    work["initial_graph"]["vertices"] += [{"id": 1201, "label": 7}, {"id": 2002, "label": 7}]
    if deleting:
        work["initial_graph"]["edges"].append({"u": ins["u"], "v": ins["v"], "label": 0})
    target = delete if deleting else ins
    work["continue_on_error"] = True
    work["updates"] = [{"op": "+", "u": 1201, "v": 2002, "label": 1}, target, dict(target)]
    return work


def check_rejected(report, status, terminal, discarded):
    before, failing, suffix = report["steps"]
    assert before["commit_status"] == "COMMITTED"
    assert before["if3"]["digest"] == {"count": 0, "sum_h1": "0" * 16, "xor_h2": "0" * 16}
    assert failing["status"] == status and failing["commit_status"] == "NOT_COMMITTED"
    assert "if3" not in failing and not failing["entered_tuples"] and not failing["exited_tuples"]
    assert failing["graph_state"] == before["graph_state"] and failing["codec_state"] == before["codec_state"]
    assert failing["step_counters"]["discarded_emissions"] == discarded
    if terminal:
        assert suffix["status"] == "UNATTEMPTED" and "if3" not in suffix
    else:
        assert suffix["commit_status"] == "COMMITTED" and suffix["if3"]["digest"]["count"] == 24


def verify_faults(opts, deleting):
    name = "delete" if deleting else "insert"
    work = rollback_workload(deleting)
    truth = m0_steps(dict(work, updates=work["updates"][::2]))
    case = opts.evidence / name
    case.mkdir()
    for tag in ("BEFORE_PUBLISH", "prevalidation"):
        if opts.sanitized:
            continue  # Standard bounded native CLI cannot run under ASan's address space.
        data = copy.deepcopy(work)
        if tag == "BEFORE_PUBLISH":
            data["updates"][1]["fault"] = tag
            data["updates"][2]["fault"] = "NONE"
            status, discarded = "FAULT_INJECTED", 24
        else:
            data["updates"][1]["v"] = 503
            status, discarded = "PREVALIDATION_FAILED", 0
        inp, out = case / f"{tag}.input.json", case / f"{tag}.json"
        save(inp, data)
        cmd = ["--engine", "m2", "--anchor-mode", "dm-b", "--if3-digest",
               "--workload", inp, "--output", out]
        rc, record = native(case, opts.native, tag, cmd, out, [inp])
        assert rc == 6
        check_rejected(record, status, False, discarded)
        check_steps(dict(record, steps=record["steps"][::2]), truth, name)
        print(name, tag, "PASS")
    os.environ["RF54_TEST_IF3_DIGEST"] = "1"
    inp = case / "injected.input.json"
    save(inp, work)
    for tag, status, terminal, discarded in (
        ("duplicate", "CALLBACK_ABORTED", False, 1),
        ("mid", "FAULT_INJECTED", False, 1),
        ("sink", "RESOURCE_EXHAUSTED", True, 1),
    ):
        out = case / f"{tag}.json"
        flags = ["json", "correctness", "1", "10"] if tag == "sink" else []
        rc, result = native(case, opts.fault, tag, [tag, 1, inp, out, *flags], out, [inp])
        assert rc == (5 if terminal else 6)
        check_rejected(result, status, terminal, discarded)
        if terminal:
            assert "sink_probe=FAULT_REACHED" in (case / f"{tag}.stdout").read_text()
            assert result["steps"][1]["step_counters"]["unique_emissions"] == 2
        else:
            check_steps(dict(result, steps=result["steps"][::2]), truth, name)
        print(name, tag, "PASS")
    del os.environ["RF54_TEST_IF3_DIGEST"]


def extreme_workload():
    work = fixture("K4", 0)
    work["case_id"] = "int64_coordinates"
    remap = {v["id"]: t for v, t in zip(work["initial_graph"]["vertices"],
                                         (-2**63, -1, 0, 2**63-1), strict=True)}
    for vertex in work["initial_graph"]["vertices"]:
        vertex["id"] = remap[vertex["id"]]
    for relation in work["initial_graph"]["edges"] + work["updates"]:
        relation["u"], relation["v"] = remap[relation["u"]], remap[relation["v"]]
    return work


def transports(opts):
    from verify_dm_b import review_fixtures

    cases = [x for x in review_fixtures() if not x["case_id"].endswith("_rev")]
    for work in [fixture("K4", 0), extreme_workload(), *cases]:
        folder = opts.evidence / work["case_id"]
        folder.mkdir()
        truth = m0_steps(work)
        inp = folder / "source.json"
        save(inp, work)
        manifest = convert(folder, work)
        formats = [("json", ["--workload", inp], [inp]),
                   ("managed", ["--manifest", manifest], [manifest])]
        if work["case_id"] in ("K4_k0", "SPARSE_RAW", "int64_coordinates"):
            formats.append(("raw", raw_args(folder, work), [
                folder / name for name in ("data.graph", "query.graph", "stream.update")]))
        for fmt, flags, inputs in formats:
            for mode in ("legacy", "dm-b"):
                run_name = f"{fmt}-{mode}"
                out = folder / f"{run_name}.json"
                args = ["--engine", "m2", "--anchor-mode", mode, "--if3-digest", "--output", out, *flags]
                rc, report = native(folder, opts.native, run_name, args, out, inputs)
                assert rc == 0
                check_steps(report, truth, work["case_id"])
                print(work["case_id"], run_name, "PASS")


def main():
    parser = ArgumentParser(description=__doc__)
    for field in ("native", "fault", "evidence"):
        parser.add_argument(f"--{field}", type=Path, required=True)
    parser.add_argument("--sanitized", action="store_true")
    opts = parser.parse_args()
    opts.evidence.mkdir()
    for deleting in (False, True):
        verify_faults(opts, deleting)
    if not opts.sanitized:
        transports(opts)


if __name__ == "__main__":
    main()
