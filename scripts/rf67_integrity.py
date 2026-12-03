"""RF67 receipt and native context checks for the pinned launcher and binary roles."""
from decimal import Decimal
import math
import re

from verify_e2_final_qualification import exact_fields


def require(condition, message):
    if not condition:
        raise ValueError(message)


MACRO_TOP = ("input_parsing_ns", "initialization_wall_ns", "streaming_loop_wall_ns", "reporting_wall_ns")
MACRO_INIT = ("graph_init_ns", "query_prep_ns", "engine_and_nlf_init_ns")


def timing_receipt(row, receipt):
    wall = row.get("wall_ns")
    start, end = row.get("start_ns"), row.get("end_ns")
    require(type(wall) is int and wall > 0, "outer timing type or range")
    require(type(start) is type(end) is int and 0 < start <= end, "realtime timestamp order")
    interval = end - start
    delta = interval - wall
    # Realtime calls bracket the monotonic calls. Allow 1 ms for clock-call
    # scheduling and 1,000 ppm for differential clock-rate adjustment.
    slack = 1_000_000 + interval // 1000
    require(abs(delta) <= slack, "outer wall inconsistent with realtime interval")
    if "monotonic_clock" in row or "monotonic_start_ns" in row or "monotonic_end_ns" in row:
        a,b = row.get("monotonic_start_ns"),row.get("monotonic_end_ns")
        require(row.get("monotonic_clock")=="time.monotonic_ns/v1" and
                type(a) is type(b) is int and 0 <= a < b and b-a==wall, "monotonic endpoint binding")
    require(receipt.is_file(), "missing GNU time receipt")
    lines = receipt.read_text().splitlines()
    code=row["exit"]
    require(type(code) is int and code>=0,"external exit type")
    exit_line=[f"Command exited with non-zero status {code}"]
    signal_line=[f"Command terminated by signal {code-128}"]
    require(lines[:-1]==[] if code==0 else
            lines[:-1]==signal_line if code==153 else
            lines[:-1]==exit_line or (code>128 and lines[:-1]==signal_line),
            "GNU time exit or signal receipt")
    match = re.fullmatch(r"([0-9]+) ([0-9]+\.[0-9]{2}) ([0-9]+\.[0-9]{2}) ([0-9]+\.[0-9]{2})",
                         lines[-1] if lines else "")
    require(match is not None, "malformed GNU time receipt")
    rss, user, system, elapsed = match.groups()
    require(type(row.get("rss_kib")) is int and row["rss_kib"]>=0
            and (row["status"] not in ("PASS","FALLBACK") or row["rss_kib"]>0)
            and row["rss_kib"]==int(rss), "external RSS receipt")
    for field, expected in zip(("user_cpu_s","system_cpu_s","time_wall_s"), (user,system,elapsed)):
        observed=row.get(field)
        require(type(observed) in (float,int) and math.isfinite(observed) and observed==float(expected),
                "external time and RSS receipt")
    gnu = int(Decimal(elapsed)*10**9)
    # GNU time reports centiseconds. Timed wait polls at intervals <=50 ms.
    # Leave one further centisecond for spawn, close and scheduling overhead.
    require(-10_000_000 <= wall-gnu <= 70_000_000, "outer wall inconsistent with GNU elapsed receipt")
    return dict(timestamp_interval_ns=interval,wall_vs_timestamp_delta_ns=wall-interval,
                gnu_elapsed_seconds=elapsed,wall_vs_gnu_time_delta_ns=wall-gnu)


def native_timing(report, wall):
    timing=report["macro_timing"]
    require(timing.get("clock_source")=="std::chrono::steady_clock","native clock source")
    for field in (*MACRO_TOP,*MACRO_INIT):
        value=timing.get(field)
        require(type(value) is int and 0<=value<=wall,f"timing boundary {field}")
    require(sum(timing[x] for x in MACRO_INIT)<=timing["initialization_wall_ns"],
            "native nested initialization timing")
    require(sum(timing[x] for x in MACRO_TOP)<=wall,"native disjoint timing intervals")
    for field in ("frontier_order","dm_b"):
        for k,v in (report.get(field) or {}).items():
            if k.endswith("_ns"):
                require(type(v) is int and 0<=v<=timing["engine_and_nlf_init_ns"], "optional preparation timing")


def native_context(spec, item, modes, report, work, address_bytes):
    purpose={"M0":"correctness","T1":"performance","T2":"performance","T3":"diagnostic"}[spec["track"]]
    exact_fields(report, dict(raw_input_sha256=item["sha256"],case_id=work["case_id"],engine="m2",
        execution_purpose=purpose, profiling_enabled=spec["track"]=="T3",
        deep_diagnostics_enabled=spec["track"]=="M0",configuration_initialized=True,
        requested_nlf_mode="none",effective_nlf_mode="none",requested_neighbor_mode="legacy",
        effective_neighbor_mode="legacy",
        query_canonical_order=sorted(v["id"] for v in work["query"]["vertices"])), "native context")
    require(all(type(v) is int for v in report["query_canonical_order"]),"query coordinates type")
    if spec["digest"]:
        exact_fields(report,dict(if3_digest_version="if3-siphash24-le-v1"),"digest version")
    else:
        require("if3_digest_version" not in report,"unexpected digest version")
    exact_fields(report["resource_policy"],dict(name="full",requested_memory_limit_mib=None,
        inherited_address_space_soft_limit_bytes=address_bytes,inherited_address_space_hard_limit_bytes=address_bytes,
        effective_address_space_limit_bytes=address_bytes,requested_wall_timeout_seconds=None,
        effective_wall_timeout_seconds="none"),"native resource envelope")
    exact_fields(report["work_budget"],dict(effective_limit="unlimited",canonical_cap="unlimited",
        default_limit="unlimited",workload_constraint_known=True,workload_requested_limit=None,
        cli_requested_limit=None),"canonical work envelope")
    require(work.get("allow_recovery",False) is False,"stop-on-error workload")
    anchor,frontier,validation=modes
    actual=[]
    for section, mode, req, eff, build, fallback in (
        ("dm_b",anchor,"requested_mode","effective_mode","metadata_status",("FALLBACK_CAP","FALLBACK_OPTIONAL_ALLOCATION","COMPLETE")),
        ("frontier_order",frontier,"requested","effective","build_status",("CAP","OPTIONAL_ALLOC")),
        ("candidate_validation",validation,"requested","effective","build_status",("CAP",)),
    ):
        if mode=="legacy":
            require(section not in report,f"inactive {section} metadata")
            actual.append(mode)
            continue
        data=report[section]
        exact_fields(data,{req:mode},f"requested {section}")
        selected=data[eff]
        status,reason=data[build],data["fallback_reason"]
        valid_reason=(reason=="QUERY_VERTEX_CAP" if section=="candidate_validation" else
                      reason==status if section=="frontier_order" else
                      reason=={"FALLBACK_CAP":"ORBIT_METADATA_CAP",
                               "FALLBACK_OPTIONAL_ALLOCATION":"ORBIT_METADATA_ALLOCATION_FAILED",
                               "COMPLETE":"DM_B_SCRATCH_ALLOCATION_FAILED"}.get(status))
        require((selected==mode and status=="COMPLETE" and reason is None)
                or (selected=="legacy" and status in fallback and valid_reason),
                f"effective {section} or fallback metadata")
        if section!="dm_b":
            exact_fields(data,dict(requested_anchor=anchor,effective_anchor=actual[0]),"optional anchor binding")
        if section=="frontier_order" and mode in ("order-c","order-h"):
            exact_fields(data,dict(step_work_limit=2_000_000,work_schedule=f"{mode}-v1"),"selector work guard")
        if section=="candidate_validation":
            exact_fields(data,dict(requested_frontier=frontier,effective_frontier=actual[1],
                requested_step_work_limit=4_194_304,work_schedule="fcm-v1",
                effective_step_work_limit=4_194_304 if selected==mode else None),"FCM work guard")
        actual.append(selected)
    if anchor==actual[0]:
        exact_fields(report,dict(configuration_status="SUCCESS"),"configuration status")
        require("fallback_reason" not in report,"unexpected root fallback")
    else:
        exact_fields(report,dict(configuration_status="REQUESTED_CONFIGURATION_UNAVAILABLE",
                                 fallback_reason=report["dm_b"]["fallback_reason"]),"DM-B root fallback")
    return actual


def success_root(report):
    require(report.get("error_message")=="" and
            not any(k.startswith(("first_fail","recovery","failure_")) for k in report),
            "contradictory SUCCESS failure metadata")
