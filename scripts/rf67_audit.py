#!/usr/bin/env python3
"""Reconcile RF67 attempt bindings and verified reports against sealed schedules."""
import argparse
from collections import Counter
from copy import deepcopy
import gzip
import hashlib
import json
from pathlib import Path

from rf67_campaign import (LIMIT, command, completed, key, ledger, require,
                            scoped_plan, verify_output, flat_counters, invariant_pairs,
                            sealed_read, selection_result, delivery_allocation_failure, verify_work_budget)
from rf67_integrity import native_context, native_timing, timing_receipt
from verify_e2_final_qualification import expected_states, validate_steps
from verify_native_graph_input import load, m0_steps, save, sha

PHASES=("correct","development-check","screen","confirm","holdout-check","holdout","if3","profile","preservation")


def read_report(row):
    with gzip.open(row["report"],"rb") as f:
        raw=f.read()
    require(hashlib.sha256(raw).hexdigest()==row["report_sha256"] and len(raw)==row["report_bytes"],
            "report byte binding")
    return raw


def audit_attempt(plan,row,spec,folder,work,report_data=None,truth=None,semantic=False,details=None,reference=None,time_receipt=None):
    require(row["spec"]==spec,"attempt key, source/binary/input or track binding")
    require("prefix_completeness_status" not in row,"unverified prefix completeness claim")
    if not row["launch"]:
        require(row["status"] in ("UNATTEMPTED","FAIL","PRECHECK_OUTPUT_CENSORED"),"unlaunched classified as complete")
        require(not any(field in row for field in ("report","command","launcher","exit","wall_ns")),
                "non-launch contains execution receipts")
        return None
    observed_host=row["host"]
    expected_host_vote=(observed_host["load"][0]<=observed_host["cpus"]
                        and observed_host["available_kib"]>=1024**2)
    require(observed_host["rankable"]==expected_host_vote,"host block eligibility")
    expected=command(plan,spec,folder/"report.json")
    require(row["command"]==expected,"command or source executable binding")
    receipt=folder/"time.txt"
    launch=["/usr/bin/time","-f","%M %U %S %e","-o",str(receipt),"timeout","--kill-after=1",
         str(LIMIT["seconds"]),"prlimit",f"--as={LIMIT['address_mib']*1024**2}",
         f"--fsize={LIMIT['file_mib']*1024**2}","--",*expected]
    require(row["launcher"]==launch,"launcher resource binding")
    if completed(row):
        require(row["exit"]==0,"censored promoted to complete")
    timings=timing_receipt(row,receipt if time_receipt is None else time_receipt)
    if details is not None:
        details.update(timings,receipt_consistency_status="VERIFIED")
    if row.get("report"):
        require(Path(row["report"])==folder/"report.json.gz","report path")
        raw=read_report(row) if report_data is None else report_data
        require(hashlib.sha256(raw).hexdigest()==row["report_sha256"] and len(raw)==row["report_bytes"],
                "report byte binding")
        try:
            report=json.loads(raw)
        except ValueError:
            report=None
    else:
        report=None
    if completed(row):
        require(row["exit"]==0 and report is not None and receipt.is_file(),"censored promoted to complete")
        actual=native_context(spec,plan["cases"][spec["case"]],plan["arms"][spec["arm"]],report,work,
                              LIMIT["address_mib"]*1024**2)
        require(actual==row["effective"],"effective mode meta")
        require((tuple(actual)==tuple(plan["arms"][spec["arm"]]))==(row["status"]=="PASS"),
                "fallback promoted to active or wrong status")
        kt=verify_output(spec,plan["cases"][spec["case"]],report,truth,semantic,work)
        require(all(row.get(k)==v for k,v in kt.items()),"event receipt")
        require(flat_counters(report)==row["metrics"],"counter/timer receipt")
        require(row["execution"]==report["execution"],"execution receipt")
        native_timing(report,row["wall_ns"])
        row["timing_integrity_status"]="VERIFIED"
        if details is not None:
            details.update(native_timer_boundary_status="VERIFIED",context_integrity_status="VERIFIED")
        return report
    if row["status"]=="TIMEOUT":
        require(row["exit"] in (124,137),"wrong timeout receipt")
    elif row["status"]=="RESOURCE_LIMITED":
        delivery = delivery_allocation_failure(row["exit"],folder/"native.log")
        if "delivery_stderr" in row:
            require(delivery==row["delivery_stderr"],"allocation stderr prefix receipt")
        if row["exit"]==153:
            require(row.get("report_bytes")==LIMIT["file_mib"]*1024**2,
                    "output censor missing exact file-cap receipt")
        require(row["exit"]==153 or delivery
                or (report and report["error_category"] in
                ("RESOURCE_LIMIT_ERROR","WORK_BUDGET_EXCEEDED","RESOURCE_EXHAUSTED","WALL_TIMEOUT")),
                "wrong resource receipt")
        if report and report["error_category"]=="WORK_BUDGET_EXCEEDED":
            require(report["raw_input_sha256"]==spec["input_sha256"] and row["exit"]==4,
                    "native work-guard input and exit")
            require(row["execution"]==report["execution"],"work-guard execution receipt")
            actual=native_context(spec,plan["cases"][spec["case"]],plan["arms"][spec["arm"]],report,work,
                                  LIMIT["address_mib"]*1024**2)
            require(actual==row["effective"],"work-guard effective mode receipt")
            native_timing(report,row["wall_ns"])
            require(report["execution_purpose"]=="performance" and spec["track"]=="T1",
                    "work-guard audit requires the observed T1 failure schema")
            count=verify_work_budget(spec,report,work,reference)
            require(flat_counters(report)==row["metrics"],"work-guard metrics receipt")
            if details is not None:
                details.update(native_timer_boundary_status="VERIFIED",context_integrity_status="VERIFIED",
                               prefix_soundness_status="VERIFIED",prefix_steps=count,
                               prefix_completeness_status="B0_DIFFERENTIAL" if reference is not None and count
                               else "UNAVAILABLE" if count else "EMPTY_PREFIX",snapshot_status="SNAPSHOT_NOT_EMITTED_BY_TRACK")
    else:
        require(row["status"] in ("FAIL","INTERRUPTED"),"unknown attempt outcome")
    return None


def exact_keys(rows,specs):
    actual=[key(r["spec"]) for r in rows]
    planned=[key(s) for s in specs]
    require(len(set(actual))==len(actual),"duplicate attempt key")
    require(actual==planned,"missing, unexpected or reordered attempt key")


def campaign(root,phase,folder,focus=None,reconciliation=None):
    plan,specs=scoped_plan(root,phase,focus)
    require(load(folder/"inventory.json")==specs,"independent scope inventory")
    rows=ledger(folder/"attempts.jsonl")
    exact_keys(rows,specs)
    require({Path(row["report"]) for row in rows if row.get("report")}==
            set(folder.glob("*/report.json.gz")),"report inventory")
    if rows:
        name=None
        reference_tuples=None
        refs, capped, within, preserve, phase_reference = {}, {}, {}, {}, {}
        checking = phase in ("correct", "development-check", "holdout-check")
        if not checking:
            prior = "holdout-check" if phase == "holdout" else "development-check"
            preliminary = ledger(root/prior/"attempts.jsonl")
            refs = {r["spec"]["case"]:r for r in preliminary if r["spec"]["arm"]=="B0"}
            if phase in ("if3","profile","preservation"):
                phase_reference={(r["spec"]["case"],r["spec"]["arm"]):r for r in preliminary}
            if phase in ("screen", "confirm", "holdout"):
                capped = {(r["spec"]["case"], r["spec"]["arm"]):r for r in preliminary
                          if r["status"]=="RESOURCE_LIMITED" and r["exit"]==153}
        if phase not in ("correct", "development-check", "screen", "preservation"):
            original = root/"screen/attempts.jsonl"
            require(sealed_read(root/"selection.json")["source_sha256"]==sha(original),
                    "development selection source binding")
        if capped:
            pin = (root/"performance-amendment.sha256").read_text().split()[0]
            require(sha(root/"performance-amendment.md")==pin, "output amendment pin")
        for i,(row,spec) in enumerate(zip(rows,specs,strict=True)):
            if name!=spec["case"]:
                name=spec["case"]
                reference_tuples=None
                work=load(Path(plan["cases"][name]["path"]))
                truth=(work,m0_steps(work),expected_states(work)) if phase=="correct" else None
            cap = capped.get((name, spec["arm"]))
            if cap is not None:
                require(row["status"]=="PRECHECK_OUTPUT_CENSORED"
                        and row.get("precheck_sha256")==cap.get("report_sha256") and not row["launch"]
                        and cap["spec"]["input_sha256"]==spec["input_sha256"]
                        and cap["spec"]["binary_sha256"]==spec["binary_sha256"]
                        and cap["spec"]["track"]==spec["track"]=="T1"
                        and not spec["digest"] and not cap["spec"]["digest"]
                        and cap.get("report_bytes")==LIMIT["file_mib"]*1024**2
                        and row.get("reason")=="per-file cap on identical precheck",
                        "precheck output receipt binding")
            else:
                require(row["status"]!="PRECHECK_OUTPUT_CENSORED","unbound output censor")
            details=dict(spec,ordinal=i,original_execution_status=row["status"],launch=row["launch"],
                         original_report_sha256=row.get("report_sha256"),recorded_wall_ns=row.get("wall_ns"),
                         native_timer_boundary_status="UNAVAILABLE",context_integrity_status="UNAVAILABLE")
            prefix_ref=reference_tuples
            if row.get("error_category")=="WORK_BUDGET_EXCEEDED" and not checking and name in refs and completed(refs[name]):
                previous=json.loads(read_report(refs[name]))
                prefix_ref=[(sorted(step["entered_tuples"]),sorted(step["exited_tuples"]))
                            for step in previous["steps"]]
            report = audit_attempt(plan,row,spec,folder/f"{i:05d}",work,truth=truth,
                                   semantic=phase.endswith("-check"),details=details,reference=prefix_ref)
            if reconciliation is not None:
                for k,v in row.get("metrics",{}).items():
                    if k.startswith("macro_timing.") and k.endswith("_ns"):
                        details[k]=v
                details.update(r1_evidence_status="VERIFIED",ranking_eligible=row["status"]=="PASS"
                               and spec["phase"] in ("screen","confirm","holdout") and row["host"]["rankable"]
                               and row.get("reference")=="B0_REFERENCE")
                reconciliation.append(details)
            if checking and spec["arm"]=="B0":
                refs[name]=row
            if phase=="correct" and spec["role"]=="candidate":
                preserve[name,spec["arm"]]=row
            if report is not None and phase.endswith("-check"):
                tuples=[(sorted(step["entered_tuples"]),sorted(step["exited_tuples"]))
                        for step in report["steps"]]
                if spec["arm"]=="B0":
                    reference_tuples=tuples
                elif reference_tuples is not None:
                    require(tuples==reference_tuples,"exact large-workload differential tuple sets")
            if report is not None:
                other=phase_reference.get((name,spec["arm"]))
                if other and completed(other):
                    require(other["sequence_sha256"]==row["sequence_sha256"],
                            "diagnostic profile or preserved sequence parity")
                    counters=lambda item:{k:v for k,v in item["metrics"].items() if k.startswith("counters.")}
                    require(counters(other)==counters(row),"diagnostic profile or preserved counter parity")
                original_reference = row.get("reference")
                invariant_pairs([row],refs,within,preserve)
                require(row["reference"]==original_reference, "reference completeness binding")
    require(not any(row["status"] in ("FAIL","UNATTEMPTED","INTERRUPTED") for row in rows),
            f"incomplete or unresolved {phase} execution")
    return rows


def control_suite(root,output):
    plan,specs=scoped_plan(root,"correct")
    folder=root/"correct"
    rows=ledger(folder/"attempts.jsonl")
    exact_keys(rows,specs)
    results=[]
    def reject(name, probe, needle):
        try:
            probe()
        except (ValueError,KeyError) as err:
            require(needle in str(err),f"{name}: wrong rejection {err}")
            results.append(dict(control=name,status="DETECTED",reason=str(err)))
        else:
            raise ValueError(f"false acceptance: {name}")
    case=specs[0]["case"]
    reject("whole-workload-omission",lambda:exact_keys([r for r in rows if r["spec"]["case"]!=case],specs),"attempt key")
    reject("whole-configuration-omission",lambda:exact_keys([r for r in rows if r["spec"]["arm"]!="C7"],specs),"attempt key")
    reject("duplicate-attempt",lambda:exact_keys([*rows,rows[0]],specs),"duplicate attempt")
    reject("missing-repetition",lambda:exact_keys(rows[:-1],specs),"attempt key")
    novel=deepcopy(rows[-1])
    novel["spec"]["rep"]=99
    reject("unexpected-repetition",lambda:exact_keys([*rows[:-1],novel],specs),"attempt key")
    reject("unknown-focused",lambda:scoped_plan(root,"correct",["unplanned"]),"focused")
    reject("duplicate-focused",lambda:scoped_plan(root,"correct",[case,case]),"focused")
    reject("empty-focused",lambda:scoped_plan(root,"correct",[]),"focused")
    index=next(i for i,s in enumerate(specs) if s["case"]==case and s["arm"]=="C1" and s["role"]=="candidate")
    row,spec=rows[index],specs[index]
    work=load(Path(plan["cases"][case]["path"]))
    truth=(work,m0_steps(work),expected_states(work))
    def validate(attempt, raw=None):
        return audit_attempt(plan,attempt,spec,folder/f"{index:05d}",work,raw,truth)
    def receipt(name, field, value, why):
        item=deepcopy(row)
        if field in spec:
            item["spec"][field]=value
        else:
            item[field]=value
        reject(name,lambda:validate(item),why)
    receipt("wrong-source-command","command",["different-binary"],"source executable")
    receipt("wrong-input","input_sha256","0"*64,"attempt key")
    receipt("wrong-binary","binary_sha256","0"*64,"attempt key")
    receipt("wrong-track","track","T3","attempt key")
    receipt("wrong-resource-launcher","launcher",[],"resource binding")
    receipt("wrong-report-path","report",str(folder/"unexpected.gz"),"report path")
    receipt("censor-as-success","exit",124,"censored promoted")
    substitute=next(r for r in rows if r["spec"]["case"]!=case and r["spec"]["arm"]=="C1"
                    and r["spec"]["role"]=="candidate")
    replacement=read_report(substitute)
    forged=dict(row,report_sha256=hashlib.sha256(replacement).hexdigest(),report_bytes=len(replacement))
    reject("report-substitution-with-updated-hash",lambda:validate(forged,replacement),"raw_input_sha256")
    results[-1].update(key=key(spec),mutated_report_sha256=forged["report_sha256"],original=row["report_sha256"])

    def mutate(name, mutation, why):
        report=json.loads(read_report(row))
        mutation(report)
        raw=json.dumps(report).encode()
        amended=dict(row,report_sha256=hashlib.sha256(raw).hexdigest(),report_bytes=len(raw))
        reject(name,lambda:validate(amended,raw),why)
        results[-1].update(key=key(spec),mutated_report_sha256=amended["report_sha256"],original=row["report_sha256"])
    mutate("profiled-as-primary",lambda r:r.update(profiling_enabled=True),"profiling_enabled")
    mutate("fallback-as-active",lambda r:r["dm_b"].update(effective_mode="legacy"),"effective dm_b")
    mutate("wrong-native-rlimit",lambda r:r["resource_policy"].update(effective_address_space_limit_bytes=1),
           "native resource envelope")
    mutate("wrong-digest",lambda r:r["steps"][0].update(if3={}),"Reference digest")
    mutate("step-index",lambda r:r["steps"][0].update(step_index=99),"step identity")
    mutate("graph-state",lambda r:r["steps"][0]["graph_state"].update(edges_count=-1),"edges_count")
    mutate("codec-state",lambda r:r["steps"][0]["codec_state"].update(edge_labels_count=99),"codec state")
    mutate("delivered-count",lambda r:r["execution"].update(delivered_steps=0),"completed lifecycle")
    def missing(report):
        step=report["steps"][0]
        step["entered_tuples"].pop()
        for field in ("raw_emissions","unique_emissions","committed_emissions"):
            step["step_counters"][field]-=1
    mutate("missing-tuple",missing,"tuple mismatch")
    mutate("wrong-tuple",lambda r:r["steps"][0]["entered_tuples"][0].__setitem__(0,200001),"tuple mismatch")
    mutate("duplicate-tuple",lambda r:r["steps"][0]["entered_tuples"].append(r["steps"][0]["entered_tuples"][0]),
           "duplicate")
    fault_folder=root/"native-controls"/"release-novel-label-abort"
    fault_work=load(fault_folder/"input.json")
    fault_path=fault_folder/"native.json"
    fault_data=load(fault_path)
    fail_index=next(i for i,u in enumerate(fault_work["updates"]) if "fault" in u)
    expected=(fault_work,m0_steps(fault_work),expected_states(fault_work))
    def validate_fault(report):
        validate_steps({"digest":True},report,expected,(fail_index,"FAULT_INJECTED","FAULT_INJECTED"))
    validate_fault(fault_data)
    def wrong_fault(name,target,mutation,needle):
        report=deepcopy(fault_data)
        mutation(report["steps"][target])
        raw=json.dumps(report,separators=(",",":")).encode()
        reject(name,lambda:validate_fault(json.loads(raw)),needle)
        results[-1].update(key=["native-controls","release-novel-label-abort",target],
                           mutated_report_sha256=hashlib.sha256(raw).hexdigest(),original=sha(fault_path))
    wrong_fault("failed-step-committed",fail_index,lambda step:step.update(commit_status="COMMITTED"),
                "failed step lifecycle")
    wrong_fault("wrong-suffix-endpoint",fail_index+1,lambda step:step.update(u=99999999),"step identity")
    wrong_fault("failed-codec-rollback",fail_index,
                lambda step:step["codec_state"].update(edge_labels_count=999),"failed codec rollback")
    precheck=root/"development-check"/"attempts.jsonl"
    if (precheck.parent/"status.json").is_file():
        prelim,pre_specs=scoped_plan(root,"development-check")
        budget=ledger(precheck)
        ordinal=next(i for i,r in enumerate(budget) if r.get("error_category")=="WORK_BUDGET_EXCEEDED"
                     and r["spec"]["arm"]=="B7")
        resource=budget[ordinal]
        work_budget=load(Path(prelim["cases"][resource["spec"]["case"]]["path"]))
        for name,mutator,reason in (
            ("work-guard-wrong-suffix",lambda r:r["steps"][-1].update(v=99999999),"step identity"),
            ("work-guard-wrong-accounting",lambda r:r["execution"].update(delivered_steps=0),
             "work-guard execution counters"),
        ):
            source=json.loads(read_report(resource))
            mutator(source)
            raw=json.dumps(source,separators=(",",":")).encode()
            updated=dict(resource,report_sha256=hashlib.sha256(raw).hexdigest(),report_bytes=len(raw),
                         execution=source["execution"])
            reject(name,lambda:audit_attempt(prelim,updated,pre_specs[ordinal],precheck.parent/f"{ordinal:05d}",
                                             work_budget,report_data=raw),reason)
            results[-1].update(key=key(pre_specs[ordinal]),mutated_report_sha256=updated["report_sha256"],
                              original=resource["report_sha256"])
    screening=root/"screen"/"attempts.jsonl"
    if screening.exists() and (screening.parent/"status.json").exists():
        screen_rows=ledger(screening)
        specimen=deepcopy(screen_rows[0])
        specimen["spec"]["case"]=plan["holdout"][0]
        reject("heldout-as-development",lambda:selection_result(plan,[specimen,*screen_rows[1:]],sha(screening)),
               "complete screening")
    _,focused=scoped_plan(root,"correct",[case])
    exact_keys([r for r in rows if r["spec"]["case"]==case],focused)
    results += [dict(control="valid-full",status="PASS"),dict(control="explicit-focused",status="PASS")]
    save(output,results)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=lambda p:Path(p).resolve())
    p.add_argument("--controls",type=Path)
    p.add_argument("--phase",choices=PHASES)
    p.add_argument("--folder",type=lambda p:Path(p).resolve())
    p.add_argument("--cases",nargs="+")
    a=p.parse_args()
    if a.controls:
        control_suite(a.root,a.controls)
    else:
        require(a.phase or (a.folder is None and a.cases is None),"focused audit requires phase")
        for phase in (a.phase,) if a.phase else PHASES:
            rows=campaign(a.root,phase,a.folder or a.root/phase,a.cases)
            if not a.phase and phase=="screen":
                source=a.root/"screen/attempts.jsonl"
                require(sealed_read(a.root/"selection.json")==selection_result(
                    sealed_read(a.root/"plan.json"),rows,sha(source)), "strict development selection replay")
            print(phase,len(rows),dict(Counter(r["status"] for r in rows)),flush=True)


if __name__=="__main__":
    main()
