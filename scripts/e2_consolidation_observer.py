#!/usr/bin/env python3
"""Isolated RF63 neighbor, degree and candidate observer built from sealed Release inputs."""
import os

import build_rtt05_trace as builder

base_trace = builder.trace


def trace(source):
    if os.environ.get("RF63_COUNTERS_ONLY") == "1":
        source = builder.replace_once(source, "#include <array>", "#include <array>\n#include <iostream>")
        anchor = "    const auto& candidate_edges = query_plan.get_edges_with_label(label_upd);"
        source = builder.replace_once(source, anchor,
            """    std::cerr << std::nounitbuf << "RF60B U " << u_upd << ' ' << v_upd << '\\n';\n""" + anchor)
    else:
        source = base_trace(source)
    for needle, extra in [
        ("            value = snapshot.get_effective_degree_count_only(mapping[q], &accounting);",
         "            std::cerr << \"RF63 DEG \" << mapping[q] << '\\n';"),
        ("    const auto& candidates = slot ? *slot : cand_storage;",
         """    std::cerr << "RF63 NEIGH " << u_data << ' ' << candidates.size() << ' ' << depth << '\\n';"""),
        ("        auto lookup = snapshot.get_edge_label(u_data, cand);",
         """        std::cerr << "RF63 LABEL " << (lookup.exists && lookup.label == frontier_edge.label)
                  << ' ' << (snapshot.get_vertex_label(cand) == v_q_label) << ' ' << used_data[cand] << '\\n';"""),
    ]:
        source = builder.replace_once(source, needle, needle + "\n" + extra)
    return source


if __name__ == "__main__":
    builder.trace = trace
    builder.main()
