"""Check fixed vectors and determinism against a freshly run C++ probe."""
import json
from pathlib import Path
import random
import subprocess
import sys

from reference import H1, H2, encode, siphash24, summarize

vectors = json.loads(Path(__file__).with_name("known_answers.json").read_text())
rng = random.Random(54)
for vector in vectors:
    events = vector["events"]
    ref = vector["result"]
    assert summarize(events) == ref
    expected_hashes = []
    for (kind, ids), hash_record in zip(events, vector["hashes"], strict=True):
        encoded = encode(kind, ids)
        assert encoded.hex() == hash_record["encoded_hex"]
        assert f"{siphash24(H1, encoded):016x}" == hash_record["h1"]
        assert f"{siphash24(H2, encoded):016x}" == hash_record["h2"]
        expected_hashes.append(f"{hash_record['h1']} {hash_record['h2']}")
    d = ref["digest"]
    expected_total = f"{ref['n_entered']} {ref['n_exited']} {d['count']} {d['sum_h1']} {d['xor_h2']}"
    for i in range(6):
        indices = list(range(len(events)))
        if i == 1:
            indices.reverse()
        elif i > 1:
            rng.shuffle(indices)
        fixture = f"{vector['arity']} {len(events)}\n" + "".join(
            " ".join(map(str, [events[index][0], *events[index][1]])) + "\n" for index in indices)
        result = subprocess.run([sys.argv[1], "--dump"], input=fixture, capture_output=True, text=True, timeout=10)
        assert result.returncode == 0, (result.stdout, result.stderr)
        assert result.stdout.splitlines() == [*(expected_hashes[index] for index in indices), expected_total], (
            vector["name"], i, result.stdout)
    print(vector["name"], "PASS 6 independent executions")

vector = next(record for record in vectors if record["name"] == "swap")
events = vector["events"]
workers = []
for worker, shard in zip(("a", "b", "empty"), (events[::2], events[1::2], []), strict=True):
    fixture = f"2 {len(shard)}\n" + "".join(f"{kind} {ids[0]} {ids[1]}\n" for kind, ids in shard)
    proc = subprocess.run([sys.argv[1], "--dump"], input=fixture, capture_output=True, text=True, check=True, timeout=10)
    workers.append(f"{worker} {proc.stdout.splitlines()[-1]}")
expected = subprocess.run([sys.argv[1], "--dump"], input="2 4\n" + "".join(
    f"{kind} {ids[0]} {ids[1]}\n" for kind, ids in events), capture_output=True, text=True, check=True, timeout=10)
actual = subprocess.run([sys.argv[1], "--merge"], input="\n".join(reversed(workers)) + "\n",
                        capture_output=True, text=True, check=True, timeout=10)
assert actual.stdout.strip() == expected.stdout.splitlines()[-1]
print("multiprocess transport PASS 3 worker processes, 1 merge, 1 single-process comparison")
