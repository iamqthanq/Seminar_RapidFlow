#!/usr/bin/env python3
"""Derive RF63 per-workload and aggregate tables without pooling raw timings."""
import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
from statistics import median

from e2_consolidation import ARMS, load_plan, verify_campaign
from verify_native_graph_input import save

COUNTERS = ("anchors_started", "dfs_states", "candidate_evaluations", "candidate_extensions",
            "edge_lookups", "missing_branches", "raw_emissions")
TIMERS = ("graph_init_ns", "query_prep_ns", "engine_and_nlf_init_ns",
          "initialization_wall_ns", "streaming_loop_wall_ns", "reporting_wall_ns")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("plan", "campaign", "observer", "output"):
        parser.add_argument(key, type=Path)
    args = parser.parse_args()
    p = load_plan(args.plan)
    table, _ = verify_campaign(p, args.campaign, scope="full")
    args.output.mkdir()
    cases = {r["case"]: r for r in p["cases"]}
    rows = table.values()
    common = defaultdict(list)
    profiles = {}
    for row in rows:
        cohort = cases[row["case"]]["cohort"]
        if row["status"] != "PASS":
            continue
        if row["track"] == "common":
            common[cohort, row["case"], row["arm"]].append(row)
        if row["track"] == "profile-if3":
            profiles[row["case"], row["arm"]] = row
    data = []
    required = {(cohort, name, arm) for (cohort, name, arm), group in common.items() if len(group) == 3}
    matched = {(cohort, case) for cohort, case, _ in required
               if all((cohort, case, arm) in required for arm in ARMS)}
    for cohort, case in sorted(matched):
        for arm in ARMS:
            group = common[cohort, case, arm]
            first = group[0]
            assert all(row["counters"] == first["counters"] and row["events"] == first["events"] for row in group)
            profile = profiles.get((case, arm), {})
            cumulative = profile.get("profiling", {}).get("cumulative", {})
            search = cumulative.get("search_ns", 0)
            neighbor = cumulative.get("neighbor_retrieval_ns", 0)
            stream_profile = profile.get("macro_timing", {}).get("streaming_loop_wall_ns", 0)
            wall_profile = profile.get("wall_ns", 0)
            ds = dict(cohort=cohort, case=case, arm=arm, updates=cases[case]["updates"],
                      representation="hist/native" if cohort == "W-B" else "synthetic/native",
                      events=first["events"], output_bytes=median(Path(r["report"]).stat().st_size for r in group),
                      tuple_coordinates=first["events"] * cases[case]["query_vertices"], wall_ns=median(r["wall_ns"] for r in group),
                      rss_kib=median(r["rss_kib"] for r in group),
                      **{key: first["counters"][key] for key in COUNTERS},
                      **{key: median(r["macro_timing"][key] for r in group) for key in TIMERS},
                      neighbor_search_fraction=neighbor / search if search else None,
                      neighbor_stream_fraction=neighbor / stream_profile if stream_profile else None,
                      neighbor_wall_fraction=neighbor / wall_profile if wall_profile else None,
                      neighbor_search_ideal_upper_bound=search / (search-neighbor) if search > neighbor else None,
                      profile_stream_vs_off=stream_profile / median(r["macro_timing"]["streaming_loop_wall_ns"]
                                                                    for r in group) if stream_profile else None)
            for field in ("dm_b", "frontier_order", "candidate_validation"):
                ds[field] = profile.get(field) or first.get(field)
            ds["profile_cumulative"] = cumulative
            data.append(ds)
    aggregate = {}
    for cohort in ("W-B", "W-C", "all"):
        aggregate[cohort] = {}
        for arm in ARMS:
            population = [r for r in data if r["arm"] == arm and (cohort == "all" or r["cohort"] == cohort)]
            if not population:
                continue
            aggregate[cohort][arm] = dict(workloads=len(population),
                sums={k: sum(r[k] for r in population) for k in (*COUNTERS, "events", "updates")},
                per_workload_medians={k: median(r[k] for r in population) for k in (*TIMERS, "wall_ns", "rss_kib")},
                profile_medians={k: median(values) for k in (
                    "neighbor_search_fraction", "neighbor_stream_fraction", "neighbor_wall_fraction",
                    "neighbor_search_ideal_upper_bound", "profile_stream_vs_off")
                    if (values := [r[k] for r in population if r[k] is not None])})
    interactions = []
    for cohort, case in sorted(matched):
        d = {r["arm"]: r for r in data if r["case"] == case}
        x = dict(case=case, cohort=cohort, events=d["C1"]["events"])
        for a, b in (("B1", "C1"), ("C1", "C2"), ("C1", "C3"), ("C1", "C4"),
                     ("C2", "C5"), ("C3", "C6")):
            x[a + "→" + b] = {k: d[b][k] - d[a][k] for k in COUNTERS}
        for arm in ("C4", "C5", "C6"):
            f = d[arm]["candidate_validation"]
            if f:
                x[f"{arm}_rejection_fraction"] = f["incident_rejections"] / d[arm]["candidate_extensions"] if d[arm]["candidate_extensions"] else 0
                x[f"{arm}_rejected_staged_records"] = f["rejected_staged_records"]
        interactions.append(x)
    obs = list(map(json.loads, (args.observer / "observations.jsonl").read_text().splitlines()))
    s2 = json.loads((args.observer / "historical-s2.json").read_text())
    profile_keys = [r["case"] for r in data if r["arm"] == "C1"]
    totals = dict(aggregate=aggregate, matched_cases=len(matched), statuses=dict(Counter(r["status"] for r in rows)),
                  by_track={track: dict(Counter(r["status"] for r in rows if r["track"] == track))
                            for track in ("check", "common", "profile-if3")},
                  oracle_scope=dict(Counter(cases[x]["oracle"] for x in profile_keys)),
                  updates=sum(cases[x]["updates"] for x in profile_keys),
                  observer_statuses=dict(Counter(r["status"] for r in obs)),
                  s2_historical={arm: dict(sum_observations([r for r in s2 if r["arm"] == arm]))
                                 for arm in ("F10", "F11", "F12")},
                  observer_by_arm={arm: dict(sum_observations([r["observed"] for r in obs
                                  if r["arm"] == arm and r["status"] == "PASS"]))
                                   for arm in ("C4", "C5", "C6")})
    save(args.output / "summary.json", totals)
    save(args.output / "workloads.json", data)
    save(args.output / "interactions.json", interactions)


def sum_observations(values):
    c = Counter()
    for row in values:
        c.update({k: v for k, v in row.items() if type(v) is int and not k.startswith("max_")})
    return c


if __name__ == "__main__":
    main()
