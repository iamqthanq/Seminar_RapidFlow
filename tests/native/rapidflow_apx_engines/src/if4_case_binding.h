#ifndef RAPIDFLOW_APX_IF4_CASE_BINDING_H
#define RAPIDFLOW_APX_IF4_CASE_BINDING_H

#include "native_input.h"

#include <algorithm>
#include <array>
#include <fstream>
#include <iterator>

namespace rapidflow_apx::if4_binding {

inline void number(std::string& out, uint64_t value) {
    for (unsigned i = 0; i < 8; ++i) {
        out.push_back(static_cast<char>(value & 255u));
        value >>= 8;
    }
}

inline void label(std::string& out, const TypedLabel& value) {
    if (value.type == LabelType::INT64) {
        out.push_back('i');
        number(out, value.int_val);
    } else {
        out.push_back('s');
        number(out, value.str_val.size());
        out += value.str_val;
    }
}

using Vertex = std::pair<int64_t, TypedLabel>;
using Edge = std::tuple<int64_t, int64_t, TypedLabel>;

inline std::string graph_bytes(std::vector<Vertex> vertices, std::vector<Edge> edges) {
    std::sort(vertices.begin(), vertices.end());
    for (auto& edge : edges)
        if (std::get<1>(edge) < std::get<0>(edge)) std::swap(std::get<0>(edge), std::get<1>(edge));
    std::sort(edges.begin(), edges.end());
    std::string out = "IF4G1";
    number(out, vertices.size());
    for (const auto& [id, value] : vertices) {
        number(out, id);
        label(out, value);
    }
    number(out, edges.size());
    for (const auto& [u, v, value] : edges) {
        number(out, u);
        number(out, v);
        label(out, value);
    }
    return out;
}

inline bool topology_matches(std::string_view query, const ApxQueryPlan& plan) {
    if (query != "k4" && query != "diamond") return false;
    if (plan.get_vertices_count() != 4) return false;
    // The query plan has already validated simple undirected structure.
    std::array<unsigned, 4> degrees{};
    for (const auto& edge : plan.get_edges()) {
        ++degrees.at(edge.u);
        ++degrees.at(edge.v);
    }
    std::sort(degrees.begin(), degrees.end());
    return query == "k4" ? degrees == std::array<unsigned, 4>{3, 3, 3, 3}
                         : degrees == std::array<unsigned, 4>{2, 2, 3, 3};
}

inline std::string read_binding(const std::string& path) {
    std::ifstream stream(path, std::ios::binary);
    std::array<char, 8193> bytes{};
    stream.read(bytes.data(), bytes.size());
    if (stream.bad() || !stream.eof() || stream.gcount() == 0)
        throw NativeCliConflictException("IF4_BINDING_FILE");
    return std::string(bytes.data(), static_cast<size_t>(stream.gcount()));
}

} // namespace rapidflow_apx::if4_binding

#endif
