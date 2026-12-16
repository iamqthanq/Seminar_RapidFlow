#!/usr/bin/env python3
"""Recompute historical RF58 structural counters from sealed per-run reports."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

MODES = ("F00", "F01", "F02", "F10", "F11", "F12")
FIELDS = ("anchors_started", "dfs_states", "candidate_evaluations", "candidate_extensions",
          "edge_lookups", "commitment_rejections")


def historical(root):
    source = root / "tests/full-retry"
    totals = {m: Counter() for m in MODES}
    order_c = {m: Counter() for m in ("F02", "F12")}
    inventory = Counter()
    cases = {}
    for group, work in json.loads((source/"manifest.json").read_text()):
        case = work["case_id"]
        cases[case] = group, work
    for line in (source/"results.jsonl").open():
        row = json.loads(line)
        group, work = cases[row["case"]]
        inventory[row["status"]] += 1
        if row["status"] == "EXPECTED_REJECTION":
            continue
        assert row["status"] == "PASS"
        inventory["zero_k" if work["k"] == 0 else "positive_k"] += 1
        for mode in MODES:
            report = json.loads((source/group/row["case"]/f"json-candidate-{mode}.json").read_text())
            assert report["status"] == "SUCCESS"
            counts = report["counters"]
            out = totals[mode]
            for name in FIELDS:
                out[name] += counts[name]
            for step in report["steps"]:
                assert step["status"] == "SUCCESS"
                n = len(step["entered_tuples"]) + len(step["exited_tuples"])
                out["events"] += n
                if mode == "F00":
                    inventory["updates"] += 1
                    inventory["event_updates"] += n > 0
            if work["k"] == 0:
                c, s, a = (counts[k] for k in ("candidate_extensions", "dfs_states", "anchors_started"))
                assert 0 <= c - (s-a) <= c
                out["zero_k_extensions"] += c
                out["zero_k_rejected_before_descent"] += c - (s-a)
            if mode in order_c:
                for key, value in report["frontier_order"].items():
                    if type(value) is int and key not in ("step_work_limit","scratch_bytes","initialization_touches"):
                        order_c[mode][key] += value
    return dict(inventory=inventory, modes=totals, order_c=order_c)


def profiles(root):
    pairs = {}
    for mode in MODES:
        ratio = []
        for p in sorted((root/"diagnostics/retry").glob(f"*/profile-{mode}.json")):
            r = json.loads(p.read_text())
            steps = [s["profiling"] for s in r["steps"] if "profiling" in s]
            # Native correctness reports put per-step profiling in a separate array.
            if not steps:
                steps = r.get("steps_profiling", r.get("profiling", {}).get("steps", []))
            if not steps:
                continue
            step = sum(s["step_total_ns"] for s in steps)
            search = sum(s["search_ns"] for s in steps)
            neighbor = sum(s["neighbor_retrieval_ns"] for s in steps)
            stream = r["macro_timing"]["streaming_loop_wall_ns"]
            ratio.append(dict(case=p.parent.name, neighbor_search=neighbor/search if search else 0,
                              search_step=search/step, step_stream=step/stream))
        pairs[mode] = dict(samples=ratio, medians={k:median(x[k] for x in ratio)
                         for k in ("neighbor_search","search_step","step_stream")} if ratio else {})
    return pairs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("rf58",type=Path)
    parser.add_argument("output",type=Path)
    args = parser.parse_args()
    result = historical(args.rf58)
    result["profiles"] = profiles(args.rf58)
    result["source_manifest_sha256"] = sha256((args.rf58/"SHA256SUMS").read_bytes()).hexdigest()
    with args.output.open("x") as f:
        json.dump(result,f,indent=2)
        f.write("\n")


if __name__ == "__main__":
    main()
