#!/usr/bin/env python3
"""Exercise the strict audit with copied RF67 reports and launcher receipts."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from rf67_audit import audit_attempt, read_report
from rf67_campaign import evaluated, flat_counters, ledger, sealed_read
from verify_native_graph_input import load, save


def controls(root, output):
    plan=sealed_read(root/"plan.json")
    records=[]

    def specimen(phase, pred):
        folder=root/phase
        i,row=next((i,r) for i,r in enumerate(ledger(folder/"attempts.jsonl")) if pred(r))
        path=folder/f"{i:05d}"
        spec=row["spec"]
        work=load(Path(plan["cases"][spec["case"]]["path"]))
        return row,spec,path,work

    def probe(name, sample, expected=None, change=None, row_change=None, receipt=None, reference=None):
        original,spec,path,work=sample
        row=deepcopy(original)
        old=json.loads(read_report(row)) if row.get("report") and row.get("error_category") in (
            "NONE","WORK_BUDGET_EXCEEDED") else None
        new=deepcopy(old)
        if change:
            change(new)
        if row_change:
            row_change(row)
        raw=None
        if change:
            raw=json.dumps(new).encode()
            row.update(report_sha256=hashlib.sha256(raw).hexdigest(),report_bytes=len(raw),
                       metrics=flat_counters(new),execution=new["execution"])
        details={}
        try:
            audit_attempt(plan,row,spec,path,work,report_data=raw,semantic=True,
                          details=details,reference=reference,time_receipt=receipt)
        except (ValueError,KeyError) as err:
            if expected is None or expected not in str(err):
                raise ValueError(f"{name}: {err}; expected {expected}") from err
            verdict=str(err)
        else:
            if expected is not None:
                raise ValueError(f"false acceptance {name}")
            verdict="PASS"
        records.append(dict(control=name,expected=expected,actual=verdict,attempt=spec,
            report_path=original.get("report"),original_sha=original.get("report_sha256"),
            mutated_sha=row.get("report_sha256"),
            changed_probe=name,checker="rf67_audit.audit_attempt",ledger_delta={k:v for k,v in row.items()
                if k in original and v!=original[k] and k not in ("metrics","execution")},audit=details))

    is_pass=lambda r:r["status"]=="PASS"
    arm=lambda name:lambda r:is_pass(r) and r["spec"]["arm"]==name
    short=specimen("screen",lambda r:arm("C1")(r) and r["spec"]["case"]=="k33-adverse"
                   and r["spec"]["rep"]==0)
    c3=specimen("screen",arm("C3"))
    c8=specimen("screen",arm("C8"))
    prof=specimen("profile",arm("C1"))
    budget=specimen("development-check",lambda r:r.get("error_category")=="WORK_BUDGET_EXCEEDED"
                    and r["execution"]["committed_steps"]==32)
    zero=specimen("development-check",lambda r:r.get("error_category")=="WORK_BUDGET_EXCEEDED"
                    and r["execution"]["committed_steps"]==0)
    timeout=specimen("screen",lambda r:r["status"]=="TIMEOUT")
    for value in (0,-1,True,"100"):
        probe(f"T wall type/range {value!r}",short,"outer timing type",
              row_change=lambda r:r.update(wall_ns=value))
    for delta in (2_000_000,-2_000_000):
        probe(f"T wall delta {delta}",short,"realtime interval",
              row_change=lambda r:r.update(wall_ns=r["wall_ns"]+delta))
    probe("T reversed realtime",short,"realtime timestamp order",row_change=lambda r:r.update(end_ns=r["start_ns"]-1))
    probe("T inconsistent realtime",short,"realtime interval",row_change=lambda r:r.update(end_ns=r["end_ns"]+20_000_000))
    with TemporaryDirectory() as tmp:
        bad_receipt=Path(tmp)/"time.txt"
        probe("T missing GNU time",short,"missing GNU time",receipt=bad_receipt)
        bad_receipt.write_text((short[2]/"time.txt").read_text().rsplit(" ",1)[0]+" 1.00\n")
        probe("T GNU elapsed mismatch despite equal ledger field",short,"inconsistent with GNU",
              receipt=bad_receipt,row_change=lambda r:r.update(time_wall_s=1.0))
    for field in ("streaming_loop_wall_ns","initialization_wall_ns"):
        probe(f"T {field} exceeds outer wall",short,f"timing boundary {field}",
              lambda r:r["macro_timing"].update({field:short[0]["wall_ns"]+1}))
    probe("T child initialization exceeds aggregate",short,"nested initialization",
          lambda r:r["macro_timing"].update(graph_init_ns=r["macro_timing"]["initialization_wall_ns"]))
    def beyond_stream(report):
        total=report["macro_timing"]["streaming_loop_wall_ns"]+1
        step=report["steps"][0]["profiling"]
        report["profiling"]["cumulative"]["step_total_ns"]+=total-step["step_total_ns"]
        step["step_total_ns"]=total
    probe("T profile step exceeds stream",prof,"step totals within stream",beyond_stream)
    left=deepcopy(short[0])
    right=deepcopy(c3[0])
    right["spec"]=dict(left["spec"],arm="C3")
    left["timing_integrity_status"]="VERIFIED"
    right["timing_integrity_status"]="INVALID"
    if evaluated([left,right],"screen")[left["spec"]["case"],"C3"]!=[None]:
        raise ValueError("T invalid timing admitted to ranking")
    records.append(dict(control="T invalid timing outside ranking",actual="PASS"))

    for field,value in dict(requested_nlf_mode="residual",effective_nlf_mode="residual",
            requested_neighbor_mode="buffer",effective_neighbor_mode="buffer",
            execution_purpose="correctness",profiling_enabled=True).items():
        probe(f"C wrong {field}",short,field,lambda r:r.update({field:value}))
    for field in ("requested_nlf_mode","requested_neighbor_mode"):
        probe(f"C missing {field}",short,field,lambda r:r.pop(field))
    for section,field,value,why,sample in (
        ("dm_b","requested_mode","legacy","requested dm_b",short),
        ("dm_b","effective_mode","legacy","effective dm_b",short),
        ("frontier_order","requested","static","requested frontier_order",c3),
        ("frontier_order","effective","order-h","effective frontier_order",c3),
        ("candidate_validation","requested","legacy","requested candidate_validation",c8),
        ("frontier_order","fallback_reason","CAP","effective frontier_order",c8),
        ("frontier_order","build_status","CAP","effective frontier_order",c8),
        ("resource_policy","name","bounded","native resource envelope",short),
        ("resource_policy","effective_address_space_limit_bytes",100,"native resource envelope",short),
    ):
        probe(f"C {section}.{field}={value}",sample,why,lambda r:r[section].update({field:value}))
    for fields in (dict(first_failure_category="PROVENANCE_ERROR"),dict(first_failing_step_index=0),
                   dict(error_message="contradiction")):
        probe(f"C SUCCESS metadata {fields}",short,"contradictory SUCCESS",lambda r:r.update(fields))
    probe("C incomplete success",short,"completed lifecycle",lambda r:r["execution"].update(committed_steps=0))

    original=json.loads(read_report(budget[0]))
    failure=original["first_failing_step_index"]
    ids=[v["id"] for v in budget[3]["initial_graph"]["vertices"]]
    arity=len(original["query_canonical_order"])
    for label,vertices,reason in (
        ("repeated ID",[99999999]*arity,"injectivity"),
        ("outside domain",ids[:arity-1]+[99999999],"outside data snapshot"),
        ("wrong arity",ids[:arity-1],"tuple arity"),
        ("Boolean ID",ids[:arity-1]+[True],"tuple arity"),
        ("wrong typed-edge relation or threshold",ids[:arity],"strict event anchor/typed edge"),
    ):
        probe(f"P {label}",budget,reason,lambda r:r["steps"][0]["entered_tuples"].append(vertices))
    for index,field,value,why in (
        (0,"step_index",2,"step index"),(0,"u",999999,"step identity"),
        (0,"commit_status","NOT_COMMITTED","step lifecycle"),
        (failure,"commit_status","COMMITTED","abort or suffix lifecycle"),
        (failure,"entered_tuples",[ids[:arity]],"aborted publication"),
        (failure,"if3",{},"aborted publication"),
        (failure+1,"v",999999,"step identity"),(failure+1,"op","-","step identity"),
    ):
        probe(f"P step {index} {field}={value}",budget,why,lambda r:r["steps"][index].update({field:value}))
    for field in ("committed_steps","delivered_steps","attempted_steps"):
        probe(f"P wrong {field}",budget,"work-guard execution counters",
              lambda r:r["execution"].update({field:0}))
    probe("P root committed emissions",budget,"root emission count",
          lambda r:r["counters"].update(committed_emissions=1))
    probe("P wrong direction",budget,"event kind",lambda r:r["steps"][0]["exited_tuples"].append(ids[:arity]))
    probe("P unavailable completeness falsely asserted",budget,"unverified prefix completeness",
          row_change=lambda r:r.update(prefix_completeness_status="VERIFIED"))
    probe("P promoted to completed",budget,"censored promoted",row_change=lambda r:r.update(status="PASS"))
    probe("P available differential detects absent tuple",budget,"committed prefix reference tuple set",
          reference=[([ids[:arity]],[])]+[([],[])]*(failure-1))
    probe("P duplicate occurrence in shared committed-step path",short,"duplicate tuple",
          lambda r:r["steps"][0]["entered_tuples"].append(r["steps"][0]["entered_tuples"][0]))
    for name,sample in (
        ("short GNU 0.00",short),("long successful",specimen("screen",lambda r:is_pass(r) and r["wall_ns"]>500_000_000)),
        ("B0",specimen("screen",arm("B0"))),("C3",c3),("C8 with FCM",c8),
        ("accepted C1",specimen("preservation",lambda r:r["spec"]["role"]=="accepted" and is_pass(r))),
        ("T2",specimen("if3",is_pass)),("T3",prof),("timeout",timeout),("zero prefix",zero),("32 commits",budget),
    ):
        probe(f"positive {name}",sample)
    save(output,records)


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("output",type=Path)
    arg=parser.parse_args()
    controls(arg.root,arg.output)
