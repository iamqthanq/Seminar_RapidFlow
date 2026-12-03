#ifndef RAPIDFLOW_APX_M2_EVENT_ENGINE_H
#define RAPIDFLOW_APX_M2_EVENT_ENGINE_H

#include "rapidflow_apx/frontier_order.h"

#include <cstdint>
#include <vector>
#if defined(APX_RESIDUAL_TEST_TRACE) || defined(APX_NEIGHBOR_TEST_TRACE)
#include <functional>
#endif
#include "rapidflow_apx/query_plan.h"
#include "rapidflow_apx/query_orbit_plan.h"
#include "rapidflow_apx/authoritative_graph.h"
#include "rapidflow_apx/tuple_sink.h"
#include "rapidflow_apx/engine_counters.h"
#include "rapidflow_apx/profiler.h"
#include "rapidflow_apx/nlf_signatures.h"
#include "rapidflow_apx/nlf_index.h"
#include "rapidflow_apx/neighbor_buffer_pool.h"

namespace rapidflow_apx {

enum class NlfMode : uint8_t {
    NONE = 0,
    STATIC = 1,
    RESIDUAL = 2
};

enum class EdgeCommitment : uint8_t {
    UNKNOWN = 0,
    PRESENT = 1,
    MISSING = 2
};

enum class M2FaultHook : uint8_t {
    NONE = 0,
    AFTER_MISSING_COMMITMENT = 1,
    AFTER_VERTEX_ASSIGNMENT = 2
};

// Separate per-update work schedule v1. Historical M2 accounting is unchanged.
struct OrderCWork {
    static constexpr uint64_t default_limit = 2'000'000;
    uint64_t limit = default_limit;
    uint64_t used = 0;
    bool exhausted = false;
    DiagnosticCounter calls, probes, eligible, singletons, reads, reuses;
    DiagnosticCounter base_entries, overlay_entries, comparisons, cleared, materializations, materialized_items;

    void charge(uint64_t units = 1) {
        if (used > limit || units > limit - used) {
            exhausted = true;
            throw WorkBudgetExceededException("ORDER_C_WORK_BUDGET_EXCEEDED");
        }
        used += units;
    }

    void accumulate(const OrderCWork& step) noexcept;
    DiagnosticCounter total_units;
    DiagnosticCounter exhausted_steps;
};

struct OrderCScratch {
    enum class Status { DISABLED, COMPLETE, CAP, OPTIONAL_ALLOC, INTEGRITY, BASELINE_FAILURE };
    static constexpr uint64_t byte_cap = 64 * 1024;
    static constexpr uint64_t init_cap = 65536;

    explicit OrderCScratch(uint32_t n);
    static Status prepare(uint32_t n, std::unique_ptr<OrderCScratch>& destination,
                          uint64_t max_bytes = byte_cap, uint64_t max_touches = init_cap);
    static uint64_t accounted_bytes(uint32_t n) noexcept;
    int select(const ApxQueryPlan& query, const ApxAuthoritativeGraph& snapshot,
               const std::vector<uint32_t>& mapping, const std::vector<EdgeCommitment>& status);
    int select_hybrid(const ApxQueryPlan& query, const ApxAuthoritativeGraph& snapshot,
                      const std::vector<uint32_t>& mapping, const std::vector<EdgeCommitment>& status,
                      const uint32_t* rank, FrontierDiagnostics& diagnostics);
    const uint32_t size;
    std::unique_ptr<uint32_t[]> degree;
    OrderCWork work;
    OrderCWork totals;
};

enum class FcmStatus { DISABLED, COMPLETE, CAP, INTEGRITY };

struct FcmWork {
    static constexpr uint32_t query_cap = 64;
    static constexpr uint32_t stage_capacity = query_cap - 2;
    static constexpr uint64_t default_limit = 1u << 22;

    uint64_t limit = default_limit;
    uint64_t charged = 0;
    uint64_t reserved = 0;
    uint64_t applied = 0;
    uint64_t undone = 0;
    uint64_t incident_records = 0;
    uint64_t incident_lookups = 0;
    uint64_t staged = 0;
    uint64_t rejected_staged = 0;
    uint64_t rejected = 0;
    uint64_t descents = 0;
    bool exhausted = false;

    void charge(uint64_t units = 1);
};

struct FcmTotals {
    DiagnosticCounter charged, reserved, applied, undone, unused;
    DiagnosticCounter incident_records, incident_lookups, staged, rejected_staged, rejected, descents;
    DiagnosticCounter exhausted_steps;
    void accumulate(const FcmWork& step) noexcept;
};

class ApxResidualMissingState;

#ifdef APX_RESIDUAL_TEST_TRACE
enum class ResidualTracePoint {
    ANCHOR, DFS_ENTRY, CANDIDATE, RESOLVED_MISSING, RESOLVED_INCIDENT, CHILD_RETURN,
    CANDIDATE_RESTORED, DEFERRED_MISSING, DEFERRED_RESTORED, ANCHOR_RESTORED
};

struct ResidualTrace {
    ResidualTracePoint point;
    const std::vector<uint32_t>& mapping;
    const std::vector<bool>& used_data;
    const std::vector<EdgeCommitment>& status;
    const ApxResidualMissingState& state;
    uint32_t missing_count;
    uint32_t edge;
    uint32_t candidate_query;
    uint32_t candidate_data;
    bool candidate_allowed;
};
#endif

#ifdef APX_NEIGHBOR_TEST_TRACE
enum class NeighborTracePoint {
    BEFORE_POOL, ANCHOR, DFS, BEFORE_FILL, FILLED, CANDIDATE, EXTEND, PRESENT_DESCEND,
    PRESENT_RETURN, MISSING_DESCEND, MISSING_RETURN, EMIT, ANCHOR_END
};

// Views are valid only during the synchronous observer call.
struct NeighborTrace {
    NeighborTracePoint point;
    size_t depth;
    uint32_t assigned_count;
    uint32_t missing_count;
    uint32_t edge;
    uint32_t candidate;
    const std::vector<uint32_t>& mapping;
    const std::vector<EdgeCommitment>& status;
    const std::vector<uint32_t>* neighbors;
    size_t previous_capacity;
    size_t pool_frames;
};
#endif

struct DmBCounters {
    DiagnosticCounter compatible{}, leaves{}, visits{}, staged{};
    DiagnosticCounter dispatch_ns{}, expansion_ns{};
    void accumulate(const DmBCounters& other) noexcept {
        compatible += other.compatible;
        leaves += other.leaves;
        visits += other.visits;
        staged += other.staged;
        dispatch_ns += other.dispatch_ns;
        expansion_ns += other.expansion_ns;
    }
};

class ApxM2EventEngine {
public:
    static constexpr uint32_t UNASSIGNED = 0xFFFFFFFF;

    explicit ApxM2EventEngine() = default;

    // Controlled test-only fault hook
    void set_fault_hook(M2FaultHook hook) noexcept { fault_hook_ = hook; }
    M2FaultHook get_fault_hook() const noexcept { return fault_hook_; }

#ifdef APX_RESIDUAL_TEST_TRACE
    using ResidualObserver = std::function<void(const ResidualTrace&)>;
    void set_residual_observer(ResidualObserver observer) { residual_observer_ = std::move(observer); }
#endif

#ifdef APX_NEIGHBOR_TEST_TRACE
    using NeighborObserver = std::function<void(const NeighborTrace&)>;
    void set_neighbor_observer(NeighborObserver observer) { neighbor_observer_ = std::move(observer); }
#endif

    // Helper used by dfs_m2 to find the best frontier edge across the cut.
    // If no frontier edge exists while unmapped vertices remain and missing_count <= k,
    // it enforces the empty frontier invariant and throws InvariantViolationException.
    static int find_frontier_edge(
        const std::vector<uint32_t>& mapping,
        const std::vector<EdgeCommitment>& status,
        uint32_t missing_count,
        uint32_t assigned_count,
        const ApxQueryPlan& query_plan
    );

    // Searches for entered or exited events around the updated edge
    // snapshot must be G_after for INSERT and G_before for DELETE
    uint64_t search_event(
        const ApxQueryPlan& query_plan,
        const ApxAuthoritativeGraph& snapshot,
        uint32_t u_upd,
        uint32_t v_upd,
        uint32_t label_upd,
        ApxTupleSink& sink,
        EngineCounters& counters,
        StepProfiling* profiler = nullptr,
        NlfMode nlf_mode = NlfMode::NONE,
        const ApxNlfIndex* nlf_index = nullptr,
        const ApxQuerySignatures* signatures = nullptr,
        NeighborMode neighbor_mode = NeighborMode::LEGACY
    );

private:
    friend class ApxStreamingEngine;
    struct DmBState {
        QueryOrbitResult metadata;
        std::vector<uint32_t> scratch;
        DmBCounters step;
    };
    struct Expansion {
        DmBState& state;
        const QueryOrbitPlan& plan;
        uint32_t representative;
        size_t begin, end;
    };
    static void emit_expansion(Expansion&, const std::vector<uint32_t>&, ApxTupleSink&,
                               EngineCounters&, bool profile);
    uint64_t search_event_impl(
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
        const FrontierOrder* frontier = nullptr, FrontierDiagnostics* diagnostics = nullptr,
        OrderCScratch* order_c = nullptr, FcmWork* fcm = nullptr
    );
    M2FaultHook fault_hook_{M2FaultHook::NONE};
#ifdef APX_RESIDUAL_TEST_TRACE
    ResidualObserver residual_observer_;
#endif

#ifdef APX_NEIGHBOR_TEST_TRACE
    NeighborObserver neighbor_observer_;
#endif

    void descend_fused(
        std::vector<uint32_t>& mapping, std::vector<bool>& used_data,
        std::vector<EdgeCommitment>& status, uint32_t missing_count,
        uint32_t assigned_count, uint32_t e, uint32_t v_q, uint32_t cand,
        const ApxQueryPlan& query_plan, const ApxAuthoritativeGraph& snapshot,
        ApxTupleSink& sink, EngineCounters& counters, StepProfiling* profiler,
        size_t depth, Expansion* expansion, const uint32_t* rank,
        FrontierDiagnostics* diagnostics, OrderCScratch* order_c, FcmWork& fcm
    );

    void dfs_m2(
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
    );
};

} // namespace rapidflow_apx

#endif // RAPIDFLOW_APX_M2_EVENT_ENGINE_H
