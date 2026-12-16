#include "rapidflow_apx/m2_event_engine.h"
#include "rapidflow_apx/residual_nlf_state.h"
#include <array>
#include <optional>

namespace rapidflow_apx {

namespace {
inline bool static_nlf_allows(
    const ApxQuerySignatures& signatures,
    const ApxNlfIndex& index,
    uint32_t query_vertex,
    uint32_t data_vertex,
    uint32_t k,
    EngineCounters& counters
) noexcept {
    const auto& reqs = signatures.get_vertex_requirements(query_vertex);
    uint64_t total_deficit = 0;
    const uint64_t k_budget = static_cast<uint64_t>(k);

    for (const auto& req : reqs) {
        counters.nlf_signature_lookups++;
        NlfCount available = index.count_unchecked(data_vertex, req.sig_id);
        NlfCount local_deficit = ApxNlfIndex::compute_static_deficit(req.required_count, available);

        if (local_deficit > k_budget - total_deficit) {
            return false; // PRUNE
        }
        total_deficit += local_deficit;
    }
    return true; // KEEP
}
bool residual_candidate_allows(
    const ApxResidualMissingState& residual,
    const ApxQuerySignatures& signatures,
    const ApxNlfIndex& index,
    uint32_t query_vertex,
    uint32_t data_vertex,
    uint32_t k,
    uint32_t missing_count,
    EngineCounters& counters,
    bool is_anchor
) {
    ++counters.nlf_residual_checks;
    if (is_anchor) {
        ++counters.nlf_anchor_checks;
        ++counters.nlf_residual_anchor_checks;
    }
    const bool allowed = residual.allows(signatures, index, query_vertex, data_vertex, k, missing_count, counters);
    if (!allowed) {
        ++counters.nlf_residual_pruned;
        if (is_anchor) {
            ++counters.nlf_anchor_pruned;
            ++counters.nlf_residual_anchor_pruned;
        }
    }
    return allowed;
}
} // namespace

#ifdef APX_RESIDUAL_TEST_TRACE
#define APX_TRACE_RESIDUAL(point, count, edge, q, d, allowed) \
    do { \
        if (residual && residual_observer_) { \
            residual_observer_({ResidualTracePoint::point, mapping, used_data, status, *residual, count, edge, q, d, allowed}); \
        } \
    } while (false)
#else
#define APX_TRACE_RESIDUAL(point, count, edge, q, d, allowed) ((void)0)
#endif

#ifdef APX_NEIGHBOR_TEST_TRACE
#define APX_TRACE_NEIGHBOR(point, d, a, m, edge, candidate, neighbors, before) \
    do { \
        if (neighbor_observer_) { \
            neighbor_observer_({NeighborTracePoint::point, d, a, m, edge, candidate, mapping, status, \
                                neighbors, before, pool ? pool->size() : 0}); \
        } \
    } while (false)
#else
#define APX_TRACE_NEIGHBOR(point, d, a, m, edge, candidate, neighbors, before) ((void)0)
#endif

void FcmWork::charge(uint64_t units) {
    if (charged > limit || units > limit - charged) {
        exhausted = true;
        throw WorkBudgetExceededException("FCM_WORK_BUDGET_EXCEEDED");
    }
    charged += units;
}

void FcmTotals::accumulate(const FcmWork& step) noexcept {
    charged += step.charged;
    reserved += step.reserved;
    applied += step.applied;
    undone += step.undone;
    unused += step.reserved - step.applied - step.undone;
    incident_records += step.incident_records;
    incident_lookups += step.incident_lookups;
    staged += step.staged;
    rejected_staged += step.rejected_staged;
    rejected += step.rejected;
    descents += step.descents;
    exhausted_steps += step.exhausted;
}

void OrderCWork::accumulate(const OrderCWork& step) noexcept {
    calls += step.calls;
    probes += step.probes;
    eligible += step.eligible;
    singletons += step.singletons;
    reads += step.reads;
    reuses += step.reuses;
    base_entries += step.base_entries;
    overlay_entries += step.overlay_entries;
    comparisons += step.comparisons;
    cleared += step.cleared;
    materializations += step.materializations;
    materialized_items += step.materialized_items;
    total_units += step.used;
    if (step.exhausted) ++exhausted_steps;
}

uint64_t OrderCScratch::accounted_bytes(uint32_t n) noexcept {
    return sizeof(OrderCScratch) + uint64_t{n} * sizeof(uint32_t);
}

OrderCScratch::OrderCScratch(uint32_t n) : size(n), degree(std::make_unique<uint32_t[]>(n)) {}

OrderCScratch::Status OrderCScratch::prepare(uint32_t n, std::unique_ptr<OrderCScratch>& destination,
                                             uint64_t max_bytes, uint64_t max_touches) {
    if (n < 2 || destination) return Status::INTEGRITY;
    if (accounted_bytes(n) > std::min(max_bytes, byte_cap) ||
        n > std::min(max_touches, init_cap)) return Status::CAP;
    try {
        destination = std::make_unique<OrderCScratch>(n);
    } catch (const std::bad_alloc&) {
        return Status::OPTIONAL_ALLOC;
    }
    return Status::COMPLETE;
}

int OrderCScratch::select(const ApxQueryPlan& query, const ApxAuthoritativeGraph& snapshot,
                          const std::vector<uint32_t>& mapping, const std::vector<EdgeCommitment>& status) {
    if (mapping.size() != size || query.get_vertices_count() != size ||
        status.size() != query.get_edges_count()) {
        throw InvariantViolationException("ORDER-C selector dimensions");
    }
    auto& accounting = work;
    ++accounting.calls;
    constexpr auto unknown_degree = std::numeric_limits<uint32_t>::max();
    const auto read = [&](uint32_t q) {
        auto& value = degree[q];
        if (value == unknown_degree) {
            accounting.charge();
            ++accounting.reads;
            value = snapshot.get_effective_degree_count_only(mapping[q], &accounting);
        } else {
            ++accounting.reuses;
        }
        return value;
    };

    int best = -1;
    uint32_t first_endpoint = 0;
    uint32_t best_degree = 0;
    bool scored = false;
    for (uint32_t j = 0; j < query.get_edges_count(); ++j) {
        accounting.charge();
        ++accounting.probes;
        if (status[j] != EdgeCommitment::UNKNOWN) continue;
        const auto& edge = query.get_edge(j);
        const bool u_mapped = mapping[edge.u] != ApxM2EventEngine::UNASSIGNED;
        if (u_mapped == (mapping[edge.v] != ApxM2EventEngine::UNASSIGNED)) continue;
        ++accounting.eligible;
        const auto endpoint = u_mapped ? edge.u : edge.v;
        if (best < 0) {
            best = static_cast<int>(j);
            first_endpoint = endpoint;
            continue;
        }
        if (!scored) {
            accounting.charge(size);
            accounting.cleared += size;
            std::fill_n(degree.get(), size, unknown_degree);
            best_degree = read(first_endpoint);
            scored = true;
        }
        const auto candidate = read(endpoint);
        accounting.charge();
        ++accounting.comparisons;
        // Original IDs are visited in ascending order, so equal scores keep the first.
        if (candidate < best_degree) {
            best = static_cast<int>(j);
            best_degree = candidate;
        }
    }
    if (best < 0) throw InvariantViolationException("M2 invariant violation: empty ORDER-C frontier");
    if (!scored) ++accounting.singletons;
    return best;
}

int OrderCScratch::select_hybrid(const ApxQueryPlan& query, const ApxAuthoritativeGraph& snapshot,
                                 const std::vector<uint32_t>& mapping,
                                 const std::vector<EdgeCommitment>& status, const uint32_t* rank,
                                 FrontierDiagnostics& diagnostics) {
    const auto edge_count = query.get_edges_count();
    if (mapping.size() != size || query.get_vertices_count() != size || status.size() != edge_count) {
        throw InvariantViolationException("ORDER-H selector dimensions");
    }
    ++work.calls;
    constexpr auto unknown_degree = std::numeric_limits<uint32_t>::max();
    int best = -1;
    uint32_t best_degree = unknown_degree;
    const auto score = [&](uint32_t id, uint32_t endpoint) {
        auto& value = degree[endpoint];
        if (value == unknown_degree) {
            work.charge();
            ++work.reads;
            value = snapshot.get_effective_degree_count_only(mapping[endpoint], &work);
        } else {
            ++work.reuses;
        }
        if (best >= 0) {
            work.charge();
            ++work.comparisons;
        }
        if (best < 0 || value < best_degree) {
            best = static_cast<int>(id);
            best_degree = value;
        }
    };
    std::array<std::pair<uint32_t, uint32_t>, 2> first;
    size_t count = 0;
    for (uint32_t i = 0; i < edge_count; ++i) {
        work.charge();
        ++work.probes;
        const auto id = rank[i];
        if (id >= edge_count) throw InvariantViolationException("ORDER-H rank edge ID");
        if (status[id] != EdgeCommitment::UNKNOWN) continue;
        const auto& edge = query.get_edge(id);
        const bool u_mapped = mapping[edge.u] != ApxM2EventEngine::UNASSIGNED;
        if (u_mapped == (mapping[edge.v] != ApxM2EventEngine::UNASSIGNED)) continue;
        const auto endpoint = u_mapped ? edge.u : edge.v;
        ++work.eligible;
        if (count < first.size()) {
            first[count++] = {id, endpoint};
            continue;
        }
        if (count++ == first.size()) {
            work.charge(size);
            work.cleared += size;
            std::fill_n(degree.get(), size, unknown_degree);
            for (const auto& [earlier_id, earlier_endpoint] : first) score(earlier_id, earlier_endpoint);
        }
        score(id, endpoint);
    }
    if (count == 0) throw InvariantViolationException("M2 invariant violation: empty ORDER-H frontier");
    if (count <= first.size()) {
        if (count == 1) ++work.singletons;
        ++diagnostics.hybrid_static_choices;
        return static_cast<int>(first[0].first);
    }
    ++diagnostics.hybrid_degree_choices;
    return best;
}

int ApxM2EventEngine::find_frontier_edge(
    const std::vector<uint32_t>& mapping,
    const std::vector<EdgeCommitment>& status,
    uint32_t missing_count,
    uint32_t assigned_count,
    const ApxQueryPlan& query_plan
) {
    uint32_t num_q = query_plan.get_vertices_count();
    uint32_t num_m = query_plan.get_edges_count();
    if (assigned_count >= num_q) {
        return -1;
    }

    int best_frontier_edge = -1;
    for (uint32_t j = 0; j < num_m; ++j) {
        if (status[j] == EdgeCommitment::UNKNOWN) {
            const auto& q_edge = query_plan.get_edge(j);
            bool u_mapped = (mapping[q_edge.u] != UNASSIGNED);
            bool v_mapped = (mapping[q_edge.v] != UNASSIGNED);
            if (u_mapped != v_mapped) {
                best_frontier_edge = static_cast<int>(j);
                break;
            }
        }
    }

    // Invariant guard: empty frontier when unmapped vertices remain and missing_count <= k
    uint32_t k = query_plan.get_k();
    if (best_frontier_edge == -1 && missing_count <= k) {
        throw InvariantViolationException(
            "M2 invariant violation: empty frontier while unmapped vertices remain and missing_count=" +
            std::to_string(missing_count) + " <= k=" + std::to_string(k) +
            ". Domain condition k < lambda(Q) required."
        );
    }
    return best_frontier_edge;
}

#ifdef APX_DM_B_TEST_ACCESS
namespace dm_b_test {
void before_member(EngineCounters&, size_t&);
void gather(const uint16_t*&, size_t);
void member_id(uint32_t&);
void range(size_t&, size_t&);
void emit(ApxTupleSink&, std::vector<uint32_t>&);
void after_emit();
}
#endif

namespace {

void orbit_require(bool valid) {
    if (!valid) throw InvariantViolationException("DM-B metadata invariant");
}

// Equivalent to QueryOrbitPlan::label_range with bounds checks on the
// stored IDs before any anchor access. Both indices are already certified
// on publication, so this remains a logarithmic lookup.
std::pair<size_t, size_t> checked_label_range(const QueryOrbitPlan& plan, const LabelTriple& labels) {
    const auto* ids = plan.by_label_triple();
    const auto* end = ids + plan.anchor_count();
    const auto key = [&](uint32_t id) -> const LabelTriple& {
        orbit_require(id < plan.anchor_count());
        return plan.anchors()[id].labels;
    };
    const auto* first = std::lower_bound(ids, end, labels,
        [&](uint32_t id, const LabelTriple& value) { return key(id) < value; });
    const auto* last = std::upper_bound(first, end, labels,
        [&](const LabelTriple& value, uint32_t id) { return value < key(id); });
    return {static_cast<size_t>(first - ids), static_cast<size_t>(last - ids)};
}

class DmBTimer {
public:
    DmBTimer(DiagnosticCounter& target, bool enabled)
        : target_(target), enabled_(enabled), start_(enabled ? ProfilingClock::now() : ProfilingTimePoint{}) {}
    ~DmBTimer() {
        if (enabled_) target_ += std::chrono::duration_cast<ProfilingNanoseconds>(
            ProfilingClock::now() - start_).count();
    }
private:
    DiagnosticCounter& target_;
    bool enabled_;
    ProfilingTimePoint start_;
};

} // namespace

void ApxM2EventEngine::emit_expansion(Expansion& orbit, const std::vector<uint32_t>& mapping,
                                     ApxTupleSink& sink, EngineCounters& counters, bool profile) {
    auto& stats = orbit.state.step;
    DmBTimer timer(stats.expansion_ns, profile);
    ++stats.leaves;
    auto n = orbit.plan.vertex_count();
    auto& scratch = orbit.state.scratch;
    orbit_require(mapping.size() == n && scratch.size() == n && orbit.begin < orbit.end &&
                  orbit.end <= orbit.plan.anchor_count());
    for (size_t pos = orbit.begin; pos < orbit.end; ++pos) {
#ifdef APX_DM_B_TEST_ACCESS
        dm_b_test::before_member(counters, n);
#endif
        if (n > (UINT64_MAX - 1) / 4) throw WorkBudgetExceededException("DM-B expansion charge overflow");
        counters.charge_work();
        ++stats.visits;
        auto member = orbit.plan.by_orbit()[pos];
#ifdef APX_DM_B_TEST_ACCESS
        dm_b_test::member_id(member);
#endif
        orbit_require(member < orbit.plan.anchor_count() &&
                      orbit.plan.representatives()[member] == orbit.representative);
        const uint16_t* inverse;
        try {
            inverse = orbit.plan.inverse(member);
        } catch (const std::out_of_range&) {
            throw InvariantViolationException("DM-B missing inverse witness");
        }
        counters.charge_work(4 * static_cast<uint64_t>(n) + 1);
#ifdef APX_DM_B_TEST_ACCESS
        dm_b_test::gather(inverse, n);
#endif
        for (size_t u = 0; u < n; ++u) {
            orbit_require(inverse[u] < n);
            scratch[u] = mapping[inverse[u]];
        }
#ifdef APX_DM_B_TEST_ACCESS
        dm_b_test::emit(sink, scratch);
#else
        sink.emit_mapping(scratch);
#endif
        ++stats.staged;
#ifdef APX_DM_B_TEST_ACCESS
        dm_b_test::after_emit();
#endif
    }
}

uint64_t ApxM2EventEngine::search_event(
    const ApxQueryPlan& query_plan,
    const ApxAuthoritativeGraph& snapshot,
    uint32_t u_upd,
    uint32_t v_upd,
    uint32_t label_upd,
    ApxTupleSink& sink,
    EngineCounters& counters,
    StepProfiling* profiler,
    NlfMode nlf_mode,
    const ApxNlfIndex* nlf_index,
    const ApxQuerySignatures* signatures,
    NeighborMode neighbor_mode
) {
    return search_event_impl(query_plan, snapshot, u_upd, v_upd, label_upd, sink, counters,
                             profiler, nlf_mode, nlf_index, signatures, neighbor_mode, nullptr);
}

uint64_t ApxM2EventEngine::search_event_impl(
    const ApxQueryPlan& query_plan,
    const ApxAuthoritativeGraph& snapshot,
    uint32_t u_upd,
    uint32_t v_upd,
    uint32_t label_upd,
    ApxTupleSink& sink,
    EngineCounters& counters,
    StepProfiling* profiler,
    NlfMode nlf_mode,
    const ApxNlfIndex* nlf_index,
    const ApxQuerySignatures* signatures,
    NeighborMode neighbor_mode, DmBState* dm_b,
    const FrontierOrder* frontier, FrontierDiagnostics* diagnostics, OrderCScratch* order_c, FcmWork* fcm
) {
    if ((neighbor_mode == NeighborMode::BUFFER || neighbor_mode == NeighborMode::MERGE) && nlf_mode != NlfMode::NONE) {
        throw EngineException("Neighbor BUFFER/MERGE requires NLF NONE");
    }
    uint32_t num_q = query_plan.get_vertices_count();
    uint32_t num_m = query_plan.get_edges_count();
    uint32_t num_d = snapshot.get_vertices_count();
    if (num_d < num_q) {
        return 0;
    }

    const QueryOrbitPlan* plan = nullptr;
    size_t lo = 0, hi = 0;
    LabelTriple triple{};
    const auto& candidate_edges = query_plan.get_edges_with_label(label_upd);
    if (dm_b) {
        DmBTimer timer(dm_b->step.dispatch_ns, profiler != nullptr);
        plan = dm_b->metadata.usable_plan();
        orbit_require(plan && plan->vertex_count() == num_q && plan->anchor_count() == 2ull * num_m &&
                      dm_b->scratch.size() == num_q && plan->anchors() && plan->by_label_triple() &&
                      plan->by_orbit() && plan->representatives());
        counters.charge_work();
        triple = {snapshot.get_vertex_label(u_upd), label_upd, snapshot.get_vertex_label(v_upd)};
        std::tie(lo, hi) = checked_label_range(*plan, triple);
        orbit_require(lo <= hi && hi <= plan->anchor_count());
        dm_b->step.compatible += hi - lo;
        if (lo == hi) return 0;
    } else if (candidate_edges.empty()) {
        return 0;
    }

    std::vector<uint32_t> mapping(num_q, UNASSIGNED);
    std::vector<bool> used_data(num_d, false);
    std::vector<EdgeCommitment> status(num_m, EdgeCommitment::UNKNOWN);
    std::optional<ApxResidualMissingState> residual_storage;
    if (nlf_mode == NlfMode::RESIDUAL) {
        if (!nlf_index || !signatures) {
            throw ResidualInvariantViolation("RESIDUAL requires the initialized NLF index and signatures");
        }
        residual_storage.emplace(query_plan, *signatures);
    }
    auto* residual = residual_storage ? &*residual_storage : nullptr;
    std::optional<ApxNeighborBufferPool> pool_storage;
    ApxNeighborBufferPool* pool = nullptr;
    if (neighbor_mode == NeighborMode::BUFFER || neighbor_mode == NeighborMode::MERGE) {
        APX_TRACE_NEIGHBOR(BEFORE_POOL, 0, 0, 0, UNASSIGNED, UNASSIGNED, nullptr, 0);
        pool = &pool_storage.emplace(num_q, query_plan.get_k());
    }
    uint64_t initial_emissions = sink.raw_emissions();

    const auto launch = [&](uint32_t edge_idx, uint32_t qa, uint32_t qb,
                            uint32_t pa, uint32_t pb, Expansion* expansion) {
        const auto* rank = frontier ? frontier->row(query_plan, edge_idx) : nullptr;
        // Initialize anchor state
        mapping[qa] = pa;
        mapping[qb] = pb;
        used_data[pa] = true;
        used_data[pb] = true;
        status[edge_idx] = EdgeCommitment::PRESENT;
        APX_TRACE_RESIDUAL(ANCHOR, 0, edge_idx, qa, pa, true);
        APX_TRACE_NEIGHBOR(ANCHOR, 0, 2, 0, edge_idx, pa, nullptr, 0);

        dfs_m2(
            mapping,
            used_data,
            status,
            0, // missing_count
            2, // assigned_count
            query_plan,
            snapshot,
            sink,
            counters,
            profiler,
            nlf_mode,
            nlf_index,
            signatures,
            residual,
            pool,
            0,
            neighbor_mode, expansion, rank, diagnostics, order_c, fcm
        );

        // Undo anchor state
        status[edge_idx] = EdgeCommitment::UNKNOWN;
        used_data[pa] = false;
        used_data[pb] = false;
        mapping[qa] = UNASSIGNED;
        mapping[qb] = UNASSIGNED;
        APX_TRACE_RESIDUAL(ANCHOR_RESTORED, 0, edge_idx, qa, pa, true);
        APX_TRACE_NEIGHBOR(ANCHOR_END, 0, 0, 0, edge_idx, pa, nullptr, 0);
    };

    if (dm_b) {
        const auto count = plan->anchor_count();
        const auto* members = plan->by_orbit();
        const auto* reps = plan->representatives();
        for (size_t pos = lo; pos < hi; ++pos) {
            uint32_t id;
            size_t begin, end;
            {
                DmBTimer timer(dm_b->step.dispatch_ns, profiler != nullptr);
                counters.charge_work();
                id = plan->by_label_triple()[pos];
                orbit_require(id < count && reps[id] < count && plan->anchors()[id].labels == triple &&
                              reps[reps[id]] == reps[id]);
                if (reps[id] != id) continue;
                counters.charge_work();
                auto key = [&](uint32_t member) {
                    orbit_require(member < count && reps[member] < count);
                    return reps[member];
                };
                const auto* first = std::lower_bound(members, members + count, id,
                    [&](uint32_t member, uint32_t value) { return key(member) < value; });
                const auto* last = std::upper_bound(first, members + count, id,
                    [&](uint32_t value, uint32_t member) { return value < key(member); });
                begin = first - members;
                end = last - members;
#ifdef APX_DM_B_TEST_ACCESS
                dm_b_test::range(begin, end);
#endif
                orbit_require(begin < end && end <= count && key(members[begin]) == id);
            }
            const auto& a = plan->anchors()[id];
            orbit_require(a.source < num_q && a.target < num_q && a.source != a.target &&
                          a.edge_index < num_m);
            const auto& edge = query_plan.get_edge(a.edge_index);
            orbit_require(((edge.u == a.source && edge.v == a.target) ||
                           (edge.v == a.source && edge.u == a.target)) &&
                          edge.label == label_upd &&
                          query_plan.get_vertex_label(a.source) == snapshot.get_vertex_label(u_upd) &&
                          query_plan.get_vertex_label(a.target) == snapshot.get_vertex_label(v_upd));
            Expansion context{*dm_b, *plan, id, begin, end};
            counters.charge_work();
            ++counters.anchors_started;
            launch(a.edge_index, a.source, a.target, u_upd, v_upd, &context);
        }
        return sink.raw_emissions() - initial_emissions;
    }

    for (uint32_t edge_idx : candidate_edges) {
        const auto& q_edge = query_plan.get_edge(edge_idx);
        uint32_t qa = q_edge.u;
        uint32_t qb = q_edge.v;

        // Try both orientations
        for (int orient = 0; orient < 2; ++orient) {
            uint32_t pa = (orient == 0) ? u_upd : v_upd;
            uint32_t pb = (orient == 0) ? v_upd : u_upd;

            counters.vertex_label_checks += 2;
            if (snapshot.get_vertex_label(pa) != query_plan.get_vertex_label(qa)) {
                continue;
            }
            if (snapshot.get_vertex_label(pb) != query_plan.get_vertex_label(qb)) {
                continue;
            }

            if (nlf_mode == NlfMode::STATIC && nlf_index && signatures) {
                counters.nlf_static_checks++;
                counters.nlf_anchor_checks++;
                if (!static_nlf_allows(*signatures, *nlf_index, qa, pa, query_plan.get_k(), counters)) {
                    counters.nlf_static_pruned++;
                    counters.nlf_anchor_pruned++;
                    continue;
                }
                counters.nlf_static_checks++;
                counters.nlf_anchor_checks++;
                if (!static_nlf_allows(*signatures, *nlf_index, qb, pb, query_plan.get_k(), counters)) {
                    counters.nlf_static_pruned++;
                    counters.nlf_anchor_pruned++;
                    continue;
                }
            } else if (residual) {
                const uint32_t k = query_plan.get_k();
                if (!residual_candidate_allows(*residual, *signatures, *nlf_index, qa, pa, k, 0, counters, true)
                    || !residual_candidate_allows(*residual, *signatures, *nlf_index, qb, pb, k, 0, counters, true)) {
                    continue;
                }
            }

            counters.anchors_started++;
            counters.charge_work();

            launch(edge_idx, qa, qb, pa, pb, nullptr);
        }
    }

    return sink.raw_emissions() - initial_emissions;
}

// Keep the candidate-local records out of the legacy recursive frame.
[[gnu::noinline]] void ApxM2EventEngine::descend_fused(
    std::vector<uint32_t>& mapping, std::vector<bool>& used_data,
    std::vector<EdgeCommitment>& status, uint32_t missing_count,
    uint32_t assigned_count, uint32_t e, uint32_t v_q, uint32_t cand,
    const ApxQueryPlan& query_plan, const ApxAuthoritativeGraph& snapshot,
    ApxTupleSink& sink, EngineCounters& counters, StepProfiling* profiler,
    size_t depth, Expansion* expansion, const uint32_t* rank,
    FrontierDiagnostics* diagnostics, OrderCScratch* order_c, FcmWork& fcm
) {
    fcm.charge(); // Initialize the used prefix and remaining deficit.
    std::array<uint32_t, FcmWork::stage_capacity> records;
    uint32_t count = 0;
    const uint32_t k = query_plan.get_k();
    if (missing_count > k || status[e] != EdgeCommitment::UNKNOWN) {
        throw InvariantViolationException("FCM invalid parent deficit or frontier");
    }
    uint32_t remaining = k - missing_count;
    const auto reject = [&] {
        ++fcm.rejected;
        fcm.rejected_staged += count;
    };

    for (const auto& incident : query_plan.get_incident_edges(v_q)) {
        fcm.charge(); // One record inspection, including validation and relation lookup if mapped.
        ++fcm.incident_records;
        const auto [other, id] = incident;
        if (id == e || mapping[other] == UNASSIGNED) continue;
        ++counters.edge_lookups;
        ++fcm.incident_lookups;
        const auto actual = snapshot.get_edge_label(cand, mapping[other]);
        const bool present = actual.exists && actual.label == query_plan.get_edge(id).label;
        switch (status[id]) {
        case EdgeCommitment::MISSING:
            ++counters.commitment_checks;
            if (!present) continue;
            reject();
            return;
        case EdgeCommitment::PRESENT:
            if (present) continue;
            reject();
            return;
        case EdgeCommitment::UNKNOWN:
            break;
        default:
            throw InvariantViolationException("FCM invalid commitment");
        }
        if (!present && remaining == 0) {
            reject();
            return;
        }
        if (count >= records.size()) {
            throw InvariantViolationException("FCM staging capacity exceeded");
        }
        fcm.charge(); // One append including packing and deficit arithmetic.
        remaining -= !present;
        // Admission checks every original ID before enabling FCM. Bit 1 means PRESENT.
        records[count++] = (id << 1) | static_cast<uint32_t>(present);
        ++fcm.staged;
    }

    // The child's deficit is passed by value; the parent's deficit needs no restore.
    // Reserve both directions before changing any part of the parent state.
    const uint64_t apply_units = 4 + count;
    const uint64_t undo_units = 3 + count;
    fcm.charge(apply_units + undo_units);
    fcm.reserved += apply_units + undo_units;
    mapping[v_q] = cand;
    used_data[cand] = true;
    status[e] = EdgeCommitment::PRESENT;
    for (uint32_t i = 0; i < count; ++i) {
        const uint32_t record = records[i];
        status[record >> 1] = (record & 1u) ? EdgeCommitment::PRESENT : EdgeCommitment::MISSING;
    }
    const uint32_t child_missing = k - remaining;
    fcm.applied += apply_units;
    if (fault_hook_ == M2FaultHook::AFTER_VERTEX_ASSIGNMENT) {
        throw FaultInjectedException("Simulated fault injected AFTER_VERTEX_ASSIGNMENT in M2 DFS");
    }
    ++fcm.descents;
    dfs_m2(mapping, used_data, status, child_missing, assigned_count + 1, query_plan,
           snapshot, sink, counters, profiler, NlfMode::NONE, nullptr, nullptr, nullptr,
           nullptr, depth + 1, NeighborMode::LEGACY, expansion, rank, diagnostics, order_c, &fcm);

    for (uint32_t i = count; i > 0; --i) {
        status[records[i - 1] >> 1] = EdgeCommitment::UNKNOWN;
    }
    status[e] = EdgeCommitment::UNKNOWN;
    used_data[cand] = false;
    mapping[v_q] = UNASSIGNED;
    fcm.undone += undo_units;
}

void ApxM2EventEngine::dfs_m2(
    std::vector<uint32_t>& mapping,
    std::vector<bool>& used_data,
    std::vector<EdgeCommitment>& status,
    uint32_t missing_count,
    uint32_t assigned_count,
    const ApxQueryPlan& query_plan,
    const ApxAuthoritativeGraph& snapshot,
    ApxTupleSink& sink,
    EngineCounters& counters,
    StepProfiling* profiler,
    NlfMode nlf_mode,
    const ApxNlfIndex* nlf_index,
    const ApxQuerySignatures* signatures,
    ApxResidualMissingState* residual,
    ApxNeighborBufferPool* pool,
    size_t depth,
    NeighborMode neighbor_mode, Expansion* expansion,
    const uint32_t* rank, FrontierDiagnostics* diagnostics, OrderCScratch* order_c, FcmWork* fcm
) {
    auto* slot = pool ? &pool->at(depth) : nullptr;
    APX_TRACE_NEIGHBOR(DFS, depth, assigned_count, missing_count, UNASSIGNED, UNASSIGNED, slot, 0);
    APX_TRACE_RESIDUAL(DFS_ENTRY, missing_count, UNASSIGNED, UNASSIGNED, UNASSIGNED, true);
    counters.dfs_states++;
    uint32_t k = query_plan.get_k();
    if (missing_count > k) {
        return;
    }

    uint32_t num_q = query_plan.get_vertices_count();
    uint32_t num_m = query_plan.get_edges_count();

    // Leaf condition: all query vertices mapped
    if (assigned_count == num_q) {
        // Verify commitments on all query edges
        for (uint32_t j = 0; j < num_m; ++j) {
            counters.edge_lookups++;
            const auto& q_edge = query_plan.get_edge(j);
            uint32_t da = mapping[q_edge.u];
            uint32_t db = mapping[q_edge.v];
            auto lookup = snapshot.get_edge_label(da, db);
            bool present = lookup.exists && lookup.label == q_edge.label;

            if (status[j] == EdgeCommitment::MISSING) {
                counters.commitment_checks++;
                if (present) {
                    counters.commitment_rejections++;
                    return; // Committed MISSING edge actually exists with matching label!
                }
            } else if (status[j] == EdgeCommitment::PRESENT) {
                if (!present) {
                    return; // Committed PRESENT edge missing or label mismatch
                }
            }
        }

        // Strict event boundary lemma: |R| == k
        if (missing_count == k) {
            if (expansion) {
                emit_expansion(*expansion, mapping, sink, counters, profiler != nullptr);
                return;
            }
            sink.emit_mapping(mapping);
            counters.raw_emissions++;
            APX_TRACE_NEIGHBOR(EMIT, depth, assigned_count, missing_count, UNASSIGNED, UNASSIGNED, nullptr, 0);
        }
        return;
    }

    // Frontier: query edges with UNKNOWN status across cut
    int best_frontier_edge = -1;
    if (order_c && rank) {
        best_frontier_edge = order_c->select_hybrid(query_plan, snapshot, mapping, status, rank, *diagnostics);
    } else if (order_c) {
        best_frontier_edge = order_c->select(query_plan, snapshot, mapping, status);
    } else if (!rank) {
        best_frontier_edge = find_frontier_edge(mapping, status, missing_count, assigned_count, query_plan);
    } else {
        ++diagnostics->calls;
        for (uint32_t i = 0; i < num_m; ++i) {
            ++diagnostics->probes;
            const auto j = rank[i];
            if (status[j] != EdgeCommitment::UNKNOWN) continue;
            const auto& edge = query_plan.get_edge(j);
            if ((mapping[edge.u] != UNASSIGNED) != (mapping[edge.v] != UNASSIGNED)) {
                best_frontier_edge = static_cast<int>(j);
                break;
            }
        }
        if (best_frontier_edge < 0) {
            throw InvariantViolationException("M2 invariant violation: empty static frontier");
        }
    }
    if (best_frontier_edge == -1) {
        return;
    }

    uint32_t e = static_cast<uint32_t>(best_frontier_edge);
    counters.edge_decisions++;
    counters.charge_work();

    const auto& frontier_edge = query_plan.get_edge(e);
    uint32_t u_q = (mapping[frontier_edge.u] != UNASSIGNED) ? frontier_edge.u : frontier_edge.v;
    uint32_t v_q = (mapping[frontier_edge.u] != UNASSIGNED) ? frontier_edge.v : frontier_edge.u;
    uint32_t u_data = mapping[u_q];
    uint32_t v_q_label = query_plan.get_vertex_label(v_q);

    // --- PRESENT Branch ---
    std::vector<uint32_t> cand_storage;
    const size_t capacity_before = slot ? slot->capacity() : 0;
    APX_TRACE_NEIGHBOR(BEFORE_FILL, depth, assigned_count, missing_count, e, u_data, slot, capacity_before);
    auto retrieve = [&] {
        if (neighbor_mode == NeighborMode::MERGE) {
            snapshot.get_neighbors_merged_into(u_data, *slot, &counters);
        } else if (neighbor_mode == NeighborMode::BUFFER) {
            snapshot.get_neighbors_into(u_data, *slot);
        } else {
            cand_storage = snapshot.get_neighbors(u_data);
        }
    };
    if (profiler) {
        auto t0 = ProfilingClock::now();
        retrieve();
        auto t1 = ProfilingClock::now();
        profiler->neighbor_retrieval_ns += std::chrono::duration_cast<ProfilingNanoseconds>(t1 - t0).count();
    } else {
        retrieve();
    }
    if (slot) {
        ++counters.neighbor_buffer_retrieval_calls;
        if (slot->capacity() > capacity_before) {
            ++counters.neighbor_buffer_growth_calls;
        } else {
            ++counters.neighbor_buffer_no_growth_calls;
        }
    }
    const auto& candidates = slot ? *slot : cand_storage;
    APX_TRACE_NEIGHBOR(FILLED, depth, assigned_count, missing_count, e, u_data, &candidates, capacity_before);
    for (uint32_t cand : candidates) {
        APX_TRACE_NEIGHBOR(CANDIDATE, depth, assigned_count, missing_count, e, cand, nullptr, 0);
        counters.candidate_evaluations++;
        counters.charge_work();

        counters.edge_lookups++;
        auto lookup = snapshot.get_edge_label(u_data, cand);
        if (!lookup.exists || lookup.label != frontier_edge.label) {
            continue;
        }

        if (used_data[cand]) {
            continue;
        }

        counters.vertex_label_checks++;
        if (snapshot.get_vertex_label(cand) != v_q_label) {
            continue;
        }

        // Static Relaxed NLF necessary-condition pruning
        if (nlf_mode == NlfMode::STATIC && nlf_index && signatures) {
            counters.nlf_static_checks++;
            if (!static_nlf_allows(*signatures, *nlf_index, v_q, cand, k, counters)) {
                counters.nlf_static_pruned++;
                continue;
            }
        } else if (residual) {
            const bool allowed = residual_candidate_allows(
                *residual, *signatures, *nlf_index, v_q, cand, k, missing_count, counters, false
            );
            APX_TRACE_RESIDUAL(CANDIDATE, missing_count, e, v_q, cand, allowed);
            if (!allowed) {
                continue;
            }
        }

        counters.candidate_extensions++;
        APX_TRACE_NEIGHBOR(EXTEND, depth, assigned_count, missing_count, e, cand, nullptr, 0);

        if (fcm) {
            descend_fused(mapping, used_data, status, missing_count, assigned_count, e, v_q, cand,
                          query_plan, snapshot, sink, counters, profiler, depth, expansion,
                          rank, diagnostics, order_c, *fcm);
            continue;
        }

        // Tentatively assign v_q -> cand
        mapping[v_q] = cand;
        used_data[cand] = true;
        status[e] = EdgeCommitment::PRESENT;

        if (fault_hook_ == M2FaultHook::AFTER_VERTEX_ASSIGNMENT) {
            throw FaultInjectedException("Simulated fault injected AFTER_VERTEX_ASSIGNMENT in M2 DFS");
        }

        std::vector<std::pair<uint32_t, EdgeCommitment>> status_undo;
        status_undo.emplace_back(e, EdgeCommitment::UNKNOWN);
        uint32_t old_missing_count = missing_count;
        bool ok = true;

        // Two-endpoint edge resolution for incident edges to v_q
        for (const auto& inc : query_plan.get_incident_edges(v_q)) {
            uint32_t other_q = inc.first;
            uint32_t inc_j = inc.second;
            if (inc_j == e) continue;

            if (mapping[other_q] != UNASSIGNED) {
                counters.edge_lookups++;
                uint32_t other_data = mapping[other_q];
                const auto& other_edge = query_plan.get_edge(inc_j);
                auto inc_lookup = snapshot.get_edge_label(cand, other_data);
                bool present = inc_lookup.exists && inc_lookup.label == other_edge.label;

                if (status[inc_j] == EdgeCommitment::MISSING) {
                    counters.commitment_checks++;
                    if (present) {
                        ok = false;
                        break;
                    }
                } else if (status[inc_j] == EdgeCommitment::PRESENT) {
                    if (!present) {
                        ok = false;
                        break;
                    }
                } else if (status[inc_j] == EdgeCommitment::UNKNOWN) {
                    if (present) {
                        status_undo.emplace_back(inc_j, EdgeCommitment::UNKNOWN);
                        status[inc_j] = EdgeCommitment::PRESENT;
                    } else {
                        status_undo.emplace_back(inc_j, EdgeCommitment::UNKNOWN);
                        if (residual) {
                            residual->commit_missing(inc_j);
                            ++counters.nlf_residual_missing_commits;
                        }
                        status[inc_j] = EdgeCommitment::MISSING;
                        missing_count++;
                        APX_TRACE_RESIDUAL(RESOLVED_MISSING, missing_count, inc_j, v_q, cand, true);
                        if (missing_count > k) {
                            ok = false;
                            break;
                        }
                    }
                }
            }
        }

        APX_TRACE_RESIDUAL(RESOLVED_INCIDENT, missing_count, e, v_q, cand, ok);
        if (ok) {
            APX_TRACE_NEIGHBOR(PRESENT_DESCEND, depth, assigned_count, missing_count, e, cand, &candidates, 0);
            dfs_m2(
                mapping,
                used_data,
                status,
                missing_count,
                assigned_count + 1,
                query_plan,
                snapshot,
                sink,
                counters,
                profiler,
                nlf_mode,
                nlf_index,
                signatures,
                residual,
                pool,
                depth + 1,
                neighbor_mode, expansion, rank, diagnostics, order_c, fcm
            );
            APX_TRACE_NEIGHBOR(PRESENT_RETURN, depth, assigned_count, missing_count, e, cand, &candidates, 0);
            APX_TRACE_RESIDUAL(CHILD_RETURN, missing_count, e, v_q, cand, true);
        }

        // Rollback PRESENT branch
        for (auto it = status_undo.rbegin(); it != status_undo.rend(); ++it) {
            if (residual && status[it->first] == EdgeCommitment::MISSING) {
                residual->undo_missing(it->first);
                ++counters.nlf_residual_missing_undos;
            }
            status[it->first] = it->second;
        }
        missing_count = old_missing_count;
        used_data[cand] = false;
        mapping[v_q] = UNASSIGNED;
        APX_TRACE_RESIDUAL(CANDIDATE_RESTORED, missing_count, e, v_q, cand, ok);
    }

    // --- MISSING Branch ---
    counters.missing_branches++;
    counters.charge_work();

    // Keep the transient out-of-budget commitment visible to the existing fault hook.
    // No candidate filter runs until a child within the budget is entered.
    if (residual) {
        residual->commit_missing(e);
        ++counters.nlf_residual_missing_commits;
    }
    status[e] = EdgeCommitment::MISSING;
    uint32_t new_missing_count = missing_count + 1;
    APX_TRACE_RESIDUAL(DEFERRED_MISSING, new_missing_count, e, v_q, UNASSIGNED, true);

    if (fault_hook_ == M2FaultHook::AFTER_MISSING_COMMITMENT) {
        throw FaultInjectedException("Simulated fault injected AFTER_MISSING_COMMITMENT in M2 DFS");
    }

    if (new_missing_count <= k) {
        // Defer vertex assignment: mapping and assigned_count remain unchanged.
        APX_TRACE_NEIGHBOR(MISSING_DESCEND, depth, assigned_count, missing_count, e, UNASSIGNED, &candidates, 0);
        dfs_m2(
            mapping,
            used_data,
            status,
            new_missing_count,
            assigned_count,
            query_plan,
            snapshot,
            sink,
            counters,
            profiler,
            nlf_mode,
            nlf_index,
            signatures,
            residual,
            pool,
            depth + 1,
            neighbor_mode, expansion, rank, diagnostics, order_c, fcm
        );
        APX_TRACE_NEIGHBOR(MISSING_RETURN, depth, assigned_count, new_missing_count, e, UNASSIGNED, &candidates, 0);
    }

    // Rollback MISSING branch. Its global count was local to the child.
    if (residual) {
        residual->undo_missing(e);
        ++counters.nlf_residual_missing_undos;
    }
    status[e] = EdgeCommitment::UNKNOWN;
    APX_TRACE_RESIDUAL(DEFERRED_RESTORED, missing_count, e, v_q, UNASSIGNED, true);
}

#undef APX_TRACE_NEIGHBOR
#undef APX_TRACE_RESIDUAL

} // namespace rapidflow_apx
