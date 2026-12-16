#!/usr/bin/env python3
"""Join RF60 op-count pairs to the qualified baseline observer without timing claims."""
import argparse
from collections import Counter
import json
from pathlib import Path

from verify_native_graph_input import normalize_timing, save


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("stage_a", "stage_b", "output"):
        p.add_argument(key, type=Path)
    a = p.parse_args()
    baseline = a.stage_a / "native/runs"
    traces = a.stage_b
    counts = {}
    evidence = []
    for line in (baseline/"ledger.jsonl").read_text().splitlines():
        row = json.loads(line)
        assert row["status"] == "PASS"
        before, after = baseline/row["case"], traces/row["case"]
        mode = row["mode"]
        report = json.loads((after/f"{mode}-baseline.json").read_text())
        sealed = json.loads((before/f"{mode}-normal.json").read_text())
        assert normalize_timing(report) == normalize_timing(sealed)
        active = json.loads((after/f"{mode}-release.json").read_text())
        work = active["candidate_validation"]
        counters = active["counters"]
        b = row["stats"]
        extensions, accepted, rejected = (b[k] for k in ("extensions", "present_descents", "incident_rejections"))
        assert (work["present_descents"], work["incident_rejections"], work["incident_lookups"]) == (
            accepted, rejected, b["incident_lookups"])
        assert work["reserved_units"] == work["consumed_reservation"]
        fcm_commitments = work["undone_units"] - accepted * 2
        legacy_commits = b["appends"]
        common = dict(anchor_launches=counters["anchors_started"], dfs=b["dfs"],
                      evaluations=b["evaluations"], extensions=extensions,
                      descents=accepted, missing_descents=b["missing_descents"],
                      incident_rejections=rejected, incident_lookups=b["incident_lookups"],
                      leaf_lookups=b["leaf_lookups"], raw_emissions=counters["raw_emissions"])
        legacy = dict(mapping_writes=extensions*2, used_writes=extensions*2, frontier_writes=extensions,
                      incident_status_writes=legacy_commits-extensions, status_undos=legacy_commits,
                      deficit_increment=b["missing_increment"], deficit_restore=b["missing_restore"],
                      trail_records=legacy_commits, capacity_growth=b["capacity_growths"],
                      rejected_status_records=b["rejected_undo_records"],
                      rejected_growths=b["rejected_growths"],
                      accepted_growths=b["accepted_growths"])
        fused = dict(mapping_writes=accepted*2, used_writes=accepted*2, frontier_writes=accepted,
                     incident_status_writes=fcm_commitments-accepted, status_undos=fcm_commitments,
                     child_deficit_initialization=accepted, staged=work["staged_records"],
                     rejected_staged=work["rejected_staged_records"], reserved=work["reserved_units"],
                     consumed=work["consumed_reservation"], fcm_units=work["work_units"])
        evidence.append(dict(case=row["case"], mode=mode, equal_search=common,
                             legacy=legacy, fused=fused))
        aggregate = counts.setdefault(mode, {tag: Counter() for tag in ("common", "legacy", "fused")})
        for key, values in (("common", common), ("legacy", legacy), ("fused", fused)):
            aggregate[key].update(values)
    save(a.output, dict(pairs=evidence, totals=counts, allocator_calls="NOT_COLLECTED"))


if __name__ == "__main__":
    main()
