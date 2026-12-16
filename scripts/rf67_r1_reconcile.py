#!/usr/bin/env python3
"""Summarize verified RF67-R1 receipts and independently replay the decision rule."""
import argparse
from collections import Counter, defaultdict
import csv
import math
from pathlib import Path
from statistics import median

from rf67_exports import quantile
from verify_native_graph_input import load, save


def reconcile(original, exports, output):
    with (exports/"evidence_reconciliation.csv").open() as f:
        rows=list(csv.DictReader(f))
    with (exports/"attempt_metrics.csv").open() as f:
        attempts=list(csv.DictReader(f))
    receipt_fields=("wall_vs_timestamp_delta_ns","wall_vs_gnu_time_delta_ns")
    clock=defaultdict(list)
    for row in rows:
        if row["launch"]=="True":
            clock[(row["phase"],row["original_execution_status"])].append(row)
    measurements=[]
    for (phase,status), group in sorted(clock.items()):
        distribution={}
        for field in receipt_fields:
            samples=[int(r[field]) for r in group if r[field]]
            worst=max(group,key=lambda r:abs(int(r[field]))) if samples else None
            if samples:
                distribution[field]=dict(min=min(samples),median=median(samples),p95=quantile(samples,.95),
                    p99=quantile(samples,.99),max=max(samples),
                    largest_absolute_receipt={k:worst[k] for k in ("ordinal","case","arm","rep",field)})
        measurements.append(dict(phase=phase,status=status,launches=len(group),**distribution))
    budgets=[r for r in rows if r["prefix_soundness_status"]=="VERIFIED"]
    guard_inventory=Counter((r["phase"],r["prefix_steps"],r["prefix_completeness_status"]) for r in budgets)

    eligible={(r["phase"],r["case"],r["arm"],r["rep"]) for r in rows if r["ranking_eligible"]=="True"}
    phases=("screen","confirm","holdout")
    table={(r["phase"],r["case"],r["arm"],r["rep"]):r for r in attempts if r["phase"] in phases}
    groups=defaultdict(list)
    stream="macro_timing.streaming_loop_wall_ns"
    for (phase,case,arm,rep),row in table.items():
        if arm=="C1":
            continue
        base_key=(phase,case,"C1",rep)
        other_key=(phase,case,arm,rep)
        baseline=table[base_key]
        if other_key in eligible and base_key in eligible and int(baseline[stream])>=1_000_000:
            groups[phase,case,arm].append(tuple(int(row[k])/int(baseline[k]) for k in (stream,"wall_ns","rss_kib")))
        else:
            groups[phase,case,arm].append(None)
    classified=[]
    for (phase,case,arm),values in sorted(groups.items()):
        outcome="INCONCLUSIVE"
        ratios=None
        if len(values)==(5 if phase=="screen" else 10) and None not in values:
            ratios=tuple(map(median,zip(*values)))
            faster=sum(s<1 and w<1 for s,w,_ in values)
            slower=sum(s>1 and w>1 for s,w,_ in values)
            s,w,m=ratios
            if s<=.90 and w<=.90 and m<=1.25 and faster>=.8*len(values):
                outcome="BENEFICIAL"
            elif s>=1.10 and w>=1.10 and slower>=.8*len(values):
                outcome="REGRESSION"
        classified.append(dict(phase=phase,case=case,arm=arm,outcome=outcome,ratios=ratios))
    scores=defaultdict(list)
    for row in classified:
        if row["phase"]=="screen" and row["arm"]!="B0" and row["outcome"]=="BENEFICIAL":
            scores[row["arm"]].append(row["ratios"][0])
    finalists=sorted(scores,key=lambda a:(-len(scores[a]),math.exp(sum(map(math.log,scores[a]))/len(scores[a])),a))[:2]
    decision=load(exports/"results.json")
    original_decision=load(original/"exports/results.json")
    selected=["B0","C1",*finalists]
    if selected!=decision["selected"]["arms"]:
        raise ValueError("independent selection mismatch")
    by_phase=[]
    for arm in finalists:
        result={"arm":arm}
        for phase in phases:
            result[phase]=dict(Counter(r["outcome"] for r in classified if r["phase"]==phase and r["arm"]==arm))
        result["completion_regression"]=sum(r["status"]=="PASS" and table[p,c,arm,i]["status"]!="PASS"
                   for (p,c,a,i),r in table.items() if p in phases[1:] and a=="C1")
        by_phase.append(result)
    winners=[r["arm"] for r in by_phase if not r["completion_regression"] and
             all(r[p].get("BENEFICIAL",0)>=count/2 and not r[p].get("REGRESSION",0)
                 for p,count in (("confirm",8),("holdout",16)))]
    recommendation=winners[0] if winners else "KEEP_C1"
    if recommendation!=decision["recommendation"]:
        raise ValueError("independent recommendation mismatch")
    save(output,dict(historical_outputs_equal=original_decision==decision, selected=selected, final=recommendation,
        historical_main_launches=sum(map(len,clock.values())),
        original_statuses=dict(Counter(r["original_execution_status"] for r in rows)),
        zero_elapsed=sum(r["gnu_elapsed_seconds"]=="0.00" for r in rows),
        ranking_eligible_rows=len(eligible),groups=measurements,
        budgets=[dict(phase=p,steps=s,completeness=c,reports=count) for (p,s,c),count in sorted(guard_inventory.items())],
        classified=classified,finalists=by_phase))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("original","exports","output"):
        parser.add_argument(arg,type=Path)
    args=parser.parse_args()
    reconcile(args.original,args.exports,args.output)
