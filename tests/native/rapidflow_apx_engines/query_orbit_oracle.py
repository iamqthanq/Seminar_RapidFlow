"""Independent brute-force directed-orbit verifier for the isolated RTT-01 target."""
import argparse
import csv
import hashlib
from itertools import combinations, permutations, product
from pathlib import Path
import random
import subprocess


def brute_force(codes, edges):
    n = len(codes)
    pairs = list(combinations(range(n), 2))
    return [
        perm for perm in permutations(range(n))
        if all(codes[u] == codes[perm[u]] for u in range(n))
        and all(edges.get((u, v)) == edges.get(tuple(sorted((perm[u], perm[v])))) for u, v in pairs)
    ]


def connectivity(n, edges):
    # Every nonempty proper cut has exactly one side containing vertex 0.
    return min(
        sum(((subset >> u) ^ (subset >> v)) & 1 for u, v in edges)
        for subset in range(1, (1 << n) - 1, 2)
    )


def original_fixtures():
    cycle = {(0, 1): 0, (1, 2): 0, (2, 3): 0, (0, 3): 0}
    clique = dict.fromkeys(combinations(range(4), 2), 0)
    yield "k2", [0, 0], {(0, 1): 0}, (2, [2])
    yield "triangle", [0] * 3, dict.fromkeys(combinations(range(3), 2), 0), (6, [6])
    yield "c4", [0] * 4, cycle, (8, [8])
    yield "diamond", [0] * 4, {**cycle, (0, 2): 0}, (4, [2, 4, 4])
    yield "k4", [0] * 4, clique, (24, [12])
    yield "k33", [0] * 6, dict.fromkeys(product(range(3), range(3, 6)), 0), (72, [18])
    yield "mixed_v", [0, 1, 0, 1], cycle, None
    yield "mixed_e", [0] * 4, {**cycle, (0, 1): 1}, None
    yield "both_namespaces", [0, 0, 1, 2], {**clique, (0, 1): 1, (1, 3): 2}, None
    yield "asymmetric", [0, 0, 0, 0], {(0, 1): 0, (1, 2): 1, (2, 3): 2, (0, 3): 3}, (1, [1] * 8)
    for seed, density in ((271, 0.20), (314, 0.75)):
        rng = random.Random(seed)
        for n in range(2, 7):
            for distribution in ("uniform", "binary", "varied"):
                edges = dict.fromkeys(((i - 1, i) for i in range(1, n)), 0)
                for pair in combinations(range(n), 2):
                    if rng.random() < density:
                        edges[pair] = 0 if distribution == "uniform" else rng.randrange(2)
                labels = [0 if distribution == "uniform" else rng.randrange(2 if distribution == "binary" else 4)
                          for _ in range(n)]
                yield f"seed{seed}_{n}_{distribution}", labels, edges, None


def fixtures():
    # Preserve the original effective label assignment. The old transport sent
    # integers but the C++ driver decoded token 1 as the string "0".
    def prior_label(code):
        return "0" if code == 1 else 0 if code == 0 else code - 1

    for case, labels, edges, known in original_fixtures():
        yield case, list(map(prior_label, labels)), {edge: prior_label(color) for edge, color in edges.items()}, known, "original"

    k4 = dict.fromkeys(combinations(range(4), 2), 0)
    c4 = {(0, 1): 0, (1, 2): "0", (2, 3): "O", (0, 3): "０"}
    additions = [
        ("typed_zero_and_lookalikes", [0, "0", "O", "０"], c4),
        ("typed_unicode_normalization", ["é", "é", "mạch 🧪", 0],
         {**k4, (0, 1): "é", (0, 2): "é", (1, 3): "mạch 🧪"}),
        ("typed_string_symmetry", ["東京", "東京", "京都", "京都"],
         {(0, 1): "東京", (1, 2): "京都", (2, 3): "東京", (0, 3): "京都"}),
        ("typed_zero_vs_nonedge", [0, 0, "0", "0"],
         {(0, 1): 0, (1, 2): "0", (2, 3): "0"}),
        ("typed_spaces_empty_negative", ["", "a b", "a b", -9],
         {**k4, (0, 1): "", (1, 2): "a b", (2, 3): -9}),
    ]
    for case, labels, edges in additions:
        known = (2, [2, 2, 2, 2]) if case == "typed_string_symmetry" else None
        yield case, labels, edges, known, "extended"


def encode_label(value):
    return "i" + str(value) if type(value) is int else "s" + value.encode("utf-8").hex()


def decode_label(token):
    if token.startswith("i"):
        return int(token[1:])
    assert token.startswith("s"), token
    return bytes.fromhex(token[1:]).decode("utf-8")


def unique_codes(values):
    return {value: i for i, value in enumerate(dict.fromkeys(values))}


def verify(binary, folder, case, labels, edges, k, autos, expected_lambda, variant, cohort):
    n = len(labels)
    external = [-101, -7, 0, 42, 901, 10000000000][:n]
    index_of = {value: index for index, value in enumerate(external)}
    vertices = list(range(n))
    entries = list(edges.items())
    if variant == "shuffled":
        rng = random.Random(890)
        rng.shuffle(vertices)
        if vertices == list(range(n)):
            vertices.reverse()
        rng.shuffle(entries)
        entries = [((v, u), color) for (u, v), color in entries]
    v_codes = unique_codes(labels[u] for u in vertices)
    e_codes = unique_codes(color for _, color in entries)
    prompt = f"{n} {len(edges)} {k}\n"
    prompt += "".join(f"{external[u]} {encode_label(labels[u])}\n" for u in vertices)
    prompt += "".join(f"{external[u]} {external[v]} {encode_label(color)}\n" for (u, v), color in entries)
    prefix = folder / f"{case}_k{k}_{variant}"
    prompt_path = prefix.with_suffix(".input")
    prompt_path.write_text(prompt)
    run = subprocess.run([str(binary), "--dump"], input=prompt, text=True, capture_output=True, timeout=10)
    prefix.with_suffix(".stdout").write_text(run.stdout)
    prefix.with_suffix(".stderr").write_text(run.stderr)
    assert run.returncode == 0, (case, variant, run.stderr)
    header_line, *lines = run.stdout.splitlines()
    header = list(map(int, header_line.split()))
    records = []
    for line in lines:
        fields = line.split()
        records.append([*map(int, fields[:3]), *map(decode_label, fields[3:6]), *map(int, fields[6:])])
    anchors = sorted((u, v) for u, v in permutations(range(n), 2) if tuple(sorted((u, v))) in edges)
    assert header == [len(autos), expected_lambda, len(anchors)], (case, header)
    assert len(records) == len(anchors)
    index = {anchor: i for i, anchor in enumerate(anchors)}
    edge_index = {edge: i for i, edge in enumerate(sorted(edges))}
    expected_orbits = [{index[p[u], p[v]] for p in autos} for u, v in anchors]
    reps = [min(orbit) for orbit in expected_orbits]
    assert len({i for orbit in expected_orbits for i in orbit}) == len(anchors)
    assert set().union(*map(set, expected_orbits)) == set(range(len(anchors)))
    expected_by_orbit = sorted(range(len(anchors)), key=lambda i: (reps[i], i))
    expected_codes = []
    witnesses = []
    for i, ((u, v), record) in enumerate(zip(anchors, records, strict=True)):
        assert len(record) == 12 + 2 * n
        edge = tuple(sorted((u, v)))
        named = [labels[u], edges[edge], labels[v]]
        assert record[:7] == [edge_index[edge], external[u], external[v], *named, reps[i]], (case, record)
        codes = [v_codes[named[0]], e_codes[named[1]], v_codes[named[2]]]
        assert record[9:12] == codes
        expected_codes.append(codes)
        p = tuple(index_of[v] for v in record[12:12+n])
        inv = tuple(index_of[v] for v in record[12+n:])
        rep = anchors[reps[i]]
        satisfiers = [a for a in autos if (a[rep[0]], a[rep[1]]) == (u, v)]
        assert p == (tuple(range(n)) if reps[i] == i else min(satisfiers)), (case, i, p)
        assert inv == tuple(p.index(v) for v in range(n))
        witnesses.append((p, inv))
    assert [r[7] for r in records] == expected_by_orbit
    assert [r[8] for r in records] == sorted(range(len(anchors)), key=lambda i: (expected_codes[i], i))
    actual_orbits = [{i for i, r in enumerate(records) if r[6] == rep} for rep in range(len(anchors))]
    assert all(actual_orbits[reps[i]] == expected_orbits[i] for i in range(len(anchors)))
    row = dict(case=case, cohort=cohort, threshold=k, connectivity=expected_lambda, variant=variant, automorphisms=len(autos),
               anchors=len(anchors), orbits=len(set(reps)), noninvolutory=sum(p != inv for p, inv in witnesses),
               input_sha256=hashlib.sha256(prompt_path.read_bytes()).hexdigest(), exit_code=run.returncode,
               status="PASS")
    return row, (anchors, reps, witnesses, [r[7] for r in records])


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    folder = args.output / "permutations"
    folder.mkdir(parents=True)
    rows = []
    noninvolutory = 0
    for case, labels, edges, known, cohort in fixtures():
        autos = brute_force(labels, edges)
        if case == "typed_string_symmetry":
            assert autos == [(0, 1, 2, 3), (1, 0, 3, 2)], (case, autos)
        expected_lambda = connectivity(len(labels), edges)
        if known is not None:
            parts = {frozenset((p[u], p[v]) for p in autos) for u, v in permutations(range(len(labels)), 2)
                     if tuple(sorted((u, v))) in edges}
            assert (len(autos), sorted(map(len, parts))) == known, case
        reference = None
        for k in range(expected_lambda):
            for variant in ("original", "shuffled", "repeat"):
                row, result = verify(args.binary.resolve(), folder, case, labels, edges, k, autos,
                                     expected_lambda, variant, cohort)
                if reference is None:
                    reference = result
                assert reference == result, (case, k, variant)
                if variant == "repeat":
                    name = folder / f"{case}_k{k}"
                    assert Path(f"{name}_repeat.stdout").read_bytes() == Path(f"{name}_original.stdout").read_bytes()
                noninvolutory += row["noninvolutory"]
                rows.append(row)
    assert noninvolutory
    with (args.output / "oracle.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} independent oracle runs over {len(set(row['case'] for row in rows))} queries")


if __name__ == "__main__":
    main()
