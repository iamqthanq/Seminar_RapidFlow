#!/usr/bin/env python3
"""Build an external observation-only derivative of the pinned RF58 M2 object."""
import argparse
import difflib
import json
from pathlib import Path
import shlex
import subprocess


def instrument(source):
    prefix = r'''
#include <array>
#include <cstdio>
#include <cstdlib>
namespace {
enum Metric {
    EVAL, LABEL, USED, VERTEX, EXTEND, ACCEPT, REJECT, PRESENT_CONFLICT,
    MISSING_CONFLICT, BUDGET, LATE, INCIDENT, SKIP_FRONTIER, SKIP_UNMAPPED,
    LOOKUP, KNOWN_PRESENT, KNOWN_MISSING, NEW_PRESENT, NEW_MISSING,
    MAP_SET, MAP_CLEAR, USED_SET, USED_CLEAR, FRONTIER_SET, STATUS_UNDO,
    MISSING_INC, MISSING_RESTORE, VECTOR, APPEND, GROW, LIVE_BYTES, PEAK_BYTES,
    REJECT_GROW, ACCEPT_GROW, REJECT_UNDO, REJECT_STAGE, MISSING_ATTEMPT,
    MISSING_DESCENT, MISSING_UNDO, NEIGHBOR_CALL, NEIGHBOR_ENTRIES, LEAF_LOOKUP,
    DFS, LAST
};
constexpr const char* names[] = {"evaluations","edge_label_rejections","injectivity_rejections",
    "vertex_label_rejections","extensions","present_descents","incident_rejections",
    "present_conflicts","missing_conflicts","budget_rejections","late_rejections",
    "incident_records","skip_frontier","skip_unmapped","incident_lookups","known_present",
    "known_missing","resolved_present","resolved_missing","mapping_assign","mapping_clear",
    "used_set","used_clear","frontier_set","status_undo","missing_increment","missing_restore",
    "vectors","appends","capacity_growths","live_capacity_bytes","peak_capacity_bytes",
    "rejected_growths","accepted_growths","rejected_undo_records","rejected_stage_records",
    "missing_attempts","missing_descents","missing_undo","neighbor_calls","neighbor_entries",
    "leaf_lookups","dfs"};
std::array<unsigned long long,LAST> rf60{};
void dump_rf60() {
    for (unsigned i=0;i<LAST;++i) std::fprintf(stderr,"RF60 %s %llu\n",names[i],rf60[i]);
}
const int registered = std::atexit(dump_rf60);
}
'''
    start = source.index("void ApxM2EventEngine::dfs_m2(")
    a, b = source[:start], source[start:]
    replacements = [
        ("    counters.dfs_states++;","    ++rf60[DFS];\n    counters.dfs_states++;"),
        ("                counters.edge_lookups++;\n                auto lookup", "                ++rf60[LEAF_LOOKUP];\n                counters.edge_lookups++;\n                auto lookup"),
        ("    const auto& candidates = slot ? *slot : cand_storage;", "    const auto& candidates = slot ? *slot : cand_storage;\n    ++rf60[NEIGHBOR_CALL];\n    rf60[NEIGHBOR_ENTRIES] += candidates.size();"),
        ("        counters.candidate_evaluations++;","        ++rf60[EVAL];\n        counters.candidate_evaluations++;"),
        ("if (!lookup.exists || lookup.label != frontier_edge.label) {","if (!lookup.exists || lookup.label != frontier_edge.label) {\n            ++rf60[LABEL];"),
        ("if (used_data[cand]) {","if (used_data[cand]) {\n            ++rf60[USED];"),
        ("if (snapshot.get_vertex_label(cand) != v_q_label) {","if (snapshot.get_vertex_label(cand) != v_q_label) {\n            ++rf60[VERTEX];"),
        ("        counters.candidate_extensions++;","        ++rf60[EXTEND];\n        counters.candidate_extensions++;"),
        ("        mapping[v_q] = cand;","        ++rf60[MAP_SET]; ++rf60[USED_SET]; ++rf60[FRONTIER_SET];\n        mapping[v_q] = cand;"),
        ("        status_undo.emplace_back(e, EdgeCommitment::UNKNOWN);",'''        ++rf60[VECTOR];
        unsigned long long growths = 0;
        const auto append = [&](uint32_t j) {
            const auto old = status_undo.capacity();
            status_undo.emplace_back(j, EdgeCommitment::UNKNOWN);
            ++rf60[APPEND];
            if (old != status_undo.capacity()) {
                ++growths; ++rf60[GROW];
                rf60[LIVE_BYTES] += (status_undo.capacity() - old) * sizeof(status_undo[0]);
                if (rf60[LIVE_BYTES] > rf60[PEAK_BYTES]) rf60[PEAK_BYTES] = rf60[LIVE_BYTES];
            }
        };
        append(e);'''),
        ("            if (inc_j == e) continue;","            ++rf60[INCIDENT];\n            if (inc_j == e) { ++rf60[SKIP_FRONTIER]; continue; }\n            if (mapping[other_q] == UNASSIGNED) ++rf60[SKIP_UNMAPPED];"),
        ("                auto inc_lookup =","                ++rf60[LOOKUP];\n                auto inc_lookup ="),
        ("                    counters.commitment_checks++;","                    ++rf60[KNOWN_MISSING];\n                    counters.commitment_checks++;"),
        ("                    if (present) {\n                        ok = false;", "                    if (present) {\n                        ++rf60[MISSING_CONFLICT];\n                        ok = false;"),
        ("                    if (!present) {\n                        ok = false;", "                    ++rf60[KNOWN_PRESENT];\n                    if (!present) {\n                        ++rf60[PRESENT_CONFLICT];\n                        ok = false;"),
        ("status_undo.emplace_back(inc_j, EdgeCommitment::UNKNOWN);","append(inc_j);"),
        ("                        status[inc_j] = EdgeCommitment::PRESENT;","                        ++rf60[NEW_PRESENT];\n                        status[inc_j] = EdgeCommitment::PRESENT;"),
        ("                        missing_count++;","                        ++rf60[NEW_MISSING]; ++rf60[MISSING_INC];\n                        missing_count++;"),
        ("                        if (missing_count > k) {","                        if (missing_count > k) {\n                            ++rf60[BUDGET];"),
        ("        if (ok) {\n            APX_TRACE_NEIGHBOR",'''        if (!ok) {
            ++rf60[REJECT];
            rf60[REJECT_GROW] += growths;
            rf60[REJECT_UNDO] += status_undo.size();
            rf60[REJECT_STAGE] += status_undo.size() - 1;
            rf60[LATE] += status_undo.size() > 2;
        }
        if (ok) {
            ++rf60[ACCEPT];
            rf60[ACCEPT_GROW] += growths;
            APX_TRACE_NEIGHBOR'''),
        ("            status[it->first] = it->second;","            ++rf60[STATUS_UNDO];\n            status[it->first] = it->second;"),
        ("        missing_count = old_missing_count;","        rf60[LIVE_BYTES] -= status_undo.capacity() * sizeof(status_undo[0]);\n        ++rf60[MISSING_RESTORE]; ++rf60[MAP_CLEAR]; ++rf60[USED_CLEAR];\n        missing_count = old_missing_count;"),
        ("    counters.missing_branches++;","    ++rf60[MISSING_ATTEMPT];\n    counters.missing_branches++;"),
        ("    if (new_missing_count <= k) {","    if (new_missing_count <= k) {\n        ++rf60[MISSING_DESCENT];"),
        ("    // Rollback MISSING branch.", "    ++rf60[MISSING_UNDO];\n    // Rollback MISSING branch."),
    ]
    for old,new in replacements:
        if b.count(old)!=1 and old not in ("status_undo.emplace_back(inc_j, EdgeCommitment::UNKNOWN);",):
            if old.startswith("                counters.edge_lookups"):
                leaf = b.index("counters.edge_lookups")
                b = b[:leaf]+"++rf60[LEAF_LOOKUP]; "+b[leaf:]
                continue
            raise ValueError(old)
        b=b.replace(old,new)
    return prefix+a+b


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for name in ("sealed_build","source","output"):
        parser.add_argument(name,type=Path)
    args=parser.parse_args()
    build=args.sealed_build.resolve()
    output=args.output.resolve()
    unit=args.source.resolve()
    before=unit.read_text()
    after=instrument(before)
    edited=output/"m2_event_engine.cpp"
    edited.write_text(after)
    (output/"observer.patch").write_text("".join(difflib.unified_diff(before.splitlines(True),after.splitlines(True))))
    pick=next(c for c in json.loads((build/"compile_commands.json").read_text())
              if c["file"].endswith("/src/m2_event_engine.cpp") and "rapidflow_apx_engine_objects.dir" in c["command"])
    cmd=shlex.split(pick["command"])
    obj=output/"observer.o"
    cmd[cmd.index("-o")+1]=str(obj)
    cmd[cmd.index(pick["file"])]=str(edited)
    link=shlex.split((build/"CMakeFiles/rapidflow_apx_native.dir/link.txt").read_text())
    link=[x for x in link if not x.startswith("-Wl,-Map,")]
    link[link.index("-o")+1]=str(output/"native-observer")
    link.insert(link.index("-o"),str(obj))
    for name,cmd,cwd in (("compile",cmd,Path(pick["directory"])),("link",link,build)):
        (output/f"{name}.sh").write_text(f"cd {shlex.quote(str(cwd))}\n{shlex.join(cmd)}\n")
        with (output/f"{name}.log").open("w") as log:
            result=subprocess.run(cmd,cwd=cwd,stdout=log,stderr=subprocess.STDOUT)
        (output/f"{name}.exit").write_text(f"{result.returncode}\n")
        result.check_returncode()


if __name__=="__main__":
    main()
