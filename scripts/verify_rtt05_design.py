#!/usr/bin/env python3
"""RF60 offline paired traversal with independent successor and snapshot oracles."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import signal

from dstar_oracle import DStarGraph, DStarDynamicOracle, DStarUpdate, InvalidThresholdError
import verify_rtt03_design as stage3
from verify_rtt04_design import Access, Storage, custom_cases, degrees, extend_traversal
from verify_rtt04_native import MODES

U,P,M = stage3.UNKNOWN,stage3.PRESENT,stage3.MISSING


def state(mapping, used, commitments, missing):
    return tuple(mapping),tuple(sorted(used)),tuple(commitments),missing


def independent(parent, edges, target, candidate, selected, relation, k):
    """Oracle scans canonical original edge IDs, independent of the incident list."""
    mapping,used,status,missing = parent
    child_mapping = list(mapping)
    child_mapping[target] = candidate
    after = list(status)
    after[selected] = P
    checks = []
    for j,(a,b,label) in enumerate(edges):
        if j == selected or target not in (a,b):
            continue
        x = child_mapping[a]
        y = child_mapping[b]
        if x is None or y is None:
            continue
        actual = P if relation.get(stage3.edge(x,y)) == label else M
        checks.append((j,actual))
        if status[j] != U and status[j] != actual:
            return (j,"commitment"),None,checks
        after[j] = actual
        if status[j] == U and actual == M:
            missing += 1
            if missing > k:
                return (j,"budget"),None,checks
    return None,state(child_mapping,(*used,candidate),after,missing),checks


def fused(parent, incident, edges, target, frontier, candidate, relation, k):
    mapping,_,commitments,r = parent
    checks,staged = [],[]
    for w,j in incident[target]:
        if j == frontier or mapping[w] is None:
            continue
        outcome = P if relation.get(stage3.edge(candidate,mapping[w])) == edges[j][2] else M
        checks.append((j,outcome))
        commitment = commitments[j]
        if commitment != U:
            if commitment != outcome:
                return (j,"commitment"),staged,r,checks
            continue
        if outcome == M:
            if r == k:
                return (j,"budget"),staged,r,checks
            r += 1
        staged.append((j,outcome))
    return None,staged,r,checks


def make_traversal():
    _, raw = extend_traversal()
    begin=raw.index("                mapping[v] = cand")
    end=raw.index("            # Preserve the native attempt",begin)
    original=raw[begin:end]
    pre='''                parent = state(mapping, used, status, count)
                reason, expected_child, expected_checks = independent(parent,edges,v,cand,j,rel,k)
                stats["extensions"] += 1
                stats["state_oracle_checks"] += 1
                checks = []
'''
    original=original.replace("                ok = True","                actual_reason = None\n                ok = True")
    original=original.replace("                    p = present(cand, mapping[other], edges[h][2])",
                              "                    p = present(cand, mapping[other], edges[h][2])\n                    checks.append((h, PRESENT if p else MISSING))")
    original=original.replace("                        ok = False\n                        break","                        actual_reason = (h,'commitment')\n                        ok = False\n                        break",1)
    original=original.replace("                    if nxt > k:\n                        ok", "                    if nxt > k:\n                        actual_reason = (h,'budget')\n                        ok")
    original=original.replace("                if ok:\n                    stats",'''                assert actual_reason == reason and checks == expected_checks
                stats["status_writes"] += len(undo)
                stats["undo_writes"] += len(undo)
                stats["mapping_writes"] += 2
                stats["used_writes"] += 2
                stats["trail_records"] += len(undo)
                if ok:
                    assert state(mapping,used,status,nxt) == expected_child
                    stats''')
    candidate='''                actual_reason, staged, nxt, checks = fused(parent,incident,edges,v,j,cand,rel,k)
                assert actual_reason == reason and checks == expected_checks
                stats["edge_lookups"] += len(checks)
                stats["incident_visits"] += next((i+1 for i,(_,h) in enumerate(incident[v])
                                                 if actual_reason and h==actual_reason[0]),len(incident[v]))
                stats["staged_writes"] += len(staged)
                if reason is None:
                    mapping[v] = cand
                    used.add(cand)
                    status[j] = PRESENT
                    for h,outcome in staged:
                        status[h] = outcome
                    assert state(mapping,used,status,nxt) == expected_child
                    stats["present_descents"] += 1
                    stats["status_writes"] += 1 + len(staged)
                    stats["undo_writes"] += 1 + len(staged)
                    stats["mapping_writes"] += 2
                    stats["used_writes"] += 2
                    visit(nxt, assigned + 1)
                    for h,_ in reversed(staged):
                        status[h] = UNKNOWN
                    status[j] = UNKNOWN
                    used.remove(cand)
                    mapping[v] = None
                else:
                    stats["rejected_candidates"] += 1
                    stats["reject_state_checks"] += 1
'''
    trailer='''                restored = state(mapping,used,status,count)
                assert restored == parent
                stats["restorations"] += 1
                if reason:
                    stats["incident_rejections"] += 1
                stats["incident_lookup_count"] += len(checks)
                if log_transition is not None:
                    log_transition(dict(anchor=(anchor,a,b),frontier=j,target=v,
                        candidate=cand,parent=parent,first_failure=reason,
                        incident_order=incident[v],checks=checks,
                        staged=list(staged) if fused_mode else None,
                        successor=expected_child,restored=restored,depth=depth))
'''
    # An extra depth value is passed on both recursion branches; it is evidence only.
    raw=(raw[:begin]+pre+"                if not fused_mode:\n"+
        "".join("    "+line if line.strip() else line for line in original.splitlines(keepends=True))+
        "                else:\n"+
        "".join("    "+line if line.strip() else line for line in candidate.splitlines(keepends=True))+
        trailer+"\n"+raw[end:])
    raw=raw.replace("access=None):","access=None, fused_mode=False, log_transition=None, traversal=None):",1)
    raw=raw.replace("def visit(count, assigned):", """def visit(count, assigned, depth=0):
            traversal.update(repr((anchor, a, b, depth, assigned, tuple(mapping),
                                   tuple(status), count)).encode() + b"\\n")""")
    raw=raw.replace("            if status[j] != UNKNOWN or not crossing:",
                    '            traversal.update(f"frontier:{j}\\n".encode())\n'
                    "            if status[j] != UNKNOWN or not crossing:",1)
    raw=raw.replace("visit(nxt, assigned + 1)","visit(nxt, assigned + 1, depth + 1)")
    raw=raw.replace("visit(count + 1, assigned)","visit(count + 1, assigned, depth + 1)")
    from verify_rtt04_design import select
    namespace=vars(stage3)|dict(select=select,state=state,independent=independent,fused=fused)
    exec(compile(raw,"<RF60-offline-traversal>","exec"),namespace)
    return raw,namespace["search"]


def emit(file,row):
    file.write(json.dumps(row,separators=(",",":"))+"\n")
    file.flush()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    args=parser.parse_args()
    root=args.output
    root.mkdir()
    cases=list(stage3.fixtures())+list(custom_cases())
    assert len(cases)<=250 and sum(len(stream) for _,_,_,_,stream in cases)<600
    src,search=make_traversal()
    (root/"derived.py").write_text(src)
    (root/"manifest.json").write_text(json.dumps(dict(caps=dict(query=6,data=8,dfs=stage3.MAX_DFS,
        injections=stage3.MAX_INJECTIONS,wall_seconds=180),
        dependencies={f.name:sha256(f.read_bytes()).hexdigest() for f in
                      (Path(__file__),Path(stage3.__file__),Path(__file__).with_name("verify_rtt04_design.py"))},
        modes=MODES,cases=[dict(case=c,query=q.to_dict(),graph=g.to_dict(),k=k,updates=[vars(u) for u in stream])
               for c,q,g,k,stream in cases]),indent=2)+"\n")
    def timeout(*_):
        raise TimeoutError("RF60 offline watchdog")
    signal.signal(signal.SIGALRM,timeout)
    signal.alarm(180)
    tally=Counter()
    with (root/"results.jsonl").open("w") as out,(root/"transitions.jsonl").open("w") as traces:
        for name,q,g,k,stream in cases:
            try:
                oracle=DStarDynamicOracle(q,g,k,stage3.MAX_INJECTIONS,8,6)
            except InvalidThresholdError:
                assert name=="invalid-k"
                emit(out,dict(case=name,status="EXPECTED_REJECTION"))
                tally["EXPECTED_REJECTION"]+=1
                continue
            prepared=stage3.prepare(q)
            labels,edges,incident=prepared
            ranks={i:stage3.static_order(i,a,b,edges,incident) for i,(a,b,_) in enumerate(edges)}
            orbits=stage3.witnesses(labels,edges)
            for step,update in enumerate(stream):
                before=oracle.G
                delta=oracle.apply_update(update)
                snap=oracle.G if update.op=="INSERT" else before
                for mode,(anchor,frontier) in MODES.items():
                    arms={}
                    trace_lists=[]
                    traversal_hashes=[]
                    for fused_mode in (False,True):
                        access=None
                        if frontier=="order-c":
                            access=Access(Storage(snap.vertices,snap.edges),"A1",Counter(),degrees(snap.vertices,snap.edges))
                            access.query_labels,access.incidence,access.plans=labels,incident,ranks
                            access.alternative_degrees={}
                        detailed=[] if mode=="F10" and name in ("K33-k2-03-r1-s3","RF58-C5-4",
                                   "RF58-persistent-tombstones","triangle-k1-01-r0-s0") else None
                        def log_transition(row):
                            detailed.append(row)
                            emit(traces,dict(case=name,step=step,mode=mode,fused=fused_mode,
                                              snapshot="after" if update.op=="INSERT" else "before",**row))
                        traversal=sha256()
                        raw,stats=search(prepared,snap,k,update,(mode,anchor=="dm-b",False,frontier=="static"),
                            ranks,orbits,access=access,fused_mode=fused_mode,
                            log_transition=log_transition if detailed is not None else None,traversal=traversal)
                        assert not stage3.validate(raw,delta,q,snap,update,k),(name,step,mode)
                        arms[fused_mode]=(raw,stats)
                        trace_lists.append(detailed)
                        traversal_hashes.append(traversal.hexdigest())
                    a,b=(v[1] for v in arms.values())
                    try:
                        assert arms[False][0]==arms[True][0]
                        assert traversal_hashes[0]==traversal_hashes[1],traversal_hashes
                        for key in ("dfs_states","candidate_evaluations","extensions","present_descents",
                                    "missing_descents","incident_rejections","edge_lookups","incident_lookup_count",
                                    "incident_visits","launches","leaves","raw_emissions","unique_emissions"):
                            assert a[key]==b[key],(key,a[key],b[key])
                        if trace_lists[0] is not None:
                            assert [{k:v for k,v in x.items() if k!="staged"} for x in trace_lists[0]] == [
                                {k:v for k,v in x.items() if k!="staged"} for x in trace_lists[1]]
                    except AssertionError as error:
                        emit(out,dict(case=name,step=step,mode=mode,status="FAIL",reason=repr(error),arms=arms))
                        raise
                    tally["PASS"]+=1
                    tally["state_checks"]+=a["state_oracle_checks"]+b["state_oracle_checks"]
                    tally["restorations"]+=a["restorations"]+b["restorations"]
                    tally["fused_rejection_checks"]+=b["reject_state_checks"]
                    emit(out,dict(case=name,step=step,mode=mode,status="PASS",legacy=a,fused=b,
                                  traversal_sha256=traversal_hashes[0],ordered_raw=arms[True][0],entered=delta.entered,exited=delta.exited))
    (root/"summary.json").write_text(json.dumps(tally,indent=2)+"\n")
    print(dict(tally))


if __name__=="__main__":
    main()
