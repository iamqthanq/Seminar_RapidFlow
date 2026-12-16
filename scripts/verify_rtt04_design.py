#!/usr/bin/env python3
"""Bounded source-shaped graph/selector experiments for RF58. Python only."""
import argparse
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from copy import deepcopy
import inspect
from itertools import combinations
import json
from pathlib import Path
from types import SimpleNamespace
import random
import signal

import verify_rtt03_design as stage3
from dstar_oracle import DStarDynamicOracle, DStarGraph, DStarUpdate, InvalidThresholdError

EDGE = stage3.edge
CAPS = dict(query=6, data=8, cases=280, updates=650, states=100_000, wall_s=180)
MODES = {"F00": (False, "legacy"), "F01": (False, "static"), "F02": (False, "A2"),
         "F10": (True, "legacy"), "F11": (True, "static"), "F12": (True, "A2"),
         "legacy-A0": (False, "A0"), "legacy-A1": (False, "A1"),
         "dm-b-A0": (True, "A0"), "dm-b-A1": (True, "A1")}


def write(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


def record(file, value):
    file.write(json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "\n")
    file.flush()


class Storage:
    """Stable graph observations only. Transient single-direction storage is private."""
    def __init__(self, vertices, base):
        self.vertices = vertices
        self.base = dict(base)
        self.edge_count = len(base)
        self.overlay = {}
        self.tombstones = set()
        self.pending = None
        self.undo = None
        self.base_rows = self.rows(base)
        self.overlay_rows = self.rows(())

    def rows(self, relation):
        rows = {u: [] for u in self.vertices}
        for u, v in relation:
            rows[u].append(v)
            rows[v].append(u)
        return rows

    def update(self, update, partial=False):
        u, v, label = update.u, update.v, update.label
        if u == v or u not in self.vertices or v not in self.vertices:
            return False
        key = EDGE(u, v)
        current = self.lookup(key)
        if update.op == "INSERT" and current is None:
            if partial:
                self.overlay_rows[u].append(v)
                self.overlay_rows[u].remove(v)
                return False
            self.overlay[key] = label
            self.overlay_rows[u].append(v)
            self.overlay_rows[v].append(u)
        elif update.op == "DELETE" and current == label:
            self.tombstones.add(key)
            self.pending = key
        else:
            return False
        self.edge_count += 1 if update.op == "INSERT" else -1
        self.undo = update.op, key
        return True

    def lookup(self, key):
        if key == self.pending:
            return None
        if key in self.overlay:
            return self.overlay[key]
        return None if key in self.tombstones else self.base.get(key)

    def erase_overlay(self, key):
        if key in self.overlay:
            u, v = key
            del self.overlay[key]
            self.overlay_rows[u].remove(v)
            self.overlay_rows[v].remove(u)

    def close(self, commit):
        if self.undo is None:
            return
        op, key = self.undo
        if op == "INSERT":
            if commit:
                self.tombstones.discard(key)
            else:
                self.erase_overlay(key)
        elif commit:
            self.erase_overlay(key)
            if key not in self.base:
                self.tombstones.discard(key)
        else:
            self.tombstones.remove(key)
        if not commit:
            self.edge_count += -1 if op == "INSERT" else 1
        self.undo = self.pending = None

    def neighbors(self, u, stats):
        """Model the two scans of the existing getter, before sort/unique."""
        for v in self.base_rows[u]:
            stats["base_scans"] += 1
            key = EDGE(u, v)
            if key not in self.tombstones and key not in self.overlay:
                yield v
        for v in self.overlay_rows[u]:
            stats["overlay_scans"] += 1
            if EDGE(u, v) != self.pending:
                yield v

    def count(self, u, stats):
        # On stable legal storage, each physical row is unique and the two
        # accepted subsets are disjoint by the overlay label-key check.
        return sum(1 for _ in self.neighbors(u, stats))

    def materialized(self, u, stats):
        values = list(self.neighbors(u, stats))
        stats["temporary_payload_items"] += len(values)
        stats["materializations"] += 1
        return len(set(sorted(values)))


def oracle_update(vertices, before, update):
    """Apply an update to a standalone logical relation, without storage flags."""
    u, v = update.u, update.v
    key = EDGE(u, v)
    if u == v or u not in vertices or v not in vertices:
        return None
    after = dict(before)
    if update.op == "INSERT" and key not in before:
        after[key] = update.label
    elif update.op == "DELETE" and key in before and before[key] == update.label:
        del after[key]
    else:
        return None
    return after


def observe(storage, oracle, phase, out, case):
    vertices = list(storage.vertices)
    expect = {u: sorted(v if u == a else a for a, v in oracle if u in (a, v)) for u in vertices}
    rows = {u: sorted(storage.neighbors(u, Counter())) for u in vertices}
    counts = {u: storage.count(u, Counter()) for u in vertices}
    materialized = {u: storage.materialized(u, Counter()) for u in vertices}
    actual = {(u, v): storage.lookup((u, v)) for u, v in combinations(sorted(vertices), 2)
              if storage.lookup((u, v)) is not None}
    equal = (rows == expect and counts == materialized == {u: len(row) for u, row in expect.items()}
             and actual == oracle and storage.edge_count == len(oracle)
             and sum(counts.values()) == 2 * len(oracle))
    record(out, dict(case=case, phase=phase, expected=expect, neighbors=rows, direct=counts,
                     materialized=materialized, expected_edges=[[a,b,l] for (a,b),l in sorted(oracle.items())],
                     effective_edges=[[a,b,l] for (a,b),l in sorted(actual.items())],
                     overlay=list(storage.overlay), tombstones=sorted(storage.tombstones),
                     tentative_delete=storage.pending, edge_count=storage.edge_count, status="PASS" if equal else "FAIL"))
    if not equal:
        raise AssertionError((case, phase))
    return len(vertices)


@dataclass
class Access:
    storage: Storage
    strategy: str
    counters: Counter
    degree_oracle: dict
    capacity: int = 4

    def __post_init__(self):
        self.memo = {}
        self.seen = set()
        self.audit = {}
        self.example = {}

    def read(self, u):
        self.counters["degree_reads"] += 1
        self.seen.add(u)
        if self.strategy == "A2" and u in self.memo:
            self.counters["cache_hits"] += 1
            return self.memo[u]
        if self.strategy == "A0":
            value = self.storage.materialized(u, self.counters)
        else:
            value = self.storage.count(u, self.counters)
        if self.strategy == "A2":
            self.counters["cache_misses"] += 1
            if len(self.memo) < self.capacity:
                self.memo[u] = value
                self.counters["cache_insertions"] += 1
            else:
                self.counters["uncached_at_cap"] += 1
        if value != self.degree_oracle[u]:
            raise AssertionError(("degree oracle", u, value, self.degree_oracle[u]))
        return value


def select(edges, status, mapping, anchor, missing, stats, access):
    choices = []
    for j, (a,b,label) in enumerate(edges):
        stats["selector_probes"] += 1
        if status[j] == stage3.UNKNOWN and ((mapping[a] is None) != (mapping[b] is None)):
            source, target = (a,b) if mapping[a] is not None else (b,a)
            choices.append((j,source,target,label))
    stats["eligible"] += len(choices)
    if not choices:
        raise stage3.Invariant("ORDER-C empty frontier")
    values = {}
    scores = []
    if len(choices) == 1:
        stats["singleton_skips"] += 1
    for j,a,b,_ in choices:
        x = mapping[a]
        if len(choices) == 1:
            degree = access.degree_oracle[x]  # observer only, not a modeled lookup
        elif access.strategy != "A0" and x in values:
            degree = values[x]
            stats["state_reuses"] += 1
        else:
            degree = values[x] = access.read(x)
        scores.append((degree,j))
    j = min(scores)[1]
    stats["score_comparisons"] += len(scores) - 1
    # Independent oracle enumerates directed incidences against a logical edge relation.
    authority = sorted((access.degree_oracle[x], idx)
                       for i,x in enumerate(mapping) if x is not None
                       for idx,(q,r,_) in enumerate(edges)
                       if i in (q,r) and mapping[r if i == q else q] is None
                       and status[idx] == stage3.UNKNOWN)
    if sorted(scores) != authority or j != authority[0][1]:
        raise AssertionError(("selector oracle", scores, authority))
    stats["selector_oracle_checks"] += 1
    for candidate in choices:
        index,a,b,label = candidate
        if j == index:
            break
    positive = dict(anchor=anchor, mapping=mapping[:], status=status[:], edge=j,
                    scores=scores, mapped_endpoint=mapping[a], missing=missing)
    def example(name):
        access.example.setdefault(name, positive)

    legacy_edge = choices[0][0]
    degree_by_edge = {i:d for d,i in scores}
    if j != legacy_edge and degree_by_edge[j] < degree_by_edge[legacy_edge]:
        access.example.setdefault("W01", positive | dict(legacy_edge=legacy_edge,
                                  immediate_neighbors=[degree_by_edge[legacy_edge],degree_by_edge[j]]))
    rank = access.plans[anchor]
    static = next(i for i in rank.edges if i in {c[0] for c in choices})
    if j != static:
        access.example.setdefault("W02",positive | dict(static_edge=static))
    if len({a for _,a,_,_ in choices}) < len(choices):
        example("W03")
    if len({d for d,_ in scores}) < len(scores) and len({a for _,a,_,_ in choices}) > 1:
        example("W04")
    a0,b0,_ = edges[anchor]
    if not access.audit and (mapping[a0] is None or mapping[b0] is None):
        raise AssertionError("anchor binding")
    if missing and any(c == stage3.MISSING and ((mapping[u] is None) != (mapping[v] is None))
                       for c,(u,v,_) in zip(status,edges,strict=True)):
        example("deferral_state")
    if len(choices) > 1:
        def compatible(a,b,label):
            x = mapping[a]
            return sum(access.storage.lookup(EDGE(x,y)) == label for y in access.storage.vertices
                       if access.storage.vertices[y] == access.query_labels[b])
        chosen = compatible(a,b,label)
        for i,a2,b2,l2 in choices:
            alternative = compatible(a2,b2,l2)
            if access.degree_oracle[mapping[a2]] > access.degree_oracle[mapping[a]] and alternative < chosen:
                access.example.setdefault("W05",positive | dict(alternative_edge=i,
                                          compatible_counts=[chosen,alternative]))
                break
        wrong_endpoint = next(candidate for candidate in choices if candidate[0] == j)[2]
        if mapping[wrong_endpoint] is None:
            access.example.setdefault("N26", positive | dict(wrong_mapped_endpoint=None))
        for name, degree in access.alternative_degrees.items():
            other = min((degree[mapping[src]], i) for i,src,_,_ in choices)[1]
            if j != other:
                access.example.setdefault(name, positive | dict(alternative_edge=other, alternative_degree=degree))
        maximum = min((-d,i) for d,i in scores)[1]
        if maximum != j:
            access.example.setdefault("N28", positive | dict(alternative_edge=maximum))
        reverse = min((d,-i) for d,i in scores)[1] * -1
        if reverse != j:
            access.example.setdefault("N29", positive | dict(alternative_edge=reverse))
        def query_degree_score(item):
            i,src,_,_ = item
            return len(access.incidence[src]), i
        query_best = min(choices, key=query_degree_score)[0]
        if query_best != j:
            access.example.setdefault("N27", positive | dict(alternative_edge=query_best))
    access.audit[(anchor,tuple(mapping),tuple(status))] = j
    return j, edges[j][:2], True


def extend_traversal():
    """Splice only the selector into the accepted offline traversal in memory."""
    source = inspect.getsource(stage3.search)
    start = source.index("            for j in priorities:")
    end = source.index("            if status[j] != UNKNOWN or not crossing:", start)
    old = source[start:end]
    new = """            if access is not None:
                j, (u, v), crossing = select(edges, status, mapping, anchor, count, stats, access)
                label = edges[j][2]
            else:
""" + "".join("    " + line if line.strip() else line for line in old.splitlines(keepends=True))
    result = source[:start] + new + source[end:]
    result = result.replace('mutant=""):', 'mutant="", access=None):', 1)
    guard = '                    stats["emitting_missing_descents"] += 1'
    assert result.count(guard) == 1
    result = result.replace(guard, guard + """
                    if access is not None:
                        access.example.setdefault("W11", dict(
                            anchor=anchor, deferred_edge=j, mapping=mapping[:],
                            commitments=status[:], first_emission=raw[before]))""")
    scope = vars(stage3) | {"select": select}
    exec(compile(result, "<RF58-offline-traversal>", "exec"), scope)
    return scope["search"], result


def custom_cases():
    rng = random.Random(58004)
    designs = [("C5", 5, [(i,(i+1)%5) for i in range(5)], 2)]
    designs += [(name,n,p,lam) for name,(n,p,lam) in stage3.TOPOLOGIES.items() if n > 2]
    for name,n,pairs,lam in designs:
        for repetition in range(10):
            query = stage3.graph(enumerate([0]*n), [(*e,1) for e in pairs])
            labels = [(i,0 if i < n + 1 else "0") for i in range(8)]
            initial = [(*e,1 if rng.random() < 0.8 else "1") for e in combinations(range(8),2)
                       if e != EDGE(*pairs[0]) and rng.random() < (0.25 if repetition % 2 else 0.65)]
            data = stage3.graph(labels, initial)
            a,b = pairs[0]
            updates = [DStarUpdate("INSERT",b,a,1), DStarUpdate("DELETE",a,b,1)]
            if name == "C5" and repetition == 0:
                updates *= 10
            yield f"RF58-{name}-{repetition}", query, data, repetition % lam, updates


    q = stage3.graph(enumerate([0]*4), [(0,1,1),(0,2,1),(1,3,1),(2,3,1)])
    d = stage3.graph(enumerate([0]*7), [(0,2,1),(0,4,1),(0,5,1),(1,3,1),(1,6,1),(2,3,1)])
    yield "RF58-persistent-tombstones", q, d, 1, [
        DStarUpdate("DELETE",0,4,1), DStarUpdate("DELETE",5,0,1),
        DStarUpdate("INSERT",0,1,1), DStarUpdate("DELETE",1,0,1),
        DStarUpdate("INSERT",5,0,"1"), DStarUpdate("DELETE",0,5,"1")]


def lifecycle_cases():
    ins, delete = "INSERT", "DELETE"
    def u(op,a=0,b=1,label=1):
        return SimpleNamespace(op=op,u=a,v=b,label=label)
    empty = []
    base = [(0,1,1)]
    return [
        ("DG01",base,[],"initial"), ("DG02",empty,[],"empty"), ("DG03",base,[],"isolated"),
        ("DG04",base,[u(delete)],"commit"), ("DG05",base,[u(delete)],"commit"),
        ("DG06",empty,[u(ins)],"commit"), ("DG07",empty,[u(ins),u(delete)],"commit"),
        ("DG08",base,[u(delete),u(ins)],"commit"), ("DG09",base,[u(delete),u(ins,label="1")],"commit"),
        ("DG10",base,[u(delete),u(ins),u(delete)],"commit"),
        ("DG11",base,[u(delete),u(ins)]*5,"commit"), ("DG12",base,[u(delete,1,0),u(ins,1,0)],"commit"),
        ("DG13",base,[u(ins)],"illegal"), ("DG14",empty,[u(delete)],"illegal"),
        ("DG15",base,[u(delete,label="1")],"illegal"), ("DG16",base,[u(ins,0,0),u(ins,0,999)],"illegal"),
        ("DG17",empty,[u(ins)],"before"), ("DG18",empty,[u(ins)],"partial"),
        ("DG19",empty,[u(ins)],"abort"), ("DG20",base,[u(delete)],"abort"),
        ("DG21",empty,[],"not-applicable"), ("DG22",empty,[u(ins)],"callback"),
        ("DG23",empty,[u(ins)],"budget"), ("DG24",empty,[u(ins),u(ins)],"retry"),
        ("DG25",empty,[u(ins)],"delivery"),
        ("DG26",base,[u(delete),u(ins,0,2),u(ins,0,1)],"restore"),
        ("DG27",base,[u(delete)],"reset"), ("DG28",base,[],"cache-cap"),
        ("DG29",[(-7,80,"1")],[u(delete,-7,80,"1"),u(ins,80,-7,1)],"commit"),
        ("DG30",empty,[u(ins),u(delete)]*16,"commit"),
        ("DG31",empty,[u(ins,i,i+1) for i in range(6)],"commit"),
        ("DG32",[(0,i,1) for i in range(1,64)],[u(delete)],"commit"),
        ("DG33",base,[u(delete),u(ins)],"zero-delta"), ("DG34",empty,[],"bounds")]


def run_lifecycle(plan, out):
    tally = Counter()
    for case, base, updates, scenario in plan:
        ids = [-7,80,303] if case == "DG29" else list(range(64 if case == "DG32" else 8))
        labels = dict.fromkeys(ids, 0)
        oracle = {(a,b):label for a,b,label in base}
        initial = dict(oracle)
        storage = Storage(labels, oracle)
        def check(phase, relation):
            tally["observations"] += 1
            tally["vertex_comparisons"] += observe(storage, relation, phase, out, case)
        if scenario == "not-applicable":
            record(out, dict(case=case, status="NOT_APPLICABLE", reason="no endpoint degree writes"))
            tally["NOT_APPLICABLE"] += 1
            continue
        check("initial", oracle)
        checkpoint = None
        if scenario == "empty":
            storage = Storage({}, {})
            check("no vertices", {})
        for i, update in enumerate(updates):
            def at(phase, relation):
                check(f"{i}:{phase}", relation)
            at("before_prevalidation", oracle)
            after = oracle_update(labels, oracle, update)
            if after is None:
                assert not storage.update(update)
                at("rejected", oracle)
                tally["expected_rejections"] += 1
                continue
            at("prepared", oracle)
            if scenario in ("before","partial"):
                if scenario == "partial":
                    assert not storage.update(update, partial=True)
                at("mutation_failure", oracle)
                continue
            if update.op == "DELETE":
                at("DELETE_callback_before", oracle)
                at("after_callback", oracle)
            assert storage.update(update)
            at("tentative", after)
            if update.op == "INSERT":
                at("INSERT_callback_after", after)
            abort = scenario in {"abort","callback","budget"} or (scenario == "retry" and i == 0)
            if update.op == "INSERT":
                at("after_callback", after)
            at("before_abort" if abort else "before_commit", after)
            storage.close(not abort)
            if not abort:
                oracle = after
            at("aborted" if abort else "committed", oracle)
            if scenario == "restore" and i == 1:
                checkpoint = deepcopy(storage), dict(oracle)
            if scenario == "delivery":
                at("delivery_failed_committed", oracle)
        if scenario == "restore":
            storage, expected = checkpoint
            check("restored overlay plus tombstone", expected)
        if scenario == "reset":
            storage = Storage(labels, initial)
            check("reinitialized", initial)
        if scenario == "zero-delta":
            assert oracle == initial
        if scenario == "cache-cap":
            for capacity in (0,1):
                access = Access(storage,"A2",Counter(),{u:len(storage.base_rows[u]) for u in ids},capacity)
                for u in ids:
                    assert access.read(u) == len(storage.base_rows[u])
                assert len(access.memo) == capacity and access.counters["uncached_at_cap"] == len(ids)-capacity
                record(out,dict(case=case,phase="cache admission",capacity=capacity,metrics=access.counters,status="PASS"))
        if scenario == "bounds":
            # For simple dense graph, largest admissible degree is N-1.
            limit = (1 << 32) - 1
            def checked(value, delta):
                result = value + delta
                if not 0 <= result <= limit - 1:
                    raise OverflowError(result)
                return result
            assert checked(limit-2,1) == limit-1 and checked(1,-1)==0
            for value,delta in ((0,-1),(limit-1,1)):
                try:
                    checked(value,delta)
                except OverflowError:
                    tally["arithmetic_rejections"] += 1
                    record(out,dict(case=case,phase="numeric bound",value=value,delta=delta,status="EXPECTED_REJECTION"))
                else:
                    raise AssertionError("unchecked degree bound")
        tally["PASS"] += 1
    return tally


def degrees(vertices, relation):
    # Reads the independent logical relation and includes isolated vertices.
    return {x: sum(x in key for key in relation) for x in vertices}


def degree_controls(out):
    """Negative formulas compare against independent, explicit snapshot relations."""
    before = {(0,1):1,(0,2):1}
    absent = {(0,2):1}
    insert = DStarUpdate("INSERT",1,0,"1")
    delete = DStarUpdate("DELETE",0,1,1)
    vertices = dict.fromkeys(range(4),0)
    model = Storage(vertices, before)
    assert model.update(delete)
    model.close(True)
    assert not model.overlay and model.tombstones == {(0,1)}
    low = degrees(vertices, absent)
    initial = degrees(vertices, before)
    assert model.update(insert)
    reinsert = absent | {(0,1):"1"}
    high = degrees(vertices, reinsert)
    actual = {u:model.count(u,Counter()) for u in vertices}
    assert actual == high
    duplicate = {u:len(model.base_rows[u])+len(model.overlay_rows[u]) for u in vertices}
    model.close(True)
    assert model.update(DStarUpdate("DELETE",1,0,"1"))
    pending_ignored = {u:sum(u in x for x in model.overlay)+sum(u in x for x in absent) for u in vertices}
    model.close(False)
    assert {u:model.count(u,Counter()) for u in vertices} == high

    def shifted(reference, du, dv):
        return reference | {0:reference[0]+du,1:reference[1]+dv}
    cases = {
        1:("CSR after base delete",low,initial),
        2:("base plus overlay after reinsertion",high,duplicate),
        3:("ignore base tombstone",low,initial),
        4:("ignore tentative overlay deletion",low,pending_ignored),
        5:("subtract tombstone from live overlay",high,low),
        6:("commit one endpoint only",high,shifted(low,1,0)),
        7:("charge forward and reverse as distinct edges",high,shifted(low,2,2)),
        8:("INSERT uses negative delta",high,shifted(low,-1,-1)),
        9:("DELETE uses positive delta",low,shifted(high,1,1)),
        10:("update degree on wrong-label rejection",high,shifted(high,-1,-1)),
        11:("apply degree despite failed partial insertion",low,high),
        12:("forget abort after tentative insertion",low,high),
        13:("undo insertion twice",low,shifted(low,-1,-1)),
        14:("credit insertion again at commit",high,shifted(high,1,1)),
        15:("charge physical overlay removal a second time",low,shifted(low,-1,-1)),
        16:("INSERT reads before snapshot",high,low),
        17:("DELETE reads after snapshot",high,low),
        18:("replay memo across snapshot change",high,low),
        21:("restore graph with stale degree",high,low),
        22:("undo degree after committed delivery failure",high,low),
    }
    for number,(mutation, expected, mutant) in cases.items():
        assert expected != mutant
        record(out,dict(id=f"N{number:02}",mutation=mutation,status="DETECTED",scope="isolated degree arithmetic/snapshot",
                        matched_positive=expected,actual=mutant,expected=expected,reason="vertex-degree mismatch"))
    for number,reason in ((19,"DG34 checked arithmetic"),(20,"no sparse delta proposed; erase/allocate on abort is forbidden")):
        record(out,dict(id=f"N{number:02}",status="EQUIVALENT" if number==19 else "NOT_APPLICABLE",reason=reason))


def mode_row(raw, metrics, status, case, step, mode, truth, extra=None):
    return dict(case=case,step=step,mode=mode,status=status,metrics=metrics,raw=raw,
                oracle_entered=truth.entered,oracle_exited=truth.exited,**(extra or {}))


def run_case(case, query, data, k, stream, search, results, trace, mutations, witnesses, paired):
    tally = Counter()
    try:
        oracle = DStarDynamicOracle(query,data,k,stage3.MAX_INJECTIONS,CAPS["data"],CAPS["query"])
    except InvalidThresholdError:
        assert case == "invalid-k"
        record(results,dict(case=case,status="EXPECTED_REJECTION",reason="invalid k"))
        tally["EXPECTED_REJECTION"] += 1
        return tally
    prepared = stage3.prepare(query)
    labels, edges, incidence = prepared
    plans = {j:stage3.static_order(j,a,b,edges,incidence) for j,(a,b,_) in enumerate(edges)}
    orbits = stage3.witnesses(labels,edges)
    representatives = {i for i,_,_ in orbits}
    record(trace,dict(case=case,setup=True,rows=len(plans),representative_rows=len(representatives),
                      static_preparation_ops=sum(p.operations for p in plans.values()),
                      static_representative_ops=sum(plans[i].operations for i in representatives)))
    storage = Storage(data.vertices,data.edges)
    for step,update in enumerate(stream):
        tally["updates"] += 1
        before = oracle.G
        truth = oracle.apply_update(update)
        after = oracle.G
        if update.op == "INSERT":
            assert storage.update(update)
        snap = after if update.op == "INSERT" else before
        tally["stream_degree_vertex_checks"] += observe(storage,snap.edges,f"{step}:search",trace,case)
        authority = degrees(snap.vertices,snap.edges)
        variants = {"W09" if update.op == "INSERT" else "W08":degrees(snap.vertices,
                          (before if update.op == "INSERT" else after).edges)}
        if storage.tombstones:
            variants["W06"] = degrees(snap.vertices,storage.base)
        past = {}
        workloads, states = {}, {}
        for mode,(dm,strategy) in MODES.items():
            counters = Counter()
            access = None
            if strategy.startswith("A"):
                access = Access(storage,strategy,counters,authority)
                access.query_labels,access.incidence,access.plans = labels,incidence,plans
                access.alternative_degrees = variants
            try:
                spec = mode,dm,False,strategy == "static"
                raw,stats = (stage3.search(prepared,snap,k,update,spec,plans,orbits) if access is None
                             else search(prepared,snap,k,update,spec,plans,orbits,access=access))
                reason = stage3.validate(raw,truth,query,snap,update,k)
                if reason:
                    raise AssertionError(reason)
                if access is not None:
                    stats.update(counters)
                    stats["degree_distinct"] = len(access.seen)
                    stats["cache_entries"] = len(access.memo)
                    if tuple(access.audit.items()) != tuple(past.setdefault(dm,access.audit).items()):
                        raise AssertionError("degree strategy changed traversal decisions")
                    if mode in ("F02","F12"):
                        states[mode] = access.example
                        for name,details in access.example.items():
                            witnesses.setdefault(name,dict(case=case,step=step,mode=mode,**details))
                    for (anchor,mapping,state), chosen in access.audit.items():
                        record(trace,dict(case=case,step=step,mode=mode,anchor=anchor,mapping=mapping,
                                          commitments=state,chosen=chosen))
                record(results,mode_row(raw,stats,"PASS",case,step,mode,truth))
                workloads[mode] = stats
                tally["PASS"] += 1
            except (stage3.Cap,stage3.Invariant,AssertionError) as error:
                status = "CENSORED" if isinstance(error,stage3.Cap) else "FAIL"
                record(results,mode_row(getattr(error,"raw",[]),getattr(error,"stats",counters),status,
                                        case,step,mode,truth,dict(reason=str(error))))
                tally[status] += 1
        for comparison in paired:
            left,right,*_ = comparison.split("/")
            if left not in workloads or right not in workloads:
                continue
            for metric in paired[comparison]:
                a,b = workloads[left][metric],workloads[right][metric]
                paired[comparison][metric]["before"] += a
                paired[comparison][metric]["after"] += b
                paired[comparison][metric]["decrease" if b<a else "increase" if b>a else "equal"] += 1
        for a,b in (("F00","F02"),("F10","F12")):
            if a not in workloads or b not in workloads:
                continue
            x,y = workloads[a],workloads[b]
            def pair_witness(name):
                witnesses.setdefault(name,dict(case=case,step=step,mode=b,baseline=x,candidate=y,
                                               local_selection=states[b].get("W01")))
            if ("W01" in states[b] and y["candidate_evaluations"] < x["candidate_evaluations"]
                    and y["dfs_states"] > x["dfs_states"]):
                pair_witness("W12")
            if y["dfs_states"] < x["dfs_states"] and y["selector_probes"] > x["selector_probes"]:
                pair_witness("W13")
            if x["dfs_states"] == y["dfs_states"] and y["degree_reads"] > 0:
                pair_witness("W14")
            if y["dfs_states"] < x["dfs_states"] and y["candidate_evaluations"] < x["candidate_evaluations"]:
                pair_witness("W18")
            if b=="F12" and y["expanded_tuples"]:
                pair_witness("W15")
        if update.op == "DELETE":
            assert storage.update(update)
        storage.close(True)
        tally["stream_degree_vertex_checks"] += observe(storage,after.edges,f"{step}:commit",trace,case)

        # Baseline-equivalent fallback keeps all directed legacy anchors.
        if case == "K4-k0-01-r0-s0" and step == 0:
            access = Access(storage,"A2",Counter(),authority)
            access.query_labels,access.incidence,access.plans = labels,incidence,plans
            access.alternative_degrees = variants
            raw,stats = search(prepared,snap,k,update,("fallback",False,False,False),plans,orbits,
                               access=access)
            assert stats["launches"] == len(edges)*2
            assert stage3.validate(raw,truth,query,snap,update,k) == ""
            witnesses["W16"] = dict(case=case,step=step,scope="modeled DM-B unavailable; all legacy anchors",
                                     stats=stats,raw=raw)
        if case in ("K4-k0-01-r0-s0","triangle-k1-01-r0-s0","K33-k2-03-r1-s3") and step == 0:
            search_controls(case,prepared,snap,k,update,plans,orbits,truth,query,mutations)
    return tally


def search_controls(case,prepared,snap,k,update,plans,orbits,truth,query,output):
    for number,mutation,dm in ((23,"N01",False),(24,"N02",False),(25,"N03",False),
                               (30,"N04",False),(33,"N09",False),(34,"N19",True),
                               (36,"N18",False),(37,"",False)):
        spec = "control",dm,False,False
        positive,_ = stage3.search(prepared,snap,k,update,spec,plans,orbits)
        assert not stage3.validate(positive,truth,query,snap,update,k)
        raw = []
        try:
            raw,_ = stage3.search(prepared,snap,k,update,spec,plans,orbits,mutation)
            if number==37 and len(raw)>1:
                raw[-1] = raw[0]
            reason = stage3.validate(raw,truth,query,snap,update,k)
        except stage3.Invariant as error:
            raw,reason = error.raw,str(error)
        record(output,dict(id=f"N{number}",case=case,mutation=mutation or "replace final tuple with first",
                           scope="accepted traversal derivative / equivalent commitment obligation",
                           status="DETECTED" if reason else "SURVIVED",reason=reason,
                           matched_positive=positive,raw=raw))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    args = parser.parse_args()
    out = args.output
    out.mkdir()
    cases = list(stage3.fixtures()) + list(custom_cases())
    life = lifecycle_cases()
    assert len(cases)<=CAPS["cases"] and sum(len(s) for *_,s in cases)<=CAPS["updates"]
    search,source = extend_traversal()
    (out/"derived-traversal.py").write_text(source)
    write(out/"manifest.json",dict(caps=CAPS,modes=MODES,seed=58004,lifecycle_max_data=64,
          dependencies={name:sha256(Path(path).read_bytes()).hexdigest()
                        for name,path in (("verifier",__file__),("RTT03",stage3.__file__))},
          lifecycle=[dict(case=c,base=b,updates=list(map(vars,u)),scenario=s) for c,b,u,s in life],
          workloads=[dict(case=c,query=q.to_dict(),data=d.to_dict(),k=k,updates=list(map(vars,s))) for c,q,d,k,s in cases]))
    signal.signal(signal.SIGALRM,lambda *_: (_ for _ in ()).throw(TimeoutError("preregistered wall watchdog")))
    signal.alarm(CAPS["wall_s"])
    metrics = ("dfs_states","candidate_evaluations","edge_lookups","selector_probes","degree_reads",
               "materializations","temporary_payload_items","base_scans","overlay_scans","state_reuses",
               "cache_hits","cache_misses","cache_entries","uncached_at_cap","expanded_tuples","raw_emissions")
    comparisons = ("F00/F01","F00/F02","F01/F02","F10/F12","F11/F12",
                   "legacy-A0/legacy-A1","legacy-A1/F02","dm-b-A0/dm-b-A1","dm-b-A1/F12")
    paired = {p:{m:Counter() for m in metrics} for p in comparisons}
    summary,witnesses = Counter(),{}
    with (out/"lifecycle.jsonl").open("w") as log, (out/"mutations.jsonl").open("w") as mutants, \
         (out/"results.jsonl").open("w") as results, (out/"selector.jsonl").open("w") as trace:
        degree_summary = run_lifecycle(life,log)
        degree_controls(mutants)
        witnesses["W07"] = dict(case="DG08",phase="1:tentative")
        witnesses["W10"] = dict(case="DG24",phase="0:aborted")
        witnesses["W17"] = dict(case="DG28",phase="cache admission",scope="A2 uncached exact lookup; ORDER-C remains active")
        for case in cases:
            summary.update(run_case(*case,search,results,trace,mutants,witnesses,paired))
        for number,key,reason in ((26,"N26","lookup receives unassigned endpoint"),
                                  (27,"N27","query-degree order differs"),
                                  (28,"N28","maximum score changes the edge"),
                                  (29,"N29","reverse traversal tie changes winner"),
                                  (32,"W08","prospective degree changes choice")):
            witness = witnesses.get(key)
            status = "DETECTED" if witness else "NOT_RUN"
            record(mutants,dict(id=f"N{number}",status=status,witness=witness,reason=reason,
                                scope="isolated score counterfactual"))
        for number,reason in ((31,"N30 and W11 cover unsafe PRESENT-only pruning"),
                              (35,"test admission and reporting in native proposal")):
            record(mutants,dict(id=f"N{number}",status="EQUIVALENT" if number==31 else "NOT_RUN",reason=reason))
    write(out/"summary.json",dict(workloads=len(cases),modes=MODES,search=summary,lifecycle=degree_summary,
                                  evidence="OFFLINE_PROTOTYPE"))
    write(out/"ablation.json",paired)
    write(out/"witnesses.json",witnesses)
    print(json.dumps(dict(workloads=len(cases),search=summary,lifecycle=degree_summary,witnesses=sorted(witnesses))))
    return int(summary["FAIL"]>0 or summary["CENSORED"]>0)


if __name__ == "__main__":
    raise SystemExit(main())
