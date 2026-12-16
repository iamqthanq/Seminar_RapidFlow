#!/usr/bin/env python3
"""Preregister and run RF60 baseline observer parity; observation only, no timing claim."""
from argparse import ArgumentParser
from collections import Counter
import json
from pathlib import Path
import re

from verify_dm_b import execute, check_raw_uniqueness
from verify_native_graph_input import normalize_timing,save,sha
from verify_rtt04_native import MODES

DIAGNOSTIC = ("diamond-short","diamond-approximate","k33-adverse","c5-adverse","degree-skew",
              "hub-long","k4-output-heavy","tombstones","asymmetric","no-match")


def main():
    p=ArgumentParser(description=__doc__)
    for name in ("archive","observer","output"):
        p.add_argument(name,type=Path)
    a=p.parse_args()
    a.output.mkdir()
    root=a.archive
    pairs=[(n,root/"diagnostics/retry"/n/"workload.json") for n in DIAGNOSTIC]
    for group,work in json.loads((root/"tests/full-retry/manifest.json").read_text()):
        case=work["case_id"]
        if case in ("T3_k1_rev", "C4_k0_rev", "TYPED_MIX", "UNICODE_EXACT", "SPARSE_RAW"):
            pairs.append((case,root/"tests/full-retry"/group/case/"workload.json"))
    identities={binary:sha(binary) for binary in (root/"build/release/rapidflow_apx_native",a.observer)}
    save(a.output/"manifest.json",dict(cases=[dict(case=n,path=str(p),sha256=sha(p)) for n,p in pairs],
                                     modes=MODES,binaries={str(k):v for k,v in identities.items()}, timeout_seconds=20))
    statuses=Counter()
    totals={}
    with (a.output/"ledger.jsonl").open("w") as ledger:
        for name,source in pairs:
            folder=a.output/name
            folder.mkdir()
            for mode,(anchor,frontier) in MODES.items():
                flags=["--workload",source,"--engine","m2","--anchor-mode",anchor,"--frontier-order",frontier,
                       "--if3-digest","--resource-policy","full"]
                observed=[]
                for role,binary in zip(("normal","observed"),identities,strict=True):
                    observed.append(execute(folder,binary,f"{mode}-{role}",flags,identities[binary]))
                (base,norm),(code,report)=observed
                stats={k:int(v) for k,v in re.findall(r"^RF60 (\w+) (\d+)$",
                         (folder/f"{mode}-observed.log").read_text(),re.M)}
                reason=None
                try:
                    assert base==code==0,(base,code)
                    assert normalize_timing(norm)==normalize_timing(report),"deterministic output/counter mismatch"
                    check_raw_uniqueness(report)
                    c=report["counters"]
                    x=stats
                    assert x["dfs"]==c["dfs_states"]==c["anchors_started"]+x["present_descents"]+x["missing_descents"]
                    assert x["extensions"]==c["candidate_extensions"]==x["present_descents"]+x["incident_rejections"]
                    assert x["evaluations"]==c["candidate_evaluations"]==x["extensions"]+sum(x[k] for k in
                                      ("edge_label_rejections","injectivity_rejections","vertex_label_rejections"))
                    assert x["incident_rejections"]==sum(x[k] for k in ("present_conflicts","missing_conflicts","budget_rejections"))
                    assert x["incident_records"]==x["incident_lookups"]+x["skip_frontier"]+x["skip_unmapped"]
                    assert x["capacity_growths"]==x["rejected_growths"]+x["accepted_growths"] and not x["live_capacity_bytes"]
                    assert c["edge_lookups"]==x["evaluations"]+x["incident_lookups"]+x["leaf_lookups"]
                    counts=totals.setdefault(f"{mode}/k{'0' if report['query_info']['k']==0 else '>0'}",Counter())
                    for key,val in stats.items():
                        if key=="peak_capacity_bytes":
                            counts[key]=max(counts[key],val)
                        else:
                            counts[key]+=val
                    counts["updates"]+=len(report["steps"])
                    counts["raw_emissions"]+=c["raw_emissions"]
                    counts["runs"]+=1
                    status="PASS"
                except (AssertionError,KeyError) as err:
                    reason=repr(err)
                    status="FAIL"
                statuses[status]+=1
                ledger.write(json.dumps(dict(case=name,mode=mode,status=status,reason=reason,stats=stats,
                                            input_sha256=sha(source),normal_exit=base,observer_exit=code))+"\n")
                ledger.flush()
    save(a.output/"totals.json",dict(statuses=statuses,by_arm_and_k=totals))
    print(dict(statuses))
    return int(bool(statuses["FAIL"]))


if __name__=="__main__":
    raise SystemExit(main())
