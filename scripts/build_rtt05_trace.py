#!/usr/bin/env python3
"""Link an isolated RF60 state observer or a targeted mutation against a recorded build."""
import argparse
import difflib
import json
from pathlib import Path
import shlex
import subprocess


def replace_once(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"expected unique match: {old}")
    return source.replace(old, new)


def trace(source):
    source = replace_once(source, "#include <array>", r'''#include <array>
#include <cstdlib>
#include <fstream>
#include <iostream>

namespace {
template <typename T>
void trace_list(const T& values) {
    for (auto value : values) std::cerr << ' ' << static_cast<uint32_t>(value);
    std::cerr << " |";
}

void trace_state(char event, uint32_t missing, uint32_t assigned,
                 const std::vector<uint32_t>& mapping, const std::vector<bool>& used,
                 const std::vector<rapidflow_apx::EdgeCommitment>& status) {
    std::cerr << "RF60B " << event << ' ' << missing << ' ' << assigned << " |";
    trace_list(mapping);
    trace_list(used);
    trace_list(status);
    std::cerr << '\n';
}
}  // namespace
''')
    source = replace_once(source, "    if (charged > limit || units > limit - charged) {",
                          '''    if (const char* value = std::getenv("RF60_TEST_LIMIT")) {
        limit = std::strtoull(value, nullptr, 10);
    }
    if (charged > limit || units > limit - charged) {''')
    source = replace_once(source, "    const auto reject = [&] {", '''    const auto reject = [&](uint32_t id, const char* reason) {
        std::cerr << "RF60B X " << id << ' ' << reason << ' ' << count << '\\n';''')
    for reason, context in [("missing", "if (!present) continue;"),
                            ("present", "if (present) continue;"),
                            ("budget", "if (!present && remaining == 0) {")]:
        lines = f"{context}\n            reject();"
        source = replace_once(source, lines, lines.replace("reject();", f'reject(id, "{reason}");'))
    source = replace_once(source, "        switch (status[id]) {",
                          '''        std::cerr << "RF60B L " << id << ' ' << present << '\\n';
        switch (status[id]) {''')
    source = replace_once(source, "        ++fcm.staged;",
                          '''        std::cerr << "RF60B S " << records[count-1] << '\\n';
        ++fcm.staged;''')
    source = replace_once(source, "    fcm.applied += apply_units;",
                          '''    fcm.applied += apply_units;
    trace_state('A', child_missing, assigned_count + 1, mapping, used_data, status);
    if (std::getenv("RF60_TEST_ASSIGNMENT_FAULT")) {
        throw FaultInjectedException("RF60 test post-apply failure");
    }''')
    source = replace_once(source, "    fcm.undone += undo_units;",
                          '''    fcm.undone += undo_units;
    trace_state('R', missing_count, assigned_count, mapping, used_data, status);''')
    source = replace_once(source, "    const auto& candidate_edges = query_plan.get_edges_with_label(label_upd);",
                          '''    std::cerr << "RF60B U " << u_upd << ' ' << v_upd << '\\n';
    const auto& candidate_edges = query_plan.get_edges_with_label(label_upd);''')
    source = replace_once(source, "    const QueryOrbitPlan* plan = nullptr;", r'''    if (const char* path = std::getenv("RF60_TEST_ISOLATED_STATE")) {
        std::ifstream input(path);
        uint32_t e, target, candidate, missing, assigned;
        input >> e >> target >> candidate >> missing >> assigned;
        std::vector<uint32_t> mapping(num_q);
        std::vector<bool> used(num_d, false);
        std::vector<EdgeCommitment> status(num_m);
        for (auto& x : mapping) {
            input >> x;
            if (x != UNASSIGNED) used.at(x) = true;
        }
        for (auto& c : status) {
            uint32_t x;
            input >> x;
            c = static_cast<EdgeCommitment>(x);
        }
        if (!input || !fcm) throw InvariantViolationException("invalid isolated input");
        std::cerr << "RF60B U " << u_upd << ' ' << v_upd << '\n';
        std::cerr << "RF60B C " << e << ' ' << target << ' ' << candidate << '\n';
        trace_state('P', missing, assigned, mapping, used, status);
        descend_fused(mapping, used, status, missing, assigned, e, target, candidate,
                      query_plan, snapshot, sink, counters, profiler, 0, nullptr,
                      nullptr, nullptr, nullptr, *fcm);
        trace_state('E', missing, assigned, mapping, used, status);
        return 0;
    }
    const QueryOrbitPlan* plan = nullptr;''')
    source = replace_once(source, "    dfs_m2(mapping, used_data, status, child_missing,",
                          '''    if (!std::getenv("RF60_TEST_ISOLATED_STATE"))
    dfs_m2(mapping, used_data, status, child_missing,''')
    source = replace_once(source, "    counters.dfs_states++;",
                          '''    trace_state('D', missing_count, assigned_count, mapping, used_data, status);
    counters.dfs_states++;''')
    source = replace_once(source, "        if (fcm) {\n            descend_fused",
                          '''        std::cerr << "RF60B C " << e << ' ' << v_q << ' ' << cand << '\\n';
        trace_state('P', missing_count, assigned_count, mapping, used_data, status);
        if (fcm) {
            descend_fused''')
    source = replace_once(source, "                          rank, diagnostics, order_c, *fcm);",
                          '''                          rank, diagnostics, order_c, *fcm);
            trace_state('E', missing_count, assigned_count, mapping, used_data, status);''')
    source = replace_once(source, "                if (status[inc_j] == EdgeCommitment::MISSING) {",
                          '''                std::cerr << "RF60B L " << inc_j << ' ' << present << '\\n';
                if (status[inc_j] == EdgeCommitment::MISSING) {''')
    return source


MUTATIONS = {
    "M02": ("remaining -= !present;", "remaining -= 0;"),
    "M06": ("(record & 1u) ? EdgeCommitment::PRESENT : EdgeCommitment::MISSING",
            "(record & 1u) ? EdgeCommitment::MISSING : EdgeCommitment::PRESENT"),
    "M11": ("status[records[i - 1] >> 1] = EdgeCommitment::UNKNOWN;",
            "status[e] = EdgeCommitment::UNKNOWN;"),
}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("build", type=Path)
    p.add_argument("source", type=Path)
    p.add_argument("output", type=Path)
    p.add_argument("--mutant", choices=MUTATIONS)
    args = p.parse_args()
    build, unit, out = (x.resolve() for x in (args.build, args.source, args.output))
    out.mkdir()
    before = unit.read_text()
    after = trace(before)
    if args.mutant:
        after = replace_once(after, *MUTATIONS[args.mutant])
    edited = out / unit.name
    edited.write_text(after)
    (out / "source.patch").write_text("".join(difflib.unified_diff(
        before.splitlines(True), after.splitlines(True))))
    pick = next(x for x in json.loads((build / "compile_commands.json").read_text())
                if x["file"] == str(unit) and "rapidflow_apx_engine_objects.dir" in x["command"])
    compile_args = shlex.split(pick["command"])
    obj = out / "trace.o"
    compile_args[compile_args.index("-o") + 1] = str(obj)
    compile_args[compile_args.index(pick["file"])] = str(edited)
    link = shlex.split((build / "CMakeFiles/rapidflow_apx_native.dir/link.txt").read_text())
    link = [x for x in link if not x.startswith("-Wl,-Map,")]
    link[link.index("-o") + 1] = str(out / "native")
    link.insert(link.index("-o"), str(obj))
    for name, argv, directory in (("compile", compile_args, pick["directory"]), ("link", link, build)):
        (out / f"{name}.sh").write_text(f"cd {shlex.quote(str(directory))}\n{shlex.join(argv)}\n")
        with (out / f"{name}.log").open("w") as log:
            res = subprocess.run(argv, cwd=directory, stdout=log, stderr=subprocess.STDOUT)
        (out / f"{name}.exit").write_text(f"{res.returncode}\n")
        res.check_returncode()


if __name__ == "__main__":
    main()
