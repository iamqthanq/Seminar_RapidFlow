#!/usr/bin/env python3
"""Exercise RF65 audit against copied receipts and deliberate scope failures."""
import argparse
from contextlib import redirect_stdout
from copy import deepcopy
import io
import json
from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory

from verify_e2_final_qualification import C1, audit
from verify_native_graph_input import load, save, sha


def controls(plan, pins, original, output):
    inventory = load(original / "inventory.json")
    ledger = [json.loads(line) for line in (original / "attempts.jsonl").read_text().splitlines()]
    cases = ["SPARSE_RAW_rev"]
    match = next(i for i, r in enumerate(ledger) if r["spec"]["case"] in cases
                 and r["spec"]["transport"] == "json" and r["spec"]["modes"] == C1
                 and r["spec"]["kind"] == "exact" and r["spec"]["role"] == "release-a")
    results = []
    with TemporaryDirectory(prefix="rf65-controls-") as d:
        root = Path(d) / "campaign"
        copytree(original, root)
        base = deepcopy(ledger)
        for row in base:
            for field in ("command", "launcher"):
                if field in row:
                    row[field] = [part.replace(str(original), str(root)) for part in row[field]]

        def check(name, rows, specs, scope="full", requested=None, reason=None):
            save(root / "inventory.json", specs)
            (root / "attempts.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
            stream = io.StringIO()
            try:
                with redirect_stdout(stream):
                    rc = audit(argparse.Namespace(plan=plan, pins=pins, output=root,
                                                  scope=scope, cases=requested))
            except (ValueError, FileNotFoundError) as error:
                observed, rc = str(error), 1
            else:
                observed = stream.getvalue()
            if reason is None:
                if rc:
                    raise ValueError(f"{name}: {observed}")
            elif not rc or reason not in observed:
                raise ValueError(f"{name}: expected {reason}, got {observed}")
            results.append(dict(control=name, rejected=bool(reason), observed=observed))

        subset = [r for r in base if r["spec"]["case"] not in cases]
        filtered = [s for s in inventory if s["case"] not in cases]
        check("ledger-only-omission", subset, inventory, reason="missing planned/provenance keys")
        check("inventory-ledger-provenance-omission", subset, filtered, reason="differs from sealed scope")
        check("duplicate-provenance", [*base, base[-1]], inventory, reason="duplicate provenance")
        check("missing-provenance", base[:-1], inventory, reason="missing planned/provenance keys")
        for name, selection in (("unknown", ["unplanned"]), ("empty", []), ("duplicate", cases * 2)):
            check(f"focused-{name}", base, inventory, "focused", selection, "distinct known case IDs")
        check("focused-mismatch", base, inventory, "focused", cases, "differs from sealed scope")
        for name, field, value, reason in (
            ("binary", "pin", dict(base[match]["pin"], sha256="0" * 64), "binary/source/resource"),
            ("source", "pin", dict(base[match]["pin"], source=["wrong", "wrong"]), "binary/source/resource"),
            ("input", "input_files", {}, "attempt input receipt"),
            ("report", "report", "elsewhere/report.json", "report receipt"),
            ("resource", "policy", {}, "binary/source/resource"),
        ):
            modified = deepcopy(base)
            modified[match][field] = value
            check(name, modified, inventory, reason=reason)

        stamp = root / base[match]["report"]
        positive = stamp.read_bytes()
        step = load(stamp)["steps"][0]
        assert len(step["entered_tuples"]) >= 2
        def remove_tuple(report):
            step = report["steps"][0]
            step["entered_tuples"].pop()
            for key in ("raw_emissions", "unique_emissions", "committed_emissions"):
                step["step_counters"][key] -= 1

        for name, change, reason in (
            ("digest", lambda r: r["steps"][0].update(if3={}), "Reference digest mismatch"),
            ("coordinates", lambda r: r["query_canonical_order"].reverse(), "query coordinates"),
            ("missing-tuple", remove_tuple, "tuple mismatch"),
            ("duplicate-tuple", lambda r: r["steps"][0]["entered_tuples"].append(step["entered_tuples"][0]), "duplicate"),
            ("graph-state", lambda r: r["steps"][0]["graph_state"].update(edges_count=-1), "edge"),
            ("fallback-as-active", lambda r: r["dm_b"].update(effective_mode="legacy"), "effective mode"),
            ("delivery-prefix", lambda r: r["execution"].update(delivered_steps=0), "incomplete run"),
            ("censored-as-complete", lambda r: r["execution"].update(unattempted_steps=1), "incomplete run"),
        ):
            report = json.loads(positive)
            change(report)
            save(stamp, report)
            modified = deepcopy(base)
            modified[match]["report_sha256"] = sha(stamp)
            check(name, modified, inventory, reason=reason)
        stamp.write_bytes(positive)
        check("valid-full", base, inventory)
        duplicate_plan = Path(d) / "duplicate-plan"
        duplicate_plan.mkdir()
        sealed_plan = load(plan / "plan.json")
        sealed_plan["attempts"].append(sealed_plan["attempts"][0])
        save(duplicate_plan / "plan.json", sealed_plan)
        (duplicate_plan / "plan.sha256").write_text(sha(duplicate_plan / "plan.json") + "\n")
        try:
            audit(argparse.Namespace(plan=duplicate_plan, pins=pins, output=root, scope="full", cases=None))
        except ValueError as error:
            if str(error) != "duplicate expected key":
                raise
            results.append(dict(control="duplicate-plan-key", rejected=True, observed=str(error)))
        else:
            raise ValueError("duplicate plan key accepted")
        for path in root.glob("*/*/report.json"):
            if path.relative_to(root).parts[0] not in cases:
                path.unlink()
        check("valid-focused", [r for r in base if r["spec"]["case"] in cases],
              [s for s in inventory if s["case"] in cases], "focused", cases)
    save(output, results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    for arg in ("plan", "pins", "campaign", "output"):
        cli.add_argument(arg, type=lambda p: Path(p).resolve())
    args = cli.parse_args()
    controls(args.plan, args.pins, args.campaign, args.output)
