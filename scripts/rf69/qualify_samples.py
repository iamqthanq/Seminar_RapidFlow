#!/usr/bin/env python3
"""Validate the seven RF65 sample invocations under a bounded Linux CPU launcher."""
import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import platform
import resource
import shutil
import subprocess
import sys
import time

from dstar_oracle import DStarDynamicOracle, DStarGraph, DStarUpdate
from reference import summarize

CASES = ("SPARSE_RAW_rev", "T3_k1_rev", "UNICODE_EXACT", "unchanged_boundary", "TYPED_MIX")
BINARY = "7881fecc37b99803765a2cf875c09c4e4e1c0f66688ba3102c32dd09913bfb29"
SOURCE = ("141b9e3d3b55db20b95070a88e543d3cb260baa4",
          "8194355b29d463c50a2d3b35d6d399122bbec701", "2ea4f4c35bcee95940a5e6c17a74a2a111afc2c1")
DIGEST = "if3-siphash24-le-v1"
FLAGS = ["--engine", "m2", "--anchor-mode", "dm-b", "--frontier-order", "legacy",
         "--candidate-validation", "legacy", "--nlf-mode", "none", "--neighbor-mode", "legacy"]
ENV_LIMIT = (768 * 2**20, 16 * 2**20, 15)


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def read(path):
    return json.loads(path.read_text())


def write(path, data):
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def check_file(path, digest):
    require(sha(path) == digest, f"file hash mismatch: {path.name}")


def verify_manifest(root):
    expected = {}
    for line in (root / "SHA256SUMS").read_text().splitlines():
        digest, name = line.split("  ", 1)
        path = root / name
        require(not Path(name).is_absolute() and ".." not in Path(name).parts and name not in expected,
                "invalid manifest path")
        check_file(path, digest)
        expected[name] = digest
    files = {p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file()}
    require(files == set(expected) | {"SHA256SUMS"}, "package manifest coverage")
    return expected


def expected(work):
    query, initial = (DStarGraph.from_dict(work[key]) for key in ("query", "initial_graph"))
    oracle = DStarDynamicOracle(query, initial, work["k"])
    steps = []
    for update in work["updates"]:
        op = {"+": "INSERT", "INSERT": "INSERT", "-": "DELETE", "DELETE": "DELETE"}[update["op"]]
        delta = oracle.apply_update(DStarUpdate(op, update["u"], update["v"], update["label"]))
        entered, exited = sorted(delta.entered), sorted(delta.exited)
        digest = summarize([(1, t) for t in entered] + [(2, t) for t in exited])
        steps.append(dict(entered_tuples=list(map(list, entered)), exited_tuples=list(map(list, exited)),
                          if3=digest))
    return dict(query_canonical_order=sorted(query.vertices), steps=steps)


def exact(obj, fields, reason):
    require(all(k in obj and type(obj[k]) is type(v) and obj[k] == v for k, v in fields.items()), reason)


def admit_flags(flags):
    require(flags == FLAGS, "C1 configuration flags")


def verify_report(report, work, oracle, transport, hashes, code):
    exact(report, dict(engine="m2", requested_nlf_mode="none", effective_nlf_mode="none",
                       requested_neighbor_mode="legacy", effective_neighbor_mode="legacy",
                       execution_purpose="correctness", profiling_enabled=False,
                       configuration_status="SUCCESS", configuration_initialized=True), "C1 native context")
    require("frontier_order" not in report, "unexpected frontier mode")
    require("candidate_validation" not in report, "unexpected candidate validation")
    exact(report["dm_b"], dict(requested_mode="dm-b", effective_mode="dm-b", metadata_status="COMPLETE",
                               fallback_reason=None, counters_available=True), "active C1 or fallback")
    exact(report, dict(if3_digest_version=DIGEST), "wrong digest version")
    exact(report, dict(case_id="data" if transport == "raw" else work["case_id"]), "case identity")
    exact(report["resource_policy"], dict(name="full", effective_address_space_limit_bytes=ENV_LIMIT[0],
                                         effective_wall_timeout_seconds="none"), "resource envelope")
    if transport in ("json", "budget"):
        exact(report, dict(raw_input_sha256=hashes["workload"]), "native input hash")
    else:
        exact(report["input_provenance"], hashes, "native input hash")
    n = len(work["updates"])
    budget = transport == "budget"
    exact(report["work_budget"], dict(effective_limit=1 if budget else "unlimited"), "native work cap")
    require(code == (4 if budget else 0), "incorrect native exit")
    category = "WORK_BUDGET_EXCEEDED" if budget else "NONE"
    exact(report, dict(status="FAIL" if budget else "SUCCESS", error_category=category), "report lifecycle")
    exact(report["execution"], dict(total_steps=n, attempted_steps=1 if budget else n,
        committed_steps=0 if budget else n, completed_steps=0 if budget else n, delivered_steps=1 if budget else n,
        failed_steps=int(budget), unattempted_steps=n-1 if budget else 0), "incomplete result accounting")
    if budget:
        exact(report, dict(first_failing_step_index=0, first_failure_category=category), "failure identity")
    else:
        require(not any(k.startswith("first_fail") for k in report) and report["error_message"]=="",
                "unexpected success failure metadata")
    coordinates = report["query_canonical_order"]
    require(coordinates == oracle["query_canonical_order"] and all(type(x) is int for x in coordinates),
            "original query coordinates")
    require(len(report["steps"]) == n, "step record count")
    for i, (step, change, answer) in enumerate(zip(report["steps"], work["updates"], oracle["steps"])):
        update = dict(change, op={"INSERT": "+", "DELETE": "-"}.get(change["op"], change["op"]))
        exact(step, dict(step_index=i, **update), "step identity")
        if budget:
            exact(step, dict(status="CALLBACK_ABORTED" if i==0 else "UNATTEMPTED", commit_status="NOT_COMMITTED",
                             error_category=category if i==0 else "NONE", entered_tuples=[], exited_tuples=[]),
                  "failed/suffix lifecycle")
            require("if3" not in step, "failed step published digest")
            if i==0:
                require(step["step_counters"]["committed_emissions"]==0 and step["error"] and
                        step["error"]==report["first_failure_message"]==report["error_message"], "failure accounting")
                graph = step["graph_state"]
                initial = work["initial_graph"]
                vertices = lambda g: sorted((v["id"], v["label"]) for v in g["vertices"])
                edges = lambda g: sorted((min(e["u"], e["v"]), max(e["u"], e["v"]), e["label"]) for e in g["edges"])
                require(vertices(graph)==vertices(initial) and edges(graph)==edges(initial), "graph rollback")
            else:
                require(not step["error"] and not any(k in step for k in ("graph_state","codec_state","step_counters")),
                        "unexpected suffix execution")
            continue
        exact(step, dict(status="SUCCESS", commit_status="COMMITTED", error_category="NONE", error=""),
              "step completion")
        counts = 0
        for field in ("entered_tuples","exited_tuples"):
            values = step[field]
            require(all(len(t)==len(coordinates) and all(type(v) is int for v in t) and len(set(t))==len(t)
                        for t in values), "invalid ordered tuple")
            require(len(set(map(tuple, values)))==len(values), "duplicate event")
            require(sorted(values)==answer[field], "independent M0 discrepancy")
            counts += len(values)
        exact(step, dict(if3=answer["if3"]), "independent IF-3 discrepancy")
        exact(step["step_counters"], dict(committed_emissions=counts), "committed emission count")


def commands(folder, transport, root, manifest):
    def pin(path):
        check_file(path, manifest[path.relative_to(root).as_posix()])
        return sha(path)

    if transport in ("json","budget"):
        work = folder / "workload.json"
        return ["--workload", str(work)] + (["--max-work", "1"] if transport=="budget" else []), {"workload":pin(work)}
    if transport == "raw":
        files = [folder / name for name in ("data.graph","query.graph","stream.update")]
        return ["-d", str(files[0]), "-q", str(files[1]), "-u", str(files[2]), "-k", "0"], dict(
            zip(("data_graph_sha256","query_graph_sha256","stream_sha256"), map(pin, files)))
    path, = (folder / "dataset/runs").glob("*/manifest.json")
    names = ("data_graph","query_graph","stream","codec")
    return ["--manifest", str(path)], {"manifest_sha256":pin(path), **{
        name+"_sha256":pin((path.parent / read(path)[name+"_path"]).resolve()) for name in names}}


def launch(out, binary, flags, identity):
    cmd = [str(binary), *FLAGS, "--execution-purpose", "correctness", "--resource-policy", "full",
           "--if3-digest", *flags, "--output", str(out.with_suffix(".json"))]
    rss = out.with_suffix(".time")
    address, size, seconds = ENV_LIMIT
    launcher = ["/usr/bin/time", "-f", "%M", "-o", str(rss), "timeout", "--kill-after=1",
                str(seconds), "prlimit", f"--as={address}", f"--fsize={size}", "--", *cmd]
    start = time.time_ns()
    mono_start = time.monotonic_ns()
    with out.with_suffix(".log").open("w") as log:
        proc = subprocess.run(launcher, stdout=log, stderr=subprocess.STDOUT, check=False)
    mono_end = time.monotonic_ns()
    end = time.time_ns()
    report = out.with_suffix(".json")
    try:
        native = read(report) if report.is_file() else {}
    except (ValueError, UnicodeError):
        native = {}
    peak = rss.read_text().splitlines()[-1] if rss.is_file() and rss.stat().st_size else ""
    receipt = dict(identity, invocation=cmd, launcher=launcher, exit=proc.returncode, start_ns=start,
                   end_ns=end, monotonic_start_ns=mono_start, monotonic_end_ns=mono_end,
                   wall_ns=mono_end-mono_start, peak_rss_kib=int(peak) if peak.isdigit() else None,
                   address_space_bytes=address, output_file_cap_bytes=size, timeout_seconds=seconds,
                   native_status=native.get("status"), execution=native.get("execution"),
                   report_sha256=sha(report) if report.is_file() else None)
    write(out.with_suffix(".receipt.json"), receipt)
    require(receipt["peak_rss_kib"] is not None, "missing RSS receipt")
    return proc.returncode, native


def minimum_environment(out, binary):
    details = dict(platform=platform.platform(), architecture=platform.machine(), python=sys.version,
                   cpu_count=os.cpu_count(), cpu_model=Path("/proc/cpuinfo").read_text().split("model name",1)[-1].splitlines()[0].strip(": \t"),
                   memory=Path("/proc/meminfo").read_text().splitlines()[0],
                   stack_limits=resource.getrlimit(resource.RLIMIT_STACK), timestamp=datetime.now(timezone.utc).isoformat())
    for tool in ("/usr/bin/time", "timeout", "prlimit", "ldd"):
        require(shutil.which(tool) is not None, f"missing launcher tool: {tool}")
    dep = subprocess.run(["ldd", str(binary)], text=True, capture_output=True, timeout=10)
    details.update(ldd_exit=dep.returncode, ldd=dep.stdout + dep.stderr)
    write(out/"environment.json", details)
    require(os.access(binary, os.X_OK), "executable permission missing")
    require(dep.returncode==0 and "not found" not in details["ldd"], "shared library dependency unavailable")
    smoke = subprocess.run([str(binary), "--help"], text=True, capture_output=True, timeout=10)
    (out/"native-help.txt").write_text(smoke.stdout + smoke.stderr)
    require(smoke.returncode==0 and "--anchor-mode" in smoke.stdout, "native smoke failed")


def qualify(root, output, rebuild):
    manifest = verify_manifest(root)
    release = read(root/"RELEASE_IDENTITY.json")
    exact(release, dict(binary_sha256=BINARY, built_source_commit=SOURCE[0], built_source_tree=SOURCE[1],
                        upstream_commit=SOURCE[2], freeze_status="PROPOSED_FOR_FINAL_FREEZE"), "release identity")
    admit_flags(release["required_cli_flags"])
    config = {flag[2:].replace("-","_"):value for flag,value in zip(FLAGS[::2],FLAGS[1::2])}
    require(read(root/"CONFIGURATION.json")==release["configuration"]==config, "package configuration")
    binary = root/"bin/rapidflow_apx_native"
    check_file(binary, BINARY)
    profile = "PINNED_RF65_RELEASE"
    if rebuild:
        rebuilt = read(rebuild/"REBUILD_IDENTITY.json")
        exact(rebuilt, dict(kind="RF65_SOURCE_REBUILD_CANDIDATE", build_source_commit=SOURCE[0],
                            build_source_tree=SOURCE[1], upstream_commit=SOURCE[2]), "rebuild source pin")
        check_file(rebuild/"build.log", rebuilt["build_log_sha256"])
        binary = rebuild/"build/rapidflow_apx_native"
        check_file(binary, rebuilt["binary_sha256"])
        profile = rebuilt["kind"]
    output.mkdir()
    minimum_environment(output, binary)
    results = []
    for case in CASES:
        folder = root/"examples"/case
        path = folder/"workload.json"
        check_file(path, manifest[path.relative_to(root).as_posix()])
        work = read(path)
        oracle = expected(work)
        require(oracle == read(root/"expected"/f"{case}.json"), "precomputed oracle drift")
        transports = ("json","raw","managed","budget") if case=="SPARSE_RAW_rev" else ("json",)
        for transport in transports:
            flags, hashes = commands(folder, transport, root, manifest)
            out = output/f"{case}-{transport}"
            code, report = launch(out, binary, flags, dict(case=case, transport=transport, input_hashes=hashes,
                binary_sha256=sha(binary), binary_role=profile, build_source_commit=SOURCE[0],
                build_source_tree=SOURCE[1], upstream_commit=SOURCE[2]))
            verify_report(report, work, oracle, transport, hashes, code)
            results.append(dict(case=case, transport=transport, exit=code,
                                verdict="EXPECTED_WORK_LIMIT" if transport=="budget" else "PASS",
                                suite="RF69_TYPED_EXTENSION" if case=="TYPED_MIX" else "RF65_SEVEN"))
    write(output/"summary.json", dict(status="PASS", binary_role=profile, binary_sha256=sha(binary), cases=results,
        kaggle_qualification="PENDING_TARGET_REVIEW", official_measurement_authorized=False))
    return results


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=lambda s:Path(s).resolve())
    parser.add_argument("--package", type=lambda s:Path(s).resolve(), default=Path(__file__).resolve().parents[1])
    parser.add_argument("--rebuild-dir", type=lambda s:Path(s).resolve())
    args = parser.parse_args()
    print(json.dumps(qualify(args.package,args.output,args.rebuild_dir), ensure_ascii=False))
