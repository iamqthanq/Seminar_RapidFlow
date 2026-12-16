#include "rapidflow_apx/query_orbit_plan.h"
#include "rapidflow_apx/streaming_engine.h"

#include <charconv>
#include <cstdlib>
#include <iostream>
#include <limits>
#include <numeric>
#include <set>
#include <sstream>
#include <string_view>

using namespace rapidflow_apx;

#ifdef APX_ORBIT_TEST_ACCESS
namespace rapidflow_apx {
struct QueryOrbitTestAccess {
    static void set_count(QueryOrbitPlan& plan, size_t count) { plan.automorphisms_ = count; }
};
}
#endif

namespace {

void check(bool ok, const std::string& name) {
    if (!ok) throw std::runtime_error(name);
}

void pass(std::string_view group, std::string_view label) {
    std::cout << group << ',' << label << ",PASS\n";
}

ApxQueryPlan make_plan(std::vector<uint32_t> labels, const std::vector<QueryEdge>& edges,
                       std::vector<uint32_t> order = {}, uint32_t k = 0) {
    if (order.empty()) {
        order.resize(labels.size());
        std::iota(order.begin(), order.end(), 0);
    }
    ApxQueryPlan plan;
    plan.build(labels.size(), labels, edges, order, k);
    return plan;
}

const std::vector<QueryEdge> c4{{0,1,0}, {1,2,0}, {2,3,0}, {0,3,0}};
const std::vector<QueryEdge> diamond{{0,1,0}, {1,2,0}, {2,3,0}, {0,3,0}, {0,2,0}};
const std::vector<QueryEdge> k4{{0,1,0}, {0,2,0}, {0,3,0}, {1,2,0}, {1,3,0}, {2,3,0}};

QueryOrbitResult complete(const ApxQueryPlan& query, const OrbitLimits& limits = {}) {
    auto result = build_query_orbit_plan(query, true, limits);
    check(result.report.status == OrbitStatus::COMPLETE && result.plan.has_value(), "expected complete");
    return result;
}

bool is_fallback(const QueryOrbitResult& result, OrbitCap cap) {
    return result.report.status == OrbitStatus::FALLBACK_CAP && result.report.cap == cap && !result.plan;
}

void dump_report(const OrbitReport& r) {
    std::cerr << "report " << static_cast<int>(r.status) << ' ' << static_cast<int>(r.stage)
              << ' ' << static_cast<int>(r.cap) << ' ' << r.assignments << ' ' << r.automorphisms
              << ' ' << r.pair_checks << ' ' << r.anchor_images << ' ' << r.work << ' ' << r.peak_bytes << '\n';
}

void verify_caps() {
    const auto query = make_plan({0,0,0,0}, k4);
    const auto baseline = complete(query);
    check(verify_query_orbit_plan(query, *baseline.plan).status == OrbitStatus::COMPLETE, "standalone certify");
    dump_report(baseline.report);
    struct Limit {
        const char* name;
        size_t OrbitLimits::*limit;
        size_t OrbitReport::*report;
        OrbitCap cap;
    };
    const Limit limits[] = {
        {"assignments", &OrbitLimits::assignments, &OrbitReport::assignments, OrbitCap::ASSIGNMENTS},
        {"automorphisms", &OrbitLimits::automorphisms, &OrbitReport::automorphisms, OrbitCap::AUTOMORPHISMS},
        {"pair_checks", &OrbitLimits::pair_checks, &OrbitReport::pair_checks, OrbitCap::PAIR_CHECKS},
        {"anchor_images", &OrbitLimits::anchor_images, &OrbitReport::anchor_images, OrbitCap::ANCHOR_IMAGES},
        {"work", &OrbitLimits::work, &OrbitReport::work, OrbitCap::WORK},
        {"bytes", &OrbitLimits::bytes, &OrbitReport::peak_bytes, OrbitCap::BYTES},
    };
    for (const auto& field : limits) {
        OrbitLimits cap;
        cap.*field.limit = baseline.report.*field.report;
        const auto exact = complete(query, cap);
        check(exact.report.*field.report == cap.*field.limit, field.name);
        pass("cap_exact", field.name);
        --(cap.*field.limit);
        const auto exceeded = build_query_orbit_plan(query, true, cap);
        dump_report(exceeded.report);
        check(is_fallback(exceeded, field.cap), field.name);
        pass("cap_exceeded_by_one", field.name);
        cap.*field.limit = 0;
        check(is_fallback(build_query_orbit_plan(query, true, cap), field.cap), field.name);
        pass("cap_zero", field.name);
    }
#ifdef APX_ORBIT_TEST_ACCESS
    for (auto [stage, name] : {std::pair{OrbitStage::ENUMERATION, "enumeration"},
                              {OrbitStage::PARTITION, "partition"},
                              {OrbitStage::WITNESSES, "witnesses"},
                              {OrbitStage::CERTIFICATE, "certificate"}}) {
        orbit_test::fail_next_allocation_at(stage);
        const auto failure = build_query_orbit_plan(query, true);
        dump_report(failure.report);
        check(failure.report.status == OrbitStatus::FALLBACK_OPTIONAL_ALLOCATION &&
              failure.report.stage == stage && !failure.plan, name);
        check(complete(query).plan->automorphism_count() == 24, "retry after allocation failure");
        pass("allocation_and_retry", name);

        OrbitLimits cap;
        cap.work = failure.report.work - 1;
        const auto bounded = build_query_orbit_plan(query, true, cap);
        check(is_fallback(bounded, OrbitCap::WORK) && bounded.report.stage == stage, name);
        pass("stage_work_fallback", name);
    }

    orbit_test::fail_next_allocation_at(OrbitStage::QUERY);
#endif
    auto disabled = build_query_orbit_plan(query);
    check(disabled.report.status == OrbitStatus::DISABLED && !disabled.plan &&
          disabled.report.work == 0 && disabled.report.peak_bytes == 0, "disabled");
#ifdef APX_ORBIT_TEST_ACCESS
    check(build_query_orbit_plan(query, true).report.status == OrbitStatus::FALLBACK_OPTIONAL_ALLOCATION,
          "disabled did not consume pending allocation fault");
#endif
    pass("fallback", "disabled_no_work_or_allocation");

    std::vector<QueryEdge> clique;
    for (uint32_t u = 0; u < 8; ++u) for (uint32_t v = u + 1; v < 8; ++v) clique.push_back({u,v,0});
    const auto symmetry = build_query_orbit_plan(make_plan(std::vector<uint32_t>(8), clique), true);
    check(is_fallback(symmetry, OrbitCap::AUTOMORPHISMS) || is_fallback(symmetry, OrbitCap::ASSIGNMENTS),
          "clique fallback");
    dump_report(symmetry.report);
    pass("fallback", "high_symmetry_clique");

#ifdef APX_ORBIT_TEST_ACCESS
    using orbit_test::checked_product;
    check(checked_product(std::numeric_limits<size_t>::max(), 1) == std::numeric_limits<size_t>::max(),
          "exact safe multiplication");
    bool overflow = false;
    try {
        checked_product(std::numeric_limits<size_t>::max(), 2);
    } catch (const std::overflow_error&) {
        overflow = true;
    }
    check(overflow && checked_product(0, std::numeric_limits<size_t>::max()) == 0, "checked multiplication");
    pass("cap", "checked_size_overflow");

#endif

    const size_t max_n = OrbitLimits::max_query_vertices;
    std::vector<uint32_t> labels(max_n);
    std::iota(labels.begin(), labels.end(), 0);
    std::vector<QueryEdge> path;
    for (uint32_t u = 1; u < max_n; ++u) path.push_back({u-1,u,0});
    const auto path_query = make_plan(labels, path);
    const auto max_query = complete(path_query);
    check(max_query.plan->vertex_count() == max_n && max_query.plan->anchor_count() == 2 * (max_n - 1)
          && max_query.plan->automorphism_count() == 1, "query size boundary");
    const auto& metadata = *max_query.plan;
    for (size_t i = 0; i < metadata.anchor_count(); ++i) {
        const auto& a = metadata.anchors()[i];
        const uint32_t u = (i+1) / 2;
        const uint32_t v = i % 2 == 0 ? u + 1 : u - 1;
        check(a.source == u && a.target == v && a.edge_index == std::min(u, v) &&
              metadata.representatives()[i] == i, "P256 exact directed singleton coverage");
    }
    check(max_query.report.pair_checks == max_n * (max_n - 1), "P256 pair accounting");
    const auto verified = verify_query_orbit_plan(path_query, metadata);
    check(verified.status == OrbitStatus::COMPLETE && verified.pair_checks == 0, "P256 standalone identities");
    std::cerr << "P256_DEFAULT ";
    dump_report(max_query.report);
    std::cerr << "P256_VERIFY ";
    dump_report(verified);
    pass("cap", "native_max_query");

    labels.push_back(max_n);
    path.push_back({max_n-1, max_n, 0});
    check(is_fallback(build_query_orbit_plan(make_plan(labels, path), true), OrbitCap::QUERY_VERTICES),
          "native max query plus one");
    pass("cap", "native_max_query_plus_one");
}

void verify_move_state() {
    const auto q = make_plan({0,0,0,0}, k4, {}, 2);
    const auto empty = [&](const QueryOrbitPlan& p) {
        check(p.vertex_count() == 0 && p.anchor_count() == 0 && p.automorphism_count() == 0,
              "moved-from counts");
        check(!p.anchors() && !p.representatives() && !p.by_orbit() && !p.by_label_triple(),
              "moved-from views");
        check(p.label_range({0,0,0}) == std::make_pair(size_t{0}, size_t{0}), "moved-from range");
        for (auto get : {&QueryOrbitPlan::forward, &QueryOrbitPlan::inverse}) {
            bool rejected = false;
            try { (p.*get)(0); } catch (const std::out_of_range&) { rejected = true; }
            check(rejected, "moved-from witness access");
        }
        check(verify_query_orbit_plan(q, p).status == OrbitStatus::INTEGRITY_FAILURE,
              "moved-from certificate");
    };
    auto source = complete(q);
    QueryOrbitResult result(std::move(source));
    check(source.plan && !source.usable_plan() && result.usable_plan(), "result move");
    empty(*source.plan);
    pass("move", "result_move");

    QueryOrbitPlan plan(std::move(*result.plan));
    check(result.plan && !result.usable_plan(), "optional contents extracted");
    empty(*result.plan);
    check(verify_query_orbit_plan(q, plan).status == OrbitStatus::COMPLETE, "direct move destination");
    pass("move", "optional_extraction_and_direct_move");

    QueryOrbitPlan destination(std::move(plan));
    empty(plan);
    QueryOrbitPlan empty_destination(std::move(plan));
    empty(empty_destination);
    empty(plan);
    check(destination.vertex_count() == 4 && destination.anchor_count() == 12 &&
          destination.automorphism_count() == 24 &&
          verify_query_orbit_plan(q, destination).status == OrbitStatus::COMPLETE, "repeated move destination");
    pass("move", "repeated_valid_and_empty_moves");
}

#ifdef APX_ORBIT_TEST_ACCESS
template<class Mutation>
void corrupt(const ApxQueryPlan& query, const char* name, Mutation mutate) {
    auto result = complete(query);
    // Plan storage is owned and non-const. Only this isolated target deliberately corrupts it.
    mutate(*result.plan);
    check(verify_query_orbit_plan(query, *result.plan).status == OrbitStatus::INTEGRITY_FAILURE, name);
    check(complete(query).plan.has_value(), "retry after certificate failure");
    pass("negative", name);
}

void put_witness(const QueryOrbitPlan& p, size_t member, const std::vector<uint16_t>& permutation) {
    auto* forward = const_cast<uint16_t*>(p.forward(member));
    auto* inverse = const_cast<uint16_t*>(p.inverse(member));
    for (size_t u = 0; u < permutation.size(); ++u) {
        forward[u] = permutation[u];
        inverse[permutation[u]] = u;
    }
}

// Each mutation changes exactly one semantic invariant of a nonrepresentative witness.
void check_semantic_witness(const ApxQueryPlan& query, const char* name, size_t member,
                            size_t representative, std::pair<uint32_t, uint32_t> rep_anchor,
                            std::pair<uint32_t, uint32_t> member_anchor,
                            const std::vector<uint16_t>& permutation,
                            bool vertex_labels, bool edge_labels, bool adjacency) {
    const auto precondition = [&](bool ok, const char* detail) {
        check(ok, std::string(name) + " precondition: " + detail);
    };
    auto result = complete(query);
    auto& plan = *result.plan;
    precondition(verify_query_orbit_plan(query, plan).status == OrbitStatus::COMPLETE, "original certificate");
    precondition(member < plan.anchor_count() && plan.representatives()[member] == representative &&
                 representative < member, "nonrepresentative member");
    const auto& a = plan.anchors()[representative];
    const auto& b = plan.anchors()[member];
    precondition(std::make_pair(a.source, a.target) == rep_anchor &&
                 std::make_pair(b.source, b.target) == member_anchor, "canonical anchors");

    const size_t n = query.get_vertices_count();
    const std::set<uint16_t> images(permutation.begin(), permutation.end());
    precondition(permutation.size() == n && images.size() == n && *images.rbegin() < n, "bijection");
    precondition(permutation[a.source] == b.source && permutation[a.target] == b.target &&
                 a.labels == b.labels, "oriented anchor image and LabelTriple");

    const auto relation = [&](uint32_t u, uint32_t v) -> std::optional<uint32_t> {
        for (const auto& edge : query.get_edges()) {
            if ((edge.u == u && edge.v == v) || (edge.u == v && edge.v == u)) return edge.label;
        }
        return std::nullopt;
    };
    bool vertex_ok = true, edge_ok = true, adjacency_ok = true;
    for (size_t u = 0; u < n; ++u) {
        vertex_ok &= query.get_vertex_label(u) == query.get_vertex_label(permutation[u]);
        for (size_t v = 0; v < u; ++v) {
            const auto original = relation(u, v), image = relation(permutation[u], permutation[v]);
            adjacency_ok &= original.has_value() == image.has_value();
            if (original && image) edge_ok &= *original == *image;
        }
    }
    precondition(vertex_ok == vertex_labels && edge_ok == edge_labels && adjacency_ok == adjacency,
                 "only the intended semantic relation is violated");
    put_witness(plan, member, permutation);
    const auto* forward = plan.forward(member);
    const auto* inverse = plan.inverse(member);
    for (size_t u = 0; u < n; ++u) {
        precondition(forward[u] == permutation[u] && inverse[u] < n &&
                     inverse[forward[u]] == u && forward[inverse[u]] == u, "stored forward and inverse");
    }
    const auto status = verify_query_orbit_plan(query, plan).status;
    check(status == OrbitStatus::INTEGRITY_FAILURE, std::string(name) +
          ": expected INTEGRITY_FAILURE, got status " + std::to_string(static_cast<int>(status)));
    check(complete(query).plan.has_value(), "retry after certificate failure");
    pass("negative", name);
}

void verify_semantic_witnesses() {
    check_semantic_witness(make_plan({0,0,1,1}, k4), "wrong_vertex_label",
                           2, 1, {0,2}, {0,3}, {0,2,3,1}, false, true, true);
    auto colored = k4;
    colored.back().label = 1;
    check_semantic_witness(make_plan({0,0,0,0}, colored), "wrong_edge_label",
                           2, 1, {0,2}, {0,3}, {0,2,3,1}, true, false, true);
    check_semantic_witness(make_plan({0,0,0,0}, c4), "edge_nonedge_mismatch",
                           1, 0, {0,1}, {0,3}, {0,3,1,2}, true, true, false);
}

void verify_certificate() {
    const auto query = make_plan({0,0,0,0}, k4);
    for (const auto& [count, name] : {std::pair{0u, "count_zero"}, {1u, "count_one_for_k4"},
                                     {11u, "count_one_below_block"}}) {
        corrupt(query, name, [&](auto& p) { QueryOrbitTestAccess::set_count(p, count); });
    }
    corrupt(query, "nonidentity_representative_inverse", [](auto& p) {
        auto* inv = const_cast<uint16_t*>(p.inverse(0));
        std::swap(inv[2], inv[3]);
    });
    corrupt(query, "nonbijective", [](auto& p) { const_cast<uint16_t*>(p.forward(1))[0] = p.forward(1)[1]; });
    corrupt(query, "out_of_range", [](auto& p) { const_cast<uint16_t*>(p.forward(1))[0] = 4; });
    corrupt(query, "wrong_inverse", [](auto& p) { const_cast<uint16_t*>(p.inverse(1))[0] = p.inverse(1)[1]; });
    corrupt(query, "inverse_out_of_range", [](auto& p) { const_cast<uint16_t*>(p.inverse(1))[0] = 4; });
    corrupt(query, "missing_directed_member", [](auto& p) {
        const_cast<uint32_t*>(p.by_orbit())[p.anchor_count()-1] = p.anchor_count();
    });
    corrupt(query, "duplicate_directed_member", [](auto& p) { const_cast<uint32_t*>(p.by_orbit())[1] = p.by_orbit()[0]; });
    corrupt(query, "invalid_edge_index", [](auto& p) { const_cast<DirectedAnchor*>(p.anchors())[0].edge_index = 999; });
    corrupt(query, "incorrect_orientation", [](auto& p) {
        auto& a = const_cast<DirectedAnchor*>(p.anchors())[0];
        std::swap(a.source, a.target);
    });
    corrupt(query, "invalid_representative", [](auto& p) { const_cast<uint32_t*>(p.representatives())[0] = 1; });
    corrupt(query, "nonidentity_representative", [](auto& p) { put_witness(p, 0, {0,1,3,2}); });
    corrupt(query, "wrong_label_triple", [](auto& p) { ++const_cast<DirectedAnchor*>(p.anchors())[0].labels.edge_label; });
    corrupt(query, "duplicate_triple_entry", [](auto& p) { const_cast<uint32_t*>(p.by_label_triple())[1] = p.by_label_triple()[0]; });
    corrupt(query, "wrong_anchor_image", [](auto& p) { put_witness(p, 1, {0,1,2,3}); });
    verify_semantic_witnesses();
    auto colored = k4;
    colored.back().label = 1;
    corrupt(make_plan({0,0,0,0}, diamond), "invalid_same_triple_orbit_merge", [](auto& p) {
        auto* reps = const_cast<uint32_t*>(p.representatives());
        const uint32_t other = reps[1];
        check(other != 0, "diamond mutation crosses orbit");
        for (size_t i = 0; i < p.anchor_count(); ++i) if (reps[i] == other) reps[i] = 0;
        auto* order = const_cast<uint32_t*>(p.by_orbit());
        std::sort(order, order + p.anchor_count(), [&](auto a, auto b) {
            return std::tie(reps[a], a) < std::tie(reps[b], b);
        });
    });
    for (auto malformed : {std::vector<uint32_t>{0,1,2}, {0,1,2,9}, {0,1,2,2}}) {
        const auto bad = make_plan({0,0,0,0}, k4, malformed);
        const auto result = build_query_orbit_plan(bad, true);
        check(result.report.status == OrbitStatus::INTEGRITY_FAILURE && !result.plan, "invalid canonical order");
        pass("negative", malformed.size() != 4 ? "short_canonical_order" :
             malformed.back() == 9 ? "out_of_range_canonical_order" : "duplicate_canonical_order");
    }
    // Safety certification does not prove maximality: a valid split has
    // correct witnesses but differs from the full-group orbit oracle.
    auto split = complete(query);
    const size_t count = split.plan->anchor_count();
    auto* reps = const_cast<uint32_t*>(split.plan->representatives());
    auto* order = const_cast<uint32_t*>(split.plan->by_orbit());
    for (size_t i = 2; i < count; ++i) {
        reps[i] = order[i] = i;
        put_witness(*split.plan, i, {0,1,2,3});
    }
    // A safety-certified block does not have to divide the reported count.
    QueryOrbitTestAccess::set_count(*split.plan, 25);
    check(verify_query_orbit_plan(query, *split.plan).status == OrbitStatus::COMPLETE &&
          split.plan->representatives()[2] != complete(query).plan->representatives()[2],
          "certificate verifies a safe but non-maximal split");
    pass("certificate_scope", "valid_split_not_a_full_group_certificate");

    auto rebuilt = query;
    const auto existing = complete(rebuilt);
    rebuilt.build(4, {0,0,0,0}, k4, {1,0,2,3}, 0);
    check(verify_query_orbit_plan(rebuilt, *existing.plan).status == OrbitStatus::INTEGRITY_FAILURE, "stale canonical plan");
    rebuilt.build(4, {0,0,0,0}, colored, {0,1,2,3}, 0);
    check(verify_query_orbit_plan(rebuilt, *existing.plan).status == OrbitStatus::INTEGRITY_FAILURE, "stale labeled plan");
    pass("negative", "stale_query_rebuild");
    pass("fallback", "retry_after_certificate_and_query_errors");
}

#endif

void check_legacy_domain(const ApxQueryPlan& query) {
    using Entry = std::tuple<uint32_t, uint32_t, uint32_t, uint32_t, uint32_t>;
    std::multiset<Entry> expected, legacy;
    const auto plan = complete(query);
    OrbitLimits caps;
    caps.automorphisms = 0;
    check(is_fallback(build_query_orbit_plan(query, true, caps), OrbitCap::AUTOMORPHISMS), "coverage fallback");
    for (size_t i = 0; i < plan.plan->anchor_count(); ++i) {
        const auto& a = plan.plan->anchors()[i];
        expected.emplace(a.labels.source_label, a.labels.edge_label, a.labels.target_label, a.source, a.target);
    }
    std::set<uint32_t> edge_labels;
    for (const auto& edge : query.get_edges()) edge_labels.insert(edge.label);
    for (uint32_t label : edge_labels) {
        for (uint32_t i : query.get_edges_with_label(label)) {
            const auto& e = query.get_edge(i);
            const uint32_t a = query.get_vertex_label(e.u), b = query.get_vertex_label(e.v);
            legacy.emplace(a, label, b, e.u, e.v);
            legacy.emplace(b, label, a, e.v, e.u);
        }
    }
    check(legacy == expected, "legacy complete directed coverage by triple");
    for (const auto& [src, label, dst, a, b] : legacy) {
        const LabelTriple triple{src, label, dst};
        const auto [begin, end] = plan.plan->label_range(triple);
        const auto tally = std::count_if(legacy.begin(), legacy.end(), [&](const Entry& row) {
            return std::get<0>(row) == src && std::get<1>(row) == label && std::get<2>(row) == dst;
        });
        check(end - begin == static_cast<size_t>(tally), "label bucket cardinality");
        for (size_t i = begin; i < end; ++i) {
            check(plan.plan->anchors()[plan.plan->by_label_triple()[i]].labels == triple, "label bucket membership");
        }
    }
    const auto [first, last] = plan.plan->label_range({999,999,999});
    check(first == last, "absent triple lookup");
}

std::string inert_trace(const ApxQueryPlan& query, int metadata_mode) {
    ApxTypedCodec codec;
    ApxAuthoritativeGraph graph;
    for (int64_t i = 0; i < 4; ++i) codec.intern_data_vertex(i);
    const auto label = TypedLabel::from_int(0);
    codec.intern_vertex_label(label);
    codec.intern_edge_label(label);
    graph.load_baseline({{0,0},{1,0},{2,0},{3,0}}, {{0,1,0},{1,2,0},{2,3,0}});
    ApxTupleSink sink(codec, query.get_canonical_order());
    OrbitLimits limits;
    if (metadata_mode == 2) limits.assignments = 0;
    const auto plan = build_query_orbit_plan(query, metadata_mode != 0, limits);
    if (metadata_mode == 1) check(plan.report.status == OrbitStatus::COMPLETE && plan.plan, "inert complete");
    if (metadata_mode == 2) check(is_fallback(plan, OrbitCap::ASSIGNMENTS), "inert fallback");
    ApxStreamingEngine engine(graph, codec, sink, query);
    const UpdateOperation steps[] = {{UpdateOp::INSERT,0,3,label}, {UpdateOp::INSERT,0,3,label},
                                     {UpdateOp::DELETE,0,3,label}, {UpdateOp::INSERT,0,3,label}};
    std::ostringstream out;
    for (size_t i = 0; i < std::size(steps); ++i) {
        if (i == 3) engine.get_tx_manager().set_fault_injection(ApxTransactionManager::FaultPoint::AFTER_MUTATION);
        const auto step = engine.execute_step(steps[i], i + 1);
        const StepStatus expected[] = {StepStatus::SUCCESS, StepStatus::PREVALIDATION_FAILED,
                                       StepStatus::SUCCESS, StepStatus::FAULT_INJECTED};
        check(step.status == expected[i] && step.committed == (i == 0 || i == 2), "inert step lifecycle");
        if (i == 0) check(!step.entered_tuples.empty(), "inert entered");
        if (i == 2) check(!step.exited_tuples.empty(), "inert exited");
        out << step.committed << ' ' << static_cast<int>(step.status) << ' ' << step.error_message << '\n';
        for (const auto* list : {&step.entered_tuples, &step.exited_tuples}) {
            out << list->size() << ':';
            for (const auto& tuple : *list) {
                for (auto v : tuple) out << v << ' ';
                out << '/';
            }
            out << '\n';
        }
        const auto& c = step.step_counters;
        out << c.work_units << ' ' << c.anchors_started << ' ' << c.dfs_states << ' '
            << c.candidate_evaluations << ' ' << c.raw_emissions << ' ' << c.committed_emissions << '\n';
        for (uint32_t u = 0; u < 4; ++u) for (auto v : graph.get_neighbors(u)) out << u << ':' << v << ' ';
        out << '\n';
    }
    return out.str();
}

constexpr std::string_view hex_digits = "0123456789abcdef";

TypedLabel input_label(const std::string& token) {
    check(!token.empty(), "typed label token");
    if (token.front() == 'i') {
        int64_t value = 0;
        const auto end = token.data() + token.size();
        const auto [next, error] = std::from_chars(token.data() + 1, end, value);
        check(next == end && error == std::errc{}, "integer label token");
        return TypedLabel::from_int(value);
    }
    check(token.front() == 's' && token.size() % 2 == 1, "string label token");
    std::string text;
    for (size_t i = 1; i < token.size(); i += 2) {
        const auto a = hex_digits.find(token[i]), b = hex_digits.find(token[i + 1]);
        check(a != std::string_view::npos && b != std::string_view::npos, "string label hex");
        text.push_back(static_cast<char>(16 * a + b));
    }
    return TypedLabel::from_string(text);
}

std::string output_label(const TypedLabel& label) {
    if (label.type == LabelType::INT64) return "i" + std::to_string(label.int_val);
    std::string result = "s";
    for (unsigned char byte : label.str_val) {
        result += hex_digits[byte >> 4];
        result += hex_digits[byte & 15];
    }
    return result;
}

void dump_plan() {
    size_t n = 0, m = 0;
    uint32_t k = 0;
    check(static_cast<bool>(std::cin >> n >> m >> k), "query header");
    check(n >= 2 && n <= 6 && m <= n * (n - 1) / 2, "tiny oracle query");
    ApxTypedCodec codec;
    std::vector<uint32_t> labels;
    std::vector<QueryEdge> edges;
    for (size_t i = 0; i < n; ++i) {
        int64_t ext = 0;
        std::string label;
        check(static_cast<bool>(std::cin >> ext >> label) && !codec.has_query_vertex(ext), "vertex declaration");
        codec.intern_query_vertex(ext);
        labels.push_back(codec.intern_vertex_label(input_label(label)));
    }
    for (size_t i = 0; i < m; ++i) {
        int64_t u = 0, v = 0;
        std::string label;
        check(static_cast<bool>(std::cin >> u >> v >> label), "edge declaration");
        edges.push_back({codec.get_query_vertex(u), codec.get_query_vertex(v),
                         codec.intern_edge_label(input_label(label))});
    }
    const auto q = make_plan(labels, edges, codec.get_query_canonical_order(), k);
    const auto result = complete(q);
    const auto& p = *result.plan;
    check(verify_query_orbit_plan(q, p).status == OrbitStatus::COMPLETE, "oracle plan certificate");
    dump_report(result.report);
    std::cout << p.automorphism_count() << ' ' << q.get_lambda() << ' ' << p.anchor_count() << '\n';
    for (size_t i = 0; i < p.anchor_count(); ++i) {
        const auto& a = p.anchors()[i];
        const auto decode = [&](uint32_t v) { return codec.decode_query_vertex(v); };
        std::cout << a.edge_index << ' ' << decode(a.source) << ' ' << decode(a.target) << ' '
                  << output_label(codec.decode_vertex_label(a.labels.source_label)) << ' '
                  << output_label(codec.decode_edge_label(a.labels.edge_label)) << ' '
                  << output_label(codec.decode_vertex_label(a.labels.target_label)) << ' '
                  << p.representatives()[i] << ' ' << p.by_orbit()[i] << ' ' << p.by_label_triple()[i]
                  << ' ' << a.labels.source_label << ' ' << a.labels.edge_label << ' ' << a.labels.target_label;
        for (const auto* permutation : {p.forward(i), p.inverse(i)}) {
            for (auto v : q.get_canonical_order()) std::cout << ' ' << decode(permutation[v]);
        }
        std::cout << '\n';
    }
}

} // namespace

int main(int argc, char** argv) {
    try {
        if (argc == 2 && std::string_view(argv[1]) == "--dump") {
            dump_plan();
            return EXIT_SUCCESS;
        }
        if (argc == 2 && std::string_view(argv[1]) == "--inert-off") {
            std::cerr << inert_trace(make_plan({0,0,0,0}, c4), 0);
            return EXIT_SUCCESS;
        }
        const bool metadata_only = argc == 2 && std::string_view(argv[1]) == "--metadata-only";
        check(argc == 1 || metadata_only, "unknown test mode");
        verify_caps();
        verify_move_state();
#ifdef APX_ORBIT_TEST_ACCESS
        verify_certificate();
#endif
        check_legacy_domain(make_plan({0,0,0,0}, diamond));
        pass("fallback", "equal_labels_same_triple_different_orbits");
        check_legacy_domain(make_plan({0,1,0,1}, diamond));
        pass("fallback", "unequal_endpoint_labels");
        if (metadata_only) return EXIT_SUCCESS;
        const auto q = make_plan({0,0,0,0}, c4);
        const auto trace = inert_trace(q, 0);
        check(inert_trace(q, 1) == trace, "inert complete trace");
        pass("inert", "complete");
        check(inert_trace(q, 2) == trace, "inert fallback trace");
        pass("inert", "fallback");
        std::cerr << "inert_trace\n" << trace;
        return EXIT_SUCCESS;
    } catch (const std::exception& error) {
        std::cerr << "FAIL " << error.what() << '\n';
        return EXIT_FAILURE;
    }
}
