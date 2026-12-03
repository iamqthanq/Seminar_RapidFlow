#!/usr/bin/env python3
"""Preregister and execute RF67 stages. All ledgers use plan-derived exact keys."""
import argparse
from collections import Counter, defaultdict
import gzip
import hashlib
import json
import math
import os
from pathlib import Path
import random
import re
import shutil
from statistics import median
import subprocess
import time

from dstar_oracle import DStarGraph, DStarError
from e2_consolidation import effective
from rf67_integrity import native_context, native_timing, success_root, timing_receipt
from rf67_workloads import CONFIRM, PROFILE
from verify_dm_b import fixture, extra_fixtures, review_fixtures
from verify_if3 import summarize
from verify_e2_final_qualification import expected_states, validate_steps
from verify_native_graph_input import as_graph, load, m0_steps, normalize_timing, save, sha

COMMIT = "95da0cfb0a6df47e8382a58ddbd51965b948303c"
TREE = "721a1ceed8e10f98441c700e35f166337fe1fd78"
SEED = 67017
LIMIT = dict(seconds=30,address_mib=1024,file_mib=48,attempts=6000,campaign_s=28800,disk_gib=20,reserve_gib=10)
ARMS = {"B0": ("legacy","legacy","legacy")}
for prefix, anchor, start in (("B","legacy",1),("C","dm-b",1)):
    for i,(frontier,validation) in enumerate((
        ("legacy","legacy"),("static","legacy"),("order-c","legacy"),("legacy","fused"),
        ("static","fused"),("order-c","fused"),("order-h","legacy"),("order-h","fused")),start):
        ARMS[f"{prefix}{i}"]=(anchor,frontier,validation)
EXPECTED_B0 = "af668e4ef065cdda7921a01bf438421cbd36d7fb4d5fbe10b61c3a576db40223"
EXPECTED_REF = "7881fecc37b99803765a2cf875c09c4e4e1c0f66688ba3102c32dd09913bfb29"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sealed_write(path, value):
    require(not path.exists(), f"refusing overwrite: {path}")
    save(path,value)
    path.with_suffix(".sha256").write_text(sha(path)+"\n")


def sealed_read(path):
    require(sha(path)==path.with_suffix(".sha256").read_text().strip(),f"seal mismatch: {path}")
    return load(path)


def build_plan(root, catalog, candidate, pre, frozen, accepted):
    gate=load(root/"hybrid/gate.json")
    hybrid=gate["decision"]=="GO_BOUNDED_NATIVE_TRIAL"
    pin={role:dict(path=str(bin),sha256=sha(bin),source=source)
         for role,bin,source in (("candidate",candidate,dict(base=COMMIT,tree=TREE,patch=sha(root/"production.patch"))),
             ("pre",pre,dict(commit=COMMIT,tree=TREE)),
             ("frozen",frozen,dict(commit="4b3f09545b8475b74c1ea145fa85c05313a1e36c",tree="441c76110a2f2ecc7b5ea47f08428146d82fb969")),
             ("accepted",accepted,dict(commit="141b9e3d3b55db20b95070a88e543d3cb260baa4",tree="8194355b29d463c50a2d3b35d6d399122bbec701")))}
    require(pin["frozen"]["sha256"]==EXPECTED_B0 and pin["accepted"]["sha256"]==EXPECTED_REF,"reference hash")
    items=load(catalog)
    bounded=root/"bounded"
    bounded.mkdir()
    from verify_rtt03_design import fixtures
    examples=[fixture("K2",0),fixture("T3",1,True),fixture("D4",1,True),
              fixture("K4",2),fixture("K33",2),*extra_fixtures(),*review_fixtures()]
    for name,q,g,k,updates in fixtures():
        if not name.endswith(("r0-s2","r1-s4")):
            continue
        def record(graph):
            return as_graph(graph.vertices.items(),[(a,b,l) for (a,b),l in graph.edges.items()])
        examples.append(dict(case_id=name,k=k,query=record(q),initial_graph=record(g),
            updates=[dict(op="+" if u.op=="INSERT" else "-",u=u.u,v=u.v,label=u.label) for u in updates]))
        if len(examples)==42:
            break
    require(len(examples)==42,"bounded size")
    for work in examples:
        name="correct-"+work["case_id"]
        path=bounded/f"{name}.json"
        save(path,work)
        items.append(dict(case=name,path=str(path),sha256=sha(path),split="correctness",
                          update_count=len(work["updates"]),origin="accepted fixture or RTT03 seeded fixture"))
    require(len({x["case"] for x in items})==len(items),"duplicate input case")
    modes={k:v for k,v in ARMS.items() if hybrid or v[1]!="order-h"}
    plan=dict(correct=[x["case"] for x in items if x["split"]=="correctness"],
              development=[x["case"] for x in items if x["split"]=="development"],
              holdout=[x["case"] for x in items if x["split"]=="holdout"],
              cases={x["case"]:x for x in items},arms=modes,pins=pin,
              protocol_sha256=sha(root/"protocol.md"),budget=LIMIT,seed=SEED,hybrid=hybrid,
              confirm=list(CONFIRM),profile=list(PROFILE))
    require(len(plan["development"])==24 and len(plan["holdout"])==16,"research split sizes")
    for phase in ("correct","development-check","screen","confirm","holdout-check","holdout","if3","profile"):
        options=None if phase not in ("confirm","holdout","holdout-check","if3","profile") else ["B0","C1","B2","C2"]
        plan.setdefault("max_keys",{})[phase]=len(keys(plan,phase,options))
    require(sum(plan["max_keys"].values())<=LIMIT["attempts"],"preregistered attempt limit")
    sealed_write(root/"plan.json",plan)
    sealed_write(root/"initial-schedule.json",{
          phase:keys(plan,phase) for phase in ("correct","development-check","screen")})


def keys(plan, phase, selected=None, focus=None):
    mode=list(plan["arms"])
    rng=random.Random(plan["seed"])
    if phase=="correct":
        names,armset,reps,track=plan["correct"],mode,1,"M0"
    elif phase in ("development-check","screen"):
        names,armset,reps,track=plan["development"],mode,5 if phase=="screen" else 1,"T1"
    elif phase=="confirm":
        names,armset,reps,track=plan["confirm"],selected,10,"T1"
    elif phase in ("holdout-check","holdout"):
        names,armset,reps,track=plan["holdout"],selected,10 if phase=="holdout" else 1,"T1"
    elif phase=="if3":
        names,armset,reps,track=plan["profile"],["C1"],3,"T2"
    elif phase=="preservation":
        names,armset,reps,track=plan["profile"],["C1"],3,"T1"
    elif phase=="profile":
        names,armset,reps,track=plan["profile"],[x for x in
            ("B1","B2","B3","B4","C1","C2","C3","C4","C5","C6","C7","C8") if x in mode],1,"T3"
    else:
        raise ValueError(f"unknown phase {phase}")
    if focus is not None:
        require(focus and len(set(focus))==len(focus) and set(focus)<=set(names),"invalid focused scope")
    seq=[]
    for name in names:
        initial=rng.sample(armset,len(armset))
        if focus is not None and name not in focus:
            continue
        for rep in range(reps):
            pivot=(rep//2)%len(initial)
            order=initial[pivot:]+initial[:pivot]
            if rep%2:
                order.reverse()
            if phase.endswith("-check"):
                order=["B0",*[x for x in order if x!="B0"]]
            parts=[(arm,"frozen" if arm=="B0" else "candidate",track in ("T3","M0") and arm!="B0")
                   for arm in order]
            if phase=="correct" and name==names[0]:
                parts += [(arm,"pre",True) for arm in mode if arm!="B0" and "order-h" not in plan["arms"][arm]]
                parts += [("C1","accepted",True)]
            if phase=="preservation":
                parts=parts+[("C1","accepted",False)]
                if rep%2:
                    parts.reverse()
            if phase=="if3":
                parts=parts+[("C1","candidate",True)]
                if rep%2:
                    parts.reverse()
            for arm,role,digest in parts:
                seq.append(dict(phase=phase,case=name,arm=arm,role=role,track=track,rep=rep,
                    digest=digest,input_sha256=plan["cases"][name]["sha256"],binary_sha256=plan["pins"][role]["sha256"]))
    return seq


def key(spec):
    return tuple(spec[f] for f in ("phase","case","arm","role","track","rep","digest"))


def command(plan,spec,result):
    binary=plan["pins"][spec["role"]]["path"]
    work=plan["cases"][spec["case"]]["path"]
    profile=spec["track"]=="T3"
    purpose={"M0":"correctness","T1":"performance","T2":"performance","T3":"diagnostic"}[spec["track"]]
    cmd=[binary,"--engine","m2","--workload",work,"--resource-policy","full",
         "--execution-purpose",purpose,"--output",str(result)]
    if spec["role"]!="frozen":
        for flag,value in zip(("--anchor-mode","--frontier-order","--candidate-validation"),plan["arms"][spec["arm"]]):
            cmd += [flag,value]
    if profile:
        cmd.append("--profile")
    if spec["digest"]:
        cmd.append("--if3-digest")
    return cmd


def flat_counters(report):
    row={}
    for name in ("macro_timing","counters","frontier_order","candidate_validation"):
        for k,v in (report.get(name) or {}).items():
            if type(v) in (int,str,bool):
                row[f"{name}.{k}"]=v
    for k,v in (report.get("dm_b") or {}).items():
        if type(v) in (int,str,bool):
            row[f"dm_b.{k}"]=v
        elif isinstance(v,dict):
            row.update({f"dm_b.{k}.{i}":j for i,j in v.items() if type(j) in (int,str,bool)})
    row.update({f"profile.{k}":v for k,v in report.get("profiling",{}).get("cumulative",{}).items()})
    return row


def verify_step_identity(step, update, index):
    update = dict(update, op={"+": "+", "INSERT": "+", "INS": "+",
                              "-": "-", "DELETE": "-", "DEL": "-"}[update["op"]])
    require(type(step["step_index"]) is int and step["step_index"]==index,"step index")
    for field in ("op","u","v","label"):
        require(type(step[field]) is type(update[field]) and step[field]==update[field],"step identity")
    return update


def verify_work_budget(spec, report, work, reference=None):
    category="WORK_BUDGET_EXCEEDED"
    failure=report["first_failing_step_index"]
    updates=work["updates"]
    require(type(failure) is int and 0<=failure<len(updates)
            and report["first_failure_category"]==category
            and report["error_category"]==category and report["status"]=="FAIL",
            "native work-guard failure root")
    expected=dict(total_steps=len(updates),attempted_steps=failure+1,completed_steps=failure,
                  committed_steps=failure,delivered_steps=failure+1,failed_steps=1,
                  unattempted_steps=len(updates)-failure-1)
    require(all(type(report["execution"][k]) is int and report["execution"][k]==v for k,v in expected.items()),
            "native work-guard execution counters")
    steps=report["steps"]
    require(len(steps)==len(updates),"native work-guard suffix cardinality")
    verify_committed_steps(spec, report, work, failure, semantic=True, reference=reference)
    failure_step=steps[failure]
    require(failure_step["error"] and report["error_message"]==report["first_failure_message"]==failure_step["error"],
            "native work-guard failure message")
    for index in range(failure,len(updates)):
        step=steps[index]
        verify_step_identity(step,updates[index],index)
        state=("CALLBACK_ABORTED",category) if index==failure else ("UNATTEMPTED","NONE")
        require((step["status"],step["error_category"])==state and step["commit_status"]=="NOT_COMMITTED",
                "native work-guard abort or suffix lifecycle")
        require(step["entered_tuples"]==step["exited_tuples"]==[] and "if3" not in step,
                "native work-guard aborted publication")
        require(index==failure or step["error"]=="","native work-guard suffix error")
        require(not any(k in step for k in ("graph_state","codec_state","profiling")),
                "unexpected work-guard snapshot or profiling state")
    return failure


def verify_output(spec, item, report, truth=None, semantic=False, work=None):
    if work is None:
        work=load(Path(item["path"]))
    steps=report.get("steps",[])
    updates=work["updates"]
    n=len(updates)
    require(report["raw_input_sha256"]==item["sha256"],"native input identity")
    require(report.get("profiling_enabled",False)==(spec["track"]=="T3"),"timing track")
    purpose={"M0":"correctness","T1":"performance","T2":"performance","T3":"diagnostic"}[spec["track"]]
    require(report["execution_purpose"]==purpose and report["case_id"]==work["case_id"],"report context")
    require(report["engine"]=="m2" and report["effective_nlf_mode"]=="none"
            and report["effective_neighbor_mode"]=="legacy","native engine/mode")
    execution=report["execution"]
    require(report["status"]=="SUCCESS" and report["error_category"]=="NONE" and len(steps)==n
        and all(type(execution[k]) is int and execution[k]==n for k in
                ("total_steps","attempted_steps","completed_steps","committed_steps","delivered_steps"))
        and all(type(execution[k]) is int and execution[k]==0 for k in ("failed_steps","unattempted_steps")),
        "completed lifecycle")
    require(("if3_digest_version" in report)==spec["digest"],"digest track")
    if spec["digest"]:
        require(report["if3_digest_version"]=="if3-siphash24-le-v1","digest version")
    actual_order=report["query_canonical_order"]
    order=sorted(v["id"] for v in work["query"]["vertices"])
    require(all(type(v) is int for v in actual_order) and actual_order==order,"query coordinates")
    if truth is not None:
        if spec["track"]=="M0":
            validate_steps({"digest":spec["digest"]},report,truth)
        else:
            oracle=truth[1][2]
            require(len(oracle)==n,"M0 steps")
    success_root(report)
    return verify_committed_steps(spec, report, work, n, semantic, truth)


def verify_committed_steps(spec, report, work, count, semantic=False, truth=None, reference=None):
    order=sorted(v["id"] for v in work["query"]["vertices"])
    if semantic:
        graph=DStarGraph.from_dict(work["initial_graph"])
        q=DStarGraph.from_dict(work["query"])
        pos={v:i for i,v in enumerate(order)}
        qedges=[(pos[u],pos[v],(type(l),l)) for (u,v),l in q.edges.items()]
        labels=[(type(q.vertices[v]),q.vertices[v]) for v in order]
    canonical, sequence=hashlib.sha256(),hashlib.sha256()
    profiler=Counter()
    event_counts=Counter()
    total=0
    for index,(step,update) in enumerate(zip(report["steps"][:count],work["updates"][:count],strict=True)):
        update=verify_step_identity(step,update,index)
        require(step["status"]=="SUCCESS" and step["commit_status"]=="COMMITTED"
                and step["error_category"]=="NONE" and step["error"]=="","step lifecycle")
        if spec["track"]!="M0":
            require("graph_state" not in step and "codec_state" not in step,"unexpected deep snapshots")
        if spec["track"]=="T3":
            phases=step["profiling"]
            require(all(type(ns) is int and ns>=0 for ns in phases.values()),"nonnegative step timing")
            require(phases["neighbor_retrieval_ns"]<=phases["search_ns"]<=phases["step_total_ns"],
                    "nested step timing boundaries")
            profiler.update(phases)
        ins=update["op"]=="+"
        a,b=update["u"],update["v"]
        if semantic and ins:
            graph.add_edge(a,b,update["label"])
        events=[]
        for kind,field in ((1,"entered_tuples"),(2,"exited_tuples")):
            tuples=[tuple(t) for t in step[field]]
            require(len(tuples)==len(set(tuples)),"duplicate tuple")
            require(not tuples or (kind==1)==ins,"event kind")
            for t in tuples:
                require(len(t)==len(order) and len(set(t))==len(t) and all(type(v) is int for v in t),
                        "tuple arity, signed IDs or injectivity")
                if semantic:
                    require(all(v in graph.vertices for v in t),"tuple vertex outside data snapshot")
                    require([(type(graph.vertices[v]),graph.vertices[v]) for v in t]==labels,"typed vertex relation")
                    found=[]
                    for i,j,lab in qedges:
                        edge=(min(t[i],t[j]),max(t[i],t[j]))
                        l=graph.edges.get(edge)
                        if (type(l),l)==lab:
                            found.append(edge)
                    # With an injective tuple, the changed data edge can
                    # realize at most one typed query relation. The event
                    # direction fixes which side has that relation present.
                    require(tuple(sorted((a,b))) in found,"strict event anchor/typed edge")
                    require(len(qedges)-len(found)==work["k"],"strict event missing-edge threshold")
            if truth is not None and spec["track"]!="M0":
                require(set(tuples)==set(getattr(truth[1][2][index][1],"entered" if kind==1 else "exited")),"M0 tuple set")
            if reference is not None:
                require(sorted(tuples)==list(map(tuple, reference[index][kind-1])),
                        "committed prefix reference tuple set")
            encoded=lambda seq: json.dumps([index,kind,seq],separators=(",",":")).encode()
            canonical.update(encoded(sorted(tuples)))
            sequence.update(encoded(tuples))
            events.extend((kind,t) for t in tuples)
            event_counts[field]+=len(tuples)
        total += len(events)
        for field in ("raw_emissions","unique_emissions","committed_emissions","discarded_emissions"):
            expected=0 if field=="discarded_emissions" else len(events)
            observed=step["step_counters"][field]
            require(type(observed) is int and observed==expected,"step emission count")
        if spec["digest"]:
            require(step["if3"]==summarize(events),"reference IF-3 digest")
        else:
            require("if3" not in step,"unexpected digest")
        if semantic and not ins:
            graph.remove_edge(a,b,update["label"])
    discarded=0
    if count<len(work["updates"]):
        failed_counts=report["steps"][count]["step_counters"]
        discarded=failed_counts["discarded_emissions"]
        require(type(discarded) is int and discarded>=0 and
                failed_counts["raw_emissions"]==failed_counts["unique_emissions"]==discarded
                and failed_counts["committed_emissions"]==0,"failed step emission accounting")
    for field,expected in (("raw_emissions",total+discarded),("unique_emissions",total+discarded),
                           ("committed_emissions",total),("discarded_emissions",discarded)):
        observed=report["counters"][field]
        require(type(observed) is int and observed==expected,"root emission count")
    if spec["track"]=="T3":
        require(dict(profiler)==report["profiling"]["cumulative"],"profile cumulative step timing")
        require(profiler["step_total_ns"]<=report["macro_timing"]["streaming_loop_wall_ns"],
                "step totals within stream")
    return dict(canonical_sha256=canonical.hexdigest(),sequence_sha256=sequence.hexdigest(),
                **{k:event_counts[k] for k in ("entered_tuples","exited_tuples")})


def host():
    with Path("/proc/meminfo").open() as f:
        mem={parts[0].rstrip(":"):int(parts[1]) for line in f if (parts:=line.split()) and len(parts)>2}
    cpu=len(os.sched_getaffinity(0))
    loadavg=os.getloadavg()
    sample=dict(load=loadavg,cpus=cpu,available_kib=mem["MemAvailable"],swap_free_kib=mem["SwapFree"],
                rankable=loadavg[0]<=cpu and mem["MemAvailable"]>=1024**2)
    for name,path in {
        "cpu0_frequency_khz":"/sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq",
        "thermal_zone0_millicelsius":"/sys/class/thermal/thermal_zone0/temp",
    }.items():
        try:
            sample[name]=int(Path(path).read_text())
        except (OSError,ValueError):
            pass
    return sample


def delivery_allocation_failure(exit_code, log):
    if exit_code != 9:
        return None
    match=re.search(r"^Fatal RESULT_DELIVERY_ERROR: std::bad_alloc \(attempted_steps=(\d+) committed_steps=(\d+)\)$",
                    log.read_text(),re.MULTILINE)
    return dict(attempted_steps=int(match[1]),committed_steps=int(match[2])) if match else None


def run_attempt(plan,spec,folder,truth,semantic,work,condition):
    folder.mkdir()
    result=folder/"report.json"
    cmd=command(plan,spec,result)
    reportfile=folder/"report.json.gz"
    output=folder/"native.log"
    receipt=folder/"time.txt"
    launcher=["/usr/bin/time","-f","%M %U %S %e","-o",str(receipt),"timeout","--kill-after=1",
        str(LIMIT["seconds"]), "prlimit", f"--as={LIMIT['address_mib']*1024**2}",
        f"--fsize={LIMIT['file_mib']*1024**2}","--",*cmd]
    row=dict(spec=spec,command=cmd,launcher=launcher,host=condition,start_ns=time.time_ns(),launch=True)
    start=time.monotonic_ns()
    with output.open("w") as log:
        try:
            row["exit"]=subprocess.run(launcher, stdout=log,stderr=subprocess.STDOUT,timeout=34,check=False).returncode
        except subprocess.TimeoutExpired:
            row["exit"]=124
    end=time.monotonic_ns()
    row.update(wall_ns=end-start,end_ns=time.time_ns(),monotonic_start_ns=start,
               monotonic_end_ns=end,monotonic_clock="time.monotonic_ns/v1")
    if receipt.is_file():
        try:
            rss,user,system,outer=receipt.read_text().splitlines()[-1].split()
            row.update(rss_kib=int(rss),user_cpu_s=float(user),system_cpu_s=float(system),time_wall_s=float(outer))
        except (IndexError,ValueError):
            pass
    report=None
    if result.is_file():
        raw=result.read_bytes()
        row.update(report=str(reportfile),report_sha256=hashlib.sha256(raw).hexdigest(),report_bytes=len(raw))
        with gzip.open(reportfile,"wb",compresslevel=1) as f:
            f.write(raw)
        result.unlink()
        try:
            report=json.loads(raw)
        except ValueError:
            pass
    if report:
        row.update(execution=report.get("execution"),error_category=report.get("error_category"),
                   effective=list(effective(report)),metrics=flat_counters(report))
    status="FAIL"
    if row["exit"] in (124,137):
        status="TIMEOUT"
    elif row["exit"] == 153:
        status="RESOURCE_LIMITED"
        row["reason"]="SIGXFSZ: per-file cap"
    elif delivery := delivery_allocation_failure(row["exit"],output):
        status="RESOURCE_LIMITED"
        row.update(reason="allocation failure reported during result delivery",delivery_stderr=delivery)
    elif report and row["error_category"] in ("RESOURCE_LIMIT_ERROR","WORK_BUDGET_EXCEEDED","RESOURCE_EXHAUSTED","WALL_TIMEOUT"):
        status="RESOURCE_LIMITED"
        if row["error_category"]=="WORK_BUDGET_EXCEEDED":
            try:
                native_context(spec, plan["cases"][spec["case"]], plan["arms"][spec["arm"]], report,
                               work, LIMIT["address_mib"]*1024**2)
                verify_work_budget(spec,report,work)
            except (ValueError,KeyError) as err:
                row["reason"]=str(err)
                status="FAIL"
    elif report and row["exit"]==0:
        try:
            row.update(verify_output(spec,plan["cases"][spec["case"]],report,truth,semantic,work))
            native_context(spec, plan["cases"][spec["case"]], plan["arms"][spec["arm"]], report,
                           work, LIMIT["address_mib"]*1024**2)
            native_timing(report,row["wall_ns"])
            timing_receipt({**row,"status":"PASS"},receipt)
            status="PASS" if tuple(row["effective"])==tuple(plan["arms"][spec["arm"]]) else "FALLBACK"
        except (ValueError,KeyError,DStarError,TypeError) as err:
            row["reason"]=str(err)
    row["status"]=status
    return row,report


def ledger(path):
    with path.open() as f:
        return [json.loads(line) for line in f]


def completed(row):
    return row["status"] in ("PASS","FALLBACK")


def invariant_pairs(rows, refs, within, preserve):
    for row in rows:
        if not completed(row):
            continue
        spec=row["spec"]
        name=spec["case"]
        ref=refs.get(name)
        if ref is None or not completed(ref):
            row["reference"]="UNAVAILABLE"
        else:
            require(row["canonical_sha256"]==ref["canonical_sha256"],f"exact tuple set differs: {key(spec)}")
            row["reference"]="M0" if spec["track"]=="M0" else "B0_REFERENCE"
        group=(name,tuple(row["effective"][:2]))
        if spec["track"] in ("M0","T1") and spec["role"]!="frozen":
            values=(row["sequence_sha256"],{k:v for k,v in row["metrics"].items() if k.startswith("counters.")})
            require(within.setdefault(group,values)==values,f"deterministic sequence/counters differ: {key(spec)}")
        if spec["role"] in ("pre","accepted") and spec["phase"]=="correct":
            reference=preserve[(name,spec["arm"])]
            require(reference["sequence_sha256"]==row["sequence_sha256"]
                    and (ref is None or row["canonical_sha256"]==ref["canonical_sha256"]),
                    f"preserved comparator sequence differs: {key(spec)}")


def scoped_plan(root,phase,focus=None):
    plan=sealed_read(root/"plan.json")
    require(plan["budget"]==LIMIT and plan["protocol_sha256"]==sha(root/"protocol.md"),"protocol/budget pin")
    require(plan["pins"]["candidate"]["source"]==dict(base=COMMIT,tree=TREE,
            patch=sha(root/"production.patch")), "candidate production source pin")
    selected=None
    initial=("correct","development-check","screen")
    if phase in initial:
        schedule=sealed_read(root/"initial-schedule.json")[phase]
        require(schedule==keys(plan,phase),"sealed initial schedule")
    elif phase=="preservation":
        schedule=sealed_read(root/"preservation-schedule.json")
        require(schedule==keys(plan,phase),"sealed C1 preservation schedule")
    else:
        decision=sealed_read(root/"selection.json")
        selected=decision["arms"]
        schedule=sealed_read(root/"validation-schedule.json")[phase]
        require(schedule==keys(plan,phase,selected),"sealed validation schedule")
    specs=keys(plan,phase,selected,focus)
    require(len({key(s) for s in specs})==len(specs),"duplicate planned key")
    for role,pin in plan["pins"].items():
        require(sha(Path(pin["path"]))==pin["sha256"],f"binary pin {role}")
    for name in {s["case"] for s in specs}:
        item=plan["cases"][name]
        require(sha(Path(item["path"]))==item["sha256"],f"sealed input {name}")
    return plan,specs


def run(root,phase,out,focus=None,resume=False):
    plan,specs=scoped_plan(root,phase,focus)
    prefix=[]
    if resume:
        require(phase in ("development-check","screen","confirm","holdout-check","holdout","if3","profile","preservation")
                and focus is None,"resume scope")
        previous=ledger(out/"attempts-before-delivery-classification.jsonl")
        require([r["spec"] for r in previous]==specs and load(out/"inventory.json")==specs,
                "resume inventory")
        failures=[i for i,row in enumerate(previous) if row["status"]=="FAIL"]
        require(len(failures)==1,"resume prior unresolved outcome")
        prefix=previous[:failures[0]+1]
        require(all(r["launch"] or r["status"]=="PRECHECK_OUTPUT_CENSORED" for r in prefix)
                and all(r["status"]=="UNATTEMPTED" for r in previous[len(prefix):]),
                "resume suffix")
        last=prefix[-1]
        require(last["status"]=="FAIL" and delivery_allocation_failure(last["exit"],
                out/f"{len(prefix)-1:05d}"/"native.log"),"resume failure classification")
        last.update(status="RESOURCE_LIMITED",reason="allocation failure reported during result delivery",
                    delivery_stderr=delivery_allocation_failure(last["exit"],out/f"{len(prefix)-1:05d}"/"native.log"))
    else:
        out.mkdir()
        save(out/"inventory.json",specs)
    start=time.monotonic()
    completed_ledger_paths = [out.parent/name/"attempts.jsonl" for name in (*plan["max_keys"],"preservation")]
    if out.parent==root:
        completed_ledger_paths.extend(root.glob("*-before-*/attempts.jsonl"))
    earlier = [r for r in prefix if r["launch"]] + [r for path in completed_ledger_paths if path.parent!=out and path.is_file()
                        for r in ledger(path) if r.get("launch")]
    elapsed = sum(r.get("wall_ns",0) for r in earlier)/10**9
    require(len(earlier)+len(specs)-len(prefix)<=LIMIT["attempts"],"cumulative launch budget")
    refs={}
    capped={}
    if phase in ("screen","confirm","holdout","if3","profile","preservation"):
        prior="holdout-check" if phase=="holdout" else "development-check"
        prior_rows=ledger(root/prior/"attempts.jsonl")
        refs={r["spec"]["case"]:r for r in prior_rows if r["spec"]["arm"]=="B0"}
        if phase in ("screen","confirm","holdout"):
            receipt=root/"performance-amendment.sha256"
            require(sha(root/"performance-amendment.md")==receipt.read_text().split()[0],"amendment pin")
            capped={(r["spec"]["case"],r["spec"]["arm"]):r for r in prior_rows
                    if r["status"]=="RESOURCE_LIMITED" and r["exit"]==153}
    within,preserve={},{}
    loaded_name=None
    blocked=False
    interrupted=False
    for row in prefix:
        if row["spec"]["arm"]=="B0" and phase in ("development-check","holdout-check"):
            refs[row["spec"]["case"]]=row
        invariant_pairs([row],refs,within,preserve)
    with (out/"attempts.jsonl").open("x") as f:
        for row in prefix:
            f.write(json.dumps(row,separators=(",",":"))+"\n")
        for index,spec in enumerate(specs):
            if index<len(prefix):
                continue
            name=spec["case"]
            condition=host() if index==len(prefix) or block!=(name,spec["rep"]) else condition
            block=(name,spec["rep"])
            row=dict(spec=spec,launch=False,status="UNATTEMPTED")
            report=None
            try:
                if blocked or interrupted:
                    row["reason"]="earlier verification failure or interruption"
                elif (name,spec["arm"]) in capped:
                    row.update(status="PRECHECK_OUTPUT_CENSORED",reason="per-file cap on identical precheck",
                               precheck_sha256=capped[(name,spec["arm"])]["report_sha256"])
                else:
                    if loaded_name!=name:
                        work=load(Path(plan["cases"][name]["path"]))
                        truth=(work,m0_steps(work),expected_states(work)) if phase=="correct" else None
                        loaded_name=name
                    reserve=shutil.disk_usage(root).free
                    require(reserve>=LIMIT["reserve_gib"]*1024**3,"disk reserve")
                    require(elapsed+time.monotonic()-start<=LIMIT["campaign_s"],"cumulative campaign budget")
                    fullsize=sum(p.stat().st_size for p in root.glob("*/*/report.json.gz")) if index%40==0 else None
                    if fullsize is not None:
                        require(fullsize<LIMIT["disk_gib"]*1024**3,"evidence budget")
                    row,report=run_attempt(plan,spec,out/f"{index:05d}",truth,
                                          phase.endswith("-check"),work,condition)
                    if spec["arm"]=="B0" and phase in ("correct","development-check","holdout-check"):
                        refs[name]=row
                    if spec["role"]=="candidate" and phase=="correct" and spec["case"]==plan["correct"][0] and completed(row):
                        preserve[name,spec["arm"]]=row
                        save(out/f"{spec['arm']}.normalized.json",normalize_timing(report))
                    if phase=="correct" and spec["role"] in ("pre","accepted") and completed(row):
                        require(normalize_timing(report)==load(out/f"{spec['arm']}.normalized.json"),
                                "preservation report mismatch")
                    invariant_pairs([row],refs,within,preserve)
                    if row["status"]=="FAIL":
                        blocked=True
            except KeyboardInterrupt:
                row.update(status="INTERRUPTED",reason="operator interrupt")
                interrupted=True
            except (ValueError,KeyError,OSError,DStarError) as err:
                row.update(status="FAIL",reason=str(err))
                blocked=True
            f.write(json.dumps(row,separators=(",",":"))+"\n")
            f.flush()
            if index%100==0 or row["status"]=="FAIL":
                print(phase,index+1,len(specs),name,row["status"],row.get("reason",""),flush=True)
    counts=Counter(r["status"] for r in ledger(out/"attempts.jsonl"))
    save(out/"status.json",dict(counts=counts,expected=len(specs)))
    print(phase,dict(counts),flush=True)
    return int(bool(counts["FAIL"] or counts["INTERRUPTED"] or counts["UNATTEMPTED"]))


def evaluated(rows,phase,reference="C1"):
    table={(r["spec"]["case"],r["spec"]["rep"],r["spec"]["arm"]):r for r in rows}
    pairs=defaultdict(list)
    for (name,rep,arm),row in table.items():
        if arm==reference:
            continue
        base=table.get((name,rep,reference))
        if not base or any(r["status"]!="PASS" or r.get("reference") in (None,"UNAVAILABLE") or
                not r["host"]["rankable"] or r.get("timing_integrity_status")!="VERIFIED" for r in (base,row)):
            pairs[name,arm].append(None)
            continue
        metric="macro_timing.streaming_loop_wall_ns"
        stream=base["metrics"].get(metric,0)
        if stream<1_000_000:
            pairs[name,arm].append(None)
            continue
        pairs[name,arm].append((row["metrics"][metric]/stream,row["wall_ns"]/base["wall_ns"],
                                row["rss_kib"]/base["rss_kib"]))
    return pairs


def classification(vals,reps):
    if len(vals)!=reps or any(v is None for v in vals):
        return "INCONCLUSIVE"
    s,w,m=zip(*vals)
    if median(s)<=.90 and median(w)<=.90 and median(m)<=1.25 and (
            sum(x<1 and y<1 for x,y in zip(s,w)) >= math.ceil(.8*reps)):
        return "BENEFICIAL"
    if median(s)>=1.10 and median(w)>=1.10 and sum(x>1 and y>1 for x,y in zip(s,w))>=math.ceil(.8*reps):
        return "REGRESSION"
    return "INCONCLUSIVE"


def selection_result(plan,rows,source_hash):
    require([r["spec"] for r in rows]==keys(plan,"screen"),"complete screening before selection")
    require(not any(r["status"] in ("FAIL","UNATTEMPTED","INTERRUPTED") for r in rows),"invalid screening closure")
    cases=evaluated(rows,"screen")
    scores=defaultdict(list)
    for (name,arm),vals in cases.items():
        require(name in plan["development"],"held-out selection contamination")
        if arm!="B0" and classification(vals,5)=="BENEFICIAL":
            scores[arm].append(median(v[0] for v in vals))
    alternatives=sorted(scores,key=lambda a:(-len(scores[a]),math.exp(sum(map(math.log,scores[a]))/len(scores[a])),a))[:2]
    chosen=["B0","C1",*alternatives]
    return dict(arms=chosen,beneficial_development=dict(scores),source_sha256=source_hash)


def selection(root):
    plan=sealed_read(root/"plan.json")
    source=root/"screen/attempts.jsonl"
    from rf67_audit import campaign
    checked=campaign(root,"screen",source.parent)
    result=selection_result(plan,checked,sha(source))
    chosen=result["arms"]
    sealed_write(root/"selection.json",result)
    sealed_write(root/"validation-schedule.json",{
         phase:keys(plan,phase,chosen) for phase in ("confirm","holdout-check","holdout","if3","profile")})
    print(chosen)


def main():
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest="op",required=True)
    p=sub.add_parser("plan")
    for arg in ("root","catalog","candidate","pre","frozen","accepted"):
        p.add_argument(arg,type=lambda p:Path(p).resolve())
    p=sub.add_parser("run")
    p.add_argument("root",type=lambda p:Path(p).resolve())
    p.add_argument("phase")
    p.add_argument("out",type=lambda p:Path(p).resolve())
    p.add_argument("--cases",nargs="+")
    p.add_argument("--resume-delivery",action="store_true")
    p=sub.add_parser("select")
    p.add_argument("root",type=lambda p:Path(p).resolve())
    a=cli.parse_args()
    if a.op=="plan":
        build_plan(a.root,a.catalog,a.candidate,a.pre,a.frozen,a.accepted)
    elif a.op=="select":
        selection(a.root)
    else:
        return run(a.root,a.phase,a.out,a.cases,a.resume_delivery)
    return 0


if __name__=="__main__":
    raise SystemExit(main())
