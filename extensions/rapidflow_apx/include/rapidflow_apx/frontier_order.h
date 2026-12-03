#ifndef RAPIDFLOW_APX_FRONTIER_ORDER_H
#define RAPIDFLOW_APX_FRONTIER_ORDER_H

#include "rapidflow_apx/engine_counters.h"
#include "rapidflow_apx/query_orbit_plan.h"

#include <memory>

namespace rapidflow_apx {

struct FrontierLimits {
    uint32_t vertices = 64;
    uint32_t edges = 512;
    uint64_t bytes = 1024 * 1024;
    uint64_t work = 1000000;
};

enum class FrontierStatus { DISABLED, COMPLETE, CAP, OPTIONAL_ALLOC, INTEGRITY, BASELINE_FAILURE };

struct FrontierReport {
    FrontierStatus status = FrontierStatus::DISABLED;
    uint32_t rows = 0;
    uint64_t entries = 0;
    uint64_t peak_bytes = 0;
    uint64_t work = 0;
};

class FrontierOrder {
public:
    const uint32_t* row(const ApxQueryPlan& query, uint32_t anchor) const;

    static FrontierReport build(const ApxQueryPlan& query, const QueryOrbitPlan* orbit,
                                std::unique_ptr<const FrontierOrder>& destination,
                                FrontierLimits limits = {});

private:
    explicit FrontierOrder(const ApxQueryPlan& query) : query_(&query) {}
    const ApxQueryPlan* query_;
    std::unique_ptr<uint32_t[]> offsets_;
    std::unique_ptr<uint32_t[]> entries_;
    uint32_t entry_count_ = 0;
};

struct FrontierDiagnostics {
    DiagnosticCounter calls;
    DiagnosticCounter probes;
    DiagnosticCounter hybrid_static_choices;
    DiagnosticCounter hybrid_degree_choices;
};

} // namespace rapidflow_apx
#endif
