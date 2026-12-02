#!/usr/bin/env python3
"""RF54 exact M0 and frozen baseline comparisons. Uses small correctness workloads."""
from argparse import ArgumentParser
from collections import Counter
import csv
import json
from pathlib import Path
import sys

from verify_dm_b import ROOT, TOPOLOGIES, check_raw_uniqueness, execute, extra_fixtures, fixture, review_fixtures
from verify_native_graph_input import historical_cases, m0_steps, normalize_timing, save, sha, verify_m0

sys.path.insert(0, str(ROOT / "shared/if3/tests"))
from reference import summarize


def check_steps(report, truth, name):
    if report["if3_digest_version"] != "if3-siphash24-le-v1":
        raise ValueError("Unexpected digest version")
    check_raw_uniqueness(report)
    verify_m0(report, truth, name, report["engine"])
    for step, (_, delta, _, _) in zip(report["steps"], truth[2], strict=True):
        expected = summarize([(1, t) for t in delta.entered] + [(2, t) for t in delta.exited])
        if step["if3"] != expected:
            raise ValueError(f"Reference digest mismatch for {name}, step {step['step_index']}")


def no_digest(report):
    report.pop("if3_digest_version", None)
    for step in report["steps"]:
        step.pop("if3", None)
    return normalize_timing(report)


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("native", "frozen", "evidence"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    parser.add_argument("--focused", action="store_true")
    args = parser.parse_args()
    args.evidence.mkdir()
    refs = {p: sha(p) for p in (args.native, args.frozen)}
    cohorts = [("topology", fixture(name, k, reverse, diag))
               for name, (_, _, lam) in TOPOLOGIES.items() for k in range(lam)
               for reverse in (False, True) for diag in ((False, True) if name == "D4" else (False,))]
    cohorts += [("typed", w) for w in [*extra_fixtures(), *review_fixtures()]]
    cohorts += [(kind, work) for kind, work, _ in historical_cases()
                if kind in ({"hand"} if args.focused else {"hand", "corpus", "stream"})]
    totals = Counter()
    with (args.evidence / "results.csv").open("w", newline="") as log:
        ledger = csv.writer(log)
        ledger.writerow(("cohort", "case", "updates", "attempts", "status", "error"))
        for cohort, work in cohorts:
            name = work["case_id"]
            folder = args.evidence / cohort / name
            folder.mkdir(parents=True)
            inp = folder / "workload.json"
            save(inp, work)
            expected_exit = work.get("expected_exit_code", 0)
            try:
                truth = None if expected_exit else m0_steps(work)
                if truth is not None:
                    save(folder / "m0.json", [{"entered": sorted(delta.entered), "exited": sorted(delta.exited),
                                              "if3": summarize([(1, t) for t in delta.entered] +
                                                               [(2, t) for t in delta.exited])}
                                             for _, delta, _, _ in truth[2]])
                runs = {}
                for label, binary, flags in (
                    ("frozen", args.frozen, []), ("candidate_off", args.native, []),
                    ("candidate_legacy", args.native, ["--if3-digest"]),
                    ("candidate_dm_b", args.native, ["--if3-digest", "--anchor-mode", "dm-b"]),
                ):
                    cli = ["--engine", "m2", "--workload", inp, *flags]
                    runs[label] = execute(folder, binary, label, cli, refs[binary])
                for label, (code, report) in runs.items():
                    if code != expected_exit or report["error_category"] != work.get("expected_error_category", "NONE"):
                        raise ValueError(f"{label}: unexpected status exit={code}")
                    if truth is None:
                        assert not any("if3" in step for step in report["steps"])
                    elif label not in ("candidate_off", "frozen"):
                        check_steps(report, truth, name)
                    else:
                        check_raw_uniqueness(report)
                        verify_m0(report, truth, name, "m2")
                baseline, off, legacy, dm_b = [v[1] for v in runs.values()]
                if no_digest(baseline) != no_digest(off) or no_digest(off) != no_digest(legacy):
                    raise ValueError("Frozen/feature-off/legacy report mismatch")
                if truth is not None and dm_b["dm_b"]["effective_mode"] != "dm-b":
                    raise ValueError("DM-B did not activate")
                status = "EXPECTED_REJECTION" if expected_exit else "PASS"
                error = ""
            except Exception as ex:
                status = "FAIL"
                error = repr(ex)
            ledger.writerow((cohort, name, len(work["updates"]), len(list(folder.glob("*.attempt.json"))), status, error))
            log.flush()
            totals[status] += 1
    print(dict(totals))
    return int(totals["FAIL"] != 0)


if __name__ == "__main__":
    raise SystemExit(main())
