#!/usr/bin/env python3
"""RF60 bounded semantic, write, trail and containment negative controls."""
from argparse import ArgumentParser
from collections import defaultdict
import json
from pathlib import Path

from verify_rtt05_design import U, P, M, emit, fused, independent, stage3, state
from dstar_oracle import DStarDynamicOracle


def search_controls(out):
    """Replay inherited search/output mutations against fresh M0 matches."""
    pending = dict(N33=("N04", "FULL_TUPLE_MISMATCH"),
                   N34=("N15", "FULL_TUPLE_MISMATCH"),
                   N35=("N19", "member anchor image"),
                   N39=("N20", "RAW_DUPLICATE"))
    for name, query, graph, k, stream in stage3.fixtures():
        if name == "invalid-k":
            continue
        oracle = DStarDynamicOracle(query, graph, k, stage3.MAX_INJECTIONS, 8, 6)
        prepared = stage3.prepare(query)
        labels, edges, incident = prepared
        ranks = {i: stage3.static_order(i, a, b, edges, incident)
                 for i, (a, b, _) in enumerate(edges)}
        orbits = stage3.witnesses(labels, edges)
        for step, update in enumerate(stream):
            before = oracle.G
            delta = oracle.apply_update(update)
            snapshot = oracle.G if update.op == "INSERT" else before
            for key, (mutant, expected) in list(pending.items()):
                mode = stage3.MODES[6 if key == "N35" else 2]
                positive, _ = stage3.search(prepared,snapshot,k,update,mode,ranks,orbits)
                assert not stage3.validate(positive,delta,query,snapshot,update,k)
                raw = []
                try:
                    raw, _ = stage3.search(prepared,snapshot,k,update,mode,ranks,orbits,
                                           "" if key == "N39" else mutant)
                    if key == "N39" and len(raw) > 1:
                        raw[-1] = raw[0]
                        assert len(raw) == len(positive)
                    reason = stage3.validate(raw,delta,query,snapshot,update,k)
                except (stage3.Cap, stage3.Invariant) as error:
                    reason,raw = str(error),error.raw
                detected = reason == expected
                emit(out,dict(search_mutation=key, exact_mutation=mutant, scope="offline traversal",
                              case=name, step=step, matched_positive=positive, negative=raw,
                              expected_reason=expected, actual_reason=reason,
                              status="DETECTED" if detected else "SURVIVED_CASE"))
                if detected:
                    del pending[key]
            if not pending:
                return 0
    for key in pending:
        emit(out,dict(search_mutation=key,status="SURVIVED"))
    return len(pending)


def fixtures():
    # v=3 is about to be assigned and 0--3 is the selected frontier.
    edges=[(0,3,1),(1,3,1),(2,3,1),(3,4,1)]
    incident=[[] for _ in range(5)]
    for j,(a,b,_) in enumerate(edges):
        incident[a].append((b,j))
        incident[b].append((a,j))
    for a in incident:
        a.sort()
    mapping=(-7,50,84,None,None)
    for known in (U,P,M):
        for second in (U,P,M):
            for physical in (None,1,"1"):
                for other in (None,1,"1"):
                    for budget in (0,1,2):
                        r=int(known==M)+int(second==M)
                        if r>budget:
                            continue
                        rel={(-7,101):1,(50,101):physical,(84,101):other}
                        status=(U,known,second,U)
                        yield state(mapping,(-7,50,84),status,r),edges,incident,rel,budget


def controls(path):
    cases=defaultdict(list)
    fail=0
    with path.open("x") as out:
        def trial(id,meaning,reason,positive,actual,witness):
            nonlocal fail
            detected=positive!=actual
            if not detected:
                fail+=1
            emit(out,dict(id=id,mutation=meaning,scope="isolated offline control",
                status="DETECTED" if detected else "SURVIVED",expected_reason=reason,
                actual_reason=reason if detected else "",matched_positive=positive,actual=actual,witness=witness))
        for i,(parent,edges,inc,rel,k) in enumerate(fixtures()):
            args=parent,inc,edges,3,0,101,rel,k
            refusal,plan,new_count,scans=fused(*args)
            expected,child,reference=independent(parent,edges,3,101,0,rel,k)
            assert refusal==expected and scans==reference
            if refusal is None:
                apply=dict(plan)|{0:P}
                result=state((-7,50,84,101,None),(*parent[1],101),
                             (apply.get(j,s) for j,s in enumerate(parent[2])),new_count)
                assert child==result
                restored=tuple(U if j in apply else s for j,s in enumerate(result[2]))
                assert restored==parent[2]
                if plan:
                    cases["N15"].append((i,child[2],tuple(parent[2][j] if j==plan[0][0] else s for j,s in enumerate(child[2]))))
                    cases["N16"].append((i,child[2],tuple((M if s==P else P) if j==plan[0][0] else s for j,s in enumerate(child[2]))))
                    cases["N17"].append((i,child[2],tuple(parent[2][j] if j==plan[-1][0] else s for j,s in enumerate(child[2]))))
                if scans:
                    cases["N18"].append((i,len(scans),2*len(scans)))
                if any(p==M for _,p in plan):
                    cases["N10"].append((i,new_count,new_count-1))
                if any(parent[2][j]==M and p==M for j,p in scans):
                    cases["N09"].append((i,new_count,new_count+1))
                if new_count==k and any(p==M for _,p in plan):
                    cases["N14"].append((i,True,False))
            elif refusal[1]=="commitment":
                name="N07" if parent[2][refusal[0]]==P else "N08"
                cases[name].append((i,refusal,None))
            else:
                cases["N13"].append((i,refusal,None))
            wrong=rel|{k:1 for k,v in rel.items() if v=="1"}
            alt=fused(parent,inc,edges,3,0,101,wrong,k)
            if alt!=(refusal,plan,new_count,scans):
                cases["N11"].append((i,(refusal,plan,new_count,scans),alt))
            wrong=dict(rel)
            wrong[(50,101)]=None if rel[(50,101)]==1 else 1
            alt=fused(parent,inc,edges,3,0,101,wrong,k)
            if alt!=(refusal,plan,new_count,scans):
                cases["N12"].append((i,(refusal,plan,new_count,scans),alt))
            emit(out,dict(case=i,status="PASS",scope="defensive" if P in parent[2] else "isolated state",
                         parent=parent,relation=[[a,b,v] for (a,b),v in rel.items()],k=k,
                         first_failure=refusal,child=child,checks=scans,staged=plan))
        names=dict(N07="ignore existing PRESENT conflict",N08="ignore existing MISSING conflict",
            N09="double-count existing MISSING",N10="omit newly missing deficit",
            N11="coerce typed labels",N12="read alternate snapshot",N13="admit one over budget",
            N14="reject exact boundary",N15="omit first resolution",N16="reverse commitment",
            N17="apply a proper prefix",N18="lookup each incident again on apply")
        for key,meaning in names.items():
            i,expected,actual=cases[key][0]
            trial(key,meaning,"LOOKUP_COUNT_MISMATCH" if key=="N18" else "STATE_MISMATCH",
                  expected,actual,f"isolated incident witness {i}")
        atoms={
            "N01":("skip used check",False,101==101,"used set {101}"),
            "N02":("ignore frontier label",False,True,"edge integer 1 vs query string 1"),
            "N03":("ignore vertex label",False,True,"vertex integer 1 vs query string 1"),
            "N04":("swap selected mapped endpoint",(-7,101),(50,101),"selected edge (0,3)"),
            "N05":("include unresolved other endpoint",[1,2],[1,2,3],"vertex 4 unmapped"),
            "N06":("include selected frontier lookup",[1,2],[0,1,2],"selected frontier 0"),
            "N19":("write mapping on rejection",0,2,"no parent writes, even if restored"),
            "N20":("write used flag on rejection",0,2,"no parent writes, even if restored"),
            "N21":("retain status on rejection",U,M,"rejected transition"),
            "N22":("retain deficit on rejection",0,1,"rejected transition"),
            "N23":("reuse stale sibling staged list",[],[(1,P)],"empty following candidate"),
            "N24":("store child into parent slot",[(1,P)],[(2,M)],"nested trail"),
            "N25":("index frame by mapped count",1,0,"MISSING increases depth without assignment"),
            "N26":("undo child range as parent",[(1,U)],[(2,U)],"different trail ranges"),
            "N27":("omit edge undo",U,P,"post-child restoration"),
            "N28":("omit deficit restoration",0,1,"post-child restoration"),
            "N29":("omit used-data undo",(),(101,),"post-child restoration"),
            "N30":("omit mapping restoration",None,101,"post-child restoration"),
            "N31":("wrap allocation multiply",False,True,"uint64, count 2^62, stride 4, cap 65536"),
            "N32":("publish partial storage",False,True,"optional preparation failure"),
            "N33":("omit MISSING descent",2,1,"deferred triangle requires alternate PRESENT"),
            "N34":("relax strict leaf boundary",False,0<=1,"leaf missing 0, k=1"),
            "N35":("use forward witness",(2,0,1),(1,2,0),"non-involutory 3-cycle"),
            "N36":("admit operation after exhaustion",False,True,"used=limit before staged append"),
            "N37":("report fused on fallback","legacy","fused","optional preparation cap"),
            "N38":("publish partial digest",None,1,"failed step with one staged tuple"),
            "N39":("accept count-only match",False,len([(0,1),(0,1)])==2,"two duplicate raw tuples")}
        for name,(meaning,expected,mutated,witness) in atoms.items():
            category=("WRITE_INVARIANT_VIOLATION" if name in ("N19","N20") else
                      "RESOURCE_VIOLATION" if name in ("N31","N32","N36") else
                      "REPORTING_VIOLATION" if name in ("N37","N38") else "STATE_MISMATCH")
            trial(name,meaning,category,expected,mutated,witness)
        fail += search_controls(out)
    return int(fail!=0)


if __name__=="__main__":
    parser=ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    raise SystemExit(controls(parser.parse_args().output))
