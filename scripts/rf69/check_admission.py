#!/usr/bin/env python3
"""Probe the actual sample admission checks with mutated copies of receipts."""
from copy import deepcopy
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from qualify_samples import (admit_flags, check_file, expected, FLAGS, read, require,
                             verify_manifest, verify_report, write)


def run(root, samples, output):
    workload = root/"examples/T3_k1_rev/workload.json"
    report = read(samples/"T3_k1_rev-json.json")
    receipt = read(samples/"T3_k1_rev-json.receipt.json")
    work = read(workload)
    oracle = expected(work)
    log = []

    def reject(name, reason, invoke):
        try:
            invoke()
        except ValueError as err:
            require(reason in str(err), f"{name}: {err}")
            log.append(dict(control=name, expected=reason, actual=str(err), verdict="REJECTED"))
        else:
            raise ValueError(f"false acceptance: {name}")

    def verify(value):
        verify_report(value, work, oracle, "json", receipt["input_hashes"], 0)

    def mutate(name, reason, edit):
        copy = deepcopy(report)
        edit(copy)
        reject(name, reason, lambda:verify(copy))

    with TemporaryDirectory() as folder:
        base = Path(folder)
        binary = base/"rapidflow_apx_native"
        binary.write_bytes(b"wrong executable")
        reject("wrong binary", "file hash", lambda:check_file(binary, receipt["binary_sha256"]))
        fixture = base/"workload.json"
        fixture.write_bytes(workload.read_bytes() + b" ")
        reject("corrupted input bytes", "file hash", lambda:check_file(fixture, receipt["input_hashes"]["workload"]))
    reject("wrong configuration", "configuration flags", lambda:admit_flags([*FLAGS[:-1],"merge"]))
    mutate("unexpected frontier", "frontier mode", lambda r:r.update(frontier_order={"requested":"order-c"}))
    mutate("unexpected validation", "candidate validation", lambda r:r.update(candidate_validation={}))
    mutate("wrong digest version", "wrong digest version", lambda r:r.update(if3_digest_version="unknown"))
    mutate("active mode mismatch", "active C1 or fallback", lambda r:r["dm_b"].update(effective_mode="legacy"))
    mutate("fallback promoted to active", "active C1 or fallback",
           lambda r:r["dm_b"].update(metadata_status="FALLBACK_CAP",fallback_reason="ORBIT_METADATA_CAP"))
    mutate("corrupted native input hash", "native input hash", lambda r:r.update(raw_input_sha256="0"*64))
    mutate("incomplete promoted to complete", "incomplete result",
           lambda r:r["execution"].update(committed_steps=0))
    mutate("duplicate result", "duplicate event",
           lambda r:r["steps"][0]["entered_tuples"].append(r["steps"][0]["entered_tuples"][0]))
    mutate("wrong computed lambda", "computed lambda", lambda r:r.update(computed_lambda=999))
    mutate("wrong query budget", "query identity", lambda r:r["query_info"].update(k=0))
    mutate("wrong semantics version", "schema/semantics version", lambda r:r.update(semantics_version="WRONG"))
    mutate("wrong schema version", "schema/semantics version", lambda r:r.update(schema_version="WRONG"))
    mutate("boolean query budget", "query identity", lambda r:r["query_info"].update(k=True))
    mutate("wrong committed graph count", "committed graph state counts", lambda r:r["steps"][0]["graph_state"].update(edges_count=999))
    mutate("wrong root committed emissions", "root emission accounting", lambda r:r["counters"].update(committed_emissions=999))
    mutate("wrong committed codec", "committed codec state", lambda r:r["steps"][0]["codec_state"].update(edge_labels_count=999))
    mutate("wrong vertex degree", "vertices/degree", lambda r:r["steps"][0]["graph_state"]["vertices"][0].update(degree=999))
    mutate("wrong neighbors", "neighbors", lambda r:r["steps"][0]["graph_state"]["neighbors"].update({"0":[999]}))
    mutate("wrong edge label type", "graph state edges", lambda r:r["steps"][0]["graph_state"]["edges"][0].update(label="0"))
    mutate("wrong step emissions", "step emission accounting", lambda r:r["steps"][0]["step_counters"].update(raw_emissions=999))
    budget_work = read(root/"examples/SPARSE_RAW_rev/workload.json")
    budget_report = read(samples/"SPARSE_RAW_rev-budget.json")
    budget_receipt = read(samples/"SPARSE_RAW_rev-budget.receipt.json")
    def verify_budget(value):
        verify_report(value, budget_work, expected(budget_work), "budget", budget_receipt["input_hashes"], 4)
    def budget_mutate(name, reason, edit):
        copy = deepcopy(budget_report)
        edit(copy)
        reject(name, reason, lambda:verify_budget(copy))
    budget_mutate("wrong rollback codec", "rollback codec state", lambda r:r["steps"][0]["codec_state"].update(edge_labels_count=999))
    budget_mutate("wrong rollback graph count", "rollback graph state counts", lambda r:r["steps"][0]["graph_state"].update(edges_count=999))
    budget_mutate("wrong failed emission accounting", "failed emission accounting", lambda r:r["steps"][0]["step_counters"].update(raw_emissions=999))
    budget_mutate("failed published digest", "failed step published digest", lambda r:r["steps"][0].update(if3={}))
    budget_mutate("mutated suffix update", "step identity", lambda r:r["steps"][1].update(u=999))
    budget_mutate("suffix fabricated state", "unexpected suffix execution", lambda r:r["steps"][1].update(codec_state={}))
    verify_manifest(root)
    verify(report)
    verify_budget(budget_report)
    write(output,dict(positive="PASS", valid_abort="PASS", controls=log))


if __name__ == "__main__":
    run(*(Path(s).resolve() for s in sys.argv[1:]))
