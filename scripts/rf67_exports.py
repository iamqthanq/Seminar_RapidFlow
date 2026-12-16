#!/usr/bin/env python3
"""Regenerate flat RF67 research tables and source-bound SVG plots."""
import argparse
from collections import Counter, defaultdict
import csv
from html import escape
import json
import math
from pathlib import Path
from statistics import mean, median

from rf67_audit import PHASES, campaign, read_report
from rf67_campaign import ARMS, classification, evaluated, sealed_read, selection_result
from rf67_workloads import describe
from verify_native_graph_input import load, save, sha

STREAM="macro_timing.streaming_loop_wall_ns"
METRICS=dict(dfs="counters.dfs_states",candidates="counters.candidate_evaluations",
             lookups="counters.edge_lookups",stream_ns=STREAM)


def csv_rows(path, rows, fields=None):
    rows=list(rows)
    if fields is None:
        fields=list(dict.fromkeys(key for row in rows for key in row))
    with path.open("w",newline="",encoding="utf-8") as fp:
        writer=csv.DictWriter(fp,fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({k:json.dumps(v,ensure_ascii=False,separators=(",",":")) if isinstance(v,(dict,list,tuple)) else v
                             for k,v in row.items()})


def quantile(values, q):
    values=sorted(values)
    index=(len(values)-1)*q
    low=int(index)
    return values[low]+(values[min(low+1,len(values)-1)]-values[low])*(index-low)


def stats(values):
    if not values:
        return {}
    med=median(values)
    return dict(min=min(values),mean=mean(values),median=med,max=max(values),
                mad=median(abs(x-med) for x in values),iqr=quantile(values,.75)-quantile(values,.25))


def pairs():
    ans=[("B0","B1"),*[("B0",f"C{i}") for i in range(1,9)],*[("B"+str(i),"C"+str(i)) for i in range(1,9)]]
    for prefix in ("B","C"):
        ans += [(prefix+str(i),prefix+str(j)) for i,j in
                ((1,2),(4,5),(1,3),(4,6),(1,4),(2,5),(3,6),(7,8),(2,7),(3,7),(5,8),(6,8))]
    ans += [("C1",f"C{i}") for i in range(2,9)]
    return list(dict.fromkeys(ans))


def report_tables(root, output):
    output.mkdir()
    plan=sealed_read(root/"plan.json")
    selection=sealed_read(root/"selection.json")
    workloads=[]
    for name,item in plan["cases"].items():
        if item["split"]=="correctness":
            item=dict(item,**{k:v for k,v in describe(load(Path(item["path"]))).items() if k not in item})
        else:
            work=load(Path(item["path"]))
            ins=sum(u["op"] in ("+","INSERT","INS") for u in work["updates"])
            item=dict(item,insert_count=ins,delete_count=len(work["updates"])-ins)
        workloads.append(dict(case_id=name,dataset_id=item.get("parent_dataset",name),**item))
    catalogue={r["case"]:r for r in workloads}
    csv_rows(output/"workload_catalog.csv",workloads)
    csv_rows(output/"configuration_catalog.csv",[
        dict(arm=arm,anchor=mode[0],frontier=mode[1],validation=mode[2],nlf="none",neighbor="legacy",
             status="ADMITTED" if arm in plan["arms"] else "NOT_APPLICABLE",digest_t1=False)
        for arm,mode in ARMS.items()])
    all_rows=[]
    timings=defaultdict(list)
    archive_counts={}
    reconciliation=[]
    for phase in PHASES:
        rows=campaign(root,phase,root/phase,reconciliation=reconciliation)
        print(f"verified {phase} {len(rows)}",flush=True)
        if phase=="screen":
            recomputed=selection_result(plan,rows,sha(root/phase/"attempts.jsonl"))
            if recomputed!=selection:
                raise ValueError("strictly verified campaign changes the historical screening decision")
        archive_counts[phase]=dict(planned=len(rows),launched=sum(r["launch"] for r in rows),
                                  outcomes=dict(Counter(r["status"] for r in rows)))
        all_rows.extend(rows)
        if phase in ("screen","confirm","holdout"):
            timings[phase]=rows
    csv_rows(output/"evidence_reconciliation.csv",reconciliation)
    attempts=[]
    for r in all_rows:
        fields=dict(r["spec"],source=plan["pins"][r["spec"]["role"]]["source"],
                    requested=plan["arms"][r["spec"]["arm"]])
        for group in ("execution","metrics"):
            fields.update(r.get(group) or {})
        fields.update({k:v for k,v in r.items() if k not in ("spec","execution","metrics")})
        completed=fields.get("completed_steps")
        stream=fields.get(STREAM)
        fields["throughput_stream_updates_s"]=completed*1e9/stream if (
             r["status"] in ("PASS","FALLBACK") and completed and stream) else None
        events=(r.get("entered_tuples") or 0)+(r.get("exited_tuples") or 0)
        candidates=fields.get("counters.candidate_evaluations")
        dfs=fields.get("counters.dfs_states")
        lookups=fields.get("counters.edge_lookups")
        compatible=fields.get("dm_b.cumulative_counters.compatible_directed_anchors")
        leaves=fields.get("dm_b.cumulative_counters.representative_leaves")
        fields.update(
            candidates_per_dfs=candidates/dfs if candidates is not None and dfs else None,
            edge_lookups_per_event=lookups/events if lookups is not None and events else None,
            dfs_per_completed_update=dfs/completed if dfs is not None and completed else None,
            dm_b_anchor_reduction=1-fields["dm_b.cumulative_counters.representative_launches"]/compatible
                if compatible else None,
            dm_b_expansion_factor=fields["dm_b.cumulative_counters.expanded_mappings_staged"]/leaves
                if leaves else None)
        attempts.append(fields)
    csv_rows(output/"attempt_metrics.csv",attempts)
    csv_rows(output/"resource_failures.csv",[r for r in attempts if r["status"]!="PASS"])
    csv_rows(output/"rtt_metrics.csv",[{k:v for k,v in r.items() if k in
        ("case","phase","track","arm","rep","status","role") or k.startswith(
        ("dm_b.","frontier_order.","candidate_validation.","profile."))} for r in attempts])

    group=defaultdict(list)
    for r in attempts:
        if r["phase"] in timings:
            group[r["phase"],r["case"],r["arm"]].append(r)
    summary=[]
    for (phase,case,arm), block in group.items():
        usable=[r for r in block if r["status"]=="PASS" and r["host"]["rankable"]]
        row=dict(phase=phase,case=case,arm=arm,planned=len(block),rankable=len(usable),
                 comparator_bound=sum(r.get("reference")=="B0_REFERENCE" for r in usable),
                 launched=sum(r["launch"] for r in block),
                 precheck_output_censored=sum(r["status"]=="PRECHECK_OUTPUT_CENSORED" for r in block),
                 completed=sum(r["status"] in ("PASS","FALLBACK") for r in block),origin=catalogue[case]["origin"])
        for field in (*METRICS.values(),"wall_ns","rss_kib","throughput_stream_updates_s"):
            row.update({f"{field}.{k}":v for k,v in stats([r[field] for r in usable if r.get(field) is not None]).items()})
        summary.append(row)
    csv_rows(output/"workload_summary.csv",summary)
    arm_rows=[]
    for phase in timings:
        for arm in plan["arms"]:
            population=[r for r in summary if r["phase"]==phase and r["arm"]==arm]
            if not population:
                continue
            common=dict(phase=phase,arm=arm,workloads=len(population),
                        planned=sum(r["planned"] for r in population),
                        launched=sum(r["launched"] for r in population),
                        precheck_output_censored=sum(r["precheck_output_censored"] for r in population),
                        completed=sum(r["completed"] for r in population))
            for field in (*METRICS.values(),"wall_ns","rss_kib","throughput_stream_updates_s"):
                values=[r[field+".median"] for r in population if field+".median" in r]
                common[field+".workloads"]=len(values)
                common[field+".median_by_workload"]=median(values) if values else None
            arm_rows.append(common)
    csv_rows(output/"arm_summary.csv",arm_rows)
    pareto=[]
    fields=(STREAM+".median","wall_ns.median","rss_kib.median")
    for phase in timings:
        for case in {r["case"] for r in summary if r["phase"]==phase}:
            usable=[r for r in summary if r["phase"]==phase and r["case"]==case
                    and r["completed"]==r["rankable"]==r["comparator_bound"]==r["planned"]
                    and all(k in r for k in fields)]
            for row in usable:
                vector=tuple(row[k] for k in fields)
                dominators=[alt["arm"] for alt in usable
                            if all(alt[k]<=v for k,v in zip(fields,vector))
                            and any(alt[k]<v for k,v in zip(fields,vector))]
                pareto.append(dict(phase=phase,case=case,arm=row["arm"],pareto=not dominators,
                                   dominators=dominators,**dict(zip(fields,vector))))
    pareto.sort(key=lambda r:(r["phase"],r["case"],r["arm"]))
    csv_rows(output/"pareto.csv",pareto)
    flat_pairs=[]
    classifications=[]
    contrasts=[]
    for phase,rows in timings.items():
        spec_group={(r["spec"]["case"],r["spec"]["rep"],r["spec"]["arm"]):r for r in rows}
        refs={left:evaluated(rows,phase,left) for left,_ in pairs()}
        width=5 if phase=="screen" else 10
        for left,right in pairs():
            by_pair=refs[left]
            for (case,arm),values in by_pair.items():
                if arm!=right or (case,0,left) not in spec_group:
                    continue
                label=classification(values,width)
                comparable=[v for v in values if v is not None]
                classifications.append(dict(phase=phase,case=case,baseline=left,arm=right,decision=label,
                   paired=len(comparable),origin=catalogue[case]["origin"],
                   median_stream_ratio=median(v[0] for v in comparable) if comparable else None,
                   median_wall_ratio=median(v[1] for v in comparable) if comparable else None,
                   median_rss_ratio=median(v[2] for v in comparable) if comparable else None,
                   faster_both=sum(v[0]<1 and v[1]<1 for v in comparable),
                   slower_both=sum(v[0]>1 and v[1]>1 for v in comparable)))
                for rep,value in enumerate(values):
                    a,b=spec_group[case,rep,left],spec_group[case,rep,right]
                    row=dict(phase=phase,case=case,baseline=left,arm=right,rep=rep,
                             baseline_status=a["status"],candidate_status=b["status"],classification=label)
                    if value:
                        stream,wall,rss=value
                        row.update(stream_ratio=stream,wall_ratio=wall,rss_ratio=rss,stream_speedup=1/stream,
                                   gnu_time_wall_ratio=b["time_wall_s"]/a["time_wall_s"]
                                   if a.get("time_wall_s") and b.get("time_wall_s") else None)
                    if (a["status"]==b["status"]=="PASS"
                        and a.get("reference")==b.get("reference")=="B0_REFERENCE"):
                        for alias,field in {**METRICS,"anchors":"counters.anchors_started"}.items():
                            if alias!="stream_ns":
                                base=a["metrics"].get(field)
                                dst=b["metrics"].get(field)
                                row[f"{alias}_reduction"]=1-dst/base if base and dst is not None else None
                    flat_pairs.append(row)
        for (case,rep,arm),row in spec_group.items():
            if arm!="B1":
                continue
            factorial=[("dm-b-static","B1","C1","B2","C2"),("dm-b-order-c","B1","C1","B3","C3"),
                ("dm-b-fcm","B1","C1","B4","C4"),("static-fcm","C1","C2","C4","C5"),
                ("order-c-fcm","C1","C3","C4","C6"),("order-h-fcm","C1","C7","C4","C8"),
                ("dm-b-order-h","B1","C1","B7","C7")]
            for name,*arms in factorial:
                quartet=[spec_group.get((case,rep,arm)) for arm in arms]
                if any(not r or r["status"]!="PASS" or not r["host"]["rankable"] or
                       r.get("reference")=="UNAVAILABLE" for r in quartet):
                    continue
                for label,field in (*METRICS.items(),("wall","wall_ns"),("rss","rss_kib")):
                    numbers=[r.get(field,r["metrics"].get(field)) for r in quartet]
                    if all(n is not None and n>0 for n in numbers):
                        a,b,c,d=map(math.log,numbers)
                        contrasts.append(dict(phase=phase,case=case,rep=rep,interaction=name,metric=label,
                            contrast=d-b-c+a,interpretation="below multiplicative" if d-b-c+a<-.1 else
                            "above multiplicative" if d-b-c+a>.1 else "small contrast"))
    csv_rows(output/"paired_comparisons.csv",flat_pairs)
    csv_rows(output/"interaction_analysis.csv",contrasts)
    csv_rows(output/"comparison_classification.csv",classifications)
    with (output/"step_metrics.csv").open("w",newline="") as f:
        columns=("phase","case","track","arm","role","rep","digest","step_index","op","u","v","label",
          "status","commit_status","error_category","entered","exited","step_total_ns","search_ns",
          "neighbor_retrieval_ns","tuple_sink_ns","dfs_states","candidate_evaluations","edge_lookups")
        writer=csv.DictWriter(f,fieldnames=columns)
        writer.writeheader()
        for r in all_rows:
            if r.get("report") is None:
                continue
            try:
                report=json.loads(read_report(r))
            except ValueError:
                if r["status"] in ("PASS","FALLBACK"):
                    raise
                continue
            seed={k:r["spec"][k] for k in columns[:7]}
            for s in report.get("steps",[]):
                row=seed|{k:s.get(k) for k in columns[7:15]}
                row.update(entered=len(s.get("entered_tuples",[])),exited=len(s.get("exited_tuples",[])))
                row.update({k:s.get("profiling",{}).get(k) for k in columns[17:21]})
                row.update({k:s.get("step_counters",{}).get(k) for k in columns[21:]})
                writer.writerow(row)
    strata=defaultdict(list)
    for r in classifications:
        if r["baseline"]!="C1":
            continue
        row=catalogue[r["case"]]
        for axis in ("origin","graph_vertices","query_vertices","k","query_automorphism_count","expected_output",
                     "vertex_label_count","degree_skew_metric","update_count"):
            v=row.get(axis)
            if axis=="degree_skew_metric" and v is not None:
                v=">=10" if v>=10 else "<10"
            strata[r["phase"],r["arm"],axis,v].append(r)
    csv_rows(output/"stratum_summary.csv",[
        dict(phase=phase,arm=arm,axis=axis,value=value,workloads=len(rows),
             decisions=dict(Counter(r["decision"] for r in rows)),**stats([
              r["median_stream_ratio"] for r in rows if r["median_stream_ratio"] is not None]))
        for (phase,arm,axis,value),rows in strata.items()])
    decisions=[]
    for arm in selection["arms"][2:]:
        candidate=dict(arm=arm)
        for phase in ("confirm","holdout"):
            block=[r for r in classifications if r["phase"]==phase and r["baseline"]=="C1" and r["arm"]==arm]
            candidate[phase]=dict(Counter(r["decision"] for r in block))
        candidate["eligible_global"]=all(candidate[p].get("BENEFICIAL",0)>=n/2
                and not candidate[p].get("REGRESSION",0) for p,n in (("confirm",8),("holdout",16)))
        candidate["completion_regression"]=sum(r["baseline_status"]=="PASS" and r["candidate_status"]!="PASS" for r in flat_pairs
                if r["arm"]==arm and r["baseline"]=="C1" and r["phase"] in ("confirm","holdout"))
        candidate["eligible_global"] &= candidate["completion_regression"]==0
        decisions.append(candidate)
    winners=[d["arm"] for d in decisions if d["eligible_global"]]
    result=dict(selected=selection,decisions=decisions,recommendation=winners[0] if winners else "KEEP_C1",
                no_universal_winner=not bool(winners),accounting=archive_counts)
    csv_rows(output/"configuration_selection.csv",decisions or [dict(arm="C1",reason="no promising alternative")])

    # Compact, flat profiling tables for separate interpretation.
    t3=[]
    latency_groups=[]
    for r in attempts:
        if r["track"] != "T3" or r["status"] != "PASS":
            continue
        report=json.loads(read_report(r))
        samples=[s["profiling"]["step_total_ns"] for s in report["steps"]]
        t3.append(dict(arm=r["arm"],case=r["case"],samples=len(samples),p90=quantile(samples,.90),
                       p95=quantile(samples,.95),p99=quantile(samples,.99),**stats(samples)))
        buckets=defaultdict(list)
        for step in report["steps"]:
            total=step["profiling"]["step_total_ns"]
            n=len(step["entered_tuples"])+len(step["exited_tuples"])
            buckets["operation",step["op"]].append(total)
            buckets["output","empty" if n==0 else "1-99" if n<100 else "100+"].append(total)
        for (dimension,value),values in buckets.items():
            latency_groups.append(dict(case=r["case"],arm=r["arm"],dimension=dimension,value=value,
                samples=len(values),p90=quantile(values,.9),p95=quantile(values,.95),
                p99=quantile(values,.99),**stats(values)))
    csv_rows(output/"profile_latency.csv",t3)
    csv_rows(output/"profile_latency_strata.csv",latency_groups)
    phases=[]
    for r in attempts:
        if r["track"]!="T3" or r["status"]!="PASS":
            continue
        row={k:r[k] for k in ("case","arm","rep","wall_ns")}
        for label in ("search_ns","step_total_ns","neighbor_retrieval_ns","tuple_sink_ns","update_maintenance_ns"):
            row[label]=r.get("profile."+label)
        row.update(stream_ns=r.get(STREAM),output_bytes=r.get("report_bytes"),
                   orbit_prepare_ns=r.get("dm_b.metadata_prepare_ns"),
                   frontier_prepare_ns=r.get("frontier_order.prepare_ns"))
        for numerator,denominator in (("neighbor_retrieval_ns","search_ns"),("neighbor_retrieval_ns","stream_ns"),
            ("neighbor_retrieval_ns","wall_ns"),("tuple_sink_ns","stream_ns"),("search_ns","stream_ns")):
            a,b=row.get(numerator),row.get(denominator)
            row[f"{numerator}_over_{denominator}"]=a/b if a is not None and b else None
        share=row["neighbor_retrieval_ns_over_wall_ns"]
        row["optimistic_removal_upper_bound"]=1/(1-share) if share is not None and 0<=share<1 else None
        phases.append(row)
    csv_rows(output/"profile_attribution.csv",phases)

    if3=defaultdict(dict)
    for r in attempts:
        if r["track"]=="T2" and r["status"]=="PASS":
            if3[r["case"],r["rep"]][r["digest"]]=r
    csv_rows(output/"if3_pairs.csv",[
        dict(case=c,rep=rep,wall_ratio=d[True]["wall_ns"]/d[False]["wall_ns"],
             stream_ratio=d[True][STREAM]/d[False][STREAM])
        for (c,rep),d in if3.items() if len(d)==2 and d[False][STREAM]>0])
    preservation=defaultdict(dict)
    for r in attempts:
        if r["phase"]=="preservation" and r["status"]=="PASS" and r.get("reference")=="B0_REFERENCE":
            preservation[r["case"],r["rep"]][r["role"]]=r
    csv_rows(output/"c1_preservation_pairs.csv",[
        dict(case=c,rep=rep,stream_ratio=d["candidate"][STREAM]/d["accepted"][STREAM],
             wall_ratio=d["candidate"]["wall_ns"]/d["accepted"]["wall_ns"],
             rss_ratio=d["candidate"]["rss_kib"]/d["accepted"]["rss_kib"])
        for (c,rep),d in preservation.items() if len(d)==2 and d["accepted"][STREAM]>0])
    save(output/"results.json",result)
    with (root/"rf63-derived/historical-fcm-writes.csv").open() as f:
        historical_fcm=list(csv.DictReader(f))
    figures(output,summary,flat_pairs,contrasts,attempts,catalogue,historical_fcm)
    return result


def figures(output,summary,paired,contrasts,attempts,catalog,historical_fcm):
    dest=output/"figures"
    dest.mkdir()
    def scatter(name,title,points,xlabel,ylabel,source):
        pts=[(x,y,str(label)) for x,y,label in points if isinstance(x,(int,float)) and isinstance(y,(int,float))]
        width,height=1050,460
        left,right,top,bottom=95,1000,80,380
        if pts:
            xs,ys,_=zip(*pts)
            xmin,xmax,ymin,ymax=min(xs),max(xs),min(ys),max(ys)
        else:
            xmin,xmax,ymin,ymax=0,1,0,1
        dx=xmax-xmin or 1
        dy=ymax-ymin or 1
        sx=lambda x:left+(x-xmin)/dx*(right-left)
        sy=lambda y:bottom-(y-ymin)/dy*(bottom-top)
        rows=[f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}">',
              '<rect width="100%" height="100%" fill="white"/>','<g font-family="sans-serif" fill="#14324b">',
              f'<text x="50" y="35" font-size="24">{escape(title)}</text>',
              f'<text x="50" y="58" font-size="13">{escape(source)} | n={len(pts)}</text>',
              f'<path d="M {left} {top} V {bottom} H {right}" fill="none" stroke="#526b78"/>',
              f'<text x="485" y="435">{escape(xlabel)}</text>',
              f'<text x="18" y="265" transform="rotate(-90 18 265)">{escape(ylabel)}</text>']
        for i in range(6):
            x=xmin+dx*i/5
            y=ymin+dy*i/5
            rows += [f'<text x="{sx(x):.1f}" y="400" font-size="10">{x:.4g}</text>',
                     f'<text x="40" y="{sy(y):.1f}" font-size="10">{y:.4g}</text>']
        for x,y,label in pts:
            rows.append(f'<circle cx="{sx(x):.2f}" cy="{sy(y):.2f}" r="3" fill="#007d83" opacity=".5"><title>{escape(label)} ({x:.6g}, {y:.6g})</title></circle>')
        if not pts:
            rows.append('<text x="350" y="235">No comparable observations</text>')
        (dest/(name+".svg")).write_text("\n".join(rows+["</g></svg>"])+"\n", encoding="utf-8")
    screen=[r for r in summary if r["phase"]=="screen"]
    source="Screening T1, five repeats, one point per workload/arm"
    arms={arm:i for i,arm in enumerate(ARMS)}
    for title,key in (("DFS states","counters.dfs_states"),("Candidate evaluations","counters.candidate_evaluations"),
        ("Typed edge lookups","counters.edge_lookups"),("Stream runtime",STREAM),
        ("Outer wall","wall_ns"),("Peak RSS","rss_kib")):
        f=key if key=="completed" else key+".median"
        scatter(title.lower().replace(" ","-"),title,
            [(arms[r["arm"]],r.get(f),r["case"]+" "+r["arm"]) for r in screen],
            "Arm index from configuration_catalog.csv",key,source)
    scatter("completion-rate","Completion rate",[
            (arms[r["arm"]],r["completed"]/r["planned"],r["case"]+" "+r["arm"]) for r in screen],
            "Arm index from configuration_catalog.csv","Completed / planned",source)
    chosen=[p for p in paired if p["phase"]=="screen" and p["baseline"]=="C1" and "stream_speedup" in p]
    for title,field in (("Paired speedup","rep"),("Speedup and symmetry","query_automorphism_count"),
         ("Speedup and degree skew","degree_skew_metric"),("Speedup and query size","query_vertices"),
         ("Speedup and k","k")):
        scatter(title.lower().replace(" ","-"),title,
             [(p["rep"] if field=="rep" else catalog[p["case"]].get(field),p["stream_speedup"],p["case"]+" "+p["arm"]) for p in chosen],
             field,"C1 to candidate stream speedup","T1 screening, comparable paired rounds")
    profile=[r for r in attempts if r["track"]=="T3" and r["status"]=="PASS"]
    lookup={(r["case"],r["arm"]):r for r in profile}
    comparisons=[]
    for r in profile:
        if r["arm"] not in ("B3","C3","C6","C7","C8"):
            continue
        base=lookup.get((r["case"],{"B3":"B1","C3":"C1","C6":"C4","C7":"C1","C8":"C4"}[r["arm"]]))
        field="counters.candidate_evaluations"
        if base and field in base and field in r:
            comparisons.append((r.get("frontier_order.work_units"),base[field]-r[field],r["case"]+" "+r["arm"]))
    scatter("selector-cost-versus-candidates","Selector work versus avoided candidates",comparisons,
            "Selector schedule units","Baseline candidates minus arm candidates","T3, current fixed-anchor and validation pairs")
    orbit=[]
    for r in profile:
        if r["arm"]=="C1" and (r["case"],"B1") in lookup:
            prior=lookup[r["case"],"B1"]
            field="counters.dfs_states"
            if field in r and field in prior:
                orbit.append((r.get("dm_b.metadata_prepare_ns"),prior[field]-r[field],r["case"]))
    scatter("orbit-prep-versus-dfs","Orbit preparation and saved DFS states",orbit,
            "C1 orbit preparation ns","B1 DFS states minus C1 DFS states","T3 paired diagnostic strata")
    scatter("output-volume-versus-stream","Output volume and stream",[
        (r.get("report_bytes"),r.get(STREAM),r["case"]+" "+r["arm"]) for r in profile],
        "Uncompressed report bytes","Stream ns","Separate T3 diagnostic track")
    scatter("fcm-write-undo-reductions","FCM changes to mutation work",[
        (int(r["legacy_mapping_writes"])-int(r["fused_mapping_writes"]),
         int(r["legacy_commitment_undos"])-int(r["fused_commitment_undos"]),r["arm"])
        for r in historical_fcm],"Mapping writes avoided","Commitment undos avoided","RF63 historical observer only")
    cells=defaultdict(list)
    for row in contrasts:
        if row["phase"]=="screen" and row["metric"]=="stream_ns":
            cells[row["case"],row["interaction"]].append(row["contrast"])
    if cells:
        names=sorted({case for case,_ in cells})
        columns=sorted({kind for _,kind in cells})
        rows=['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 910 570">',
              '<rect width="100%" height="100%" fill="white"/>',
              '<g font-family="sans-serif" fill="#14324b">',
              '<text x="24" y="27" font-size="21">Interaction heatmap</text>',
              '<text x="24" y="46" font-size="12">Median T1 streaming log contrast | coral above, teal below</text>']
        for j,kind in enumerate(columns):
            rows.append(f'<text x="{145+j*103}" y="72" font-size="11">{escape(kind)}</text>')
        for i,case in enumerate(names):
            y=80+i*19
            rows.append(f'<text x="20" y="{y+13}" font-size="11">{escape(case)}</text>')
            for j,kind in enumerate(columns):
                vals=cells.get((case,kind),[])
                if vals:
                    value=median(vals)
                    arm_color="#dd5d55" if value>0 else "#00868b"
                    opacity=min(1.0,.08+2*abs(value))
                    x=145+j*103
                    rows.append(f'<rect x="{x}" y="{y}" width="99" height="17" fill="{arm_color}" fill-opacity="{opacity:.3f}"><title>{value:.5f}, n={len(vals)}</title></rect>')
        (dest/"interaction-heatmap.svg").write_text("\n".join(rows+["</g></svg>"])+"\n",encoding="utf-8")
    scatter("pareto-runtime-memory","Runtime and memory tradeoffs",[
         (r.get("rss_kib.median"),r.get(STREAM+".median"),r["case"]+" "+r["arm"]) for r in screen],
         "RSS KiB","stream ns",source)


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("root",type=lambda p:Path(p).resolve())
    p.add_argument("output",type=lambda p:Path(p).resolve())
    a=p.parse_args()
    print(json.dumps(report_tables(a.root,a.output),indent=2))
