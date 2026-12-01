#ifndef RAPIDFLOW_APX_QUERY_ORBIT_PLAN_H
#define RAPIDFLOW_APX_QUERY_ORBIT_PLAN_H

#include <cstddef>
#include <cstdint>
#include <memory>
#include <optional>
#include <tuple>
#include <utility>

namespace rapidflow_apx {

class ApxQueryPlan;

struct LabelTriple {
    uint32_t source_label, edge_label, target_label;
    auto key() const noexcept { return std::tie(source_label, edge_label, target_label); }
    bool operator==(const LabelTriple& other) const noexcept { return key() == other.key(); }
    bool operator<(const LabelTriple& other) const noexcept { return key() < other.key(); }
};

struct DirectedAnchor {
    uint32_t edge_index, source, target;
    LabelTriple labels;
};

enum class OrbitStatus { DISABLED, COMPLETE, FALLBACK_CAP, FALLBACK_OPTIONAL_ALLOCATION, INTEGRITY_FAILURE };
enum class OrbitStage { NONE, QUERY, ENUMERATION, PARTITION, WITNESSES, CERTIFICATE };
enum class OrbitCap { NONE, QUERY_VERTICES, ASSIGNMENTS, AUTOMORPHISMS, PAIR_CHECKS, ANCHOR_IMAGES, WORK, BYTES };

struct OrbitLimits {
    static constexpr size_t max_query_vertices = 256;
    size_t assignments = 100000;
    size_t automorphisms = 4096;
    size_t pair_checks = 8000000;
    size_t anchor_images = 4000000;
    size_t work = 20000000;
    size_t bytes = 24 * 1024 * 1024;
};

struct OrbitReport {
    OrbitStatus status = OrbitStatus::DISABLED;
    OrbitStage stage = OrbitStage::NONE;
    OrbitCap cap = OrbitCap::NONE;
    OrbitLimits limits;
    size_t assignments = 0;
    size_t automorphisms = 0;
    size_t pair_checks = 0;
    size_t anchor_images = 0;
    size_t work = 0;
    size_t peak_bytes = 0;
};

// Dense permutation coordinates. Anchor indices are ordered by canonical endpoint ranks.
class QueryOrbitPlan {
public:
    // Moving leaves an empty, invalid plan with zero counts and null array views.
    QueryOrbitPlan(QueryOrbitPlan&& other) noexcept;
    QueryOrbitPlan& operator=(QueryOrbitPlan&&) = delete;
    size_t vertex_count() const noexcept { return n_; }
    size_t anchor_count() const noexcept { return d_; }
    size_t automorphism_count() const noexcept { return automorphisms_; }
    const DirectedAnchor* anchors() const noexcept { return anchors_.get(); }
    const uint32_t* representatives() const noexcept { return reps_.get(); }
    const uint32_t* by_orbit() const noexcept { return by_orbit_.get(); }
    const uint32_t* by_label_triple() const noexcept { return by_labels_.get(); }
    // Half-open positions in by_label_triple().
    std::pair<size_t, size_t> label_range(const LabelTriple& labels) const noexcept;
    const uint16_t* forward(size_t member) const;
    const uint16_t* inverse(size_t member) const;

private:
    friend class QueryOrbitBuilder;
    friend struct QueryOrbitTestAccess;
    QueryOrbitPlan() = default;
    size_t n_ = 0, d_ = 0, automorphisms_ = 0;
    uint32_t k_ = 0, lambda_ = 0;
    std::unique_ptr<DirectedAnchor[]> anchors_;
    std::unique_ptr<uint32_t[]> ranks_, labels_, reps_, by_orbit_, by_labels_;
    std::unique_ptr<uint16_t[]> forward_, inverse_;
};

struct QueryOrbitResult {
    OrbitReport report;
    std::optional<QueryOrbitPlan> plan;

    // Moving the result or its contained plan can leave the source optional
    // engaged. Use this accessor when consuming a builder result.
    const QueryOrbitPlan* usable_plan() const noexcept {
        return report.status == OrbitStatus::COMPLETE && plan && plan->vertex_count() != 0 ? &*plan : nullptr;
    }
};

// COMPLETE means full bounded enumeration and a certified maximal orbit partition.
QueryOrbitResult build_query_orbit_plan(const ApxQueryPlan& query, bool enabled = false,
                                       const OrbitLimits& limits = {});

// Verifies coverage, dense labeled snapshot, witnesses and necessary count bounds.
// A successful check alone does not prove maximality or the exact full-group count.
// The caller must retain the same typed codec context used to build the query.
OrbitReport verify_query_orbit_plan(const ApxQueryPlan& query, const QueryOrbitPlan& plan,
                                   const OrbitLimits& limits = {});

#ifdef APX_ORBIT_TEST_ACCESS
namespace orbit_test {
void fail_next_allocation_at(OrbitStage stage) noexcept;
size_t checked_product(size_t a, size_t b);
}
#endif

} // namespace rapidflow_apx
#endif
