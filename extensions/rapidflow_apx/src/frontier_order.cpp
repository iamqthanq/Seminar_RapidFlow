#include "rapidflow_apx/frontier_order.h"
#include "rapidflow_apx/query_plan.h"

#include <algorithm>
#include <array>
#include <limits>
#include <tuple>

namespace rapidflow_apx {
#ifdef APX_FRONTIER_TEST_ACCESS
namespace frontier_test {
void before_allocation();
void before_certificate(uint32_t* row, uint32_t m);
}
#endif
namespace {
constexpr uint32_t no_row = std::numeric_limits<uint32_t>::max();
constexpr FrontierLimits hard_limits{};
struct LimitExceeded {};
struct InvalidCertificate {};

uint64_t product(uint64_t a, uint64_t b) {
    if (b && a > std::numeric_limits<uint64_t>::max() / b) throw LimitExceeded{};
    return a * b;
}

struct Scratch {
    std::array<bool, hard_limits.edges> required{};
    std::array<bool, hard_limits.edges> seen{};
    std::array<uint32_t, hard_limits.vertices> placement{};
    std::array<uint32_t, hard_limits.vertices> backward{};
};

template<class Less>
void sort_rank(uint32_t* row, uint32_t length, Less less) {
    // In-place heapsort with no sorting allocation or recursive scratch.
    const auto sift = [&](uint32_t root, uint32_t size) {
        while (root < size / 2) {
            uint32_t child = 2 * root + 1;
            if (child + 1 < size && less(row[child], row[child + 1])) ++child;
            if (!less(row[root], row[child])) break;
            std::swap(row[root], row[child]);
            root = child;
        }
    };
    for (uint32_t i = length / 2; i != 0; --i) sift(i - 1, length);
    for (uint32_t i = length; i > 1; --i) {
        std::swap(row[0], row[i - 1]);
        sift(0, i - 1);
    }
}
}

const uint32_t* FrontierOrder::row(const ApxQueryPlan& query, uint32_t anchor) const {
    const auto m = query.get_edges_count();
    if (query_ != &query || anchor >= m || offsets_[anchor] == no_row ||
        entry_count_ < m || offsets_[anchor] > entry_count_ - m ||
        entries_[offsets_[anchor]] != anchor) {
        throw InvariantViolationException("Static frontier rank row identity");
    }
    return entries_.get() + offsets_[anchor];
}

FrontierReport FrontierOrder::build(const ApxQueryPlan& query, const QueryOrbitPlan* orbit,
                                    std::unique_ptr<const FrontierOrder>& destination,
                                    FrontierLimits limits) {
    FrontierReport report;
    if (destination) {
        report.status = FrontierStatus::INTEGRITY;
        return report;
    }
    const auto n = query.get_vertices_count();
    const auto m = query.get_edges_count();
    const auto charge = [&](uint64_t amount = 1) {
        if (amount > limits.work - report.work) throw LimitExceeded{};
        report.work += amount;
    };
    try {
        if (n > std::min(limits.vertices, hard_limits.vertices) ||
            m > std::min(limits.edges, hard_limits.edges)) throw LimitExceeded{};
        if (n < 2 || m == 0 || query.get_canonical_order().size() != n ||
            (orbit && (orbit->vertex_count() != n || orbit->anchor_count() != 2 * m))) {
            throw InvalidCertificate{};
        }
        charge(sizeof(Scratch) + n + m);
        if (sizeof(Scratch) > limits.bytes) throw LimitExceeded{};
        report.peak_bytes = sizeof(Scratch);
        Scratch scratch;
        if (orbit) {
            for (size_t i = 0; i < orbit->anchor_count(); ++i) {
                charge();
                if (orbit->representatives()[i] == i) {
                    const auto& a = orbit->anchors()[i];
                    if (a.edge_index >= m) throw InvalidCertificate{};
                    const auto& e = query.get_edge(a.edge_index);
                    if (!((a.source == e.u && a.target == e.v) || (a.source == e.v && a.target == e.u))) {
                        throw InvalidCertificate{};
                    }
                    scratch.required[a.edge_index] = true;
                }
            }
        } else {
            std::fill_n(scratch.required.begin(), m, true);
        }
        charge(m);
        const auto rows = static_cast<uint32_t>(std::count(scratch.required.begin(), scratch.required.begin() + m, true));
        const auto count = product(rows, m);
        const auto bytes = product(count + m, sizeof(uint32_t)) + sizeof(Scratch) + sizeof(FrontierOrder);
        // n/m are capped above. Thus count <= 512² and byte additions cannot overflow.
        if (rows == 0) throw InvalidCertificate{};
        if (bytes > limits.bytes || count >= no_row) throw LimitExceeded{};
        charge(m + 1);
#ifdef APX_FRONTIER_TEST_ACCESS
        frontier_test::before_allocation();
#endif
        auto rank = std::unique_ptr<FrontierOrder>(new FrontierOrder(query));
        rank->offsets_.reset(new uint32_t[m]);
        rank->entries_.reset(new uint32_t[count]);
        report.peak_bytes = bytes;
        std::fill_n(rank->offsets_.get(), m, no_row);
        uint32_t offset = 0;
        for (uint32_t a = 0; a < m; ++a) {
            charge();
            if (!scratch.required[a]) continue;
            charge(2 * n);
            std::fill_n(scratch.placement.begin(), n, no_row);
            std::fill_n(scratch.backward.begin(), n, 0);
            const auto place = [&](uint32_t u, uint32_t position) {
                scratch.placement[u] = position;
                for (const auto& [v, id] : query.get_incident_edges(u)) {
                    charge();
                    if (scratch.placement[v] == no_row) ++scratch.backward[v];
                }
            };
            const auto& anchor = query.get_edge(a);
            // ApxQueryPlan already normalizes endpoints by canonical rank.
            place(anchor.u, 0);
            place(anchor.v, 1);
            for (uint32_t position = 2; position < n; ++position) {
                uint32_t best = no_row;
                for (auto u : query.get_canonical_order()) {
                    charge();
                    if (scratch.placement[u] != no_row) continue;
                    if (best == no_row || std::pair(scratch.backward[u], query.get_incident_edges(u).size()) >
                                          std::pair(scratch.backward[best], query.get_incident_edges(best).size())) {
                        best = u;
                    }
                }
                if (best == no_row) throw InvalidCertificate{};
                place(best, position);
            }
            rank->offsets_[a] = offset;
            auto* row = rank->entries_.get() + offset;
            charge(3 * m); // row fill, heap extraction swaps, certificate scratch clear
            for (uint32_t j = 0; j < m; ++j) row[j] = j;
            auto key = [&](uint32_t j) {
                const auto& e = query.get_edge(j);
                const auto u = scratch.placement[e.u], v = scratch.placement[e.v];
                return std::tuple(std::max(u, v), std::min(u, v), j);
            };
            sort_rank(row, m, [&](uint32_t x, uint32_t y) {
                // Two key constructions, comparison and one potential swap.
                charge(4);
                return key(x) < key(y);
            });
#ifdef APX_FRONTIER_TEST_ACCESS
            frontier_test::before_certificate(row, m);
#endif
            std::fill_n(scratch.seen.begin(), m, false);
            for (uint32_t j = 0; j < m; ++j) {
                charge();
                if (row[j] >= m || scratch.seen[row[j]] || (j == 0 && row[j] != a)) {
                    throw InvalidCertificate{};
                }
                scratch.seen[row[j]] = true;
            }
            offset += m;
        }
        charge(m + 1);
        uint32_t expected = 0;
        for (uint32_t i = 0; i < m; ++i) {
            const auto off = rank->offsets_[i];
            if (off != (scratch.required[i] ? expected : no_row)) {
                throw InvalidCertificate{};
            }
            if (scratch.required[i]) expected += m;
        }
        if (offset != count || expected != count) throw InvalidCertificate{};
        rank->entry_count_ = offset;
        destination = std::move(rank);
        report.status = FrontierStatus::COMPLETE;
        report.rows = rows;
        report.entries = count;
    } catch (const LimitExceeded&) {
        report.status = FrontierStatus::CAP;
    } catch (const std::bad_alloc&) {
        report.status = FrontierStatus::OPTIONAL_ALLOC;
    } catch (const InvalidCertificate&) {
        report.status = FrontierStatus::INTEGRITY;
    }
    return report;
}
} // namespace rapidflow_apx
