"""Deterministic RF67 workload inputs and independently calculated descriptors."""
from collections import Counter
from itertools import combinations, permutations
from pathlib import Path
import random
from statistics import mean, median

from dstar_oracle import DStarGraph, compute_edge_connectivity
from verify_native_graph_input import as_graph, load, save, sha

HISTORICAL = ("hub-single", "hub-scale", "hub-rare-typed", "k33-adverse", "c5-adverse", "k4-output-heavy")
CONFIRM = ("hub-single", "hub-scale", "hub-rare-typed", "k33-adverse",
           "synth-development-02", "synth-development-08", "newsp-development-0", "newsp-development-2")
PROFILE = ("hub-single", "hub-rare-typed", "k4-output-heavy", "c5-adverse",
           "synth-development-03", "synth-development-05", "synth-development-07")
TOPOLOGIES = (
    (3, [(0, 1), (0, 2), (1, 2)]),
    (4, [(0, 1), (0, 2), (0, 3), (1, 2), (2, 3)]),
    (5, [(0, 1), (1, 2), (2, 3), (3, 4), (0, 4)]),
    (6, [(a, b) for a in range(3) for b in range(3, 6)]),
    (4, list(combinations(range(4), 2))),
    (8, [(a, (a+1) % 8) for a in range(8)]),
    (10, [(a, (a+1) % 10) for a in range(10)]),
)


def synthetic(split, i):
    seed = 67000 + i + (100 if split == "holdout" else 0)
    rng = random.Random(seed)
    qn, raw_edges = TOPOLOGIES[(i + (2 if split == "holdout" else 0)) % len(TOPOLOGIES)]
    edges = sorted(tuple(sorted(p)) for p in raw_edges)
    n = (1024, 4096, 10000, 2000, 8192, 100000, 12000)[i % 7]
    count = (100, 240, 1000, 300, 500, 100, 10000)[i % 7]
    typed = i % 4 in (1, 3)
    qlabels = [f"rare-{j}" for j in range(qn)] if typed else [0] * qn
    label = "target" if typed else 0
    k = (i // 2) % (3 if qn == 6 or (qn == 4 and len(edges) == 6) else 2)
    name = f"synth-{split}-{i:02d}"
    query = as_graph(enumerate(qlabels), [(a,b,label) for a,b in edges])
    dense = min(qn+2, 7) if i % 7 == 4 else 0
    relations = {p:label for p in (combinations(range(dense),2) if dense else edges)}
    anchor = edges[0]
    relations.pop(anchor)
    # Component-local background with a randomized order and typed decoys.
    bg = list(range(max(qn,dense),n))
    rng.shuffle(bg)
    for a,b in zip(bg,bg[1:]):
        relations[tuple(sorted((a,b)))] = "background" if typed else 0
    for vertex in bg[:min(len(bg), (i % 7) * 50)]:
        relations[0,vertex] = "background" if typed and vertex % 3 else label
    prefix = []
    if i % 7 == 3:
        for a,b in list(relations):
            if a == 0 and b >= qn and len(prefix) < 20:
                prefix.append(dict(op="-",u=b,v=a,label=relations[a,b]))
    prefix += [dict(op="+" if j % 2 == 0 else "-", u=anchor[j % 2], v=anchor[1-j % 2], label=label)
               for j in range(count-len(prefix))]
    labels = [*qlabels, *(["ordinary" if typed else 0] * (n-qn))]
    if i == 7 and typed:
        labels[qn-1] = "ordinary"
    regime = "output-heavy" if dense else "no-match" if i == 7 else "bounded"
    return dict(case_id=name,k=k,query=query,updates=prefix,
                initial_graph=as_graph(enumerate(labels),[(a,b,l) for (a,b),l in sorted(relations.items())])), seed, regime


def graph_lines(path):
    with path.open() as f:
        for line in f:
            if not line.strip():
                continue
            tag, *args = line.split()
            yield tag, tuple(map(int,args))


def real_samples(root):
    graph = root / "data_graph/Ndata.graph"
    stream = root / "data_graph/Ninsertion.graph"
    parents = {graph: "bfedd2cab6d2c460141da945e77b0be39ae24c74d9a28b9394a38ee35b652fc6",
               stream: "e45f2d908eaed5098653d4635076bef0152438014ad6e3aa03df522cef85ab05"}
    for path, digest in parents.items():
        if sha(path) != digest:
            raise ValueError(f"NewSP pin mismatch {path}")
    # Nonoverlapping vertex domains. Take the first 400 original insertions per
    # partition and expand the incident neighborhoods in file order to 10K IDs.
    partition = lambda v: (v ^ (v >> 7) ^ (v >> 13)) & 1
    update = [[], []]
    present = [set(), set()]
    for tag, (a,b,l) in graph_lines(stream):
        p = partition(a)
        edge = tuple(sorted((a,b)))
        if tag == "e" and a != b and p == partition(b) and len(update[p]) < 400 and edge not in present[p]:
            update[p].append(dict(op="+",u=a,v=b,label=l))
            present[p].add(edge)
    endpoints = [{v for u in up for v in (u["u"],u["v"])} for up in update]
    ids = [x.copy() for x in endpoints]
    for tag,args in graph_lines(graph):
        if tag != "e":
            continue
        a,b,_ = args
        p = partition(a)
        if p == partition(b) and (a in endpoints[p] or b in endpoints[p]) and len(ids[p]) <= 9998:
            ids[p].update((a,b))
    vertices, relations = [[],[]], [[],[]]
    for tag,args in graph_lines(graph):
        p = partition(args[0])
        if tag == "v" and args[0] in ids[p]:
            vertices[p].append(args)
        if tag == "e" and args[0] in ids[p] and args[1] in ids[p]:
            relations[p].append(args)
    for p, split in enumerate(("development","holdout")):
        relation_ids = {tuple(sorted((a,b))) for a,b,_ in relations[p]}
        if len(update[p]) < 400 or not relation_ids.isdisjoint(present[p]):
            raise ValueError("NewSP update partition not legal")
        for i in range(4):
            qp = root / f'Nquery/Nquery{150 if p == 0 else 180}_{6 if i < 2 else 8}/Q_{i+1}'
            qv, qe = [], []
            for tag,args in graph_lines(qp):
                (qv if tag == "v" else qe).append(args)
            name=f"newsp-{split}-{i}"
            query=as_graph(qv,qe)
            q = DStarGraph.from_dict(query)
            k = min(i % 2, compute_edge_connectivity(q, max_query_vertices=10)-1)
            yield split, dict(case_id=name,k=k,query=query,
                initial_graph=as_graph(vertices[p],relations[p]), updates=update[p][:100*(i+1)]), {
                    "origin":"NewSP public release induced sample", "partition":p,
                    "source_files":{str(path):digest for path,digest in parents.items()} |
                                   {str(qp):sha(qp)}, "expected_output":"uncharacterized"}


def describe(work):
    g,q=work["initial_graph"],work["query"]
    degrees=Counter(v for e in g["edges"] for v in (e["u"],e["v"]))
    ds=sorted(degrees[v["id"]] for v in g["vertices"])
    n,m=len(ds),len(g["edges"])
    qg=DStarGraph.from_dict(q)
    qn=len(qg.vertices)
    edge_key=lambda a,b:tuple(sorted((a,b)))
    labels=list(qg.vertices.values())
    ids=list(qg.vertices)
    rel={edge_key(ids.index(a),ids.index(b)):(type(l),l) for (a,b),l in qg.edges.items()}
    label_groups={}
    for i,l in enumerate(labels):
        label_groups.setdefault((type(l),l),[]).append(i)
    from itertools import product
    from math import prod, factorial
    expected=prod(factorial(len(group)) for group in label_groups.values())
    aut=[]
    if expected<=50000:
        for components in product(*(permutations(group) for group in label_groups.values())):
            mapping=dict(zip([v for group in label_groups.values() for v in group],
                             [v for group in components for v in group],strict=True))
            if all(rel.get(edge_key(mapping[a],mapping[b]))==l for (a,b),l in rel.items()):
                aut.append(mapping)
    remaining={(a,b) for a,b in rel}|{(b,a) for a,b in rel}
    orbits=[]
    while remaining and aut:
        a,b=min(remaining)
        images={(p[a],p[b]) for p in aut}
        orbits.append(len(images))
        remaining-=images
    count=lambda records: len({(type(r["label"]),r["label"]) for r in records})
    avg=mean(ds)
    return dict(graph_vertices=n,graph_edges=m,graph_density=2*m/(n*(n-1)),average_degree=avg,
        median_degree=median(ds),p95_degree=ds[int(.95*(n-1))],p99_degree=ds[int(.99*(n-1))],
        max_degree=ds[-1],degree_skew_metric=ds[-1]/avg if avg else None,
        vertex_label_count=count(g["vertices"]),edge_label_count=count(g["edges"]),query_vertices=qn,
        query_edges=len(rel),query_density=2*len(rel)/(qn*(qn-1)),query_lambda=compute_edge_connectivity(qg, max_query_vertices=10),
        k=work["k"],query_automorphism_count=len(aut) if aut else None,directed_anchor_count=2*len(rel),
        orbit_count=len(orbits) if aut else None,orbit_size_distribution=orbits if aut else None,
        insert_count=sum(x["op"] in ("+", "INSERT", "INS") for x in work["updates"]),
        delete_count=sum(x["op"] in ("-", "DELETE", "DEL") for x in work["updates"]),update_count=len(work["updates"]),
        stream_locality=len({edge_key(x["u"],x["v"]) for x in work["updates"]}))


def inventory(directory,historical,newsp):
    directory.mkdir()
    items=[]
    def add(work,split,meta,case=None,original=None):
        name=case or work["case_id"]
        path=directory/f"{name}.json"
        summary=describe(work)
        if not 0<=work["k"]<summary["query_lambda"]:
            raise ValueError(f"invalid domain: {name} {summary}")
        if original is None:
            save(path,work)
        else:
            path.write_bytes(original.read_bytes())
        items.append(dict(case=name,path=str(path),sha256=sha(path),split=split,**summary,**meta))
    for row in load(historical)["cases"]:
        if row["case"] not in HISTORICAL:
            continue
        path=Path(row["path"])
        if sha(path)!=row["sha256"]:
            raise ValueError("RF63 workload identity")
        add(load(path),"development",dict(origin="RF63",source=str(path),parent_sha256=row["sha256"]),row["case"],path)
    for split,count in (("development",14),("holdout",12)):
        for i in range(count):
            work,seed,regime=synthetic(split,i)
            add(work,split,dict(origin="synthetic",seed=seed,expected_output=regime))
    for split,work,meta in real_samples(newsp):
        add(work,split,meta)
    return items
