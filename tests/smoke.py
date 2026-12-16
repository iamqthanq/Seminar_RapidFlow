"""Verify the distributed example's exact events and IF-3 digest."""
import itertools
import json
from pathlib import Path
import subprocess
import sys
import tempfile


def main():
    binary, fixture = map(Path, sys.argv[1:])
    expected = set(itertools.permutations((101, 205, 311)))
    with tempfile.TemporaryDirectory(prefix="rapidflow-apx-smoke-") as directory:
        report = Path(directory) / "report.json"
        subprocess.run(
            [str(binary), "--workload", str(fixture), "--if3-digest", "--output", str(report)],
            check=True, timeout=15,
        )
        result = json.loads(report.read_text(encoding="utf-8"))

    assert result["status"] == "SUCCESS", result["status"]
    assert result["query_canonical_order"] == [4, 8, 12]
    assert result["dm_b"]["effective_mode"] == "dm-b"
    first, second = result["steps"]
    assert first["step_index"] == 0 and second["step_index"] == 1
    assert first["commit_status"] == second["commit_status"] == "COMMITTED"
    assert first["op"] == "+" and second["op"] == "-"
    assert first["exited_tuples"] == [] and second["entered_tuples"] == []
    for tuples in (first["entered_tuples"], second["exited_tuples"]):
        assert len(tuples) == len(expected) and set(map(tuple, tuples)) == expected

    assert first["if3"] == {
        "n_entered": 6, "n_exited": 0,
        "digest": {"count": 6, "sum_h1": "9b01107608efde4f", "xor_h2": "a7b3026f004b7e40"},
    }
    assert second["if3"] == {
        "n_entered": 0, "n_exited": 6,
        "digest": {"count": 6, "sum_h1": "001f3f58c8b58b14", "xor_h2": "30634075370f5fe0"},
    }


if __name__ == "__main__":
    main()
