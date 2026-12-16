#!/usr/bin/env python3
"""RF58 native budget boundary, preparation, fault and admission controls."""
import argparse
import copy
from itertools import combinations
from pathlib import Path

from verify_dm_b import execute, fixture
from verify_if3 import check_steps
from verify_if3_transactions import check_rejected, rollback_workload
from verify_native_graph_input import as_graph, load, m0_steps, run_attempt, save, sha


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("native","harness","output"):
        p.add_argument(name,type=Path)
    p.add_argument("--allocation",type=Path)
    p.add_argument("--integrity",type=Path)
    a = p.parse_args()
    a.output.mkdir()

    def native(tag, work, flags):
        inp=a.output/f"{tag}.workload.json"
        save(inp,work)
        return execute(a.output,a.native,tag,["--resource-policy","full","--workload",inp,*flags],sha(a.native))

    def harness(tag, work, anchor, profile, limit=2_000_000, cap=65536, binary=a.harness):
        inp=a.output/f"{tag}.workload.json"
        out=a.output/f"{tag}.json"
        save(inp,work)
        command=[binary,"run",inp,out,str(limit),str(cap),anchor,"profile" if profile else "off"]
        code,wall,rss=run_attempt(a.output,tag,["timeout","--kill-after=2","20",*command])
        save(a.output/f"{tag}.attempt.json",dict(command=list(map(str,command)),exit=code,wall_s=wall,
             peak_rss_kib=rss,binary_sha256=sha(binary),input_sha256=sha(inp),output_sha256=sha(out) if out.exists() else None))
        return code,load(out) if out.exists() else None

    for anchor in ("legacy","dm-b"):
        for deleting in (False,True):
            for profile in (False,True):
                case=f"{anchor}-{'delete' if deleting else 'insert'}-{'profile' if profile else 'off'}"
                work=rollback_workload(deleting)
                legal=dict(work,updates=work["updates"][::2])
                truth=m0_steps(legal)
                rc,report=harness(case+"-positive",legal,anchor,profile)
                assert rc==0
                check_steps(report,truth,case)
                exact=report["frontier_order"]["work_units"]
                assert exact>2 and report["frontier_order"]["work_exhausted_steps"]==0
                for limit in (0,1,exact-1,exact,exact+1):
                    rc,report=harness(case+f"-{limit}",legal,anchor,profile,limit)
                    f=report["frontier_order"]
                    assert (rc, f["work_exhausted_steps"]) == ((4,1) if limit < exact else (0,0))
                    assert f["work_units"]<=limit
                    assert f["effective"]=="order-c" and f["effective_anchor"]==anchor
                    if rc==0:
                        check_steps(report,truth,case)
                    else:
                        before,failed=report["steps"]
                        assert before["status"]=="SUCCESS" and failed["commit_status"]=="NOT_COMMITTED"
                        assert failed["error_category"]=="WORK_BUDGET_EXCEEDED"
                        assert "ORDER_C_WORK_BUDGET_EXCEEDED" in failed["error"]
                        assert not failed["entered_tuples"] and not failed["exited_tuples"] and "if3" not in failed
                        assert before["graph_state"]==failed["graph_state"] and before["codec_state"]==failed["codec_state"]
                if profile:
                    continue
                for fault,discarded in (("AFTER_VERTEX_ASSIGNMENT",0),("AFTER_MISSING_COMMITMENT",None),("BEFORE_PUBLISH",24),
                                        ("DURING_CALLBACK",24)):
                    data=copy.deepcopy(work)
                    data["updates"][1]["fault"]=fault
                    rc,report=harness(case+"-"+fault,data,anchor,False)
                    assert rc==6
                    found=report["steps"][1]["step_counters"]["discarded_emissions"]
                    check_rejected(report,"FAULT_INJECTED",False,found if discarded is None else discarded)
                    check_steps(dict(report,steps=report["steps"][::2]),truth,case)
                data=copy.deepcopy(work)
                data["updates"][1]["fault"]="REPORT_AFTER_COMMIT"
                rc,report=harness(case+"-delivery",data,anchor,False)
                assert rc==9 and report["execution"]["committed_steps"]==2
                assert report["steps"][1]["commit_status"]=="COMMITTED"
                assert "if3" not in report["steps"][1]

        work=fixture("K4",0)
        truth=m0_steps(work)
        for tag,binary,cap in (("cap",a.harness,0),("allocation",a.allocation,65536)):
            if binary is None:
                continue
            rc,report=harness(f"{tag}-{anchor}",work,anchor,False,cap=cap,binary=binary)
            f=report["frontier_order"]
            assert rc==0 and f["effective_anchor"]==anchor and f["effective"]=="legacy"
            assert f["build_status"]==("CAP" if tag=="cap" else "OPTIONAL_ALLOC")
            assert f["scratch_bytes"]==f["selector_probes"]==0
            check_steps(report,truth,tag)
        if a.integrity:
            rc,report=harness("integrity-"+anchor,work,anchor,False,binary=a.integrity)
            assert rc==6 and report["error_category"]=="INVARIANT_VIOLATION"
            assert report["execution"]["attempted_steps"]==report["execution"]["committed_steps"]==0
            assert report["frontier_order"]["effective"] is None
    labels=list((i,0) for i in range(8))
    query=as_graph(labels,[(*e,0) for e in combinations(range(8),2)])
    work=dict(case_id="orbit_fallback",k=0,query=query,initial_graph=as_graph(labels,[]),
              updates=[dict(op="+",u=0,v=1,label=0),dict(op="-",u=1,v=0,label=0)])
    for mode,cap in (("COMPLETE",65536),("CAP",0)):
        rc,r=harness("orbit-fallback-"+mode,work,"dm-b",False,cap=cap)
        assert rc==0 and r["frontier_order"]["effective_anchor"]=="legacy"
        assert r["frontier_order"]["build_status"]==mode
        assert r["counters"]["anchors_started"]==112
        assert all(not s["entered_tuples"] and not s["exited_tuples"] for s in r["steps"])
    for name,extra in {
        "m1":["--engine","m1"],"nlf-static":["--nlf-mode","static"],"nlf-residual":["--nlf-mode","residual"],
        "buffer":["--neighbor-mode","buffer"],"merge":["--neighbor-mode","merge"],
        "if4-unbound":["--if4-run-id","x","--if4-case-id","er_fixture__k4__k0"],
        "if4-bound":["--if4-binding","missing.json","--if4-binding-sha256","a"*64],
    }.items():
        code,report=native("admission-"+name,{},["--frontier-order","order-c",*extra])
        assert code==1 and report is None
        assert "ORDER-C requires" in (a.output/f"admission-{name}.log").read_text()
    code,_=native("invalid-mode",{},["--frontier-order","other"])
    assert code==1
    print("ORDER-C native budget, fault, fallback and admission controls PASS")


if __name__=="__main__":
    main()
