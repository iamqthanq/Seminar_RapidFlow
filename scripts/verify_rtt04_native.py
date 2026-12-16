#!/usr/bin/env python3
"""RF58 exact native differential against M0, frozen V2 and pre-B."""
import argparse
from collections import Counter
import json
from pathlib import Path

from dstar_oracle import DStarGraph
from verify_dm_b import execute, raw_eligible
from verify_if3 import check_steps, no_digest
from verify_native_graph_controls import convert
from verify_native_graph_input import m0_steps, normalize_timing, raw_args, save, sha, verify_m0
from verify_rtt03_native import graph_from_archive

MODES = {"F00": ("legacy","legacy"), "F01": ("legacy","static"), "F02": ("legacy","order-c"),
         "F10": ("dm-b","legacy"), "F11": ("dm-b","static"), "F12": ("dm-b","order-c")}
HIST = ("F00","F01","F10","F11")


def cases(earlier, current, focused):
    initial = json.loads(earlier.read_text())
    for group, work in initial:
        if not focused or group in ("topology","typed","hand") or work["case_id"] in ("K33-k2-03-r1-s3","invalid-k"):
            yield group, work
    for entry in json.loads(current.read_text())["workloads"]:
        if not entry["case"].startswith("RF58-"):
            continue
        updates = [dict(u, op="+" if u["op"]=="INSERT" else "-") for u in entry["updates"]]
        yield "rf58", dict(case_id=entry["case"], k=entry["k"], updates=updates,
                           query=graph_from_archive(entry["query"]), initial_graph=graph_from_archive(entry["data"]))


def check_executions(folder, work, fmt, flags, binaries, full):
    expected = work.get("expected_exit_code",0)
    truth = None if expected else m0_steps(work)
    reports = {}
    for mode, (anchor, frontier) in MODES.items():
        configs = [("candidate", binaries[0], ["--anchor-mode",anchor,"--frontier-order",frontier])]
        if mode in HIST:
            configs.append(("pre", binaries[1], ["--anchor-mode",anchor,"--frontier-order",frontier]))
        if mode == "F00" and fmt == "json":
            configs.append(("frozen", binaries[2], []))
        for role, (binary, identity), cli in configs:
            digest = role != "frozen"
            rc, report = execute(folder,binary,f"{fmt}-{role}-{mode}",[
                "--engine","m2", *flags, *cli, *(["--resource-policy","full"] if full else []),
                *(["--if3-digest"] if digest else [])],identity)
            assert rc == expected and report and report["error_category"] == work.get("expected_error_category","NONE"), (role,mode,rc)
            reports[role,mode] = report
            if truth is not None:
                if digest:
                    check_steps(report,truth,work["case_id"])
                else:
                    verify_m0(report,truth,work["case_id"],"m2")
                if mode in ("F02","F12"):
                    stats = report["frontier_order"]
                    assert stats["effective"] == "order-c" and stats["effective_anchor"] == anchor, stats
                    assert stats["degree_strategy"] == "A1"
                    assert stats["work_exhausted_steps"] == 0
                    assert stats["work_units"] == sum(stats[k] for k in
                        ("selector_probes","degree_reads","base_entries_scanned","overlay_entries_scanned",
                         "score_comparisons","scratch_entries_cleared"))
        if mode in HIST:
            assert normalize_timing(reports["candidate",mode]) == normalize_timing(reports["pre",mode]), ("feature-off parity",mode)
    if ("frozen","F00") in reports:
        assert no_digest(reports["pre","F00"]) == normalize_timing(reports["frozen","F00"])
    for current, prior in (("F02","F00"),("F12","F10")):
        assert [s.get("codec_state") for s in reports["candidate",current]["steps"]] == [
            s.get("codec_state") for s in reports["pre",prior]["steps"]]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("candidate","pre-b","frozen","rf56-manifest","rf58-manifest","output"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--focused", action="store_true")
    p.add_argument("--full-resource", action="store_true")
    a = p.parse_args()
    a.output.mkdir()
    workloads = list(cases(a.rf56_manifest,a.rf58_manifest,a.focused))
    save(a.output/"manifest.json",workloads)
    binaries = [(x,sha(x)) for x in (a.candidate,a.pre_b,a.frozen)]
    count = Counter()
    with (a.output/"results.jsonl").open("w") as out:
        for group,work in workloads:
            case = work["case_id"]
            folder = a.output/group/case
            folder.mkdir(parents=True)
            inp = folder/"workload.json"
            save(inp,work)
            fmt = "json"
            reason = None
            try:
                check_executions(folder,work,fmt,["--workload",inp],binaries,a.full_resource)
                if a.focused and group in ("typed","topology") and not work.get("expected_exit_code"):
                    if raw_eligible(work):
                        fmt = "raw"
                        check_executions(folder,work,fmt,raw_args(folder,work),binaries,a.full_resource)
                    fmt = "managed"
                    dest = folder/"managed"
                    dest.mkdir()
                    check_executions(folder,work,fmt,["--manifest",convert(dest,work)],binaries,a.full_resource)
                status = "EXPECTED_REJECTION" if work.get("expected_exit_code") else "PASS"
            except (ValueError,AssertionError,KeyError) as exc:
                status,reason = "FAIL",repr(exc)
            rows = len(list(folder.glob("*.attempt.json")))
            out.write(json.dumps(dict(case=case,group=group,status=status,transport=fmt,reason=reason,
                                      attempts=rows,input_sha256=sha(inp)))+"\n")
            out.flush()
            count[status] += 1
    print(dict(count), flush=True)
    return int(bool(count["FAIL"]))


if __name__ == "__main__":
    raise SystemExit(main())
