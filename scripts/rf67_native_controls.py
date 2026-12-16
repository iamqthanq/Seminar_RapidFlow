#!/usr/bin/env python3
"""Bounded ORDER-H transaction, resource and admission controls."""
import argparse
from collections import Counter
import os
from pathlib import Path
from unittest.mock import patch

from verify_dm_b import execute, fixture
from verify_e2_final_qualification import expected_states, validate_steps
from verify_if3 import check_steps, summarize
from verify_if4_provenance import CASE, native_args
from verify_native_graph_input import as_graph, load, m0_steps, save, sha

C1=["--engine","m2","--anchor-mode","dm-b","--resource-policy","full","--if3-digest"]


def run(args):
    out=args.output
    out.mkdir()
    ledger=[]
    def launch(name,binary,work,flags,env=None):
        folder=out/name
        folder.mkdir()
        path=folder/"input.json"
        save(path,work)
        with patch.dict(os.environ,env or {}):
            rc,report=execute(folder,binary,"native",[*C1,*flags,"--workload",path],sha(binary))
        ledger.append(dict(case=name,exit=rc,binary=sha(binary),input=sha(path),env=env or {}))
        return rc,report
    h=["--frontier-order","order-h"]
    fused=[*h,"--candidate-validation","fused"]
    workload=fixture("D4",1,True,True)
    truth=m0_steps(workload)
    for binary,name,env in [(args.native,"release",{}),
            (args.san,"asan",{"LSAN_OPTIONS":f"suppressions={args.suppression}"})]:
        for mode,flags in (("hybrid",h),("hybrid-fused",fused)):
            rc,rep=launch(f"{name}-{mode}",binary,workload,flags,env)
            assert rc==0 and rep["frontier_order"]["effective"]=="order-h"
            check_steps(rep,truth,name)
    past=args.rf65/"plan/churn/workload.json"
    work=load(past)
    fault=2
    expected=(work,m0_steps(work),expected_states(work))
    work["updates"][fault]["fault"]="AFTER_MUTATION"
    for binary,name,env in [(args.native,"release",{}),
            (args.san,"asan",{"LSAN_OPTIONS":f"suppressions={args.suppression}"})]:
        rc,rep=launch(f"{name}-novel-label-abort",binary,work,fused,env)
        assert rc==6 and "after mutation" in rep["steps"][fault]["error"]
        validate_steps({"digest":True},rep,expected,(fault,"FAULT_INJECTED","FAULT_INJECTED"))

    obj=fixture("K4",0)
    rc,rep=launch("canonical-budget",args.native,obj,[*fused,"--max-work","1"])
    assert rc==4
    validate_steps({"digest":True},rep,(obj,m0_steps(obj),expected_states(obj)),
                   (0,"CALLBACK_ABORTED","WORK_BUDGET_EXCEEDED"))
    case=fixture("D4",0)
    case["updates"][0]["fault"]="REPORT_AFTER_COMMIT"
    rc,rep=launch("postcommit-delivery",args.native,case,fused)
    assert rc==9 and rep["steps"][0]["commit_status"]=="COMMITTED"
    assert rep["execution"]["committed_steps"]==1 and rep["execution"]["delivered_steps"]==0
    assert rep["steps"][1]["status"]=="UNATTEMPTED"

    graph=as_graph([(i,i) for i in range(65)],[(i,i+1,0) for i in range(64)])
    work=dict(case_id="hybrid-cap",query=graph,k=0,initial_graph=as_graph([(0,0),(1,1)],[]),
        updates=[dict(op="+",u=0,v=1,label=0),dict(op="-",u=1,v=0,label=0)])
    rc,rep=launch("prestream-cap",args.native,work,h)
    conf=rep["frontier_order"]
    assert rc==0 and conf["effective"]=="legacy" and conf["requested"]=="order-h" and conf["build_status"]=="CAP"
    assert all(s["if3"]==summarize([]) and s["commit_status"]=="COMMITTED" for s in rep["steps"])
    from verify_if3_interfaces import run as interface_run
    fixtures=args.rf65/"if4"
    for case,path,binding in [(CASE,fixtures/"canonical.json",fixtures/"binding.json"),
        ("er_if3fixture__k8__k0",fixtures/"C06-native-fallback.json",fixtures/"C06-k8-binding.json")]:
        name=f"bound-{case}"
        cmd=native_args(args.native,path,case,out/f"{name}.run.jsonl",binding)
        result=interface_run(out,name,[*cmd,*h],1)
        assert "ORDER-H requires" in result.stderr and not (out/f"{name}.run.jsonl").exists()
        ledger.append(dict(case=name,exit=1,binary=sha(args.native),input=sha(path)))
    save(out/"status.json",dict(status="PASS",native_launches=len(ledger),
                               by_binary=dict(Counter(r["binary"] for r in ledger)),receipts=ledger))


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    for f in ("native","san","suppression","rf65","output"):
        p.add_argument(f,type=lambda s:Path(s).resolve())
    run(p.parse_args())
