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


def controls(plan, pins, original, output, witnesses=None):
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

        def check(name, rows, specs, scope="full", requested=None, reason=None, mutation=None):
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
            elif mutation is not None:
                actual = json.loads(observed)["errors"].get(mutation["attempt"])
                if rc != 1 or actual is None or reason not in actual:
                    raise ValueError(f"{name}: expected {reason}, got {observed}")
                mutation["actual_reason"] = actual
            elif not rc or reason not in observed:
                raise ValueError(f"{name}: expected {reason}, got {observed}")
            results.append(dict(control=name, rejected=bool(reason), observed=observed,
                                exit=rc, scope=scope, expected_reason=reason, mutation=mutation))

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
        budget_slot = next(i for i, row in enumerate(base)
                           if row["spec"]["kind"] == "budget" and row["spec"]["modes"] == C1)
        singleton = next(i for i, row in enumerate(base)
                         if row["spec"]["case"] == "K2_k0" and row["spec"]["kind"] == "exact")
        failed = ("steps", 0)
        suffix = ("steps", 1)
        deleted = object()
        if witnesses:
            witnesses.mkdir()

        def mutate(name, slot, path, after, reason):
            row = base[slot]
            report_path = root / row["report"]
            original_bytes = report_path.read_bytes()
            report = json.loads(original_bytes)
            target = report
            for index in path[:-1]:
                target = target[index]
            key = path[-1]
            before = deepcopy(target[key]) if isinstance(target, list) or key in target else None
            if after is deleted:
                del target[key]
            else:
                target[key] = after
            save(report_path, report)
            changes = deepcopy(base)
            changes[slot]["report_sha256"] = sha(report_path)
            if witnesses:
                folder = witnesses / name
                folder.mkdir()
                (folder / "original.json").write_bytes(original_bytes)
                (folder / "mutated.json").write_bytes(report_path.read_bytes())
            mutation = dict(attempt=row["spec"]["id"], field=path, before=before,
                            after=after if after is not deleted else None,
                            operation="delete" if after is deleted else "set",
                            original_sha256=row["report_sha256"], mutated_sha256=sha(report_path))
            try:
                check(name, changes, inventory, reason=reason, mutation=mutation)
            finally:
                report_path.write_bytes(original_bytes)

        for name, path, value, reason in (
            ("N01-budget-edge-count", (*failed, "graph_state", "edges_count"), 6, "failed graph rollback:"),
            ("N02-suffix-endpoint", (*suffix, "u"), 123456, "unattempted step identity: u"),
            ("N03-failed-commit", (*failed, "commit_status"), "COMMITTED", "failed step lifecycle: commit_status"),
            ("N06-budget-edge-label", (*failed, "graph_state", "edges", 0, "label"), "0", "expected edge"),
            ("N07-budget-degree", (*failed, "graph_state", "vertices", 0, "degree"), 99, "degree mismatch"),
            ("N08-budget-codec", (*failed, "codec_state", "edge_labels_count"), 2, "failed codec rollback"),
            ("N09-failed-update-label", (*failed, "label"), False, "failed step identity: label"),
            ("N10-failed-category", (*failed, "error_category"), "NONE", "failed step lifecycle: error_category"),
            ("N11-first-failing-index", ("first_failing_step_index",), 1, "failed report lifecycle: first_failing_step_index"),
            ("N12-budget-delivered", ("execution", "delivered_steps"), 0, "resource execution accounting: delivered_steps"),
            ("N13-truncated-suffix", suffix, deleted, "step record count"),
            ("N14-suffix-status", (*suffix, "status"), "SUCCESS", "unattempted step lifecycle: status"),
            ("N15-suffix-digest", (*suffix, "if3"), {}, "unattempted step result publication"),
            ("N21-budget-committed-emission", (*failed, "step_counters", "committed_emissions"), 1, "failed step publication"),
            ("N22-failed-empty-digest", (*failed, "if3"), {}, "failed step result publication"),
            ("N23-suffix-commit", (*suffix, "commit_status"), "COMMITTED", "unattempted step lifecycle: commit_status"),
            ("N24-suffix-op", (*suffix, "op"), "+", "unattempted step identity: op"),
            ("N25-suffix-label", (*suffix, "label"), "0", "unattempted step identity: label"),
            ("N26-suffix-duplicate-index", (*suffix, "step_index"), 0, "unattempted step identity: step_index"),
            ("N27-suffix-tuples", (*suffix, "entered_tuples"), [[1, 2, 3, 4]], "unattempted step result publication"),
            ("N28-budget-neighbors", (*failed, "graph_state", "neighbors", "-7"), [900], "neighbor"),
        ):
            mutate(name, budget_slot, path, value, reason)
        for name, path, value, reason in (
            ("N04-singleton-edge-codec", (*failed, "codec_state", "edge_labels_count"), 99, "successful codec state: edge_labels_count"),
            ("N05-singleton-step-index", (*failed, "step_index"), 99, "success step identity: step_index"),
            ("N16-singleton-missing-codec", (*failed, "codec_state", "edge_labels_count"), deleted, "successful codec state: edge_labels_count"),
            ("N17-singleton-vertex-label-codec", (*failed, "codec_state", "vertex_labels_count"), True, "successful codec state: vertex_labels_count"),
            ("N18-singleton-data-count", (*failed, "codec_state", "data_vertices_count"), 99, "successful codec state: data_vertices_count"),
            ("N19-singleton-duplicate-step-index", (*suffix, "step_index"), 0, "success step identity: step_index"),
            ("N20-singleton-update-identity", (*failed, "u"), 123456, "success step identity: u"),
            ("N29-singleton-success-lifecycle", (*failed, "error_category"), "WORK_BUDGET_EXCEEDED", "successful step lifecycle"),
            ("N30-singleton-case-context", ("case_id",), "foreign", "report context: case_id"),
        ):
            mutate(name, singleton, path, value, reason)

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
    cli.add_argument("--witnesses", type=Path)
    args = cli.parse_args()
    controls(args.plan, args.pins, args.campaign, args.output, args.witnesses)
